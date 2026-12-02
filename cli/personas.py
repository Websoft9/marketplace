"""Local persona taxonomy shared by catalog and content workflows.

The English table in ``config/personas.json`` is authoritative. It holds three
layers:

* ``groups``: job families used for navigation and coarse filtering;
* ``roles``: cross-industry job roles used on product detail pages;
* ``personas``: industry-specific roles used only on vertical pages.

This is a local candidate table. It is intentionally not pushed to Contentful
until the taxonomy and assignments have been reviewed.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from .industries import industry_ids
from .marketplace import CONFIG_PATH

DEFAULT_PATH = CONFIG_PATH.parent / "personas.json"
SCHEMA_VERSION = 1
ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ROLE_TIERS = frozenset({"core", "specialist"})
PERSONA_TYPES = frozenset({"practitioner", "end-user", "administrator", "buyer"})
PERSONA_STATUSES = frozenset({"active", "candidate", "draft"})


class PersonaTableError(ValueError):
    """Raised when the local persona table is malformed."""


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise PersonaTableError(f"failed to read persona table {path}: {error}") from None
    except ValueError as error:
        raise PersonaTableError(f"persona table {path} is not valid JSON: {error}") from None


def _slug(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PersonaTableError(f"{label} must be a non-empty string")
    value = value.strip()
    if not ID_PATTERN.fullmatch(value):
        raise PersonaTableError(f"{label} {value!r} must be a lowercase slug")
    return value


def _text(value: Any, label: str, *, required: bool = True) -> str:
    if value is None:
        if required:
            raise PersonaTableError(f"{label} must be a string")
        return ""
    if not isinstance(value, str):
        raise PersonaTableError(f"{label} must be a string")
    value = value.strip()
    if required and not value:
        raise PersonaTableError(f"{label} must not be blank")
    return value


def _aliases(value: Any, label: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PersonaTableError(f"{label} must be an array of strings")
    result: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise PersonaTableError(f"{label}[{index}] must be a non-empty string")
        result.append(item.strip())
    return result


def _slug_list(value: Any, label: str, *, required: bool = True) -> list[str]:
    if not isinstance(value, list):
        raise PersonaTableError(f"{label} must be an array")
    if required and not value:
        raise PersonaTableError(f"{label} must not be empty")
    result: list[str] = []
    for index, item in enumerate(value):
        result.append(_slug(item, f"{label}[{index}]"))
    if len(set(result)) != len(result):
        raise PersonaTableError(f"{label} must not contain duplicates")
    return result


def _items(value: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise PersonaTableError(f"{label} must be a non-empty array")
    result: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise PersonaTableError(f"{label} item {index} must be an object")
        result.append(item)
    return result


def load_personas(
    path: str | Path | None = None, *, require_coverage: bool = True,
) -> dict[str, Any]:
    """Read and validate the local persona table.

    ``require_coverage`` defaults to true so every buyer industry keeps at least
    one persona entry. Set it to false when inspecting a partial draft.
    """
    source = Path(path) if path is not None else DEFAULT_PATH
    data = _read_json(source)
    if not isinstance(data, dict):
        raise PersonaTableError("persona table must be a JSON object")
    if data.get("schemaVersion") != SCHEMA_VERSION:
        raise PersonaTableError(
            f"persona table schemaVersion must be {SCHEMA_VERSION}"
        )

    groups: list[dict[str, str]] = []
    group_ids: set[str] = set()
    for index, item in enumerate(_items(data.get("groups"), "groups")):
        group_id = _slug(item.get("id"), f"groups[{index}].id")
        if group_id in group_ids:
            raise PersonaTableError(f"duplicate group id: {group_id}")
        groups.append({
            "id": group_id,
            "name": _text(item.get("name"), f"group {group_id} name"),
            "description": _text(
                item.get("description"), f"group {group_id} description",
                required=False,
            ),
        })
        group_ids.add(group_id)

    roles: list[dict[str, Any]] = []
    role_ids: set[str] = set()
    for index, item in enumerate(_items(data.get("roles"), "roles")):
        role_id = _slug(item.get("id"), f"roles[{index}].id")
        if role_id in role_ids:
            raise PersonaTableError(f"duplicate role id: {role_id}")
        group = _slug(item.get("group"), f"role {role_id} group")
        if group not in group_ids:
            raise PersonaTableError(f"role {role_id} references unknown group {group}")
        tier = item.get("tier")
        if tier not in ROLE_TIERS:
            raise PersonaTableError(
                f"role {role_id} tier must be one of {sorted(ROLE_TIERS)}"
            )
        roles.append({
            "id": role_id,
            "name": _text(item.get("name"), f"role {role_id} name"),
            "group": group,
            "tier": tier,
            "description": _text(
                item.get("description"), f"role {role_id} description"
            ),
            "aliases": _aliases(item.get("aliases"), f"role {role_id} aliases"),
        })
        role_ids.add(role_id)

    known_industries = industry_ids()
    personas: list[dict[str, Any]] = []
    persona_ids: set[str] = set()
    covered: set[str] = set()
    for index, item in enumerate(_items(data.get("personas"), "personas")):
        persona_id = _slug(item.get("id"), f"personas[{index}].id")
        if persona_id in persona_ids:
            raise PersonaTableError(f"duplicate persona id: {persona_id}")
        if persona_id in role_ids:
            raise PersonaTableError(
                f"persona id {persona_id} collides with a generic role id"
            )
        industries = _slug_list(
            item.get("industries"), f"persona {persona_id} industries"
        )
        for industry in industries:
            if industry not in known_industries:
                raise PersonaTableError(
                    f"persona {persona_id} references unknown industry {industry}"
                )
        persona_roles = _slug_list(
            item.get("roles", []), f"persona {persona_id} roles", required=False
        )
        for role in persona_roles:
            if role not in role_ids:
                raise PersonaTableError(
                    f"persona {persona_id} references unknown role {role}"
                )
        persona_type = item.get("personaType")
        if persona_type not in PERSONA_TYPES:
            raise PersonaTableError(
                f"persona {persona_id} type must be one of {sorted(PERSONA_TYPES)}"
            )
        status = item.get("status")
        if status not in PERSONA_STATUSES:
            raise PersonaTableError(
                f"persona {persona_id} status must be one of {sorted(PERSONA_STATUSES)}"
            )
        personas.append({
            "id": persona_id,
            "name": _text(item.get("name"), f"persona {persona_id} name"),
            "industries": industries,
            "roles": persona_roles,
            "personaType": persona_type,
            "status": status,
            "description": _text(
                item.get("description"), f"persona {persona_id} description"
            ),
            "aliases": _aliases(item.get("aliases"), f"persona {persona_id} aliases"),
        })
        persona_ids.add(persona_id)
        covered.update(industries)

    missing = sorted(known_industries - covered)
    if require_coverage and missing:
        raise PersonaTableError(
            "personas do not cover industries: " + ", ".join(missing)
        )

    return {
        "schemaVersion": SCHEMA_VERSION,
        "groups": groups,
        "roles": roles,
        "personas": personas,
        "uncoveredIndustries": missing,
    }


@lru_cache(maxsize=1)
def default_table() -> dict[str, Any]:
    """Return the validated default table. Callers must not mutate it."""
    return load_personas()


@lru_cache(maxsize=1)
def role_ids() -> frozenset[str]:
    """Return the authoritative generic role ids."""
    return frozenset(item["id"] for item in default_table()["roles"])


@lru_cache(maxsize=1)
def persona_ids() -> frozenset[str]:
    """Return the authoritative industry persona ids."""
    return frozenset(item["id"] for item in default_table()["personas"])


def personas_for_industry(
    industry_id: str, table: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return personas linked to one industry, active entries first."""
    current = table if table is not None else default_table()
    matches = [
        item for item in current["personas"] if industry_id in item["industries"]
    ]
    return sorted(
        matches,
        key=lambda item: (item["status"] != "active", item["id"]),
    )


def roles_by_group(
    table: dict[str, Any] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return generic roles grouped by job family, preserving table order."""
    current = table if table is not None else default_table()
    result: dict[str, list[dict[str, Any]]] = {
        group["id"]: [] for group in current["groups"]
    }
    for role in current["roles"]:
        result[role["group"]].append(role)
    return result


def uncovered_industries(table: dict[str, Any] | None = None) -> list[str]:
    """Return industry ids without any persona entry."""
    current = table if table is not None else default_table()
    return list(current["uncoveredIndustries"])
