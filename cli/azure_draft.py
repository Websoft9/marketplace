"""Create a new VMLab VM product and English listing in draft only."""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import azure_market as azure
from . import os_catalog
from .offer import (DATA, SPECIAL_CASES, branding_values, console_values, edition_values,
                    format_template, is_community_version, load_special_cases,
                    multi_version_enabled, read_json, select_vendor, split_offer_label,
                    version_values)

TEMPLATE = DATA / "templates" / "azure-ami-vmlab.json"
CATALOG_FALLBACKS = DATA / "azure-catalog-fallbacks.json"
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
# Plan picker copy: name is the label customers choose (200), summary is the
# Marketplace line for that plan (150), description is the Azure Portal plan
# details and is unbounded. Same Marketplace limits, not schema values.
PLAN_FIELDS = {
    "name": {"max": 200},
    "summary": {"max": 150},
    "description": {"max": None},
}
# Bundled components are rendered as facts, but the shared plan sentence already
# names these runtime pieces and never repeats the application itself.
TEMPLATE_COMPONENTS = {"nginx", "docker", "docker engine", "docker compose"}
# The renderer emits bold headings and these block tags. Azure also supports i/br, but
# authored copy stays inside the rendered set so unsupported markup is caught
# locally instead of reaching the page as literal text.
DESCRIPTION_TAGS = {"b", "p", "ul", "ol", "li"}
EMOJI = re.compile("[\U0001F000-\U0001FAFF\uFE0F]")
HTML_TAG = re.compile(r"</?([a-zA-Z][a-zA-Z0-9]*)")
STYLE_APOSTROPHE = re.compile(r"\b([A-Za-z]+)(['\u2019])(s|t|re|ve|ll|d|m)\b")
CONTRACTIONS = {
    "what's": "what is", "it's": "it is", "that's": "that is", "there's": "there is",
    "here's": "here is", "let's": "let us", "don't": "do not", "doesn't": "does not",
    "isn't": "is not", "aren't": "are not", "wasn't": "was not", "can't": "cannot",
    "won't": "will not", "you're": "you are", "we're": "we are", "they're": "they are",
    "i'm": "I am", "you'll": "you will", "we'll": "we will", "you've": "you have",
    "we've": "we have", "you'd": "you would", "we'd": "we would",
}


def schema(kind):
    return f"{SCHEMA_BASE}{kind}/{azure.API_VERSION}"


def copy_style_warnings(value):
    """Suggest full forms instead of contractions and possessives."""
    issues = []
    for match in STYLE_APOSTROPHE.finditer(value):
        phrase = match.group(0)
        normalized = phrase.casefold().replace("\u2019", "'")
        if normalized in CONTRACTIONS:
            issues.append(f'"{phrase}" -> "{CONTRACTIONS[normalized]}"')
        elif normalized.endswith("'s"):
            issues.append(f'possessive "{phrase}" -> rewrite as "the ... of ..." or use a plural/attributive form')
        else:
            issues.append(f'"{phrase}" -> use the full form')
    return issues


def warn_copy_style(values):
    """Warn, never fail: rendered text is HTML-escaped, so apostrophes become entities."""
    seen = set()
    for value in values:
        for issue in copy_style_warnings(value):
            if issue not in seen:
                seen.add(issue)
                print(f"warning: copy uses {issue}; prefer wording without apostrophes", file=sys.stderr)


def os_values(template):
    """Resolve OS copy from the technical OS type and an explicit authored release."""
    source = template.get("os")
    if not isinstance(source, dict) or set(source) != {"version", "suffix"}:
        raise ValueError("template.os requires version and suffix")
    version, suffix = source["version"], source["suffix"]
    if not isinstance(version, str) or not re.fullmatch(os_catalog.CATALOG["versionPattern"], version):
        raise ValueError("template.os.version must be an explicit numeric release")
    if not isinstance(suffix, str) or suffix != suffix.strip():
        raise ValueError("template.os.suffix must be trimmed text")
    technical = template.get("planConfiguration", {}).get("operatingSystem", {})
    family = next((entry for entry in os_catalog.CATALOG["families"] if entry["id"] == technical.get("type")), None)
    if family is None:
        raise ValueError("template technical OS type is not in the OS catalog")
    name = family["display"]
    return {"name": name, "version": version, "suffix": suffix,
            "display": " ".join(part for part in (name, version, suffix) if part)}


def variant_branding(values: dict, label: str) -> dict:
    """Apply a non-OS offer label to public title branding only.

    Azure operating systems are plan/image facts, not copy labels. Rejecting an
    OS label here prevents a caller from rewriting an Azure VM title as if the
    image could be changed. Body copy keeps the catalog trademark; the offer
    alias is labeled separately.
    """
    if str(label).strip().casefold() in {"", "base", "none", "remove label"}:
        return values
    os_label, others = split_offer_label(label)
    if os_label:
        raise ValueError("Azure VMLab copy supports non-OS labels only; operating-system labels are not supported")
    trademark = str(values.get("titleTrademark") or "").strip()
    for part in others:
        if part.casefold() not in trademark.casefold():
            trademark = f"{trademark} {part}".strip()
    return {**values, "titleTrademark": trademark}


def variant_text(value: str, trademark: str, label: str) -> str:
    """Insert one non-OS label after a trademark; leave unrelated copy unchanged."""
    if str(label).strip().casefold() in {"", "base", "none", "remove label"}:
        return value
    os_label, others = split_offer_label(label)
    if os_label:
        raise ValueError("Azure VMLab copy supports non-OS labels only; operating-system labels are not supported")
    if not others:
        return value
    if not trademark or trademark not in value:
        raise ValueError(f"label target does not contain trademark {trademark!r}")
    return value.replace(trademark, trademark + "".join(f" {part}" for part in others), 1)


def template_context(item: dict, vendor_path: Path = DATA / "vendor.json",
                     template_path: Path = TEMPLATE, version_options: list[str] | None = None,
                     websoft9_version: str = "", special_cases_path: Path = SPECIAL_CASES,
                     label: str = "") -> tuple[dict, dict]:
    """Shared application context for offer copy and individual plan copy."""
    fallbacks = read_json(CATALOG_FALLBACKS)
    if fallbacks.get("schemaVersion") != 1 or not isinstance(fallbacks.get("apps"), dict):
        raise ValueError("unsupported Azure catalog fallback document")
    fallback = fallbacks["apps"].get(item.get("id"), {})
    if fallback:
        if (set(fallback) - {"overview", "sources", "reviewedAt"}
                or not isinstance(fallback.get("overview"), str) or not fallback["overview"].strip()
                or not isinstance(fallback.get("sources"), list) or not fallback["sources"]):
            raise ValueError("Azure catalog fallback requires reviewed overview and sources")
        for source in fallback["sources"]:
            validate_url(source)
        item = dict(item)
        if item.get("overview") is None or item.get("overview") == "":
            item["overview"] = fallback["overview"]
    template = read_json(template_path)
    required = ("id", "trademark", "overview")
    if "{catalog.summary" in json.dumps(template):
        required += ("summary",)
    for field in required:
        if not isinstance(item.get(field), str) or not item[field].strip():
            raise ValueError(f"catalog.{field} must be non-empty text")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", item["id"]):
        raise ValueError("invalid application id")
    _, vendor = select_vendor(read_json(vendor_path), "vmlab")
    if (template.get("schemaVersion") != 1 or template.get("templateId") != "azure-ami-copy-v1"
            or template.get("platform") != "azure"
            or template.get("namespaces") != ["catalog", "branding", "versions", "vendor", "editions",
                                              "console", "os", "planConfiguration"]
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
        if catalog[field] is None:
            catalog[field] = []
        if not isinstance(catalog[field], list) or any(not isinstance(value, str) for value in catalog[field]):
            raise ValueError(f"catalog.{field} must be a text array")
    if "BundledComponents" not in catalog and "bundledComponents" in catalog:
        catalog["BundledComponents"] = catalog["bundledComponents"]
    if catalog.get("BundledComponents") is None:
        catalog["BundledComponents"] = []
    bundled = catalog["BundledComponents"]
    if not isinstance(bundled, list) or any(not isinstance(value, str) for value in bundled):
        raise ValueError("catalog.BundledComponents must be a text array")
    trademark = catalog["trademark"].strip().casefold()
    # Facts only: the plan sentence names Nginx and Docker Compose itself and
    # never repeats the application, so keep those out of the rendered list.
    catalog["BundledComponents"] = list(dict.fromkeys(
        value.strip() for value in bundled
        if value.strip() and value.strip().casefold() != trademark
        and value.strip().casefold() not in TEMPLATE_COMPONENTS
    ))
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
             "branding": branding_values(catalog, special_cases), "editions": edition_values(catalog, special_cases),
             "console": console_values(catalog, special_cases),
              "os": os_values(template), "planConfiguration": template["planConfiguration"]}
    if label:
        roots["branding"] = variant_branding(roots["branding"], label)
    return template, roots


def build(item: dict, offer_id: str, vendor_path: Path = DATA / "vendor.json",
          template_path: Path = TEMPLATE, version_options: list[str] | None = None,
          websoft9_version: str = "", special_cases_path: Path = SPECIAL_CASES,
          label: str = "") -> dict:
    if not OFFER_ID.fullmatch(offer_id):
        raise ValueError("offer id must be exactly 8 lowercase letters or digits")
    template, roots = template_context(item, vendor_path, template_path, version_options,
                                       websoft9_version, special_cases_path, label)
    copy = template["listingCopy"]
    text = lambda value: format_template(value, roots)
    description = []
    rendered = []
    for section in copy["descriptionSections"]:
        if (set(section) - {"heading", "text", "items", "afterText", "ordered"}
                or "heading" not in section or not ({"text", "items"} & set(section))):
            raise ValueError("invalid Azure description section")
        ordered = section.get("ordered", False)
        if not isinstance(ordered, bool) or (ordered and "items" not in section):
            raise ValueError("Azure description ordered flag requires an items array")
        heading = text(section["heading"])
        rendered.append(heading)
        if set(section) == {"heading", "text"} and not text(section["text"]).strip():
            continue
        if heading:
            description.append(f"<p><b>{html.escape(heading)}</b></p>")
        if "text" in section:
            body = text(section["text"])
            rendered.append(body)
            description.append(f"<p>{html.escape(body)}</p>")
        if "items" in section:
            if not isinstance(section["items"], list) or not section["items"]:
                raise ValueError("Azure description items must be a non-empty array")
            items = [text(value) for value in section["items"]]
            rendered.extend(items)
            tag = "ol" if ordered else "ul"
            description.append(f"<{tag}>" + "".join(f"<li>{html.escape(value)}</li>" for value in items) + f"</{tag}>")
        if "afterText" in section:
            after = text(section["afterText"])
            rendered.append(after)
            description.append(f"<p>{html.escape(after)}</p>")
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
    if len(listing["searchResultSummary"]) > LISTING_FIELDS["searchResultSummary"]["max"] and copy.get("searchResultsSummaryFallback"):
        listing["searchResultSummary"] = text(copy["searchResultsSummaryFallback"])
    rendered.extend([listing["title"], listing["searchResultSummary"], listing["shortDescription"],
                     *(link["displayText"] for link in listing["generalLinks"])])
    warn_copy_style(rendered)
    payload = {"$schema": schema("configure"), "resources": [
        {"$schema": schema("product"), "resourceName": "newProduct",
         "identity": {"externalId": offer_id}, "type": "azureVirtualMachine",
          "alias": variant_text(text(template["offerAlias"]), roots["catalog"]["trademark"], label)}, listing,
    ]}
    validate_payload(payload)
    return payload


def validate_plan_listing(listing):
    for field, spec in PLAN_FIELDS.items():
        value = listing.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"plan.{field} must be non-empty text")
        if spec["max"] and len(value) > spec["max"]:
            raise ValueError(f"plan.{field} exceeds {spec['max']} characters")
        if re.search(r"\{(?:catalog|branding|versions|editions|console|vendor|os|planConfiguration)\.", value):
            raise ValueError(f"plan.{field} contains unrendered placeholders")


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
    from .azure_draft_setup import validate_current_schemas
    validate_current_schemas(payload, timeout)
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
