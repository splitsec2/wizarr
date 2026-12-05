"""Settings > General "Join Page Posters" (cinema_posters_source) and the invite pages.

Any choice but "Icons only" makes every page that includes the backdrop ask
/cinema-posters for its own invite code and keep the icon rows underneath, so a failed
or empty answer leaves icons, never empty tiles. "Icons only" calls nothing.
"""

import re

import pytest

from app.extensions import db
from app.models import AdminAccount, Settings
from app.services import invite_backdrop as backdrop
from tests.test_invite_steps import _invite, _server, setup_done  # noqa: F401

pytestmark = pytest.mark.usefixtures("setup_done")

PAGES = ["/welcome", "/steps/plex"]
POSTER_CHOICES = [None, "", "invite", "1"]  # default, first server, invite, a server id


def _source(value):
    db.session.add(Settings(key=backdrop.SOURCE_KEY, value=value))
    db.session.commit()


def _page(client, path, code="POSTER123"):
    return client.get(f"/j/{code}{path}").get_data(as_text=True)


@pytest.fixture
def plex_invite():
    return _invite(_server("TimeVortex", "plex"), code="POSTER123")


@pytest.mark.parametrize("path", PAGES)
def test_icons_only_means_no_page_calls_cinema_posters(client, plex_invite, path):
    _source("icons")

    html = _page(client, path)

    assert "cinema-posters" not in html
    assert "invite-posters" not in html
    assert "invite-icons-row" in html


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("choice", POSTER_CHOICES)
def test_every_other_choice_asks_for_this_invites_code(
    client, plex_invite, path, choice
):
    if choice is not None:
        _source(choice)

    html = _page(client, path)

    assert 'data-code="POSTER123"' in html
    assert '"/cinema-posters?code="' in html
    assert "encodeURIComponent" in html


@pytest.mark.parametrize("choice", [None, "", "invite", "icons", "ICONS"])
def test_mode_follows_the_choice(choice):
    if choice is not None:
        _source(choice)

    expected = backdrop.ICONS if choice in ("icons", "ICONS") else backdrop.POSTERS
    assert backdrop.background_mode() == expected


def test_posters_keep_the_icon_rows_as_the_fallback(client, plex_invite):
    html = _page(client, "/welcome")

    assert 'id="invite-icons"' in html
    assert "invite-icons-row" in html
    layer = re.search(r'<div id="invite-posters"[^>]*>', html, re.S)
    assert layer and " hidden" in layer.group(0)
    assert 'class="invite-poster"' not in html


def test_posters_are_only_shown_after_an_image_loaded(client, plex_invite):
    """Tiles come only from urls that loaded; a failed fetch, an empty list or no
    image loading each end without touching the icons."""
    html = _page(client, "/welcome")

    assert "loaded = loaded.filter(Boolean)" in html
    assert "if (loaded.length) show(shuffled(loaded, Math.random))" in html
    assert "if (!Array.isArray(urls) || !urls.length) return;" in html
    assert "return r.ok ? r.json() : []" in html
    assert ".catch(function () {})" in html
    assert html.count("icons.hidden = true") == 1


def test_a_page_with_no_invite_code_asks_for_nothing():
    assert backdrop.poster_code(None, None) is None
    assert backdrop.poster_code(None, "") is None


def test_poster_code_follows_the_choice(plex_invite):
    assert backdrop.poster_code(plex_invite, None) == "POSTER123"
    assert backdrop.poster_code(None, "ABC") == "ABC"
    _source("icons")

    assert backdrop.poster_code(plex_invite, None) is None
    assert backdrop.poster_code(None, "ABC") is None


def test_an_invite_with_no_themed_server_still_asks_for_posters(client):
    _invite(_server("Games", "romm"), code="POSTER123")

    html = _page(client, "/welcome")

    assert 'data-code="POSTER123"' in html
    assert "invite-icons-row" not in html


def _general(client, session):
    admin = AdminAccount(username="testadmin")
    admin.set_password("TestPass123")
    session.add(admin)
    session.commit()
    client.post("/login", data={"username": "testadmin", "password": "TestPass123"})
    return client.get("/settings/general", headers={"HX-Request": "true"})


def test_join_page_posters_has_a_fourth_icons_only_choice(client, session):
    _server("TimeVortex", "plex")
    db.session.commit()
    html = _general(client, session).get_data(as_text=True)

    select = re.search(
        r'<select[^>]*name="cinema_posters_source".*?</select>', html, re.S
    )
    assert select
    options = re.findall(r'<option[^>]*value="([^"]*)"', select.group(0))
    assert options[:3] == ["", "invite", "icons"]
    assert ">Icons only<" in select.group(0)
    assert "invite_page_background" not in html


def test_icons_only_is_saved(app, client, session):
    _general(client, session)
    app.config["WTF_CSRF_ENABLED"] = False
    form = {"server_name": "Wizarr", "cinema_posters_source": "icons"}

    resp = client.post("/settings/general", data=form, headers={"HX-Request": "true"})

    assert resp.status_code == 200
    assert backdrop.background_mode() == backdrop.ICONS


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("choice", [None, "invite", "icons"])
def test_the_shell_overlay_has_a_hook_in_every_mode(client, plex_invite, path, choice):
    """The poster tint switches the shell's green overlay off by its class; the class
    changes nothing visible, so icons and empty lists look as before."""
    if choice is not None:
        _source(choice)

    html = _page(client, path)

    assert 'class="invite-overlay absolute inset-0' in html


def test_the_poster_layer_carries_its_own_tint_and_dark_centre(client, plex_invite):
    html = _page(client, "/welcome")

    assert '<div class="invite-posters-shade">' in html
    assert ".invite-posters-on .invite-overlay { opacity: 0; }" in html
    assert 'classList.add("invite-posters-on")' in html
    # Only the show() path adds it, so a failed fetch or [] never dims the overlay.
    assert html.count('invite-posters-on")') == 1


def test_icons_only_ships_none_of_the_poster_styles(client, plex_invite):
    _source("icons")

    html = _page(client, "/welcome")

    assert "invite-posters-shade" not in html
    assert "invite-posters-on" not in html
