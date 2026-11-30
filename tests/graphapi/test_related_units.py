# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0

from collections.abc import Callable
from uuid import UUID
from uuid import uuid4

import pytest
from more_itertools import one

from tests.conftest import CreateRawRelatedUnit
from tests.conftest import SetAuth

from ..conftest import GraphAPIPost


@pytest.mark.integration_test
@pytest.mark.usefixtures("fixture_db")
def test_query_all(graphapi_post: GraphAPIPost):
    """Test that we can query all attributes of the related_unit data model."""
    query = """
        query {
            related_units {
                objects {
                    uuid
                    objects {
                        uuid
                        user_key
                        org_unit_response { uuid }
                        related_org_unit_response { uuid }
                        type
                        validity {from to}
                    }
                }
            }
        }
    """
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
def test_update_related_units_unknown_destination(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
) -> None:
    """Updating related units with a non-existent destination is rejected."""

    origin = create_org_unit("origin")

    mutation = """
        mutation UpdateRelatedUnits($input: RelatedUnitsUpdateInput!) {
            related_units_update(input: $input) {
                uuid
            }
        }
    """

    response = graphapi_post(
        mutation,
        {
            "input": {
                "origin": str(origin),
                "destination": [str(uuid4())],
                "validity": {"from": "2017-06-01"},
            }
        },
    )
    assert response.errors is not None
    assert (
        one(response.errors)["extensions"]["error_context"]["error_key"]
        == "E_ORG_UNIT_NOT_FOUND"
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
def test_update_related_units_outside_validity(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
) -> None:
    """A destination that is not active at the given date is rejected."""

    origin = create_org_unit("origin")
    destination = create_org_unit("destination")

    terminate = """
        mutation TerminateOrgUnit($input: OrganisationUnitTerminateInput!) {
            org_unit_terminate(input: $input) {
                uuid
            }
        }
    """
    response = graphapi_post(
        terminate,
        {
            "input": {
                "uuid": str(destination),
                "to": "2017-01-01",
            }
        },
    )
    assert response.errors is None

    mutation = """
        mutation UpdateRelatedUnits($input: RelatedUnitsUpdateInput!) {
            related_units_update(input: $input) {
                uuid
            }
        }
    """

    response = graphapi_post(
        mutation,
        {
            "input": {
                "origin": str(origin),
                "destination": [str(destination)],
                "validity": {"from": "2018-01-01"},
            }
        },
    )
    assert response.errors is not None
    assert (
        one(response.errors)["extensions"]["error_context"]["error_key"]
        == "V_DATE_OUTSIDE_ORG_UNIT_RANGE"
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_a_reader_reads_the_units_of_a_related_unit(
    set_auth: SetAuth,
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
) -> None:
    """The Reader policy grants the units of related units."""
    a = create_org_unit("a")
    b = create_org_unit("b")
    # Related as the admin, before the caller is switched
    response = graphapi_post(
        """
        mutation UpdateRelatedUnits($input: RelatedUnitsUpdateInput!) {
            related_units_update(input: $input) { uuid }
        }
        """,
        {
            "input": {
                "origin": str(a),
                "destination": [str(b)],
                "validity": {"from": "2020-01-01"},
            }
        },
        url="/graphql/v30",
    )
    assert response.errors is None

    set_auth({"reader"}, uuid4())
    response = graphapi_post(
        """
        query {
            related_units {
                objects {
                    current {
                        org_unit_response { uuid }
                        related_org_unit_response { uuid }
                    }
                }
            }
        }
        """
    )
    assert response.errors is None
    assert one(response.data["related_units"]["objects"])["current"] == {
        "org_unit_response": {"uuid": str(a)},
        "related_org_unit_response": {"uuid": str(b)},
    }


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize("reverse", [False, True])
async def test_related_unit_without_roles_is_directed_by_uuid(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_raw_related_unit: CreateRawRelatedUnit,
    reverse: bool,
) -> None:
    """Related units from before the roles were recorded are directed by UUID.

    LoRa returns the units in no fixed order, so it cannot be used.
    """
    a = create_org_unit("a", uuid=UUID("00000000-0000-0000-0000-00000000000a"))
    b = create_org_unit("b", uuid=UUID("00000000-0000-0000-0000-00000000000b"))
    uuid = await create_raw_related_unit([b, a] if reverse else [a, b])

    response = graphapi_post(
        """
        query ReadRelatedUnit($uuid: UUID!) {
            related_units(filter: {uuids: [$uuid]}) {
                objects {
                    current {
                        org_unit_response { uuid }
                        related_org_unit_response { uuid }
                    }
                }
            }
        }
        """,
        {"uuid": str(uuid)},
    )
    assert response.errors is None
    assert one(response.data["related_units"]["objects"])["current"] == {
        "org_unit_response": {"uuid": str(a)},
        "related_org_unit_response": {"uuid": str(b)},
    }


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_with_one_unit(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_raw_related_unit: CreateRawRelatedUnit,
) -> None:
    """A malformed related unit lacking a unit is read, not failing the query."""
    a = create_org_unit("a")
    uuid = await create_raw_related_unit([a])

    response = graphapi_post(
        """
        query ReadRelatedUnits {
            related_units {
                objects {
                    uuid
                    current {
                        org_unit_response { uuid }
                        related_org_unit_response { uuid }
                    }
                }
            }
        }
        """
    )
    assert response.errors is None
    assert response.data["related_units"]["objects"] == [
        {
            "uuid": str(uuid),
            "current": {
                "org_unit_response": {"uuid": str(a)},
                "related_org_unit_response": None,
            },
        }
    ]
