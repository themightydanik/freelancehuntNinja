import json
from unittest import TestCase

from worker.inspect import inspect_api


PROFILE = {
    "id": 401,
    "type": "freelancer",
    "attributes": {"login": "private-login", "first_name": "Private"},
}
BID = {
    "id": 301,
    "type": "bid",
    "attributes": {
        "budget": {"amount": 18000, "currency": "UAH"},
        "comment": "private proposal text",
        "freelancer": {"id": 401, "type": "freelancer", "login": "private-login"},
        "project": {"id": 101, "type": "project", "name": "private project title"},
    },
}


class Api:
    def __init__(self, bids=None):
        self.bids = [BID] if bids is None else bids
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        if path == "/my/profile":
            return {"data": PROFILE}
        if path == "/my/bids":
            return {
                "data": self.bids,
                "links": {"self": "/v2/my/bids?page[number]=1", "next": None},
            }
        raise AssertionError("unexpected endpoint")


class InspectTests(TestCase):
    def test_inspects_profile_and_own_bids_without_values(self):
        api = Api()
        report = inspect_api(api)
        encoded = json.dumps(report)
        self.assertTrue(report["profile"]["parse_ok"])
        self.assertTrue(report["my_bids"]["parse_ok"])
        self.assertEqual(report["my_bids"]["page_count"], 1)
        self.assertEqual(report["my_bids"]["usable_own_bid_count"], 1)
        self.assertEqual(report["my_bids"]["next_state"], "null")
        self.assertEqual(
            api.calls,
            [("/my/profile", None), ("/my/bids", {"page[number]": 1})],
        )
        private_values = (
            "private-login", "Private", "private proposal text",
            "private project title", "401", "18000",
        )
        for private in private_values:
            self.assertNotIn(private, encoded)

    def test_reports_budget_validation_reason_without_values(self):
        invalid = json.loads(json.dumps(BID))
        invalid["attributes"]["budget"]["currency"] = "EUR"
        report = inspect_api(Api([invalid]))
        self.assertEqual(
            report["my_bids"]["budget_validation_failures"],
            {"currency:literal_error": 1},
        )
        self.assertNotIn("EUR", json.dumps(report))

    def test_reports_nested_schema_mismatch_without_values(self):
        malformed = json.loads(json.dumps(BID))
        malformed["attributes"]["project"].pop("type")
        report = inspect_api(Api([malformed]))
        self.assertTrue(report["profile"]["parse_ok"])
        self.assertFalse(report["my_bids"]["parse_ok"])
        self.assertNotIn("private project title", json.dumps(report))
