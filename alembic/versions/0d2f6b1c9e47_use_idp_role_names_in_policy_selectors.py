# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
"""Use IdP role names in policy selectors"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0d2f6b1c9e47"
down_revision: str | Sequence[str] | None = "6ed3f39fc8b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Keycloak realm role name to IdP role name
ROLES = {
    "admin": "os2mo-admin",
    "owner": "os2mo-owner",
    "reader": "os2mo-reader",
    "service_api": "os2mo-service_api",
}

policy_selector = sa.table(
    "policy_selector",
    sa.column("kind", sa.Enum("role", name="policyselectorkind")),
    sa.column("value", sa.Text),
)


def rename(old: str, new: str) -> None:
    op.execute(
        policy_selector.update()
        .where(policy_selector.c.kind == "role", policy_selector.c.value == old)
        .values(value=new)
    )


def upgrade() -> None:
    for realm_role, idp_role in ROLES.items():
        rename(realm_role, idp_role)


def downgrade() -> None:
    for realm_role, idp_role in ROLES.items():
        rename(idp_role, realm_role)
