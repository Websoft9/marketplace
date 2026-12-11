"""Apply explicitly requested CSP, pricing and technical settings to an unpublished VM plan."""

from __future__ import annotations

import copy
import json
import re
import urllib.request
import urllib.parse

from . import azure_draft as draft, azure_draft_setup as setup, azure_market as azure
from .offer import digest, read_json


class StatusReadError(ValueError):
    """A retryable status read failure; messages never contain private data."""


def plan_settings():
    return read_json(draft.TEMPLATE)["planConfiguration"]


# Compatibility export; all authoring/validation reads the template afresh.
RECOMMENDED_VM_SIZES = plan_settings()["recommendedVmSizes"]


def contact_from_metadata():
    """Read authored CSP business metadata, never credentials or backend fallbacks."""
    template = read_json(draft.TEMPLATE)
    vendor_id = template.get("vendorId")
    if vendor_id != "vmlab":
        raise ValueError("Azure VMLab template.vendorId must be vmlab")
    _, vendor = draft.select_vendor(read_json(draft.DATA / "vendor.json"), vendor_id)
    location = "data/listing/vendor.json vendors[id=vmlab].azureConfiguration"
    config = vendor.get("azureConfiguration")
    if not isinstance(config, dict):
        raise ValueError(f"{location} requires CSP contact and marketing URL metadata")
    fields = copy.deepcopy(config.get("cloudSolutionProviderContact"))
    try:
        setup.validate_contact(fields)
    except ValueError as error:
        raise ValueError(f"{location}.cloudSolutionProviderContact: {error}") from None
    url = config.get("cloudSolutionProviderMarketingMaterials")
    try:
        if not isinstance(url, str) or not url or url != url.strip():
            raise ValueError("missing or untrimmed URL")
        draft.validate_url(url)
    except ValueError:
        raise ValueError(f"{location}.cloudSolutionProviderMarketingMaterials requires an unsigned HTTPS URL") from None
    return fields, url


def prepare(offer_id, token, timeout=60):
    target = get_target(offer_id, token, timeout)
    product = setup.resource(target, "product")
    contact, url = contact_from_metadata()
    settings = plan_settings()
    payload = build(target, contact, url, settings)
    metadata = {"platform": draft.PLATFORM, "offerId": offer_id, "productId": product["id"],
                "planId": "standard", "payloadHash": digest(payload), "cspContactIncluded": True,
                 "pricing": settings["pricing"], "trial": settings["trial"],
                 "softwareReservation": settings["softwareReservation"],
                "priceChangeDirectionApplicable": False, "imageCapabilitiesVerified": False,
                "vmImageVersionsIncluded": 0, "securityType": "trusted",
                "recommendedVmSizes": settings["recommendedVmSizes"]}
    return payload, metadata


def get_target(offer_id, token, timeout=60, expected_trademark=None):
    if not draft.OFFER_ID.fullmatch(offer_id):
        raise ValueError("invalid offer id")
    seller = azure._seller_products(token, timeout, None, draft.PLATFORM)
    prefix = azure.supplier(draft.PLATFORM)[0] + "."
    if prefix + offer_id not in seller:
        raise ValueError("requested VMLab VM offer does not exist")
    target = refresh_target(offer_id, seller[prefix + offer_id]["id"], token, timeout, expected_trademark)
    public = azure._public_codes(timeout, None, draft.PLATFORM)
    anchor = prefix + "wordpress"
    if anchor not in public or anchor not in seller or azure._live_product(
            anchor, seller[anchor], token, timeout, draft.PLATFORM, None) is None:
        raise ValueError("VMLab account ownership could not be verified")
    return target


def refresh_target(offer_id, product_id, token, timeout=60, expected_trademark=None):
    """Recheck a resolved draft and publication state without rediscovering the seller."""
    if not draft.OFFER_ID.fullmatch(offer_id) or not azure._PRODUCT_ID.fullmatch(product_id):
        raise ValueError("invalid resolved draft identity")
    target = setup.get_tree(product_id, token, timeout)
    product = setup.resource(target, "product")
    if (product.get("id") != product_id or product.get("identity") != {"externalId": offer_id}
            or product.get("type") != "azureVirtualMachine"
            or (expected_trademark is not None and not re.match(
                re.escape(expected_trademark) + r"(?:\s|$)", product.get("alias", ""), re.IGNORECASE))):
        raise ValueError("target is not the requested application's VM draft")
    submissions = azure._pages(azure.API_BASE + "/submission/" + product["id"].split("/", 1)[1],
                               {"$version": azure.API_VERSION}, "value", "@nextLink",
                               timeout=timeout, token=token, context="Check unpublished plan")
    if any(row.get("target", {}).get("targetType") != "draft" for row in submissions):
        raise ValueError("plan configuration only supports never-published drafts")
    if not setup.resource(target, "commercial-marketplace-setup").get("sellThroughMicrosoft"):
        raise ValueError("target does not support Microsoft transactions")
    return target


def build_refinement(tree):
    """Only change security, size recommendations and the offer's CSP opt-in."""
    plan = setup.resource(tree, "plan", identity={"externalId": "standard"})
    if len([r for r in tree["resources"] if r.get("$schema", "").split("/")[-2] == "plan"]) != 1:
        raise ValueError("refinement requires exactly one standard plan")
    technical = setup.resource(tree, "virtual-machine-plan-technical-configuration", plan=plan["id"])
    reseller = setup.resource(tree, "reseller")
    rows = [copy.deepcopy({k: v for k, v in row.items() if k not in {"validations", "resourceName"}})
            for row in (technical, reseller)]
    settings = plan_settings()
    if technical.get("vmImageVersions") or technical.get("skus") != [
            {"imageType": settings["imageType"], "skuId": "standard", "securityType": settings["securityType"]}]:
        raise ValueError("refinement requires the existing image-free Trusted Launch Gen2 SKU")
    rows[0]["$schema"] = draft.schema("virtual-machine-plan-technical-configuration")
    rows[0]["recommendedVmSizes"] = copy.deepcopy(settings["recommendedVmSizes"])
    rows[1]["$schema"] = draft.schema("reseller")
    rows[1].update(copy.deepcopy(read_json(draft.TEMPLATE)["resellConfiguration"]))
    payload = {"$schema": draft.schema("configure"), "resources": rows}
    validate_refinement(payload, tree)
    return payload


def validate_refinement(payload, tree):
    if set(payload) != {"$schema", "resources"} or payload["$schema"] != draft.schema("configure") or len(payload["resources"]) != 2:
        raise ValueError("invalid refinement scope")
    technical, reseller = payload["resources"]
    plan = setup.resource(tree, "plan", identity={"externalId": "standard"})
    for row, kind, changes in (
        (technical, "virtual-machine-plan-technical-configuration",
          {"recommendedVmSizes": plan_settings()["recommendedVmSizes"]}),
        (reseller, "reseller",
          read_json(draft.TEMPLATE)["resellConfiguration"]),
    ):
        original = setup.resource(tree, kind)
        expected = {k: copy.deepcopy(v) for k, v in original.items() if k not in {"validations", "resourceName"}}
        expected.update({"$schema": draft.schema(kind), **changes})
        if row != expected or row.get("product") != tree["root"]:
            raise ValueError("refinement contains an unauthorized field change")
    settings = plan_settings()
    if technical.get("plan") != plan["id"] or technical.get("vmImageVersions") or technical.get("skus") != [
            {"imageType": settings["imageType"], "skuId": "standard", "securityType": settings["securityType"]}]:
        raise ValueError("invalid refinement image/security scope")


def post_refinement(payload, tree, token, timeout=60):
    validate_refinement(payload, tree)
    setup.validate_current_schemas(payload, timeout)
    return draft._post_validated(payload, token, timeout)


def build(tree, csp_contact, csp_url, settings):
    product_id = tree["root"]
    plan = setup.resource(tree, "plan", identity={"externalId": "standard"})
    listing = setup.resource(tree, "listing", kind="azureVM", languageId="en-us")
    pricing = setup.resource(tree, "price-and-availability-plan", plan=plan["id"])
    technical = setup.resource(tree, "virtual-machine-plan-technical-configuration", plan=plan["id"])
    plan_listing = setup.resource(tree, "plan-listing", plan=plan["id"], kind="azureVM-plan", languageId="en-us")
    if technical.get("vmImageVersions"):
        raise ValueError("image versions already exist; image changes are not authorized")
    if len(technical.get("skus", [])) != 1 or technical["skus"][0].get("skuId") != "standard":
        raise ValueError("unexpected image SKU configuration")
    rows = [copy.deepcopy({k: v for k, v in resource.items() if k not in {"validations", "resourceName"}})
            for resource in (listing, pricing, technical, plan_listing)]
    for row, kind in zip(rows, ("listing", "price-and-availability-plan", "virtual-machine-plan-technical-configuration", "plan-listing")):
        row["$schema"] = draft.schema(kind)
    rows[0].update({"cloudSolutionProviderContact": copy.deepcopy(csp_contact),
                    "cloudSolutionProviderMarketingMaterials": csp_url})
    core = settings["pricing"].get("corePricing", {})
    if core.get("priceInputOption") != "perCore":
        raise ValueError("template pricing copy currently requires perCore pricing")
    # Pricing and trial are structured plan fields that Partner Center renders
    # itself; keep the long description free of numeric copy.
    rows[0]["description"] = rows[0]["description"].replace(
        "This draft does not set a software price or include an upstream commercial subscription.",
        "Software pricing and trials are configured on the plan; "
        "an upstream commercial subscription is not included.")
    rows[1].update({k: copy.deepcopy(settings[k]) for k in ("pricing", "trial", "softwareReservation")})
    rows[2].update({k: copy.deepcopy(settings[k]) for k in ("operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties")})
    rows[2]["skus"] = [{"imageType": settings["imageType"], "skuId": "standard", "securityType": settings["securityType"]}]
    rows[3]["description"] = rows[3]["description"].replace(
        "Operating system, image version and software pricing must be configured separately.",
        "A compatible image version must be supplied before this plan can be deployed.")
    payload = {"$schema": draft.schema("configure"), "resources": rows}
    validate(payload, product_id, plan["id"], settings=settings)
    return payload


def validate(payload, product_id, plan_id, settings=None):
    settings = plan_settings() if settings is None else settings
    if (not azure._PRODUCT_ID.fullmatch(product_id) or not plan_id.startswith("plan/" + product_id.split("/", 1)[1] + "/")
            or set(payload) != {"$schema", "resources"} or payload["$schema"] != draft.schema("configure")
            or len(payload["resources"]) != 4):
        raise ValueError("invalid plan configuration scope")
    listing, pricing, technical, plan_listing = payload["resources"]
    kinds = ("listing", "price-and-availability-plan", "virtual-machine-plan-technical-configuration", "plan-listing")
    allowed = (
        {"$schema", "id", "product", "kind", "languageId", "title", "description", "generalLinks", "globalSupportWebsite",
         "privacyPolicyLink", "searchResultSummary", "shortDescription", "supportContact", "engineeringContact",
         "cloudSolutionProviderContact", "cloudSolutionProviderMarketingMaterials"},
        {"$schema", "id", "product", "plan", "visibility", "markets", "pricing", "trial", "softwareReservation", "audience", "privateAudiences"},
        {"$schema", "id", "product", "plan", "operatingSystem", "recommendedVmSizes", "openPorts", "vmProperties", "skus", "vmImageVersions"},
        {"$schema", "id", "product", "plan", "kind", "languageId", "name", "summary", "description"},
    )
    for row, kind, fields in zip(payload["resources"], kinds, allowed):
        prefix = kind + "/" + product_id.split("/", 1)[1]
        if (set(row) != fields or row.get("$schema") != draft.schema(kind) or row.get("product") != product_id
                or not isinstance(row.get("id"), str) or not (row["id"] == prefix or row["id"].startswith(prefix + "/"))):
            raise ValueError("plan configuration contains an unauthorized resource or field")
    if listing["kind"] != "azureVM" or listing["languageId"] != "en-us":
        raise ValueError("CSP contact target must be the English VM listing")
    if plan_listing["plan"] != plan_id or plan_listing["kind"] != "azureVM-plan" or plan_listing["languageId"] != "en-us":
        raise ValueError("unexpected plan listing target")
    setup.validate_contact(listing["cloudSolutionProviderContact"])
    draft.validate_url(listing["cloudSolutionProviderMarketingMaterials"])
    if (pricing["plan"] != plan_id or pricing["audience"] != "public" or pricing["privateAudiences"]
            or any(pricing[key] != settings[key] for key in ("pricing", "trial", "softwareReservation"))):
        raise ValueError("pricing does not match the requested rate, trial or reservations")
    if "cn" in pricing["markets"]:
        raise ValueError("China does not support paid VM plans; market review required")
    if (technical["plan"] != plan_id or technical["operatingSystem"] != settings["operatingSystem"]
            or technical["vmImageVersions"] or technical["skus"] != [{"imageType": settings["imageType"], "skuId": "standard", "securityType": settings["securityType"]}]
            or technical["recommendedVmSizes"] != settings["recommendedVmSizes"]):
        raise ValueError("technical settings differ from requested Ubuntu Gen2 Trusted Launch configuration")
    expected_flags = settings["vmProperties"]
    if technical["vmProperties"] != expected_flags:
        raise ValueError("VM capabilities must keep NVA, hibernation and custom ARM disabled")
    expected_ports = settings["openPorts"]
    if technical["openPorts"] != expected_ports:
        raise ValueError("open ports differ from the requested configuration")


def post(payload, token, timeout=60):
    validate(payload, payload["resources"][0]["product"], payload["resources"][1]["plan"])
    setup.validate_current_schemas(payload, timeout)
    return draft._post_validated(payload, token, timeout)


def verify(job_id, product_id, expectations, token, timeout=60):
    if not draft.JOB_ID.fullmatch(job_id) or not azure._PRODUCT_ID.fullmatch(product_id):
        raise ValueError("invalid plan job or product id")
    status = read_status(job_id, token, timeout)
    result = dict(status)
    if status.get("jobStatus") != "completed" or status.get("jobResult") not in {"succeeded", "failed"}:
        return result
    tree = setup.get_tree(product_id, token, timeout)
    for expectation in expectations:
        row = setup.resource(tree, expectation["selector"]["resource"])
        for key, expected_hash in expectation["fieldHashes"].items():
            if digest(normalize_numbers(row.get(key))) != expected_hash:
                raise ValueError(f"plan read-back mismatch: {expectation['selector']['resource']}.{key}")
    result.update({"targetType": "draft", "planConfigurationVerified": True, "imageCapabilitiesVerified": False,
                   "jobValidationPassed": status.get("jobResult") == "succeeded"})
    if status.get("jobResult") == "failed":
        result["reviewRequired"] = "Fields were saved, but the configure job failed business validation; supply a valid VM image before publication."
    return result


def normalize_numbers(value):
    """Azure may return reservation savings 10.0 for an input of 10."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [normalize_numbers(item) for item in value]
    if isinstance(value, dict):
        return {key: normalize_numbers(item) for key, item in value.items()}
    return value


def status_diagnostics(errors):
    """Classify known backend prerequisites without retaining messages or instances.

    Unknown errors always prevent the draft-saved/image-required exception. The
    wrapper and every leaf must identify only the VM technical image prerequisite.
    """
    codes, issues = set(), set()

    def visit(row, parent_resource=None):
        if not isinstance(row, dict):
            issues.add("UNKNOWN_VALIDATION_ERROR")
            return False
        code = row.get("code", "")
        if isinstance(code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,99}", code):
            codes.add(code)
        resource_id = row.get("resourceId")
        resource = resource_id.split("/", 1)[0] if isinstance(resource_id, str) else parent_resource
        message = row.get("message", "")
        if not isinstance(message, str):
            message = ""
        children = row.get("details") or []
        if isinstance(children, list) and children:
            results = [visit(child, resource) for child in children]
            wrapper = (code == "badRequest" and message == "Invalid resource."
                       and resource == "virtual-machine-plan-technical-configuration")
            if not wrapper:
                issues.add("UNKNOWN_VALIDATION_ERROR")
            return wrapper and all(results)
        if children:
            issues.add("UNKNOWN_VALIDATION_ERROR")
            return False
        reason = "UNKNOWN_VALIDATION_ERROR"
        if code == "businessValidationError":
            if re.fullmatch(r"This plan image type .+ requires at least one .+ image\.?", message):
                reason = "VM_IMAGE_REQUIRED"
            elif (message.startswith("Each image type in this plan must have at least one ")
                  and message.endswith("remove the empty image type.")):
                reason = "EMPTY_VM_IMAGE_TYPE"
        elif code == "badRequest" and re.fullmatch(r"One of the SkuIds should match plan Id .+", message):
            reason = "SKU_ID_MUST_MATCH_PLAN_ID"
        issues.add(reason)
        return (reason in {"VM_IMAGE_REQUIRED", "EMPTY_VM_IMAGE_TYPE"}
                and resource == "virtual-machine-plan-technical-configuration")

    results = [visit(row) for row in errors] if isinstance(errors, list) else []
    if not isinstance(errors, list):
        issues.add("UNKNOWN_VALIDATION_ERROR")
    return {"errorCodes": sorted(codes), "validationIssues": sorted(issues),
            "onlyImagePrerequisitesFailed": bool(results) and all(results)}


def read_status(job_id, token, timeout=60):
    """Return failed job state and safe error codes, never raw error messages/instances."""
    if not draft.JOB_ID.fullmatch(job_id):
        raise ValueError("invalid plan job id")
    request = urllib.request.Request(azure.API_BASE + f"/configure/{job_id}/status?" +
                                     urllib.parse.urlencode({"$version": azure.API_VERSION}),
                                     headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    try:
        with urllib.request.build_opener(azure._NoRedirect()).open(request, timeout=timeout) as response:
            raw = json.load(response)
    except Exception:
        # Reads are idempotent: a transport failure is retryable, unlike a write.
        raise StatusReadError("could not read plan job status") from None
    if not isinstance(raw, dict) or raw.get("jobStatus") not in {"notStarted", "running", "completed"}:
        raise ValueError("invalid plan job status response")
    result = {k: raw.get(k) for k in ("jobStatus", "jobResult")}
    if raw.get("errors"):
        result.update(status_diagnostics(raw["errors"]))
    return result
