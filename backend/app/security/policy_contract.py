"""Typed conditions for argument-aware policies.

Amounts on payments.charge are simulated integer units, the same integers
accepted by PaymentChargeArguments. They are not major or minor currency units.
This module does not reinterpret a stored amount.

A path comparison is a lexical check of the simulator string. It is not a
filesystem sandbox. A real file integration would also need operating-system
containment and symlink protections.
"""

from __future__ import annotations

MAX_CONDITIONS = 8
MAX_MEMBERS = 16
MAX_POLICIES = 100
MAX_TEXT = 254
SEMANTICS_LEGACY = 1
SEMANTICS_CONDITIONAL = 2

_INTEGER_OPERATORS = frozenset({"eq", "ne", "lt", "lte", "gt", "gte"})
_MEMBER_OPERATORS = frozenset({"eq", "ne", "in", "not_in"})
_TABLES = frozenset({"customers", "orders"})

CONTRACTS: dict[tuple[str, str], dict[str, dict[str, frozenset[str]]]] = {
    ("payments", "charge"): {
        "amount": {"type": "integer", "operators": _INTEGER_OPERATORS},
        "currency": {"type": "currency", "operators": _MEMBER_OPERATORS},
        "recipient": {"type": "recipient", "operators": _MEMBER_OPERATORS},
    },
    ("email", "send"): {
        "to": {"type": "email", "operators": _MEMBER_OPERATORS | {"email_domain"}},
    },
    ("files", "delete"): {
        "path": {"type": "path", "operators": _MEMBER_OPERATORS | {"path_prefix"}},
    },
    ("database", "read"): {
        "table": {"type": "table", "operators": _MEMBER_OPERATORS},
        "limit": {"type": "integer", "operators": _INTEGER_OPERATORS},
    },
}


class PolicyDefinitionError(ValueError):
    """The submitted policy definition cannot be stored."""


def validated_definition(tool: object, action: object, semantics_version: object, conditions: object) -> tuple[int, list]:
    """Return a normalized version and condition list, or reject the definition."""
    version = _version(semantics_version)
    if version == SEMANTICS_LEGACY:
        if conditions not in (None, [], ()):
            raise PolicyDefinitionError("A legacy policy cannot contain conditions.")
        return SEMANTICS_LEGACY, []
    if not isinstance(conditions, list):
        raise PolicyDefinitionError("Conditions must be a list.")
    if len(conditions) > MAX_CONDITIONS:
        raise PolicyDefinitionError("A policy has too many conditions.")
    if not conditions:
        return SEMANTICS_CONDITIONAL, []
    pair = (_exact_name(tool), _exact_name(action))
    contract = CONTRACTS.get(pair)
    if contract is None:
        raise PolicyDefinitionError("Conditions require an exact supported tool and action.")
    normalized = [_normalize_condition(contract, item) for item in conditions]
    return SEMANTICS_CONDITIONAL, normalized


def assess_conditions(tool: str, action: str, conditions: object, arguments: object) -> str:
    """Return matched, not_matched, indeterminate, or invalid.

    The arguments object is not modified. invalid means the stored policy
    itself cannot be read. indeterminate means this request cannot be compared
    safely with a readable condition.
    """
    if not isinstance(conditions, list) or len(conditions) > MAX_CONDITIONS:
        return "invalid"
    if not conditions:
        return "matched"
    contract = CONTRACTS.get((_plain(tool), _plain(action)))
    if contract is None:
        return "invalid"
    if not isinstance(arguments, dict):
        return "indeterminate"
    saw_indeterminate = False
    for item in conditions:
        outcome = _assess_one(contract, item, arguments)
        if outcome == "invalid":
            return "invalid"
        if outcome == "false":
            return "not_matched"
        if outcome == "indeterminate":
            saw_indeterminate = True
    if saw_indeterminate:
        return "indeterminate"
    return "matched"


def _version(value: object) -> int:
    if type(value) is not int or isinstance(value, bool):
        raise PolicyDefinitionError("The policy semantics version is not supported.")
    if value not in (SEMANTICS_LEGACY, SEMANTICS_CONDITIONAL):
        raise PolicyDefinitionError("The policy semantics version is not supported.")
    return value


def _exact_name(value: object) -> str:
    if not isinstance(value, str):
        raise PolicyDefinitionError("Conditions require an exact supported tool and action.")
    text = value.strip().lower()
    if not text or text in {"*", "any"}:
        raise PolicyDefinitionError("Conditions require an exact supported tool and action.")
    return text


def _plain(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _normalize_condition(contract: dict, item: object) -> dict:
    if not isinstance(item, dict) or set(item) != {"field", "operator", "value"}:
        raise PolicyDefinitionError("A condition must contain field, operator, and value.")
    field = item["field"]
    operator = item["operator"]
    if not isinstance(field, str) or field not in contract:
        raise PolicyDefinitionError("The condition field is not supported for this tool.")
    if not isinstance(operator, str) or operator not in contract[field]["operators"]:
        raise PolicyDefinitionError("The condition operator is not supported for this field.")
    kind = contract[field]["type"]
    value = _normalize_value(kind, operator, item["value"])
    return {"field": field, "operator": operator, "value": value}


def _normalize_value(kind: str, operator: str, value: object):
    if operator in {"in", "not_in"}:
        if not isinstance(value, list) or not value or len(value) > MAX_MEMBERS:
            raise PolicyDefinitionError("A membership condition needs a short explicit list.")
        members = [_normalize_scalar(kind, item) for item in value]
        if len(set(_stable(item) for item in members)) != len(members):
            raise PolicyDefinitionError("A membership list contains a duplicate.")
        return members
    if operator == "email_domain":
        return _normalize_domain_rule(value)
    if operator == "path_prefix":
        return _require_path(value)
    return _normalize_scalar(kind, value)


def _normalize_scalar(kind: str, value: object):
    if kind == "integer":
        number = _integer(value)
        if number is None:
            raise PolicyDefinitionError("An integer condition rejected this value.")
        return number
    if kind == "currency":
        currency = _currency(value)
        if currency is None:
            raise PolicyDefinitionError("A currency condition rejected this value.")
        return currency
    if kind == "email":
        if _split_address(value) is None or not isinstance(value, str):
            raise PolicyDefinitionError("An email condition rejected this value.")
        return value
    if kind == "path":
        return _require_path(value)
    if kind == "table":
        table = _table(value)
        if table is None:
            raise PolicyDefinitionError("A table condition rejected this value.")
        return table
    if kind == "recipient":
        recipient = _recipient(value)
        if recipient is None:
            raise PolicyDefinitionError("A recipient condition rejected this value.")
        return recipient
    raise PolicyDefinitionError("The condition field is not supported for this tool.")


def _normalize_domain_rule(value: object) -> dict:
    if not isinstance(value, dict) or set(value) != {"domain", "include_subdomains"}:
        raise PolicyDefinitionError("An email domain rule must set domain and include_subdomains.")
    if type(value["include_subdomains"]) is not bool:
        raise PolicyDefinitionError("include_subdomains must be true or false.")
    domain = _domain(value["domain"])
    if domain is None:
        raise PolicyDefinitionError("The email domain is not valid.")
    return {"domain": domain, "include_subdomains": value["include_subdomains"]}


def _assess_one(contract: dict, item: object, arguments: dict) -> str:
    if not isinstance(item, dict) or set(item) != {"field", "operator", "value"}:
        return "invalid"
    field = item.get("field")
    operator = item.get("operator")
    if not isinstance(field, str) or field not in contract:
        return "invalid"
    if not isinstance(operator, str) or operator not in contract[field]["operators"]:
        return "invalid"
    kind = contract[field]["type"]
    if field not in arguments:
        return "indeterminate"
    presented = arguments[field]
    if operator == "email_domain":
        return _email_domain_outcome(presented, item["value"])
    if operator == "path_prefix":
        return _path_prefix_outcome(presented, item["value"])
    expected = item["value"]
    if operator in {"in", "not_in"}:
        if not isinstance(expected, list):
            return "invalid"
        compared = [_present(kind, presented)]
        members = [_present(kind, member) for member in expected]
        if any(item is None for item in members):
            return "invalid"
        if compared[0] is None:
            return "indeterminate"
        found = compared[0] in members
        return "true" if found == (operator == "in") else "false"
    left = _present(kind, presented)
    right = _present(kind, expected)
    if right is None:
        return "invalid"
    if left is None:
        return "indeterminate"
    return _compare(operator, left, right)


def _present(kind: str, value: object):
    if kind == "integer":
        return _integer(value)
    if kind == "currency":
        return _currency(value)
    if kind == "email":
        if _split_address(value) is None or not isinstance(value, str):
            return None
        return value
    if kind == "path":
        return canonicalize_path(value)
    if kind == "table":
        return _table(value)
    if kind == "recipient":
        return _recipient(value)
    return None


def _compare(operator: str, left, right) -> str:
    if operator == "eq":
        return "true" if left == right else "false"
    if operator == "ne":
        return "true" if left != right else "false"
    if type(left) is not int or type(right) is not int:
        return "invalid"
    if operator == "lt":
        return "true" if left < right else "false"
    if operator == "lte":
        return "true" if left <= right else "false"
    if operator == "gt":
        return "true" if left > right else "false"
    if operator == "gte":
        return "true" if left >= right else "false"
    return "invalid"


def _email_domain_outcome(presented: object, expected: object) -> str:
    if not isinstance(expected, dict) or set(expected) != {"domain", "include_subdomains"}:
        return "invalid"
    if type(expected["include_subdomains"]) is not bool:
        return "invalid"
    approved = _domain(expected["domain"])
    if approved is None:
        return "invalid"
    split = _split_address(presented)
    if split is None:
        return "indeterminate"
    return "true" if _domain_matches(split[1], approved, expected["include_subdomains"]) else "false"


def _path_prefix_outcome(presented: object, expected: object) -> str:
    prefix = canonicalize_path(expected)
    if prefix is None or prefix != expected:
        return "invalid"
    path = canonicalize_path(presented)
    if path is None:
        return "indeterminate"
    if path == prefix or path.startswith(prefix + "/"):
        return "true"
    return "false"


def _require_path(value: object) -> str:
    path = canonicalize_path(value)
    if path is None or path != value:
        raise PolicyDefinitionError("A path condition must already be a canonical relative path.")
    return path


def canonicalize_path(value: object) -> str | None:
    """Return a relative slash-separated path, or None when the text is ambiguous."""
    if type(value) is not str or not value or len(value) > 500:
        return None
    if "\x00" in value or "\\" in value or "%" in value:
        return None
    if value.startswith("/") or (len(value) > 1 and value[1] == ":"):
        return None
    parts: list[str] = []
    for raw in value.split("/"):
        if raw in {"", "."}:
            continue
        if raw == "..":
            if not parts:
                return None
            parts.pop()
            continue
        if raw != raw.strip() or any(character in raw for character in ("\n", "\r", "\t")):
            return None
        parts.append(raw)
    if not parts:
        return None
    return "/".join(parts)


def _integer(value: object) -> int | None:
    if type(value) is not int:
        return None
    if value < -1_000_000_000_000 or value > 1_000_000_000_000:
        return None
    return value


def _currency(value: object) -> str | None:
    if type(value) is not str or len(value) != 3 or not value.isascii() or not value.isalpha():
        return None
    if value != value.upper():
        return None
    return value


def _table(value: object) -> str | None:
    if type(value) is not str or value not in _TABLES:
        return None
    return value


def _recipient(value: object) -> str | None:
    """A simulated payment label. Comparison keeps case and does not trim."""
    if type(value) is not str or not 1 <= len(value) <= 64:
        return None
    if any(character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-" for character in value):
        return None
    return value


def _split_address(value: object) -> tuple[str, str] | None:
    if type(value) is not str or not 3 <= len(value) <= 254:
        return None
    if any(ord(character) > 127 for character in value):
        return None
    if " " in value or value.count("@") != 1:
        return None
    local, domain = value.split("@", 1)
    if not local or local.startswith(".") or local.endswith("."):
        return None
    normalized = _domain(domain)
    if normalized is None:
        return None
    return local, normalized


def _domain(value: object) -> str | None:
    if type(value) is not str or not value or len(value) > 253:
        return None
    if any(ord(character) > 127 for character in value):
        return None
    text = value.strip().lower().rstrip(".")
    if not text or text.startswith(".") or ".." in text:
        return None
    labels = text.split(".")
    if len(labels) < 2:
        return None
    for label in labels:
        if not label or len(label) > 63 or label.startswith("-") or label.endswith("-"):
            return None
        if not all(character.isascii() and (character.isalnum() or character == "-") for character in label):
            return None
    return ".".join(labels)


def _domain_matches(actual: str, approved: str, include_subdomains: bool) -> bool:
    if actual == approved:
        return True
    if not include_subdomains:
        return False
    return actual.endswith("." + approved)


def _stable(value: object) -> str:
    if isinstance(value, dict):
        return str(sorted(value.items()))
    return str(value)
