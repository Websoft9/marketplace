"""Generic draft setup from local template/vendor metadata; never publish."""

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


class LogoReadError(ValueError):
    """A retryable logo download failure; never contains a signed URL."""


def versioned_logo_url(source_sha256):
    """Content-version the source URL so ingestion re-fetches changed bytes.

    Partner Center keeps the previously ingested image when an existing listing
    asset is submitted with the same source URL. A hash-bearing query string
    changes the source identity without changing the hosted file.
    """
    parsed = urllib.parse.urlsplit(LOGO_URL)
    query = [(key, value) for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
             if key != "sha256"]
    query.append(("sha256", source_sha256))
    return urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(query)))


def validate_asset_url(url):
    """Asset ingestion URLs may carry a version query, unlike listing links."""
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password
            or parsed.fragment):
        raise ValueError("asset URLs must be unsigned HTTPS URLs without credentials")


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


def legal_configuration(template):
    """Explicit legal overwrite policy; do not infer or expose prior contract text."""
    config = template.get("draftSetup", {})
    keys = {"termsConditions", "termsOfUseUrl", "termsOfUse", "standardContractAmendment", "customAmendments", "categories"}
    if (not keys <= config.keys() or config["termsConditions"] != "standardMicrosoft"
            or any(config[key] != "" for key in ("termsOfUseUrl", "termsOfUse", "standardContractAmendment"))
            or config["customAmendments"] != [] or not isinstance(config["categories"], dict) or not config["categories"]):
        raise ValueError("template.draftSetup requires an explicit unamended standard Microsoft legal policy and categories")
    return {key: copy.deepcopy(config[key]) for key in keys}


def validate_categories(value):
    """Reject a malformed selection instead of silently overwriting it.

    Partner Center allows a category without a subcategory and returns such a
    selection as an empty list (the category alone remains discoverable). That is
    a valid selection, not malformed: preserve it verbatim instead of stopping.
    """
    if (not isinstance(value, dict) or not value
            or any(not isinstance(key, str) or not key.strip() or key != key.strip()
                   or not isinstance(items, list)
                   or any(not isinstance(item, str) or not item.strip() or item != item.strip()
                          for item in items)
                   for key, items in value.items())):
        raise ValueError("property.categories requires non-empty category ids and string subcategory ids")
    return copy.deepcopy(value)


def selected_categories(tree):
    """Return the draft's valid non-empty selection, or None when it has none."""
    value = resource(tree, "property", kind="azureVM").get("categories")
    if value is None or value == {}:
        return None
    try:
        return validate_categories(value)
    except ValueError:
        raise ValueError("existing property.categories is malformed; review it in Partner Center "
                         "before another update") from None


def categories_value(tree, config):
    """Preserve an existing selection; authored categories fill only an empty one."""
    existing = selected_categories(tree)
    if existing:
        return existing, "preserved"
    return validate_categories(config.get("categories")), "template"


def commercial_configuration(template):
    value = template.get("commercialMarketplaceSetup")
    if (not isinstance(value, dict) or not {"sellThroughMicrosoft"} <= value.keys()
            or set(value) - {"sellThroughMicrosoft", "requestPrivateOfferEnabled"}
            or any(type(item) is not bool for item in value.values()) or value["sellThroughMicrosoft"] is not True):
        raise ValueError("template.commercialMarketplaceSetup requires a transactable VM configuration")
    return copy.deepcopy(value)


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
    source_sha256 = hashlib.sha256(data).hexdigest()
    return {"logoSource": LOGO_URL, "logoSourceUrl": versioned_logo_url(source_sha256),
            "logoSourceSha256": source_sha256, "logoDimensions": [width, height]}


def prepare(offer_id, token, timeout=60, *, item=None, values=None):
    from . import azure_offer_update, azure_draft_update
    target, state, offer_id, _ = azure_offer_update.target(offer_id, token, timeout)
    product = resource(target, "product")
    if state != "draft":
        raise ValueError("setup is restricted to never-published drafts")
    if not item or not product.get("alias", "").casefold().startswith(item["trademark"].casefold() + " "):
        raise ValueError("setup requires an explicit application matching the draft alias")
    contacts, audience, _ = azure_offer_update.template_config()
    setup = read_json(draft.TEMPLATE)["draftSetup"]
    rendered_plans = azure_draft_update.render_plans(item, values or [])
    if not rendered_plans:
        raise ValueError("setup requires an explicit non-commercial application release")
    setup["plans"] = [{"id": rendered["id"], **{field: rendered[field] for field in draft.PLAN_FIELDS}}
                      for rendered in rendered_plans]
    setup["plan"] = setup["plans"][0]
    _, category_source = categories_value(target, setup)
    logo_metadata = fetch_logo(timeout)
    if logo_metadata.get("logoSourceUrl"):
        setup["logoUrl"] = logo_metadata["logoSourceUrl"]
    from . import azure_leads
    leads_connection, lead_metadata = azure_leads.connection(timeout)
    payload = build(target, contacts, audience, setup, leads_connection)
    metadata = {"platform": draft.PLATFORM, "offerId": offer_id, "productId": product["id"],
                "metadataSource": "vendor.json", "app": item["id"], "contactsIncluded": True,
                "previewSubscriptionCount": 1, "categories": setup["categories"],
                "termsConditions": setup["termsConditions"], "planId": setup["plan"]["id"],
                "planIds": [plan["id"] for plan in setup["plans"]],
                "planSlots": [{"slot": plan["id"], "planId": plan["id"], "version": plan["version"]}
                              for plan in rendered_plans],
                "categorySource": category_source,
                "payloadHash": digest(payload), "snapshotHash": azure_offer_update.updates.snapshot(target),
                "customerLeads": lead_metadata, **logo_metadata}
    return payload, metadata


def build(target, contacts, audience, setup, leads_connection=None):
    product_id = target["root"]
    listing = resource(target, "listing", kind="azureVM", languageId="en-us")
    properties = resource(target, "property", kind="azureVM")
    availability = resource(target, "price-and-availability-offer")
    plans = setup.get("plans", [setup["plan"]])
    if any(r.get("$schema", "").split("/")[-2] == "plan" for r in target["resources"]):
        raise ValueError("target already has plans; refusing to create or overwrite plan overview")
    legal = legal_configuration({"draftSetup": setup})
    legal["categories"], _ = categories_value(target, setup)
    payload = {"$schema": draft.schema("configure"), "resources": [
        {"$schema": draft.schema("property"), "id": properties["id"], "product": product_id,
          "kind": "azureVM", **legal},
        {**copy.deepcopy({k: v for k, v in listing.items() if k not in {"$schema", "validations", "resourceName"}}),
         "$schema": draft.schema("listing"), **copy.deepcopy(contacts)},
        {"$schema": draft.schema("price-and-availability-offer"), "id": availability["id"],
         "product": product_id, "previewAudiences": [copy.deepcopy(audience)]},
    ]}
    for index, plan in enumerate(plans):
        ref = "setupPlan" if index == 0 else f"setupPlan{index + 1}"
        payload["resources"].extend([
            {"$schema": draft.schema("plan"), "resourceName": ref, "product": product_id,
             "identity": {"externalId": plan["id"]}, "alias": plan["name"], "azureRegions": ["azureGlobal"]},
            {"$schema": draft.schema("plan-listing"), "resourceName": ref + "Listing", "product": product_id,
             "plan": {"resourceName": ref}, "kind": "azureVM-plan", "languageId": "en-us",
             **{field: plan[field] for field in draft.PLAN_FIELDS}},
        ])
    # Send the authorized source URL: Product Ingestion ingests the bytes into its asset store.
    validate_asset_url(setup["logoUrl"])
    for logo_type in LOGO_TYPES:
        payload["resources"].append({"$schema": draft.schema("listing-asset"), "product": product_id,
                                     "listing": listing["id"], "kind": "azure", "languageId": "en-us",
                                     "type": logo_type, "url": setup["logoUrl"],
                                      "fileName": "vmlab-logo.png", "friendlyName": "VMLab Logo"})
    template = read_json(draft.TEMPLATE)
    for kind, changes in (("commercial-marketplace-setup", commercial_configuration(template)),
                          ("reseller", template["resellConfiguration"])):
        originals = [row for row in target["resources"] if row.get("$schema", "").split("/")[-2] == kind]
        if len(originals) > 1:
            raise ValueError("duplicate offer configuration resource")
        row = copy.deepcopy({key: value for key, value in originals[0].items() if key not in {"validations", "resourceName"}}) if originals else {}
        if kind == "commercial-marketplace-setup":
            row.pop("callToAction", None)
            row.pop("accessUrl", None)
        row.update({"$schema": draft.schema(kind), "product": product_id, **copy.deepcopy(changes)})
        payload["resources"].append(row)
    from . import azure_leads
    payload["resources"].append(azure_leads.resource(target, leads_connection))
    validate(payload, product_id, legal["categories"])
    return payload


def validate(payload, product_id, expected_categories=None):
    if not azure._PRODUCT_ID.fullmatch(product_id) or payload.get("$schema") != draft.schema("configure"):
        raise ValueError("invalid setup product or configure schema")
    count = sum(row.get("$schema") == draft.schema("plan") for row in payload.get("resources", []))
    if set(payload) != {"$schema", "resources"} or not count or len(payload["resources"]) != 9 + 2 * count:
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
    fields["listing"] |= {key for key in ("cloudSolutionProviderContact", "cloudSolutionProviderMarketingMaterials")
                          if key in payload["resources"][1]}
    end = 3 + 2 * count
    expected_kinds = ["property", "listing", "price-and-availability-offer"] + ["plan", "plan-listing"] * count + ["listing-asset"] * 3
    for row, kind in zip(payload["resources"][:end + 3], expected_kinds):
        if row.get("$schema") != draft.schema(kind) or set(row) != fields[kind] or row.get("product") != product_id:
            raise ValueError("setup contains an unauthorized resource or field")
        if "id" in row:
            owned_prefix = kind + "/" + product_id.split("/", 1)[1]
            if row["id"] != owned_prefix and not row["id"].startswith(owned_prefix + "/"):
                raise ValueError("setup resource belongs to another product")
    prop, listing, availability = payload["resources"][:3]
    if (prop["termsConditions"] != "standardMicrosoft" or prop["termsOfUseUrl"] or prop["termsOfUse"]
            or prop["standardContractAmendment"] or prop["customAmendments"]):
        raise ValueError("only unamended Microsoft standard contract is authorized")
    legal = legal_configuration(read_json(draft.TEMPLATE))
    if (prop["kind"] != "azureVM"
            or any(prop[key] != value for key, value in legal.items() if key != "categories")
            or (expected_categories is not None and prop.get("categories") != expected_categories)):
        raise ValueError("unexpected VM legal policy or categories")
    validate_categories(prop.get("categories"))
    if listing["kind"] != "azureVM" or listing["languageId"] != "en-us":
        raise ValueError("setup listing must be English Azure VM")
    for field in ("supportContact", "engineeringContact"):
        validate_contact(listing[field])
    if "cloudSolutionProviderContact" in listing or "cloudSolutionProviderMarketingMaterials" in listing:
        validate_contact(listing.get("cloudSolutionProviderContact"))
        draft.validate_url(listing.get("cloudSolutionProviderMarketingMaterials", ""))
    if (len(availability["previewAudiences"]) != 1 or availability["previewAudiences"][0].get("type") != "subscription"
            or not draft.JOB_ID.fullmatch(str(availability["previewAudiences"][0].get("id", "")))):
        raise ValueError("setup requires exactly one preview subscription")
    from .azure_plan_mapping import slot_id
    for index in range(count):
        plan, plan_listing = payload["resources"][3 + index * 2:5 + index * 2]
        ref = "setupPlan" if index == 0 else f"setupPlan{index + 1}"
        if (plan["identity"] != {"externalId": slot_id(index)} or plan["resourceName"] != ref
                or plan["azureRegions"] != ["azureGlobal"] or plan_listing["plan"] != {"resourceName": ref}
                or plan_listing["resourceName"] != ref + "Listing"
                or plan_listing["kind"] != "azureVM-plan" or plan_listing["languageId"] != "en-us"):
            raise ValueError("unexpected plan overview")
        draft.validate_plan_listing(plan_listing)
    for row, logo_type in zip(payload["resources"][end:end + 3], LOGO_TYPES):
        if (row["type"] != logo_type or row["url"] != LOGO_URL or row["listing"] != listing["id"]
                or row["kind"] != "azure" or row["languageId"] != "en-us"):
            raise ValueError("unauthorized logo source or target")
    template = read_json(draft.TEMPLATE)
    for row, kind, config in zip(payload["resources"][end + 3:end + 5], ("commercial-marketplace-setup", "reseller"),
                                 (commercial_configuration(template), template["resellConfiguration"])):
        allowed = ({"$schema", "product", "id", "sellThroughMicrosoft", "requestPrivateOfferEnabled",
                    "useMicrosoftLicenseManagementService", "requireLicenseForInstall"}
                   if kind == "commercial-marketplace-setup" else {"$schema", "product", "id", "resellerChannelState", "audiences"})
        if (row.get("$schema") != draft.schema(kind) or row.get("product") != product_id
                or set(row) - allowed or any(row.get(key) != value for key, value in config.items())
                or ("id" in row and not (row["id"] == kind + "/" + product_id.split("/", 1)[1]
                                        or row["id"].startswith(kind + "/" + product_id.split("/", 1)[1] + "/")))):
            raise ValueError("unauthorized offer configuration resource")
    from . import azure_leads
    leads = payload["resources"][end + 5]
    permitted = {"$schema", "id", "product", "leadDestination", "tableLeadConfiguration"}
    if (set(leads) - permitted or leads.get("$schema") != draft.schema("customer-leads")
            or leads.get("product") != product_id or leads.get("leadDestination") != "table"
            or not isinstance(leads.get("tableLeadConfiguration"), dict)
            or set(leads["tableLeadConfiguration"]) != {"storageAccountConnectionString"}):
        raise ValueError("unauthorized customer leads configuration")
    if "id" in leads:
        owned = "customer-leads/" + product_id.split("/", 1)[1]
        if not isinstance(leads["id"], str) or not (leads["id"] == owned or leads["id"].startswith(owned + "/")):
            raise ValueError("customer leads resource belongs to another product")
    azure_leads.resource({"root": product_id, "resources": []}, leads["tableLeadConfiguration"]["storageAccountConnectionString"])


def post(payload, token, timeout=60, *, offer_id=None, snapshot_hash=None):
    validate(payload, payload["resources"][0]["product"])
    if snapshot_hash is not None:
        from . import azure_offer_update
        tree, state, _, _ = azure_offer_update.target(offer_id, token, timeout)
        if state != "draft" or azure_offer_update.updates.snapshot(tree) != snapshot_hash:
            raise ValueError("draft changed since setup preparation; no write performed")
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
    plans = {row["resourceName"]: row["identity"]["externalId"] for row in payload["resources"]
             if row["$schema"].split("/")[-2] == "plan"}
    for row in payload["resources"]:
        kind = row["$schema"].split("/")[-2]
        selector = {"resource": kind}
        if kind == "listing-asset":
            selector["type"] = row["type"]
        if kind == "plan":
            selector["externalId"] = row["identity"]["externalId"]
        if kind == "plan-listing":
            if isinstance(row["plan"], dict):
                selector["planExternalId"] = plans[row["plan"]["resourceName"]]
            else:
                selector["plan"] = row["plan"]
        if kind in {"listing", "plan-listing"}:
            selector.update({key: row[key] for key in ("kind", "languageId")})
        fields = {k: digest(v) for k, v in row.items()
                  if k not in {"$schema", "resourceName", "product", "plan", "url"}
                  and not (kind == "customer-leads" and k == "tableLeadConfiguration")}
        expectation = {"selector": selector, "fieldHashes": fields}
        if kind == "customer-leads":
            expectation["leadConnectionHash"] = digest(row["tableLeadConfiguration"]["storageAccountConnectionString"])
        output.append(expectation)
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
    masked_secrets = []
    for expectation in expectations:
        selector = expectation["selector"]
        rows = [r for r in tree["resources"] if r.get("$schema", "").split("/")[-2] == selector["resource"]]
        if "type" in selector:
            rows = [r for r in rows if r.get("type") == selector["type"]]
        if "externalId" in selector:
            rows = [r for r in rows if r.get("identity", {}).get("externalId") == selector["externalId"]]
        if "planExternalId" in selector:
            plan = resource(tree, "plan", identity={"externalId": selector["planExternalId"]})
            rows = [r for r in rows if r.get("plan") == plan["id"]]
        if "plan" in selector:
            rows = [r for r in rows if r.get("plan") == selector["plan"]]
        for key in ("kind", "languageId"):
            if key in selector:
                rows = [r for r in rows if r.get(key) == selector[key]]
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
        if expectation.get("leadConnectionHash"):
            from .azure_leads import MASK
            configuration = row.get("tableLeadConfiguration")
            value = configuration.get("storageAccountConnectionString") if isinstance(configuration, dict) else None
            if value == MASK:
                masked_secrets.append("customer-leads.tableLeadConfiguration.storageAccountConnectionString")
            elif digest(value) != expectation["leadConnectionHash"]:
                raise ValueError("setup read-back mismatch: customer-leads.connection")
    plans = [r for r in tree["resources"] if r.get("$schema", "").split("/")[-2] == "plan"]
    expected_plans = {entry["selector"]["externalId"] for entry in expectations
                      if entry["selector"]["resource"] == "plan"}
    if (len(plans) != len(expected_plans)
            or {row.get("identity", {}).get("externalId") for row in plans} != expected_plans):
        raise ValueError("setup did not create exactly the selected stable plan slots")
    durable_ids = {row["identity"]["externalId"]: row["id"] for row in plans}
    result.update({"targetType": "draft", "setupVerified": not masked_secrets,
                   "setupNonSecretFieldsVerified": True, "maskedSecretFields": masked_secrets,
                   "planDurableId": durable_ids["standard"], "planDurableIds": durable_ids,
                   "logosVerified": len(LOGO_TYPES)})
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


LOGO_RENDITIONS = {"azureLogoMedium": (90, 90), "azureLogoSmall": (48, 48)}
LOGO_LARGE_RANGE = (216, 350)


def verify_uploaded_logo(asset, source_sha256, timeout=60):
    """Read ingested bytes without forwarding the API token or revealing signed URLs.

    Partner Center may re-render the medium and small slots from the submitted
    source. Those renditions cannot match the source hash, so their documented
    square size is accepted instead; the large slot must keep the exact source.
    Unresized legacy assets are accepted for every slot.
    """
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
        raise LogoReadError("uploaded logo bytes could not be verified") from None
    if len(data) > 5 * 1024 * 1024 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("uploaded logo differs from the approved source PNG")
    exact = hashlib.sha256(data).hexdigest() == source_sha256
    logo_type = asset.get("type")
    if logo_type == "azureLogoLarge" or logo_type in LOGO_RENDITIONS:
        if len(data) < 24:
            raise ValueError("uploaded logo differs from the approved source PNG")
        width, height = struct.unpack(">II", data[16:24])
        if logo_type == "azureLogoLarge":
            valid = exact and width == height and LOGO_LARGE_RANGE[0] <= width <= LOGO_LARGE_RANGE[1]
        else:
            valid = width == height and (exact or (width, height) == LOGO_RENDITIONS[logo_type])
    else:
        valid = exact
    if not valid:
        raise ValueError("uploaded logo differs from the approved source PNG")
