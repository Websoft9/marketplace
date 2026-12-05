from __future__ import annotations

import base64
import copy
import json
import unittest
from unittest import mock

from cli.azure_submission_state import GitHubState


class GitHubStateTests(unittest.TestCase):
    def state(self):
        with mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": "example/marketplace", "GITHUB_TOKEN": "private-token"}):
            return GitHubState()

    def test_preinitialized_branch_cas_and_only_hash_metadata(self):
        document = {"schemaVersion": 1, "platform": "azure-vmlab", "offers": {}}
        raw = {"encoding": "base64", "sha": "before", "content": base64.b64encode(json.dumps(document).encode()).decode()}
        state = self.state()
        with mock.patch.object(state, "request", side_effect=[raw, {"content": {"sha": "after"}}]) as request:
            self.assertEqual(state.load(), {})
            record = {"planHash": "a" * 64, "requestState": "prepared-outcome-unknown"}
            state.save("graylog", record)
            payload = request.call_args.args[1]
            self.assertEqual(payload["sha"], "before")
            self.assertEqual(payload["branch"], "marketplace-azure-state")
            self.assertEqual(json.loads(base64.b64decode(payload["content"]))["offers"]["graylog"], [record])
            self.assertEqual(state.sha, "after")
            self.assertNotIn("private-token", json.dumps(payload))

    def test_conflicting_write_does_not_advance_local_state(self):
        state = self.state()
        state.document = {"schemaVersion": 1, "platform": "azure-vmlab", "offers": {}}
        state.sha = "before"
        before = copy.deepcopy(state.document)
        with mock.patch.object(state, "request", side_effect=ValueError("conflict")) as request:
            with self.assertRaises(ValueError):
                state.save("neo4j", {"planHash": "a" * 64})
            request.assert_called_once()
            self.assertEqual(state.document, before)
            self.assertEqual(state.sha, "before")

    def test_invalid_or_missing_state_is_not_implicitly_initialized(self):
        state = self.state()
        with mock.patch.object(state, "request", return_value={"encoding": "none", "sha": "bad", "content": ""}):
            with self.assertRaisesRegex(ValueError, "invalid durable"):
                state.load()
        with mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": "example/marketplace", "GITHUB_TOKEN": "private-token",
                                            "AZURE_VMLAB_STATE_BRANCH": "main"}):
            with self.assertRaisesRegex(ValueError, "dedicated"):
                GitHubState()
