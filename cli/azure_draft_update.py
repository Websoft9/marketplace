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


def explicit_versions(values):
    """Keep exact versions: display-version rounding must not merge distinct plans."""
    result = []
    for raw in values:
        version = str(raw).strip()
        if not version or version.casefold() == "latest" or not draft.is_community_version(version):
            continue
        if not re.fullmatch(r"[0-9][A-Za-z0-9._+-]{0,99}", version):
            raise ValueError("application version is not a supported explicit release")
        if version not in result:
            result.append(version)
    if not result:
        raise ValueError("version plans require at least one explicit non-commercial release")
    return result


def version_plan_id(version):
    # Include a hash to avoid collisions such as 1.2 versus 1-2 and long releases.
    slug = re.sub(r"[^a-z0-9]+", "-", version.casefold()).strip("-")
    return f"v-{slug[:35]}-{digest(version)[:8]}"


def render_plans(item, values, template_path=draft.TEMPLATE):
    versions = explicit_versions(values)
    # Plan copy shows the same two-component display version as the offer copy.
    # Two releases that collapse to one label would produce indistinguishable
    # Plans, so refuse that request instead of merging or duplicating them.
    displays = {}
    for version in versions:
        display = display_version(version)
        if display in displays:
            raise ValueError(
                f"versions {displays[display]} and {version} share display version {display}; "
                "keep one release per displayed version before creating plans")
        displays[display] = version
    template, roots = draft.template_context(item, template_path=template_path)
    source = template["draftSetup"]["plan"]
    result = []
    for version in versions:
        display = display_version(version)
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
    if baseline:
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
                if re.match(re.escape(title_trademark) + r"\s+"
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
