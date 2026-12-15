# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
from __future__ import annotations

from datetime import datetime
from textwrap import dedent
from typing import Any
from uuid import UUID

import strawberry
from strawberry import UNSET

from mora.graphapi.models import FileStore
from mora.util import CPR


def gen_filter_string(title: str, key: str) -> str:
    return dedent(
        f"""\
        {title} filter limiting which entries are returned.
        """
    ) + gen_filter_table(key)


def gen_filter_table(key: str) -> str:
    return dedent(
        f"""\

        | `{key}`      | Elements returned                            |
        |--------------|----------------------------------------------|
        | not provided | All                                          |
        | `null`       | All                                          |
        | `[]`         | None                                         |
        | `"x"`        | `["x"]` or `[]` (`*`)                        |
        | `["x", "y"]` | `["x", "y"]`, `["x"]`, `["y"]` or `[]` (`*`) |

        `*`: Elements returned depends on which elements were found.
        """
    )


@strawberry.input
class BaseFilter:
    uuids: list[UUID] | None = strawberry.field(
        default=None, description=gen_filter_string("UUID", "uuids")
    )
    user_keys: list[str] | None = strawberry.field(
        default=None, description=gen_filter_string("User-key", "user_keys")
    )

    from_date: datetime | None = strawberry.field(
        default=UNSET,
        description="Limit the elements returned by their starting validity.",
    )
    to_date: datetime | None = strawberry.field(
        default=UNSET,
        description="Limit the elements returned by their ending validity.",
    )
    registration_time: datetime | None = strawberry.field(
        default=None,
        description="Show elements as they were at the provided registration time",
    )


@strawberry.input
class EmployeeFiltered:
    employee: EmployeeFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Employee filter limiting which entries are returned.
            """
        ),
    )
    employees: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Employee UUID", "employees"),
        deprecation_reason="Replaced by the 'employee' filter",
    )


@strawberry.input
class OrganisationUnitFiltered:
    org_unit: OrganisationUnitFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Organisation Unit filter limiting which entries are returned.
            """
        ),
    )
    org_units: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Organisational Unit UUID", "org_units"),
        deprecation_reason="Replaced by the 'org_unit' filter",
    )


@strawberry.input(description="Address filter.")
class AddressFilter(BaseFilter, EmployeeFiltered, OrganisationUnitFiltered):
    registration: AddressRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    address_type: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Address type filter limiting which entries are returned.
            """
        ),
    )
    address_types: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Address type UUID", "address_types"),
        deprecation_reason="Replaced by the 'address_type' filter",
    )
    address_type_user_keys: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string(
            "Address type user-key", "address_type_user_keys"
        ),
        deprecation_reason="Replaced by the 'address_type' filter",
    )

    engagement: EngagementFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Engagement filter limiting which entries are returned.
            """
        ),
    )
    engagements: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Engagement UUID", "engagements"),
        deprecation_reason="Replaced by the 'engagement' filter",
    )

    ituser: ITUserFilter | None = strawberry.field(
        default=None,
        description="ITUser filter limiting which entries are returned.",
    )

    visibility: ClassFilter | None = strawberry.field(
        default=None,
        description="Visibility filter limiting which entries are returned.",
    )

    not_: AddressFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Addresses matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Association filter.")
class AssociationFilter(BaseFilter, EmployeeFiltered, OrganisationUnitFiltered):
    registration: AssociationRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    association_type: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Address type filter limiting which entries are returned.
            """
        ),
    )
    association_types: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Association type UUID", "association_types"),
        deprecation_reason="Replaced by the 'association_type' filter",
    )
    association_type_user_keys: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string(
            "Association type user-key", "association_type_user_keys"
        ),
        deprecation_reason="Replaced by the 'association_type' filter",
    )
    it_association: bool | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Query for either IT-Associations or "normal" Associations. `None` returns all.

            This field is needed to replicate the functionality in the service API:
            `?it=1`
            """
        ),
    )

    not_: AssociationFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Associations matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Class filter.")
class ClassFilter(BaseFilter):
    registration: ClassRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    name: list[str] | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Name filter finding exact matches by name.
            """
        ),
    )

    facet: FacetFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Facet filter limiting which entries are returned.
            """
        ),
    )
    facets: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Facet UUID", "facets"),
        deprecation_reason="Replaced by the 'facet' filter",
    )
    facet_user_keys: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Facet user-key", "facet_user_keys"),
        deprecation_reason="Replaced by the 'facet' filter",
    )

    parent: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Parent filter limiting which entries are returned.
            """
        ),
    )
    parents: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Parent UUID", "parents"),
        deprecation_reason="Replaced by the 'parent' filter",
    )
    parent_user_keys: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Parent user-key", "parent_user_keys"),
        deprecation_reason="Replaced by the 'parent' filter",
    )

    it_system: ITSystemFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            IT-System filter limiting which entries are returned.
            """
        ),
    )

    owner: ClassOwnerFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Owner filter limiting which entries are returned.
            """
        ),
    )

    scope: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Scope", "scope"),
    )

    not_: ClassFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Classes matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Configuration filter.")
class ConfigurationFilter:
    identifiers: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Key", "identifiers"),
    )


@strawberry.input(description="Employee filter.")
class EmployeeFilter(BaseFilter):
    registration: EmployeeRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    query: str | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Free text search.

            Does best effort lookup to find entities matching the query string.
            No quarantees are given w.r.t. the entries returned.
            """
        ),
    )
    cpr_numbers: list[CPR] | None = strawberry.field(
        default=None, description=gen_filter_string("CPR number", "cpr_numbers")
    )

    owner: OwnerFilter | None = strawberry.field(
        default=None,
        description="Owner filter limiting which entries are returned.",
    )

    ituser: ITUserFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            IT-user filter limiting which entries are returned.

            Set to `null` to only return employees without any IT-users.
            """
        ),
    )

    manager_role: ManagerFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Manager role filter limiting which entries are returned.

            Returns the employees holding the matching managerial roles, i.e.
            the managers themselves, not the employees they manage.

            Set to `null` to only return employees without any managerial roles.
            """
        ),
    )

    engagement: EngagementFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Engagement filter limiting which entries are returned.

            Set to `null` to only return employees without any engagements.
            """
        ),
    )

    not_: EmployeeFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Employees matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Engagement filter.")
class EngagementFilter(BaseFilter, EmployeeFiltered, OrganisationUnitFiltered):
    registration: EngagementRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    job_function: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Job function filter limiting which entries are returned.
            """
        ),
    )

    engagement_type: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Engagement type filter limiting which entries are returned.
            """
        ),
    )

    explicit_manager: ManagerFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Explicit manager filter limiting which entries are returned.

            * Omitted (`UNSET`): no filtering on explicit manager.
            * `null`: only engagements without an explicit manager.
            * A `ManagerFilter`: only engagements whose explicit manager
              matches the nested filter.
            """
        ),
    )

    ituser: ITUserFilter | None = strawberry.field(
        default=None,
        description="ITUser filter limiting which entries are returned.",
    )

    primary: ClassFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Primary class filter limiting which entries are returned.

            Set to `null` to only return engagements without a primary class.
            """
        ),
    )

    not_: EngagementFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Engagements matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Facet filter.")
class FacetFilter(BaseFilter):
    registration: FacetRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    parent: FacetFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Parent filter limiting which entries are returned.
            """
        ),
    )
    parents: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Parent UUID", "parents"),
        deprecation_reason="Replaced by the 'parent' filter",
    )
    parent_user_keys: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Parent user-key", "parent_user_keys"),
        deprecation_reason="Replaced by the 'parent' filter",
    )

    not_: FacetFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Facets matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="File filter.")
class FileFilter:
    file_store: FileStore = strawberry.field(
        description="File Store enum deciding which file-store to fetch files from.",
    )
    file_names: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Filename", "file_names"),
    )
    file_name_contains: str | None = strawberry.field(
        default=None,
        description=gen_filter_string(
            "Case-insensitive substring of the filename",
            "file_name_contains",
        ),
    )


@strawberry.input(description="Health filter.")
class HealthFilter:
    identifiers: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string("Healthcheck identifiers", "identifiers"),
    )


@strawberry.input(description="IT system filter.")
class ITSystemFilter(BaseFilter):
    registration: ITSystemRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    not_: ITSystemFilter | None = strawberry.field(
        name="not",
        default=None,
        description="IT systems matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="IT user filter.")
class ITUserFilter(BaseFilter, EmployeeFiltered, OrganisationUnitFiltered):
    registration: ITUserRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    itsystem: ITSystemFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            ITSystem filter limiting which entries are returned.
            """
        ),
    )
    itsystem_uuids: list[UUID] | None = strawberry.field(
        default=None,
        description=gen_filter_string(
            "Only return IT users of ITSystem with these UUIDs", "itsystem_uuids"
        ),
        deprecation_reason="Replaced by the 'itsystem' filter",
    )

    engagement: EngagementFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Engagement filter limiting which entries are returned.
            """
        ),
    )

    rolebinding: RoleBindingFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Rolebinding filter limiting which entries are returned.

            Set to `null` to only return IT users without any rolebindings.
            """
        ),
    )

    external_ids: list[str] | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Only return IT users with this `external_id`.

            | `external_id` | Elements returned                            |
            |---------------|----------------------------------------------|
            | not provided  | All                                          |
            | `null`        | Only entries where `external_id` is not set  |
            | `[]`          | None                                         |
            | `"x"`         | `["x"]` or `[]` (`*`)                        |
            | `["x", "y"]`  | `["x", "y"]`, `["x"]`, `["y"]` or `[]` (`*`) |

            `*`: Elements returned depends on which elements were found.
            """
        ),
    )

    binding_types: list[str] | None = strawberry.field(
        default=None,
        description=gen_filter_string(
            "Only return IT users with this `binding_type`", "binding_type"
        ),
    )

    primary: ClassFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Primary class filter limiting which entries are returned.

            Set to `null` to only return IT users without a primary class.
            """
        ),
    )

    not_: ITUserFilter | None = strawberry.field(
        name="not",
        default=None,
        description="IT users matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="KLE filter.")
class KLEFilter(BaseFilter, OrganisationUnitFiltered):
    registration: KLERegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    not_: KLEFilter | None = strawberry.field(
        name="not",
        default=None,
        description="KLEs matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Leave filter.")
class LeaveFilter(BaseFilter, EmployeeFiltered, OrganisationUnitFiltered):
    registration: LeaveRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    not_: LeaveFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Leaves matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Manager filter.")
class ManagerFilter(BaseFilter, EmployeeFiltered, OrganisationUnitFiltered):
    registration: ManagerRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )
    engagement: EngagementFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Engagement filter limiting which entries are returned.
            """
        ),
    )

    responsibility: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Responsibility filter limiting which entries are returned.
            """
        ),
    )
    manager_type: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Manager_type filter limiting which entries are returned.
            """
        ),
    )
    exclude: EmployeeFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Employee filter for managers to exclude from the result.
            """
        ),
    )
    primary: ClassFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Primary class filter limiting which entries are returned.

            Set to `null` to only return managers without a primary class.
            """
        ),
    )

    not_: ManagerFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Managers matching the nested filter are excluded from the result.",
    )


@strawberry.input(
    description=dedent(
        """\
        Organisation unit filter.

        Consider the tree:
        ```
            root
            / \\
           l   r
          /   / \\
        ll   rl  rr
        ```
        Setting a filter to `filter=value`, yields:

        filter     | value  | result                | note           |
        -----------|--------|-----------------------|----------------|
        user_keys  | `root` | `[root]`              |                |
        user_keys  | `r`    | `[r]`                 |                |
        user_keys  | `rl`   | `[rl]`                |                |
        child      | `null` | `[ll, rl, rr]`        | Leaf nodes     |
        child      | `{}`   | `[root, l, r]`        | Inner nodes    |
        child      | `r`    | `[root]`              | Parent node    |
        child      | `rl`   | `[r]`                 | Parent node    |
        descendant | `null` | `[root,l,r,ll,rl,rr]` | All nodes      |
        descendant | `{}`   | `[root,l,r,ll,rl,rr]` | All nodes      |
        descendant | `r`    | `[root, r]`           |                |
        descendant | `rl`   | `[root, r, rl]`       |                |
        parent     | `null` | `[root]`              | Root node      |
        parent     | `{}`   | `[l,r,ll,rl,rr]`      | Non-root nodes |
        parent     | `r`    | `[rl,rr]`             | Child nodes    |
        parent     | `rl`   | `[]`                  | No children    |
        ancestor   | `null` | `[root,l,r,ll,rl,rr]` | All nodes      |
        ancestor   | `{}`   | `[root,l,r,ll,rl,rr]` | All nodes      |
        ancestor   | `r`    | `[r, rl, rr]`         |                |
        ancestor   | `rl`   | `[rl]`                |                |

        These can ofcourse be combined too, such that:
        * `{child: {}, parent: {}}` returns all non-root inner nodes.
        * `{child: null, parent: null}` returns all childless roots.
        * `{child: {}, parent: null}` returns all roots with children.
        * ...
        """
    )
)
class OrganisationUnitFilter(BaseFilter):
    registration: OrganisationUnitRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )

    query: str | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Free text search.

            Does best effort lookup to find entities matching the query string.
            No quarantees are given w.r.t. the entries returned.
            """
        ),
    )
    names: list[str] | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Name filter finding exact matches by name.
            """
        )
        + gen_filter_table("names"),
    )

    parent: OrganisationUnitFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Select organisation units whose parent matches the given filter.

            Set to `None` to find root units.
            Set to `{}` to find non-root units.

            This endpoint behaves to ancestor as child does to descendant.
            """
        ),
    )
    parents: list[UUID] | None = strawberry.field(
        default=UNSET,
        description=gen_filter_string("Parent UUID", "parents"),
        deprecation_reason="Replaced by the 'parent' filter",
    )

    child: OrganisationUnitFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Select organisation units whose children matches the given filter.

            Set to `None` to find leaf node units.
            Set to `{}` to find inner node units.

            This endpoint behaves to descendant as parent does to ancestor.
            """
        ),
    )

    related_to: OrganisationUnitFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Select organisation units related to other organisation units matching
            the given filter, through related units.

            Set to `None` to find units without related units.
            Set to `{}` to find units related to any unit existing within the
            validity of the nested filter.
            """
        ),
    )

    hierarchy: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Hierarchy filter limiting which entries are returned.

            Filter organisation units by their organisational hierarchy labels.

            Can be used to extract a subset of the organisational structure.

            Examples of user-keys:
            * `"Line-management"`
            * `"Self-owned institution"`
            * `"Outside organisation"`
            * `"Hidden"`

            Note:
            The organisation-gatekeeper integration is one option to keep hierarchy labels up-to-date.
            """
        ),
    )
    hierarchies: list[UUID] | None = strawberry.field(
        default=None,
        description=dedent(
            """\
        Filter organisation units by their organisational hierarchy labels.

        Can be used to extract a subset of the organisational structure.

        Examples of user-keys:
        * `"Line-management"`
        * `"Self-owned institution"`
        * `"Outside organisation"`
        * `"Hidden"`

        Note:
        The organisation-gatekeeper integration is one option to keep hierarchy labels up-to-date.
        """
        )
        + gen_filter_table("hierarchies"),
        deprecation_reason="Replaced by the 'hierarchy' filter",
    )

    subtree: OrganisationUnitFilter | None = strawberry.field(
        default=UNSET,
        deprecation_reason="Renamed to 'descendant'",
    )

    descendant: OrganisationUnitFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Select organisation units which have a descendant matching the given filter.

            Note that every node is its own descendant as per [CLRS] 12.2-6.

            Given the following tree:
            ```
            A
            ├── B
            │   ├── C
            │   │   └── D
            │   └── E
            └── F
            ```
            the `descendant` filter behaves according to the following table:

            | Filter | Returned    |
            |--------|-------------|
            |      A | A           |
            |      B | A B         |
            |      C | A B C       |
            |      D | A B C D     |
            |      E | A B E       |
            |      F | A F         |
            """,
        ),
    )

    ancestor: OrganisationUnitFilter | None = strawberry.field(
        default=UNSET,
        description=dedent(
            """\
            Select organisation units which have an ancestor matching the given filter.

            Note that every node is its own ancestor as per [CLRS] 12.2-6.

            Given the following tree:
            ```
            A
            ├── B
            │   ├── C
            │   │   └── D
            │   └── E
            └── F
            ```
            the `ancestor` filter behaves according to the following table:

            | Filter | Returned    |
            |--------|-------------|
            |      A | A B C D E F |
            |      B | B C D E     |
            |      C | C D         |
            |      D | D           |
            |      E | E           |
            |      F | F           |
            """
        ),
    )

    engagement: EngagementFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Filter organisation units to only include matches pointed to by engagements.

            Can be used to find organisation units for certain engagements.
            """
        ),
    )

    owner: OwnerFilter | None = strawberry.field(
        default=None,
        description="Owner filter limiting which entries are returned.",
    )

    not_: OrganisationUnitFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Organisation units matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Owner filter.")
class OwnerFilter(BaseFilter, EmployeeFiltered, OrganisationUnitFiltered):
    owner: EmployeeFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Owner filter limiting which entries are returned.
            """
        ),
    )

    not_: OwnerFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Owners matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Registration filter.")
class RegistrationFilter:
    uuids: list[UUID] | None = strawberry.field(
        default=None, description=gen_filter_string("UUID", "uuids")
    )
    actors: list[UUID] | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Filter registrations by their changing actor.

            Can be used to select all changes made by a particular user or integration.
            """
        )
        + gen_filter_table("actors"),
    )
    # TODO: Turn this into an enum
    models: list[str] | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Filter registrations by their model type.

            Can be used to select all changes of a type.
            """
        )
        + gen_filter_table("models"),
    )
    start: datetime | None = strawberry.field(
        default=None,
        description="Limit the elements returned by their starting validity.",
    )
    end: datetime | None = strawberry.field(
        default=None,
        description="Limit the elements returned by their ending validity.",
    )


def mutable_default(value: Any) -> Any:
    return strawberry.field(default_factory=lambda: value)


@strawberry.input(description="Address registration filter.")
class AddressRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["address"])


@strawberry.input(description="Association registration filter.")
class AssociationRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["association"])


@strawberry.input(description="Class registration filter.")
class ClassRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["class"])


@strawberry.input(description="Employee registration filter.")
class EmployeeRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["employee"])


@strawberry.input(description="Engagement registration filter.")
class EngagementRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["engagement"])


@strawberry.input(description="Facet registration filter.")
class FacetRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["facet"])


@strawberry.input(description="ITSystem registration filter.")
class ITSystemRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["itsystem"])


@strawberry.input(description="ITUser registration filter.")
class ITUserRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["ituser"])


@strawberry.input(description="KLE registration filter.")
class KLERegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["kle"])


@strawberry.input(description="Leave registration filter.")
class LeaveRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["leave"])


@strawberry.input(description="Manager registration filter.")
class ManagerRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["manager"])


@strawberry.input(description="OrganisationUnit registration filter.")
class OrganisationUnitRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["org_unit"])


@strawberry.input(description="Role registration filter.")
class RoleRegistrationFilter(RegistrationFilter):
    uuids: strawberry.Private[list[UUID] | None] = None
    models: strawberry.Private[list[str] | None] = mutable_default(["role"])


@strawberry.input(description="Related unit filter.")
class RelatedUnitFilter(BaseFilter, OrganisationUnitFiltered):
    # TODO: registration filter
    pass

    not_: RelatedUnitFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Related units matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Rolebinding filter.")
class RoleBindingFilter(BaseFilter, OrganisationUnitFiltered):
    registration: RoleRegistrationFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Registration filter limiting which entries are returned.
            """
        ),
    )
    ituser: ITUserFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            ITUser filter limiting which entries are returned.
            """
        ),
    )
    role: ClassFilter | None = strawberry.field(
        default=None,
        description=dedent(
            """\
            Role filter limiting which entries are returned.
            """
        ),
    )

    not_: RoleBindingFilter | None = strawberry.field(
        name="not",
        default=None,
        description="Rolebindings matching the nested filter are excluded from the result.",
    )


@strawberry.input(description="Class owner filter")
class ClassOwnerFilter(OrganisationUnitFilter):
    include_none: bool = strawberry.field(
        default=False,
        description=dedent(
            """\
            Include classes with `owner=None`.
            """
        ),
    )
