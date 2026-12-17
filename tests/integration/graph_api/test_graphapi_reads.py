# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
import pytest

from tests.conftest import GraphAPIPost


@pytest.fixture(autouse=True)
async def load_fixture_data(fixture_db):
    """Class scoped sample structure.

    We only do reads in this integration test, so there is no reason for us to
    load data before and db_reset after every function.
    """
    yield


UUID_SEARCHABLE_FIELDS = [
    "addresses",
    "associations",
    "classes",
    "employees",
    "engagements",
    "facets",
    "itsystems",
    "itusers",
    "kles",
    "leaves",
    "managers",
    "org_units",
    "related_units",
    "rolebindings",
]


@pytest.mark.integration_test
def test_regression_51523_1(graphapi_post):
    query = """
        query TestQuery {
            org_units(filter: {uuids: ["deadbeef-dead-beef-0000-000000000000"]}) {
                objects {
                    uuid
                }
            }
        }
    """
    response = graphapi_post(query)

    assert response.errors is None
    assert response.data
    assert response.data["org_units"]["objects"] == []


@pytest.mark.integration_test
def test_regression_51523_2(graphapi_post):
    query = """
        query TestQuery {
            org_units(filter: {uuids: ["deadbeef-dead-beef-0000-000000000000"]}) {
                objects {
                    objects {
                        uuid
                    }
                }
            }
        }
    """
    response = graphapi_post(query)

    assert response.errors is None
    assert response.data
    assert response.data["org_units"]["objects"] == []


@pytest.mark.integration_test
@pytest.mark.parametrize("field", UUID_SEARCHABLE_FIELDS)
def test_regression_51523_generalised(graphapi_post: GraphAPIPost, field):
    query = f"""
        query TestQuery {{
            {field}(filter: {{uuids: ["deadbeef-dead-beef-0000-000000000000"]}}) {{
                objects {{
                    uuid
                }}
            }}
        }}
    """
    response = graphapi_post(query)

    assert response.errors is None
    assert response.data
    assert response.data[field]["objects"] == []
