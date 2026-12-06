"""Each selected library gives an equal share of its newest films.

A library that runs short (it is small, or its copy of a film belongs to another
library) is refilled from what the others have left, the total never goes over the
count, and a film that is in two libraries counts once.
"""

import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.media.plex import PlexClient
from app.services.media.utils import fair_share

_NOW = datetime.datetime.now(datetime.UTC).replace(tzinfo=None, microsecond=0)


def _film(thumb, hours_ago, guid=None):
    """A Plex movie released ``hours_ago`` hours before now (all in the past)."""
    return SimpleNamespace(
        thumb=f"/thumb/{thumb}",
        originallyAvailableAt=_NOW - datetime.timedelta(days=1, hours=hours_ago),
        guid=guid or f"plex://movie/{thumb}",
        title=thumb,
        year=2020,
    )


class _Section:
    def __init__(self, title, films):
        self.title = title
        self.type = "movie"
        self.films = films
        self.asked: list[Any] = []

    def search(self, sort=None, maxresults=None):
        self.asked.append((sort, maxresults))
        newest = sorted(self.films, key=lambda m: m.originallyAvailableAt, reverse=True)
        return newest[:maxresults]


def _plex(sections):
    client: Any = PlexClient.__new__(PlexClient)
    client.url = "http://plex.local"
    client._server = SimpleNamespace(library=SimpleNamespace(sections=lambda: sections))
    client._poster_key = lambda movie: movie.thumb
    client._small_image_url = lambda key: key
    client.generate_image_proxy_url = lambda url: url
    return client


def _shelf(prefix, count, offset=0):
    """``count`` films, newest first, spaced a day apart (hours differ per library)."""
    return [_film(f"{prefix}{i}", offset + i * 24) for i in range(1, count + 1)]


def _names(posters):
    return [p.removeprefix("/thumb/") for p in posters]


def test_each_library_gives_an_equal_share():
    a, b, c = (
        _Section(t, _shelf(t, 10, off)) for t, off in (("a", 0), ("b", 1), ("c", 2))
    )

    posters = _names(_plex([a, b, c]).get_movie_posters(limit=12))

    assert len(posters) == 12
    for prefix in "abc":
        assert sorted(p for p in posters if p.startswith(prefix)) == sorted(
            f"{prefix}{i}" for i in range(1, 5)
        )


def test_a_short_library_is_refilled_from_the_others():
    a = _Section("a", _shelf("a", 10, 0))
    b = _Section("b", _shelf("b", 2, 1))
    c = _Section("c", _shelf("c", 10, 2))

    posters = _names(_plex([a, b, c]).get_movie_posters(limit=12))

    assert len(posters) == 12
    assert {"b1", "b2"} <= set(posters)
    # The shortfall of two comes from the next-newest the others have left (their 5th).
    assert {"a5", "c5"} <= set(posters)
    assert not {"a6", "c6"} & set(posters)


def test_a_film_in_two_libraries_counts_once_and_the_shortfall_is_refilled():
    shared = [("dup1", "plex://movie/d1"), ("dup2", "plex://movie/d2")]
    # The 4K library's copies are a little newer, so they own the films.
    a = _Section(
        "a",
        [_film(t, 30 + i * 24, g) for i, (t, g) in enumerate(shared)]
        + _shelf("a", 10, 100),
    )
    b = _Section(
        "b",
        [_film(f"{t}-4k", 10 + i * 24, g) for i, (t, g) in enumerate(shared)]
        + _shelf("b", 10, 101),
    )

    posters = _names(_plex([a, b]).get_movie_posters(limit=8))

    assert len(posters) == 8
    assert len(set(posters)) == 8
    assert "dup1-4k" in posters
    assert "dup2-4k" in posters
    assert "dup1" not in posters
    assert "dup2" not in posters


def test_the_total_never_goes_over_the_count():
    a, b, c = (
        _Section(t, _shelf(t, 10, off)) for t, off in (("a", 0), ("b", 1), ("c", 2))
    )

    posters = _names(_plex([a, b, c]).get_movie_posters(limit=10))

    # ceil(10 / 3) = 4 each is 12; the two oldest of those are dropped.
    assert len(posters) == 10
    expected = sorted(
        [f"{p}{i}" for p in "abc" for i in range(1, 5)],
        key=lambda n: {"a": 0, "b": 1, "c": 2}[n[0]] + int(n[1:]) * 24,
    )[:10]
    assert sorted(posters) == sorted(expected)


def test_one_library_alone_gives_its_newest():
    a = _Section("a", _shelf("a", 20))

    assert _names(_plex([a]).get_movie_posters(limit=5)) == [
        f"a{i}" for i in range(1, 6)
    ]


def test_fewer_films_than_the_count_gives_them_all_once():
    a = _Section("a", _shelf("a", 3))
    b = _Section("b", _shelf("b", 2, 1))

    assert len(_plex([a, b]).get_movie_posters(limit=90)) == 5


def test_each_library_is_asked_for_twice_the_count():
    a, b = _Section("a", _shelf("a", 3)), _Section("b", _shelf("b", 3, 1))

    _plex([a, b]).get_movie_posters(limit=90)

    assert a.asked == [("originallyAvailableAt:desc", 180)]
    assert b.asked == [("originallyAvailableAt:desc", 180)]


def test_fair_share_with_no_libraries_is_empty():
    assert fair_share([], 10, lambda i: i, lambda i: i) == []


def test_fair_share_keeps_a_repeat_inside_one_library_once():
    shelf = [{"k": "x", "d": 3}, {"k": "x", "d": 2}, {"k": "y", "d": 1}]

    out = fair_share([shelf], 10, lambda i: i["k"], lambda i: i["d"])

    assert [i["d"] for i in out] == [3, 1]


@pytest.mark.parametrize("cls_name", ["JellyfinClient", "EmbyClient"])
def test_jellyfin_and_emby_share_equally_and_refill(app, cls_name):
    from app.services.media import emby, jellyfin

    cls = getattr(jellyfin if cls_name == "JellyfinClient" else emby, cls_name)
    client: Any = cls.__new__(cls)
    client.url = "http://media.local"
    client.token = "k"
    client.server_id = None
    client.generate_image_proxy_url = lambda url: url

    def film(item_id, day):
        return {
            "Id": item_id,
            "ProviderIds": {"Tmdb": item_id},
            "PremiereDate": f"2024-01-{day:02d}T00:00:00Z",
        }

    shelves = {
        "big": [film(f"big{d}", d) for d in range(28, 18, -1)],
        "small": [film("small1", 5), film("small2", 4)],
    }

    def get(path, params=None, **_kw):
        if path == "/Library/MediaFolders":
            return SimpleNamespace(
                json=lambda: {
                    "Items": [
                        {"Id": "big", "Name": "Big"},
                        {"Id": "small", "Name": "Small"},
                    ]
                }
            )
        return SimpleNamespace(
            json=lambda: {"Items": shelves[(params or {})["ParentId"]]}
        )

    client.get = get
    with app.app_context():
        posters = client.get_movie_posters(limit=6, library_names={"big", "small"})

    ids = sorted(p.split("/Items/")[1].split("/")[0] for p in posters)
    # Share 3 each; Small has only 2, so Big fills the sixth slot with its 4th newest.
    assert ids == sorted(["small1", "small2", "big28", "big27", "big26", "big25"])
