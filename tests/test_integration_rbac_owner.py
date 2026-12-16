# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any
from typing import Protocol
from uuid import UUID

import pytest
from more_itertools import one

from tests.conftest import GraphAPIPost
from tests.conftest import SetAuth
from tests.conftest import assert_denied
from tests.conftest import assert_granted

CreatePerson = Callable[..., UUID]


class CreateOrgUnit(Protocol):
    def __call__(self, parent: UUID | None, validity: dict[str, Any]) -> UUID: ...


@pytest.fixture
def create_org_unit(graphapi_post: GraphAPIPost) -> CreateOrgUnit:
    def _create_org_unit(parent: UUID | None, validity: dict[str, Any]) -> UUID:
        input = {
            "parent": parent,
            "validity": validity,
            # The rest doesn't matter
            "name": "Foo",
            "org_unit_type": "ca76a441-6226-404f-88a9-31e02e420e52",
        }
        r = graphapi_post(
            """
            mutation OrgUnitCreate($input: OrganisationUnitCreateInput!) {
              org_unit_create(input: $input) {
                uuid
              }
            }
            """,
            variables=dict(input=input),
        )
        if r.errors is not None:
            raise PermissionError(r.errors)
        assert r.data is not None
        return UUID(r.data["org_unit_create"]["uuid"])

    return _create_org_unit


class CreateOwner(Protocol):
    def __call__(
        self,
        owner: UUID,
        person: UUID | None,
        org_unit: UUID | None,
        validity: dict[str, Any],
    ) -> UUID: ...


@pytest.fixture
def create_owner(graphapi_post: GraphAPIPost) -> CreateOwner:
    def _create_owner(
        owner: UUID,
        person: UUID | None,
        org_unit: UUID | None,
        validity: dict[str, Any],
    ) -> UUID:
        assert person or org_unit
        input = {
            "owner": owner,
            "person": person,
            "org_unit": org_unit,
            "validity": validity,
        }
        r = graphapi_post(
            """
            mutation OwnerCreate($input: OwnerCreateInput!) {
              owner_create(input: $input) {
                uuid
              }
            }
            """,
            variables=dict(input=input),
        )
        if r.errors is not None:
            raise PermissionError(r.errors)
        assert r.data is not None
        return UUID(r.data["owner_create"]["uuid"])

    return _create_owner


ClearOwners = Callable[[], None]


@pytest.fixture
def clear_owners(graphapi_post: GraphAPIPost) -> ClearOwners:
    def _clear_owners() -> None:
        r = graphapi_post(
            """
            query GetOwners {
              owners {
                objects {
                  uuid
                }
              }
            }
            """
        )
        assert r.errors is None
        assert r.data is not None
        for owner in r.data["owners"]["objects"]:
            r = graphapi_post(
                """
                mutation OwnerTerminate($input: OwnerTerminateInput!) {
                  owner_terminate(input: $input) {
                    uuid
                  }
                }
                """,
                variables=dict(input={"uuid": owner["uuid"], "to": "1900-01-01"}),
            )
            assert r.errors is None

    return _clear_owners


class CreateEngagement(Protocol):
    def __call__(self, person: UUID, org_unit: UUID) -> UUID: ...


@pytest.fixture
async def create_engagement(graphapi_post: GraphAPIPost) -> CreateEngagement:
    def _create_engagement(person: UUID, org_unit: UUID) -> UUID:
        input = {
            "person": person,
            "org_unit": org_unit,
            # The rest doesn't matter
            "engagement_type": "06f95678-166a-455a-a2ab-121a8d92ea23",
            "job_function": "4311e351-6a3c-4e7e-ae60-8a3b2938fbd6",
            "validity": {
                "from": "2010-01-01",
            },
        }
        r = graphapi_post(
            """
            mutation EngagementCreate($input: EngagementCreateInput!) {
                engagement_create(input: $input) {
                    uuid
                }
            }
            """,
            variables=dict(input=input),
        )
        if r.errors is not None:
            raise PermissionError(r.errors)
        assert r.data is not None
        return UUID(r.data["engagement_create"]["uuid"])

    return _create_engagement


class UpdateEngagement(Protocol):
    def __call__(self, uuid: UUID, person: UUID, org_unit: UUID) -> UUID: ...


@pytest.fixture
async def update_engagement(graphapi_post: GraphAPIPost) -> UpdateEngagement:
    def _update_engagement(uuid: UUID, person: UUID, org_unit: UUID) -> UUID:
        input = {
            "uuid": uuid,
            "person": person,
            "org_unit": org_unit,
            # The rest doesn't matter
            "engagement_type": "06f95678-166a-455a-a2ab-121a8d92ea23",
            "job_function": "4311e351-6a3c-4e7e-ae60-8a3b2938fbd6",
            "validity": {
                "from": "2010-01-01",
            },
        }
        r = graphapi_post(
            """
            mutation EngagementUpdate($input: EngagementUpdateInput!) {
                engagement_update(input: $input) {
                    uuid
                }
            }
            """,
            variables=dict(input=input),
        )
        if r.errors is not None:
            raise PermissionError(r.errors)
        assert r.data is not None
        return UUID(r.data["engagement_update"]["uuid"])

    return _update_engagement


@pytest.fixture
def update_rolebinding(
    graphapi_post: GraphAPIPost,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        r = graphapi_post(
            """
            mutation RoleBindingUpdate($input: RoleBindingUpdateInput!) {
                rolebinding_update(input: $input) {
                    uuid
                }
            }
            """,
            variables=dict(input=input),
        )
        if r.errors is not None:
            raise PermissionError(r.errors)
        assert r.data is not None
        return UUID(r.data["rolebinding_update"]["uuid"])

    return inner


@pytest.mark.integration_test
@pytest.mark.usefixtures("fixture_db")
async def test_create_engagement(
    set_auth: SetAuth,
    create_person: CreatePerson,
    create_org_unit: CreateOrgUnit,
    create_owner: CreateOwner,
    create_engagement: CreateEngagement,
) -> None:
    # Setup
    set_auth("os2mo-admin", None)
    owner = create_person()
    person = create_person()
    org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})

    # No owner role or owner object
    set_auth(None, owner)
    with pytest.raises(PermissionError, match="No policy approved the access"):
        create_engagement(person=person, org_unit=org_unit)

    # Owner role, but no owner object
    set_auth("os2mo-owner", owner)
    with pytest.raises(PermissionError, match="No policy approved the access"):
        create_engagement(person=person, org_unit=org_unit)

    # Owner role + owner of org unit
    set_auth("os2mo-admin", None)
    create_owner(
        owner=owner, person=None, org_unit=org_unit, validity={"from": "2010-01-01"}
    )
    set_auth("os2mo-owner", owner)
    create_engagement(person=person, org_unit=org_unit)


@pytest.mark.integration_test
@pytest.mark.usefixtures("fixture_db")
async def test_update_engagement(
    set_auth: SetAuth,
    create_person: CreatePerson,
    create_org_unit: CreateOrgUnit,
    create_owner: CreateOwner,
    create_engagement: CreateEngagement,
    update_engagement: UpdateEngagement,
    clear_owners: ClearOwners,
) -> None:
    # Setup
    set_auth("os2mo-admin", None)
    owner = create_person()
    person = create_person()
    old_org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    new_org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    engagement = create_engagement(person=person, org_unit=old_org_unit)

    # No owner role or owner object
    set_auth(None, owner)
    with pytest.raises(PermissionError, match="No policy approved the access"):
        update_engagement(uuid=engagement, person=person, org_unit=new_org_unit)

    # Owner role, but no owner object
    set_auth("os2mo-owner", owner)
    with pytest.raises(PermissionError, match="No policy approved the access"):
        update_engagement(uuid=engagement, person=person, org_unit=new_org_unit)

    # Owner role + owner of old org unit, but not new org unit
    set_auth("os2mo-admin", None)
    clear_owners()
    create_owner(
        owner=owner, person=None, org_unit=old_org_unit, validity={"from": "2010-01-01"}
    )
    set_auth("os2mo-owner", owner)
    with pytest.raises(PermissionError, match="No policy approved the access"):
        update_engagement(uuid=engagement, person=person, org_unit=new_org_unit)

    # Owner role + owner of new org unit, but not old org unit
    set_auth("os2mo-admin", None)
    clear_owners()
    create_owner(
        owner=owner, person=None, org_unit=new_org_unit, validity={"from": "2010-01-01"}
    )
    set_auth("os2mo-owner", owner)
    with pytest.raises(PermissionError, match="No policy approved the access"):
        update_engagement(uuid=engagement, person=person, org_unit=new_org_unit)

    # Owner role + owner of old *and* new org unit
    set_auth("os2mo-admin", None)
    clear_owners()
    create_owner(
        owner=owner, person=None, org_unit=old_org_unit, validity={"from": "2010-01-01"}
    )
    create_owner(
        owner=owner, person=None, org_unit=new_org_unit, validity={"from": "2010-01-01"}
    )
    set_auth("os2mo-owner", owner)
    update_engagement(uuid=engagement, person=person, org_unit=new_org_unit)


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize(
    "owns_old, owns_new, allowed",
    [
        (False, False, False),
        (False, True, False),
        (True, False, False),
        (True, True, True),
    ],
)
async def test_update_rolebinding(
    owns_old: bool,
    owns_new: bool,
    allowed: bool,
    set_auth: SetAuth,
    alice: UUID,
    bob: UUID,
    itsystem: UUID,
    role_facet: UUID,
    create_class: Callable[[dict[str, Any]], UUID],
    create_ituser: Callable[[dict[str, Any]], UUID],
    create_rolebinding: Callable[[dict[str, Any]], UUID],
    create_org_unit: CreateOrgUnit,
    create_owner: CreateOwner,
    update_rolebinding: Callable[[dict[str, Any]], UUID],
) -> None:
    """A role-binding names no person, so only its org unit carries ownership."""
    set_auth("os2mo-admin", None)
    old_org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    new_org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    role = create_class(
        {
            "user_key": "admin",
            "name": "Administrator",
            "facet_uuid": role_facet,
            "it_system_uuid": itsystem,
            "validity": {"from": "2010-01-01"},
        }
    )
    ituser = create_ituser(
        {
            "user_key": "bob",
            "itsystem": itsystem,
            "person": bob,
            "validity": {"from": "2010-01-01"},
        }
    )
    rolebinding = create_rolebinding(
        {
            "user_key": "old_admin",
            "ituser": ituser,
            "role": role,
            "org_unit": old_org_unit,
            "validity": {"from": "2010-01-01"},
        }
    )
    if owns_old:
        create_owner(
            owner=alice,
            person=None,
            org_unit=old_org_unit,
            validity={"from": "2010-01-01"},
        )
    if owns_new:
        create_owner(
            owner=alice,
            person=None,
            org_unit=new_org_unit,
            validity={"from": "2010-01-01"},
        )

    set_auth("os2mo-owner", alice)
    expectation = pytest.raises(PermissionError, match="No policy approved the access")
    if allowed:
        expectation = nullcontext()
    with expectation:
        update_rolebinding(
            {
                "uuid": rolebinding,
                "ituser": ituser,
                "org_unit": new_org_unit,
                "validity": {"from": "2010-01-01"},
            }
        )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db", "root_org")
@pytest.mark.parametrize(
    "actor, allowed",
    [
        ("first_owner", True),
        ("second_owner", True),
        ("non_owner", False),
    ],
)
async def test_multiple_owners_of_org_unit(
    actor: str,
    allowed: bool,
    set_auth: SetAuth,
    create_person: CreatePerson,
    create_org_unit: CreateOrgUnit,
    create_owner: CreateOwner,
    create_engagement: CreateEngagement,
) -> None:
    """Each owner of an org unit, and only they, may act on it."""
    # Persons must be created as admin: a bare owner cannot.
    set_auth("os2mo-admin", None)
    first_owner = create_person()
    second_owner = create_person()
    non_owner = create_person()
    target = create_person()
    org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    create_owner(
        owner=first_owner,
        person=None,
        org_unit=org_unit,
        validity={"from": "2010-01-01"},
    )
    create_owner(
        owner=second_owner,
        person=None,
        org_unit=org_unit,
        validity={"from": "2010-01-01"},
    )

    actors = {
        "first_owner": first_owner,
        "second_owner": second_owner,
        "non_owner": non_owner,
    }
    set_auth("os2mo-owner", actors[actor])
    expectation = nullcontext() if allowed else pytest.raises(PermissionError)
    with expectation:
        create_engagement(person=target, org_unit=org_unit)


@pytest.mark.integration_test
@pytest.mark.usefixtures("fixture_db")
async def test_owner_with_input_list(
    set_auth: SetAuth,
    graphapi_post: GraphAPIPost,
    create_person: CreatePerson,
    create_org_unit: CreateOrgUnit,
    create_owner: CreateOwner,
    create_engagement: CreateEngagement,
) -> None:
    """An owner of both units may move several engagements in one list input.

    Ownership is checked for every entry in the list, not just the first one.
    """
    set_auth("os2mo-admin", None)
    owner = create_person()

    person1 = create_person()
    person2 = create_person()

    old_org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    new_org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    unowned_org_unit = create_org_unit(parent=None, validity={"from": "2010-01-01"})

    engagement1 = str(create_engagement(person=person1, org_unit=old_org_unit))
    engagement2 = str(create_engagement(person=person2, org_unit=old_org_unit))

    create_owner(
        owner=owner, person=None, org_unit=old_org_unit, validity={"from": "2010-01-01"}
    )
    create_owner(
        owner=owner, person=None, org_unit=new_org_unit, validity={"from": "2010-01-01"}
    )
    set_auth("os2mo-owner", owner)

    query = """
      mutation MoveEngagements($input: [EngagementUpdateInput!]!, $date: DateTime!) {
        engagements_update(input: $input) {
          current(at: $date) {
            uuid
            org_unit_response {
              uuid
              current(at: $date) {
                name
              }
            }
          }
        }
      }
    """

    r = graphapi_post(
        query,
        variables={
            "date": "2026-05-19",
            "input": [
                {
                    "org_unit": new_org_unit,
                    "uuid": engagement1,
                    "validity": {"from": "2026-05-19"},
                },
                {
                    "org_unit": new_org_unit,
                    "uuid": engagement2,
                    "validity": {"from": "2026-05-19"},
                },
            ],
        },
    )

    assert r.errors is None
    assert r.data is not None
    assert r.data["engagements_update"] == [
        {
            "current": {
                "uuid": engagement1,
                "org_unit_response": {
                    "uuid": str(new_org_unit),
                    "current": {"name": "Foo"},
                },
            }
        },
        {
            "current": {
                "uuid": engagement2,
                "org_unit_response": {
                    "uuid": str(new_org_unit),
                    "current": {"name": "Foo"},
                },
            }
        },
    ]

    # A single entry targeting an unowned unit denies the whole mutation, even
    # though the other entry is allowed.
    r = graphapi_post(
        query,
        variables={
            "date": "2026-05-19",
            "input": [
                {
                    "org_unit": old_org_unit,
                    "uuid": engagement1,
                    "validity": {"from": "2026-05-20"},
                },
                {
                    "org_unit": unowned_org_unit,
                    "uuid": engagement2,
                    "validity": {"from": "2026-05-20"},
                },
            ],
        },
    )
    error = one(r.errors)
    assert error["message"] == "No policy approved the access"
    assert error["path"] == ["engagements_update"]


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_refresh_as_owner_denied(
    set_auth: SetAuth,
    graphapi_post: GraphAPIPost,
) -> None:
    """Calling employee_refresh as owner fails missing permission."""
    set_auth("os2mo-owner", None)

    r = graphapi_post(
        """
        mutation RefreshEmployee {
          employee_refresh {
            objects
          }
        }
        """,
    )
    error = one(r.errors)
    assert error["message"] == "No policy approved the access"
    assert error["path"] == ["employee_refresh"]


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_delete_as_owner_denied(
    set_auth: SetAuth,
    graphapi_post: GraphAPIPost,
) -> None:
    """Calling employee_delete as owner fails missing permission."""
    set_auth("os2mo-owner", None)

    r = graphapi_post(
        """
        mutation DeleteEmployee($uuid: UUID!) {
          employee_delete(uuid: $uuid) {
            uuid
          }
        }
        """,
        variables={"uuid": "22222222-2222-2222-2222-222222222222"},
    )
    error = one(r.errors)
    assert error["message"] == "No policy approved the access"
    assert error["path"] == ["employee_delete"]


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize(
    "validity",
    [
        {"from": "2100-01-01"},
        {"from": "2011-01-01", "to": "2011-12-31"},
    ],
)
async def test_owner_writes_unit_outside_today(
    set_auth: SetAuth,
    graphapi_post: GraphAPIPost,
    create_person: CreatePerson,
    create_org_unit: CreateOrgUnit,
    create_owner: CreateOwner,
    validity: dict[str, Any],
) -> None:
    """Owning a unit today grants its children, whenever they exist."""
    set_auth("os2mo-admin", None)
    owner = create_person()
    parent = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    create_owner(
        owner=owner, person=None, org_unit=parent, validity={"from": "2010-01-01"}
    )

    set_auth("os2mo-owner", owner)
    child = create_org_unit(parent=parent, validity=validity)

    r = graphapi_post(
        """
        mutation OrgUnitUpdate($input: OrganisationUnitUpdateInput!) {
          org_unit_update(input: $input) {
            uuid
          }
        }
        """,
        variables={
            "input": {
                "uuid": child,
                "name": "Bar",
                "validity": {"from": validity["from"]},
            }
        },
    )
    assert_granted(r)

    r = graphapi_post(
        """
        mutation OrgUnitTerminate($input: OrganisationUnitTerminateInput!) {
          org_unit_terminate(input: $input) {
            uuid
          }
        }
        """,
        variables={"input": {"uuid": child, "to": validity["from"]}},
    )
    assert_granted(r)


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize(
    "validity",
    [
        {"from": "2100-01-01"},
        {"from": "2011-01-01", "to": "2011-12-31"},
    ],
)
async def test_owner_writes_detail_outside_today(
    set_auth: SetAuth,
    graphapi_post: GraphAPIPost,
    create_person: CreatePerson,
    create_owner: CreateOwner,
    create_ituser: Callable[[dict[str, Any]], UUID],
    itsystem: UUID,
    validity: dict[str, Any],
) -> None:
    """Owning a person today grants their details, whenever they exist."""
    set_auth("os2mo-admin", None)
    owner = create_person()
    person = create_person()
    create_owner(
        owner=owner, person=person, org_unit=None, validity={"from": "2010-01-01"}
    )
    ituser = create_ituser(
        {
            "person": person,
            "itsystem": itsystem,
            "user_key": "foo",
            "validity": validity,
        }
    )

    set_auth("os2mo-owner", owner)
    r = graphapi_post(
        """
        mutation ITUserUpdate($input: ITUserUpdateInput!) {
          ituser_update(input: $input) {
            uuid
          }
        }
        """,
        variables={
            "input": {
                "uuid": ituser,
                "user_key": "bar",
                "validity": {"from": validity["from"]},
            }
        },
    )
    assert_granted(r)


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize(
    "ownership",
    [
        {"from": "2100-01-01"},
        {"from": "2010-01-01", "to": "2011-12-31"},
    ],
)
async def test_owner_not_today_denied(
    set_auth: SetAuth,
    graphapi_post: GraphAPIPost,
    create_person: CreatePerson,
    create_org_unit: CreateOrgUnit,
    create_owner: CreateOwner,
    ownership: dict[str, Any],
) -> None:
    """Ownership only grants writes while it holds today."""
    set_auth("os2mo-admin", None)
    owner = create_person()
    parent = create_org_unit(parent=None, validity={"from": "2010-01-01"})
    create_owner(owner=owner, person=None, org_unit=parent, validity=ownership)
    child = create_org_unit(parent=parent, validity={"from": "2100-01-01"})

    set_auth("os2mo-owner", owner)
    r = graphapi_post(
        """
        mutation OrgUnitUpdate($input: OrganisationUnitUpdateInput!) {
          org_unit_update(input: $input) {
            uuid
          }
        }
        """,
        variables={
            "input": {"uuid": child, "name": "Bar", "validity": {"from": "2100-01-01"}},
        },
    )
    assert_denied(r)
