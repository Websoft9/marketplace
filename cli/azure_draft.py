"""Create a new VMLab VM product and English listing in draft only."""

from __future__ import annotations

import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import azure_market as azure
from .offer import (DATA, SPECIAL_CASES, branding_values, edition_values,
                    format_template, is_community_version, load_special_cases, read_json,
                    select_vendor, version_values)

TEMPLATE = DATA / "templates" / "azure-ami-vmlab.json"
SCHEMA_BASE = "https://schema.mp.microsoft.com/schema/"
OFFER_ID = re.compile(r"[a-z0-9]{8}")
JOB_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
PLATFORM = "azure-vmlab"

# English VM listing field map, the Azure counterpart of the AWS adapter's
# FIELD_SPECS. Partner Center fixes the title at 200 characters and forbids
# emoji; the 2026-11-01 listing schema constrains only title. 150/256/5,000 are
# the Marketplace listing limits for the search summary, short and long
# description, not values in the VM-specific schema.
LISTING_FIELDS = {
    "title": {"max": 200, "noEmoji": True},
    "searchResultSummary": {"max": 150},
    "shortDescription": {"max": 256},
    "description": {"max": 5000},
}
# The renderer emits only these block tags. Azure also supports b/i/br/ol, but
# authored copy stays inside the rendered set so unsupported markup is caught
# locally instead of reaching the page as literal text.
DESCRIPTION_TAGS = {"h3", "p", "ul", "li"}
EMOJI = re.compile("[\U0001F000-\U0001FAFF\uFE0F]")
HTML_TAG = re.compile(r"</?([a-zA-Z][a-zA-Z0-9]*)")


def schema(kind):
    return f"{SCHEMA_BASE}{kind}/{azure.API_VERSION}"


def build(item: dict, offer_id: str, vendor_path: Path = DATA / "vendor.json",
          template_path: Path = TEMPLATE, version_options: list[str] | None = None,
          websoft9_version: str = "", special_cases_path: Path = SPECIAL_CASES) -> dict:
    if not OFFER_ID.fullmatch(offer_id):
        raise ValueError("offer id must be exactly 8 lowercase letters or digits")
    for field in ("id", "trademark", "summary", "overview"):
        if not isinstance(item.get(field), str) or not item[field].strip():
            raise ValueError(f"catalog.{field} must be non-empty text")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", item["id"]):
        raise ValueError("invalid application id")
    _, vendor = select_vendor(read_json(vendor_path), "vmlab")
    template = read_json(template_path)
    if (template.get("schemaVersion") != 1 or template.get("templateId") != "azure-ami-copy-v1"
            or template.get("platform") != "azure"
            or template.get("namespaces") != ["catalog", "branding", "versions", "vendor", "editions"]
            or template.get("vendorId") != "vmlab"):
        raise ValueError("unsupported Azure copy template")
    catalog = dict(item)
    # Published product_en.json uses Contentful/GraphQL names; local catalogs
    # use canonical lowercase fields. Explicit canonical values take precedence.
    if "hasenterprise" not in catalog and "hasEnterprise" in catalog:
        catalog["hasenterprise"] = catalog["hasEnterprise"]
    if "usecases" not in catalog and "useCases" in catalog:
        catalog["usecases"] = catalog["useCases"]
    if "relatedApps" not in catalog and "relatedAppsCollection" in catalog:
        collection = catalog["relatedAppsCollection"]
        if not isinstance(collection, dict) or not isinstance(collection.get("items"), list):
            raise ValueError("catalog.relatedAppsCollection must contain items")
        related = collection["items"]
        if any(not isinstance(value, dict) or not isinstance(value.get("trademark"), str) for value in related):
            raise ValueError("catalog.relatedAppsCollection items require trademarks")
        catalog["relatedApps"] = [value["trademark"] for value in related]
    for field in ("usecases", "relatedApps"):
        catalog.setdefault(field, [])
        if not isinstance(catalog[field], list) or any(not isinstance(value, str) for value in catalog[field]):
            raise ValueError(f"catalog.{field} must be a text array")
    special_cases = load_special_cases(special_cases_path)
    options = [str(value).strip() for value in (version_options or [])
               if str(value).strip() and str(value).strip().casefold() != "latest" and is_community_version(value)]
    versions = version_values(item["id"], options[0] if options else "", options, special_cases)
    versions["included"] = versions["selection"] or versions["choice"]
    platform_version = str(websoft9_version).strip()
    if platform_version.casefold() == "latest" or not is_community_version(platform_version):
        platform_version = ""
    # Keep the platform's complete release (e.g. 2.2.8), unlike app display versions.
    versions["websoft9Spaced"] = f" {platform_version}" if platform_version else ""
    roots = {"catalog": catalog, "vendor": vendor, "versions": versions,
             "branding": branding_values(catalog, special_cases), "editions": edition_values(catalog, special_cases)}
    copy = template["listingCopy"]
    text = lambda value: format_template(value, roots)
    description = []
    for section in copy["descriptionSections"]:
        if (set(section) - {"heading", "text", "items", "afterText"}
                or "heading" not in section or not ({"text", "items"} & set(section))):
            raise ValueError("invalid Azure description section")
        heading = text(section["heading"])
        if set(section) == {"heading", "text"} and not text(section["text"]).strip():
            continue
        if heading:
            description.append(f"<h3>{html.escape(heading)}</h3>")
        if "text" in section:
            description.append(f"<p>{html.escape(text(section['text']))}</p>")
        if "items" in section:
            if not isinstance(section["items"], list) or not section["items"]:
                raise ValueError("Azure description items must be a non-empty array")
            description.append("<ul>" + "".join(f"<li>{html.escape(text(value))}</li>" for value in section["items"]) + "</ul>")
        if "afterText" in section:
            description.append(f"<p>{html.escape(text(section['afterText']))}</p>")
    listing = {
        "$schema": schema("listing"),
        "resourceName": "newListing",
        "product": {"resourceName": "newProduct"},
        "kind": "azureVM",
        "languageId": "en-us",
        "title": text(copy["name"]),
        "searchResultSummary": text(copy["searchResultsSummary"]),
        "shortDescription": text(copy["shortDescription"]),
        "description": "\n".join(description),
        "generalLinks": [{"displayText": text(link["text"]), "link": text(link["url"])}
                         for link in copy["usefulLinks"]],
        "privacyPolicyLink": text(copy["privacyPolicyUrl"]),
        "globalSupportWebsite": text(copy["supportWebsite"]),
    }
    payload = {"$schema": schema("configure"), "resources": [
        {"$schema": schema("product"), "resourceName": "newProduct",
         "identity": {"externalId": offer_id}, "type": "azureVirtualMachine",
          "alias": text(template["offerAlias"])}, listing,
    ]}
    validate_payload(payload)
    return payload


def validate_payload(payload):
    """Closed allowlist: no submission, price, image, audience or lifecycle writes."""
    if set(payload) != {"$schema", "resources"} or payload["$schema"] != schema("configure"):
        raise ValueError("invalid configure document")
    resources = payload["resources"]
    if not isinstance(resources, list) or len(resources) != 2:
        raise ValueError("draft creation requires only product and listing")
    product, listing = resources
    if (set(product) != {"$schema", "resourceName", "identity", "type", "alias"}
            or product["$schema"] != schema("product") or product["resourceName"] != "newProduct"
            or product["type"] != "azureVirtualMachine" or set(product["identity"]) != {"externalId"}
            or not OFFER_ID.fullmatch(product["identity"]["externalId"])):
        raise ValueError("invalid new VM product")
    allowed = {"$schema", "resourceName", "product", "kind", "languageId", "title",
               "searchResultSummary", "shortDescription", "description", "generalLinks",
               "privacyPolicyLink", "globalSupportWebsite"}
    if (set(listing) != allowed or listing["$schema"] != schema("listing")
            or listing["resourceName"] != "newListing" or listing["product"] != {"resourceName": "newProduct"}
            or listing["kind"] != "azureVM" or listing["languageId"] != "en-us"):
        raise ValueError("invalid new English VM listing")
    if not isinstance(product["alias"], str) or not 1 <= len(product["alias"]) <= 120:
        raise ValueError("product alias must contain 1–120 characters")
    validate_listing(listing)


def validate_listing(listing):
    """Apply the VM listing field map, rendering and link contract."""
    for field, spec in LISTING_FIELDS.items():
        value = listing.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"listing.{field} must be non-empty text")
        if len(value) > spec["max"]:
            raise ValueError(f"listing.{field} exceeds {spec['max']} characters")
        if spec.get("noEmoji") and EMOJI.search(value):
            raise ValueError(f"listing.{field} must not contain emoji")
    unsupported = {tag.casefold() for tag in HTML_TAG.findall(listing["description"])} - DESCRIPTION_TAGS
    if unsupported:
        raise ValueError("listing.description contains unsupported HTML: " + ", ".join(sorted(unsupported)))
    for field in ("privacyPolicyLink", "globalSupportWebsite"):
        validate_url(listing[field])
    for link in listing["generalLinks"]:
        if set(link) != {"displayText", "link"} or not link["displayText"]:
            raise ValueError("invalid general link")
        validate_url(link["link"])


def validate_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password or parsed.query:
        raise ValueError("listing links must be unsigned HTTPS URLs without credentials")


def preflight(token, offer_id, timeout=60):
    """Prove configured publisher against existing live products; refuse collisions."""
    seller = azure._seller_products(token, timeout, None, PLATFORM)
    public = azure._public_codes(timeout, None, PLATFORM)
    anchors = sorted(set(seller) & public)
    if not anchors:
        raise ValueError("VMLab account ownership could not be verified")
    if azure._live_product(anchors[0], seller[anchors[0]], token, timeout, PLATFORM, None) is None:
        raise ValueError("VMLab account ownership could not be verified")
    matches = azure._pages(azure.API_BASE + "/product",
                           {"externalID": offer_id, "$version": azure.API_VERSION},
                           "value", "@nextLink", timeout=timeout, token=token,
                           context="Check new offer id")
    if matches:
        raise ValueError("offer id already exists; refusing to update or duplicate it")


def post_configure(payload, token, timeout=60):
    validate_payload(payload)
    return _post_validated(payload, token, timeout)


def _post_validated(payload, token, timeout=60):
    """Shared no-retry transport; callers must apply their own closed allowlist."""
    request = urllib.request.Request(
        azure.API_BASE + "/configure?" + urllib.parse.urlencode({"$version": azure.API_VERSION}),
        data=json.dumps(payload).encode(), method="POST",
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                 "Accept": "application/json"},
    )
    # No automatic POST retry: a timeout can mean the server already created the offer.
    try:
        with urllib.request.build_opener(azure._NoRedirect()).open(request, timeout=timeout) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        code = error.code
        error.close()
        raise ValueError(f"draft configure failed (HTTP {code}); no automatic retry; inspect account before resubmitting") from None
    except Exception:
        raise ValueError("draft configure outcome is uncertain; no retry; inspect account before resubmitting") from None
    if not isinstance(result, dict) or not JOB_ID.fullmatch(str(result.get("jobId", ""))):
        raise ValueError("configure returned no usable job id; inspect account before resubmitting")
    return {key: result.get(key) for key in ("jobId", "jobStatus", "jobResult")}


def inspect_job(job_id, offer_id, token, expected_payload=None, timeout=60):
    if not JOB_ID.fullmatch(job_id) or not OFFER_ID.fullmatch(offer_id):
        raise ValueError("invalid job or offer id")
    query = "?" + urllib.parse.urlencode({"$version": azure.API_VERSION})
    status = azure._request_json(azure.API_BASE + f"/configure/{job_id}/status" + query,
                                 timeout=timeout, token=token, context="Draft job status")
    result = {key: status.get(key) for key in ("jobStatus", "jobResult")}
    if status.get("errors"):
        raise ValueError("draft job reported errors; inspect Partner Center")
    if status.get("jobStatus") != "completed" or status.get("jobResult") != "succeeded":
        return result
    detail = azure._request_json(azure.API_BASE + f"/configure/{job_id}" + query,
                                 timeout=timeout, token=token, context="Draft job detail")
    products = [r for r in detail.get("resources", []) if r.get("type") == "azureVirtualMachine"
                and r.get("identity") == {"externalId": offer_id}]
    if len(products) != 1 or not azure._PRODUCT_ID.fullmatch(str(products[0].get("id", ""))):
        raise ValueError("draft job did not return the requested VM product")
    product_id = products[0]["id"]
    tree = azure._request_json(azure.API_BASE + "/resource-tree/" + product_id + "?" +
                               urllib.parse.urlencode({"targetType": "draft", "$version": azure.API_VERSION}),
                               timeout=timeout, token=token, context="Verify saved draft")
    if tree.get("root") != product_id or tree.get("target") != {"targetType": "draft"}:
        raise ValueError("read-back is not the requested draft")
    listings = [r for r in tree.get("resources", []) if r.get("kind") == "azureVM"
                and r.get("languageId") == "en-us" and r.get("product") == product_id]
    if len(listings) != 1:
        raise ValueError("saved draft has no unambiguous English listing")
    if expected_payload is not None:
        expected = expected_payload["resources"][1]
        keys = set(expected) - {"$schema", "product", "resourceName"}
        if any(listings[0].get(k) != expected[k] for k in keys):
            raise ValueError("saved listing does not match submitted copy")
    result.update({"productId": product_id, "targetType": "draft", "listingVerified": True,
                   "title": listings[0].get("title"), "offerId": offer_id})
    return result
