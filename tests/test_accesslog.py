# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
import json
from collections.abc import Callable
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from typing import Any
from unittest.mock import ANY
from uuid import UUID
from uuid import uuid4

import hypothesis.strategies as st
import pytest
from fastapi.encoders import jsonable_encoder
from hypothesis import HealthCheck
from hypothesis import given
from hypothesis import settings
from more_itertools import flatten
from more_itertools import one
from sqlalchemy import delete
from sqlalchemy import select
from sqlalchemy import update

from mora.access_log import AccessLogModel
from mora.access_log import access_log
from mora.auth.keycloak.models import Token
from mora.auth.middleware import NO_AUTH_MIDDLEWARE_UUID
from mora.auth.middleware import set_authenticated_user
from mora.config import Settings
from mora.db import AccessLogOperation
from mora.db import AccessLogRead
from mora.db import AsyncSession
from mora.mapping import ADMIN
from mora.util import DEFAULT_TIMEZONE
from tests.conftest import BRUCE_UUID
from tests.conftest import GraphAPIPost
from tests.conftest import SetAuth
from tests.conftest import admin_auth_uuid


async def assert_empty_access_log_tables(session) -> None:
    query = select(AccessLogOperation)
    result = list(await session.scalars(query))
    assert result == []

    query = select(AccessLogRead)
    result = list(await session.scalars(query))
    assert result == []


async def assert_one_access_log_entry(
    session,
    model: str,
    operation: str,
    uuids: list[UUID] | None = None,
    actor: UUID | None = None,
    arguments: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> None:
    actor = actor or NO_AUTH_MIDDLEWARE_UUID
    arguments = arguments or {}
    now = now or (datetime.now(tz=DEFAULT_TIMEZONE) - timedelta(minutes=1))
    uuids = uuids or []

    query = select(AccessLogOperation)
    access_log_operation = one(await session.scalars(query))

    assert access_log_operation.time > now
    assert access_log_operation.actor == actor
    assert access_log_operation.model == model

    assert access_log_operation.operation == operation
    assert access_log_operation.arguments == arguments

    query = select(AccessLogRead)
    reads = list(await session.scalars(query))
    read_uuids = []
    for read in reads:
        assert read.operation_id == access_log_operation.id
        read_uuids.append(read.uuid)

    assert read_uuids == uuids


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "True"})
async def test_access_log_database(empty_db: AsyncSession) -> None:
    """Integrationtest for reading and writing the access log."""

    await assert_empty_access_log_tables(empty_db)

    uuid = uuid4()
    access_log(
        empty_db,
        Settings(),
        "test_accesslog",
        AccessLogModel.ACCESS_LOG,
        {},
        [uuid],
    )

    await assert_one_access_log_entry(empty_db, "AccessLog", "test_accesslog", [uuid])


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "True"})
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize(
    "query,model",
    [
        ("query { registrations { objects { uuid } } }", "REGISTRATION"),
        ("query { itsystems { objects { uuid } } }", "IT_SYSTEM"),
    ],
)
async def test_access_log_reads_the_model_it_logged(
    graphapi_post: GraphAPIPost,
    create_itsystem: Callable[[dict[str, Any]], UUID],
    query: str,
    model: str,
) -> None:
    """Every read is logged as a model which the access log can read back."""
    itsystem = create_itsystem(
        {"user_key": "AD", "name": "AD", "validity": {"from": "2000-01-01"}}
    )

    response = graphapi_post(query)
    assert response.errors is None

    response = graphapi_post(
        """
        query ReadAccessLog($uuid: UUID!) {
          access_log(filter: {uuids: [$uuid]}) {
            objects { model }
          }
        }
        """,
        {"uuid": itsystem},
    )
    assert response.errors is None
    assert response.data
    assert {"model": model} in response.data["access_log"]["objects"]


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "True"})
@pytest.mark.usefixtures("empty_db")
async def test_access_log_graphql_self(graphapi_post: GraphAPIPost) -> None:
    """Integrationtest for reading and writing the access log."""

    now = datetime.now(tz=DEFAULT_TIMEZONE)

    query = """
        query ReadAccessLog {
          access_log {
            objects {
              id
              time
              actor
              model
              uuids
            }
          }
        }
    """
    # First call returns nothing, but produces an access log event
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data == {"access_log": {"objects": []}}

    # Next call reads the first calls access log event and makes another
    response = graphapi_post(query)
    assert response.errors is None
    result = one(response.data["access_log"]["objects"])

    assert datetime.fromisoformat(result["time"]) > now
    assert result["actor"] == str(await admin_auth_uuid())
    assert result["model"] == "ACCESS_LOG"
    assert result["uuids"] == []

    # This call reads both access log events (and makes yet another)
    response = graphapi_post(query)
    assert response.errors is None
    objects = response.data["access_log"]["objects"]
    old_result = one(obj for obj in objects if obj["id"] == result["id"])
    new_result = one(obj for obj in objects if obj["id"] != result["id"])

    assert old_result == result

    assert datetime.fromisoformat(new_result["time"]) > now
    assert new_result["actor"] == str(await admin_auth_uuid())
    assert new_result["model"] == "ACCESS_LOG"
    assert new_result["uuids"] == [old_result["id"]]


simple_text = st.text(alphabet=st.characters(whitelist_categories=("L",)), min_size=1)


@st.composite
def access_log_entries_and_filter(
    draw: st.DrawFn,
) -> tuple[list[dict[str, Any]], list[UUID], list[UUID], list[UUID]]:
    access_log_entries = draw(
        st.lists(
            st.fixed_dictionaries(
                {
                    "actor": st.uuids(),
                    "operation": simple_text,
                    "class_name": st.sampled_from(AccessLogModel).map(
                        lambda alm: alm.value
                    ),
                    "uuids": st.lists(st.uuids()),
                    # "time": st.datetimes(),
                }
            )
        )
    )

    def graphql_filter(values: list[Any]):
        return st.one_of(
            st.none(), st.lists(st.sampled_from(values) if values else st.nothing())
        )

    uuid_filter = draw(
        graphql_filter(list(flatten([x["uuids"] for x in access_log_entries])))
    )
    actor_filter = draw(graphql_filter([x["actor"] for x in access_log_entries]))
    model_filter = draw(
        graphql_filter(
            [AccessLogModel(x["class_name"]).name for x in access_log_entries]
        )
    )

    return (access_log_entries, uuid_filter, actor_filter, model_filter)


@pytest.mark.integration_test
@settings(
    suppress_health_check=[
        # Running multiple tests on the same database is okay; we clear the access log
        # table manually in the beginning of each test.
        HealthCheck.function_scoped_fixture,
    ],
)
@given(access_log_entries_and_filter=access_log_entries_and_filter())
# TODO: Add support for id filtering
async def test_access_log_filters(
    another_transaction,
    graphapi_post: GraphAPIPost,
    empty_db: AsyncSession,
    access_log_entries_and_filter: tuple[
        list[dict[str, Any]],
        list[UUID],
        list[UUID],
        list[UUID],
    ],
) -> None:
    """Integration equivalence test between python and SQLAlchemy filtering.

    This test ensures that filters on their own AND filters being combined works as expected.
    """
    (
        access_log_entries,
        uuid_filter,
        actor_filter,
        model_filter,
    ) = access_log_entries_and_filter

    # Remove all access log entries present since hypothesis doesn't work with
    # function-scoped fixtures.
    async with another_transaction() as (_, session):
        await session.execute(delete(AccessLogRead))
        await session.execute(delete(AccessLogOperation))

    access_filter_query = """
        query ReadAccessLog($filter: AccessLogFilter) {
          access_log(filter: $filter) {
            objects {
              id
              time
              actor
              model
              uuids
            }
          }
        }
    """

    # Test that the access log is empty
    response = graphapi_post(access_filter_query, {"filter": {}})
    assert response.errors is None
    assert response.data == {"access_log": {"objects": []}}

    # Add access log entries. Enable access logging only for these direct writes;
    # the app's own settings are unaffected, so the verifying reads below are not
    # logged.
    access_log_settings = Settings(access_log_enable=True)

    async with another_transaction() as (_, session):
        for access_event in access_log_entries:

            async def get_token() -> Token:
                return Token(azp="mo", uuid=access_event["actor"])

            async for _ in set_authenticated_user(..., session, get_token):
                # TODO: Set time somehow
                access_log(
                    session,
                    access_log_settings,
                    access_event["operation"],
                    AccessLogModel(access_event["class_name"]),
                    {},
                    access_event["uuids"],
                )

    # Test that we can see all our access log entries
    response = graphapi_post(access_filter_query, {"filter": {}})
    assert response.errors is None
    results = list(response.data["access_log"]["objects"])
    assert len(results) == len(access_log_entries)

    # Verify that the access-log logging itself is indeed disabled for this test
    response = graphapi_post(access_filter_query, {"filter": {}})
    assert response.errors is None
    results = list(response.data["access_log"]["objects"])
    assert len(results) == len(access_log_entries)

    # Create filter object
    filter_object = {}
    if uuid_filter is not None:
        filter_object["uuids"] = uuid_filter
    if actor_filter is not None:
        filter_object["actors"] = actor_filter
    if model_filter is not None:
        filter_object["models"] = model_filter
    # TODO: Add support for start + end filtering (time)

    # Calculate expected output by python filtering
    expected = access_log_entries
    if "uuids" in filter_object:
        expected = filter(
            lambda x: set(x["uuids"]).intersection(set(filter_object["uuids"])),
            expected,
        )
    if "actors" in filter_object:
        expected = filter(
            lambda x: x["actor"] in set(filter_object["actors"]), expected
        )
    if "models" in filter_object:
        expected = filter(
            lambda x: (
                AccessLogModel(x["class_name"]).name in set(filter_object["models"])
            ),
            expected,
        )
    expected = list(expected)

    # Run query and verify equivalence
    response = graphapi_post(
        access_filter_query, {"filter": jsonable_encoder(filter_object)}
    )
    assert response.errors is None
    assert response.data is not None
    objects = response.data["access_log"]["objects"]
    assert len(objects) == len(expected)


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "True"})
@pytest.mark.usefixtures("empty_db")
@pytest.mark.parametrize(
    "named_models",
    [
        set(),
        {"PERSON"},
        {"FACET"},
        {"PERSON", "FACET"},
    ],
)
async def test_access_log_filter_ids(
    graphapi_post: GraphAPIPost, named_models: set[str]
) -> None:
    """Only the entries named by `ids` are read."""
    # Reading employees and facets logs an entry of each
    response = graphapi_post(
        """
        query {
          employees { objects { uuid } }
          facets { objects { uuid } }
        }
        """
    )
    assert response.errors is None

    query = """
        query ReadAccessLog($filter: AccessLogFilter) {
          access_log(filter: $filter) {
            objects {
              id
              model
            }
          }
        }
    """
    response = graphapi_post(query)
    assert response.errors is None
    objects = response.data["access_log"]["objects"]
    assert sorted(entry["model"] for entry in objects) == ["FACET", "PERSON"]
    ids = {entry["model"]: entry["id"] for entry in objects}

    response = graphapi_post(
        query, {"filter": {"ids": [ids[model] for model in named_models]}}
    )
    assert response.errors is None
    objects = response.data["access_log"]["objects"]
    assert sorted(entry["model"] for entry in objects) == sorted(named_models)


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "True"})
@pytest.mark.parametrize(
    "bounds,expected",
    [
        # No bounds, left out or null
        ({}, {"PERSON", "FACET", "CLASS"}),
        ({"start": None, "end": None}, {"PERSON", "FACET", "CLASS"}),
        # The start is inclusive, with the end left out or null
        ({"start": "2024-02-01T00:00:00+00:00"}, {"FACET", "CLASS"}),
        ({"start": "2024-02-01T00:00:00+00:00", "end": None}, {"FACET", "CLASS"}),
        # The end is inclusive, with the start left out or null
        ({"end": "2024-02-01T00:00:00+00:00"}, {"PERSON", "FACET"}),
        ({"start": None, "end": "2024-02-01T00:00:00+00:00"}, {"PERSON", "FACET"}),
        # Both bounds are inclusive
        (
            {"start": "2024-02-01T00:00:00+00:00", "end": "2024-02-01T00:00:00+00:00"},
            {"FACET"},
        ),
    ],
)
async def test_access_log_filter_time(
    empty_db: AsyncSession,
    graphapi_post: GraphAPIPost,
    bounds: dict[str, str],
    expected: set[str],
) -> None:
    """Only the entries logged between `start` and `end` are read."""
    # Reading employees, facets and classes logs an entry of each
    response = graphapi_post(
        """
        query {
          employees { objects { uuid } }
          facets { objects { uuid } }
          classes { objects { uuid } }
        }
        """
    )
    assert response.errors is None
    # Update the times to emulate reads spread across time
    for model, time in (
        ("Bruger", datetime(2024, 1, 1, tzinfo=UTC)),
        ("Facet", datetime(2024, 2, 1, tzinfo=UTC)),
        ("Klasse", datetime(2024, 3, 1, tzinfo=UTC)),
    ):
        await empty_db.execute(
            update(AccessLogOperation)
            .where(AccessLogOperation.model == model)
            .values(time=time)
        )
    # A request opens its own session, so the rows must be committed to it
    await empty_db.commit()

    response = graphapi_post(
        """
        query ReadAccessLog($filter: AccessLogFilter) {
          access_log(filter: $filter) {
            objects {
              model
            }
          }
        }
        """,
        {"filter": bounds},
    )
    assert response.errors is None
    objects = response.data["access_log"]["objects"]
    assert sorted(entry["model"] for entry in objects) == sorted(expected)


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "False"})
async def test_access_log_disabled(empty_db: AsyncSession) -> None:
    """Disabled access log writes nothing."""

    await assert_empty_access_log_tables(empty_db)

    uuid = uuid4()
    access_log(
        empty_db,
        Settings(),
        "test_access_log",
        AccessLogModel.ACCESS_LOG,
        {},
        [uuid],
    )
    await assert_empty_access_log_tables(empty_db)


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "True"})
async def test_access_log_enabled(empty_db: AsyncSession) -> None:
    """Enabled access log writes an entry."""

    await assert_empty_access_log_tables(empty_db)

    uuid = uuid4()
    access_log(
        empty_db,
        Settings(),
        "test_access_log",
        AccessLogModel.ACCESS_LOG,
        {},
        [uuid],
    )
    await assert_one_access_log_entry(empty_db, "AccessLog", "test_access_log", [uuid])


@pytest.mark.integration_test
@pytest.mark.envvar(
    {
        "ACCESS_LOG_ENABLE": "True",
        "ACCESS_LOG_NO_LOG_UUIDS": json.dumps([str(BRUCE_UUID)]),
    }
)
@pytest.mark.usefixtures("empty_db")
async def test_access_log_disabled_for_user_graphql(
    graphapi_post: GraphAPIPost,
) -> None:
    """Reads by a no-log user neither return nor produce access events (GraphQL)."""

    query = """
        query ReadAccessLog {
          access_log {
            objects {
              id
              time
              actor
              model
              uuids
            }
          }
        }
    """
    # First call returns nothing, and produces nothing
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data == {"access_log": {"objects": []}}

    # Second call returns nothing, and produces nothing
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data == {"access_log": {"objects": []}}


@pytest.mark.integration_test
@pytest.mark.envvar(
    {"ACCESS_LOG_ENABLE": "True", "ACCESS_LOG_NO_LOG_UUIDS": json.dumps([])}
)
@pytest.mark.usefixtures("empty_db")
async def test_access_log_enabled_for_user_graphql(
    graphapi_post: GraphAPIPost,
) -> None:
    """Reads by a logged user produce access events (GraphQL)."""

    query = """
        query ReadAccessLog {
          access_log {
            objects {
              id
              time
              actor
              model
              uuids
            }
          }
        }
    """
    # First call returns nothing, but produces an access event
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data == {"access_log": {"objects": []}}

    # Second call returns first call access event, and produces yet another
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data == {"access_log": {"objects": [ANY]}}


@pytest.mark.integration_test
@pytest.mark.envvar(
    {
        "ACCESS_LOG_ENABLE": "True",
        "ACCESS_LOG_NO_LOG_UUIDS": json.dumps([str(NO_AUTH_MIDDLEWARE_UUID)]),
    }
)
async def test_access_log_disabled_for_user(empty_db: AsyncSession) -> None:
    """A read by a no-log user writes nothing."""

    await assert_empty_access_log_tables(empty_db)

    uuid = uuid4()
    access_log(
        empty_db,
        Settings(),
        "test_access_log",
        AccessLogModel.ACCESS_LOG,
        {},
        [uuid],
    )
    await assert_empty_access_log_tables(empty_db)


@pytest.mark.integration_test
@pytest.mark.envvar(
    {"ACCESS_LOG_ENABLE": "True", "ACCESS_LOG_NO_LOG_UUIDS": json.dumps([])}
)
async def test_access_log_enabled_for_user(empty_db: AsyncSession) -> None:
    """A read by a logged user writes an entry."""

    await assert_empty_access_log_tables(empty_db)

    uuid = uuid4()
    access_log(
        empty_db,
        Settings(),
        "test_access_log",
        AccessLogModel.ACCESS_LOG,
        {},
        [uuid],
    )
    await assert_one_access_log_entry(empty_db, "AccessLog", "test_access_log", [uuid])


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "True"})
@pytest.mark.usefixtures("empty_db")
async def test_access_log_graphql_cursor(
    graphapi_post: GraphAPIPost,
) -> None:
    """Ensure that access logs can be iterated without running indefinitely."""

    query = """
        query ReadAccessLog($cursor: Cursor) {
          access_log(limit: 1, cursor: $cursor) {
            objects {
                id
            }
            page_info {
              next_cursor
            }
          }
        }
    """
    # First call returns nothing, but produces an access log event
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data == {
        "access_log": {"objects": [], "page_info": {"next_cursor": None}}
    }

    # Next call reads the first calls access log event and makes another
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data == {
        "access_log": {"objects": [ANY], "page_info": {"next_cursor": None}}
    }

    # Next call reads the two first calls access log events and makes yet another
    response = graphapi_post(query)
    assert response.errors is None
    assert response.data == {
        "access_log": {"objects": [ANY], "page_info": {"next_cursor": ANY}}
    }
    next_cursor = response.data["access_log"]["page_info"]["next_cursor"]
    assert next_cursor is not None

    # Each page read creates a new access log event with a random UUID, which
    # appears on a later page whenever it sorts after the cursor. Iteration
    # still terminates because the keyset cursor strictly advances, and seen
    # events are never returned again.
    seen: list[str] = []
    for _ in range(100):
        response = graphapi_post(query, variables={"cursor": next_cursor})
        assert response.errors is None
        seen.extend(obj["id"] for obj in response.data["access_log"]["objects"])
        next_cursor = response.data["access_log"]["page_info"]["next_cursor"]
        if next_cursor is None:
            break
    else:  # pragma: no cover
        pytest.fail("access log pagination did not terminate")
    assert len(seen) == len(set(seen))


@pytest.mark.integration_test
@pytest.mark.envvar({"ACCESS_LOG_ENABLE": "True"})
@pytest.mark.usefixtures("empty_db")
async def test_accesslog_actor_object(
    set_auth: SetAuth,
    graphapi_post: GraphAPIPost,
    create_person: Callable[..., UUID],
) -> None:
    read_query = """
        query ReadActorAccess($uuid: UUID!) {
          access_log(filter: {uuids: [$uuid]}) {
            objects {
              actor_object {
                display_name
                uuid
              }
            }
          }
        }
    """
    person_uuid = str(create_person())
    bruce_uuid = str(BRUCE_UUID)

    response = graphapi_post(read_query, {"uuid": person_uuid})
    assert response.errors is None
    assert response.data
    for obj in response.data["access_log"]["objects"]:
        assert obj["actor_object"] == {"display_name": "bruce", "uuid": bruce_uuid}

    # This should update MOs database next time it parses a token.
    set_auth(ADMIN, bruce_uuid, preferred_username="new name")

    response = graphapi_post(read_query, {"uuid": person_uuid})
    assert response.errors is None
    assert response.data
    for obj in response.data["access_log"]["objects"]:
        assert obj["actor_object"] == {"display_name": "new name", "uuid": bruce_uuid}
