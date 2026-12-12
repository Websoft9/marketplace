"""Reviewed VMLab offer updates; private backend values never leave memory."""

from __future__ import annotations

import copy
import html
import json
import re
import urllib.parse

from . import azure_draft as draft, azure_draft_plan as pricing, azure_draft_setup as setup
from . import azure_draft_update as updates, azure_market as azure, offer_resolve
from . import azure_leads, azure_plan_selection as selection
from .offer import ROOT, digest, is_os_label, read_json

MODES = ("Product information", "Asset")
MARKET_CATALOG = ROOT / "config" / "azure-markets.json"
OFFER_RESOURCES = {"product", "listing", "property", "price-and-availability-offer", "reseller", "listing-asset",
                   "commercial-marketplace-setup", "customer-leads"}
PLAN_RESOURCES = {"plan", "plan-listing", "price-and-availability-plan", "virtual-machine-plan-technical-configuration"}
DRAFT_PLAN_POLICY_VERSION = 1


def offer_id(code):
    prefix = azure.supplier(draft.PLATFORM)[0] + "."
    value = code[len(prefix):] if code.startswith(prefix) else code
    # Existing published IDs are not necessarily eight characters (wordpress).
    if not azure._SEGMENT.fullmatch(value) or "." in value:
        raise ValueError("invalid VMLab offer id or publisher code")
    return value


_BASE_LABELS = {"", "base", "none", "remove label"}


def label_value(item, label, multi_offers=None):
    """Validate one optional Azure title/alias label; OS variants are plan facts.

    ``None`` means Auto (no forced label). ``base``/empty/Remove label forces
    base title/alias. Other labels must be declared non-OS variants, so an
    Azure write can never claim a different image operating system through
    title wording.
    """
    if label is None:
        return None
    requested = str(label).strip()
    if requested.casefold() in _BASE_LABELS:
        return ""
    if any(is_os_label(part) for part in offer_resolve.offer_parts(requested)):
        raise ValueError("Azure VMLab labels support Auto, Remove label and declared non-OS labels; "
                         "operating-system labels such as Ubuntu or Debian are not supported")
    if offer_resolve.variant_key(requested) not in offer_resolve.declared_offers(multi_offers or []):
        raise ValueError(f"offer {requested!r} is not declared in multiOffers for {item['id']!r}")
    return offer_resolve.canonical_offer(requested, multi_offers or [])


def detected_label(title, multi_offers):
    """Non-OS label evidence from a public title only, never capability copy."""
    labels = [label for label in offer_resolve.declared_labels(multi_offers) if offer_resolve.contains(title, label)]
    if len(labels) > 1:
        raise ValueError("multiple offer labels detected in the published title: " + ", ".join(labels))
    return "; ".join(labels)


def publication_state(rows):
    """Select write scope only; past request outcomes never gate an overwrite.

    Live/preview offers use the filtered plan-selection policy, while pure
    drafts retain the existing explicitly mapped full-configuration policy.
    """
    targets = [row.get("target", {}).get("targetType") for row in rows]
    if any(target not in {"draft", "preview", "live"} for target in targets):
        raise ValueError("offer publication state is unknown")
    if "live" in targets or "preview" in targets:
        return "published"
    return "draft"


def target(code, token, timeout=60, *, include_plan_evidence=False):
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
    # Public/current lifecycle evidence also forbids plan writes, including when
    # the submission listing is empty. It is not a prior-request success gate.
    if prefix + external in public or product.get("lifecycleState") in {"generallyAvailable", "deprecated", "deleted"}:
        state = "published"
    if state == "published" and include_plan_evidence:
        environments = {row["target"]["targetType"] for row in submissions} - {"draft"}
        if prefix + external in public or product.get("lifecycleState") == "generallyAvailable":
            environments.add("live")
        evidence = {}
        for environment in sorted(environments):
            query = urllib.parse.urlencode({"targetType": environment, "$version": azure.API_VERSION})
            snapshot = azure._request_json(azure.API_BASE + "/resource-tree/" + tree["root"] + "?" + query,
                                           timeout=timeout, token=token, context="Read VMLab plan publication evidence")
            if (snapshot.get("root") != tree["root"] or snapshot.get("target") != {"targetType": environment}
                    or setup.resource(snapshot, "product").get("identity") != product["identity"]
                    or any(row.get("product", tree["root"]) != tree["root"] for row in snapshot.get("resources", []))):
                raise ValueError("plan publication evidence identity differs")
            evidence[environment] = snapshot
        tree = {**tree, selection.EVIDENCE_KEY: evidence}
    return tree, state, external, seller


def resolve(item, identities, token, code=None, label=None, multi_offers=None, timeout=60):
    requested = label_value(item, label, multi_offers)
    if code:
        return [offer_id(code)]
    products = azure.list_products(platform=draft.PLATFORM, timeout=timeout)
    matches = []
    for product in products:
        evidence = offer_resolve.identify_details(product.title, product.summary, identities)
        if evidence["status"] == "ambiguous" and item["id"] in evidence["candidates"]:
            raise ValueError("ambiguous public application match; provide an offer id")
        if evidence["appId"] == item["id"]:
            matches.append(product)
    if requested is not None:
        wanted = offer_resolve.variant_key(requested)
        matches = [product for product in matches
                   if offer_resolve.variant_key(detected_label(product.title, multi_offers)) == wanted]
        if not matches:
            raise ValueError(f"no published offer for {item['id']!r} matches label {requested or 'base'!r}")
        if len(matches) > 1:
            raise ValueError(f"label {requested or 'base'!r} matches {len(matches)} published offers; "
                             "provide an offer id")
    if not matches:
        raise ValueError("no published offer matches the application; draft offers require an explicit offer id")
    return sorted({offer_id(product.code) for product in matches})


def market_catalog():
    """Read the official Microsoft Marketplace geography snapshot."""
    document = read_json(MARKET_CATALOG)
    markets = document.get("markets") if isinstance(document, dict) else None
    if (not isinstance(document, dict) or document.get("schemaVersion") != 1
            or not isinstance(document.get("source"), str) or not document["source"].startswith("https://")
            or not isinstance(document.get("reviewedAt"), str)
            or not isinstance(markets, list) or not markets
            or any(not isinstance(code, str) or not re.fullmatch(r"[a-z]{2}", code) for code in markets)
            or len(markets) != len(set(markets))):
        raise ValueError("config/azure-markets.json requires a versioned official market catalog")
    return list(markets)


def validate_markets(settings):
    """Resolve the official catalog minus authored business exclusions."""
    settings = settings if isinstance(settings, dict) else {}
    excluded = settings.get("excludedMarkets")
    if (not isinstance(excluded, list)
            or any(not isinstance(code, str) or not re.fullmatch(r"[a-z]{2}", code) for code in excluded)
            or len(excluded) != len(set(excluded))):
        raise ValueError("data/listing/templates/azure-ami-vmlab.json.planConfiguration.excludedMarkets "
                         "requires unique lowercase two-letter codes")
    catalog = market_catalog()
    unknown = sorted(set(excluded) - set(catalog))
    if unknown:
        raise ValueError("data/listing/templates/azure-ami-vmlab.json.planConfiguration.excludedMarkets "
                         "contains codes outside the official market catalog: " + ", ".join(unknown))
    markets = [code for code in catalog if code not in set(excluded)]
    if "cn" in markets:
        raise ValueError("paid VM plans require cn to be excluded from the market catalog")
    if not markets:
        raise ValueError("market exclusions removed every supported market")
    return markets


def template_config(need_markets=False):
    """Read authored update configuration only; never copy another offer's values."""
    template = read_json(draft.TEMPLATE)
    location = "data/listing/templates/azure-ami-vmlab.json"
    if template.get("vendorId") != "vmlab":
        raise ValueError(f"{location}.vendorId must be vmlab")
    _, vendor = draft.select_vendor(read_json(draft.DATA / "vendor.json"), template["vendorId"])
    location = "data/listing/vendor.json vendors[id=vmlab].azureConfiguration"
    config = vendor.get("azureConfiguration")
    if not isinstance(config, dict):
        raise ValueError(f"{location} requires shared offer configuration")
    contacts = {}
    for field in ("supportContact", "engineeringContact"):
        value = copy.deepcopy(config.get(field))
        try:
            setup.validate_contact(value)
        except ValueError as error:
            raise ValueError(f"{location}.{field}: {error}") from None
        contacts[field] = value
    csp, url = pricing.contact_from_metadata()
    contacts.update({"cloudSolutionProviderContact": csp, "cloudSolutionProviderMarketingMaterials": url})
    audiences = config.get("previewAudiences")
    if (not isinstance(audiences, list) or len(audiences) != 1
            or not isinstance(audiences[0], dict)
            or set(audiences[0]) != {"type", "id", "label"}
            or audiences[0].get("type") != "subscription"
            or not draft.JOB_ID.fullmatch(str(audiences[0].get("id", "")))
            or not isinstance(audiences[0].get("label"), str) or not audiences[0]["label"].strip()):
        raise ValueError(f"{location}.previewAudiences requires exactly one labelled subscription")
    markets = None
    if need_markets:
        markets = validate_markets(template.get("planConfiguration"))
    return contacts, copy.deepcopy(audiences[0]), copy.deepcopy(markets)


def edit(tree, resource_type, **filters):
    row = updates.clean(setup.resource(tree, resource_type, **filters))
    row["$schema"] = draft.schema(resource_type)
    return row


def logos(tree, urls):
    if not isinstance(urls, dict) or set(urls) != set(setup.LOGO_TYPES):
        raise ValueError("logo sources must define exactly the three authorized slots")
    for url in urls.values():
        draft.validate_url(url)
    listing = setup.resource(tree, "listing", kind="azureVM", languageId="en-us")
    rows = []
    replaced = []
    for logo_type in setup.LOGO_TYPES:
        existing = [row for row in tree["resources"] if updates.kind(row) == "listing-asset"
                    and row.get("listing") == listing["id"] and row.get("type") == logo_type]
        # Partner Center keeps an existing asset's stored bytes when the
        # resource is updated. The portal replaces a logo by deleting the
        # slot and creating it again, so mirror that in the same job: the
        # new create ingests the current URL, the delete removes the old one.
        # Deleting every slot of this type also recovers from a partial run.
        replaced.extend({"$schema": row["$schema"], "id": row["id"],
                         "product": tree["root"], "listing": listing["id"], "kind": "azure",
                         "languageId": "en-us", "type": logo_type, "lifecycleState": "deleted"}
                        for row in existing)
        url = urls[logo_type]
        rows.append({"$schema": draft.schema("listing-asset"), "product": tree["root"],
                     "listing": listing["id"], "kind": "azure", "languageId": "en-us",
                     "type": logo_type, "url": url, "fileName": setup.logo_file_name(url),
                     "friendlyName": "VMLab Logo"})
    return rows, replaced


def build(tree, state, external, item, values, mode, contacts=None, audience=None, markets=None, leads_connection=None,
          *, plan_report=None, label=None):
    if mode not in MODES or state not in {"draft", "published"}:
        raise ValueError("unsupported update mode or publication state")
    template = read_json(draft.TEMPLATE)
    template_os = template["planConfiguration"]["operatingSystem"]["type"]
    if state == "published":
        values = selection.order_versions(updates.explicit_versions(values))
    versions = updates.plan_versions(item, values)
    generated = updates.render_plans(item, versions)
    # Creation renderer enforces eight-character NEW IDs; the external ID here
    # is immutable and can be a legacy published identifier instead.
    authored = draft.build(item, "render00",
                           version_options=versions, label=label or "")
    # Both Action modes synchronize offer configuration. Published offers use
    # copy-only existing-plan edits; never overwrite their price/image settings.
    if not contacts or not audience:
        raise ValueError("full offer update requires reviewed contact and audience configuration")
    listing = edit(tree, "listing", kind="azureVM", languageId="en-us")
    listing.update({key: value for key, value in authored["resources"][1].items()
                    if key not in {"$schema", "resourceName", "product"}})
    listing.update(copy.deepcopy(contacts))
    draft.validate_listing(listing)
    product = edit(tree, "product")
    product.pop("lifecycleState", None)
    product["alias"] = authored["resources"][0]["alias"]
    prop = edit(tree, "property", kind="azureVM")
    legal = setup.legal_configuration(template)
    legal["categories"], category_source = setup.categories_value(tree, template["draftSetup"])
    prop.update(legal)
    if plan_report is not None:
        plan_report["categorySource"] = category_source
    availability = edit(tree, "price-and-availability-offer")
    availability["previewAudiences"] = [copy.deepcopy(audience)]
    reseller = edit(tree, "reseller")
    reseller.update(template["resellConfiguration"])
    commercial = edit(tree, "commercial-marketplace-setup")
    commercial.pop("callToAction", None)
    commercial.pop("accessUrl", None)
    commercial.update(setup.commercial_configuration(template))
    leads = azure_leads.resource(tree, leads_connection)
    rows = [listing, product, prop, availability, reseller, commercial, leads]
    structure = {}
    if state == "draft":
        assignments, structure = updates.plan_mapping.match(tree, item["id"], generated, external)
        updates.require_plan_policy(item, structure, external)
        updates.require_plan_os_axis(item, [tree], [current for _, current in assignments], template_os)
        if structure["existingPlanCount"] == 0:
            # Keep source-order slot identities so the next ordinary draft update
            # targets the same IDs; only the creation/review order descends.
            structure.update(createdPlans=[], automaticCreation=True,
                             versionOrder=selection.order_versions([row["version"] for row in generated]))
            rendered_by_slot = {row["id"]: row for row in generated}
            orphaned = any(updates.kind(row) in PLAN_RESOURCES for row in tree["resources"])
            for entry in sorted(structure["missingPlans"],
                                key=lambda row: selection.version_order_key(row["version"]), reverse=True):
                if orphaned:
                    structure["skippedPlans"].append({**entry, "reason": "orphaned-plan-resources"})
                elif not updates.plan_mapping.SLOT.fullmatch(entry["planId"]):
                    structure["skippedPlans"].append({**entry, "reason": "new-plan-requires-stable-label"})
                elif len(structure["createdPlans"]) >= 100:
                    structure["skippedPlans"].append({**entry, "reason": "new-plan-capacity"})
                else:
                    rows.extend(new_plan(tree["root"], rendered_by_slot[entry["slot"]], entry["planId"], template, markets))
                    structure["createdPlans"].append({**entry, "imageRequired": True})
            structure["missingPlans"] = []
            structure["structureAdjustmentRequired"] = bool(structure["skippedPlans"])
        settings = template["planConfiguration"]
        for rendered, current in assignments:
            text = {key: rendered[key] for key in draft.PLAN_FIELDS}
            external_id = current["identity"]["externalId"]
            try:
                plan = updates.clean(current)
                plan.pop("lifecycleState", None)
                ref = plan["id"]
                plan.update({"$schema": draft.schema("plan"), "alias": text["name"], "azureRegions": ["azureGlobal"]})
                listing = edit(tree, "plan-listing", plan=ref, kind="azureVM-plan", languageId="en-us")
                price = edit(tree, "price-and-availability-plan", plan=ref)
                technical = edit(tree, "virtual-machine-plan-technical-configuration", plan=ref)
                if technical.get("vmImageVersions") and technical.get("skus") != [
                        {"imageType": settings["imageType"], "skuId": external_id, "securityType": settings["securityType"]}]:
                    raise ValueError("existing image SKU differs from template; image migration is not authorized")
                if "cn" in price.get("markets", []):
                    raise ValueError("paid VM plan includes China; market review required")
            except ValueError:
                structure["updatedPlans"] = [entry for entry in structure["updatedPlans"] if entry["slot"] != rendered["id"]]
                structure["skippedPlans"].append({"slot": rendered["id"], "planId": external_id,
                                                  "version": rendered["version"],
                                                  "reason": "incomplete-or-incompatible-plan-resources"})
                structure["structureAdjustmentRequired"] = True
                continue
            listing.update(text)
            price.update({key: copy.deepcopy(settings[key]) for key in ("pricing", "trial", "softwareReservation")})
            technical.update({key: copy.deepcopy(settings[key]) for key in
                              ("operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties")})
            technical.setdefault("vmImageVersions", [])
            technical["skus"] = [{"imageType": settings["imageType"], "skuId": external_id,
                                   "securityType": settings["securityType"]}]
            rows.extend([plan, listing, price, technical])
        if plan_report is not None:
            plan_report.update(structure)
    else:
        assignments, additions, structure = selection.select(tree, item, generated)
        updates.require_plan_policy(item, structure, external)
        updates.require_plan_os_axis(
            item, [tree, *tree.get(selection.EVIDENCE_KEY, {}).values()],
            [current for _, current in assignments], template_os,
        )
        for rendered, current in assignments:
            plan = updates.clean(current)
            for key in ("lifecycleState", "created"):
                plan.pop(key, None)
            plan.update({"$schema": draft.schema("plan"), "alias": rendered["name"]})
            listing = edit(tree, "plan-listing", plan=current["id"], kind="azureVM-plan", languageId="en-us")
            listing.update({key: rendered[key] for key in draft.PLAN_FIELDS})
            rows.extend([plan, listing])
        for rendered, external_id in additions:
            rows.extend(new_plan(tree["root"], rendered, external_id, template, markets))
        if plan_report is not None:
            plan_report.update(structure)
    urls = setup.logo_urls(template["draftSetup"])
    if urls != setup.LOGO_URLS:
        raise ValueError("template logo sources require review before update")
    logo_rows, logo_deletes = logos(tree, urls)
    rows.extend(logo_rows)
    validate_scope(logo_deletes + rows, state, structure)
    return {"$schema": draft.schema("configure"), "resources": logo_deletes + rows}, generated


def new_plan(product, rendered, external_id, template, markets):
    """Initialize an image-free public plan; never borrow another plan's image."""
    settings = template["planConfiguration"]
    ref = {"resourceName": external_id}
    common = {"product": product, "plan": ref}
    markets = validate_markets(settings) if markets is None else markets
    if not markets or "cn" in markets:
        raise ValueError("new paid VM plans require reviewed non-China markets")
    return [
        {"$schema": draft.schema("plan"), "resourceName": external_id, "product": product,
         "identity": {"externalId": external_id}, "alias": rendered["name"], "azureRegions": ["azureGlobal"]},
        {"$schema": draft.schema("plan-listing"), **common, "kind": "azureVM-plan", "languageId": "en-us",
         **{key: rendered[key] for key in draft.PLAN_FIELDS}},
        {"$schema": draft.schema("price-and-availability-plan"), **common, "audience": "public",
         "visibility": "visible", "privateAudiences": [], "markets": copy.deepcopy(markets),
         **{key: copy.deepcopy(settings[key]) for key in ("pricing", "trial", "softwareReservation")}},
        {"$schema": draft.schema("virtual-machine-plan-technical-configuration"), **common,
         **{key: copy.deepcopy(settings[key]) for key in ("operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties")},
         "skus": [{"imageType": settings["imageType"], "skuId": external_id, "securityType": settings["securityType"]}],
         "vmImageVersions": []},
    ]


def validate_scope(rows, state, plan_structure=None):
    if state not in {"draft", "published"}:
        raise ValueError("unsupported publication state")
    structure = plan_structure or {}
    selected = {entry["planId"] for entry in structure.get("updatedPlans", [])}
    additions = {entry["planId"] for entry in structure.get("createdPlans", [])}
    allowed = OFFER_RESOURCES | PLAN_RESOURCES if state == "draft" or structure.get("planWritesAllowed") else OFFER_RESOURCES
    plans = {row.get("id", row.get("resourceName")): row.get("identity", {}).get("externalId")
             for row in rows if updates.kind(row) == "plan"}
    for row in rows:
        kind = updates.kind(row)
        ref = row.get("plan")
        if isinstance(ref, dict):
            ref = ref.get("resourceName")
        external = row.get("identity", {}).get("externalId") if kind == "plan" else plans.get(ref)
        new = external in additions
        logo_delete = (kind == "listing-asset" and row.get("lifecycleState") == "deleted"
                       and isinstance(row.get("id"), str) and isinstance(row.get("product"), str))
        if (kind not in allowed or ("lifecycleState" in row and not logo_delete)
                or ("plan" in row and kind not in PLAN_RESOURCES)
                or (kind in PLAN_RESOURCES and not new and (
                    not isinstance(row.get("id"), str) or "resourceName" in row or isinstance(row.get("plan"), dict)))
                or (state == "published" and kind in PLAN_RESOURCES and (
                    external not in selected | additions or (not new and kind not in {"plan", "plan-listing"})))
                or (new and ("id" in row or (kind == "plan" and row.get("resourceName") != external)
                             or (kind != "plan" and row.get("plan") != {"resourceName": external})))):
            raise ValueError("offer update contains a forbidden resource or lifecycle write")
        if logo_delete:
            owned = "listing-asset/" + row["product"].split("/", 1)[1]
            if not row["id"].startswith(owned + "/"):
                raise ValueError("logo replacement targets another product")
        if updates.kind(row) == "virtual-machine-plan-technical-configuration":
            ref = row.get("plan")
            if isinstance(ref, dict):
                ref = ref.get("resourceName")
            external = plans.get(ref)
            if not external or not any(sku.get("skuId") == external for sku in row.get("skus", [])):
                raise ValueError("technical SKU must match its plan external ID")


PUBLIC_FIELDS = {
    "product": {"alias"},
    "listing": set(draft.LISTING_FIELDS) | {"generalLinks", "privacyPolicyLink", "globalSupportWebsite"},
    "plan": {"alias", "azureRegions"}, "plan-listing": set(draft.PLAN_FIELDS),
    "property": {"termsConditions", "categories"},
    "commercial-marketplace-setup": {"sellThroughMicrosoft", "requestPrivateOfferEnabled"},
    "customer-leads": {"leadDestination"},
    "price-and-availability-plan": {"pricing", "trial", "softwareReservation", "markets", "visibility", "audience"},
    "virtual-machine-plan-technical-configuration": {"operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties", "skus"},
    "reseller": {"resellerChannelState"}, "listing-asset": {"type", "url", "fileName", "friendlyName"},
}


def changes(payload, tree):
    result = []
    originals = {row.get("id"): row for row in tree["resources"] if row.get("id")}
    for row in payload["resources"]:
        kind = updates.kind(row)
        if row.get("lifecycleState") == "deleted":
            continue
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
        if kind == "customer-leads":
            for key, value in old.items():
                if key.endswith("LeadConfiguration") and key not in row:
                    fields[key] = {"beforeHash": digest(value), "afterHash": digest(None), "private": True, "removed": True}
        result.append({"resource": kind, "id": row.get("id", row.get("resourceName", "new")), "fields": fields})
    return result


def source_hash(item, values, mode, identities, label=None):
    document = {"item": item, "versions": values, "mode": mode, "identities": identities,
                "template": read_json(draft.TEMPLATE), "vendor": read_json(draft.DATA / "vendor.json"),
                "specialCases": read_json(draft.SPECIAL_CASES), "catalogFallbacks": read_json(draft.CATALOG_FALLBACKS),
                "marketCatalog": read_json(MARKET_CATALOG),
                 "planMappings": updates.plan_mapping.configuration(),
                 "draftPlanPolicy": DRAFT_PLAN_POLICY_VERSION,
                "planSelectionPolicy": selection.POLICY_VERSION, "osCatalog": selection.os_catalog.CATALOG}
    # Keep pre-label Auto approvals valid; an explicit base or variant label is
    # authored input and must be re-reviewed.
    if label is not None:
        document["label"] = label
    return digest(document)


def overwrite_hash(payload, state=None):
    """Bind authored values, not old draft values, IDs or preserved fields.

    Plan values are bound to their explicitly mapped external IDs. Unmatched
    surplus resources are not authored and never affect the overwrite projection.
    """
    template = read_json(draft.TEMPLATE)
    fields = {
        "product": {"alias"},
        "listing": set(draft.LISTING_FIELDS) | {"generalLinks", "privacyPolicyLink", "globalSupportWebsite",
                    "supportContact", "engineeringContact", "cloudSolutionProviderContact",
                    "cloudSolutionProviderMarketingMaterials"},
        # Existing categories are preserved by policy, not re-authored per review.
        "property": set(setup.legal_configuration(template)) - {"categories"},
        "price-and-availability-offer": {"previewAudiences"},
        "reseller": set(template["resellConfiguration"]),
        "commercial-marketplace-setup": set(setup.commercial_configuration(template)) | {"callToAction", "accessUrl"},
        "customer-leads": {"leadDestination", "tableLeadConfiguration"},
        "listing-asset": {"type", "url", "fileName", "friendlyName"},
        "plan": {"alias", "azureRegions"},
        "plan-listing": set(draft.PLAN_FIELDS),
        "price-and-availability-plan": {"pricing", "trial", "softwareReservation"},
        "virtual-machine-plan-technical-configuration": {
            "operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties", "skus"},
    }
    values = set()
    plans = {row.get("id", row.get("resourceName")): row["identity"]["externalId"]
             for row in payload["resources"] if updates.kind(row) == "plan"}
    for row in payload["resources"]:
        kind = updates.kind(row)
        if row.get("lifecycleState") == "deleted":
            continue
        authored = {key: row.get(key) for key in fields[kind]}
        if state == "published" and kind == "plan" and "id" in row:
            authored.pop("azureRegions")  # Existing plan regions are preserved, not re-authored.
        if kind == "price-and-availability-plan" and "id" not in row:
            authored.update({key: row.get(key) for key in ("audience", "visibility", "markets", "privateAudiences")})
        if kind == "virtual-machine-plan-technical-configuration" and "id" not in row:
            authored["vmImageVersions"] = row.get("vmImageVersions")
        if kind == "plan":
            authored["planIdentity"] = row["identity"]["externalId"]
        elif "plan" in row:
            ref = row["plan"]
            authored["planIdentity"] = plans[ref["resourceName"] if isinstance(ref, dict) else ref]
        values.add(digest({"resource": kind, "fields": authored}))
    return digest(sorted(values))


def prepare_offer(tree, state, external, item, values, mode, timeout=60, schemas=None,
                  leads_connection=None, lead_metadata=None, *, label=None):
    config, audience, markets = template_config(need_markets=False)
    if leads_connection is None:
        leads_connection, lead_metadata = azure_leads.connection(timeout)
    structure = {}
    payload, recommended = build(tree, state, external, item, values, mode, config, audience, markets, leads_connection,
                                  plan_report=structure, label=label)
    category_source = structure.pop("categorySource", None)
    documents = schemas if schemas is not None else {}
    if "updatedPlans" in structure:
        for action in ("updatedPlans", "createdPlans"):
            for entry in list(structure.get(action, [])):
                plan = setup.resource(payload, "plan", identity={"externalId": entry["planId"]})
                ref = plan.get("id", {"resourceName": plan.get("resourceName")})
                group = [row for row in payload["resources"] if row is plan or row.get("plan") == ref]
                try:
                    setup.validate_current_schemas({"$schema": draft.schema("configure"), "resources": group}, timeout,
                                                    documents=documents)
                except ValueError:
                    payload["resources"] = [row for row in payload["resources"] if row not in group]
                    structure[action].remove(entry)
                    structure["skippedPlans"].append({**entry, "reason": "plan-schema-validation-failed"})
                    structure["structureAdjustmentRequired"] = True
    validate_scope(payload["resources"], state, structure)
    setup.validate_current_schemas(payload, timeout, documents=documents)
    metadata = {"offerId": external, "productId": tree["root"], "publicationState": state,
                "snapshotHash": updates.snapshot(tree), "payloadHash": digest(payload),
                "overwriteHash": overwrite_hash(payload, state), "changes": changes(payload, tree),
                "recommendedPlans": recommended if state == "published" and not structure.get("planWritesAllowed") else [],
                "planStructure": structure,
                "planSelectionHash": selection.assignment_hash(structure)
                if state == "published" or structure.get("automaticCreation") else None,
                "categorySource": category_source,
                "customerLeads": lead_metadata}
    return metadata, payload


def validate_overwrite(reviewed, current):
    """Approval permits draft drift, but never a different product/scope/content."""
    for key in ("offerId", "productId", "publicationState", "overwriteHash", "planSelectionHash"):
        if reviewed.get(key) != current.get(key):
            raise ValueError("offer identity, write scope or approved overwrite content changed; re-run plan and review")


def prepare(item, values, identities, mode, token, code=None, timeout=60, *, label=None, multi_offers=None):
    targets = []
    payloads = []
    schemas = {}
    leads_connection = None
    lead_metadata = None
    variant = label_value(item, label, multi_offers)
    for external in resolve(item, identities, token, code, variant, multi_offers, timeout):
        tree, state, external, _ = target(external, token, timeout, include_plan_evidence=True)
        if not code and state != "published":
            raise ValueError("draft offers require an explicit offer id")
        if leads_connection is None:
            leads_connection, lead_metadata = azure_leads.connection(timeout)
        metadata, payload = prepare_offer(tree, state, external, item, values, mode, timeout, schemas,
                                          leads_connection, lead_metadata, label=variant)
        targets.append(metadata)
        payloads.append(payload)
    plan = {"schemaVersion": 2, "platform": draft.PLATFORM, "app": item["id"], "updateType": mode,
            "sourceHash": source_hash(item, values, mode, identities, variant), "explicitCode": code,
            "label": variant, "targets": targets, "publicationRequested": False}
    plan["planHash"] = digest(plan)
    return plan, payloads


def validate_plan(plan, approved_hash, item, values, identities, mode):
    unhashed = {key: value for key, value in plan.items() if key != "planHash"}
    if (plan.get("platform") != draft.PLATFORM or plan.get("schemaVersion") != 2
            or not plan.get("targets") or plan.get("app") != item["id"] or plan.get("updateType") != mode
            or plan.get("planHash") != digest(unhashed) or plan["planHash"] != approved_hash
            or plan.get("sourceHash") != source_hash(item, values, mode, identities, plan.get("label"))):
        raise ValueError("reviewed plan identity, approval hash or source snapshot differs; "
                          "re-run plan and review the new plan hash")


def verification_expectations(payload, tree):
    """Hash edited and preserved configuration; handle new logos and plan refs."""
    changed = {row["id"] for row in payload["resources"] if "id" in row}
    rows = [row for row in tree["resources"] if row.get("id") not in changed
            and updates.kind(row) not in {"submission", "price-and-availability-update-private-audiences"}]
    rows += [row for row in payload["resources"] if row.get("lifecycleState") != "deleted"]
    refs = {row.get("resourceName"): row["identity"]["externalId"] for row in payload["resources"]
            if updates.kind(row) == "plan"}
    expectations = []
    for row in rows:
        kind = updates.kind(row)
        selector = {"resource": kind}
        if row.get("id"):
            selector["id"] = row["id"]
        elif kind == "listing-asset":
            selector.update({"listing": row["listing"], "type": row["type"]})
        elif kind == "plan":
            selector["identity"] = row["identity"]
        elif isinstance(row.get("plan"), dict):
            selector["planExternalId"] = refs[row["plan"]["resourceName"]]
            selector.update({key: row[key] for key in ("kind", "languageId") if key in row})
        else:
            selector.update({key: row[key] for key in ("kind", "languageId") if key in row})
        fields = {key: digest(value) for key, value in updates.comparable(row).items()
                  if key not in {"$schema", "id", "resourceName", "product", "plan"}
                  and not (kind == "customer-leads" and key == "tableLeadConfiguration")
                  and not (kind == "listing-asset" and key in {"url", "friendlyName"})}
        expectation = {"selector": selector, "fieldHashes": fields}
        if kind == "customer-leads" and "tableLeadConfiguration" in row:
            expectation["leadConnectionHash"] = digest(row["tableLeadConfiguration"].get("storageAccountConnectionString"))
        if row not in payload["resources"]:
            expectation["preservedHash"] = digest(updates.comparable(row))
        expectations.append(expectation)
    return expectations


def verify_record(record, token, timeout=60):
    """One bounded status/read-back check; terminal failure is not publication."""
    external = offer_id(record.get("offerId", ""))
    if not azure._PRODUCT_ID.fullmatch(str(record.get("productId", ""))):
        raise ValueError("invalid update receipt product identity")
    if not record.get("jobId"):
        raise ValueError("request outcome unknown; inspect this receipt and reconcile its job ID in Partner Center")
    status = pricing.read_status(record["jobId"], token, timeout)
    result = {**record, **status, "resourceFieldsVerified": False,
              "jobValidationPassed": status.get("jobStatus") == "completed" and status.get("jobResult") == "succeeded"}
    if status.get("jobStatus") != "completed" or status.get("jobResult") not in {"succeeded", "failed"}:
        return result
    tree = setup.get_tree(record["productId"], token, timeout)
    if setup.resource(tree, "product").get("identity") != {"externalId": external}:
        raise ValueError("update read-back product identity differs")
    mismatches = []
    masked_secrets = []
    for expectation in record.get("verificationExpectations", []):
        selector = dict(expectation["selector"])
        kind = selector.pop("resource")
        try:
            if "planExternalId" in selector:
                plan = setup.resource(tree, "plan", identity={"externalId": selector.pop("planExternalId")})
                selector["plan"] = plan["id"]
            row = setup.resource(tree, kind, **selector)
            compared = updates.comparable(row)
            if expectation.get("preservedHash") and digest(compared) != expectation["preservedHash"]:
                mismatches.append(kind + ".preserved-resource")
            for key, expected in expectation["fieldHashes"].items():
                value = compared.get(key, [] if key == "customAmendments" else "" if key in {
                    "termsOfUse", "termsOfUseUrl", "standardContractAmendment"} else None)
                if digest(value) != expected:
                    mismatches.append(f"{kind}.{key}")
            if expectation.get("leadConnectionHash"):
                configuration = compared.get("tableLeadConfiguration")
                connection = configuration.get("storageAccountConnectionString") if isinstance(configuration, dict) else None
                if any(key.endswith("LeadConfiguration") and key != "tableLeadConfiguration" for key in compared):
                    mismatches.append("customer-leads.other-destination-configuration")
                if connection == azure_leads.MASK:
                    masked_secrets.append("customer-leads.tableLeadConfiguration.storageAccountConnectionString")
                elif digest(connection) != expectation["leadConnectionHash"]:
                    mismatches.append("customer-leads.connection")
        except ValueError:
            mismatches.append(kind)
    result.update({"resourceFieldsVerified": bool(record.get("verificationExpectations")) and not mismatches and not masked_secrets,
                   "nonSecretFieldsVerified": bool(record.get("verificationExpectations")) and not mismatches,
                   "maskedSecretFields": masked_secrets,
                   "fieldMismatches": sorted(set(mismatches)), "targetType": "draft", "publicationRequested": False})
    result["offerFieldsVerified"] = any(
        entry["selector"]["resource"] in OFFER_RESOURCES for entry in record.get("verificationExpectations", [])) and not any(
        mismatch.split(".", 1)[0] in OFFER_RESOURCES for mismatch in mismatches)
    result["planFieldsVerified"] = any(
        entry["selector"]["resource"] in PLAN_RESOURCES for entry in record.get("verificationExpectations", [])) and not any(
        mismatch.split(".", 1)[0] in PLAN_RESOURCES for mismatch in mismatches)
    edited_technical = [expectation for expectation in record.get("verificationExpectations", [])
                        if expectation["selector"]["resource"] == "virtual-machine-plan-technical-configuration"
                        and not expectation.get("preservedHash")]
    image_upload_deferred = bool(edited_technical) and all(
        expectation["fieldHashes"].get("vmImageVersions") == digest([]) for expectation in edited_technical)
    result["draftSavedImageRequired"] = bool(
        status.get("jobResult") == "failed" and status.get("onlyImagePrerequisitesFailed")
        and image_upload_deferred and result["nonSecretFieldsVerified"])
    if result["draftSavedImageRequired"]:
        result["publicationReady"] = False
        result["warning"] = "Draft fields were saved and verified; a valid VM image is still required before publication."
    return result


def markdown(plan):
    label = plan.get("label")
    label_text = "Auto" if label is None else ("Remove label" if label == "" else str(label))
    lines = ["## Azure VMLab Offer Update", "", f"Update type: {plan['updateType']}",
              f"Label: {html.escape(label_text)}",
              "", "Saves Partner Center draft configuration only; no publication or VM image upload.",
              "Each execution independently overwrites template-owned fields; old receipts and unpublished draft copy do not block updates.",
             f"Plan hash: `{plan['planHash']}`", ""]
    if label is not None:
        lines += ["Label changes the public offer title and offer alias only; plan names and other copy are not labeled.", ""]
    for target_row in plan["targets"]:
        lines += [f"### {target_row['offerId']} ({target_row['publicationState']})", ""]
        if target_row["publicationState"] == "draft":
            lines += ["Full offer refresh and exact mapped existing-plan updates; zero-plan offers initialize reviewed image-free plans. No plan deletion.",
                      "Contacts, CSP, preview audience, commercial setup, pricing, technical settings and logos are refreshed. Existing VM images are preserved.",
                      "Existing logo slots are replaced (delete + create) so Partner Center ingests the current source image.", ""]
        else:
            lines += ["Full offer template refresh in both update modes: alias, English listing, contacts, CSP, terms, preview audience, commercial setup, customer leads, reseller and logos.",
                       "Existing logo slots are replaced (delete + create) so Partner Center ingests the current source image.",
                       "Preview audiences are replaced with the single reviewed VMLab subscription; contract amendments are cleared.",
                       "Public plan selection excludes LTS names, retired plans and OS-bearing SKU IDs; version matches precede Draft-first/newest selection.",
                       "Selected existing plans receive alias and English copy only; pricing, technical settings and images are preserved. Missing plans are initialized as image-free drafts; no publication or deletion.", ""]
        structure = target_row.get("planStructure", {})
        if structure.get("selectionWarning"):
            lines += [f"**{structure['selectionWarning']}** No plan will be created or updated.", ""]
        if "expectedPlanCount" in structure:
            lines += ["#### Plan mapping / structure", "",
                       f"Selected versions: {structure['expectedPlanCount']}; existing plans: {structure['existingPlanCount']}.", ""]
            if structure.get("versionOrder"):
                order = " → ".join(f"`{html.escape(version)}`" for version in structure["versionOrder"])
                lines += [f"Target versions (high → low): {order}.", ""]
            for entry in structure["updatedPlans"]:
                lines += [f"- Update `{entry['slot']}` → `{entry['planId']}` with version `{entry['version']}`."]
                if entry.get("reason"):
                    lines += [f"  Selection: `{entry['reason']}`, status `{entry['status']}`. "
                              "Existing image preserved; image application version is NOT verified."]
                    lines += ["  Previous name: " + html.escape(entry["previousName"]) + "."]
            for entry in structure.get("createdPlans", []):
                lines += [f"- Create draft `{entry['planId']}` for version `{entry['version']}`; VM image required before publication."]
            for entry in structure.get("excludedPlans", []):
                lines += [f"- Excluded `{entry['planId']}`: `{entry['reason']}`; preserved, not deprecated or deleted."]
            for candidate in structure.get("candidates", []):
                lines += [f"- Candidate `{candidate['planId']}`: `{candidate['status']}`, "
                          f"created `{candidate['created'] or 'unavailable'}` (source: `{candidate['createdSource']}`)."]
            for entry in structure["missingPlans"]:
                lines += [f"- Missing `{entry['slot']}` → `{entry['planId']}`; not created."]
            for key, label in (("surplusPlans", "Surplus"), ("unmappedPlans", "Unmapped")):
                for plan_id in structure[key]:
                    lines += [f"- {label} plan `{plan_id}`: preserved, not updated or deleted."]
            for entry in structure["skippedPlans"]:
                lines += [f"- Skip `{entry['slot']}` → `{entry['planId']}`: `{entry['reason']}`."]
            if structure["structureAdjustmentRequired"]:
                lines += ["", "**Some plan actions need manual review. Valid offer/plan actions still proceed; ambiguous actions are not submitted.**"]
            if structure["noExplicitVersions"]:
                lines += ["No explicit release selected; all plans remain untouched."]
            lines += [""]
        if target_row.get("categorySource") == "preserved":
            lines += ["Marketplace categories: the existing selection is preserved; template categories are used only when none are selected.", ""]
        elif target_row.get("categorySource") == "template":
            lines += ["Marketplace categories: no existing selection; the reviewed template categories will be applied.", ""]
        if target_row.get("customerLeads"):
            info = target_row["customerLeads"]
            lines += [f"Customer leads: Azure Table, account `{info['storageAccountName']}`, runtime `{info.get('storageKeyName', 'key1')}`. "
                      "Connection string/key are never included in artifacts; hashes bind approval.", ""]
            if info.get("storageAccountPropertiesVerified") is False:
                lines += ["Storage account properties were not readable with the current role; key1 was read from the exact "
                          "resource ID. Table endpoint/shared-key support remains unverified; add Reader for full preflight.", ""]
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
