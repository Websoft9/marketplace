"""Standard buyer-industry taxonomy shared by pull, verify and push.

The English table in ``config/industries.json`` is authoritative. Catalog
values are the stable ``id`` values, never display titles or free-form text.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .marketplace import CONFIG_PATH

# Non-editable installs place cli/ in site-packages, not beside repository data.
# Use the same checkout/config discovery as the other business configuration.
DEFAULT_PATH = CONFIG_PATH.parent / "industries.json"
ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def load_industries(path: str | Path | None = None) -> list[dict[str, str]]:
    """Read and shape-check the industry table."""
    source = Path(path) if path is not None else DEFAULT_PATH
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"failed to read industry table {source}: {error}") from None
    except ValueError as error:
        raise ValueError(f"industry table {source} is not valid JSON: {error}") from None
    if not isinstance(data, list) or not data:
        raise ValueError("industry table must be a non-empty JSON array")
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"industry table item {index} is not an object")
        industry_id = item.get("id")
        name = item.get("name")
        if not isinstance(industry_id, str) or not industry_id.strip():
            raise ValueError(f"industry table item {index} has no string id")
        if not ID_PATTERN.fullmatch(industry_id):
            raise ValueError(f"industry id {industry_id!r} must be a lowercase slug")
        if industry_id in seen:
            raise ValueError(f"duplicate industry id: {industry_id}")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"industry {industry_id} has no string name")
        seen.add(industry_id)
        description = item.get("description")
        result.append({
            "id": industry_id,
            "name": name.strip(),
            "description": description.strip() if isinstance(description, str) else "",
        })
    return result


@lru_cache(maxsize=1)
def industry_ids() -> frozenset[str]:
    """Return the authoritative industry ids."""
    return frozenset(item["id"] for item in load_industries())


@lru_cache(maxsize=1)
def industry_names() -> dict[str, str]:
    """Return industry id to English display name."""
    return {item["id"]: item["name"] for item in load_industries()}


def title_to_id() -> dict[str, str]:
    """Return case-folded display names for actionable title-to-id errors."""
    return {name.casefold(): industry_id for industry_id, name in industry_names().items()}
