"""The join-page posters are the newest movies across the invite's own movie libraries.

Plex merges every selected movie library by release date, an invite that picked no library
gets the enabled ones, and /cinema-posters caches per server AND library set so two
invites with different libraries never share a list.
"""

import datetime
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest

from app.extensions import db
from app.models import Invitation, Library, MediaServer, Settings
from app.services.media.plex import PlexClient


def _movie(slug, days_ago):
    """A movie released ``days_ago`` days ago (negative: not released yet; None: undated)."""
    released = None
    if days_ago is not None:
        today = datetime.datetime.now(datetime.UTC).replace(
            hour=0, minute=0, second=0, microsecond=0, tzinfo=None
        )
        released = today - datetime.timedelta(days=days_ago)
    return SimpleNamespace(
        thumb=f"/thumb/{slug}",
        originallyAvailableAt=released,
        guid=f"plex://movie/{slug}",
        title=slug,
        year=2020,
    )


class _Section:
    """A Plex library section. ``search`` answers like Plex for the one sort the
    posters use: newest release first, undated last, and it keeps a record of the call."""

    def __init__(self, title, kind, movies):
        self.title = title
        self.type = kind
        self.movies = movies
        self.calls = []

    def search(self, sort=None, maxresults=None):
        self.calls.append((sort, maxresults))
        dated = [m for m in self.movies if m.originallyAvailableAt is not None]
        undated = [m for m in self.movies if m.originallyAvailableAt is None]
        dated.sort(key=lambda m: m.originallyAvailableAt, reverse=True)
        return (dated + undated)[:maxresults]


def _plex(sections):
    client: Any = PlexClient.__new__(PlexClient)
    client.url = "http://plex.local"
    client._server = SimpleNamespace(library=SimpleNamespace(sections=lambda: sections))
    client._poster_key = lambda movie: movie.thumb
    client._small_image_url = lambda key: key
    client.generate_image_proxy_url = lambda url: f"proxy:{url}"
    return client


@pytest.fixture
def libraries():
    return [
        _Section(
            "Movies",
            "movie",
            [
                _movie("m-new", 5),
                _movie("m-old", 400),
                _movie("m-undated", None),
                _movie("m-future", -30),
            ],
        ),
        _Section("Animation", "movie", [_movie("a-new", 3), _movie("a-mid", 100)]),
        _Section("Documentaries", "movie", [_movie("d-new", 1), _movie("d-old", 900)]),
        _Section("Music", "artist", [_movie("x-music", 0)]),
    ]


def test_plex_merges_every_movie_library_by_release_date(libraries):
    posters = _plex(libraries).get_movie_posters(limit=60)

    assert posters == [
        "proxy:/thumb/d-new",
        "proxy:/thumb/a-new",
        "proxy:/thumb/m-new",
        "proxy:/thumb/a-mid",
        "proxy:/thumb/m-old",
        "proxy:/thumb/d-old",
    ]


def test_plex_leaves_out_undated_and_unreleased_movies(libraries):
    posters = _plex(libraries).get_movie_posters(limit=60)

    assert "proxy:/thumb/m-undated" not in posters
    assert "proxy:/thumb/m-future" not in posters


def test_a_movie_released_today_counts():
    section = _Section("Movies", "movie", [_movie("today", 0), _movie("tomorrow", -1)])

    assert _plex([section]).get_movie_posters(limit=5) == ["proxy:/thumb/today"]


def test_plex_sorts_each_library_by_release_date_newest_first(libraries):
    _plex(libraries).get_movie_posters(limit=7)

    for section in libraries[:3]:
        assert section.calls == [("originallyAvailableAt:desc", 14)]
    assert libraries[3].calls == []


def test_plex_takes_only_the_picked_libraries_case_insensitively(libraries):
    posters = _plex(libraries).get_movie_posters(
        limit=60, library_names={"movies", "DOCUMENTARIES"}
    )

    assert posters == [
        "proxy:/thumb/d-new",
        "proxy:/thumb/m-new",
        "proxy:/thumb/m-old",
        "proxy:/thumb/d-old",
    ]


def test_plex_never_uses_a_library_that_is_not_a_movie_library(libraries):
    assert _plex(libraries).get_movie_posters(limit=60, library_names={"Music"}) == []


def test_plex_keeps_the_newest_across_libraries_not_the_first_library(libraries):
    posters = _plex(libraries).get_movie_posters(limit=2)

    assert posters == ["proxy:/thumb/d-new", "proxy:/thumb/a-new"]


def test_an_unreleased_movie_does_not_take_a_slot_from_a_released_one():
    # Plex sorts the unreleased one first; the extra fetch leaves room for the others.
    section = _Section(
        "Movies",
        "movie",
        [_movie("soon", -10), _movie("r1", 2), _movie("r2", 9), _movie("r3", 20)],
    )

    posters = _plex([section]).get_movie_posters(limit=2)

    assert posters == ["proxy:/thumb/r1", "proxy:/thumb/r2"]


class _Recorder:
    """A media client that records what the route asked it for."""

    calls: ClassVar[list] = []

    def __init__(self, server):
        self.server = server

    def get_movie_posters(self, limit=10, library_names=None):
        _Recorder.calls.append((self.server.name, limit, library_names))
        scope = "all" if library_names is None else "+".join(sorted(library_names))
        return [f"poster-{self.server.name}-{scope}-{len(_Recorder.calls)}"]


@pytest.fixture
def route(app, monkeypatch):
    _Recorder.calls = []
    app.config.pop("POSTER_CACHE", None)
    monkeypatch.setattr(
        "app.services.media.service.get_client_for_media_server", _Recorder
    )
    yield
    app.config.pop("POSTER_CACHE", None)


@pytest.fixture
def invites(session):
    server = MediaServer(
        name="Plex", server_type="plex", url="http://plex", api_key="k"
    )
    db.session.add(server)
    db.session.flush()
    movies = Library(external_id="1", name="Movies", server_id=server.id)
    anime = Library(external_id="2", name="Animation", server_id=server.id)
    docs = Library(external_id="3", name="Documentaries", server_id=server.id)
    db.session.add_all(
        [movies, anime, docs, Settings(key="cinema_posters_source", value="invite")]
    )

    def make(code, picks):
        inv = Invitation(code=code, used=False)
        inv.servers.append(server)
        inv.libraries.extend(picks)
        db.session.add(inv)
        return inv

    make("RESTRICT1", [movies, docs])
    make("RESTRICT2", [anime])
    make("OPENINV1", [])
    db.session.commit()
    return server


def _get(client, code):
    return client.get(f"/cinema-posters?code={code}").get_json()


def test_a_restricted_invite_gets_only_its_own_libraries(client, route, invites):
    assert _get(client, "RESTRICT1") == ["poster-Plex-Documentaries+Movies-1"]
    assert _Recorder.calls == [("Plex", 90, frozenset({"Movies", "Documentaries"}))]


def test_an_unrestricted_invite_gets_the_servers_enabled_libraries(
    client, route, invites
):
    assert _get(client, "OPENINV1") == ["poster-Plex-Animation+Documentaries+Movies-1"]
    assert _Recorder.calls == [
        ("Plex", 90, frozenset({"Movies", "Animation", "Documentaries"}))
    ]


def test_no_code_gets_the_servers_enabled_libraries_when_the_source_is_a_server(
    client, route, invites
):
    Settings.query.filter_by(key="cinema_posters_source").one().value = ""
    db.session.commit()

    assert client.get("/cinema-posters").get_json() == [
        "poster-Plex-Animation+Documentaries+Movies-1"
    ]
    assert _Recorder.calls == [
        ("Plex", 90, frozenset({"Movies", "Animation", "Documentaries"}))
    ]


def test_two_invites_with_different_libraries_never_share_a_list(
    client, route, invites
):
    first = _get(client, "RESTRICT1")
    second = _get(client, "RESTRICT2")

    assert first != second
    assert second == ["poster-Plex-Animation-2"]
    assert len(_Recorder.calls) == 2


def test_the_same_library_set_is_cached_across_invites_and_cases(
    client, route, invites
):
    one = _get(client, "RESTRICT1")
    again = _get(client, "restrict1")
    other_open = _get(client, "OPENINV1")
    open_again = _get(client, "OPENINV1")

    assert one == again
    assert other_open == open_again
    assert one != other_open
    assert len(_Recorder.calls) == 2


def test_the_cache_key_is_per_server_and_library_set():
    from app.blueprints.public.routes import _poster_cache_key

    plex = cast("MediaServer", SimpleNamespace(id=1))
    other = cast("MediaServer", SimpleNamespace(id=2))

    key = _poster_cache_key(plex, frozenset({"Movies", "Docs"}))
    assert key == _poster_cache_key(plex, frozenset({"docs", "MOVIES"}))
    assert key != _poster_cache_key(other, frozenset({"Movies", "Docs"}))
    assert key != _poster_cache_key(plex, frozenset({"Movies"}))
    assert key.startswith("cinema_posters:1:")


def test_the_route_asks_for_ninety_posters(client, route, invites):
    _get(client, "OPENINV1")

    assert _Recorder.calls[0][1] == 90


@pytest.mark.parametrize("cls_name", ["JellyfinClient", "EmbyClient"])
def test_jellyfin_and_emby_accept_the_library_scope(app, cls_name):
    from app.services.media import emby, jellyfin

    cls = getattr(jellyfin if cls_name == "JellyfinClient" else emby, cls_name)
    client: Any = cls.__new__(cls)
    client.url = "http://media.local"
    client.token = "k"
    client.server_id = None
    asked: list[tuple[str, Any]] = []
    sorts: list[tuple[Any, Any]] = []

    def get(path, params=None, **_kw):
        params = params or {}
        asked.append((path, params.get("ParentId")))
        if path == "/Library/MediaFolders":
            return SimpleNamespace(
                json=lambda: {
                    "Items": [
                        {"Id": "f1", "Name": "Movies"},
                        {"Id": "f2", "Name": "Kids"},
                        {"Id": "f3", "Name": "Docs"},
                    ]
                }
            )
        sorts.append((params.get("SortBy"), params.get("SortOrder")))
        parent = params.get("ParentId", "all")
        return SimpleNamespace(
            json=lambda: {
                "Items": [
                    {"Id": f"{parent}-old", "PremiereDate": "2020-01-01T00:00:00Z"},
                    {"Id": f"{parent}-new", "PremiereDate": "2024-06-01T00:00:00Z"},
                    {"Id": f"{parent}-undated"},
                    {"Id": f"{parent}-future", "PremiereDate": "2999-01-01T00:00:00Z"},
                ]
            }
        )

    client.get = get
    with app.app_context():
        everything = client.get_movie_posters(limit=5)
        scoped = client.get_movie_posters(limit=5, library_names={"movies", "DOCS"})

    # Newest release first, asked of the server.
    assert set(sorts) == {("PremiereDate", "Descending")}
    # Unscoped: one request with no ParentId; undated and unreleased left out.
    assert len(everything) == 2
    assert ("/Items", None) in asked
    # Scoped: one request per picked library only (Kids is not asked), two items each.
    parents = [p for path, p in asked if path == "/Items" and p]
    assert sorted(parents) == ["f1", "f3"]
    assert len(scoped) == 4
    assert scoped != everything
    for url in everything + scoped:
        assert "undated" not in url
        assert "future" not in url


def _disabled_library_setup():
    server = MediaServer(
        name="Plex", server_type="plex", url="http://plex", api_key="k"
    )
    db.session.add(server)
    db.session.flush()
    db.session.add_all(
        [
            Library(external_id="1", name="Movies", server_id=server.id),
            Library(
                external_id="2", name="Archive", server_id=server.id, enabled=False
            ),
        ]
    )
    db.session.add(Settings(key="cinema_posters_source", value=""))
    open_inv = Invitation(code="OPENDIS1", used=False)
    open_inv.servers.append(server)
    picks_disabled = Invitation(code="PICKDIS1", used=False)
    picks_disabled.servers.append(server)
    picks_disabled.libraries.append(
        Library.query.filter_by(name="Archive", server_id=server.id).one()
    )
    db.session.add_all([open_inv, picks_disabled])
    db.session.commit()
    return server


@pytest.fixture
def plex_with_a_disabled_library(app, session, monkeypatch):
    """A real PlexClient over fake sections: Movies is enabled, Archive is left out
    of Wizarr. Archive holds the newest movie, so a leak would show first."""
    app.config.pop("POSTER_CACHE", None)
    sections = [
        _Section("Movies", "movie", [_movie("m-1", 50)]),
        _Section("Archive", "movie", [_movie("archive-secret", 1)]),
    ]
    monkeypatch.setattr(
        "app.services.media.service.get_client_for_media_server",
        lambda _server: _plex(sections),
    )
    _disabled_library_setup()
    yield
    app.config.pop("POSTER_CACHE", None)


def test_an_unrestricted_invite_gets_no_posters_from_a_disabled_library(
    client, plex_with_a_disabled_library
):
    posters = client.get("/cinema-posters?code=OPENDIS1").get_json()

    assert posters == ["proxy:/thumb/m-1"]
    assert "archive-secret" not in str(posters)


def test_no_code_gets_no_posters_from_a_disabled_library(
    client, plex_with_a_disabled_library
):
    posters = client.get("/cinema-posters").get_json()

    assert posters == ["proxy:/thumb/m-1"]


def test_an_invite_that_picked_a_disabled_library_gets_nothing_from_it(
    client, plex_with_a_disabled_library
):
    assert client.get("/cinema-posters?code=PICKDIS1").get_json() == []


def test_a_server_whose_libraries_are_all_disabled_gives_no_posters(
    client, route, session
):
    server = MediaServer(
        name="Plex", server_type="plex", url="http://plex", api_key="k"
    )
    db.session.add(server)
    db.session.flush()
    db.session.add(
        Library(external_id="1", name="Archive", server_id=server.id, enabled=False)
    )
    db.session.commit()

    assert client.get("/cinema-posters").get_json() == []
    assert _Recorder.calls == []
