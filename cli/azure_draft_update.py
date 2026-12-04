"""Refresh draft copy and version plans without publishing or deleting resources."""

from __future__ import annotations

import copy
import re
import urllib.parse
from dataclasses import dataclass, field

from . import azure_draft as draft, azure_draft_plan as plans, azure_draft_setup as setup
from .offer import digest, display_version, format_template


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


def version_plan_id(version):
    # Include a hash to avoid collisions such as 1.2 versus 1-2 and long releases.
    slug = re.sub(r"[^a-z0-9]+", "-", version.casefold()).strip("-")
    return f"v-{slug[:35]}-{digest(version)[:8]}"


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
    for version in versions:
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
        result.append({"id": version_plan_id(version), "version": version,
                       "displayVersion": display, **text})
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
    payload, mapping = build(tree, item, values, offer_id)
    metadata = {"platform": draft.PLATFORM, "offerId": offer_id, "app": item["id"],
                "productId": tree["root"], "payloadHash": digest(payload), "snapshotHash": snapshot(tree),
                "plans": mapping, "imageCapabilitiesVerified": False, "published": False}
    return tree, payload, metadata


def build(tree, item, values, offer_id):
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
    if any(kind(row) == "virtual-machine-plan-technical-configuration" and row.get("vmImageVersions")
           for row in tree["resources"]):
        raise ValueError("version-plan update does not support drafts with uploaded images")
    generated = render_plans(item, values)
    listing = setup.resource(tree, "listing", kind="azureVM", languageId="en-us")
    authored = draft.build(item, offer_id, version_options=explicit_versions(values))["resources"][1]
    updated = clean(listing)
    updated.update({k: v for k, v in authored.items() if k not in {"$schema", "resourceName", "product"}})
    updated["$schema"] = draft.schema("listing")
    rows = [updated]
    existing = {row["identity"]["externalId"]: row for row in tree["resources"] if kind(row) == "plan"}
    if len(existing) != sum(kind(row) == "plan" for row in tree["resources"]):
        raise ValueError("duplicate plan identities")
    baseline = existing.get("standard")
    baseline_version = None
    if baseline and generated:
        old_copy = setup.resource(tree, "plan-listing", plan=baseline["id"], kind="azureVM-plan", languageId="en-us")
        old_name = old_copy.get("name", "")
        legacy = {f"{item['trademark']} Self-Hosted", f"{item['trademark']} on Azure"}
        if old_name in legacy:
            baseline_version = generated[0]["version"]
        else:
            # A previously versioned standard plan stays pinned when new releases arrive.
            title_trademark = draft.template_context(item)[1]["branding"]["titleTrademark"]
            for rendered in generated:
                # Match the display label, while still accepting a previously
                # saved patch release such as 0.92.3 for the 0.92 Plan.
                if re.match(re.escape(title_trademark) + r"\s+[vV]?"
                            + re.escape(rendered["displayVersion"]) + r"(?:[.\s]|$)", old_name):
                    baseline_version = rendered["version"]
                    break
    mapping = []
    for index, rendered in enumerate(generated):
        external_id = rendered["id"]
        current = existing.get(external_id)
        # Retain the pre-existing standard plan ID; never delete/recreate a plan.
        if rendered["version"] == baseline_version and current is None:
            current, external_id = baseline, "standard"
        text = {field: rendered[field] for field in draft.PLAN_FIELDS}
        if current:
            if current.get("lifecycleState"):
                raise ValueError("cannot update a plan with a lifecycle state")
            plan = clean(current)
            plan.update({"$schema": draft.schema("plan"), "alias": text["name"]})
            plan_copy = clean(setup.resource(tree, "plan-listing", plan=current["id"], kind="azureVM-plan", languageId="en-us"))
            plan_copy.update({"$schema": draft.schema("plan-listing"), **text})
            rows.extend([plan, plan_copy])
        else:
            ref = "versionPlan" + str(index)
            rows.extend([
                {"$schema": draft.schema("plan"), "resourceName": ref, "product": tree["root"],
                 "identity": {"externalId": external_id}, "alias": text["name"], "azureRegions": ["azureGlobal"]},
                {"$schema": draft.schema("plan-listing"), "resourceName": ref + "Listing", "product": tree["root"],
                 "plan": {"resourceName": ref}, "kind": "azureVM-plan", "languageId": "en-us", **text},
            ])
            if baseline:
                # New plans inherit the offer's existing settings, not another offer's.
                for resource_type, suffix in (("price-and-availability-plan", "Pricing"),
                                              ("virtual-machine-plan-technical-configuration", "Technical")):
                    clone = clean(setup.resource(tree, resource_type, plan=baseline["id"]))
                    clone.pop("id", None)
                    clone.update({"$schema": draft.schema(resource_type), "resourceName": ref + suffix,
                                  "plan": {"resourceName": ref}})
                    rows.append(clone)
        mapping.append({"id": external_id, "version": rendered["version"], "name": text["name"], "created": current is None})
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
