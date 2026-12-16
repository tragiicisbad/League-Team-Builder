import copy
import json
import subprocess
import unittest
from unittest.mock import patch

from team.devhub.scripts import report


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((report.ROOT / "templates/example.json").read_text())

    def test_members_and_push(self):
        for name, uid in report.TEAM.items():
            with patch.object(report, "gh", side_effect=[dict(login=name, id=uid), dict(permissions={"push": True})]):
                self.assertEqual(report.identity(), name)
        for user in [dict(login="cxal-dev", id=123), dict(login="unknown", id=342302315),
                     dict(login="70xrightt", id=342302315)]:
            with patch.object(report, "gh", side_effect=[user, dict(permissions={"push": False})]):
                with self.assertRaises(ValueError):
                    report.identity()

    def test_schema(self):
        self.assertTrue(report.validate(self.data))
        for change in [dict(approval=True), dict(version=True), dict(version=2), dict(percent=100),
                       dict(stage="Released"), dict(event="pr"), dict(percent=90), dict(note="<b>"),
                       dict(note="password: fake"), dict(note="x"*301), dict(at="2026-02-30T00:00:00Z"),
                       dict(agent=""), dict(developer="someone"), dict(claim="../../private")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                report.validate({**self.data, **change})

    def test_compare_and_swap(self):
        calls = []

        def gh(path, payload=None):
            if payload is None:
                return {"object": {"sha": "second" if calls else "first"}}
            calls.append(copy.deepcopy(payload["variables"]["input"]))
            if len(calls) == 1:
                raise subprocess.CalledProcessError(1, "gh")
            return {"data": {"createCommitOnBranch": {"commit": {"oid": "third", "signature": {"isValid": True}}}}}

        with patch.object(report, "identity", return_value=self.data["developer"]), patch.object(report, "gh", gh):
            self.assertEqual(report.publish(self.data), "third")
        self.assertEqual([c["expectedHeadOid"] for c in calls], ["first", "second"])
        self.assertEqual(calls[0]["fileChanges"], calls[1]["fileChanges"])
        self.assertEqual(calls[0]["branch"]["branchName"], "devhub-reports-v1")
        with patch.object(report, "identity", return_value="cxal-dev"), self.assertRaises(ValueError):
            report.publish(self.data)

    def signed(self, login="70xrightt", parent=report.ANCHOR):
        data = dict(self.data, developer=login)
        return {"sha": "a"*40, "author": {"login": login, "id": report.TEAM[login]},
                "committer": {"id": 19864447}, "parents": [{"sha": parent}],
                "commit": {"verification": {"verified": True},
                           "message": "DevHub v1 " + data["claim"] + "\n\n" + report.encode(data).decode()}}

    def test_signed_identity_and_claim(self):
        for login in report.TEAM:
            self.assertEqual(report.verified_report(self.signed(login))["developer"], login)
        for field, value in [("author", None), ("committer", None), ("parents", []),
                             ("author", {"login": "cxal-dev", "id": report.TEAM["70xrightt"]})]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.verified_report({**self.signed(), field: value})
        bad = self.signed()
        bad["commit"]["message"] = bad["commit"]["message"].replace(self.data["claim"], "wrong-01", 1)
        with self.assertRaises(ValueError):
            report.verified_report(bad)
        bad = self.signed()
        bad["commit"]["verification"]["verified"] = False
        with self.assertRaises(ValueError):
            report.verified_report(bad)

    def test_remote_audit(self):
        tip = {"object": {"sha": "a"*40}}
        raw = report.encode(self.data)
        with patch.object(report, "git"), patch.object(report, "gh", side_effect=[tip, [self.signed()]]), \
                patch.object(subprocess, "check_output", return_value=raw):
            report.audit_remote()
        duplicate = self.signed()
        duplicate["sha"] = "b"*40
        for page, contents in [([], raw), ([duplicate], raw), ([self.signed()], b"{}"),
                               ([self.signed(parent="b"*40), duplicate], raw)]:
            with self.assertRaises(ValueError), patch.object(report, "git"), \
                    patch.object(report, "gh", side_effect=[tip, page]), \
                    patch.object(subprocess, "check_output", return_value=contents):
                report.audit_remote()
