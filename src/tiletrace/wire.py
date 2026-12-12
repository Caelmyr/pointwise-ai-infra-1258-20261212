"""Small JSON primitives shared by the command and stored records."""
from hashlib import sha256
import json
import re


class Conflict(ValueError):
    """A valid request cannot be applied to the current work."""


class Absent(ValueError):
    """The requested work or document has not been recorded."""


def canonical(document):
    return json.dumps(document, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def digest(document):
    return sha256(canonical(document).encode("utf-8")).hexdigest()


def fields(value, required=(), optional=()):
    if not isinstance(value, dict):
        raise ValueError("expected an object")
    missing = sorted(set(required) - value.keys())
    unexpected = sorted(value.keys() - set(required) - set(optional))
    if missing or unexpected:
        raise ValueError(f"missing fields {missing}, unexpected fields {unexpected}")
    return value


def name(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value):
        raise ValueError(f"invalid {label}")
    return value


def integer(value, label, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"{label} must be an integer in {lower}..{upper}")
    return value


def sequence(value, label, lower, upper):
    if not isinstance(value, list) or not lower <= len(value) <= upper:
        raise ValueError(f"{label} must have {lower}..{upper} elements")
    return value


def reference(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError(f"invalid {label} digest")
    return value
