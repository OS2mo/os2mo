# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
import uuid
from datetime import datetime
from typing import Any

from .. import common
from .. import exceptions
from .. import lora
from .. import mapping
from .. import util
from ..triggers import Trigger
from . import handlers
from . import org
from .validation import validator


class RelatedUnitRequestHandler(handlers.OrgFunkRequestHandler):
    role_type = "related_unit"
    function_key = mapping.RELATED_UNIT_KEY

    @classmethod
    def _register(cls) -> None:
        """Do not register the handler for the role type.

        Registering it would let the generic detail endpoints of the service
        API, which predate related units as details, write related units too.
        The handler is only meant for the GraphQL mutators, which use it
        directly.
        """

    async def prepare_create(self, req: dict[Any, Any]):
        org_unit = util.checked_get(req, mapping.ORG_UNIT, {}, required=True)
        org_unit_uuid = util.get_uuid(org_unit, required=True)

        related_org_unit = util.checked_get(req, "related_org_unit", {}, required=True)
        related_org_unit_uuid = util.get_uuid(related_org_unit, required=True)

        if org_unit_uuid == related_org_unit_uuid:
            exceptions.ErrorCodes.E_RELATED_TO_SELF(
                origin=org_unit_uuid,
                destinations=[related_org_unit_uuid],
            )

        org_ = await org.get_configured_organisation(
            util.get_mapping_uuid(req, mapping.ORG, required=False)
        )
        org_uuid = org_["uuid"]

        valid_from, valid_to = util.get_validities(req)

        await validator.is_date_range_in_org_unit_range(org_unit, valid_from, valid_to)
        await validator.is_date_range_in_org_unit_range(
            related_org_unit, valid_from, valid_to
        )

        func_id = util.get_uuid(req, required=False) or str(uuid.uuid4())
        bvn = util.checked_get(req, mapping.USER_KEY, "") or await _default_user_key(
            org_unit_uuid, related_org_unit_uuid, valid_from
        )

        payload = common.create_organisationsfunktion_payload(
            funktionsnavn=mapping.RELATED_UNIT_KEY,
            valid_from=valid_from,
            valid_to=valid_to,
            brugervendtnoegle=bvn,
            tilknyttedebrugere=[],
            tilknyttedeorganisationer=[org_uuid],
            tilknyttedeenheder=[org_unit_uuid, related_org_unit_uuid],
        )
        mapping.tag_related_units(payload, org_unit_uuid, related_org_unit_uuid)

        self.payload = payload
        self.uuid = func_id
        self.trigger_dict.update({Trigger.ORG_UNIT_UUID: org_unit_uuid})

    async def prepare_edit(self, req: dict[Any, Any]):
        related_unit_uuid = util.get_uuid(req)
        c = lora.Connector(virkningfra="-infinity", virkningtil="infinity")
        original = await c.organisationfunktion.get(uuid=related_unit_uuid)
        if (
            original is None
            or handlers.get_key_for_function(original) != self.function_key
        ):
            exceptions.ErrorCodes.E_NOT_FOUND(uuid=related_unit_uuid)

        data = req.get("data", {})
        new_from, new_to = util.get_validities(data)

        payload = {"note": "Rediger relateret enhed"}

        update_fields: list[tuple[mapping.FieldTuple, dict]] = [
            (mapping.ORG_FUNK_GYLDIGHED_FIELD, {"gyldighed": "Aktiv"})
        ]

        if mapping.USER_KEY in data:
            try:
                attributes = mapping.ORG_FUNK_EGENSKABER_FIELD(original)[-1].copy()
            except (TypeError, LookupError):  # pragma: no cover
                attributes = {}
            update_fields.append(
                (
                    mapping.ORG_FUNK_EGENSKABER_FIELD,
                    {
                        **attributes,
                        "brugervendtnoegle": util.checked_get(
                            data, mapping.USER_KEY, ""
                        ),
                    },
                )
            )

        # The units of a related unit never change, as a relation between other
        # units is another relation. The update may still extend the relation,
        # so the units must exist meanwhile.
        org_unit_uuid, related_org_unit_uuid = mapping.get_related_unit_uuids(original)
        if org_unit_uuid is None or related_org_unit_uuid is None:
            exceptions.ErrorCodes.E_INVALID_INPUT(
                "The related unit does not relate two organisation units.",
                uuid=related_unit_uuid,
            )
        for unit_uuid in (org_unit_uuid, related_org_unit_uuid):
            await validator.is_date_range_in_org_unit_range(
                {mapping.UUID: unit_uuid}, new_from, new_to
            )

        payload = common.update_payload(
            new_from, new_to, update_fields, original, payload
        )

        self.payload = payload
        self.uuid = related_unit_uuid
        self.trigger_dict.update({Trigger.ORG_UNIT_UUID: org_unit_uuid})


async def _default_user_key(
    org_unit_uuid: str, related_org_unit_uuid: str, effective_date: datetime
) -> str:
    """Build a user-key from the user-keys of the units as of `effective_date`."""
    c = lora.Connector(effective_date=effective_date)
    units = dict(
        await c.organisationenhed.get_all_by_uuid(
            uuids=[org_unit_uuid, related_org_unit_uuid]
        )
    )
    return mapping.related_unit_user_key(
        units[org_unit_uuid], units[related_org_unit_uuid]
    )
