"""Published-offer plan selection. Exclusions never change platform lifecycle."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime

from . import azure_plan_mapping, os_catalog
from .offer import branding_values, digest, load_special_cases


POLICY_VERSION = 2
EVIDENCE_KEY = "_planSelectionTrees"
RETIRED = {"deprecated", "deleted", "decommissioned", "notAvailable", "stopSold", "stopped"}


def version_order_key(version):
    """Numeric dotted/date release stems descend; equal/unknown stems stay stable."""
    match = re.match(r"[vV]?(\d+(?:[.-]\d+)*)", version)
    if not match:
        return (0, ())
    numbers = list(map(int, re.split(r"[.-]", match[1])))
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return (1, tuple(numbers))


def order_versions(versions):
    return sorted(versions, key=version_order_key, reverse=True)


def ordered_plans(generated):
    """Rank processing slots, not existing Plan IDs; never mutate renderer output."""
    ordered = sorted(generated, key=lambda row: version_order_key(row["version"]), reverse=True)
    return [{**rendered, "id": azure_plan_mapping.slot_id(index)}
            for index, rendered in enumerate(ordered)]


def assignment_hash(report):
    """Bind actions/identities/versions, not mutable old copy or ranking metadata."""
    return digest({"policyVersion": POLICY_VERSION, "planWritesAllowed": report.get("planWritesAllowed"),
                   "actions": {action: [{key: entry[key] for key in ("slot", "version", "planId")}
                                        for entry in report.get(action, [])]
                               for action in ("updatedPlans", "createdPlans")}})


def kind(row):
    return row.get("$schema", "").split("/")[-2]


def contains_os(value):
    """Recognize full OS names in SKU slugs, including ubuntu22 / windows-server2022."""
    return bool(os_catalog.families(value))


def created(row):
    # Optional backend metadata only. Never substitute submission or modified time.
    value = row.get("created")
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result if result.tzinfo is not None else None
    except ValueError:
        return None


def newest(candidates):
    drafts = [row for row in candidates if row["status"] == "draft"]
    pool = drafts or candidates
    if len(pool) == 1:
        return pool[0]
    if not pool or any(row["created"] is None for row in pool):
        return None
    latest = max(row["created"] for row in pool)
    winners = [row for row in pool if row["created"] == latest]
    return winners[0] if len(winners) == 1 else None


def title_version(name, item, title_names=()):
    # Existing plans may have been authored with a reviewed titleTrademark
    # (for example Document DB) while current templates use the catalog
    # trademark. Accept both so a wording change does not orphan the plan.
    names = {item["id"], item["trademark"], *title_names}
    values = set()
    for app in names:
        if not app:
            continue
        expression = r"(?<![a-z0-9])" + re.escape(app) + r"[\s_-]*(?:v(?:ersion)?[\s_-]*)?(\d+(?:\.\d+)*)(?![a-z0-9.])"
        for match in re.finditer(expression, name, re.IGNORECASE):
            values.add(tuple(int(part) for part in match[1].split(".")))
    return next(iter(values)) if len(values) == 1 else None


def version_score(candidate, rendered):
    match = re.match(r"\d+(?:\.\d+)*", rendered["version"])
    target = tuple(map(int, match[0].split("."))) if match else None
    actual = candidate["titleVersion"]
    if not target or not actual:
        return 0
    if actual == target:
        return 2
    return int(actual[:min(len(actual), len(target))] == target[:min(len(actual), len(target))])


def select(tree, item, generated, title_names=()):
    generated = ordered_plans(generated)
    # A reviewed titleTrademark is an offer-title identity, not only cosmetic
    # copy: older plans may still carry it, so match both branded and current
    # catalog-trademark names instead of creating duplicates.
    title_names = {*title_names, branding_values(item, load_special_cases())["titleTrademark"]}
    plans = [row for row in tree["resources"] if kind(row) == "plan"]
    report = {"policyVersion": POLICY_VERSION, "planWritesAllowed": True,
              "expectedPlanCount": len(generated), "existingPlanCount": len(plans),
              "versionOrder": [row["version"] for row in generated],
              "updatedPlans": [], "createdPlans": [], "missingPlans": [], "surplusPlans": [],
              "unmappedPlans": [], "skippedPlans": [], "excludedPlans": [], "candidates": [],
              "structureAdjustmentRequired": False, "automaticCreation": True,
              "automaticDeletion": False, "noExplicitVersions": not bool(generated)}
    evidence = tree.get(EVIDENCE_KEY)
    if not evidence:
        report.update(planWritesAllowed=False, structureAdjustmentRequired=bool(generated),
                      selectionWarning="publication-evidence-unavailable; no plans updated or created")
        return [], [], report
    all_trees = [tree, *evidence.values()]
    counts = Counter(row.get("identity", {}).get("externalId") for row in plans)
    candidates = []
    for plan in plans:
        external = plan.get("identity", {}).get("externalId")
        ref = plan.get("id")
        reason = None
        names, sku_ids, states, audiences = [], [external or ""], [], []
        snapshots = []
        for snapshot in all_trees:
            matches = [row for row in snapshot["resources"] if kind(row) == "plan"
                       and row.get("identity", {}).get("externalId") == external]
            for matched in matches:
                snapshots.append(matched)
                states.append(matched.get("lifecycleState"))
                names.append(matched.get("alias", ""))
                for child in snapshot["resources"]:
                    if child.get("plan") != matched.get("id"):
                        continue
                    if kind(child) == "plan-listing":
                        names.append(child.get("name", ""))
                    elif kind(child) == "virtual-machine-plan-technical-configuration":
                        sku_ids.extend(sku.get("skuId", "") for sku in child.get("skus", []))
                    elif kind(child) == "price-and-availability-plan":
                        audiences.append(child.get("audience"))
        if not isinstance(external, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,49}", external) or not ref or counts[external] != 1:
            reason = "invalid-or-duplicate-plan-identity"
        elif any(name.strip().casefold().startswith("lts") for name in names):
            reason = "lts-name"
        elif any(state in RETIRED for state in states):
            reason = "retired-plan"
        elif any(contains_os(sku) for sku in sku_ids):
            reason = "os-in-sku-id"
        elif not audiences or any(audience != "public" for audience in audiences):
            reason = "non-public-or-unknown-audience"
        if reason:
            report["excludedPlans"].append({"planId": external, "reason": reason})
            continue
        status = next((target for target in ("live", "preview") if any(
            kind(row) == "plan" and row.get("identity", {}).get("externalId") == external
            for row in evidence.get(target, {}).get("resources", []))), "draft")
        listings = [row for row in tree["resources"] if kind(row) == "plan-listing" and row.get("plan") == ref
                    and row.get("languageId") == "en-us" and row.get("kind") == "azureVM-plan"]
        if len(listings) != 1:
            report["excludedPlans"].append({"planId": external, "reason": "incomplete-plan-listing"})
            continue
        dates = {date for row in snapshots if (date := created(row)) is not None}
        date = next(iter(dates)) if len(dates) == 1 else None
        candidate = {"plan": plan, "planId": external, "status": status, "created": date,
                     "name": listings[0]["name"],
                     "titleVersion": title_version(listings[0]["name"], item, title_names)}
        candidates.append(candidate)
        report["candidates"].append({"planId": external, "status": status,
                                     "created": date.isoformat() if date else None,
                                     "createdSource": "plan.created" if date else "unavailable"})
    assigned, blocked, used, unavailable = {}, set(), set(), set()
    # Reserve strong matches globally before weaker series matches or fallback.
    for score in (2, 1):
        eligible = {index: [row for row in candidates if row["planId"] not in used | unavailable
                            and version_score(row, rendered) == score]
                    for index, rendered in enumerate(generated) if index not in assigned and index not in blocked}
        destinations = Counter(row["planId"] for options in eligible.values() for row in options)
        for index, rendered in enumerate(generated):
            if index in assigned or index in blocked:
                continue
            options = eligible[index]
            if not options:
                continue
            ambiguous = any(destinations[row["planId"]] > 1 for row in options)
            chosen = None if ambiguous else newest(options)
            if chosen:
                assigned[index] = (chosen, "exact-version" if score == 2 else "version-series")
                used.add(chosen["planId"])
            else:
                blocked.add(index)
                unavailable.update(row["planId"] for row in options)
    for index, rendered in enumerate(generated):
        if index in assigned or index in blocked:
            continue
        pool = [row for row in candidates if row["planId"] not in used | unavailable]
        if pool:
            chosen = newest(pool)
            if chosen:
                assigned[index] = (chosen, "draft-first-newest-fallback")
                used.add(chosen["planId"])
            else:
                blocked.add(index)
                unavailable.update(row["planId"] for row in pool)
        elif unavailable:
            blocked.add(index)
    updates, additions = [], []
    # Reserve IDs from every snapshot, including retired/excluded plans. The
    # label is an immutable identity, not a version or a promise of primacy.
    existing_ids = {row["identity"]["externalId"] for snapshot in all_trees for row in snapshot["resources"]
                    if kind(row) == "plan" and isinstance(row.get("identity", {}).get("externalId"), str)}
    existing_count = max(len(plans), len(existing_ids))
    for index, rendered in enumerate(generated):
        entry = {"slot": rendered["id"], "version": rendered["version"]}
        if index in assigned:
            candidate, reason = assigned[index]
            entry.update(planId=candidate["planId"], reason=reason, status=candidate["status"],
                         previousName=candidate["name"], imageVersionVerified=False)
            report["updatedPlans"].append(entry)
            updates.append((rendered, candidate["plan"]))
        elif index in blocked:
            report["skippedPlans"].append({**entry, "planId": None, "reason": "ambiguous-version-or-creation-time"})
        else:
            external = next(azure_plan_mapping.slot_id(number) for number in range(len(existing_ids) + 1)
                            if azure_plan_mapping.slot_id(number) not in existing_ids)
            entry["planId"] = external
            if existing_count + len(additions) >= 100:
                report["skippedPlans"].append({**entry, "reason": "new-plan-capacity"})
            else:
                report["createdPlans"].append({**entry, "imageRequired": True})
                additions.append((rendered, external))
                existing_ids.add(external)
    report["surplusPlans"] = [row["planId"] for row in candidates if row["planId"] not in used]
    for key in ("candidates", "excludedPlans"):
        report[key].sort(key=lambda row: row["planId"] or "")
    report["surplusPlans"].sort()
    report["structureAdjustmentRequired"] = bool(report["skippedPlans"])
    return updates, additions, report
