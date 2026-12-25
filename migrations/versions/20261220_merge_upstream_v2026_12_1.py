"""Merge the fork's head with upstream's v2026.12.1 head.

Revision ID: 20261220_merge_upstream_v2026_12_1
Revises: 20261201_merge_upstream_v2026_12, 20261220_scrub_artwork_creds
Create Date: 2026-12-24
"""

revision = "20261220_merge_upstream_v2026_12_1"
down_revision = (
    "20261201_merge_upstream_v2026_12",
    "20261220_scrub_artwork_creds",
)
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
