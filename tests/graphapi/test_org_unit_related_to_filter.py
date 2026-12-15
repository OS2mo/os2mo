# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest

from ..conftest import GraphAPIPost


@pytest.fixture
def relate(graphapi_post: GraphAPIPost) -> Callable[..., None]:
    def inner(a: UUID, b: UUID, validity: dict[str, Any]) -> None:
        response = graphapi_post(
            """
            mutation CreateRelatedUnit($input: RelatedUnitCreateInput!) {
                related_unit_create(input: $input) { uuid }
            }
            """,
            {
                "input": {
                    "org_unit_a": str(a),
                    "org_unit_b": str(b),
                    "validity": validity,
                }
            },
        )
        assert response.errors is None

    return inner


@pytest.fixture
def read_org_units(graphapi_post: GraphAPIPost) -> Callable[[dict[str, Any]], set[str]]:
    def inner(filter: dict[str, Any]) -> set[str]:
        response = graphapi_post(
            """
            query ReadOrgUnits($filter: OrganisationUnitFilter) {
                org_units(filter: $filter) {
                    objects { current { user_key } }
                }
            }
            """,
            {"filter": filter},
        )
        assert response.errors is None
        return {
            obj["current"]["user_key"] for obj in response.data["org_units"]["objects"]
        }

    return inner


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize(
    ("filter", "expected"),
    [
        # The units related to a unit, but not the unit itself
        ({"related_to": {"user_keys": ["a"]}}, {"b", "c"}),
        ({"related_to": {"user_keys": ["b"]}}, {"a"}),
        # Related units both matching the nested filter are related to each other
        ({"related_to": {"user_keys": ["a", "b"]}}, {"a", "b", "c"}),
        # A unit without related units is related to nothing
        ({"related_to": {"user_keys": ["d"]}}, set()),
        # `{}` finds the units with related units, `None` those without
        ({"related_to": {}}, {"a", "b", "c"}),
        ({"related_to": None}, {"d", "e", "f"}),
        # Ended related units only relate units within their validity
        ({"related_to": {"user_keys": ["e"]}}, set()),
        (
            {"from_date": None, "to_date": None, "related_to": {"user_keys": ["e"]}},
            {"f"},
        ),
        # The filter is combined with the rest of the filter
        (
            {"user_keys": ["b", "d"], "related_to": {"user_keys": ["a"]}},
            {"b"},
        ),
    ],
)
def test_related_to_filter(
    create_org_unit: Callable[..., UUID],
    relate: Callable[..., None],
    read_org_units: Callable[[dict[str, Any]], set[str]],
    filter: dict[str, Any],
    expected: set[str],
) -> None:
    a = create_org_unit("a")
    b = create_org_unit("b")
    c = create_org_unit("c")
    create_org_unit("d")
    e = create_org_unit("e")
    f = create_org_unit("f")
    relate(a, b, {"from": "2020-01-01"})
    relate(c, a, {"from": "2020-01-01"})
    relate(e, f, {"from": "2020-01-01", "to": "2021-01-01"})

    assert read_org_units(filter) == expected


@pytest.mark.integration_test
@pytest.mark.usefixtures("empty_db")
def test_related_to_filter_by_uuid(
    create_org_unit: Callable[..., UUID],
    relate: Callable[..., None],
    read_org_units: Callable[[dict[str, Any]], set[str]],
) -> None:
    a = create_org_unit("a")
    b = create_org_unit("b")
    c = create_org_unit("c")
    relate(a, b, {"from": "2020-01-01"})
    relate(c, a, {"from": "2020-01-01"})

    assert read_org_units({"related_to": {"uuids": [str(a)]}}) == {"b", "c"}
    assert read_org_units({"related_to": {"uuids": [str(b)]}}) == {"a"}
