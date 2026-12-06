"""Authored release-slot to existing Plan ID mappings, never submission history."""

from __future__ import annotations

import re
from collections import Counter

from .offer import ROOT, read_json

MAPPINGS = ROOT / "config/azure-plan-mappings.json"
SLOT = re.compile(r"standard|release-(?:[2-9]|[1-9][0-9]+)")
PLAN_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,49}")


def slot_id(index):
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        raise ValueError("release slot index must be a non-negative integer")
    return "standard" if index == 0 else f"release-{index + 1}"


def configuration():
    document = read_json(MAPPINGS)
    if (not isinstance(document, dict) or document.get("schemaVersion") != 1
            or not isinstance(document.get("offers"), dict)):
        raise ValueError("config/azure-plan-mappings.json requires schemaVersion 1 and offers")
    for offer_id, config in document["offers"].items():
        if (not isinstance(offer_id, str) or not PLAN_ID.fullmatch(offer_id)
                or not isinstance(config, dict) or set(config) != {"app", "slots"}
                or not isinstance(config["app"], str) or not config["app"]
                or not isinstance(config["slots"], dict)
                or any(not isinstance(slot, str) or not SLOT.fullmatch(slot)
                       or not isinstance(plan, str) or not PLAN_ID.fullmatch(plan)
                       for slot, plan in config["slots"].items())):
            raise ValueError("config/azure-plan-mappings.json contains an invalid offer mapping")
    return document


def match(tree, app, generated, offer_id):
    """Match source-order slots by exact ID; never guess from names or sorting."""
    config = configuration()["offers"].get(offer_id)
    existing = [row for row in tree["resources"] if row.get("$schema", "").split("/")[-2] == "plan"]
    identities = [row.get("identity", {}).get("externalId") for row in existing]
    counts = Counter(identities)
    slots = config["slots"] if config else {}
    desired = [(rendered, slots.get(rendered["id"], rendered["id"])) for rendered in generated]
    destinations = Counter(plan_id for _, plan_id in desired)
    assignments = []
    report = {"expectedPlanCount": len(generated), "existingPlanCount": len(existing),
              "updatedPlans": [], "missingPlans": [], "surplusPlans": [], "unmappedPlans": [],
              "skippedPlans": [], "structureAdjustmentRequired": False, "automaticCreation": False,
              "automaticDeletion": False, "noExplicitVersions": not bool(generated)}
    for rendered, plan_id in desired:
        entry = {"slot": rendered["id"], "planId": plan_id, "version": rendered["version"]}
        if config and config["app"] != app:
            report["skippedPlans"].append({**entry, "reason": "mapping-app-mismatch"})
        elif destinations[plan_id] > 1 or counts[plan_id] > 1:
            report["skippedPlans"].append({**entry, "reason": "ambiguous-plan-mapping"})
        elif counts[plan_id] == 0:
            report["missingPlans"].append(entry)
        else:
            current = next(row for row in existing if row["identity"]["externalId"] == plan_id)
            assignments.append((rendered, current))
            report["updatedPlans"].append(entry)
    used = {plan["identity"]["externalId"] for _, plan in assignments}
    if generated:
        surplus = {plan_id for slot, plan_id in slots.items() if slot not in {row["id"] for row in generated}}
        for plan_id in identities:
            if plan_id in used:
                continue
            if len(assignments) == len(generated) or plan_id in surplus or (isinstance(plan_id, str) and SLOT.fullmatch(plan_id)
                                     and plan_id not in {row["id"] for row in generated}):
                report["surplusPlans"].append(plan_id)
            else:
                report["unmappedPlans"].append(plan_id)
        report["structureAdjustmentRequired"] = bool(
            report["missingPlans"] or report["surplusPlans"] or report["unmappedPlans"] or report["skippedPlans"])
    return assignments, report
