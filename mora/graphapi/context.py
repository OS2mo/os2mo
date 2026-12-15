# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
from dataclasses import dataclass
from dataclasses import field
from typing import TypeAlias
from uuid import UUID

from fastramqpi.ramqp import AMQPSystem
from strawberry import Info
from strawberry.dataloader import DataLoader
from strawberry.fastapi import BaseContext

from mora import db
from mora.auth.keycloak.models import Token
from mora.config import Settings
from mora.graphapi.gmodels.mo import EmployeeRead
from mora.graphapi.gmodels.mo import OrganisationRead
from mora.graphapi.gmodels.mo import OrganisationUnitRead
from mora.graphapi.gmodels.mo.details import AssociationRead
from mora.graphapi.gmodels.mo.details import EngagementRead
from mora.graphapi.gmodels.mo.details import ITSystemRead
from mora.graphapi.gmodels.mo.details import ITUserRead
from mora.graphapi.gmodels.mo.details import KLERead
from mora.graphapi.gmodels.mo.details import LeaveRead
from mora.graphapi.gmodels.mo.details import ManagerRead
from mora.graphapi.gmodels.mo.details import OwnerRead
from mora.graphapi.gmodels.mo.details import RelatedUnitRead
from mora.graphapi.graphql_utils import AccessKey
from mora.graphapi.graphql_utils import LoadKey
from mora.graphapi.graphql_utils import WriteKey
from mora.graphapi.models import AddressRead
from mora.graphapi.models import ClassRead
from mora.graphapi.models import FacetRead
from mora.graphapi.models import RoleBindingRead


@dataclass
class MOLoaders:
    access_log_read_loader: DataLoader[UUID, list[UUID]]
    actor_name_loader: DataLoader[UUID, str | None]
    address_loader: DataLoader[LoadKey, list[AddressRead]]
    association_loader: DataLoader[LoadKey, list[AssociationRead]]
    class_loader: DataLoader[LoadKey, list[ClassRead]]
    employee_loader: DataLoader[LoadKey, list[EmployeeRead]]
    engagement_loader: DataLoader[LoadKey, list[EngagementRead]]
    facet_loader: DataLoader[LoadKey, list[FacetRead]]
    itsystem_loader: DataLoader[LoadKey, list[ITSystemRead]]
    ituser_loader: DataLoader[LoadKey, list[ITUserRead]]
    kle_loader: DataLoader[LoadKey, list[KLERead]]
    leave_loader: DataLoader[LoadKey, list[LeaveRead]]
    manager_loader: DataLoader[LoadKey, list[ManagerRead]]
    org_loader: DataLoader[int, OrganisationRead]
    org_unit_loader: DataLoader[LoadKey, list[OrganisationUnitRead]]
    owner_loader: DataLoader[LoadKey, list[OwnerRead]]
    access_loader: DataLoader[AccessKey, bool]
    write_loader: DataLoader[WriteKey, bool]
    rel_unit_loader: DataLoader[LoadKey, list[RelatedUnitRead]]
    rolebinding_loader: DataLoader[LoadKey, list[RoleBindingRead]]


@dataclass
class MOContext(BaseContext):
    amqp_system: AMQPSystem
    session: db.AsyncSession
    dataloaders: MOLoaders
    settings: Settings
    _token: Token | None = None
    # The organisation unit whose related units are resolved at a path, letting
    # the related units beneath it tell which of their units is the other one
    related_unit_perspectives: dict[tuple[str | int, ...], UUID] = field(
        default_factory=dict
    )

    @property
    def token(self) -> Token:
        # `IsAuthenticatedExtension` authenticates before any field is resolved
        assert self._token is not None
        return self._token

    @token.setter
    def token(self, token: Token) -> None:
        self._token = token


MOInfo: TypeAlias = Info[MOContext, None]
