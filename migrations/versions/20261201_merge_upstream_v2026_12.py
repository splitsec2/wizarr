"""Join upstream's v2026.12.0 admin session migrations with the fork's line.

Upstream added 20261201_clear_legacy_admin_password and 20261201_admin_session_token
after 20261013_plex_invite_restrictions; the fork's line continues from
20261017_merge_plex_restrictions. This revision has both heads as parents, so a
database on either branch upgrades to one head; nothing changes here.

Revision ID: 20261201_merge_upstream_v2026_12
Revises: 20261017_merge_plex_restrictions, 20261201_admin_session_token
Create Date: 2026-12-01 18:00:00.000000
"""

revision = "20261201_merge_upstream_v2026_12"
down_revision = ("20261017_merge_plex_restrictions", "20261201_admin_session_token")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
