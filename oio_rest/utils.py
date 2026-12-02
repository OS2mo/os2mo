# SPDX-FileCopyrightText: Magenta ApS <https://magenta.dk>
# SPDX-License-Identifier: MPL-2.0
import uuid

from oio_rest.db.db_helpers import get_attribute_fields
from oio_rest.db.db_helpers import get_attribute_names
from oio_rest.db.db_helpers import get_relation_names
from oio_rest.db.db_helpers import get_state_names


def is_urn(s):
    """Return whether string is likely a URN."""
    return s.startswith("urn:") or s.startswith("URN:")


def is_uuid(s):
    """Return whether the string is a UUID (and not a URN)"""
    if not is_urn(s):
        try:
            uuid.UUID(s)
            return True
        except ValueError:  # pragma: no cover
            return False


def escape_underscores(s):
    r"""Return the string with underscores escaped by backslashes.

    When making a search operation with wildcards, a lot happens. Going from the
    *bottom* of the stack the following happens:

    In SQL the match between two strings is made with [ILIKE from
    PostgresSQL](https://www.postgresql.org/docs/11.7/functions-matching.html#FUNCTIONS-LIKE).
    It is a case-insensitive string match that supports the wildcard
    operators `_` (underscore) to match a single character and `%` (percent
    sign) to match zero or more characters. To match a litteral underscore
    or percentage sign you must escape it with a single backslash as `\_` or
    `\%`

    In `/oio_rest/oio_rest/utils/build_registration.py` all incomming underscores `_` are
    replaced by an escaped underscore `\_`. This means it is not possible for the REST API
    user to send an underscore wildcard operator to SQL. This may change in the future.

    FastAPI et. al. take care of decoding
    [RFC 3986](https://datatracker.ietf.org/doc/html/rfc3986.html#section-2)
    percentage-encoded URIs. This means a percentage sign followed by two
    case insensitive hexidecimal signs (`0-F`) is decoded into the
    corresponding ASCII symbol. E.g. a `%45` in an URI is decoded to `E` in
    SQL and `%25` is decoded to `%`. However a percentage sign followed by
    something where the first character is anything other than a hexidecimal
    sign is ignored. E.g. `%g4` in an URI also remains `%g4` in SQL and
    `%magenta` remains `%magenta`.

    These three mechanisms combined results in some very novel behavior. See
    the table below:

    | URI Query       | PGSQL     | RegEx       | Matches |
    | --------------- | --------- | ----------- | ------------------------------------------------- |
    | `jkl`           | `jkl`     | `^jkl$`     | the string `jkl`                                  |
    | `_jkl`          | `\_jkl`   | `%jkl`      | a litteral underscore followed by `jkl`           |
    | `%jkl`/`%25jkl` | `%jkl`    | `^.*jkl$`   | zero or more of any characters followed by `jkl`  |
    | `%abc`          | `�c`      | `^�c$`      | the character 0xAB followed by `c`                |
    | `%afdeling`     | `�deling` | `^�deling$` | the character 0xAF followed by `deling`           |
    | `E6`/`%456`     | `E6`      | `^E6$`      | the string `E6`                                   |
    | `%25456`        | `%456`    | `^.*456$`   | zero or more of any characters followed by `456`  |
    | `\_jkl`         | `\\_jkl`  | `\\_jkl$`   | a `\` followed by any character followed by `jkl` |


    The best way to avoid most of the confusion is to always
    percentage-encode your URI and never write `\_` in your query.

    !!! attention
        **Always** use `RFC 3986 <3986#section-2>`{.interpreted-text role="rfc"}
    percentage-encoding for your search URI!
    """
    if s is None:
        return None  # pragma: no cover
    return s.replace("_", r"\_")


def build_relation(value, objekttype=None, virkning=None):
    relation = {"virkning": virkning, "objekttype": objekttype}
    if is_uuid(value):
        relation["uuid"] = value
    elif is_urn(value):
        relation["urn"] = value
    else:
        raise ValueError(
            "Relation has an invalid value (not a UUID or URN) '%s'" % value
        )  # pragma: no cover
    return relation


def split_param(value):
    """Return a tuple of the first and second item in a colon-separated str.

    E.g. if the input is "a:b", returns ("a", "b").
    If the input does not contain a color, e.g. "a", then ("a", None) is
    returned.
    """
    try:
        a, b = value.split(":")
        return a, b  # pragma: no cover
    except ValueError:
        return value, None


def to_lower_param(s: str) -> str:
    """Return the colon-separated string with the first
    item in lowercase. The second item is left untouched."""
    try:
        a, b = s.split(":")
        return f"{a.lower()}:{b}"  # pragma: no cover
    except ValueError:
        return s.lower()


def build_registration(class_name, list_args):
    registration = {}
    for f in list_args:
        attr = registration.setdefault("attributes", {})
        for attr_name in get_attribute_names(class_name):
            if f in get_attribute_fields(attr_name):
                for attr_value in list_args[f]:
                    attr_period = {f: escape_underscores(attr_value), "virkning": None}
                    attr.setdefault(attr_name, []).append(attr_period)

        state = registration.setdefault("states", {})
        for state_name in get_state_names(class_name):
            state_periods = state.setdefault(state_name, [])
            if f == state_name:
                for state_value in list_args[f]:
                    state_periods.append({state_name: state_value, "virkning": None})

        relation = registration.setdefault("relations", {})
        rel_name, objekttype = split_param(f)
        if rel_name in get_relation_names(class_name):
            relation.setdefault(rel_name, [])

            # Support multiple relation references at a time
            for rel in list_args[f]:
                relation[rel_name].append(build_relation(rel, objekttype))

    return registration
