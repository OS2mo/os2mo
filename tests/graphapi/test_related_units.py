# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0

from collections.abc import Callable
from typing import Any
from uuid import UUID
from uuid import uuid4

import pytest
from fastapi.encoders import jsonable_encoder
from more_itertools import one

from tests.conftest import CreateRawRelatedUnit
from tests.conftest import GQLResponse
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
                        org_unit_uuids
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


@pytest.fixture
def read_other_org_unit(
    graphapi_post: GraphAPIPost,
) -> Callable[[UUID, UUID], dict[str, Any]]:
    """Read the unit on the other side of a related unit, reached from a unit."""

    def inner(relation_uuid: UUID, org_unit: UUID) -> dict[str, Any]:
        response = graphapi_post(
            """
            query ReadOtherOrgUnit($relation_uuid: UUID!, $org_unit: UUID!) {
                org_units(filter: {uuids: [$org_unit]}) {
                    objects {
                        current {
                            related_units_response(filter: {uuids: [$relation_uuid]}) {
                                objects {
                                    current {
                                        other_org_unit_response {
                                            uuid
                                            current { user_key }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            """,
            {"relation_uuid": str(relation_uuid), "org_unit": str(org_unit)},
        )
        assert response.errors is None
        org_unit_ = one(response.data["org_units"]["objects"])["current"]
        related_unit = one(org_unit_["related_units_response"]["objects"])
        return related_unit["current"]["other_org_unit_response"]

    return inner


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_other_org_unit_is_only_known_from_an_org_unit(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_raw_related_unit: CreateRawRelatedUnit,
) -> None:
    """A related unit reached otherwise does not know which unit is the other."""
    await create_raw_related_unit([create_org_unit("a"), create_org_unit("b")])

    response = graphapi_post(
        """
        query ReadOtherOrgUnit {
            related_units {
                objects { current { other_org_unit_response { uuid } } }
            }
        }
        """
    )
    assert response.errors is not None
    assert (
        "only known when reached from an organisation unit"
        in (one(response.errors)["message"])
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_other_org_unit_of_nested_related_units(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_raw_related_unit: CreateRawRelatedUnit,
) -> None:
    """Nested related units are seen from the nearest organisation unit."""
    a = create_org_unit("a")
    b = create_org_unit("b")
    c = create_org_unit("c")
    await create_raw_related_unit([a, b])
    await create_raw_related_unit([b, c])

    response = graphapi_post(
        """
        query ReadOtherOrgUnits($uuid: UUID!) {
            org_units(filter: {uuids: [$uuid]}) {
                objects { current {
                    related_units { other_org_unit_response {
                        current {
                            user_key
                            related_units_response { objects { current {
                                other_org_unit_response { current { user_key } }
                            } } }
                        }
                    } }
                } }
            }
        }
        """,
        {"uuid": str(a)},
    )
    assert response.errors is None
    # From `a`, through the deprecated `related_units`, the other unit is `b`
    org_unit = one(response.data["org_units"]["objects"])["current"]
    other = one(org_unit["related_units"])["other_org_unit_response"]["current"]
    assert other["user_key"] == "b"
    # From `b`, the other units are `a` and `c`
    assert {
        related_unit["current"]["other_org_unit_response"]["current"]["user_key"]
        for related_unit in other["related_units_response"]["objects"]
    } == {"a", "c"}


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_a_reader_reads_the_other_unit_of_a_related_unit(
    set_auth: SetAuth,
    create_org_unit: Callable[..., UUID],
    create_raw_related_unit: CreateRawRelatedUnit,
    read_other_org_unit: Callable[[UUID, UUID], dict[str, Any]],
) -> None:
    """The Reader policy grants the other unit of related units."""
    a = create_org_unit("a")
    b = create_org_unit("b")
    # Related as the admin, before the caller is switched
    uuid = await create_raw_related_unit([a, b])

    set_auth({"reader"}, uuid4())
    assert read_other_org_unit(uuid, a) == {
        "uuid": str(b),
        "current": {"user_key": "b"},
    }


@pytest.mark.integration_test
@pytest.mark.usefixtures("fixture_db")
@pytest.mark.parametrize(
    "test_data",
    [
        {
            "origin": "2874e1dc-85e6-4269-823a-e1125484dfd3",
            "destination": [
                "9d07123e-47ac-4a9a-88c8-da82e3a4bc9e",
                "68c5d78e-ae26-441f-a143-0103eca8b62a",
                "dad7d0ad-c7a9-4a94-969d-464337e31fec",
            ],
            "validity": {"from": "2017-01-01T00:00:00+01:00", "to": None},
        },
        {
            "origin": "2874e1dc-85e6-4269-823a-e1125484dfd3",
            "destination": None,
            "validity": {"from": "2017-01-01T00:00:00+01:00", "to": None},
        },
        {
            "origin": "2874e1dc-85e6-4269-823a-e1125484dfd3",
            "destination": [
                "9d07123e-47ac-4a9a-88c8-da82e3a4bc9e",
                "68c5d78e-ae26-441f-a143-0103eca8b62a",
                "dad7d0ad-c7a9-4a94-969d-464337e31fec",
                "b688513d-11f7-4efc-b679-ab082a2055d0",
                "fa2e23c9-860a-4c90-bcc6-2c0721869a25",
            ],
            "validity": {"from": "2017-01-01T00:00:00+01:00", "to": None},
        },
        {
            "origin": "9d07123e-47ac-4a9a-88c8-da82e3a4bc9e",
            "destination": [
                "68c5d78e-ae26-441f-a143-0103eca8b62a",
            ],
            "validity": {"from": "2017-01-01T00:00:00+01:00", "to": None},
        },
    ],
)
async def test_update_related_units_integration_test(test_data, graphapi_post) -> None:
    """Test that relations between units can be updated in LoRa via GraphQL."""
    uuid = test_data["origin"]

    query = """
        query RelatedUnits($uuid: UUID!) {
            related_units(filter: {org_units: [$uuid]}) {
                objects {
                    objects {
                        uuid
                        user_key
                        org_unit_uuids
                    }
                }
            }
        }
    """
    response: GQLResponse = graphapi_post(query, {"uuid": uuid})
    assert response.errors is None

    mutation = """
        mutation UpdateRelatedUnits($input: RelatedUnitsUpdateInput!) {
            related_units_update(input: $input) {
                uuid
            }
        }
    """
    response: GQLResponse = graphapi_post(
        mutation, {"input": jsonable_encoder(test_data)}
    )
    assert response.errors is None

    verify_query = """
        query VerifyQuery($org_units: UUID!) {
            related_units(filter: {org_units: [$org_units]}) {
                objects {
                    objects {
                        org_unit_uuids
                    }
            }
        }
    }
    """
    response: GQLResponse = graphapi_post(
        verify_query, {"org_units": test_data["origin"]}
    )
    assert response.errors is None

    objects = response.data["related_units"]["objects"]

    if test_data["destination"] is None:
        assert objects == []
    else:
        relations = [
            {"objects": [{"org_unit_uuids": [str(dest), str(test_data["origin"])]}]}
            for dest in test_data["destination"]
        ]
        assert len(relations) == len(objects)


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
                "origin": origin,
                "destination": [uuid4()],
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
                "uuid": destination,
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
                "origin": origin,
                "destination": [destination],
                "validity": {"from": "2018-01-01"},
            }
        },
    )
    assert response.errors is not None
    assert (
        one(response.errors)["extensions"]["error_context"]["error_key"]
        == "V_DATE_OUTSIDE_ORG_UNIT_RANGE"
    )


@pytest.fixture
def create_related_unit(
    graphapi_post: GraphAPIPost,
) -> Callable[[dict[str, Any]], GQLResponse]:
    def inner(input: dict[str, Any]) -> GQLResponse:
        mutation = """
            mutation CreateRelatedUnit($input: RelatedUnitCreateInput!) {
                related_unit_create(input: $input) {
                    uuid
                }
            }
        """
        return graphapi_post(mutation, {"input": jsonable_encoder(input)})

    return inner


@pytest.fixture
def read_related_unit(
    graphapi_post: GraphAPIPost,
) -> Callable[..., list[dict[str, Any]]]:
    """Read the validities of a related unit, with the UUIDs of its units."""

    def inner(uuid: UUID, from_date: str | None = None) -> list[dict[str, Any]]:
        query = """
            query ReadRelatedUnit($uuid: UUID!, $from_date: DateTime) {
                related_units(filter: {uuids: [$uuid], from_date: $from_date, to_date: null}) {
                    objects {
                        validities {
                            uuid
                            user_key
                            org_units_response { objects { uuid } }
                            validity { from to }
                        }
                    }
                }
            }
        """
        response = graphapi_post(query, {"uuid": str(uuid), "from_date": from_date})
        assert response.errors is None
        return [
            {
                **validity,
                "org_units_response": {
                    o["uuid"] for o in validity["org_units_response"]["objects"]
                },
            }
            for validity in one(response.data["related_units"]["objects"])["validities"]
        ]

    return inner


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_create(
    create_org_unit: Callable[..., UUID],
    create_related_unit: Callable[[dict[str, Any]], GQLResponse],
    read_related_unit: Callable[..., list[dict[str, Any]]],
    read_other_org_unit: Callable[[UUID, UUID], dict[str, Any]],
) -> None:
    a = create_org_unit("a")
    b = create_org_unit("b")
    response = create_related_unit(
        {"org_unit_a": str(b), "org_unit_b": str(a), "validity": {"from": "2020-01-01"}}
    )
    assert response.errors is None
    uuid = UUID(response.data["related_unit_create"]["uuid"])

    assert read_related_unit(uuid) == [
        {
            "uuid": str(uuid),
            "user_key": "b <-> a",
            "org_units_response": {str(a), str(b)},
            "validity": {"from": "2020-01-01T00:00:00+01:00", "to": None},
        }
    ]
    # Either unit gives the other
    assert read_other_org_unit(uuid, a) == {
        "uuid": str(b),
        "current": {"user_key": "b"},
    }
    assert read_other_org_unit(uuid, b) == {
        "uuid": str(a),
        "current": {"user_key": "a"},
    }


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_create_with_user_key_and_uuid(
    create_org_unit: Callable[..., UUID],
    create_related_unit: Callable[[dict[str, Any]], GQLResponse],
    read_related_unit: Callable[..., list[dict[str, Any]]],
) -> None:
    uuid = uuid4()
    response = create_related_unit(
        {
            "uuid": str(uuid),
            "user_key": "my relation",
            "org_unit_a": str(create_org_unit("a")),
            "org_unit_b": str(create_org_unit("b")),
            "validity": {"from": "2020-01-01", "to": "2030-12-31"},
        }
    )
    assert response.errors is None
    assert response.data["related_unit_create"]["uuid"] == str(uuid)

    validity = one(read_related_unit(uuid))
    assert validity["user_key"] == "my relation"
    assert validity["validity"] == {
        "from": "2020-01-01T00:00:00+01:00",
        "to": "2030-12-31T00:00:00+01:00",
    }


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_create_relates_units_more_than_once(
    create_org_unit: Callable[..., UUID],
    create_related_unit: Callable[[dict[str, Any]], GQLResponse],
    read_related_unit: Callable[..., list[dict[str, Any]]],
) -> None:
    """A pair of units may be related more than once, told apart by user key."""
    a = create_org_unit("a")
    b = create_org_unit("b")
    uuids = []
    for user_key in ["first integration", "second integration"]:
        response = create_related_unit(
            {
                "user_key": user_key,
                "org_unit_a": str(a),
                "org_unit_b": str(b),
                "validity": {"from": "2020-01-01"},
            }
        )
        assert response.errors is None
        uuids.append(UUID(response.data["related_unit_create"]["uuid"]))

    assert [one(read_related_unit(uuid))["user_key"] for uuid in uuids] == [
        "first integration",
        "second integration",
    ]


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_create_related_to_self(
    create_org_unit: Callable[..., UUID],
    create_related_unit: Callable[[dict[str, Any]], GQLResponse],
) -> None:
    unit = create_org_unit("a")
    response = create_related_unit(
        {
            "org_unit_a": str(unit),
            "org_unit_b": str(unit),
            "validity": {"from": "2020-01-01"},
        }
    )
    assert response.errors is not None
    assert one(response.errors)["extensions"]["error_context"]["error_key"] == (
        "E_RELATED_TO_SELF"
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_create_outside_unit_validity(
    create_org_unit: Callable[..., UUID],
    create_related_unit: Callable[[dict[str, Any]], GQLResponse],
) -> None:
    response = create_related_unit(
        {
            "org_unit_a": str(create_org_unit("a")),
            "org_unit_b": str(create_org_unit("b", validity={"from": "2025-01-01"})),
            "validity": {"from": "2020-01-01"},
        }
    )
    assert response.errors is not None
    assert one(response.errors)["extensions"]["error_context"]["error_key"] == (
        "V_DATE_OUTSIDE_ORG_UNIT_RANGE"
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_update_user_key(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_related_unit: Callable[[dict[str, Any]], GQLResponse],
    read_related_unit: Callable[..., list[dict[str, Any]]],
) -> None:
    a = create_org_unit("a")
    b = create_org_unit("b")
    response = create_related_unit(
        {"org_unit_a": str(a), "org_unit_b": str(b), "validity": {"from": "2020-01-01"}}
    )
    assert response.errors is None
    uuid = UUID(response.data["related_unit_create"]["uuid"])

    mutation = """
        mutation UpdateRelatedUnit($input: RelatedUnitUpdateInput!) {
            related_unit_update(input: $input) {
                uuid
            }
        }
    """
    response = graphapi_post(
        mutation,
        {
            "input": {
                "uuid": str(uuid),
                "user_key": "renamed",
                "validity": {"from": "2020-01-01"},
            }
        },
    )
    assert response.errors is None

    validity = one(read_related_unit(uuid, from_date=None))
    assert validity["user_key"] == "renamed"
    assert validity["org_units_response"] == {str(a), str(b)}


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_terminate(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_related_unit: Callable[[dict[str, Any]], GQLResponse],
    read_related_unit: Callable[..., list[dict[str, Any]]],
) -> None:
    response = create_related_unit(
        {
            "org_unit_a": str(create_org_unit("a")),
            "org_unit_b": str(create_org_unit("b")),
            "validity": {"from": "2020-01-01"},
        }
    )
    assert response.errors is None
    uuid = UUID(response.data["related_unit_create"]["uuid"])

    mutation = """
        mutation TerminateRelatedUnit($input: RelatedUnitTerminateInput!) {
            related_unit_terminate(input: $input) {
                uuid
            }
        }
    """
    response = graphapi_post(
        mutation, {"input": {"uuid": str(uuid), "to": "2025-12-31"}}
    )
    assert response.errors is None
    assert response.data["related_unit_terminate"]["uuid"] == str(uuid)

    validity = one(read_related_unit(uuid, from_date=None))
    assert validity["validity"] == {
        "from": "2020-01-01T00:00:00+01:00",
        "to": "2025-12-31T00:00:00+01:00",
    }


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize(
    "validity",
    [
        # Earlier
        {"from": "2019-01-01", "to": "2020-12-31"},
        # Later
        {"from": "2020-01-01", "to": None},
        # Both
        {"from": "2019-01-01", "to": None},
    ],
)
async def test_related_unit_update_extends_the_relation(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_related_unit: Callable[[dict[str, Any]], GQLResponse],
    read_related_unit: Callable[..., list[dict[str, Any]]],
    validity: dict[str, Any],
) -> None:
    """Extending a relation extends its units and user-key too."""
    a = create_org_unit("a")
    b = create_org_unit("b")
    response = create_related_unit(
        {
            "org_unit_a": str(a),
            "org_unit_b": str(b),
            "validity": {"from": "2020-01-01", "to": "2020-12-31"},
        }
    )
    assert response.errors is None
    uuid = UUID(response.data["related_unit_create"]["uuid"])

    response = graphapi_post(
        """
        mutation UpdateRelatedUnit($input: RelatedUnitUpdateInput!) {
            related_unit_update(input: $input) { uuid }
        }
        """,
        {"input": {"uuid": str(uuid), "validity": validity}},
    )
    assert response.errors is None

    validities = read_related_unit(uuid, from_date=None)
    assert {v["user_key"] for v in validities} == {"a <-> b"}
    assert {frozenset(v["org_units_response"]) for v in validities} == {
        frozenset({str(a), str(b)})
    }
    assert validities[0]["validity"]["from"] == f"{validity['from']}T00:00:00+01:00"
    assert validities[-1]["validity"]["to"] == (
        f"{validity['to']}T00:00:00+01:00" if validity["to"] else None
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize("field", ["org_unit_a", "org_unit_b"])
async def test_related_unit_update_cannot_change_units(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    field: str,
) -> None:
    """A relation between other units is another relation.

    To relate other units, terminate the relation and create another.
    """
    response = graphapi_post(
        """
        mutation UpdateRelatedUnit($input: RelatedUnitUpdateInput!) {
            related_unit_update(input: $input) { uuid }
        }
        """,
        {
            "input": {
                "uuid": str(uuid4()),
                field: str(create_org_unit("a")),
                "validity": {"from": "2022-01-01"},
            }
        },
    )
    assert response.errors is not None
    assert (
        f"Field '{field}' is not defined by type 'RelatedUnitUpdateInput'"
        in (one(response.errors)["message"])
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_update_not_found(graphapi_post: GraphAPIPost) -> None:
    """Updating a related unit which does not exist is rejected."""
    response = graphapi_post(
        """
        mutation UpdateRelatedUnit($input: RelatedUnitUpdateInput!) {
            related_unit_update(input: $input) { uuid }
        }
        """,
        {
            "input": {
                "uuid": str(uuid4()),
                "user_key": "renamed",
                "validity": {"from": "2022-01-01"},
            }
        },
    )
    assert response.errors is not None
    assert one(response.errors)["extensions"]["error_context"]["error_key"] == (
        "E_NOT_FOUND"
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_update_not_a_related_unit(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_owner: Callable[[dict[str, Any]], UUID],
    alice: UUID,
) -> None:
    """Another kind of organisation function is not updated as a related unit."""
    owner = create_owner(
        {
            "owner": str(alice),
            "org_unit": str(create_org_unit("a")),
            "validity": {"from": "2020-01-01"},
        }
    )

    response = graphapi_post(
        """
        mutation UpdateRelatedUnit($input: RelatedUnitUpdateInput!) {
            related_unit_update(input: $input) { uuid }
        }
        """,
        {
            "input": {
                "uuid": str(owner),
                "user_key": "renamed",
                "validity": {"from": "2022-01-01"},
            }
        },
    )
    assert response.errors is not None
    assert one(response.errors)["extensions"]["error_context"]["error_key"] == (
        "E_NOT_FOUND"
    )


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_unit_with_one_unit(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
    create_raw_related_unit: CreateRawRelatedUnit,
) -> None:
    """A malformed related unit lacking a unit is read, not failing the query."""
    a = create_org_unit("a")
    await create_raw_related_unit([a])

    response = graphapi_post(
        """
        query ReadRelatedUnits {
            related_units {
                objects {
                    current {
                        org_unit_uuids
                        org_units_response { objects { uuid } }
                    }
                }
            }
        }
        """
    )
    assert response.errors is None
    assert one(response.data["related_units"]["objects"])["current"] == {
        "org_unit_uuids": [str(a)],
        "org_units_response": {"objects": [{"uuid": str(a)}]},
    }


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_units_update_keeps_created_relations(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
) -> None:
    """`related_units_update` sees relations created by `related_unit_create`.

    As it finds the relations of `origin` by their units, relating them again is a
    no-op, and leaving them out terminates the relation.
    """
    origin = create_org_unit("origin")
    destination = create_org_unit("destination")
    response = graphapi_post(
        """
        mutation CreateRelatedUnit($input: RelatedUnitCreateInput!) {
            related_unit_create(input: $input) { uuid }
        }
        """,
        {
            "input": {
                "org_unit_a": str(destination),
                "org_unit_b": str(origin),
                "validity": {"from": "2020-01-01"},
            }
        },
    )
    assert response.errors is None
    uuid = response.data["related_unit_create"]["uuid"]

    def relate(destinations: list[UUID]) -> None:
        response = graphapi_post(
            """
            mutation UpdateRelatedUnits($input: RelatedUnitsUpdateInput!) {
                related_units_update(input: $input) { uuid }
            }
            """,
            {
                "input": {
                    "origin": str(origin),
                    "destination": [str(d) for d in destinations],
                    "validity": {"from": "2022-01-01"},
                }
            },
        )
        assert response.errors is None

    def read() -> list[dict[str, Any]]:
        response = graphapi_post(
            """
            query ReadRelatedUnits($uuid: UUID!) {
                related_units(filter: {org_units: [$uuid]}) {
                    objects { uuid current { validity { from to } } }
                }
            }
            """,
            {"uuid": str(origin)},
        )
        assert response.errors is None
        return response.data["related_units"]["objects"]

    relate([destination])
    assert read() == [
        {
            "uuid": uuid,
            "current": {"validity": {"from": "2020-01-01T00:00:00+01:00", "to": None}},
        }
    ]

    # The relation is terminated, so it is no longer current
    relate([])
    assert read() == []


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
async def test_related_units_update_relations_are_updated_and_terminated(
    graphapi_post: GraphAPIPost,
    create_org_unit: Callable[..., UUID],
) -> None:
    """Related units created by `related_units_update` are updated and terminated
    by `related_unit_update` and `related_unit_terminate`.
    """
    origin = create_org_unit("origin")
    destination = create_org_unit("destination")
    response = graphapi_post(
        """
        mutation UpdateRelatedUnits($input: RelatedUnitsUpdateInput!) {
            related_units_update(input: $input) { uuid }
        }
        """,
        {
            "input": {
                "origin": str(origin),
                "destination": [str(destination)],
                "validity": {"from": "2020-01-01"},
            }
        },
    )
    assert response.errors is None

    def read(unit: UUID) -> list[dict[str, Any]]:
        response = graphapi_post(
            """
            query ReadRelatedUnits($uuid: UUID!) {
                related_units(
                    filter: {org_unit: {uuids: [$uuid]}, from_date: null, to_date: null}
                ) {
                    objects {
                        uuid
                        validities {
                            user_key
                            org_units_response { objects { uuid } }
                            validity { from to }
                        }
                    }
                }
            }
            """,
            {"uuid": str(unit)},
        )
        assert response.errors is None
        return response.data["related_units"]["objects"]

    # Either unit finds the relation, relating both units
    related_unit = one(read(origin))
    assert read(destination) == [related_unit]
    uuid = related_unit["uuid"]
    validity = one(related_unit["validities"])
    assert validity["user_key"] == "origin <-> destination"
    assert {o["uuid"] for o in validity["org_units_response"]["objects"]} == {
        str(origin),
        str(destination),
    }
    assert validity["validity"] == {"from": "2020-01-01T00:00:00+01:00", "to": None}

    response = graphapi_post(
        """
        mutation UpdateRelatedUnit($input: RelatedUnitUpdateInput!) {
            related_unit_update(input: $input) { uuid }
        }
        """,
        {
            "input": {
                "uuid": uuid,
                "user_key": "renamed",
                "validity": {"from": "2020-01-01"},
            }
        },
    )
    assert response.errors is None
    response = graphapi_post(
        """
        mutation TerminateRelatedUnit($input: RelatedUnitTerminateInput!) {
            related_unit_terminate(input: $input) { uuid }
        }
        """,
        {"input": {"uuid": uuid, "to": "2025-12-31"}},
    )
    assert response.errors is None

    validity = one(one(read(origin))["validities"])
    assert validity["user_key"] == "renamed"
    assert validity["validity"] == {
        "from": "2020-01-01T00:00:00+01:00",
        "to": "2025-12-31T00:00:00+01:00",
    }
