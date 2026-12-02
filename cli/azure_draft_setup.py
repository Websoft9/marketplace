"""Scoped draft setup with private reference data held only in memory."""

from __future__ import annotations

import copy
import hashlib
import re
import struct
import urllib.parse
import urllib.request

from . import azure_draft as draft, azure_market as azure
from .offer import digest, read_json
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

REFERENCES = ("wordpress", "mattermost", "mongodb")
LOGO_URL = "https://libs.websoft9.com/marketplace/azure/vmlab-logo.png"
LOGO_TYPES = ("azureLogoLarge", "azureLogoMedium", "azureLogoSmall")


def get_tree(product_id, token, timeout=60):
    if not azure._PRODUCT_ID.fullmatch(product_id):
        raise ValueError("invalid VM product id")
    tree = azure._request_json(azure.API_BASE + "/resource-tree/" + product_id + "?" +
                               urllib.parse.urlencode({"targetType": "draft", "$version": azure.API_VERSION}),
                               timeout=timeout, token=token, context="Read VMLab draft")
    if tree.get("root") != product_id or tree.get("target") != {"targetType": "draft"}:
        raise ValueError("resource tree is not the requested draft")
    return tree


def resource(tree, resource_type, **filters):
    rows = [r for r in tree.get("resources", []) if r.get("$schema", "").split("/")[-2] == resource_type
            and all(r.get(k) == v for k, v in filters.items())]
    if len(rows) != 1:
        raise ValueError(f"expected exactly one {resource_type} resource")
    return rows[0]


def reference_details(trees):
    """Only use unanimous contacts and one unanimous, explicitly VMLab-labelled subscription."""
    contacts = {}
    for field in ("supportContact", "engineeringContact"):
        values = [resource(tree, "listing", kind="azureVM", languageId="en-us").get(field) for tree in trees]
        if not values or any(value != values[0] for value in values):
            raise ValueError(f"reference {field} differs; explicit user selection required")
        value = copy.deepcopy(values[0])
        if isinstance(value, dict) and isinstance(value.get("phone"), str):
            # Existing offers can retain legacy formatting rejected by the current UI.
            # Remove formatting only; never invent or change country-code/phone digits.
            if not re.fullmatch(r"[0-9 +().-]+", value["phone"]):
                raise ValueError("reference phone has unsupported characters; user input required")
            value["phone"] = re.sub(r"[+().-]", "", value["phone"]).strip()
        validate_contact(value)
        contacts[field] = value
    audiences = []
    for tree in trees:
        rows = resource(tree, "price-and-availability-offer").get("previewAudiences", []) or []
        candidates = [row for row in rows if row.get("type") == "subscription"
                      and "vmlab" in row.get("label", "").lower()]
        if len(candidates) != 1 or not draft.JOB_ID.fullmatch(str(candidates[0].get("id", ""))):
            raise ValueError("reference has no unique VMLab-labelled preview subscription")
        audiences.append(candidates[0])
    if not audiences or any(row["id"] != audiences[0]["id"] for row in audiences):
        raise ValueError("VMLab preview subscriptions differ; explicit user selection required")
    audience = {"type": "subscription", "id": audiences[0]["id"], "label": "VMLab"}
    return contacts, audience


def validate_contact(value):
    if not isinstance(value, dict) or set(value) != {"name", "email", "phone"}:
        raise ValueError("reference contact requires name, email and phone")
    if any(not isinstance(v, str) or not v.strip() for v in value.values()):
        raise ValueError("reference contact fields must be populated")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value["email"]):
        raise ValueError("reference contact email is invalid")
    if not re.fullmatch(r"[0-9 ]+", value["phone"]):
        raise ValueError("reference contact phone must contain only digits and spaces")


def fetch_logo(timeout=60):
    request = urllib.request.Request(LOGO_URL, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.build_opener(azure._NoRedirect()).open(request, timeout=timeout) as response:
            data = response.read(5 * 1024 * 1024 + 1)
    except Exception:
        raise ValueError("could not download the authorized logo source") from None
    if len(data) > 5 * 1024 * 1024 or data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) < 24:
        raise ValueError("logo must be a PNG under 5 MiB")
    width, height = struct.unpack(">II", data[16:24])
    if width != height or not 216 <= width <= 350:
        raise ValueError("large logo must be square, 216–350 pixels")
    return {"logoSource": LOGO_URL, "logoSourceSha256": hashlib.sha256(data).hexdigest(),
            "logoDimensions": [width, height]}


def prepare(offer_id, token, timeout=60):
    if not draft.OFFER_ID.fullmatch(offer_id):
        raise ValueError("invalid offer id")
    seller = azure._seller_products(token, timeout, None, draft.PLATFORM)
    prefix = azure.supplier(draft.PLATFORM)[0] + "."
    target_row = seller.get(prefix + offer_id)
    if not target_row:
        raise ValueError("requested VMLab VM offer does not exist")
    target = get_tree(target_row["id"], token, timeout)
    product = resource(target, "product")
    if product.get("identity") != {"externalId": offer_id} or product.get("type") != "azureVirtualMachine":
        raise ValueError("target product identity differs")
    if "activepieces" not in product.get("alias", "").lower():
        raise ValueError("setup currently applies only to Activepieces drafts")
    public = azure._public_codes(timeout, None, draft.PLATFORM)
    if prefix + REFERENCES[0] not in public or prefix + REFERENCES[0] not in seller:
        raise ValueError("VMLab reference ownership could not be verified")
    if azure._live_product(prefix + REFERENCES[0], seller[prefix + REFERENCES[0]], token,
                           timeout, draft.PLATFORM, None) is None:
        raise ValueError("VMLab reference ownership could not be verified")
    # Never apply the setup to a previously published product.
    submissions = azure._pages(azure.API_BASE + "/submission/" + product["id"].split("/", 1)[1],
                               {"$version": azure.API_VERSION}, "value", "@nextLink",
                               timeout=timeout, token=token, context="Check draft-only product")
    if any(row.get("target", {}).get("targetType") != "draft" for row in submissions):
        raise ValueError("setup is restricted to never-published drafts")
    refs = []
    for external_id in REFERENCES:
        if prefix + external_id not in seller:
            raise ValueError("required VMLab reference is missing")
        refs.append(get_tree(seller[prefix + external_id]["id"], token, timeout))
    contacts, audience = reference_details(refs)
    setup = read_json(draft.TEMPLATE)["draftSetup"]
    # complete is the legacy single-plan bootstrap; update adds all version plans.
    from . import catalog_data, azure_draft_update
    from .marketplace import CATALOG_URL, VERSIONS_URL
    _, applications = catalog_data.load_catalog(CATALOG_URL)
    releases = catalog_data.load_versions(VERSIONS_URL).get("activepieces", [])
    rendered = azure_draft_update.render_plans(applications["activepieces"], releases)[0]
    setup["plan"] = {"id": "standard", **{field: rendered[field] for field in draft.PLAN_FIELDS}}
    # Category key observed in VMLab Mattermost; display label verified in Microsoft taxonomy.
    expected_categories = {"it-and-management-tools": ["business-applications"]}
    if resource(refs[1], "property", kind="azureVM").get("categories") != expected_categories:
        raise ValueError("reference category evidence changed; review taxonomy before writing")
    logo_metadata = fetch_logo(timeout)
    payload = build(target, contacts, audience, setup)
    metadata = {"platform": draft.PLATFORM, "offerId": offer_id, "productId": product["id"],
                "referenceOffers": list(REFERENCES), "contactsIncluded": True,
                "previewSubscriptionCount": 1, "categories": expected_categories,
                "termsConditions": "standardMicrosoft", "planId": setup["plan"]["id"],
                "payloadHash": digest(payload), **logo_metadata}
    return payload, metadata


def build(target, contacts, audience, setup):
    product_id = target["root"]
    listing = resource(target, "listing", kind="azureVM", languageId="en-us")
    properties = resource(target, "property", kind="azureVM")
    availability = resource(target, "price-and-availability-offer")
    plan = setup["plan"]
    if any(r.get("$schema", "").split("/")[-2] == "plan" for r in target["resources"]):
        raise ValueError("target already has plans; refusing to create or overwrite plan overview")
    payload = {"$schema": draft.schema("configure"), "resources": [
        {"$schema": draft.schema("property"), "id": properties["id"], "product": product_id,
         "kind": "azureVM", "termsConditions": setup["termsConditions"],
         "termsOfUseUrl": "", "termsOfUse": "", "standardContractAmendment": "", "customAmendments": [],
         "categories": copy.deepcopy(setup["categories"])},
        {**copy.deepcopy({k: v for k, v in listing.items() if k not in {"$schema", "validations", "resourceName"}}),
         "$schema": draft.schema("listing"), **copy.deepcopy(contacts)},
        {"$schema": draft.schema("price-and-availability-offer"), "id": availability["id"],
         "product": product_id, "previewAudiences": [copy.deepcopy(audience)]},
        {"$schema": draft.schema("plan"), "resourceName": "setupPlan", "product": product_id,
         "identity": {"externalId": plan["id"]}, "alias": plan["name"], "azureRegions": ["azureGlobal"]},
        {"$schema": draft.schema("plan-listing"), "resourceName": "setupPlanListing", "product": product_id,
         "plan": {"resourceName": "setupPlan"}, "kind": "azureVM-plan", "languageId": "en-us",
         "name": plan["name"], "summary": plan["summary"], "description": plan["description"]},
    ]}
    # Send the authorized source URL: Product Ingestion ingests the bytes into its asset store.
    for logo_type in LOGO_TYPES:
        payload["resources"].append({"$schema": draft.schema("listing-asset"), "product": product_id,
                                     "listing": listing["id"], "kind": "azure", "languageId": "en-us",
                                     "type": logo_type, "url": setup["logoUrl"],
                                     "fileName": "vmlab-logo.png", "friendlyName": "VMLab Logo"})
    validate(payload, product_id)
    return payload


def validate(payload, product_id):
    if not azure._PRODUCT_ID.fullmatch(product_id) or payload.get("$schema") != draft.schema("configure"):
        raise ValueError("invalid setup product or configure schema")
    if set(payload) != {"$schema", "resources"} or len(payload["resources"]) != 8:
        raise ValueError("setup requires exactly the authorized resources")
    fields = {
        "property": {"$schema", "id", "product", "kind", "termsConditions", "termsOfUseUrl", "termsOfUse",
                     "standardContractAmendment", "customAmendments", "categories"},
        "listing": {"$schema", "id", "product", "kind", "languageId", "supportContact", "engineeringContact",
                    "title", "description", "searchResultSummary", "shortDescription", "generalLinks",
                    "privacyPolicyLink", "globalSupportWebsite"},
        "price-and-availability-offer": {"$schema", "id", "product", "previewAudiences"},
        "plan": {"$schema", "resourceName", "product", "identity", "alias", "azureRegions"},
        "plan-listing": {"$schema", "resourceName", "product", "plan", "kind", "languageId", "name", "summary", "description"},
        "listing-asset": {"$schema", "product", "listing", "kind", "languageId", "type", "url", "fileName", "friendlyName"},
    }
    expected_kinds = ["property", "listing", "price-and-availability-offer", "plan", "plan-listing"] + ["listing-asset"] * 3
    for row, kind in zip(payload["resources"], expected_kinds):
        if row.get("$schema") != draft.schema(kind) or set(row) != fields[kind] or row.get("product") != product_id:
            raise ValueError("setup contains an unauthorized resource or field")
        if "id" in row:
            owned_prefix = kind + "/" + product_id.split("/", 1)[1]
            if row["id"] != owned_prefix and not row["id"].startswith(owned_prefix + "/"):
                raise ValueError("setup resource belongs to another product")
    prop, listing, availability, plan, plan_listing = payload["resources"][:5]
    if (prop["termsConditions"] != "standardMicrosoft" or prop["termsOfUseUrl"] or prop["termsOfUse"]
            or prop["standardContractAmendment"] or prop["customAmendments"]):
        raise ValueError("only unamended Microsoft standard contract is authorized")
    if prop["kind"] != "azureVM" or prop["categories"] != {"it-and-management-tools": ["business-applications"]}:
        raise ValueError("unexpected VM categories")
    if listing["kind"] != "azureVM" or listing["languageId"] != "en-us":
        raise ValueError("setup listing must be English Azure VM")
    for field in ("supportContact", "engineeringContact"):
        validate_contact(listing[field])
    if (len(availability["previewAudiences"]) != 1 or availability["previewAudiences"][0].get("type") != "subscription"
            or not draft.JOB_ID.fullmatch(str(availability["previewAudiences"][0].get("id", "")))):
        raise ValueError("setup requires exactly one preview subscription")
    if (plan["identity"] != {"externalId": "standard"} or plan["resourceName"] != "setupPlan"
            or plan["azureRegions"] != ["azureGlobal"] or plan_listing["plan"] != {"resourceName": "setupPlan"}
            or plan_listing["kind"] != "azureVM-plan" or plan_listing["languageId"] != "en-us"):
        raise ValueError("unexpected plan overview")
    draft.validate_plan_listing(plan_listing)
    for row, logo_type in zip(payload["resources"][5:], LOGO_TYPES):
        if (row["type"] != logo_type or row["url"] != LOGO_URL or row["listing"] != listing["id"]
                or row["kind"] != "azure" or row["languageId"] != "en-us"):
            raise ValueError("unauthorized logo source or target")


def post(payload, token, timeout=60):
    validate(payload, payload["resources"][0]["product"])
    validate_current_schemas(payload, timeout)
    return draft._post_validated(payload, token, timeout)


def validate_current_schemas(payload, timeout=60, documents=None):
    """Validate every payload; optionally reuse public schemas within one operation."""
    instances = [payload, *payload["resources"]]
    documents = {} if documents is None else documents
    registered = set()
    registry = Registry()
    for instance in instances:
        uri = instance["$schema"]
        if uri in registered:
            continue
        document = documents.get(uri)
        if document is None:
            document = azure._request_json(uri, timeout=timeout, context="Read public setup schema")
        if document.get("$id") != uri:
            raise ValueError("public schema identity mismatch")
        documents[uri] = document
        registered.add(uri)
        registry = registry.with_resource(uri, Resource.from_contents(document))
        for definition in document.get("$defs", {}).values():
            if isinstance(definition, dict) and definition.get("$id"):
                registry = registry.with_resource(definition["$id"], Resource.from_contents(definition))
    try:
        for instance in instances:
            validator = Draft202012Validator(documents[instance["$schema"]], registry=registry)
            if not validator.is_valid(instance):
                raise ValueError("setup does not match the current Microsoft schema")
    except Exception:
        # Validation exceptions can include raw instances containing private contacts.
        raise ValueError("setup schema validation failed; no write performed") from None


def verification_expectations(payload):
    """Persist hashes of copied fields, never the contacts or subscription values."""
    output = []
    for row in payload["resources"]:
        kind = row["$schema"].split("/")[-2]
        selector = {"resource": kind}
        if kind == "listing-asset":
            selector["type"] = row["type"]
        if kind == "plan":
            selector["externalId"] = row["identity"]["externalId"]
        fields = {k: digest(v) for k, v in row.items()
                  if k not in {"$schema", "resourceName", "product", "plan", "url"}}
        output.append({"selector": selector, "fieldHashes": fields})
    return output


def verify(job_id, product_id, expectations, token, timeout=60, source_sha256=None):
    if not draft.JOB_ID.fullmatch(job_id) or not azure._PRODUCT_ID.fullmatch(product_id):
        raise ValueError("invalid setup job or product id")
    status = azure._request_json(azure.API_BASE + f"/configure/{job_id}/status?" +
                                 urllib.parse.urlencode({"$version": azure.API_VERSION}),
                                 timeout=timeout, token=token, context="Draft setup status")
    result = {k: status.get(k) for k in ("jobStatus", "jobResult")}
    if status.get("jobStatus") != "completed" or status.get("jobResult") != "succeeded":
        return result
    tree = get_tree(product_id, token, timeout)
    for expectation in expectations:
        selector = expectation["selector"]
        rows = [r for r in tree["resources"] if r.get("$schema", "").split("/")[-2] == selector["resource"]]
        if "type" in selector:
            rows = [r for r in rows if r.get("type") == selector["type"]]
        if "externalId" in selector:
            rows = [r for r in rows if r.get("identity", {}).get("externalId") == selector["externalId"]]
        if len(rows) != 1:
            raise ValueError("setup read-back has missing or ambiguous resources")
        row = rows[0]
        for key, expected_hash in expectation["fieldHashes"].items():
            # Servers can omit explicitly cleared amendment/terms fields.
            value = row.get(key, [] if key == "customAmendments" else "")
            if digest(value) != expected_hash:
                # Azure normalizes an imported logo's friendly name to its filename.
                if (selector["resource"] == "listing-asset" and key == "friendlyName"
                        and value == row.get("fileName") == "vmlab-logo.png"
                        and expected_hash == digest("VMLab Logo")):
                    continue
                raise ValueError(f"setup read-back mismatch: {selector['resource']}.{key}")
    plans = [r for r in tree["resources"] if r.get("$schema", "").split("/")[-2] == "plan"]
    if len(plans) != 1:
        raise ValueError("setup did not create exactly one plan")
    result.update({"targetType": "draft", "setupVerified": True,
                   "planDurableId": plans[0]["id"], "logosVerified": len(LOGO_TYPES)})
    if source_sha256 is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", source_sha256):
            raise ValueError("invalid source logo hash")
        assets = [r for r in tree["resources"] if r.get("$schema", "").split("/")[-2] == "listing-asset"
                  and r.get("type") in LOGO_TYPES]
        if len(assets) != len(LOGO_TYPES):
            raise ValueError("expected three saved logo assets")
        for asset in assets:
            verify_uploaded_logo(asset, source_sha256, timeout)
        result["logoBytesVerified"] = True
    return result


def verify_uploaded_logo(asset, source_sha256, timeout=60):
    """Read ingested bytes without forwarding the API token or revealing signed URLs."""
    url = asset.get("url", "")
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname != "listingfile.ingestion.marketplace.microsoft.com"
            or parsed.username or parsed.password or parsed.fragment):
        raise ValueError("uploaded logo did not resolve to Microsoft's asset store")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.build_opener(azure._NoRedirect()).open(request, timeout=timeout) as response:
            data = response.read(5 * 1024 * 1024 + 1)
    except Exception:
        raise ValueError("uploaded logo bytes could not be verified") from None
    if len(data) > 5 * 1024 * 1024 or data[:8] != b"\x89PNG\r\n\x1a\n" or hashlib.sha256(data).hexdigest() != source_sha256:
        raise ValueError("uploaded logo differs from the approved source PNG")
