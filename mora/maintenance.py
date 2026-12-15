# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
from typing import Any
from uuid import UUID

from sqlalchemy import cast
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy import update
from structlog import get_logger

from mora.auth.middleware import NO_AUTH_MIDDLEWARE_UUID
from mora.db import AsyncSession
from mora.db import BrugerRegistrering
from mora.db import BrugerRelation
from mora.db import FacetRegistrering
from mora.db import FacetRelation
from mora.db import ITSystemRegistrering
from mora.db import ITSystemRelation
from mora.db import KlasseRegistrering
from mora.db import KlasseRelation
from mora.db import LivscyklusKode
from mora.db import OrganisationEnhedRegistrering
from mora.db import OrganisationEnhedRelation
from mora.db import OrganisationFunktionRegistrering
from mora.db import OrganisationFunktionRelation
from mora.db import OrganisationRegistrering
from mora.db import OrganisationRelation
from mora.db import RolebindingRuleRevision
from mora.db import add_rolebinding_rule_revision

logger = get_logger()

_RELATIONS: list[tuple[str, Any, Any]] = [
    ("bruger", BrugerRelation, BrugerRegistrering),
    ("facet", FacetRelation, FacetRegistrering),
    ("itsystem", ITSystemRelation, ITSystemRegistrering),
    ("klasse", KlasseRelation, KlasseRegistrering),
    ("organisation", OrganisationRelation, OrganisationRegistrering),
    ("organisationenhed", OrganisationEnhedRelation, OrganisationEnhedRegistrering),
    (
        "organisationfunktion",
        OrganisationFunktionRelation,
        OrganisationFunktionRegistrering,
    ),
]


async def _class_exists(session: AsyncSession, uuid: UUID) -> bool:
    """Whether *uuid* is a class that is not deleted."""
    registration = await session.scalar(
        select(KlasseRegistrering.id).where(
            KlasseRegistrering.klasse_id == uuid,
            KlasseRegistrering.registrering_period.contains(func.now()),
            KlasseRegistrering.lifecycle != cast("Slettet", LivscyklusKode),
        )
    )
    return registration is not None


async def merge_classes(session: AsyncSession, original: UUID, duplicate: UUID) -> None:
    """Merge *duplicate* into *original* and delete *duplicate*.

    Rewrite references in past registrations too, so history never points to a
    deleted class. This breaks the bitemporal guarantee that the past is
    immutable.

    Rolebinding rules are versioned rather than bitemporal, so they get a new
    revision instead.
    """
    if original == duplicate:
        raise ValueError("Cannot merge a class into itself.")
    for uuid in (original, duplicate):
        if not await _class_exists(session, uuid):
            raise ValueError(f"Class {uuid} does not exist.")
    log = logger.bind(original=original, duplicate=duplicate)

    # Rewriting the original's own references to the duplicate would make it
    # reference itself, e.g. as its own parent.
    original_references = await session.scalar(
        select(func.count())
        .select_from(KlasseRelation)
        .join(
            KlasseRegistrering,
            KlasseRegistrering.id == KlasseRelation.klasse_registrering_id,
        )
        .where(
            KlasseRegistrering.klasse_id == original,
            KlasseRelation.rel_maal_uuid == duplicate,
        )
    )
    if original_references:
        raise ValueError(
            f"The original class {original} references the duplicate. "
            "Fix it manually before merging."
        )

    for lora_type, relation, registration in _RELATIONS:
        registration_ids = set(
            await session.scalars(
                update(relation)
                .where(relation.rel_maal_uuid == duplicate)
                .values(rel_maal_uuid=original)
                .returning(getattr(relation, f"{lora_type}_registrering_id"))
                .execution_options(synchronize_session=False)
            )
        )
        if not registration_ids:
            continue

        # The event generator detects changes by `xmin`, so touch the owning
        # registrations to emit events for the changed objects.
        table = registration.__table__
        await session.execute(
            update(table).where(table.c.id.in_(registration_ids)).values(id=table.c.id)
        )
        log.info("rewrote references", lora_type=lora_type, count=len(registration_ids))

    revisions = await session.scalars(
        select(RolebindingRuleRevision).where(
            RolebindingRuleRevision.is_current(),
            RolebindingRuleRevision.role == duplicate,
        )
    )
    for revision in revisions.all():
        await add_rolebinding_rule_revision(
            session, revision, actor=NO_AUTH_MIDDLEWARE_UUID, role=original
        )
        log.info("rewrote rolebinding rule", rule=revision.rule_fk)

    await session.execute(
        text(
            "SELECT _as_create_klasse_registrering(:uuid, 'Slettet'::livscykluskode, :actor, :note)"
        ),
        {
            "uuid": duplicate,
            "actor": NO_AUTH_MIDDLEWARE_UUID,
            "note": f"Merged into class {original}",
        },
    )

    log.info("merged duplicate class")
