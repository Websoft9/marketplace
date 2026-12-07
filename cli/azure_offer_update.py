"""Reviewed VMLab offer updates; private backend values never leave memory."""

from __future__ import annotations

import copy
import html
import json
import re

from . import azure_draft as draft, azure_draft_plan as pricing, azure_draft_setup as setup
from . import azure_draft_update as updates, azure_market as azure, offer_resolve
from . import azure_leads
from .offer import ROOT, digest, read_json

MODES = ("Product information", "Asset")
MARKET_CATALOG = ROOT / "config" / "azure-markets.json"
OFFER_RESOURCES = {"product", "listing", "property", "price-and-availability-offer", "reseller", "listing-asset",
                   "commercial-marketplace-setup", "customer-leads"}
PLAN_RESOURCES = {"plan", "plan-listing", "price-and-availability-plan", "virtual-machine-plan-technical-configuration"}


def offer_id(code):
    prefix = azure.supplier(draft.PLATFORM)[0] + "."
    value = code[len(prefix):] if code.startswith(prefix) else code
    # Existing published IDs are not necessarily eight characters (wordpress).
    if not azure._SEGMENT.fullmatch(value) or "." in value:
        raise ValueError("invalid VMLab offer id or publisher code")
    return value


def publication_state(rows):
    """Select write scope only; past request outcomes never gate an overwrite.

    Any live/preview evidence selects the conservative non-plan scope, even if
    that attempt failed or is pending. Only draft-only offers can write plans.
    """
    targets = [row.get("target", {}).get("targetType") for row in rows]
    if any(target not in {"draft", "preview", "live"} for target in targets):
        raise ValueError("offer publication state is unknown")
    if "live" in targets or "preview" in targets:
        return "published"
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
    # Public/current lifecycle evidence also forbids plan writes, including when
    # the submission listing is empty. It is not a prior-request success gate.
    if prefix + external in public or product.get("lifecycleState") in {"generallyAvailable", "deprecated", "deleted"}:
        state = "published"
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


def logos(tree, url):
    setup.validate_asset_url(url)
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


def build(tree, state, external, item, values, mode, contacts=None, audience=None, markets=None, leads_connection=None,
          *, plan_report=None, logo_url=None):
    if mode not in MODES or state not in {"draft", "published"}:
        raise ValueError("unsupported update mode or publication state")
    template = read_json(draft.TEMPLATE)
    generated = updates.render_plans(item, values)
    # Creation renderer enforces eight-character NEW IDs; the external ID here
    # is immutable and can be a legacy published identifier instead.
    authored = draft.build(item, "render00",
                           version_options=updates.explicit_versions(values))
    # Both Action modes synchronize the complete offer configuration. Publication
    # state controls only whether plan resources may be refreshed below.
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
    if state == "draft":
        assignments, structure = updates.plan_mapping.match(tree, item["id"], generated, external)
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
    if template["draftSetup"]["logoUrl"] != setup.LOGO_URL:
        raise ValueError("template logo source requires review before update")
    rows.extend(logos(tree, logo_url or template["draftSetup"]["logoUrl"]))
    validate_scope(rows, state)
    return {"$schema": draft.schema("configure"), "resources": rows}, generated


def validate_scope(rows, state):
    if state not in {"draft", "published"}:
        raise ValueError("unsupported publication state")
    allowed = OFFER_RESOURCES | PLAN_RESOURCES if state == "draft" else OFFER_RESOURCES
    plans = {row.get("id", row.get("resourceName")): row.get("identity", {}).get("externalId")
             for row in rows if updates.kind(row) == "plan"}
    for row in rows:
        if (updates.kind(row) not in allowed or "lifecycleState" in row
                or (state == "published" and "plan" in row)
                or (updates.kind(row) in PLAN_RESOURCES and (
                    not isinstance(row.get("id"), str) or "resourceName" in row or isinstance(row.get("plan"), dict)))):
            raise ValueError("offer update contains a forbidden resource or lifecycle write")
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


def source_hash(item, values, mode, identities):
    return digest({"item": item, "versions": values, "mode": mode, "identities": identities,
                    "template": read_json(draft.TEMPLATE), "vendor": read_json(draft.DATA / "vendor.json"),
                    "specialCases": read_json(draft.SPECIAL_CASES), "catalogFallbacks": read_json(draft.CATALOG_FALLBACKS),
                   "marketCatalog": read_json(MARKET_CATALOG),
                   "planMappings": updates.plan_mapping.configuration()})


def overwrite_hash(payload):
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
        authored = {key: row.get(key) for key in fields[kind]}
        if kind == "plan":
            authored["planIdentity"] = row["identity"]["externalId"]
        elif "plan" in row:
            ref = row["plan"]
            authored["planIdentity"] = plans[ref["resourceName"] if isinstance(ref, dict) else ref]
        values.add(digest({"resource": kind, "fields": authored}))
    return digest(sorted(values))


def prepare_offer(tree, state, external, item, values, mode, timeout=60, schemas=None,
                  leads_connection=None, lead_metadata=None):
    config, audience, markets = template_config(need_markets=False)
    logo_metadata = setup.fetch_logo(timeout)
    if leads_connection is None:
        leads_connection, lead_metadata = azure_leads.connection(timeout)
    structure = {}
    payload, recommended = build(tree, state, external, item, values, mode, config, audience, markets, leads_connection,
                                  plan_report=structure, logo_url=logo_metadata.get("logoSourceUrl"))
    category_source = structure.pop("categorySource", None)
    documents = schemas if schemas is not None else {}
    if state == "draft":
        for entry in list(structure["updatedPlans"]):
            plan = setup.resource(payload, "plan", identity={"externalId": entry["planId"]})
            group = [row for row in payload["resources"] if row.get("id") == plan["id"] or row.get("plan") == plan["id"]]
            try:
                setup.validate_current_schemas({"$schema": draft.schema("configure"), "resources": group}, timeout,
                                                documents=documents)
            except ValueError:
                payload["resources"] = [row for row in payload["resources"] if row not in group]
                structure["updatedPlans"].remove(entry)
                structure["skippedPlans"].append({**entry, "reason": "plan-schema-validation-failed"})
                structure["structureAdjustmentRequired"] = True
    validate_scope(payload["resources"], state)
    setup.validate_current_schemas(payload, timeout, documents=documents)
    metadata = {"offerId": external, "productId": tree["root"], "publicationState": state,
                "snapshotHash": updates.snapshot(tree), "payloadHash": digest(payload),
                "overwriteHash": overwrite_hash(payload), "changes": changes(payload, tree),
                "recommendedPlans": recommended if state == "published" else [],
                "planStructure": structure if state == "draft" else {"planWritesAllowed": False},
                "categorySource": category_source,
                **logo_metadata, "customerLeads": lead_metadata}
    return metadata, payload


def validate_overwrite(reviewed, current):
    """Approval permits draft drift, but never a different product/scope/content."""
    for key in ("offerId", "productId", "publicationState", "overwriteHash", "logoSourceSha256"):
        if reviewed.get(key) != current.get(key):
            raise ValueError("offer identity, write scope or approved overwrite content changed; re-run plan and review")


def prepare(item, values, identities, mode, token, code=None, timeout=60):
    targets = []
    payloads = []
    schemas = {}
    leads_connection = None
    lead_metadata = None
    for external in resolve(item, identities, token, code, timeout):
        tree, state, external, _ = target(external, token, timeout)
        if not code and state != "published":
            raise ValueError("draft offers require an explicit offer id")
        if leads_connection is None:
            leads_connection, lead_metadata = azure_leads.connection(timeout)
        metadata, payload = prepare_offer(tree, state, external, item, values, mode, timeout, schemas,
                                          leads_connection, lead_metadata)
        targets.append(metadata)
        payloads.append(payload)
    plan = {"schemaVersion": 2, "platform": draft.PLATFORM, "app": item["id"], "updateType": mode,
            "sourceHash": source_hash(item, values, mode, identities), "explicitCode": code,
            "targets": targets, "publicationRequested": False}
    plan["planHash"] = digest(plan)
    return plan, payloads


def validate_plan(plan, approved_hash, item, values, identities, mode):
    unhashed = {key: value for key, value in plan.items() if key != "planHash"}
    if (plan.get("platform") != draft.PLATFORM or plan.get("schemaVersion") != 2
            or not plan.get("targets") or plan.get("app") != item["id"] or plan.get("updateType") != mode
            or plan.get("planHash") != digest(unhashed) or plan["planHash"] != approved_hash
            or plan.get("sourceHash") != source_hash(item, values, mode, identities)):
        raise ValueError("reviewed plan identity, approval hash or source snapshot differs; "
                          "re-run plan and review the new plan hash")


def verification_expectations(payload, tree):
    """Hash edited and preserved configuration; handle new logos and plan refs."""
    changed = {row["id"] for row in payload["resources"] if "id" in row}
    rows = [row for row in tree["resources"] if row.get("id") not in changed
            and updates.kind(row) not in {"submission", "price-and-availability-update-private-audiences"}]
    rows += payload["resources"]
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
        else:
            selector.update({key: row[key] for key in ("kind", "languageId") if key in row})
        fields = {key: digest(value) for key, value in updates.comparable(row).items()
                  if key not in {"$schema", "id", "resourceName", "product", "plan"}
                  and not (kind == "customer-leads" and key == "tableLeadConfiguration")
                  and not (kind == "listing-asset" and key in {"url", "friendlyName"})}
        expectation = {"selector": selector, "fieldHashes": fields,
                       "verifyLogo": kind == "listing-asset" and row in payload["resources"]}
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
        if "planExternalId" in selector:
            plan = setup.resource(tree, "plan", identity={"externalId": selector.pop("planExternalId")})
            selector["plan"] = plan["id"]
        row = None
        try:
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
            if expectation.get("verifyLogo") and record.get("logoSourceSha256"):
                setup.verify_uploaded_logo(row, record["logoSourceSha256"], timeout)
        except setup.LogoReadError:
            raise
        except ValueError:
            label = kind if row is None or kind != "listing-asset" else f"{kind}.{row.get('type', 'asset')}"
            mismatches.append(label)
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
    lines = ["## Azure VMLab Offer Update", "", f"Update type: {plan['updateType']}",
              "", "Saves Partner Center draft configuration only; no publication or VM image upload.",
              "Each execution independently overwrites template-owned fields; old receipts and unpublished draft copy do not block updates.",
             f"Plan hash: `{plan['planHash']}`", ""]
    for target_row in plan["targets"]:
        lines += [f"### {target_row['offerId']} ({target_row['publicationState']})", ""]
        if target_row["publicationState"] == "draft":
            lines += ["Full offer refresh and exact mapped existing-plan updates only; no automatic plan creation or deletion.",
                      "Contacts, CSP, preview audience, commercial setup, pricing, technical settings and logos are refreshed. Existing VM images are preserved.", ""]
        else:
            lines += ["Full offer template refresh in both update modes: alias, English listing, contacts, CSP, terms, preview audience, commercial setup, customer leads, reseller and logos.",
                      "Preview audiences are replaced with the single reviewed VMLab subscription; contract amendments are cleared.",
                      "No plan will be created or updated (including pricing and technical configuration).", ""]
        structure = target_row.get("planStructure", {})
        if "expectedPlanCount" in structure:
            lines += ["#### Plan mapping / structure", "",
                      f"Selected versions: {structure['expectedPlanCount']}; existing plans: {structure['existingPlanCount']}.", ""]
            for entry in structure["updatedPlans"]:
                lines += [f"- Update `{entry['slot']}` → `{entry['planId']}` with version `{entry['version']}`."]
            for entry in structure["missingPlans"]:
                lines += [f"- Missing `{entry['slot']}` → `{entry['planId']}`; not created."]
            for key, label in (("surplusPlans", "Surplus"), ("unmappedPlans", "Unmapped")):
                for plan_id in structure[key]:
                    lines += [f"- {label} plan `{plan_id}`: preserved, not updated or deleted."]
            for entry in structure["skippedPlans"]:
                lines += [f"- Skip `{entry['slot']}` → `{entry['planId']}`: `{entry['reason']}`."]
            if structure["structureAdjustmentRequired"]:
                lines += ["", "**Plan structure needs manual review. Offer-level updates still proceed; no structural change is submitted.**"]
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
