"""Subsonic auth salts come from the secrets module.

The Subsonic token is md5(password + salt). The salt is sent in clear next to
the token, so it does not have to be secret, but it must not repeat. Python's
``random`` module is a seeded, predictable generator that the whole process
shares, so a salt from it can repeat.
"""

import random

from app.models import MediaServer
from app.services.media.navidrome import NavidromeClient


def _two_salts_after_the_same_seed(make_salt):
    random.seed(1234)
    first = make_salt()
    random.seed(1234)
    second = make_salt()
    return first, second


def test_navidrome_client_salt_does_not_come_from_random(app):
    client = NavidromeClient(
        media_server=MediaServer(
            name="nd", server_type="navidrome", url="http://nd.lan", api_key="pw"
        )
    )

    def make_salt():
        return client._generate_auth_params()["s"]

    first, second = _two_salts_after_the_same_seed(make_salt)

    assert first != second
    assert len(first) >= 16
