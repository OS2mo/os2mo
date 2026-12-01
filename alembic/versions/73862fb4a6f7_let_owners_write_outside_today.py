# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
"""Let owners write what they own outside of today

The owner rules looked up the written entity, and its path to what is owned,
with the filters' default validity: now. An owner could therefore not write
anything that only exists in the past or the future, e.g. update a unit created
to start next year.

The filters of the written entity, and of its path to the owned unit or person,
now span all of time. The owner filter is left as is: the caller must still own
the entity today.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "73862fb4a6f7"
down_revision: str | Sequence[str] | None = "293b84ba7e28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER_UUID = "de1e6a7e-9bac-5eed-0000-006f776e6572"

ALL_OF_TIME = '"from_date": null, "to_date": null, '

# The undated filters written by the templates of 4b2d9e7a1c36. Every `{` in
# them opens a filter, which is dated by putting ALL_OF_TIME right after it.
UNDATED_FILTERS = [
    # org_unit(): the unit and its ancestors
    '"filter": {"descendant": {"uuids": [',
    # person(), detail_org_unit(), detail_person() and check_parent(): the entity
    '"filter": {"uuids": [',
    # detail_org_unit(): the unit of the detail, and its ancestors
    '"org_unit": {\n            "ancestor": {"owner": owner_filter}',
    # detail_person(): the person of the detail
    '"employee": {"owner": owner_filter}',
    # check_parent(): the unit being moved
    '"child": {"uuids": [',
]


policy_write_rule = sa.table(
    "policy_write_rule",
    sa.column("condition", sa.Text),
    sa.column("policy_fk", sa.Uuid),
)


def upgrade() -> None:
    condition = policy_write_rule.c.condition
    for undated in UNDATED_FILTERS:
        dated = undated.replace("{", "{" + ALL_OF_TIME)
        condition = sa.func.replace(condition, undated, dated)
    op.execute(
        policy_write_rule.update()
        .where(policy_write_rule.c.policy_fk == OWNER_UUID)
        .values(condition=condition)
    )


def downgrade() -> None:
    op.execute(
        policy_write_rule.update()
        .where(policy_write_rule.c.policy_fk == OWNER_UUID)
        .values(
            condition=sa.func.replace(policy_write_rule.c.condition, ALL_OF_TIME, "")
        )
    )
