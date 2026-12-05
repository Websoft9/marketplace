"""Durable, fail-closed submission state; only identities and hashes are stored."""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import urllib.parse
import urllib.request

from . import azure_market as azure


class GitHubState:
    """One pre-initialized state file on a dedicated branch, updated with CAS."""

    def __init__(self):
        self.repository = os.environ.get("GITHUB_REPOSITORY", "")
        self.branch = os.environ.get("AZURE_VMLAB_STATE_BRANCH", "marketplace-azure-state")
        self.token = os.environ.get("GITHUB_TOKEN", "")
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repository)
                or not re.fullmatch(r"[A-Za-z0-9_-]+", self.branch)
                or self.branch in {"main", "master"} or not self.token):
            raise ValueError("GitHub Azure state requires repository, token and a dedicated state branch")
        self.url = f"https://api.github.com/repos/{self.repository}/contents/azure-vmlab-state.json"
        self.document = None
        self.sha = None

    def request(self, method, data=None):
        url = self.url + ("?" + urllib.parse.urlencode({"ref": self.branch}) if method == "GET" else "")
        request = urllib.request.Request(url, method=method,
                                        data=json.dumps(data).encode() if data is not None else None,
                                        headers={"Authorization": "Bearer " + self.token,
                                                 "Accept": "application/vnd.github+json", "Content-Type": "application/json"})
        try:
            # State writes are not retried. An uncertain CAS outcome stops before
            # any marketplace POST and will be inspected on the next invocation.
            with urllib.request.build_opener(azure._NoRedirect()).open(request, timeout=60) as response:
                return json.load(response)
        except Exception:
            raise ValueError("GitHub Azure state unavailable or conflicting; no automatic retry. "
                             "Initialize/inspect the dedicated state branch; never recreate lost history.") from None

    def load(self):
        raw = self.request("GET")
        try:
            document = json.loads(base64.b64decode(raw["content"]).decode())
            if (raw.get("encoding") != "base64" or not isinstance(raw.get("sha"), str)
                    or document.get("schemaVersion") != 1 or document.get("platform") != "azure-vmlab"
                    or not isinstance(document.get("offers"), dict)):
                raise ValueError("invalid state")
            for offer, records in document["offers"].items():
                if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", offer) or not isinstance(records, list):
                    raise ValueError("invalid offer history")
                for record in records:
                    if (not isinstance(record, dict) or record.get("offerId") != offer
                            or not azure._PRODUCT_ID.fullmatch(str(record.get("productId", "")))
                            or not re.fullmatch(r"[0-9a-f]{64}", str(record.get("planHash", "")))
                            or record.get("requestState") not in {"prepared-outcome-unknown", "accepted", "not-submitted"}):
                        raise ValueError("invalid request history")
        except (ValueError, KeyError, TypeError):
            raise ValueError("invalid durable Azure state; inspect the state branch") from None
        self.document, self.sha = document, raw["sha"]
        return copy.deepcopy(document["offers"])

    def save(self, offer, record):
        if self.document is None:
            self.load()
        document = copy.deepcopy(self.document)
        document["offers"].setdefault(offer, []).append(copy.deepcopy(record))
        response = self.request("PUT", {"branch": self.branch, "sha": self.sha,
                                      "message": f"Azure submission state: {offer}",
                                      "content": base64.b64encode(json.dumps(document, sort_keys=True).encode()).decode()})
        try:
            sha = response["content"]["sha"]
            if not isinstance(sha, str):
                raise ValueError("missing sha")
        except (KeyError, TypeError, ValueError):
            raise ValueError("durable state write outcome unknown; inspect state before another submission") from None
        self.document, self.sha = document, sha
