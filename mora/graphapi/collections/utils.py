# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
"""Utility functions for GraphQL schema."""

from collections.abc import Awaitable
from collections.abc import Callable
from functools import partial
from functools import wraps
from inspect import signature
from itertools import chain
from textwrap import dedent
from typing import Any
from typing import TypeVar
from uuid import UUID

from more_itertools import last
from more_itertools import one
from more_itertools import only
from strawberry import UNSET

from mora.graphapi.context import MOInfo

from ..graphql_utils import LoadKey
from ..moobject import MOObject
from ..paged import ObjectsAndCursor
from ..paged import to_paged
from ..resolver_map import get_dataloader
from ..response import Response
from ..utils import uuid2list

R = TypeVar("R")


def raise_force_none_return_if_uuid_none(
    root: Any, get_uuid: Callable[[Any], UUID | None]
) -> list[UUID]:
    """Raise ForceNoneReturnError if uuid is None, a list with the uuid otherwise.

    Args:
        root: The root object from which the UUID will be extracted.
        get_uuid: Extractor function used to extract a UUID from root.

    Raises:
        ForceNonReturnError: If the extracted uuid is None.

    Returns:
        A list containing the UUID if the extracted uuid is not None.
    """
    uuid = get_uuid(root)
    if uuid is None:
        raise ForceNoneReturnError
    return uuid2list(uuid)


class ForceNoneReturnError(Exception):
    """Error to be raised to forcefully return None from decorated function.

    Note: The function that should forcefully return None must be decorated with
          `force_none_return_wrapper`.
    """

    pass


def force_none_return_wrapper(func: Callable) -> Callable:
    """Decorate a function to react to ForceNonReturnError.

    Args:
        func: The function to be decorated.

    Returns:
        A decorated function that returns None whenever ForceNonReturnError is raised.
    """

    @wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> R | None:
        try:
            return await func(*args, **kwargs)
        except ForceNoneReturnError:
            return None

    return wrapper


ResolverResult = dict[UUID, list[MOObject]]
ResolverFunction = Callable[..., Awaitable[ObjectsAndCursor[ResolverResult]]]


def result_translation(
    mapper: Callable[[ResolverResult, MOInfo], R],
) -> Callable[[ResolverFunction], Callable[..., Awaitable[R]]]:
    def wrapper(
        resolver_func: ResolverFunction,
    ) -> Callable[..., Awaitable[R]]:
        @wraps(resolver_func)
        async def mapped_resolver(info: MOInfo, *args: Any, **kwargs: Any) -> Any:
            page = await resolver_func(*args, info=info, **kwargs)
            return mapper(page.objects, info)

        return mapped_resolver

    return wrapper


def result2response_list(
    model: type[MOObject],
    result: ResolverResult,
    info: MOInfo,
) -> list[Response[MOObject]]:
    # Prime the DataLoader cache with the provided results
    # TODO: We probably should not be priming the DataLoader at all.
    #       We should instead separate the filtering and loading stages of the program,
    #       such that the initial filtering query only returns a list of UUIDs, instead
    #       of returning validities as well.
    #       This code moves us closer to that goal by ensuring that the response object
    #       only handles UUIDs and validities are handled transparently.
    #       Thus in the future we should remove the for-loop doing the priming as well
    #       as the code in resolvers / reading handlers that read validities on the
    #       initial database round-trip.
    #       This will probably not happen until SQL reads though.
    for uuid, objects in result.items():
        dataloader = get_dataloader(info, model)
        dataloader.prime(LoadKey(uuid, UNSET, UNSET, None), objects)
    # Return our Response objects
    return [Response(model=model, uuid=uuid) for uuid in result]


def to_response(
    model: type[MOObject],
) -> Callable[[ResolverFunction], Callable[..., Awaitable[Response[MOObject] | None]]]:
    return result_translation(
        lambda result, info: only(result2response_list(model, result, info))
    )


def to_response_list(
    model: type[MOObject],
) -> Callable[[ResolverFunction], Callable[..., Awaitable[list[Response[MOObject]]]]]:
    return result_translation(
        lambda result, info: result2response_list(model, result, info)
    )


to_list = result_translation(
    lambda result, _: list(chain.from_iterable(result.values())),
)
to_only = result_translation(
    lambda result, _: only(chain.from_iterable(result.values())),
)
to_one = result_translation(
    lambda result, _: one(chain.from_iterable(result.values())),
)
to_arbitrary_only = result_translation(
    lambda result, _: last(chain.from_iterable(result.values()), default=None),
)


def to_paged_response(model: type[MOObject]) -> Callable:
    return partial(to_paged, result_transformer=partial(result2response_list, model))


def to_func_uuids(result: dict[UUID, list[dict]], info: MOInfo) -> list[UUID]:
    return list(result.keys())


to_paged_uuids = partial(to_paged, result_transformer=to_func_uuids)


def gen_uuid_field_deprecation(field: str) -> str:
    """Generate a deprecation warning for `_uuid` fields.

    Args:
        field: Name of the field that has the `_uuid` ending.

    Returns:
        Deprecation message explaining how to fetch the field in the future.
    """
    return dedent(
        f"""
        Will be removed in a future version of GraphQL.
        Use `{field} {{uuid}}` instead.
        """
    )


# TODO: Remove list and make optional instead all the places this is used
list_to_optional_field_warning = dedent(
    """

    **Warning**:
    This field will probably become an optional entity instead of a list in the future.
    """
)


def record_related_unit_perspective(resolver: Callable) -> Callable:
    """Record the organisation unit whose related units the resolver resolves.

    Related units are shared between their units, so a related unit cannot tell
    which of its units it was reached from. The path of the field can, as each
    related unit beneath it was reached from the organisation unit at the root.
    """

    async def recording_resolver(
        *args: Any, root: Any, info: MOInfo, **kwargs: Any
    ) -> Any:
        info.context.related_unit_perspectives[tuple(info.path.as_list())] = root.uuid
        return await resolver(*args, root=root, info=info, **kwargs)

    recording_resolver.__signature__ = signature(resolver)  # type: ignore[attr-defined]
    return recording_resolver


def get_related_unit_perspective(info: MOInfo) -> UUID | None:
    """Get the organisation unit the related unit at the path was reached from."""
    path = info.path.as_list()
    perspectives = info.context.related_unit_perspectives
    # The nearest one, as related units may be nested within other related units
    for end in range(len(path) - 1, 0, -1):
        perspective = perspectives.get(tuple(path[:end]))
        if perspective is not None:
            return perspective
    return None
