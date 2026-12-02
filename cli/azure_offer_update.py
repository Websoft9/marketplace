"""Reviewed VMLab offer updates; private backend values never leave memory."""

from __future__ import annotations

import copy
import html
import json
import os
import re

from . import azure_draft as draft, azure_draft_plan as pricing, azure_draft_setup as setup
from . import azure_draft_update as updates, azure_market as azure, offer_resolve
from .offer import digest, read_json

MODES = ("Product information", "Asset")


def offer_id(code):
    prefix = azure.supplier(draft.PLATFORM)[0] + "."
    value = code[len(prefix):] if code.startswith(prefix) else code
    # Existing published IDs are not necessarily eight characters (wordpress).
    if not azure._SEGMENT.fullmatch(value) or "." in value:
        raise ValueError("invalid VMLab offer id or publisher code")
    return value


def publication_state(rows):
    targets = [row.get("target", {}).get("targetType") for row in rows]
    if any(target not in {"draft", "preview", "live"} for target in targets):
        raise ValueError("offer publication state is unknown")
    live = [row for row in rows if row.get("target", {}).get("targetType") == "live"]
    if live:
        if any(row.get("status") != "completed" or row.get("result") != "succeeded" for row in live):
            raise ValueError("live submission state is not confirmed")
        return "published"
    if "preview" in targets:
        raise ValueError("preview-only offers are not supported; inspect Partner Center")
    if not rows:
        raise ValueError("offer submission evidence is missing")
    return "draft"


def target(code, token, timeout=60):
    external = offer_id(code)
    prefix = azure.supplier(draft.PLATFORM)[0] + "."
    seller = azure._seller_products(token, timeout, None, draft.PLATFORM)
    if prefix + external not in seller:
        raise ValueError("requested VMLab VM offer does not exist; updates never create offers")
    public = azure._public_codes(timeout, None, draft.PLATFORM)
    anchors = sorted(public & seller.keys())
    if not anchors or azure._live_product(anchors[0], seller[anchors[0]], token, timeout,
                                         draft.PLATFORM, None) is None:
        raise ValueError("VMLab account ownership could not be verified")
    tree = setup.get_tree(seller[prefix + external]["id"], token, timeout)
    product = setup.resource(tree, "product")
    if (product.get("id") != tree["root"] or product.get("identity") != {"externalId": external}
            or product.get("type") != azure.PRODUCT_TYPE
            or any(row.get("product", tree["root"]) != tree["root"] for row in tree["resources"])):
        raise ValueError("offer resource ownership or identity differs")
    for row in tree["resources"]:
        if "id" in row and updates.kind(row) != "product":
            owned = updates.kind(row) + "/" + tree["root"].split("/", 1)[1]
            if not isinstance(row["id"], str) or not (row["id"] == owned or row["id"].startswith(owned + "/")):
                raise ValueError("offer resource durable ID belongs to another product")
    submissions = azure._pages(azure.API_BASE + "/submission/" + tree["root"].split("/", 1)[1],
                               {"$version": azure.API_VERSION}, "value", "@nextLink",
                               timeout=timeout, token=token, context="Check offer publication state")
    state = publication_state(submissions)
    return tree, state, external, seller


def resolve(item, identities, token, code=None, timeout=60):
    if code:
        return [offer_id(code)]
    products = azure.list_products(platform=draft.PLATFORM, timeout=timeout)
    matches = []
    for product in products:
        evidence = offer_resolve.identify_details(product.title, product.summary, identities)
        if evidence["status"] == "ambiguous" and item["id"] in evidence["candidates"]:
            raise ValueError("ambiguous public application match; provide an offer id")
        if evidence["appId"] == item["id"]:
            matches.append(offer_id(product.code))
    if not matches:
        raise ValueError("no published offer matches the application; draft offers require an explicit offer id")
    return sorted(set(matches))


def reference_config(seller, token, timeout=60, need_markets=False):
    prefix = azure.supplier(draft.PLATFORM)[0] + "."
    trees = []
    for external in setup.REFERENCES:
        if prefix + external not in seller:
            raise ValueError("required VMLab configuration reference is missing")
        trees.append(setup.get_tree(seller[prefix + external]["id"], token, timeout))
    contacts, audience = setup.reference_details(trees)
    if any(os.environ.get("AZURE_VMLAB_CSP_" + suffix) for suffix in
           ("NAME", "EMAIL", "PHONE", "MARKETING_URL")):
        csp, url = pricing.contact_from_environment()
    else:
        listings = [setup.resource(tree, "listing", kind="azureVM", languageId="en-us") for tree in trees]
        csp_values = [row.get("cloudSolutionProviderContact") for row in listings]
        urls = [row.get("cloudSolutionProviderMarketingMaterials") for row in listings]
        if any(value != csp_values[0] for value in csp_values) or any(url != urls[0] for url in urls):
            raise ValueError("reference CSP configuration differs; provide explicit AZURE_VMLAB_CSP_* inputs")
        csp, url = copy.deepcopy(csp_values[0]), urls[0]
        if isinstance(csp, dict) and isinstance(csp.get("phone"), str):
            if not re.fullmatch(r"[0-9 +().-]+", csp["phone"]):
                raise ValueError("reference CSP phone requires explicit input")
            csp["phone"] = re.sub(r"[+().-]", "", csp["phone"]).strip()
        setup.validate_contact(csp)
        draft.validate_url(url)
    # Markets are not authored in the template. For a draft with no plans,
    # require unanimous public reference markets rather than inventing a list.
    markets = []
    if not need_markets:
        return {**contacts, "cloudSolutionProviderContact": csp,
                "cloudSolutionProviderMarketingMaterials": url}, audience, None
    for tree in trees:
        prices = [row for row in tree["resources"] if updates.kind(row) == "price-and-availability-plan"
                  and row.get("audience") == "public" and row.get("markets")]
        if not prices or any(row["markets"] != prices[0]["markets"] for row in prices):
            raise ValueError("reference plan markets are missing or differ; explicit market review required")
        markets.append(prices[0]["markets"])
    if any(value != markets[0] for value in markets):
        raise ValueError("reference plan markets differ; explicit market review required")
    return {**contacts, "cloudSolutionProviderContact": csp,
            "cloudSolutionProviderMarketingMaterials": url}, audience, markets[0]


def edit(tree, resource_type, **filters):
    row = updates.clean(setup.resource(tree, resource_type, **filters))
    row["$schema"] = draft.schema(resource_type)
    return row


def logos(tree, url):
    draft.validate_url(url)
    listing = setup.resource(tree, "listing", kind="azureVM", languageId="en-us")
    rows = []
    for logo_type in setup.LOGO_TYPES:
        existing = [row for row in tree["resources"] if updates.kind(row) == "listing-asset"
                    and row.get("listing") == listing["id"] and row.get("type") == logo_type]
        if len(existing) > 1:
            raise ValueError("duplicate English logo slot")
        row = {"$schema": draft.schema("listing-asset"), "product": tree["root"],
               "listing": listing["id"], "kind": "azure", "languageId": "en-us",
               "type": logo_type, "url": url, "fileName": "vmlab-logo.png", "friendlyName": "VMLab Logo"}
        if existing:
            row["id"] = existing[0]["id"]
        rows.append(row)
    return rows


def build(tree, state, external, item, values, mode, contacts=None, audience=None, markets=None):
    if mode not in MODES or state not in {"draft", "published"}:
        raise ValueError("unsupported update mode or publication state")
    template = read_json(draft.TEMPLATE)
    generated = updates.render_plans(item, values)
    # Creation renderer enforces eight-character NEW IDs; the external ID here
    # is immutable and can be a legacy published identifier instead.
    authored = draft.build(item, "render00", version_options=values)
    rows = []
    if state == "draft" or mode == "Product information":
        listing = edit(tree, "listing", kind="azureVM", languageId="en-us")
        listing.update({key: value for key, value in authored["resources"][1].items()
                        if key not in {"$schema", "resourceName", "product"}})
        if state == "draft":
            if not contacts or not audience:
                raise ValueError("full draft update requires reviewed contact and audience configuration")
            listing.update(copy.deepcopy(contacts))
        draft.validate_listing(listing)
        rows.append(listing)
    if state == "draft":
        product = edit(tree, "product")
        product.pop("lifecycleState", None)
        product["alias"] = authored["resources"][0]["alias"]
        prop = edit(tree, "property", kind="azureVM")
        prop.update({"termsConditions": template["draftSetup"]["termsConditions"],
                     "termsOfUseUrl": "", "termsOfUse": "", "standardContractAmendment": "",
                     "customAmendments": [], "categories": template["draftSetup"]["categories"]})
        availability = edit(tree, "price-and-availability-offer")
        availability["previewAudiences"] = [copy.deepcopy(audience)]
        reseller = edit(tree, "reseller")
        reseller.update(template["resellConfiguration"])
        rows.extend([product, prop, availability, reseller])
        existing = sorted((row for row in tree["resources"] if updates.kind(row) == "plan"),
                          key=lambda row: (row["identity"]["externalId"] != "standard", row["identity"]["externalId"]))
        ids = [row["identity"]["externalId"] for row in existing]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate plan identities")
        settings = template["planConfiguration"]
        # Rewrite every existing overview using CURRENT releases, never parse or
        # pin an old draft version. Surplus plans use the first current release.
        for index in range(max(len(existing), len(generated))):
            rendered = generated[index] if index < len(generated) else generated[0]
            text = {key: rendered[key] for key in draft.PLAN_FIELDS}
            if index < len(existing):
                plan = updates.clean(existing[index])
                if plan.get("lifecycleState"):
                    raise ValueError("draft plan lifecycle state requires manual review")
                ref = plan["id"]
                plan.update({"$schema": draft.schema("plan"), "alias": text["name"], "azureRegions": ["azureGlobal"]})
                listing = edit(tree, "plan-listing", plan=ref, kind="azureVM-plan", languageId="en-us")
                price = edit(tree, "price-and-availability-plan", plan=ref)
                technical = edit(tree, "virtual-machine-plan-technical-configuration", plan=ref)
                if technical.get("vmImageVersions") and technical.get("skus") != [
                        {"imageType": settings["imageType"], "skuId": "standard", "securityType": settings["securityType"]}]:
                    raise ValueError("existing image SKU differs from template; image migration is not authorized")
            else:
                external_id = "standard" if not existing and index == 0 else rendered["id"]
                if external_id in ids:
                    raise ValueError("new version plan id collides with an existing plan")
                ids.append(external_id)
                name = "updatePlan" + str(index)
                ref = {"resourceName": name}
                plan = {"$schema": draft.schema("plan"), "resourceName": name,
                        "product": tree["root"], "identity": {"externalId": external_id},
                        "alias": text["name"], "azureRegions": ["azureGlobal"]}
                listing = {"$schema": draft.schema("plan-listing"), "product": tree["root"],
                           "plan": ref, "kind": "azureVM-plan", "languageId": "en-us"}
                baseline = (setup.resource(tree, "price-and-availability-plan", plan=existing[0]["id"])
                            if existing else {"markets": markets})
                if not baseline.get("markets"):
                    raise ValueError("new plan markets require confirmed configuration")
                price = {"$schema": draft.schema("price-and-availability-plan"), "product": tree["root"],
                         "plan": ref, "visibility": "visible", "markets": copy.deepcopy(baseline["markets"]),
                         "audience": "public", "privateAudiences": []}
                technical = {"$schema": draft.schema("virtual-machine-plan-technical-configuration"),
                             "product": tree["root"], "plan": ref, "vmImageVersions": []}
            listing.update(text)
            price.update({key: copy.deepcopy(settings[key]) for key in ("pricing", "trial", "softwareReservation")})
            if "cn" in price.get("markets", []):
                raise ValueError("paid VM plan includes China; market review required")
            technical.update({key: copy.deepcopy(settings[key]) for key in
                              ("operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties")})
            technical["skus"] = [{"imageType": settings["imageType"], "skuId": "standard",
                                   "securityType": settings["securityType"]}]
            rows.extend([plan, listing, price, technical])
    if state == "draft" or mode == "Asset":
        if template["draftSetup"]["logoUrl"] != setup.LOGO_URL:
            raise ValueError("template logo source requires review before update")
        rows.extend(logos(tree, template["draftSetup"]["logoUrl"]))
    validate_scope(rows, state)
    return {"$schema": draft.schema("configure"), "resources": rows}, generated


def validate_scope(rows, state):
    allowed = {"product", "listing", "property", "price-and-availability-offer", "reseller", "plan",
               "plan-listing", "price-and-availability-plan", "virtual-machine-plan-technical-configuration", "listing-asset"}
    if state == "published":
        allowed = {"listing", "listing-asset"}
    for row in rows:
        if updates.kind(row) not in allowed or "lifecycleState" in row:
            raise ValueError("offer update contains a forbidden resource or lifecycle write")


PUBLIC_FIELDS = {
    "product": {"alias"},
    "listing": set(draft.LISTING_FIELDS) | {"generalLinks", "privacyPolicyLink", "globalSupportWebsite"},
    "plan": {"alias", "azureRegions"}, "plan-listing": set(draft.PLAN_FIELDS),
    "property": {"termsConditions", "termsOfUseUrl", "termsOfUse", "standardContractAmendment", "categories"},
    "price-and-availability-plan": {"pricing", "trial", "softwareReservation", "markets", "visibility", "audience"},
    "virtual-machine-plan-technical-configuration": {"operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties", "skus"},
    "reseller": {"resellerChannelState"}, "listing-asset": {"type", "url", "fileName", "friendlyName"},
}


def changes(payload, tree):
    result = []
    originals = {row.get("id"): row for row in tree["resources"] if row.get("id")}
    for row in payload["resources"]:
        kind = updates.kind(row)
        old = originals.get(row.get("id"), {})
        fields = {}
        for key, value in row.items():
            if key in {"$schema", "id", "resourceName", "product", "plan", "identity", "kind", "languageId"}:
                continue
            if key in PUBLIC_FIELDS.get(kind, set()):
                before = updates.comparable(old).get(key) if old else None
                fields[key] = {"before": before, "after": value}
            else:
                fields[key] = {"beforeHash": digest(old.get(key)), "afterHash": digest(value), "private": True}
        result.append({"resource": kind, "id": row.get("id", row.get("resourceName", "new")), "fields": fields})
    return result


def source_hash(item, values, mode, identities):
    return digest({"item": item, "versions": values, "mode": mode, "identities": identities,
                   "template": read_json(draft.TEMPLATE), "vendor": read_json(draft.DATA / "vendor.json"),
                   "specialCases": read_json(draft.SPECIAL_CASES)})


def prepare(item, values, identities, mode, token, code=None, timeout=60):
    targets = []
    payloads = []
    schemas = {}
    for external in resolve(item, identities, token, code, timeout):
        tree, state, external, seller = target(external, token, timeout)
        if not code and state != "published":
            raise ValueError("draft offers require an explicit offer id")
        config, audience, markets = (reference_config(seller, token, timeout,
                                                    need_markets=not any(updates.kind(row) == "plan" for row in tree["resources"]))
                                     if state == "draft" else (None, None, None))
        payload, recommended = build(tree, state, external, item, values, mode, config, audience, markets)
        # Closed deterministic rendering plus current schemas; no lifecycle,
        # submission, audience sync, VM image upload or published plan writes.
        if state == "published" and any(updates.kind(row) not in {"listing", "listing-asset"}
                                         for row in payload["resources"]):
            raise ValueError("published offer updates must never write plans")
        setup.validate_current_schemas(payload, timeout, documents=schemas)
        logo_metadata = setup.fetch_logo(timeout) if state == "draft" or mode == "Asset" else {}
        targets.append({"offerId": external, "productId": tree["root"], "publicationState": state,
                        "snapshotHash": updates.snapshot(tree), "payloadHash": digest(payload),
                        "changes": changes(payload, tree), "recommendedPlans": recommended if state == "published" else [],
                        **logo_metadata})
        payloads.append(payload)
    plan = {"schemaVersion": 1, "platform": draft.PLATFORM, "app": item["id"], "updateType": mode,
            "sourceHash": source_hash(item, values, mode, identities), "explicitCode": code,
            "targets": targets, "publicationRequested": False}
    plan["planHash"] = digest(plan)
    return plan, payloads


def validate_plan(plan, approved_hash, item, values, identities, mode):
    unhashed = {key: value for key, value in plan.items() if key != "planHash"}
    if (plan.get("platform") != draft.PLATFORM or plan.get("schemaVersion") != 1
            or not plan.get("targets") or plan.get("app") != item["id"] or plan.get("updateType") != mode
            or plan.get("planHash") != digest(unhashed) or plan["planHash"] != approved_hash
            or plan.get("sourceHash") != source_hash(item, values, mode, identities)):
        raise ValueError("reviewed plan identity, approval hash or source snapshot differs")


def markdown(plan):
    lines = ["## Azure VMLab Offer Update", "", f"Update type: {plan['updateType']}",
             "", "Saves Partner Center draft configuration only; no publication or VM image upload.",
             f"Plan hash: `{plan['planHash']}`", ""]
    for target_row in plan["targets"]:
        lines += [f"### {target_row['offerId']} ({target_row['publicationState']})", ""]
        if target_row["publicationState"] == "draft":
            lines += ["Full template refresh, including all existing plan overviews; old draft versions do not pin copy.",
                      "Contacts, CSP, preview audience, pricing, technical settings and logos are refreshed. Existing VM images are preserved.", ""]
        else:
            lines += ["No plan will be created or updated (including pricing and technical configuration).", ""]
        for change in target_row["changes"]:
            lines += [f"#### {change['resource']} — {change['id']}", ""]
            for field, diff in change["fields"].items():
                if diff.get("private"):
                    lines += [f"- `{field}`: private values redacted; field hashes recorded."]
                else:
                    before = html.escape(json.dumps(diff['before'], ensure_ascii=False))
                    after = html.escape(json.dumps(diff['after'], ensure_ascii=False))
                    lines += [f"**{field}**", f"<pre>Before: {before}\nAfter: {after}</pre>", ""]
        if target_row["recommendedPlans"]:
            lines += ["#### Suggested plan copy (manual reference only; NOT submitted)", ""]
            for plan_copy in target_row["recommendedPlans"]:
                for field in draft.PLAN_FIELDS:
                    lines += [f"**{field}**", f"<pre>{html.escape(plan_copy[field])}</pre>", ""]
    return "\n".join(lines) + "\n"
