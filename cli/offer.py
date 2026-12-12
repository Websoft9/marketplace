"""Deterministic AWS listing rendering, validation and change planning."""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
import re
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any

from .aws_marketplace import (
    CONTENT_FIELDS as FIELDS,
    FIELD_LIMITS as LIMITS,
    FIELD_SPECS,
    MEDIA_LIMITS,
    aws_call,
    aws_client,
    build_update_request,
    change_status,
    current_content,
    validate_role_arn,
)
from .marketplace import (
    CATALOG_URL,
    OFFER_SOURCE,
    REPO_ROOT,
    VERSIONS_URL,
    load_json,
    offer_codes_by_app,
    offer_variants_by_app,
)
from .os_catalog import OS_NAMES

ROOT = REPO_ROOT
DATA = ROOT / "data" / "listing"
SPECIAL_CASES = DATA / "app-special-cases.json"
# Clouds with a plan/apply implementation. Extend only together with the
# corresponding adapter, template and credential step.
APPLY_CLOUDS = ("aws",)
SPECIAL_CASE_SLOTS = {
    "editionLabel": "text",
    "pricingLead": "text",
    "titleTrademark": "text",
    "consoleExample": "text",
    "multiVersion": "flag",
    "multiOffers": "list",
}
DEFAULT_EDITION_LABEL = "Community Edition"
PLATFORM_PHRASE = " on AWS"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


PLACEHOLDER = re.compile(r"\{([^{}]+)\}")
COMMERCIAL_VERSION = re.compile(r"enterprise|(?<![a-z0-9])ee(?![a-z0-9])", re.IGNORECASE)


def resolve_placeholder(path: str, roots: dict[str, Any]) -> Any:
    normalized = re.sub(r"\[(\d+)\]", r".\1", path)
    current: Any = roots
    for part in normalized.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise ValueError(f"template placeholder not found: {path}")
    return current


def _find_outside(text: str, target: str) -> int:
    quote = None
    escaped = False
    for index, character in enumerate(text):
        if escaped:
            escaped = False
            continue
        if character == "\\":
            escaped = True
            continue
        if quote:
            if character == quote:
                quote = None
            continue
        if character in "'\"":
            quote = character
        elif character == target:
            return index
    return -1


def _split_outside(text: str, separator: str) -> list[str]:
    parts: list[str] = []
    start = 0
    while True:
        index = _find_outside(text[start:], separator)
        if index == -1:
            parts.append(text[start:])
            return parts
        index += start
        parts.append(text[start:index])
        start = index + len(separator)


def _unquote(text: str) -> str:
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    return text


def _evaluate_operand(text: str, roots: dict[str, Any]) -> Any:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return _unquote(text)
    return evaluate_expression(text, roots)


def evaluate_expression(expression: str, roots: dict[str, Any]) -> Any:
    expression = expression.strip()
    question = _find_outside(expression, "?")
    if question != -1:
        condition = expression[:question].strip()
        remainder = expression[question + 1:]
        colon = _find_outside(remainder, ":")
        if colon == -1:
            raise ValueError(f"invalid conditional template expression: {expression}")
        return (
            _evaluate_operand(remainder[:colon], roots)
            if evaluate_expression(condition, roots)
            else _evaluate_operand(remainder[colon + 1:], roots)
        )
    parts = _split_outside(expression, "|")
    value = resolve_placeholder(parts[0].strip(), roots)
    for filter_expression in parts[1:]:
        name, _, argument = filter_expression.partition(":")
        if name.strip() != "join":
            raise ValueError(f"unsupported template filter: {name.strip()}")
        if not isinstance(value, list):
            raise ValueError("join filter requires an array value")
        arguments = [_unquote(item.strip()) for item in _split_outside(argument, ",")]
        separator = arguments[0] if arguments else ", "
        suffix = arguments[1] if len(arguments) > 1 else ""
        joined = separator.join(str(item) for item in value)
        value = joined + suffix if joined else joined
    return value


def format_template(text: str, roots: dict[str, Any]) -> Any:
    match = PLACEHOLDER.fullmatch(text.strip())
    if match:
        return evaluate_expression(match.group(1), roots)
    return PLACEHOLDER.sub(lambda item: str(evaluate_expression(item.group(1), roots)), text)


def is_community_version(value: str) -> bool:
    """Return whether a version belongs to the offer's open-source edition.

    Version sources may list commercial builds next to community builds, for
    example ``5.26-enterprise`` or ``5.26-ee``. Those must not be advertised as
    selectable versions of the open-source offer.
    """
    return not COMMERCIAL_VERSION.search(str(value))


def display_version(value: str) -> str:
    """Keep at most two dotted components for listing display."""
    text = str(value).strip()
    parts = text.split(".")
    return ".".join(parts[:2]) if len(parts) > 2 else text


def version_choices(options: list[str]) -> str:
    values = [display_version(item) for item in options]
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]} or {values[1]}"
    return ", ".join(values[:-1]) + f", or {values[-1]}"


def multi_version_enabled(app_id: str, special_cases: dict | None = None) -> bool:
    """Return whether the application is curated for multiple versions and plans."""
    cases = special_cases if special_cases is not None else load_special_cases()
    return bool((cases.get(app_id) or {}).get("multiVersion"))


def version_values(app_id: str, version: str, version_options: list[str] | None, special_cases: dict) -> dict:
    """Shared AWS/Azure display rules; version availability is not image evidence."""
    options = [str(item).strip() for item in (version_options or [])]
    options = list(dict.fromkeys(display_version(item) for item in options
                                if item and item.casefold() != "latest" and is_community_version(item)))
    multi = multi_version_enabled(app_id, special_cases) and len(options) >= 2
    displayed = display_version(version) if version else ""
    choices = version_choices(options)
    choice = f" {choices}" if multi else (f" {displayed}" if displayed else "")
    selection = f" {'/'.join(options)} for selection" if multi else ""
    return {"id": app_id, "version": displayed, "choice": choice, "selection": selection,
            "multi": multi, "shortChoices": choices}


def load_special_cases(path: Path = SPECIAL_CASES) -> dict[str, dict[str, str | bool | list[str]]]:
    """Read per-application presentation exceptions from the repository.

    The file is optional: without it every application uses the template
    defaults. Unknown slots or malformed values fail instead of being ignored.
    """
    if not path.is_file():
        return {}
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    if data.get("schemaVersion") != 1:
        raise ValueError(f"{path} has an unsupported schemaVersion")
    apps = data.get("apps") or {}
    if not isinstance(apps, dict):
        raise ValueError(f"{path} apps must be an object keyed by application id")
    cases: dict[str, dict[str, str | bool | list[str]]] = {}
    for app_id, entry in apps.items():
        if not isinstance(app_id, str) or not app_id.strip() or app_id != app_id.strip():
            raise ValueError(f"{path} has an invalid application id")
        if not isinstance(entry, dict):
            raise ValueError(f"{path} entry {app_id!r} must be an object")
        unknown = set(entry) - set(SPECIAL_CASE_SLOTS)
        if unknown:
            raise ValueError(
                f"{path} entry {app_id!r} uses unsupported key(s): {', '.join(sorted(unknown))}"
            )
        for key, value in entry.items():
            kind = SPECIAL_CASE_SLOTS[key]
            if kind == "flag":
                if not isinstance(value, bool):
                    raise ValueError(f"{path} entry {app_id!r} {key} must be a boolean")
                continue
            if kind == "list":
                if not isinstance(value, list) or not value:
                    raise ValueError(f"{path} entry {app_id!r} {key} must be a non-empty array")
                seen: set[str] = set()
                for item in value:
                    if not isinstance(item, str):
                        raise ValueError(
                            f"{path} entry {app_id!r} {key} must contain strings"
                        )
                    if item != item.strip():
                        raise ValueError(
                            f"{path} entry {app_id!r} {key} item {item!r} has surrounding whitespace"
                        )
                    if not item and key != "multiOffers":
                        raise ValueError(
                            f"{path} entry {app_id!r} {key} must contain non-empty strings"
                        )
                    if item in seen:
                        raise ValueError(
                            f"{path} entry {app_id!r} {key} duplicates {item!r}"
                        )
                    seen.add(item)
                    if key == "multiOffers" and item:
                        parts = item.split(";")
                        if any(not part.strip() for part in parts):
                            raise ValueError(
                                f"{path} entry {app_id!r} {key} item {item!r} has an empty part"
                            )
                        parts = [part.strip() for part in parts]
                        if sum(1 for part in parts if is_os_label(part)) > 1:
                            raise ValueError(
                                f"{path} entry {app_id!r} {key} item {item!r} names more than one OS"
                            )
                        for part in parts:
                            if is_os_label(part) and part.casefold() not in {
                                name.casefold() for name in OS_NAMES
                            }:
                                raise ValueError(
                                    f"{path} entry {app_id!r} {key} item {item!r} "
                                    "must use an OS family name without a version"
                                )
                continue
            if not isinstance(value, str):
                raise ValueError(f"{path} entry {app_id!r} {key} must be a string")
            if value != value.strip():
                raise ValueError(f"{path} entry {app_id!r} {key} has surrounding whitespace")
        for key in ("pricingLead", "titleTrademark", "consoleExample"):
            if key in entry and not entry[key]:
                raise ValueError(f"{path} entry {app_id!r} {key} must not be empty")
        cases[app_id] = dict(entry)
    return cases


def edition_values(catalog_item: dict, special_cases: dict[str, dict[str, str | bool | list[str]]]) -> dict:
    """Resolve the edition label and pricing sentence for one application."""
    entry = special_cases.get(catalog_item.get("id")) or {}
    default_label = DEFAULT_EDITION_LABEL if catalog_item.get("hasenterprise") is True else ""
    label = entry.get("editionLabel", default_label)
    has_label = bool(label)
    trademark = str(catalog_item.get("trademark") or "").strip()
    if has_label:
        subject = f"{trademark} {label}" if trademark else f"the {label} edition"
        default_pricing = (
            f"This offer provides {subject}."
            " It does not include any commercial edition."
        )
    else:
        default_pricing = "No separate license fee is charged for the application."
    return {
        "label": label,
        "labelSpaced": f" {label}" if has_label else "",
        "hasLabel": has_label,
        "pricingLead": entry.get("pricingLead") or default_pricing,
    }


def branding_values(catalog_item: dict, special_cases: dict[str, dict[str, str | bool | list[str]]]) -> dict:
    """Resolve the trademark used in the AWS product title."""
    entry = special_cases.get(catalog_item.get("id")) or {}
    trademark = str(catalog_item.get("trademark") or "").strip()
    return {"titleTrademark": str(entry.get("titleTrademark") or trademark)}


def console_values(catalog_item: dict, special_cases: dict[str, dict[str, str | bool | list[str]]]) -> dict:
    """Resolve the one optional app-store example verified for this application.

    The example is editorial wording, not catalog data: it may name only an
    application the Console app store actually offers, and it keeps the
    "What is included" bullet short (one name, at most 110 characters).
    """
    entry = special_cases.get(catalog_item.get("id")) or {}
    example = str(entry.get("consoleExample") or "").strip()
    return {"example": example, "exampleSuffix": f", such as {example}" if example else ""}


def is_os_label(label: str) -> bool:
    """Treat a label as an operating system name when it starts with a known OS."""
    value = " ".join(str(label).casefold().split())
    return any(value == name or value.startswith(name + " ") for name in OS_NAMES)


def split_offer_label(label: str) -> tuple[str, list[str]]:
    """Split a semicolon-delimited label into its OS label and the others."""
    parts = [part.strip() for part in str(label or "").split(";") if part.strip()]
    os_label = next((part for part in parts if is_os_label(part)), "")
    others = [part for part in parts if part != os_label] if os_label else parts
    return os_label, others


def variant_title(title: str, trademark: str, label: str) -> str:
    """Apply offer-code labels to a rendered product title.

    A non-OS label is inserted after the trademark; an OS label replaces the
    `` on AWS`` platform phrase with `` on <OS>``.
    """
    os_label, others = split_offer_label(label)
    result = title
    if others:
        if not trademark or trademark not in result:
            raise ValueError(f"product title does not contain trademark {trademark!r}")
        result = result.replace(
            trademark, trademark + "".join(f" {item}" for item in others), 1
        )
    if os_label:
        if PLATFORM_PHRASE not in result:
            raise ValueError(f"product title does not contain {PLATFORM_PHRASE.strip()!r}")
        result = result.replace(PLATFORM_PHRASE, f" on {os_label}", 1)
    return result


def with_variant(bundle: dict, label: str, strict: bool = True) -> dict:
    """Return a bundle whose ProductTitle reflects one offer-code label.

    ``strict`` rejects an over-limit title. Build previews pass ``strict=False``
    so the title can be reported as a warning instead of blocking the file.
    """
    if bundle.get("fieldScope") == "assets":
        if set(bundle["content"]) - {"LogoUrl", "PromotionalMedia"}:
            raise ValueError("asset plans cannot contain listing copy fields")
        return bundle
    label = str(label or "").strip()
    if not label:
        return bundle
    content = dict(bundle["content"])
    title = variant_title(
        str(content.get("ProductTitle", "")),
        str(bundle.get("titleTrademark") or bundle.get("trademark") or ""),
        label,
    )
    warnings = []
    if len(title) > LIMITS["ProductTitle"]:
        if strict:
            raise ValueError(
                f"ProductTitle is {len(title)} characters, "
                f"maximum {LIMITS['ProductTitle']}"
            )
        warnings.append(
            {
                "field": "ProductTitle",
                "length": len(title),
                "max": LIMITS["ProductTitle"],
                "title": title,
            }
        )
    content["ProductTitle"] = title
    preview = copy.deepcopy(bundle.get("preview") or {})
    if isinstance(preview.get("content"), dict):
        preview["content"]["ProductTitle"] = title
    result = {
        **bundle,
        "content": content,
        "preview": preview,
        "variantLabel": label,
        "sourceHash": digest({"base": bundle["sourceHash"], "variant": label}),
    }
    if warnings:
        result["titleWarnings"] = warnings
    return result


def variant_labels(
    app: str,
    cloud: str,
    offer_source: str = OFFER_SOURCE,
    timeout: float = 30,
) -> dict[str, str]:
    """Return code-to-label mappings for one application and cloud."""
    try:
        variants = offer_variants_by_app(offer_source, timeout)
    except (OSError, ValueError, urllib.error.URLError) as error:
        raise ValueError(f"failed to read offer labels: {error}") from None
    return variants.get(app, {}).get(cloud, {})



def catalog_app_ids(source: str = CATALOG_URL, timeout: float = 30) -> list[str]:
    """Return the application ids from product_en.json in catalog order."""
    data = load_json(source, timeout)
    if not isinstance(data, list):
        raise ValueError("application catalog must be a JSON array")
    keys: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(data):
        key = item.get("key") if isinstance(item, dict) else None
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"application catalog item {index} has no string key")
        key = key.strip()
        if key in seen:
            raise ValueError(f"duplicate application key in application catalog: {key}")
        seen.add(key)
        keys.append(key)
    if not keys:
        raise ValueError("application catalog contains no applications")
    return keys


def normalize_app_id(value: str, available: list[str]) -> str:
    """Validate an application id and suggest corrections instead of guessing."""
    app = (value or "").strip()
    if not app:
        raise ValueError("application id is required")
    if re.search(r"\s", app):
        raise ValueError(f"application id must not contain whitespace: {value!r}")
    if app in available:
        return app
    lowered = app.casefold()
    if lowered in available:
        raise ValueError(f"application id is case-sensitive; use {lowered!r} instead of {app!r}")
    matches = difflib.get_close_matches(lowered, available, n=3, cutoff=0.6)
    hint = f"; did you mean {', '.join(repr(match) for match in matches)}?" if matches else ""
    raise ValueError(f"application {app!r} is not in the application catalog{hint}")


def offer_codes_for(
    app: str,
    cloud: str,
    offer_codes: list[str] | None = None,
    offer_source: str = OFFER_SOURCE,
    timeout: float = 30,
    allow_unlisted: bool = False,
) -> tuple[list[str], str, list[str]]:
    """Return offer codes for one application and cloud, plus their origin.

    With ``allow_unlisted`` an explicit code is authoritative even when the
    offer-codes matrix records it under another application. That is how an
    existing offer is deliberately reassigned; the returned third value lists
    the codes that bypassed the matrix so the caller can surface them.
    """
    by_app = offer_codes_by_app(offer_source, timeout)
    available = [str(code).strip() for code in ((by_app.get(app) or {}).get(cloud) or []) if str(code).strip()]
    requested = [str(code).strip() for code in (offer_codes or []) if str(code).strip()]
    requested = list(dict.fromkeys(requested))
    if requested:
        unlisted = [code for code in requested if code not in available]
        if unlisted and not allow_unlisted:
            known = ", ".join(available) if available else "none"
            raise ValueError(
                f"offer code(s) {', '.join(unlisted)} do not belong to {app!r} on {cloud} (known: {known})"
            )
        return requested, "explicit", unlisted
    if not available:
        raise ValueError(f"{app!r} has no {cloud} offer code in the offer source")
    return available, "catalog", []


def preflight(
    app: str,
    cloud: str,
    offer_codes: list[str] | None = None,
    catalog_source: str = CATALOG_URL,
    offer_source: str = OFFER_SOURCE,
    timeout: float = 30,
    allow_unlisted: bool = False,
    skip_code_check: bool = False,
) -> dict:
    """Validate the application id and offer codes without touching any cloud API."""
    app = normalize_app_id(app, catalog_app_ids(catalog_source, timeout))
    if skip_code_check:
        return {
            "schemaVersion": 1,
            "app": app,
            "cloud": cloud,
            "codes": [],
            "codeSource": "skipped",
        }
    codes, code_source, unlisted = offer_codes_for(
        app, cloud, offer_codes, offer_source, timeout, allow_unlisted=allow_unlisted
    )
    value = {
        "schemaVersion": 1,
        "app": app,
        "cloud": cloud,
        "codes": codes,
        "codeSource": code_source,
    }
    if unlisted:
        value["unlistedCodes"] = unlisted
    return value


def versions_snapshot(source: str = VERSIONS_URL, timeout: float = 30) -> list[dict]:
    """Read and validate the application version source for one run."""
    try:
        data = load_json(source, timeout)
    except (OSError, ValueError, urllib.error.URLError) as error:
        raise ValueError(f"failed to read versions: {error}") from None
    if not isinstance(data, list):
        raise ValueError("versions source must be a JSON array")
    for index, item in enumerate(data):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or not item["id"].strip()
        ):
            raise ValueError(f"version source item {index} requires a non-empty string id")
    return data


def require_role_arn(cloud: str, kind: str, value: str) -> str:
    """Validate the plan or apply role ARN for one cloud."""
    names = {
        "plan": "AWS_PLAN_ROLE_ARN, or AWS_ROLE_ARN",
        "apply": "AWS_APPLY_ROLE_ARN, or AWS_ROLE_ARN",
    }.get(kind)
    if names is None:
        raise ValueError(f"unknown role kind: {kind}")
    location = (
        f"on the {cloud}-marketplace-production environment"
        if kind == "apply"
        else "as a repository variable"
    )
    if not (value or "").strip():
        raise ValueError(f"configure {names} {location}")
    return validate_role_arn(value, f"{cloud} {kind} role ARN")


def listing_targets(catalog_item: dict) -> list[dict]:
    """Read the per-entity targets recorded in a catalog item."""
    raw = catalog_item.get("targets")
    targets: list[dict] = []
    if isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, dict):
                raise ValueError("catalog targets must be objects with code and entityId")
            entity_id = entry.get("entityId")
            if not isinstance(entity_id, str) or not entity_id.strip():
                raise ValueError("catalog target requires a non-empty entityId")
            target = {"code": entry.get("code") or None, "entityId": entity_id.strip()}
            if entry.get("offer") is not None:
                target["offer"] = entry["offer"]
            targets.append(target)
    if not targets and catalog_item.get("entityId"):
        targets.append({"code": None, "entityId": str(catalog_item["entityId"])})
    return targets


SEARCH_KEYWORDS = FIELD_SPECS["SearchKeywords"]


def fit_search_keywords(content: dict) -> dict | None:
    """Trim the trailing SearchKeywords that exceed the per-offer limits.

    Keywords are priority-ordered, so keeping the leading entries is the
    deterministic choice. Only list-level overflow is trimmed; a single
    over-limit keyword, duplicates and an empty list still fail validation.
    Returns the dropped tail for the preview and build warning, or ``None``
    when the list already fits.
    """
    values = content.get("SearchKeywords")
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        return None
    kept: list[str] = []
    total = 0
    for value in values:
        if len(kept) >= SEARCH_KEYWORDS["maxItems"]:
            break
        if total + len(value) > SEARCH_KEYWORDS["maxCombined"]:
            break
        kept.append(value)
        total += len(value)
    if len(kept) == len(values) or not kept:
        return None
    content["SearchKeywords"] = kept
    return {
        "original": len(values),
        "kept": len(kept),
        "dropped": values[len(kept):],
        "originalCharacters": sum(len(value) for value in values),
        "combinedCharacters": total,
    }


def validate_vendor_catalog(document: dict) -> None:
    """Validate independent seller profiles; incomplete authoring profiles are allowed."""
    if not isinstance(document, dict) or type(document.get("schemaVersion")) is not int or document["schemaVersion"] != 2:
        raise ValueError("vendor catalog.schemaVersion must be 2")
    vendors = document.get("vendors")
    if not isinstance(vendors, list) or not vendors:
        raise ValueError("vendor catalog.vendors must be a non-empty array")
    ids = set()
    for profile in vendors:
        if not isinstance(profile, dict):
            raise ValueError("vendor catalog entries must be objects")
        vendor_id = profile.get("id")
        if not isinstance(vendor_id, str) or not vendor_id.strip() or vendor_id != vendor_id.strip():
            raise ValueError("vendor catalog entries require a non-empty id without surrounding whitespace")
        if vendor_id in ids:
            raise ValueError(f"duplicate vendor id: {vendor_id}")
        ids.add(vendor_id)
        if not isinstance(profile.get("name"), str) or not profile["name"].strip():
            raise ValueError(f"vendors.{vendor_id}.name must be non-empty text")
        for field, value in profile.items():
            if field == "azureConfiguration":
                # Business metadata may be staged incomplete; consuming commands
                # require populated values. Keep nested shapes closed.
                required = {"cloudSolutionProviderContact", "cloudSolutionProviderMarketingMaterials"}
                optional = {"supportContact", "engineeringContact", "previewAudiences", "customerLeads"}
                if (not isinstance(value, dict) or not required <= set(value)
                        or set(value) - required - optional
                        or not isinstance(value.get("cloudSolutionProviderContact"), dict)
                        or set(value["cloudSolutionProviderContact"]) != {"name", "email", "phone"}
                        or any(not isinstance(item, str) for item in value["cloudSolutionProviderContact"].values())
                        or not isinstance(value.get("cloudSolutionProviderMarketingMaterials"), str)):
                    raise ValueError(f"vendors.{vendor_id}.azureConfiguration requires CSP name/email/phone strings and marketing URL text")
                for contact in ("supportContact", "engineeringContact"):
                    if contact in value and (not isinstance(value[contact], dict)
                            or set(value[contact]) != {"name", "email", "phone"}
                            or any(not isinstance(item, str) for item in value[contact].values())):
                        raise ValueError(f"vendors.{vendor_id}.azureConfiguration.{contact} requires name/email/phone strings")
                if "previewAudiences" in value and (not isinstance(value["previewAudiences"], list)
                        or any(not isinstance(row, dict) or set(row) != {"type", "id", "label"}
                               or any(not isinstance(item, str) for item in row.values())
                               for row in value["previewAudiences"])):
                    raise ValueError(f"vendors.{vendor_id}.azureConfiguration.previewAudiences requires type/id/label objects")
                if "customerLeads" in value:
                    from .azure_leads import validate_metadata
                    validate_metadata(value["customerLeads"])
            elif field == "highlights":
                if not isinstance(value, list) or not 1 <= len(value) <= 3 or any(not isinstance(item, str) or not item.strip() for item in value):
                    raise ValueError(f"vendors.{vendor_id}.highlights must contain 1–3 non-empty strings")
            elif not isinstance(value, str) or not value.strip():
                raise ValueError(f"vendors.{vendor_id}.{field} must be non-empty text")
    default = document.get("defaultVendorId")
    if not isinstance(default, str) or default not in ids:
        raise ValueError("vendor catalog.defaultVendorId must name an existing vendor")


def select_vendor(document: dict, vendor_id: str | None = None) -> tuple[str, dict]:
    validate_vendor_catalog(document)
    selected = vendor_id if vendor_id is not None else document["defaultVendorId"]
    by_id = {profile["id"]: profile for profile in document["vendors"]}
    if selected not in by_id:
        raise ValueError(f"unknown vendor id: {selected}")
    return selected, dict(by_id[selected])


def render(catalog_item: dict, version: str, vendor_path: Path = DATA / "vendor.json", template_path: Path = DATA / "templates/aws-ami.json", version_options: list[str] | None = None, special_cases_path: Path = SPECIAL_CASES, vendor_id: str | None = None) -> dict:
    selected_vendor, vendor = select_vendor(read_json(vendor_path), vendor_id)
    template = read_json(template_path)
    special_cases = load_special_cases(special_cases_path)
    versions = version_values(catalog_item.get("id"), version, version_options, special_cases)
    namespaces = template.get("namespaces")
    if not isinstance(namespaces, list) or not namespaces or any(not isinstance(namespace, str) or not namespace for namespace in namespaces):
        raise ValueError("template.namespaces must contain at least one namespace")
    template_id = catalog_item.get("templateId") or "aws-ami-v1"
    if template.get("templateId") != template_id or template.get("schemaVersion") != 1:
        raise ValueError("unsupported or mismatched template")
    entity_type = catalog_item.get("entityType") or "AmiProduct@1.0"
    vendor_fields = (
        "aboutVendor",
        "billingSummary",
        "consoleSummary",
        "sshSummary",
        "supportSummary",
        "supportContact",
        "supportScope",
        "trademarkStatement",
    )
    for field in vendor_fields:
        if not isinstance(vendor.get(field), str) or not vendor[field].strip():
            raise ValueError(f"vendor.{field} must be non-empty text")
    highlights = vendor.get("highlights")
    if not isinstance(highlights, list) or not 1 <= len(highlights) <= 3 or any(
        not isinstance(item, str) or not item.strip() for item in highlights
    ):
        raise ValueError("vendor.highlights must contain 1–3 non-empty strings")
    if template.get("vendorId") and template["vendorId"] != selected_vendor:
        raise ValueError(f"template.vendorId does not match selected vendor: {selected_vendor}")
    catalog_values = dict(catalog_item)
    if not isinstance(catalog_values.get("hasenterprise"), bool):
        catalog_values["hasenterprise"] = True
    editions = edition_values(catalog_values, special_cases)
    branding = branding_values(catalog_values, special_cases)
    available = {
        "catalog": catalog_values,
        "branding": branding,
        "versions": versions,
        "vendor": vendor,
        "editions": editions,
    }
    roots = {}
    for namespace in namespaces:
        if namespace not in available:
            raise ValueError(f"template namespace has no source: {namespace}")
        roots[namespace] = available[namespace]
    target = template.get("target") or {}
    if target:
        if target.get("platform") not in (None, "aws"):
            raise ValueError("template target.platform must be aws")
        if target.get("entityType") not in (None, entity_type):
            raise ValueError("template target.entityType does not match the listing")
        if target.get("changeType") not in (None, "UpdateInformation"):
            raise ValueError("template target.changeType must be UpdateInformation")
    content = {key: [format_template(item, roots) for item in value] if isinstance(value, list) else format_template(value, roots) for key, value in template["content"].items()}
    rendered_sections = [
        {
            "heading": format_template(section["heading"], roots),
            "text": format_template(section["text"], roots),
        }
        for section in template["longDescriptionSections"]
    ]
    heading_format = "**{}**" if template.get("boldLongDescriptionHeadings") else "{}"
    content["LongDescription"] = "\n\n".join(
        (heading_format.format(section["heading"]) + "\n\n" if section["heading"] else "") + section["text"]
        for section in rendered_sections
    )
    preview_only_template = template.get("previewOnlySections") or []
    if not isinstance(preview_only_template, list):
        raise ValueError("template.previewOnlySections must be an array")
    preview_only_sections = []
    for section in preview_only_template:
        if not isinstance(section, dict) or set(section) != {"id", "heading", "text"}:
            raise ValueError("template.previewOnlySections items require id, heading and text")
        preview_only_sections.append(
            {
                "id": format_template(section["id"], roots),
                "heading": format_template(section["heading"], roots),
                "text": format_template(section["text"], roots),
            }
        )
    for field in ("Categories", "VideoUrls"):
        if not content.get(field):
            content.pop(field, None)
    if not content.get("LogoUrl"):
        content.pop("LogoUrl", None)
    resources = template.get("AdditionalResources", template.get("additionalResources")) or []
    if resources:
        content["AdditionalResources"] = [
            {key: format_template(str(value), roots) for key, value in item.items()} for item in resources
        ]
    content.update(catalog_item.get("contentOverrides") or {})
    keyword_truncation = fit_search_keywords(content)
    # Absent optional fields preserve the current AWS value. Empty arrays never clear it implicitly.
    validate_content(content)
    blockers = []
    if vendor.get("contentStatus") == "draft":
        blockers.append(f"vendor: {selected_vendor} copy requires review before publication")
    if not version:
        blockers.append("versions: version is missing")
    entity_id = catalog_item.get("entityId")
    targets = listing_targets(catalog_item)
    if not targets:
        blockers.append("listing: Catalog EntityId is missing")
    preview_content = {
        key: value
        for key, value in content.items()
        if key not in {"LongDescription", "AdditionalResources"}
    }
    preview = {
        "schemaVersion": template["schemaVersion"],
        "templateId": template["templateId"],
        "vendorId": selected_vendor,
        "target": template.get("target", {}),
        "AdditionalResources": content.get("AdditionalResources", []),
        "content": preview_content,
        "longDescriptionSections": rendered_sections,
        "previewOnlySections": preview_only_sections,
    }
    if keyword_truncation:
        preview["keywordTruncation"] = keyword_truncation
    return {
        "schemaVersion": 1, "key": catalog_item["id"], "entityId": entity_id, "entityType": entity_type,
        "templateId": template["templateId"], "content": content, "preview": preview,
        "vendorId": selected_vendor,
        "targets": targets,
        "trademark": catalog_item.get("trademark") or "",
        "titleTrademark": branding["titleTrademark"],
        "multiOffers": (special_cases.get(catalog_item["id"]) or {}).get("multiOffers"),
        "offerCodes": catalog_item.get("offerCodes") or {},
        "publishBlockers": blockers,
        "sourceHash": digest({"catalog": catalog_item, "version": version, "vendorId": selected_vendor, "vendor": vendor, "template": template, "specialCases": special_cases.get(catalog_item["id"])}),
    }


def validate_promotional_media(items: list) -> None:
    """Validate the AWS promotional media list and its per-item limits."""
    if not isinstance(items, list) or not 1 <= len(items) <= MEDIA_LIMITS["maxItems"]:
        raise ValueError(
            f"PromotionalMedia must contain 1–{MEDIA_LIMITS['maxItems']} items"
        )
    videos = images = 0
    seen_urls: set[str] = set()
    for index, item in enumerate(items):
        path = f"PromotionalMedia[{index}]"
        if not isinstance(item, dict):
            raise ValueError(f"{path} must be an object")
        unknown = set(item) - {"Type", "Url", "Title", "Description", "PreviewUrl"}
        if unknown:
            raise ValueError(f"{path} has unsupported fields: {', '.join(sorted(unknown))}")
        media_type = item.get("Type")
        if media_type not in {"Image", "Video"}:
            raise ValueError(f"{path}.Type must be Image or Video")
        url = item.get("Url")
        if not isinstance(url, str) or not re.fullmatch(r"https://\S+", url):
            raise ValueError(f"{path}.Url requires an HTTPS URL")
        if url in seen_urls:
            raise ValueError(f"{path}.Url duplicates another media item")
        seen_urls.add(url)
        title = item.get("Title")
        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title) > MEDIA_LIMITS["titleMax"]
        ):
            raise ValueError(
                f"{path}.Title must contain 1–{MEDIA_LIMITS['titleMax']} characters"
            )
        description = item.get("Description")
        if description is not None and (
            not isinstance(description, str)
            or len(description) > MEDIA_LIMITS["descriptionMax"]
        ):
            raise ValueError(
                f"{path}.Description must contain at most "
                f"{MEDIA_LIMITS['descriptionMax']} characters"
            )
        preview = item.get("PreviewUrl")
        if preview is not None:
            if media_type != "Video":
                raise ValueError(f"{path}.PreviewUrl is only supported for Video")
            if not isinstance(preview, str) or not re.fullmatch(r"https://\S+", preview):
                raise ValueError(f"{path}.PreviewUrl requires an HTTPS URL")
        if media_type == "Video":
            videos += 1
        else:
            images += 1
    if videos > MEDIA_LIMITS["maxVideos"]:
        raise ValueError(
            f"PromotionalMedia supports at most {MEDIA_LIMITS['maxVideos']} videos"
        )
    if images > MEDIA_LIMITS["maxImages"]:
        raise ValueError(
            f"PromotionalMedia supports at most {MEDIA_LIMITS['maxImages']} images"
        )


def validate_content(content: dict) -> None:
    if not content or set(content) - FIELDS:
        raise ValueError("unsupported or empty UpdateInformation content")
    for field, maximum in LIMITS.items():
        value = content.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > maximum:
            raise ValueError(f"{field} must contain 1–{maximum} characters")
    for field, maximum, item_max in (("Highlights", 3, 500), ("SearchKeywords", 15, 50), ("Categories", 3, None)):
        if field not in content:
            continue
        values = content[field]
        if not isinstance(values, list) or not 1 <= len(values) <= maximum or any(not isinstance(item, str) or not item.strip() or (item_max and len(item) > item_max) for item in values):
            raise ValueError(f"invalid {field}")
        if len({item.casefold() for item in values}) != len(values):
            raise ValueError(f"duplicate {field}")
    if sum(map(len, content["SearchKeywords"])) > 250:
        raise ValueError("SearchKeywords exceeds 250 combined characters")
    for field in ("LogoUrl", "VideoUrls", "AdditionalResources"):
        if field not in content:
            continue
        value = content[field]
        if field == "LogoUrl":
            urls = [value]
        elif field == "VideoUrls":
            if not isinstance(value, list) or len(value) > 1:
                raise ValueError("VideoUrls supports at most one URL")
            urls = value
        else:
            if not isinstance(value, list) or len(value) > 3 or any(not isinstance(item, dict) or set(item) != {"Text", "Url"} or not isinstance(item["Text"], str) or not item["Text"].strip() for item in value):
                raise ValueError("invalid AdditionalResources")
            urls = [item["Url"] for item in value]
        if any(not isinstance(url, str) or not re.fullmatch(r"https://[^\s?#]+", url) for url in urls):
            raise ValueError(f"{field} requires unsigned HTTPS URLs")
    if "PromotionalMedia" in content:
        validate_promotional_media(content["PromotionalMedia"])
    def text_values(value, path):
        if isinstance(value, str):
            yield path, value
        elif isinstance(value, list):
            for index, item in enumerate(value):
                yield from text_values(item, f"{path}[{index}]")
        elif isinstance(value, dict):
            for key, item in value.items():
                yield from text_values(item, f"{path}.{key}")

    values = list(text_values(content, "content"))

    def first_match(predicate):
        return next(((path, value) for path, value in values if predicate(value)), None)

    match = first_match(lambda value: re.search(r"[\x00-\x08\x0b-\x1f]", value))
    if match:
        path, value = match
        raise ValueError(f"{path} contains unsupported control characters: {value[:120]!r}")
    match = first_match(lambda value: "  " in value)
    if match:
        path, value = match
        raise ValueError(f"{path} contains consecutive spaces: {value[:120]!r}")
    match = first_match(lambda value: re.search(r"\{[A-Za-z][A-Za-z0-9_]*\}", value))
    if match:
        path, value = match
        raise ValueError(f"{path} contains unresolved template placeholders: {value[:120]!r}")


def _asset_review_value(value):
    """Display old URL paths without persisting signed parameters/credentials."""
    if isinstance(value, dict):
        return {key: _asset_review_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_asset_review_value(item) for item in value]
    if isinstance(value, str) and value.startswith(("https://", "http://")):
        parts = urllib.parse.urlsplit(value)
        if parts.query or parts.fragment or "@" in parts.netloc:
            return urllib.parse.urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", "")) + " [parameters redacted]"
    return value


def plan(bundle: dict, entity: dict, *, refresh_assets: bool = True) -> dict:
    identifier = entity.get("EntityIdentifier", "")
    if not bundle["entityId"] or identifier.split("@")[0] != bundle["entityId"] or "@" not in identifier:
        raise ValueError("snapshot EntityIdentifier does not match the master Catalog EntityId/revision")
    current = current_content(entity)
    if bundle.get("fieldScope") == "assets" and set(bundle["content"]) - {"LogoUrl", "PromotionalMedia"}:
        raise ValueError("asset plans cannot contain listing copy fields")
    is_assets = bundle.get("fieldScope") == "assets"
    if is_assets and refresh_assets and (not isinstance(bundle.get("operationId"), str)
                                        or not re.fullmatch(r"[0-9a-f]{32}", bundle["operationId"])):
        raise ValueError("asset refresh plan requires its generated operation ID")
    changes = {key: value for key, value in bundle["content"].items()
               if current.get(key) != value or (is_assets and refresh_assets)}
    if (bundle.get("fieldScope") == "assets" and "PromotionalMedia" in changes
            and any(item.get("Type") != "Image" for item in current.get("PromotionalMedia", []))):
        raise ValueError("image-only asset plan cannot replace existing non-image PromotionalMedia; preserve that field")
    request = build_update_request(bundle, identifier, changes)
    result = {"schemaVersion": 1, "key": bundle["key"], "sourceHash": bundle["sourceHash"], "baseRevision": identifier, "currentHash": digest(current), "publishBlockers": bundle["publishBlockers"], "diff": {key: {"before": current.get(key), "after": value} for key, value in changes.items()}, "request": request}
    if bundle.get("fieldScope") == "assets":
        result["fieldScope"] = "assets"
        result["refreshAssets"] = refresh_assets
        result["operationId"] = bundle.get("operationId")
        for field in result["diff"]:
            result["diff"][field]["before"] = _asset_review_value(result["diff"][field]["before"])
    result["planHash"] = digest(result)
    return result


def multi_plan(bundle: dict, entities: list[dict], labels: dict[str, str] | None = None) -> dict:
    """Plan one content render against several Catalog entities.

    Each entry in ``entities`` carries its own ``code``, ``entityId`` and the
    ``describe_entity`` response. A code with a display label gets its own
    ProductTitle, so every target plan stays bound to its own EntityId,
    revision and offer-code label.
    """
    labels = labels or {}
    targets = []
    seen_entities: set[str] = set()
    for entry in entities:
        entity_id = entry["entityId"]
        if entity_id in seen_entities:
            raise ValueError(
                f"duplicate Catalog entity in plan targets: {entity_id}; "
                "each entity must be submitted once"
            )
        seen_entities.add(entity_id)
        target_bundle = with_variant(
            {**bundle, "entityId": entity_id}, labels.get(entry.get("code"), "")
        )
        target_plan = plan(target_bundle, entry["entity"])
        targets.append(
            {
                "code": entry.get("code"),
                "entityId": entity_id,
                "plan": target_plan,
            }
        )
    result = {
        "schemaVersion": 1,
        "key": bundle["key"],
        "sourceHash": digest([target["plan"]["sourceHash"] for target in targets]),
        "publishBlockers": bundle["publishBlockers"],
        "targets": targets,
        "planHash": digest(targets),
    }
    if bundle.get("fieldScope") == "assets":
        result.update(fieldScope="assets", refreshAssets=True, operationId=bundle["operationId"])
    return result
