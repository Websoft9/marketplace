"""Refresh draft copy and version plans without publishing or deleting resources."""

from __future__ import annotations

import copy
import re
import urllib.parse
from dataclasses import dataclass, field

from . import azure_draft as draft, azure_draft_plan as plans, azure_draft_setup as setup
from .offer import digest, display_version, format_template
from . import azure_plan_mapping as plan_mapping, os_catalog


class PreflightError(ValueError):
    """A known failure before the configure POST was attempted."""


@dataclass
class UpdateContext:
    """Command-local verification and public schemas; never persisted or shared globally."""

    verified_identity: tuple[str, str, str] | None = None
    schemas: dict = field(default_factory=dict)


def kind(row):
    return row.get("$schema", "").split("/")[-2]


# Version-source tags often carry channel, build or stack segments that are not
# part of the customer-facing application version. Only remove segments that do
# not distinguish the application release; JDK, pre-release and date/build parts
# stay. OS base-image names and edition/channel markers are display noise.
VERSION_NOISE_SUFFIXES = {
    "0", "alpine", "apache", "bookworm", "bullseye", "buster", "ce", "cli",
    "community", "debian", "focal", "fpm", "jammy", "jupyter", "latest",
    "lts", "management", "noble", "slim", "temurin", "trixie", "ubuntu", "xe",
}
VERSION_NOISE_PATTERNS = (
    re.compile(r"ce(?:\.\d+)?", re.IGNORECASE),
    re.compile(r"ls\d+", re.IGNORECASE),
    re.compile(r"rc(?:\.\d+)?", re.IGNORECASE),
)
DATE_BUILD_VERSION = re.compile(r"(\d{4}-\d{2}-\d{2})\.\d+")


def strip_version_noise(value):
    """Remove a leading v and non-meaningful trailing hyphen/date-build parts.

    The version source may use a Docker tag such as ``v0.64-lts``,
    ``4.4-management`` or ``9.0-cli-ls84``. The customer-facing release is the
    numeric part; channel/build/stack/pre-release suffixes are noise. Meaningful
    suffixes such as ``jdk21`` or a date stay in place. A date release's
    trailing build number (for example ``2026-05-20.143``) is dropped.
    """
    version = str(value).strip()
    if re.match(r"^[vV](?=\d)", version):
        version = version[1:]
    parts = version.split("-")
    while len(parts) > 1:
        tail = parts[-1]
        if tail.casefold() in VERSION_NOISE_SUFFIXES or any(
                pattern.fullmatch(tail) for pattern in VERSION_NOISE_PATTERNS):
            parts.pop()
            continue
        break
    version = "-".join(parts)
    date_build = DATE_BUILD_VERSION.fullmatch(version)
    return date_build.group(1) if date_build else version


def explicit_versions(values):
    """Return clean, unique, customer-facing version labels.

    A version source is never rejected for its shape. Leading ``v`` and
    non-meaningful suffixes are removed. If two distinct source tags collapse
    to one clean label, the original tags are retained so the Plans remain
    distinguishable instead of blocking the update.
    """
    sources = []
    for raw in values:
        version = str(raw).strip()
        if not version or version.casefold() == "latest" or not draft.is_community_version(version):
            continue
        if re.match(r"^[vV](?=\d)", version):
            version = version[1:]
        if version not in sources:
            sources.append(version)
    grouped = {}
    for source in sources:
        label = strip_version_noise(source)
        if not label or label.casefold() == "latest":
            continue
        grouped.setdefault(label, []).append(source)
    result = []
    for label, group in grouped.items():
        result.extend([label] if len(group) == 1 else group)
    return result


def plan_versions(item, values):
    """Return the versions allowed to become plans and offer copy.

    A single-version application has exactly one plan. ``multiVersion: true``
    allows every explicit non-commercial release to become a plan and to appear
    in the offer copy.
    """
    versions = explicit_versions(values)
    return versions if draft.multi_version_enabled(item["id"]) else versions[:1]


def require_plan_policy(item, structure, offer_id=None):
    """Reject managed multi-version plans unless multiVersion is explicitly curated.

    Legacy OS-variant plans are not version slots and remain outside this policy.
    The check covers generated versions, stable slot IDs and authored slot mappings.
    """
    if draft.multi_version_enabled(item["id"]):
        return
    surplus = structure.get("surplusPlans", [])
    managed = {entry for entry in surplus
               if isinstance(entry, str) and plan_mapping.SLOT.fullmatch(entry)}
    if offer_id:
        config = plan_mapping.configuration()["offers"].get(offer_id)
        if config and config["app"] == item["id"]:
            managed.update(value for value in config["slots"].values() if value in surplus)
    if structure.get("expectedPlanCount", 0) > 1 or managed:
        target = f" offer {offer_id!r}" if offer_id else ""
        detail = ", ".join(sorted(managed)) or "multiple generated versions"
        raise ValueError(
            f"{item['id']!r}{target} manages more than one version plan ({detail}) "
            "without multiVersion: true in data/listing/app-special-cases.json. "
            "Enable it or reduce the offer to one version plan before updating."
        )


def managed_plan_os_families(trees, plans, template_os):
    """Collect OS families from the selected version plans and the template OS."""
    values = [str(template_os)] if template_os else []
    for plan in plans:
        ref = plan.get("id")
        values.append(str(plan.get("alias") or ""))
        for tree in trees:
            for row in tree.get("resources", []):
                if row.get("plan") != ref:
                    continue
                if kind(row) == "plan-listing":
                    values.append(str(row.get("name") or ""))
                elif kind(row) == "virtual-machine-plan-technical-configuration":
                    values.extend(str(sku.get("skuId") or "") for sku in row.get("skus", []))
    families = set()
    for value in values:
        families.update(os_catalog.families(value))
    return families


def require_plan_os_axis(item, trees, plans, template_os):
    """A multi-version application must not combine versions with OS variants."""
    if not draft.multi_version_enabled(item["id"]):
        return
    families = managed_plan_os_families(trees, plans, template_os)
    if len(families) > 1:
        raise ValueError(
            f"{item['id']!r} multi-version plans must use one OS; found "
            f"{', '.join(sorted(families))}. OS variants are only allowed for "
            "single-version applications."
        )


def render_plans(item, values, template_path=draft.TEMPLATE):
    versions = explicit_versions(values)
    # The display is the clean two-component version unless two distinct
    # releases would share it. In that case keep the full label for those
    # Plans; never reject the update because of a version collision.
    display_counts = {}
    for version in versions:
        display = display_version(version)
        display_counts[display] = display_counts.get(display, 0) + 1
    template, roots = draft.template_context(item, template_path=template_path)
    source = template["draftSetup"]["plan"]
    result = []
    for index, version in enumerate(versions):
        display = display_version(version)
        if display_counts[display] > 1:
            display = version
        context = copy.deepcopy(roots)
        context["versions"].update({"version": display, "choice": " " + display,
                                    "included": " " + display, "selection": "", "multi": False,
                                    "shortChoices": display})
        text = {field: format_template(source[field], context) for field in draft.PLAN_FIELDS}
        if len(text["summary"]) > draft.PLAN_FIELDS["summary"]["max"] and source.get("summaryFallback"):
            text["summary"] = format_template(source["summaryFallback"], context)
        draft.validate_plan_listing(text)
        draft.warn_copy_style(text.values())
        if not re.search(r"(?<![A-Za-z0-9])" + re.escape(display) + r"(?![A-Za-z0-9.])", text["name"]):
            raise ValueError("each plan name must contain its application display version")
        result.append({"id": plan_mapping.slot_id(index), "version": version,
                       "displayVersion": display, **text})
    # Partner Center expects plan copy to explain what differs between plans.
    # Version plans are otherwise identical, so the version must stay in the
    # rendered text instead of collapsing into duplicate review copy.
    for field in ("description", "summary"):
        rendered = [plan[field] for plan in result]
        if len(set(rendered)) != len(rendered):
            raise ValueError(f"plans with different versions require distinct {field} text")
    return result


def clean(row):
    return copy.deepcopy({k: v for k, v in row.items() if k not in {"validations", "resourceName"}})


def comparable(row):
    value = clean(row)
    # The API rotates signed asset URLs on each read. Compare asset identity,
    # not ephemeral query credentials; asset resources are never sent by update.
    if kind(row) == "listing-asset" and isinstance(value.get("url"), str):
        parsed = urllib.parse.urlsplit(value["url"])
        value["url"] = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
    return plans.normalize_numbers(value)


def snapshot(tree):
    rows = sorted((comparable(row) for row in tree["resources"]), key=lambda row: (row.get("id", ""), kind(row)))
    return digest(plans.normalize_numbers(rows))


def prepare(offer_id, item, values, token, timeout=60, context=None):
    tree = plans.get_target(offer_id, token, timeout, expected_trademark=item["trademark"])
    if context is not None:
        context.verified_identity = (offer_id, tree["root"], item["trademark"])
    structure = {}
    payload, mapping = build(tree, item, values, offer_id, plan_report=structure)
    metadata = {"platform": draft.PLATFORM, "offerId": offer_id, "app": item["id"],
                "productId": tree["root"], "payloadHash": digest(payload), "snapshotHash": snapshot(tree),
                "plans": mapping, "planStructure": structure, "imageCapabilitiesVerified": False, "published": False}
    return tree, payload, metadata


def build(tree, item, values, offer_id, *, plan_report=None):
    if not draft.OFFER_ID.fullmatch(offer_id) or tree.get("target") != {"targetType": "draft"}:
        raise ValueError("update requires an identified draft")
    product = setup.resource(tree, "product")
    if (product.get("id") != tree["root"] or product.get("identity") != {"externalId": offer_id}
            or product.get("type") != "azureVirtualMachine"):
        raise ValueError("draft identity differs")
    if any(row.get("product", tree["root"]) != tree["root"] for row in tree["resources"]):
        raise ValueError("draft contains resources belonging to another product")
    if any(kind(row) == "submission" and row.get("target", {}).get("targetType") != "draft"
           for row in tree["resources"]):
        raise ValueError("update only supports never-published drafts")
    versions = plan_versions(item, values)
    generated = render_plans(item, versions)
    template_os = draft.read_json(draft.TEMPLATE)["planConfiguration"]["operatingSystem"]["type"]
    listing = setup.resource(tree, "listing", kind="azureVM", languageId="en-us")
    authored = draft.build(item, offer_id, version_options=versions)["resources"][1]
    updated = clean(listing)
    updated.update({k: v for k, v in authored.items() if k not in {"$schema", "resourceName", "product"}})
    updated["$schema"] = draft.schema("listing")
    rows = [updated]
    assignments, structure = plan_mapping.match(tree, item["id"], generated, offer_id)
    require_plan_policy(item, structure, offer_id)
    require_plan_os_axis(item, [tree], [current for _, current in assignments], template_os)
    mapping = []
    for rendered, current in assignments:
        external_id = current["identity"]["externalId"]
        text = {field: rendered[field] for field in draft.PLAN_FIELDS}
        plan = clean(current)
        plan.pop("lifecycleState", None)
        plan.update({"$schema": draft.schema("plan"), "alias": text["name"]})
        try:
            plan_copy = clean(setup.resource(tree, "plan-listing", plan=current["id"], kind="azureVM-plan", languageId="en-us"))
        except ValueError:
            structure["updatedPlans"] = [entry for entry in structure["updatedPlans"] if entry["slot"] != rendered["id"]]
            structure["skippedPlans"].append({"slot": rendered["id"], "planId": external_id,
                                              "version": rendered["version"], "reason": "incomplete-plan-listing"})
            structure["structureAdjustmentRequired"] = True
            continue
        plan_copy.update({"$schema": draft.schema("plan-listing"), **text})
        rows.extend([plan, plan_copy])
        mapping.append({"id": external_id, "slot": rendered["id"], "version": rendered["version"],
                        "name": text["name"], "created": False})
    if plan_report is not None:
        plan_report.update(structure)
    return {"$schema": draft.schema("configure"), "resources": rows}, mapping


def validate(payload, tree, item, values, offer_id):
    expected, _ = build(tree, item, values, offer_id)
    if payload != expected:
        raise ValueError("draft update contains an unauthorized resource or field change")
    for row in payload["resources"]:
        if kind(row) == "listing":
            draft.validate_listing(row)
        elif kind(row) == "plan-listing":
            draft.validate_plan_listing(row)


def expectations(payload, tree):
    """Hash requested fields and untouched resources, without persisting private values."""
    refs = {row.get("resourceName"): row["identity"]["externalId"]
            for row in payload["resources"] if kind(row) == "plan"}
    changed = {row["id"] for row in payload["resources"] if "id" in row}
    rows = [row for row in tree["resources"] if row.get("id") not in changed and kind(row) != "submission"]
    rows += payload["resources"]
    result = []
    for row in rows:
        selector = {"resource": kind(row)}
        if "id" in row:
            selector["id"] = row["id"]
        else:
            selector["planExternalId"] = (row["identity"]["externalId"] if kind(row) == "plan"
                                           else refs[row["plan"]["resourceName"]])
        result.append({"selector": selector, "fieldHashes": {
            k: digest(v) for k, v in comparable(row).items()
            if k not in {"$schema", "id", "resourceName", "product", "plan"}}})
    return result


def post(payload, tree, item, values, offer_id, token, timeout=60, context=None):
    try:
        validate(payload, tree, item, values, offer_id)
        if context is not None and context.verified_identity == (offer_id, tree["root"], item["trademark"]):
            fresh = plans.refresh_target(offer_id, tree["root"], token, timeout, expected_trademark=item["trademark"])
        else:
            # Standalone callers still undergo full seller/offer verification.
            fresh = plans.get_target(offer_id, token, timeout, expected_trademark=item["trademark"])
        if snapshot(fresh) != snapshot(tree):
            raise ValueError("draft changed since preparation; no write performed")
        setup.validate_current_schemas(payload, timeout, documents=context.schemas if context is not None else None)
    except ValueError as error:
        raise PreflightError(str(error)) from None
    return draft._post_validated(payload, token, timeout)


def verify(receipt, token, timeout=60):
    status = plans.read_status(receipt["jobId"], token, timeout)
    if status.get("jobStatus") != "completed":
        return status
    tree = setup.get_tree(receipt["productId"], token, timeout)
    product = setup.resource(tree, "product")
    if product.get("identity") != {"externalId": receipt["offerId"]}:
        raise ValueError("update read-back identity differs")
    for expectation in receipt["verificationExpectations"]:
        selector = dict(expectation["selector"])
        resource_type = selector.pop("resource")
        if "planExternalId" in selector:
            plan = setup.resource(tree, "plan", identity={"externalId": selector.pop("planExternalId")})
            selector["id" if resource_type == "plan" else "plan"] = plan["id"]
            if resource_type == "plan-listing":
                selector.update({"kind": "azureVM-plan", "languageId": "en-us"})
        row = setup.resource(tree, resource_type, **selector)
        compared = comparable(row)
        for key, value_hash in expectation["fieldHashes"].items():
            if digest(compared.get(key)) != value_hash:
                raise ValueError(f"draft update read-back mismatch: {resource_type}.{key}")
    return {**status, "targetType": "draft", "resourceFieldsVerified": True,
            "jobValidationPassed": status.get("jobResult") == "succeeded", "published": False,
            "imageCapabilitiesVerified": False}
