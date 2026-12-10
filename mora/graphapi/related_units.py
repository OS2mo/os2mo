# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
from asyncio import create_task
from asyncio import gather
from datetime import datetime
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from more_itertools import unique_everseen

from .. import common
from .. import exceptions
from .. import lora
from .. import mapping
from .. import util
from ..service import org
from ..service.validation import validator
from .models import RelatedUnitCreate
from .models import RelatedUnitsUpdate
from .models import RelatedUnitTerminate
from .models import RelatedUnitUpdate


async def create_related_unit(input: RelatedUnitCreate) -> UUID:
    """Relate two organisation units, written directly to LoRa."""
    org_unit_a, org_unit_b = str(input.org_unit_a), str(input.org_unit_b)
    if org_unit_a == org_unit_b:
        exceptions.ErrorCodes.E_RELATED_TO_SELF(
            origin=org_unit_a, destinations=[org_unit_b]
        )
    valid_from, valid_to = util.get_validities(
        jsonable_encoder(input.to_handler_dict())
    )
    for unit in (org_unit_a, org_unit_b):
        await validator.is_date_range_in_org_unit_range(
            {mapping.UUID: unit}, valid_from, valid_to
        )

    c = lora.Connector(effective_date=valid_from)
    units = dict(
        await c.organisationenhed.get_all_by_uuid(uuids=[org_unit_a, org_unit_b])
    )
    uuid = await _relate(
        c,
        units,
        org_unit_a,
        org_unit_b,
        valid_from,
        valid_to,
        user_key=input.user_key,
        uuid=str(input.uuid) if input.uuid else None,
    )
    return UUID(uuid)


async def _relate(
    c: lora.Connector,
    units: dict[str, dict],
    org_unit_a: str,
    org_unit_b: str,
    valid_from: datetime,
    valid_to: datetime,
    user_key: str | None = None,
    uuid: str | None = None,
) -> str:
    """Create a related unit of two of `units`, which exist during the validity.

    Both `related_unit_create` and `related_units_update` create related units
    through this.
    """
    orgid = await org.get_configured_organisation_uuid()
    payload = common.create_organisationsfunktion_payload(
        mapping.RELATED_UNIT_KEY,
        valid_from,
        valid_to,
        user_key or mapping.related_unit_user_key(units[org_unit_a], units[org_unit_b]),
        tilknyttedebrugere=[],
        tilknyttedeorganisationer=[str(orgid)],
        tilknyttedeenheder=[org_unit_a, org_unit_b],
    )
    return await c.organisationfunktion.create(payload, uuid)


async def update_related_unit(input: RelatedUnitUpdate) -> UUID:
    """Change the validity or user-key of a related unit, but not its units."""
    uuid = str(input.uuid)
    original = await _get_related_unit(uuid)
    valid_from, valid_to = util.get_validities(
        jsonable_encoder(input.to_handler_dict())
    )

    # The units of a related unit never change, as a relation between other
    # units is another relation. The update may still extend the relation, so
    # the units must exist meanwhile. As the related unit is read in all of
    # time, each unit appears once per period.
    units = list(unique_everseen(mapping.ASSOCIATED_ORG_UNIT_FIELD.get_uuids(original)))
    for unit in units:
        await validator.is_date_range_in_org_unit_range(
            {mapping.UUID: unit}, valid_from, valid_to
        )

    update_fields: list[tuple[mapping.FieldTuple, dict]] = [
        (mapping.ORG_FUNK_GYLDIGHED_FIELD, {"gyldighed": "Aktiv"})
    ]
    # Unlike the organisation, `ensure_bounds` cannot extend the units, as it
    # takes them as one timeline, so they are written for the validity instead
    for unit in units:
        update_fields.append((mapping.ASSOCIATED_ORG_UNIT_FIELD, {"uuid": unit}))
    if input.user_key is not None:
        update_fields.append(
            (
                mapping.ORG_FUNK_EGENSKABER_FIELD,
                {
                    "funktionsnavn": mapping.RELATED_UNIT_KEY,
                    "brugervendtnoegle": input.user_key,
                },
            )
        )
    payload = common.update_payload(
        valid_from,
        valid_to,
        update_fields,
        original,
        {"note": "Rediger relateret enhed"},
    )
    bounds_fields = list(
        mapping.RELATED_UNIT_FIELDS.difference({x[0] for x in update_fields})
    )
    payload = common.ensure_bounds(
        valid_from, valid_to, bounds_fields, original, payload
    )
    await lora.Connector().organisationfunktion.update(payload, uuid)
    return input.uuid


async def terminate_related_unit(input: RelatedUnitTerminate) -> UUID:
    """End a related unit, written directly to LoRa."""
    await _get_related_unit(str(input.uuid))
    payload = {
        "tilstande": {
            "organisationfunktiongyldighed": [
                {"gyldighed": "Inaktiv", "virkning": input.get_termination_effect()}
            ]
        },
        "note": "Afslut relateret enhed",
    }
    await lora.Connector().organisationfunktion.update(payload, str(input.uuid))
    return input.uuid


async def _get_related_unit(uuid: str) -> dict:
    """Get a related unit in all of time, failing if there is no such."""
    c = lora.Connector(virkningfra="-infinity", virkningtil="infinity")
    original = await c.organisationfunktion.get(uuid=uuid)
    if original is None or mapping.RELATED_UNIT_KEY not in {
        attributes["funktionsnavn"]
        for attributes in mapping.ORG_FUNK_EGENSKABER_FIELD(original)
    }:
        exceptions.ErrorCodes.E_NOT_FOUND(uuid=uuid)
    return original


async def update_related_units(input: RelatedUnitsUpdate) -> UUID:
    """Updates relations for an org_unit."""
    input_dict = jsonable_encoder(input.to_handler_dict())

    origin = input_dict.pop("origin")
    _ = await _map_org_units(origin=origin, req=input_dict)
    return UUID(origin)


# TODO: this was inlined from the service API as part of #71423, it's old code
#   but it has worked for years. It could benefit from being inlined further
#   because there is an unnecessary round-trip to a JSON dict and back
async def _map_org_units(origin: UUID | str, req: dict) -> dict[str, list[UUID | str]]:
    """Mark the given organisational units as related.

    Please note that this defines the related/mapped units for the
    given unit from the given timestamp and onwards. Any other
    preexisting mappings are terminated.

    All of the given organisation units must exist at the given date,
    and they must not be terminated.
    """
    origin = str(origin)

    date = util.get_valid_from(req)
    c = lora.Connector(effective_date=date)
    default: list[UUID] = []
    destinations = set(util.checked_get(req, "destination", default, required=True))
    if origin in destinations:  # pragma: no cover
        exceptions.ErrorCodes.E_RELATED_TO_SELF(
            origin=origin,
            destinations=sorted(destinations),
        )

    wanted_units = {origin} | destinations
    units = dict(await c.organisationenhed.get_all_by_uuid(uuids=sorted(wanted_units)))

    if len(units) != len(wanted_units):
        exceptions.ErrorCodes.E_ORG_UNIT_NOT_FOUND(
            org_unit_uuid=sorted(wanted_units - units.keys()),
        )

    good = {
        unitid
        for unitid, unit in units.items()
        for state in util.get_states(unit)
        if util.get_effect_to(state) == util.POSITIVE_INFINITY
        and state["gyldighed"] == "Aktiv"
    }

    if wanted_units - good:
        exceptions.ErrorCodes.V_DATE_OUTSIDE_ORG_UNIT_RANGE(
            org_unit_uuid=sorted(wanted_units - good),
        )

    preexisting = {
        unitid: funcid
        for funcid, func in await c.organisationfunktion.get_all(
            funktionsnavn=mapping.RELATED_UNIT_KEY,
            tilknyttedeenheder=origin,
            gyldighed="Aktiv",
        )
        for unitid in mapping.ASSOCIATED_ORG_UNITS_FIELD.get_uuids(func)
        if unitid != origin
    }

    edits = {
        funcid: common.inactivate_org_funktion_payload(
            date,
            "Fjern relateret organisation",
        )
        for unitid, funcid in preexisting.items()
        if unitid not in destinations
    }

    deleted = await gather(
        *[
            create_task(c.organisationfunktion.update(req, funcid))
            for funcid, req in edits.items()
        ]
    )
    return {
        "deleted": sorted(filter(None, deleted)),
        "added": sorted(
            await gather(
                *[
                    create_task(
                        _relate(
                            c, units, origin, str(destid), date, util.POSITIVE_INFINITY
                        )
                    )
                    for destid in destinations - preexisting.keys()
                ]
            )
        ),
        "unchanged": sorted(destinations & preexisting.keys()),
    }
