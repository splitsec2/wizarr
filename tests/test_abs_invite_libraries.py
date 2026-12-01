"""An Audiobookshelf account made for an invite gets the invite's libraries,
whichever path creates it: the ABS join page or the password step that follows
the Plex sign-in on a Plex + Audiobookshelf invite (which used to leave the
account with no libraries at all)."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch

import pytest

from app.extensions import db
from app.models import AdminAccount, Invitation, Library, MediaServer, Settings
from app.services.media import plex as plex_service
from app.services.media.audiobookshelf import AudiobookshelfClient
from tests.test_invite_password_step import FakePlexAccount, FakePlexClient, NoThread


class _Recorder:
    def __init__(self, server_id):
        self.server_id = server_id
        self.granted = None

    def _set_specific_libraries(self, user_id, lib_ids, allow_downloads=True):
        self.granted = (user_id, lib_ids, allow_downloads)


def _grant(server_id, invitation, allow_downloads=True):
    fake = _Recorder(server_id)
    AudiobookshelfClient.grant_invite_libraries(
        cast(Any, fake), "u1", invitation, allow_downloads
    )
    return fake.granted


def _abs_server(session, n_libraries=3):
    server = MediaServer(name="ABS", server_type="audiobookshelf", url="http://abs")
    session.add(server)
    session.flush()
    libs = [
        Library(external_id=f"lib{i}", name=f"L{i}", server_id=server.id, enabled=True)
        for i in range(n_libraries)
    ]
    session.add_all(libs)
    session.commit()
    return server, libs


def test_picked_libraries_are_granted(session):
    server, libs = _abs_server(session)
    invite = SimpleNamespace(libraries=libs[:2])
    assert _grant(server.id, invite) == ("u1", ["lib0", "lib1"], True)


def test_every_library_picked_is_listed_out(session):
    server, libs = _abs_server(session)
    ids = _grant(server.id, SimpleNamespace(libraries=libs))[1]
    assert ids == ["lib0", "lib1", "lib2"]


def test_no_pick_on_this_server_lists_the_enabled_libraries(session):
    server, libs = _abs_server(session)
    session.add(
        Library(external_id="off", name="Off", server_id=server.id, enabled=False)
    )
    session.commit()
    other = Library(external_id="plexlib", name="Movies", server_id=server.id + 99)
    expected = ["lib0", "lib1", "lib2"]
    assert _grant(server.id, SimpleNamespace(libraries=[other]))[1] == expected
    assert _grant(server.id, SimpleNamespace(libraries=[]))[1] == expected


def test_no_enabled_library_grants_none(session):
    server, libs = _abs_server(session)
    for lib in libs:
        lib.enabled = False
    session.commit()
    assert _grant(server.id, SimpleNamespace(libraries=[]))[1] == []


def test_downloads_flag_is_passed_through(session):
    server, libs = _abs_server(session)
    assert _grant(server.id, SimpleNamespace(libraries=libs[:1]), False)[2] is False


class _AbsClient:
    def __init__(self):
        self.created = None
        self.granted = None

    def create_user(self, username, password, email, allow_downloads=True):
        self.created = (username, email, allow_downloads)
        return "abs-user-1"

    def grant_invite_libraries(self, user_id, invitation, allow_downloads=True):
        self.granted = (user_id, invitation.code, allow_downloads)


@pytest.fixture
def fake_plex(monkeypatch):
    monkeypatch.setattr(plex_service, "MyPlexAccount", FakePlexAccount)
    monkeypatch.setattr(plex_service, "PlexClient", FakePlexClient)
    monkeypatch.setattr(plex_service, "_invite_user", lambda *args: None)
    monkeypatch.setattr(plex_service, "_post_join_setup", lambda *args: None)
    monkeypatch.setattr(plex_service.threading, "Thread", NoThread)
    monkeypatch.setattr(plex_service, "notify", lambda *args, **kwargs: None)
    monkeypatch.setattr(FakePlexAccount, "during_next_sign_in", None)


def test_password_step_grants_the_invite_libraries(client, session, fake_plex):
    admin = AdminAccount(username="admin")
    admin.set_password("password")
    db.session.add_all([admin, Settings(key="admin_username", value="admin")])
    plex = MediaServer(
        name="Plex", server_type="plex", url="http://plex:32400", api_key="plex"
    )
    server, libs = _abs_server(session)
    invitation = Invitation(code="ABSLIBS1", used=False, allow_downloads=True)
    invitation.servers.extend([plex, server])
    invitation.libraries = libs[:1]
    db.session.add(invitation)
    db.session.commit()

    # The password step follows the Plex sign-in: the account takes the name
    # and the email of the Plex user.
    joined = client.post("/join", data={"code": "ABSLIBS1", "token": "token-listener"})
    assert joined.headers["Location"] == "/j/ABSLIBS1/password"

    abs_client = _AbsClient()
    with patch(
        "app.services.media.service.get_client_for_media_server",
        return_value=abs_client,
    ):
        response = client.post(
            "/j/ABSLIBS1/password",
            data={"password": "password123", "confirm": "password123"},
        )

    assert response.status_code == 302
    assert abs_client.created == ("listener", "listener@example.com", True)
    assert abs_client.granted == ("abs-user-1", "ABSLIBS1", True)


class _Http:
    """Just enough of the ABS client for the two permission writers."""

    API_PREFIX = "/api"

    def __init__(self, server_id, user):
        self.server_id = server_id
        self.user = user
        self.sent: dict[str, Any] = {}

    def get(self, url):
        return SimpleNamespace(
            raise_for_status=lambda: None, json=lambda: self.user, status_code=200
        )

    def get_user(self, user_id):
        return self.user

    def update_user(self, user_id, patch):
        self.sent = patch

    def patch(self, url, json):
        self.sent = json
        return SimpleNamespace(status_code=200)


def test_the_account_never_gets_the_access_all_flag(session):
    """ABS' own all-libraries flag also covers a library added later."""
    server, _libs = _abs_server(session)
    http = _Http(server.id, {"permissions": {"accessAllLibraries": True}})
    AudiobookshelfClient._set_specific_libraries(cast(Any, http), "u1", ["lib0"])
    assert http.sent["permissions"]["accessAllLibraries"] is False
    assert http.sent["librariesAccessible"] == ["lib0"]


def test_an_empty_list_means_no_libraries_not_all(session):
    server, _libs = _abs_server(session)
    http = _Http(server.id, {"permissions": {}})
    AudiobookshelfClient._set_specific_libraries(cast(Any, http), "u1", [])
    assert http.sent["permissions"]["accessAllLibraries"] is False
    assert http.sent["librariesAccessible"] == []


def test_updating_to_all_lists_the_enabled_libraries(session):
    server, _libs = _abs_server(session)
    http = _Http(server.id, {"permissions": {"accessAllLibraries": True}})
    assert AudiobookshelfClient.update_user_libraries(cast(Any, http), "u1", None)
    assert http.sent["permissions"]["accessAllLibraries"] is False
    assert http.sent["librariesAccessible"] == ["lib0", "lib1", "lib2"]
