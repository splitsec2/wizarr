"""A film that sits in two libraries (HD and 4K) is one poster, and the list stays full.

The dedupe comes before the count is taken, so asking for N posters gives N
different films, each with the poster of its newest-release copy.
"""

import datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.media.plex import PlexClient
from app.services.media.utils import plex_film_key, provider_film_key

_UNSET: Any = object()


def _released(days_ago: int) -> datetime.datetime:
    today = datetime.datetime.now(datetime.UTC).replace(
        hour=0, minute=0, second=0, microsecond=0, tzinfo=None
    )
    return today - datetime.timedelta(days=days_ago)


def _film(thumb, days_ago, guid=_UNSET, title=None, year=2020):
    """A Plex movie. ``guid`` defaults to a plex:// one named after the poster."""
    return SimpleNamespace(
        thumb=f"/thumb/{thumb}",
        originallyAvailableAt=_released(days_ago),
        guid=f"plex://movie/{thumb}" if guid is _UNSET else guid,
        title=title or thumb,
        year=year,
        ratingKey=thumb,
    )


class _Section:
    def __init__(self, title, films):
        self.title = title
        self.type = "movie"
        self.films = films

    def search(self, sort=None, maxresults=None):
        newest = sorted(self.films, key=lambda m: m.originallyAvailableAt, reverse=True)
        return newest[:maxresults]


def _plex(sections):
    client: Any = PlexClient.__new__(PlexClient)
    client.url = "http://plex.local"
    client._server = SimpleNamespace(library=SimpleNamespace(sections=lambda: sections))
    client._poster_key = lambda movie: movie.thumb
    client._small_image_url = lambda key: key
    client.generate_image_proxy_url = lambda url: f"proxy:{url}"
    return client


def test_a_film_in_two_libraries_shows_once_with_its_newest_copys_poster():
    hd = _Section("HD", [_film("hd", 10, guid="plex://movie/abc", title="Dune")])
    uhd = _Section("4K", [_film("uhd", 8, guid="plex://movie/abc", title="Dune")])

    assert _plex([hd, uhd]).get_movie_posters(limit=10) == ["proxy:/thumb/uhd"]


def test_the_same_film_with_the_same_release_date_still_shows_once():
    hd = _Section("HD", [_film("hd", 5, guid="plex://movie/abc")])
    uhd = _Section("4K", [_film("uhd", 5, guid="plex://movie/abc")])

    assert len(_plex([hd, uhd]).get_movie_posters(limit=10)) == 1


def test_two_different_films_are_both_kept():
    hd = _Section("HD", [_film("a", 5, guid="plex://movie/a")])
    uhd = _Section("4K", [_film("b", 6, guid="plex://movie/b")])

    assert _plex([hd, uhd]).get_movie_posters(limit=10) == [
        "proxy:/thumb/a",
        "proxy:/thumb/b",
    ]


@pytest.mark.parametrize("guid", [None, "", "local://12345"])
def test_a_film_without_a_usable_guid_is_matched_by_title_and_year(guid):
    hd = _Section("HD", [_film("hd", 10, guid=guid, title="Dune", year=2021)])
    uhd = _Section("4K", [_film("uhd", 8, guid=guid, title=" dune ", year=2021)])

    assert _plex([hd, uhd]).get_movie_posters(limit=10) == ["proxy:/thumb/uhd"]


def test_title_and_year_keep_apart_a_remake_with_the_same_title():
    hd = _Section("HD", [_film("old", 10, guid=None, title="Dune", year=1984)])
    uhd = _Section("4K", [_film("new", 8, guid=None, title="Dune", year=2021)])

    assert len(_plex([hd, uhd]).get_movie_posters(limit=10)) == 2


def test_local_guids_of_different_films_do_not_collapse():
    hd = _Section("HD", [_film("a", 10, guid="local://1", title="A")])
    uhd = _Section("4K", [_film("b", 8, guid="local://1", title="B")])

    assert len(_plex([hd, uhd]).get_movie_posters(limit=10)) == 2


def test_films_with_no_title_and_no_guid_are_not_merged():
    hd = _Section("HD", [_film("a", 10, guid=None, title="")])
    hd.films[0].title = ""
    uhd = _Section("4K", [_film("b", 8, guid=None, title="")])
    uhd.films[0].title = ""

    assert len(_plex([hd, uhd]).get_movie_posters(limit=10)) == 2


def test_the_list_stays_full_when_every_film_is_in_both_libraries():
    names = [f"f{i}" for i in range(1, 9)]
    hd = _Section(
        "HD",
        [_film(f"hd-{n}", i, guid=f"plex://movie/{n}") for i, n in enumerate(names, 1)],
    )
    uhd = _Section(
        "4K",
        [
            _film(f"uhd-{n}", i, guid=f"plex://movie/{n}")
            for i, n in enumerate(names, 1)
        ],
    )

    posters = _plex([hd, uhd]).get_movie_posters(limit=4)

    # Four different films, not the two newest films twice over.
    assert len(posters) == 4
    assert len(set(posters)) == 4
    assert posters == [f"proxy:/thumb/hd-f{i}" for i in range(1, 5)] or posters == [
        f"proxy:/thumb/uhd-f{i}" for i in range(1, 5)
    ]


def test_the_list_reaches_the_count_across_overlapping_libraries():
    """HD holds f1..f6; 4K holds f1..f3 again plus its own g1..g3."""
    hd = _Section(
        "HD", [_film(f"f{i}", i, guid=f"plex://movie/f{i}") for i in range(1, 7)]
    )
    uhd = _Section(
        "4K",
        [_film(f"u{i}", i, guid=f"plex://movie/f{i}") for i in range(1, 4)]
        + [_film(f"g{i}", 10 + i, guid=f"plex://movie/g{i}") for i in range(1, 4)],
    )

    posters = _plex([hd, uhd]).get_movie_posters(limit=6)

    assert len(posters) == 6
    assert len(set(posters)) == 6


@pytest.mark.parametrize(
    ("movie", "expected"),
    [
        (SimpleNamespace(guid="plex://movie/x", title="T", year=1), "plex://movie/x"),
        (SimpleNamespace(guid="local://9", title="T", year=1), "title:t|1"),
        (SimpleNamespace(title="T", year=None), "title:t|"),
        (SimpleNamespace(guid=None, title=None, ratingKey=77), "id:77"),
    ],
)
def test_plex_film_key(movie, expected):
    assert plex_film_key(movie) == expected


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        ({"ProviderIds": {"Tmdb": "603", "Imdb": "tt1"}, "Name": "X"}, "tmdb:603"),
        ({"ProviderIds": {"tmdb": "603"}}, "tmdb:603"),
        ({"ProviderIds": {"Imdb": "tt1"}, "Name": "X"}, "imdb:tt1"),
        (
            {
                "ProviderIds": {"Tvdb": "5"},
                "Name": "The Matrix",
                "ProductionYear": 1999,
            },
            "title:the matrix|1999",
        ),
        ({"Name": "A", "Id": "7"}, "title:a|"),
        ({"Id": "7"}, "id:7"),
        ({"ProviderIds": None, "Id": "8"}, "id:8"),
    ],
)
def test_provider_film_key(item, expected):
    assert provider_film_key(item) == expected


@pytest.mark.parametrize("cls_name", ["JellyfinClient", "EmbyClient"])
def test_jellyfin_and_emby_show_a_film_in_two_libraries_once(app, cls_name):
    from app.services.media import emby, jellyfin

    cls = getattr(jellyfin if cls_name == "JellyfinClient" else emby, cls_name)
    client: Any = cls.__new__(cls)
    client.url = "http://media.local"
    client.token = "k"
    client.server_id = None
    client.generate_image_proxy_url = lambda url: url
    fields: list[str] = []

    def film(item_id, premiere, **extra):
        return {"Id": item_id, "PremiereDate": f"{premiere}T00:00:00Z", **extra}

    shelves = {
        "hd": [
            film("hd-dune", "2024-03-01", ProviderIds={"Tmdb": "1"}),
            film("hd-matrix", "2024-02-01", ProviderIds={"Imdb": "tt2"}),
            film("hd-plain", "2024-01-01", Name="Plain", ProductionYear=2024),
            film("hd-other", "2023-01-01", ProviderIds={"Tmdb": "9"}),
        ],
        "uhd": [
            film("uhd-dune", "2024-03-05", ProviderIds={"Tmdb": "1"}),
            film("uhd-matrix", "2024-02-02", ProviderIds={"Imdb": "tt2"}),
            film("uhd-plain", "2024-01-03", Name="plain", ProductionYear=2024),
            film("uhd-extra", "2022-01-01", ProviderIds={"Tmdb": "10"}),
        ],
    }

    def get(path, params=None, **_kw):
        params = params or {}
        if path == "/Library/MediaFolders":
            return SimpleNamespace(
                json=lambda: {
                    "Items": [{"Id": "hd", "Name": "HD"}, {"Id": "uhd", "Name": "4K"}]
                }
            )
        fields.append(params["Fields"])
        return SimpleNamespace(json=lambda: {"Items": shelves[params["ParentId"]]})

    client.get = get
    with app.app_context():
        posters = client.get_movie_posters(limit=5, library_names={"hd", "4k"})

    ids = [p.split("/Items/")[1].split("/")[0] for p in posters]
    # Each film once, each with its newest-release copy; the fifth slot is filled.
    assert ids == ["uhd-dune", "uhd-matrix", "uhd-plain", "hd-other", "uhd-extra"]
    assert all("ProviderIds" in f for f in fields)
