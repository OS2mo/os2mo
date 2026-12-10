# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
"""Strawberry types describing the MO graph - Related Unit."""

from textwrap import dedent
from typing import Annotated
from uuid import UUID

import strawberry
from more_itertools import one

from mora.graphapi.gmodels.mo import OrganisationUnitRead
from mora.graphapi.gmodels.mo.details import RelatedUnitRead

from ..lazy import LazyOrganisationUnit
from ..paged import Paged
from ..resolvers import organisation_unit_resolver
from ..response import Response
from ..seed_resolver import seed_resolver
from ..validity import Validity
from .utils import gen_uuid_field_deprecation
from .utils import to_list
from .utils import to_paged_response


@strawberry.experimental.pydantic.type(
    model=RelatedUnitRead,
    description="An organisation unit relation mapping",
)
class RelatedUnit:
    @strawberry.field(description="UUID of the entity")
    async def uuid(self, root: RelatedUnitRead) -> UUID:
        return root.uuid

    @strawberry.field(
        description=dedent(
            """
        User-key of the entity.

        Usually constructed from the user-keys of our organisation units at creation time.

        Examples:
        * \"Administrative <-> Payroll\"
        * \"IT-Support <-> IT-Support`
        * \"Majora School <-> Alias School\"
        """
        )
    )
    async def user_key(self, root: RelatedUnitRead) -> str:
        return root.user_key

    @strawberry.field(
        description=dedent(
            """
            The object type.

            Always contains the string `related_units`.
            """
        ),
        deprecation_reason=dedent(
            """
            Unintentionally exposed implementation detail.
            Provides no value whatsoever.
            """
        ),
    )
    async def type(self, root: RelatedUnitRead) -> str:
        """Implemented for backwards compatability."""
        return root.type_

    @strawberry.field(
        description=dedent(
            """
            The organisation unit which `org_unit` is related to.

            A related unit relates two organisation units, neither before the other.
            Given either of them, this is the other.
            `null` if `org_unit` is not one of the related organisation units.

            Examples:
            * The relations of a unit, and the units it is related to:
            ```graphql
            query RelatedUnits($org_unit: UUID!) {
              related_units(filter: {org_unit: {uuids: [$org_unit]}}) {
                objects {
                  current {
                    other_org_unit_response(org_unit: $org_unit) {
                      current { name }
                    }
                  }
                }
              }
            }
            ```
            """
        ),
    )
    async def other_org_unit_response(
        self,
        root: RelatedUnitRead,
        org_unit: Annotated[
            UUID,
            strawberry.argument(
                description="UUID of either related organisation unit."
            ),
        ],
    ) -> Response[LazyOrganisationUnit] | None:
        if org_unit not in root.org_unit_uuids:
            return None
        other = one(uuid for uuid in root.org_unit_uuids if uuid != org_unit)
        return Response(model=OrganisationUnitRead, uuid=other)  # type: ignore

    org_units_response: Paged[Response[LazyOrganisationUnit]] = strawberry.field(
        resolver=to_paged_response(OrganisationUnitRead)(
            seed_resolver(
                organisation_unit_resolver,
                {"uuids": lambda root: root.org_unit_uuids or []},
            )
        ),
        description=dedent(
            """
            Related organisation units.

            Examples of user-keys:
            * `["Administrative", "Payroll"]`
            * `["IT-Support", "IT-Support]`
            * `["Majora School", "Alias School"]`

            Note:
            The result list should always be of length 2, corresponding to the elements of the bijection.
            """
        ),
    )

    org_units: list[LazyOrganisationUnit] = strawberry.field(
        resolver=to_list(
            seed_resolver(
                organisation_unit_resolver,
                {"uuids": lambda root: root.org_unit_uuids or []},
            )
        ),
        description=dedent(
            """
            Related organisation units.

            Examples of user-keys:
            * `["Administrative", "Payroll"]`
            * `["IT-Support", "IT-Support]`
            * `["Majora School", "Alias School"]

            Note:
            The result list should always be of length 2, corresponding to the elements of the bijection.
            """
        ),
        deprecation_reason="Use 'org_units_response' instead. Will be removed in a future version of OS2mo.",
    )

    @strawberry.field(
        description="UUIDs of the related organisation units.",
        deprecation_reason=gen_uuid_field_deprecation("org_units"),
    )
    async def org_unit_uuids(self, root: RelatedUnitRead) -> list[UUID]:
        return root.org_unit_uuids

    validity: Validity = strawberry.auto
