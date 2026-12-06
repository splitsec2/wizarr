"""/cinema-posters has a hard time budget, so a slow media server cannot hold a thread.

Wizarr runs one gunicorn worker with four threads. A poster request that waits on a
hung media server holds one of them, and four such requests stop every page. The
route answers [] after its budget (the page keeps its icons), remembers a failed or
slow fetch for a short while, and starts only one fetch per server and library set.
"""

import threading
import time
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest

from app.blueprints.public import routes
from app.extensions import db
from app.models import Library, MediaServer, Settings

BUDGET = 0.4  # the tests shrink the 5 s budget so that they stay fast
SAFETY = (
    6.0  # a hung client is let go after this, so a failing test cannot hang the suite
)


class _Client:
    """A media client whose poster fetch is scripted by the test."""

    behaviour: ClassVar[str] = "ok"
    calls: ClassVar[int] = 0
    release: ClassVar[threading.Event] = threading.Event()

    def __init__(self, server):
        self.server = server

    def get_movie_posters(self, limit=10, library_names=None):
        _Client.calls += 1
        if _Client.behaviour == "hang":
            # Let go after SAFETY seconds even if the test forgot to.
            _Client.release.wait(SAFETY)
            return ["late-poster"]
        if _Client.behaviour == "raise":
            raise RuntimeError("media server unreachable")
        if _Client.behaviour == "empty":
            return []
        return ["poster-1", "poster-2"]


@pytest.fixture(autouse=True)
def _scripted(app, monkeypatch, session):
    _Client.behaviour = "ok"
    _Client.calls = 0
    _Client.release = threading.Event()
    app.config.pop("POSTER_CACHE", None)
    routes._poster_inflight.clear()
    monkeypatch.setattr(routes, "POSTER_FETCH_BUDGET", BUDGET)
    monkeypatch.setattr(
        "app.services.media.service.get_client_for_media_server", _Client
    )
    server = MediaServer(
        name="Plex", server_type="plex", url="http://plex", api_key="k"
    )
    db.session.add(server)
    db.session.flush()
    db.session.add_all(
        [
            Library(external_id="1", name="Movies", server_id=server.id),
            Settings(key="cinema_posters_source", value=""),
        ]
    )
    db.session.commit()
    yield
    _Client.release.set()
    deadline = time.monotonic() + 5
    while routes._poster_inflight and time.monotonic() < deadline:
        time.sleep(0.02)
    app.config.pop("POSTER_CACHE", None)
    routes._poster_inflight.clear()


def _get(client):
    start = time.monotonic()
    response = client.get("/cinema-posters?code=ANY")
    return response.get_json(), time.monotonic() - start


def _wait_for_worker():
    deadline = time.monotonic() + 5
    while routes._poster_inflight and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not routes._poster_inflight, "the fetch worker did not finish"


def test_a_hung_media_server_gets_an_answer_within_the_budget(client):
    _Client.behaviour = "hang"

    body, took = _get(client)

    assert body == []
    assert took < BUDGET + 1.5, f"the route waited {took:.1f}s on a hung client"


def test_a_slow_plex_search_gets_an_answer_within_the_budget(client, monkeypatch):
    """The real Plex client with a library search that does not come back."""
    from app.services.media.plex import PlexClient

    release = threading.Event()

    class _Section:
        title = "Movies"
        type = "movie"

        def search(self, sort=None, maxresults=None):
            release.wait(SAFETY)
            return []

    plex: Any = PlexClient.__new__(PlexClient)
    plex.url = "http://plex.local"
    plex._server = SimpleNamespace(
        library=SimpleNamespace(sections=lambda: [_Section()])
    )
    monkeypatch.setattr(
        "app.services.media.service.get_client_for_media_server", lambda server: plex
    )

    try:
        body, took = _get(client)
    finally:
        release.set()

    assert body == []
    assert took < BUDGET + 1.5, f"the route waited {took:.1f}s on a slow search"


def test_a_slow_fetch_is_not_started_again_by_the_next_page_loads(client):
    _Client.behaviour = "hang"

    _get(client)
    _get(client)
    _get(client)

    assert _Client.calls == 1


def test_a_late_answer_is_cached_for_the_next_page(client):
    _Client.behaviour = "hang"
    _get(client)

    _Client.release.set()
    _wait_for_worker()
    body, took = _get(client)

    assert body == ["late-poster"]
    assert took < 1
    assert _Client.calls == 1


def test_a_failed_fetch_gives_an_empty_list_and_is_not_retried_at_once(client):
    _Client.behaviour = "raise"

    first, _ = _get(client)
    second, _ = _get(client)

    assert first == []
    assert second == []
    assert _Client.calls == 1


def test_an_empty_answer_is_remembered_only_briefly(app, client):
    _Client.behaviour = "empty"
    _get(client)
    _wait_for_worker()

    entry = next(iter(cast(dict, app.config["POSTER_CACHE"]).values()))

    assert entry["ttl"] == routes.POSTER_FAILURE_TTL
    assert routes.POSTER_FAILURE_TTL <= 120


def test_a_good_answer_is_kept_for_half_an_hour(app, client):
    body, _ = _get(client)
    _wait_for_worker()

    entry = next(iter(cast(dict, app.config["POSTER_CACHE"]).values()))

    assert body == ["poster-1", "poster-2"]
    assert entry["ttl"] == routes.POSTER_CACHE_TTL == 1800


def test_a_failed_fetch_is_tried_again_after_its_short_time(app, client, monkeypatch):
    _Client.behaviour = "raise"
    _get(client)
    _wait_for_worker()
    _Client.behaviour = "ok"
    cache = cast(dict, app.config["POSTER_CACHE"])
    for entry in cache.values():
        entry["timestamp"] -= routes.POSTER_FAILURE_TTL + 1

    body, _ = _get(client)

    assert body == ["poster-1", "poster-2"]
    assert _Client.calls == 2


def test_a_fetch_that_finishes_in_time_answers_at_once(client):
    body, took = _get(client)

    assert body == ["poster-1", "poster-2"]
    assert took < BUDGET


def test_the_budget_is_a_few_seconds():
    # The value in the source, not the one the tests shrink.
    import re
    from pathlib import Path

    source = Path(routes.__file__).read_text()
    match = re.search(r"^POSTER_FETCH_BUDGET = ([0-9.]+)$", source, re.M)

    assert match
    assert 2 <= float(match.group(1)) <= 10
