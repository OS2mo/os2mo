# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
import asyncio
import json
import os
import secrets
from collections.abc import AsyncGenerator
from collections.abc import AsyncIterator
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Collection
from collections.abc import Generator
from collections.abc import Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from operator import itemgetter
from typing import Any
from typing import AsyncContextManager
from typing import Protocol
from typing import TypeVar
from unittest.mock import AsyncMock
from unittest.mock import patch
from uuid import UUID
from uuid import uuid4

import pytest
import requests
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from fastramqpi.os2mo_dar_client.dar_client import AsyncDARClient
from hypothesis import Verbosity
from hypothesis import settings as h_settings
from hypothesis import strategies as st
from hypothesis.database import InMemoryExampleDatabase
from more_itertools import always_iterable
from more_itertools import one
from sqlalchemy import func
from sqlalchemy import text
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette_context import request_cycle_context
from tenacity import stop_after_attempt
from tenacity import wait_none

from mora import common
from mora import db
from mora import mapping
from mora import util
from mora.app import create_app
from mora.auth import middleware as auth_middleware
from mora.auth.keycloak.oidc import Token
from mora.auth.keycloak.oidc import fetch_token
from mora.auth.keycloak.oidc import token_getter
from mora.common import get_connector
from mora.config import get_settings
from mora.graphapi import schema
from mora.graphapi.gmodels.mo import Validity as GValidity
from mora.graphapi.permissions import ALL_PERMISSIONS
from mora.graphapi.schema import Policy
from mora.graphapi.version import LATEST_VERSION
from mora.service.org import ConfiguredOrganisation
from mora.testing import EMPTY_DB_TEMPLATE
from mora.testing import copy_database
from mora.testing import setup as setup_empty_db_template
from mora.testing import superuser_connection
from mora.triggers import Trigger
from oio_rest.config import Settings as LoraSettings
from oio_rest.config import get_settings as lora_get_settings
from oio_rest.organisation import Organisation
from ramodels.mo import Validity
from tests.hypothesis_utils import validity_model_strat
from tests.util import MockAioresponses
from tests.util import darmock
from tests.util import load_sample_structures

T = TypeVar("T")
YieldFixture = Generator[T, None, None]
AsyncYieldFixture = AsyncGenerator[T, None]


# Configs + fixtures
h_db = InMemoryExampleDatabase()
h_settings.register_profile("ci", max_examples=30, deadline=None, database=h_db)
h_settings.register_profile("dev", max_examples=10, deadline=None, database=h_db)
h_settings.register_profile(
    "debug", max_examples=10, verbosity=Verbosity.verbose, database=h_db
)
h_settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "dev"))


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    # Remove FastRAMQPI fixtures
    # This list should match the list in FastRAMQPIs: pytest_collection_modifyitems
    fastramqpi_integration_test_fixtures = [
        "passthrough_backing_services",
        "fastramqpi_database_setup",
        "fastramqpi_database_isolation",
        "os2mo_database_isolation",
        "amqp_queue_isolation",
        "amqp_event_emitter",
        "graphql_events_quick_fetch",
        "graphql_events_quick_retry",
    ]
    for item in items:
        if item.get_closest_marker("integration_test"):
            for fixture in fastramqpi_integration_test_fixtures:
                if fixture in item.fixturenames:
                    item.fixturenames.remove(fixture)
    # httpx
    for item in items:
        item.add_marker(pytest.mark.respx(using="httpx"))


@pytest.fixture(autouse=True)
def set_testing_environment_variables() -> None:
    os.environ["TESTING"] = "True"
    os.environ["PYTEST_RUNNING"] = "True"


st.register_type_strategy(Validity, validity_model_strat())
st.register_type_strategy(GValidity, validity_model_strat())


@pytest.fixture(autouse=True)
def clear_configured_organisation():
    ConfiguredOrganisation.clear()


@pytest.fixture(autouse=True)
def clear_actor_cache():
    auth_middleware._actor_cache.clear()


@pytest.fixture(autouse=True)
def clear_settings_cache() -> YieldFixture[None]:
    """Clear the ``get_settings`` caches so each test reads its env overrides freshly."""
    get_settings.cache_clear()
    lora_get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    lora_get_settings.cache_clear()


BRUCE_UUID = UUID("99e7b256-7dfa-4ee8-95c6-e3abe82e236a")
ALVIDA_UUID = UUID("0fb62199-cb9e-4083-ba45-2a63bfd142d7")
ACTIVE_DIRECTORY_UUID = UUID("59c135c9-2b15-41cc-97c8-b5dff7180beb")

# Serviceplatformen certificate fixtures: one valid, one empty.
SP_CERTIFICATE_PATH = "tests/fixtures/sp_certificate.pem"
SP_CERTIFICATE_EMPTY_PATH = "tests/fixtures/sp_certificate_empty.pem"
SP_UUID = "12345678-9abc-def1-1111-111111111111"

# Minimal SF1520 PersonLookupResponse, just enough for `get_citizen` to parse.
SP_RESPONSE = (
    "<Envelope><Body><PersonLookupResponse>"
    "<persondata><navn><fornavn>John</fornavn><efternavn>Doe</efternavn></navn></persondata>"
    "<adresse><aktuelAdresse></aktuelAdresse></adresse>"
    "<relationer><mor><personnummer>0101010101</personnummer></mor></relationer>"
    "</PersonLookupResponse></Body></Envelope>"
)


READ_PERMISSIONS = {"os2mo-reader"}


async def fake_auth() -> Token:
    return Token(
        azp="vue",
        email="bruce@kung.fu",
        preferred_username="bruce",
        roles={"os2mo-service_api"} | READ_PERMISSIONS,
        uuid=str(BRUCE_UUID),
    )


async def serviceapiless_auth() -> Token:
    auth = await fake_auth()
    auth.roles = set()
    return auth


async def admin_auth() -> Token:
    auth = await fake_auth()
    auth.roles = {"os2mo-service_api"}.union(ALL_PERMISSIONS)
    return auth


async def admin_auth_uuid() -> UUID:
    token = await admin_auth()
    return token.uuid


def admin_token_getter() -> Callable[[], Awaitable[Token]]:
    async def get_fake_admin_token():
        token = await admin_auth()
        return token

    return get_fake_admin_token


def token_getter_of(*roles: str) -> Callable[[], Awaitable[Token]]:
    """Get a callable returning a token carrying *roles* and nothing else."""

    async def get_fake_token() -> Token:
        auth = await fake_auth()
        auth.roles = set(roles)
        return auth

    return get_fake_token


SetAuth = Callable[[str | Collection[str] | None, UUID | str | None, str], None]


class SetRules(Protocol):
    def __call__(
        self,
        role: str,
        collection: db.Collection,
        fields: Iterable[str],
        condition: str = "true",
    ) -> Awaitable[None]: ...


SetWriteRules = Callable[[str, str, str], Awaitable[None]]
SetPolicies = Callable[[list[Policy]], None]


@pytest.fixture
def set_auth(
    fastapi_admin_test_app: FastAPI,
) -> SetAuth:
    """Set authentication token used by GraphAPIPost.

    The role may be given as a single role or as a collection of roles.
    """

    def _set_auth(
        role: str | Collection[str] | None = None,
        user_uuid: UUID | str | None = None,
        preferred_username: str = "bruce",
    ) -> None:
        token_data = {
            "acr": "1",
            "allowed-origins": ["http://localhost:5001"],
            "azp": "vue",
            "email": "bruce@kung.fu",
            "email_verified": False,
            "exp": 1621779689,
            "family_name": "Lee",
            "given_name": "Bruce",
            "iat": 1621779389,
            "iss": "http://localhost:8081/auth/realms/mo",
            "jti": "25dbb58d-b3cb-4880-8b51-8b92ada4528a",
            "name": "Bruce Lee",
            "preferred_username": preferred_username,
            "scope": "email profile",
            "session_state": "d94f8dc3-d930-49b3-a9dd-9cdc1893b86a",
            "sub": "c420894f-36ba-4cd5-b4f8-1b24bd8c53db",
            "typ": "Bearer",
            "uuid": str(user_uuid) if user_uuid is not None else None,
        }
        roles = set(always_iterable(role))
        if "os2mo-admin" in roles:
            roles |= ALL_PERMISSIONS
        if "os2mo-owner" in roles:
            roles |= READ_PERMISSIONS
        if roles:
            token_data["roles"] = roles
        token = Token.parse_obj(token_data)

        def _auth():
            return token

        def _token_getter():
            async def _get():
                return token

            return _get

        fastapi_admin_test_app.dependency_overrides[fetch_token] = _auth
        fastapi_admin_test_app.dependency_overrides[token_getter] = _token_getter

    return _set_auth


class SessionmakerMaker:
    def __init__(self, sessionmaker) -> None:
        self.sessionmaker = sessionmaker
        self.database_name = None

    def get_sessionmaker(self, _):
        return self.sessionmaker

    def get_database_name(self):
        if self.database_name is None:
            pytest.fail(
                "Improperly-configured test: you are probably trying to access the database without requesting a database fixture"
            )
        return self.database_name


class FakeDatabaseSession:
    def __getattr__(self, attr):
        if attr == "begin":

            @asynccontextmanager
            async def session_begin():
                yield

            return session_begin
        elif attr == "rollback":
            # rollback allowed so we can test GraphQL fails, e.g. schema
            # validation functions.
            async def noop(): ...

            return noop
        elif attr == "under_testing_with_fake_db":
            return True
        else:
            pytest.fail("This test is not connected to a database")


@pytest.fixture
def sessionmakermaker() -> SessionmakerMaker:
    @asynccontextmanager
    async def sessionmaker():
        yield FakeDatabaseSession()

    return SessionmakerMaker(sessionmaker=sessionmaker)


@pytest.fixture(autouse=True)
async def mocked_context() -> YieldFixture[None]:
    """
    Testing code that relies on context vars without a full test client / app.
    https://starlette-context.readthedocs.io/en/latest/testing.html
    """
    # NOTE: This fixture MUST be async to ensure the context is propagated correctly
    # to the tests.
    assert asyncio.get_running_loop()
    data = {db._DB_SESSION_CONTEXT_KEY: FakeDatabaseSession()}
    with request_cycle_context(data):
        yield


@pytest.fixture(autouse=True)
def clear_trigger_registry() -> None:
    """Clear the process-global `Trigger.registry` before every test.

    `Trigger.registry` is a class attribute shared across the whole process,
    essentially a global variable that otherwise leaks between `create_app`
    calls.

    App startup only ever adds to the registry (it never clears), so without
    this a trigger one test registers would leak into all following tests.
    """
    Trigger.registry = {}


@pytest.fixture
def fastapi_test_app(monkeypatch, sessionmakermaker) -> FastAPI:
    app = create_app()
    monkeypatch.setattr(db, "_get_sessionmaker", sessionmakermaker.get_sessionmaker)
    app.dependency_overrides[fetch_token] = admin_auth
    app.dependency_overrides[token_getter] = admin_token_getter
    return app


@pytest.fixture
def fastapi_admin_test_app(monkeypatch, sessionmakermaker) -> FastAPI:
    app = create_app()
    monkeypatch.setattr(db, "_get_sessionmaker", sessionmakermaker.get_sessionmaker)
    app.dependency_overrides[fetch_token] = admin_auth
    app.dependency_overrides[token_getter] = admin_token_getter
    return app


@pytest.fixture(scope="session")
def latest_graphql_url() -> str:
    return f"/graphql/v{LATEST_VERSION.value}"


@pytest.fixture
def raw_client(monkeypatch, sessionmakermaker) -> YieldFixture[TestClient]:
    """Fixture yielding a FastAPI test client."""
    app = create_app()
    monkeypatch.setattr(db, "_get_sessionmaker", sessionmakermaker.get_sessionmaker)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def service_client(fastapi_test_app: FastAPI) -> YieldFixture[TestClient]:
    """Fixture yielding a FastAPI test client."""
    with TestClient(fastapi_test_app) as client:
        yield client


@pytest.fixture
def admin_client(fastapi_admin_test_app: FastAPI) -> YieldFixture[TestClient]:
    """Fixture yielding a FastAPI test client."""
    with TestClient(fastapi_admin_test_app) as client:
        yield client


@pytest.fixture
def fetch_metrics(service_client: TestClient) -> Callable[[], str]:
    """Fixture yielding a callable returning the exposition text of /metrics."""

    def inner() -> str:
        # The metrics are calculated, but not returned on the first request...
        service_client.request("GET", "/metrics")
        response = service_client.request("GET", "/metrics")
        assert response.status_code == 200
        metrics = response.text
        return metrics

    return inner


@pytest.fixture
def service_client_not_raising(fastapi_test_app: FastAPI) -> YieldFixture[TestClient]:
    """Fixture yielding a FastAPI test client."""
    with TestClient(fastapi_test_app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture(scope="session")
def lora_settings() -> LoraSettings:
    return LoraSettings()


@pytest.fixture(scope="session")
async def superuser(lora_settings: LoraSettings) -> AsyncYieldFixture[AsyncConnection]:
    async with superuser_connection(lora_settings) as connection:
        yield connection


@asynccontextmanager
async def _database_copy(superuser: AsyncConnection, source: str) -> AsyncIterator[str]:
    """Copy database and return the copy's name."""
    # Generate random destination name to support reentrancy for the same source
    destination = f"{source}_copy_{secrets.token_hex(4)}"
    await copy_database(superuser, source, destination)
    yield destination
    await superuser.execute(text(f"drop database if exists {destination} with (force)"))


def _create_sessionmaker(lora_settings: LoraSettings, database_name: str):
    return db.create_sessionmaker(
        user=lora_settings.db_user,
        password=lora_settings.db_password,
        host=lora_settings.db_host,
        name=database_name,
    )


@asynccontextmanager
async def _use_session(
    lora_settings: LoraSettings, database_name: str
) -> AsyncIterator[tuple[async_sessionmaker, db.AsyncSession]]:
    """Patch mora to connect to the provided `database_name`."""
    sessionmaker = _create_sessionmaker(lora_settings, database_name)
    engine = sessionmaker.kw["bind"]
    try:
        async with sessionmaker() as session, session.begin():
            data = {db._DB_SESSION_CONTEXT_KEY: session}
            with request_cycle_context(data):
                yield sessionmaker, session
    finally:
        await engine.dispose()


AnotherTransaction = Callable[
    [],
    AsyncContextManager[tuple[async_sessionmaker, db.AsyncSession]],
]


@pytest.fixture
async def another_transaction(
    lora_settings: LoraSettings, sessionmakermaker: SessionmakerMaker
) -> AnotherTransaction:
    """This fixture can be used as an async context manager to create a
    separate database transaction.

    Remember that web requests - such as those made with the graphapi_post and
    service_client fixtures - already run in their own transaction.

    This fixture should be used when calls are made directly, e.g. with the
    lora connector or when loading data.
    """

    def inner() -> AsyncContextManager[tuple[async_sessionmaker, db.AsyncSession]]:
        return _use_session(lora_settings, sessionmakermaker.get_database_name())

    return inner


@pytest.fixture(scope="session")
async def empty_database_template() -> AsyncYieldFixture[str]:
    await setup_empty_db_template()
    yield EMPTY_DB_TEMPLATE


@pytest.fixture(scope="session")
async def fixture_database_template(
    superuser: AsyncConnection,
    lora_settings: LoraSettings,
    empty_database_template: str,
) -> AsyncYieldFixture[str]:
    async with _database_copy(superuser, empty_database_template) as database_name:
        # Load fixture data
        async with _use_session(lora_settings, database_name):
            await load_sample_structures()
        yield database_name


@pytest.fixture
async def empty_db(
    superuser: AsyncConnection,
    lora_settings: LoraSettings,
    empty_database_template: str,
    sessionmakermaker: SessionmakerMaker,
) -> AsyncYieldFixture[async_sessionmaker]:
    async with (
        _database_copy(superuser, empty_database_template) as database_name,
        _use_session(lora_settings, database_name) as (sessionmaker, session),
    ):
        sessionmakermaker.sessionmaker = sessionmaker
        sessionmakermaker.database_name = database_name
        yield session


@pytest.fixture
async def fixture_db(
    superuser: AsyncConnection,
    lora_settings: LoraSettings,
    fixture_database_template: str,
    sessionmakermaker: SessionmakerMaker,
) -> AsyncYieldFixture[async_sessionmaker]:
    async with (
        _database_copy(superuser, fixture_database_template) as database_name,
        _use_session(lora_settings, database_name) as (sessionmaker, session),
    ):
        sessionmakermaker.sessionmaker = sessionmaker
        sessionmakermaker.database_name = database_name
        yield session


@dataclass
class GQLResponse:
    data: dict | None
    errors: list[dict] | None
    extensions: dict | None
    status_code: int


# The one error a denial produces. Anything else is a genuine failure, not a
# permission decision, so the assertions below keep the two apart
DENIED = "No policy approved the access"


def assert_granted(response: GQLResponse) -> None:
    """Assert a policy approved the access."""
    assert response.errors is None


def assert_denied(response: GQLResponse) -> None:
    """Assert no policy approved the access, and nothing else went wrong."""
    assert response.errors is not None
    assert one(response.errors)["message"] == DENIED


class GraphAPIPost(Protocol):
    def __call__(
        self,
        query: str,
        variables: dict[str, Any] | None = None,
        url: str = latest_graphql_url,
    ) -> GQLResponse: ...


@pytest.fixture
def graphapi_post(admin_client: TestClient, latest_graphql_url: str) -> GraphAPIPost:
    def _post(
        query: str,
        variables: dict[str, Any] | None = None,
        url: str = latest_graphql_url,
    ) -> GQLResponse:
        response = admin_client.post(
            url, json=jsonable_encoder({"query": query, "variables": variables})
        )
        data = response.json().get("data")
        errors = response.json().get("errors")
        extensions = response.json().get("extensions")
        status_code = response.status_code
        return GQLResponse(
            data=data, errors=errors, extensions=extensions, status_code=status_code
        )

    yield _post


@dataclass
class ServiceAPIResponse:
    data: dict | None
    status_code: int | None
    errors: list[Any] | None


@pytest.fixture
def serviceapi_post(service_client: TestClient):
    def _post(
        url: str,
        variables: dict[str, Any] | None = None,
        method: str = "get",
    ) -> ServiceAPIResponse:
        try:
            match method.lower():
                case "get":
                    response = service_client.request("GET", url, json=variables)
                case "post":
                    response = service_client.request("POST", url, json=variables)
                case _:
                    response = None

            if not response:
                return None

            return ServiceAPIResponse(
                status_code=response.status_code, data=response.json(), errors=None
            )
        except Exception as e:
            return ServiceAPIResponse(status_code=None, data=None, errors=[e])

    yield _post


def gen_organisation(
    uuid: UUID | None = None,
    name: str = "name",
    user_key: str = "user_key",
) -> dict[str, Any]:
    uuid = uuid or uuid4()
    organisation = {
        "id": str(uuid),
        "registreringer": [
            {
                "attributter": {
                    "organisationegenskaber": [
                        {
                            "brugervendtnoegle": user_key,
                            "organisationsnavn": name,
                        }
                    ]
                },
                "tilstande": {"organisationgyldighed": [{"gyldighed": "Aktiv"}]},
            }
        ],
    }
    return organisation


@pytest.fixture(autouse=True)
def passthrough_test_app_calls(request, respx_mock) -> None:
    """
    By default, RESPX asserts that all HTTPX requests are mocked. This is normally
    fine, but in many of our tests, we want to _both_ make real calls to the OS2mo
    FastAPI TestApp while simultaneously mocking the underlying calls to the LoRa app.

    [1] https://lundberg.github.io/respx/api/#configuration
    """
    respx_mock.route(name="mo", url__startswith="http://testserver/").pass_through()
    if "integration_test" in request.keywords:
        respx_mock.route(
            name="lora", url__startswith="http://localhost/lora/"
        ).pass_through()

    yield

    # RESPX asserts that every route - including the pass-through ones - were called.
    # We don't know if the tests will call MO/LoRa, so we have to remove those routes
    # before the check.
    respx_mock.pop("mo")
    if "integration_test" in request.keywords:
        respx_mock.pop("lora")


@pytest.fixture
def mock_organisation(monkeypatch) -> UUID:
    organisation = gen_organisation()

    monkeypatch.setattr(
        Organisation,
        "get_objects_direct",
        AsyncMock(return_value={"results": [[organisation]]}),
    )
    return organisation["id"]


@pytest.fixture
def mock_get_valid_organisations() -> YieldFixture[UUID]:
    organisation = gen_organisation()

    reg = one(organisation["registreringer"])
    attrs = one(reg["attributter"]["organisationegenskaber"])
    mocked_organisation = {
        "name": attrs["organisationsnavn"],
        "user_key": attrs["brugervendtnoegle"],
        "uuid": organisation["id"],
    }
    with patch("mora.service.org.get_valid_organisations") as mock:
        mock.return_value = [mocked_organisation]
        yield UUID(mocked_organisation["uuid"])


@pytest.fixture
@pytest.mark.usefixtures("fixture_db")
def org_uuids(graphapi_post: GraphAPIPost) -> list[UUID]:
    parent_uuids_query = """
        query FetchOrgUUIDs {
            org_units {
                objects {
                    uuid
                }
            }
        }
    """
    response = graphapi_post(parent_uuids_query)
    assert response.errors is None
    uuids = list(
        map(UUID, map(itemgetter("uuid"), response.data["org_units"]["objects"]))
    )
    return uuids


@pytest.fixture
@pytest.mark.usefixtures("fixture_db")
def employee_uuids(graphapi_post: GraphAPIPost) -> list[UUID]:
    parent_uuids_query = """
        query FetchEmployeeUUIDs {
            employees {
                objects {
                    uuid
                }
            }
        }
    """
    response = graphapi_post(parent_uuids_query)
    assert response.errors is None
    uuids = list(
        map(UUID, map(itemgetter("uuid"), response.data["employees"]["objects"]))
    )
    return uuids


@pytest.fixture
@pytest.mark.usefixtures("fixture_db")
def employee_and_engagement_uuids(
    graphapi_post: GraphAPIPost,
) -> list[tuple[UUID, UUID]]:
    employee_and_engagement_uuids_query = """
        query FetchEmployeeUUIDs {
            employees {
                objects {
                    objects {
                        uuid
                        engagements {
                            uuid
                        }
                    }
                }
            }
        }
    """
    response = graphapi_post(employee_and_engagement_uuids_query)
    assert response.errors is None
    uuids_and_engagements = [
        {
            "uuid": UUID(obj["uuid"]),
            "engagement_uuids": [
                UUID(engagement["uuid"]) for engagement in obj.get("engagements", [])
            ],
        }
        for employee in response.data["employees"]["objects"]
        for obj in employee["objects"]
        if obj.get("engagements")
    ]

    return uuids_and_engagements


@pytest.fixture
@pytest.mark.usefixtures("fixture_db")
def trade_union_uuids(graphapi_post: GraphAPIPost) -> list[UUID]:
    # Fixture that creates the facet "medarbejderorganisation" and a class under that facet called "AC (Akademikerne)"
    facet_mutate_query = """
        mutation CreateFacet($input: FacetCreateInput!) {
            facet_create(input: $input) {
                uuid
            }
        }
    """

    facet_response = graphapi_post(
        facet_mutate_query,
        {
            "input": {
                "user_key": "medarbejderorganisation",
                "validity": {"from": "2017-01-01T00:00:00+01:00"},
            }
        },
    )
    assert facet_response.errors is None
    assert facet_response.data is not None

    class_mutate_query = """
        mutation CreateClass($input: ClassCreateInput!) {
            class_create(input: $input) {
                uuid
            }
        }
    """
    class_response = graphapi_post(
        class_mutate_query,
        {
            "input": {
                "name": "AC (Akademikerne)",
                "user_key": "ac",
                "facet_uuid": facet_response.data["facet_create"]["uuid"],
                "validity": {"from": "2017-01-02T00:00:00+01:00"},
            }
        },
    )
    assert class_response.errors is None
    assert class_response.data is not None

    classes_query = """
        query FetchDynamicClasses {
            classes(filter: {facet: {user_keys: "medarbejderorganisation"}}) {
                objects {
                    uuid
                }
            }
        }
    """
    response = graphapi_post(classes_query)
    assert response.errors is None
    assert response.data is not None
    return [UUID(obj["uuid"]) for obj in response.data["classes"]["objects"]]


@pytest.fixture
@pytest.mark.usefixtures("fixture_db")
def itsystem_uuids(graphapi_post: GraphAPIPost) -> list[UUID]:
    itsystem_uuids_query = """
        query FetchITSystemUUIDs {
            itsystems {
                objects {
                    uuid
                }
            }
        }
    """
    response = graphapi_post(itsystem_uuids_query)
    assert response.errors is None
    uuids = list(
        map(UUID, map(itemgetter("uuid"), response.data["itsystems"]["objects"]))
    )
    return uuids


@pytest.fixture
@pytest.mark.usefixtures("fixture_db")
def ituser_uuids(graphapi_post: GraphAPIPost) -> list[UUID]:
    ituser_uuids_query = """
        query FetchITSystemUUIDs {
            itusers {
                objects {
                    uuid
                }
            }
        }
    """
    response = graphapi_post(ituser_uuids_query)
    assert response.errors is None
    uuids = list(
        map(UUID, map(itemgetter("uuid"), response.data["itusers"]["objects"]))
    )
    return uuids


@pytest.fixture
def without_dar_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid production retry delays when testing persistent DAR failures."""
    retry_policy = AsyncDARClient._fetch_non_chunked.retry
    monkeypatch.setattr(retry_policy, "stop", stop_after_attempt(1))
    monkeypatch.setattr(retry_policy, "wait", wait_none())


@pytest.fixture
def darmocked():
    with darmock() as mock:
        yield mock


@pytest.fixture
def mockaio():
    with MockAioresponses(["dawa-autocomplete.json"]) as mock:
        yield mock


def get_keycloak_token() -> str:
    """Get OIDC token from Keycloak to send to MOs backend.

    Returns:
        Encoded OIDC token from Keycloak
    """
    r = requests.post(
        "http://keycloak:8080/auth/realms/mo/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "mo-frontend",
            "username": "alvida",
            "password": "alvida",
        },
    )
    return r.json()["access_token"]


@pytest.fixture
def auth_headers():
    return {"Authorization": f"Bearer {get_keycloak_token()}"}


@pytest.fixture
def create_org(graphapi_post: GraphAPIPost) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        org_create_mutation = """
            mutation CreateOrganisation($input: OrganisationCreate!) {
                org_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(org_create_mutation, {"input": input})
        assert response.errors is None
        assert response.data
        org_uuid = response.data["org_create"]["uuid"]
        return org_uuid

    return inner


@pytest.fixture
def root_org(create_org: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_org({"municipality_code": None})


@pytest.fixture
def create_org_unit(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[..., UUID]:
    def inner(
        user_key: str,
        parent: UUID | None = None,
        validity: dict[str, Any] | None = None,
        org_unit_type: UUID | None = None,
    ) -> UUID:
        mutate_query = """
            mutation CreateOrgUnit($input: OrganisationUnitCreateInput!) {
                org_unit_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(
            query=mutate_query,
            variables={
                "input": {
                    "name": user_key,
                    "user_key": user_key,
                    "parent": parent,
                    "validity": validity or {"from": "1970-01-01T00:00:00Z"},
                    "org_unit_type": org_unit_type or uuid4(),
                }
            },
        )
        assert response.errors is None
        assert response.data
        return UUID(response.data["org_unit_create"]["uuid"])

    return inner


@pytest.fixture
def update_org_unit(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation UpdateOrganisationUnit($input: OrganisationUnitUpdateInput!) {
                org_unit_update(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["org_unit_update"]["uuid"])

    return inner


@pytest.fixture
def create_person(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any] | None], UUID]:
    def inner(input: dict[str, Any] | None = None) -> UUID:
        input = input or {
            "given_name": str(uuid4()),
            "surname": str(uuid4()),
        }

        mutate_query = """
            mutation CreatePerson($input: EmployeeCreateInput!) {
                employee_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["employee_create"]["uuid"])

    return inner


@pytest.fixture
def alice(create_person: Callable[[dict[str, Any] | None], UUID]) -> UUID:
    return create_person(
        {
            "given_name": "Alice",
            "surname": "Nielsen",
            "cpr_number": "0706991234",
        }
    )


@pytest.fixture
def bob(create_person: Callable[[dict[str, Any] | None], UUID]) -> UUID:
    return create_person(
        {
            "given_name": "Bob",
            "surname": "Jensen",
            "cpr_number": "1503992345",
        }
    )


@pytest.fixture
def person(alice: UUID) -> UUID:
    return alice


class UploadFile(Protocol):
    def __call__(
        self,
        filename: str,
        content: bytes,
        force: bool = False,
        file_store: str = "EXPORTS",
    ) -> GQLResponse: ...


@pytest.fixture
def upload_file(admin_client: TestClient, latest_graphql_url: str) -> UploadFile:
    """Upload a file through GraphQL."""

    def inner(
        filename: str,
        content: bytes,
        force: bool = False,
        file_store: str = "EXPORTS",
    ) -> GQLResponse:
        mutate_query = """
            mutation UploadFile($file_store: FileStore!, $file: Upload!, $force: Boolean!) {
                upload_file(file_store: $file_store, file: $file, force: $force)
            }
        """
        variables = {"file_store": file_store, "file": None, "force": force}
        file_map = {"file": ["variables.file"]}
        response = admin_client.post(
            latest_graphql_url,
            data={
                "operations": json.dumps(
                    {"query": mutate_query, "variables": variables}
                ),
                "map": json.dumps(file_map),
            },
            files={"file": (filename, content)},
        )
        return GQLResponse(
            data=response.json().get("data"),
            errors=response.json().get("errors"),
            extensions=response.json().get("extensions"),
            status_code=response.status_code,
        )

    return inner


@pytest.fixture
def update_person(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation UpdatePerson($input: EmployeeUpdateInput!) {
                employee_update(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["employee_update"]["uuid"])

    return inner


@pytest.fixture
def create_engagement(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation CreateEngagement($input: EngagementCreateInput!) {
                engagement_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["engagement_create"]["uuid"])

    return inner


@pytest.fixture
def update_engagement(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation UpdateEngagement($input: EngagementUpdateInput!) {
                engagement_update(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["engagement_update"]["uuid"])

    return inner


CreateRawRelatedUnit = Callable[[list[UUID]], Awaitable[UUID]]


@pytest.fixture
def create_raw_related_unit(
    another_transaction: AnotherTransaction, root_org: UUID
) -> CreateRawRelatedUnit:
    """Create a related unit directly in LoRa, relating any number of units.

    Unlike the mutators, which relate exactly two units, this can create
    malformed related units.
    """

    async def inner(units: list[UUID]) -> UUID:
        payload = common.create_organisationsfunktion_payload(
            funktionsnavn=mapping.RELATED_UNIT_KEY,
            valid_from=util.parsedatetime("2020-01-01"),
            valid_to=util.POSITIVE_INFINITY,
            brugervendtnoegle="raw",
            tilknyttedebrugere=[],
            tilknyttedeorganisationer=[str(root_org)],
            tilknyttedeenheder=[str(unit) for unit in units],
        )
        async with another_transaction():
            return UUID(await get_connector().organisationfunktion.create(payload))

    return inner


@pytest.fixture
def create_owner(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation CreateOwner($input: OwnerCreateInput!) {
                owner_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["owner_create"]["uuid"])

    return inner


@pytest.fixture
def make_owner(
    create_owner: Callable[[dict[str, Any]], UUID],
) -> Callable[..., None]:
    """Record that `owner` (a person) owns the given org-unit or person."""

    def inner(
        owner: UUID | str,
        org_unit: UUID | str | None = None,
        person: UUID | str | None = None,
    ) -> None:
        input: dict = {"owner": owner, "validity": {"from": "2020-01-01"}}
        if org_unit is not None:
            input["org_unit"] = str(org_unit)
        if person is not None:
            input["person"] = str(person)
        create_owner(input)

    return inner


@pytest.fixture
def employee_update(graphapi_post: GraphAPIPost) -> Callable[[UUID | str], GQLResponse]:
    """Attempt a person edit, for a test to assert whether a policy allowed it."""

    def inner(person: UUID | str) -> GQLResponse:
        mutate_query = """
            mutation UpdateEmployee($input: EmployeeUpdateInput!) {
                employee_update(input: $input) {
                    uuid
                }
            }
        """
        return graphapi_post(
            mutate_query,
            variables={"input": {"uuid": person, "validity": {"from": "2020-01-01"}}},
        )

    return inner


@pytest.fixture
def create_manager_raw(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation CreateManager($input: ManagerCreateInput!) {
                manager_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["manager_create"]["uuid"])

    return inner


@pytest.fixture
def create_manager(
    create_manager_raw: Callable[[dict[str, Any]], UUID],
) -> Callable[..., UUID]:
    def inner(
        org_unit: UUID,
        person: UUID | None = None,
        user_key: str | None = None,
        uuid: UUID | None = None,
    ) -> UUID:
        return create_manager_raw(
            {
                "uuid": uuid,
                "user_key": user_key,
                "manager_level": uuid4(),
                "manager_type": uuid4(),
                "responsibility": [],
                "org_unit": org_unit,
                "person": person,
                "validity": {"from": "1970-01-01T00:00:00Z"},
            }
        )

    return inner


@pytest.fixture
def update_manager(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[UUID, UUID | None], UUID]:
    def inner(manager_uuid: UUID, person: UUID | None = None) -> UUID:
        mutate_query = """
            mutation UpdateManager($input: ManagerUpdateInput!) {
                manager_update(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(
            query=mutate_query,
            variables={
                "input": {
                    "uuid": manager_uuid,
                    "person": person,
                    "validity": {"from": "1980-01-01T00:00:00Z"},
                }
            },
        )
        assert response.errors is None
        assert response.data
        return UUID(response.data["manager_update"]["uuid"])

    return inner


@pytest.fixture
def create_facet(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        facet_create_mutation = """
            mutation CreateFacet($input: FacetCreateInput!) {
                facet_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(facet_create_mutation, {"input": input})
        assert response.errors is None
        assert response.data
        return response.data["facet_create"]["uuid"]

    return inner


@pytest.fixture
def update_facet(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation UpdateFacet($input: FacetUpdateInput!) {
                facet_update(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["facet_update"]["uuid"])

    return inner


@pytest.fixture
def delete_facet(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[UUID], None]:
    def inner(uuid: UUID) -> None:
        delete_mutation = """
            mutation DeleteFacet($uuid: UUID!) {
                facet_delete(uuid: $uuid) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=delete_mutation, variables={"uuid": uuid})
        assert response.errors is None

    return inner


@pytest.fixture
def org_unit_type_facet(create_facet: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_facet(
        {
            "user_key": "org_unit_type",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def org_unit_type(
    create_class: Callable[[dict[str, Any]], UUID], org_unit_type_facet: UUID
) -> UUID:
    return create_class(
        {
            "user_key": "department",
            "name": "Department",
            "facet_uuid": org_unit_type_facet,
            "validity": {"from": "1970-01-01", "to": None},
        }
    )


@pytest.fixture
def role_facet(create_facet: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_facet(
        {
            "user_key": "role",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def title_facet(create_facet: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_facet(
        {
            "user_key": "title",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def engagement_type_facet(create_facet: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_facet(
        {
            "user_key": "engagement_type",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def engagement_job_function_facet(
    create_facet: Callable[[dict[str, Any]], UUID],
) -> UUID:
    return create_facet(
        {
            "user_key": "engagement_job_function",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def primary_type_facet(create_facet: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_facet(
        {
            "user_key": "primary_type",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def employee_address_type_facet(create_facet: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_facet(
        {
            "user_key": "employee_address_type",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def org_unit_address_type_facet(create_facet: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_facet(
        {
            "user_key": "org_unit_address_type",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def adresse_post_employee_class(
    employee_address_type_facet: UUID,
    create_class: Callable[[dict[str, Any]], UUID],
) -> UUID:
    return create_class(
        {
            "user_key": "AdressePostEmployee",
            "name": "Postadresse",
            "facet_uuid": employee_address_type_facet,
            "scope": "DAR",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def email_unit_class(
    org_unit_address_type_facet: UUID,
    create_class: Callable[[dict[str, Any]], UUID],
) -> UUID:
    return create_class(
        {
            "user_key": "EmailUnit",
            "name": "Email",
            "facet_uuid": org_unit_address_type_facet,
            "scope": "EMAIL",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def ansat(
    engagement_type_facet: UUID,
    create_class: Callable[[dict[str, Any]], UUID],
) -> UUID:
    return create_class(
        {
            "user_key": "ansat",
            "name": "Ansat",
            "facet_uuid": engagement_type_facet,
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def jurist(
    engagement_job_function_facet: UUID,
    create_class: Callable[[dict[str, Any]], UUID],
) -> UUID:
    return create_class(
        {
            "user_key": "jurist",
            "name": "Jurist",
            "facet_uuid": engagement_job_function_facet,
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def primary_class(
    primary_type_facet: UUID,
    create_class: Callable[[dict[str, Any]], UUID],
) -> UUID:
    return create_class(
        {
            "user_key": "primary",
            "name": "Primary",
            "facet_uuid": primary_type_facet,
            "scope": "3000",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def non_primary_class(
    primary_type_facet: UUID,
    create_class: Callable[[dict[str, Any]], UUID],
) -> UUID:
    return create_class(
        {
            "user_key": "non-primary",
            "name": "Non-primary",
            "facet_uuid": primary_type_facet,
            "scope": "0",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def create_itsystem(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        itsystem_create_mutation = """
            mutation CreateITSystem($input: ITSystemCreateInput!) {
                itsystem_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(itsystem_create_mutation, {"input": input})
        assert response.errors is None
        assert response.data
        itsystem_uuid = UUID(response.data["itsystem_create"]["uuid"])
        return itsystem_uuid

    return inner


@pytest.fixture
def ldap_itsystem(create_itsystem: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_itsystem(
        {
            "user_key": "LDAP",
            "name": "LDAP",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def itsystem(create_itsystem: Callable[[dict[str, Any]], UUID]) -> UUID:
    return create_itsystem(
        {
            "user_key": "itsystem",
            "name": "ITSystem",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def update_itsystem(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation UpdateITSystem($input: ITSystemUpdateInput!) {
                itsystem_update(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["itsystem_update"]["uuid"])

    return inner


@pytest.fixture
def create_class(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        class_create_mutation = """
            mutation CreateRole($input: ClassCreateInput!) {
                class_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(class_create_mutation, {"input": input})
        assert response.errors is None
        assert response.data
        class_uuid = UUID(response.data["class_create"]["uuid"])
        return class_uuid

    return inner


@pytest.fixture
def role(
    role_facet: UUID, itsystem: UUID, create_class: Callable[[dict[str, Any]], UUID]
) -> UUID:
    return create_class(
        {
            "facet_uuid": role_facet,
            "it_system_uuid": itsystem,
            "user_key": "read",
            "name": "Read",
            "validity": {"from": "1970-01-01"},
        }
    )


@pytest.fixture
def create_rolebinding_rule(
    graphapi_post: GraphAPIPost,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation CreateRolebindingRule($input: RolebindingRuleCreateInput!) {
                rolebinding_rule_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["rolebinding_rule_create"]["uuid"])

    return inner


@pytest.fixture
def update_class(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation UpdateClass($input: ClassUpdateInput!) {
                class_update(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["class_update"]["uuid"])

    return inner


@pytest.fixture
def create_ituser(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        ituser_create_mutation = """
            mutation ITUserCreate($input: ITUserCreateInput!) {
                ituser_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(ituser_create_mutation, {"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["ituser_create"]["uuid"])

    return inner


@pytest.fixture
def create_kle(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        kle_create_mutation = """
            mutation CreateKLE($input: KLECreateInput!) {
                kle_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(kle_create_mutation, {"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["kle_create"]["uuid"])

    return inner


@pytest.fixture
def create_association(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation CreateAssociation($input: AssociationCreateInput!) {
                association_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["association_create"]["uuid"])

    return inner


@pytest.fixture
def create_itassociation(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation CreateITAssociation($input: ITAssociationCreateInput!) {
                itassociation_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["itassociation_create"]["uuid"])

    return inner


@pytest.fixture
def create_leave(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation CreateLeave($input: LeaveCreateInput!) {
                leave_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["leave_create"]["uuid"])

    return inner


@pytest.fixture
def create_rolebinding(
    graphapi_post: GraphAPIPost, root_org: UUID
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        rolebinding_create_mutation = """
            mutation RoleBindingCreate($input: RoleBindingCreateInput!) {
                rolebinding_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(rolebinding_create_mutation, {"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["rolebinding_create"]["uuid"])

    return inner


@pytest.fixture
def read_rolebinding_uuids(
    graphapi_post: GraphAPIPost,
) -> Callable[[dict[str, Any]], set[UUID]]:
    def inner(filter: dict[str, Any]) -> set[UUID]:
        rolebinding_uuid_query = """
            query ReadRoleBindings($filter: RoleBindingFilter) {
                rolebindings(filter: $filter) {
                    objects {
                        uuid
                    }
                }
            }
        """
        response = graphapi_post(rolebinding_uuid_query, {"filter": filter})
        assert response.errors is None
        assert response.data
        return {UUID(obj["uuid"]) for obj in response.data["rolebindings"]["objects"]}

    return inner


@pytest.fixture
def read_employee_uuids(
    graphapi_post: GraphAPIPost,
) -> Callable[[dict[str, Any]], set[UUID]]:
    def inner(filter: dict[str, Any]) -> set[UUID]:
        employee_uuid_query = """
            query ReadEmployees($filter: EmployeeFilter) {
                employees(filter: $filter) {
                    objects {
                        uuid
                    }
                }
            }
        """
        response = graphapi_post(employee_uuid_query, {"filter": filter})
        assert response.errors is None
        assert response.data
        return {UUID(obj["uuid"]) for obj in response.data["employees"]["objects"]}

    return inner


@pytest.fixture
def read_org_unit_uuids(
    graphapi_post: GraphAPIPost,
) -> Callable[[dict[str, Any]], set[UUID]]:
    def inner(filter: dict[str, Any]) -> set[UUID]:
        org_unit_uuid_query = """
            query ReadOrgUnits($filter: OrganisationUnitFilter) {
                org_units(filter: $filter) {
                    objects {
                        uuid
                    }
                }
            }
        """
        response = graphapi_post(org_unit_uuid_query, {"filter": filter})
        assert response.errors is None
        assert response.data
        return {UUID(obj["uuid"]) for obj in response.data["org_units"]["objects"]}

    return inner


@pytest.fixture
def read_engagement_uuids(
    graphapi_post: GraphAPIPost,
) -> Callable[[dict[str, Any]], set[UUID]]:
    def inner(filter: dict[str, Any]) -> set[UUID]:
        engagement_uuid_query = """
            query ReadEngagements($filter: EngagementFilter) {
                engagements(filter: $filter) {
                    objects {
                        uuid
                    }
                }
            }
        """
        response = graphapi_post(engagement_uuid_query, {"filter": filter})
        assert response.errors is None
        assert response.data
        return {UUID(obj["uuid"]) for obj in response.data["engagements"]["objects"]}

    return inner


@pytest.fixture
def read_engagement(graphapi_post: GraphAPIPost) -> Callable[[UUID], dict[str, Any]]:
    def inner(engagement_uuid: UUID) -> dict[str, Any]:
        query = """
            query Engagement($uuid: UUID!) {
                engagements(filter: {uuids: [$uuid]}) {
                    objects {
                        current {
                            user_key
                            fraction
                            person: employee_uuid
                            org_unit: org_unit_uuid
                            engagement_type: engagement_type_uuid
                            job_function: job_function_uuid
                            primary: primary_uuid
                            explicit_manager { uuid }
                            title { uuid }
                            extension_1
                            extension_2
                            extension_3
                            extension_4
                            extension_5
                            extension_6
                            extension_7
                            extension_8
                            extension_9
                            extension_10
                            validity { from to }
                        }
                    }
                }
            }
        """
        response = graphapi_post(query, variables={"uuid": engagement_uuid})
        assert response.errors is None
        assert response.data
        return one(response.data["engagements"]["objects"])["current"]

    return inner


@pytest.fixture
def create_address(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation CreateAddress($input: AddressCreateInput!) {
                address_create(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["address_create"]["uuid"])

    return inner


@pytest.fixture
def set_rules(empty_db: db.AsyncSession) -> SetRules:
    """Grant a role the fields of a collection, where the condition holds."""

    async def inner(
        role: str,
        collection: db.Collection,
        fields: Iterable[str],
        condition: str = "true",
    ) -> None:
        empty_db.add(
            db.Policy(
                name=role,
                description=f"Grants {role} the fields a test asks about",
                active=True,
                selectors=[
                    db.PolicySelector(kind=db.PolicySelectorKind.role, value=role)
                ],
                read_rules=[
                    db.PolicyReadRule(
                        collection=collection,
                        condition=condition,
                        graphql_version=LATEST_VERSION,
                        fields=[
                            db.PolicyReadRuleField(field=field)
                            for field in sorted(fields)
                        ],
                    )
                ],
            )
        )
        # A request opens its own session, so the rows must be committed to it
        await empty_db.commit()

    return inner


@pytest.fixture
def set_write_rules(empty_db: db.AsyncSession) -> SetWriteRules:
    """Grant a role a mutator under a CEL condition."""

    async def inner(role: str, mutator: str, condition: str) -> None:
        empty_db.add(
            db.Policy(
                name=f"{role} {mutator}",
                description=f"Grants {role} the mutator a test asks about",
                active=True,
                selectors=[
                    db.PolicySelector(kind=db.PolicySelectorKind.role, value=role)
                ],
                write_rules=[
                    db.PolicyWriteRule(
                        mutator=mutator,
                        condition=condition,
                        graphql_version=LATEST_VERSION,
                    )
                ],
            )
        )
        # A request opens its own session, so the rows must be committed to it
        await empty_db.commit()

    return inner


@pytest.fixture
async def it_system_patched_owner_policy(
    another_transaction: AnotherTransaction,
) -> None:
    """Swap the owner filter of the owner rules for the caller's IT user in AD."""
    owner_filter = '{"owner": {"uuids": [token.uuid]}}'
    it_owner_filter = (
        """{"owner": {"ituser": {
            "itsystem": {"uuids": ["%s"]},
            "external_ids": [token.uuid]
        }}}"""
        % ACTIVE_DIRECTORY_UUID
    )
    async with another_transaction() as (_, session):
        await session.execute(
            update(db.PolicyWriteRule)
            .where(db.PolicyWriteRule.policy.has(name="Owner"))
            .values(
                condition=func.replace(
                    db.PolicyWriteRule.condition, owner_filter, it_owner_filter
                )
            )
        )


@pytest.fixture
def set_policies() -> YieldFixture[SetPolicies]:
    """Install the checks PBAC asks of every field, for one test.

    These are the policies themselves, `collection_policy` among them, rather
    than the rules that one decides by.
    """
    original = list(schema.POLICIES)

    def inner(checks: list[Policy]) -> None:
        schema.POLICIES[:] = checks

    yield inner
    schema.POLICIES[:] = original


@pytest.fixture
def update_address(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
) -> Callable[[dict[str, Any]], UUID]:
    def inner(input: dict[str, Any]) -> UUID:
        mutate_query = """
            mutation UpdateAddress($input: AddressUpdateInput!) {
                address_update(input: $input) {
                    uuid
                }
            }
        """
        response = graphapi_post(query=mutate_query, variables={"input": input})
        assert response.errors is None
        assert response.data
        return UUID(response.data["address_update"]["uuid"])

    return inner


@pytest.fixture
async def facets(graphapi_post: GraphAPIPost) -> dict[str, UUID]:
    facets = (
        "address_property",
        "association_type",
        "confederation",
        "employee_address_type",
        "engagement_job_function",
        "engagement_type",
        "kle_aspect",
        "kle_number",
        "leave_type",
        "manager_address_type",
        "manager_level",
        "manager_type",
        "org_unit_address_type",
        "org_unit_hierarchy",
        "org_unit_level",
        "org_unit_type",
        "primary_type",
        "responsibility",
        "role",
        "time_planning",
        "trade_union",
        "visibility",
    )

    async def create(user_key: str) -> UUID:
        response = graphapi_post(
            """
            mutation CreateFacet($input: FacetCreateInput!) {
                facet_create(input: $input) {
                    uuid
                }
            }
            """,
            variables={
                "input": {
                    "user_key": user_key,
                    "validity": {
                        "from": None,
                        "to": None,
                    },
                }
            },
        )
        assert response.errors is None
        assert response.data
        return UUID(response.data["facet_create"]["uuid"])

    uuids = await asyncio.gather(*[create(f) for f in facets])
    return dict(zip(facets, uuids))


@pytest.fixture
async def afdeling(
    graphapi_post: GraphAPIPost,
    root_org: UUID,
    facets: dict[str, UUID],
) -> UUID:
    response = graphapi_post(
        """
        mutation CreateClass($input: ClassCreateInput!) {
            class_create(input: $input) {
                uuid
            }
        }
        """,
        variables={
            "input": {
                "facet_uuid": facets["org_unit_type"],
                "user_key": "afdeling",
                "name": "afdeling",
                "validity": {
                    "from": "1900-01-01T00:00:00+01:00",
                    "to": None,
                },
            }
        },
    )
    assert response.errors is None
    assert response.data
    return UUID(response.data["class_create"]["uuid"])
