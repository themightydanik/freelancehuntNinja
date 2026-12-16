import threading
from unittest import TestCase
from unittest.mock import Mock

import requests

from worker.durable import Database, DatabaseError, LeaseLost, run_one
from worker.freelancehunt import (
    Bid,
    Client,
    InvalidResponse,
    Missing,
    Project,
    Transient,
)
from worker.sync import step


def response(data, code=200, links=None):
    res = Mock(status_code=code, headers={})
    res.json.return_value = {
        "data": data,
        "links": ({"self": "/projects", **links} if isinstance(links, dict) else links),
    }
    return res


project = {
    "id": 11,
    "type": "project",
    "attributes": {
        "name": "Example",
        "employer": {"id": 5, "type": "employer", "login": "Client"},
    },
}
own = {
    "id": 31,
    "type": "bid",
    "attributes": {
        "project": {"id": 11, "type": "project", "name": "Example"},
        "budget": {"amount": 100, "currency": "UAH"},
    },
}
other = {
    "id": 32,
    "type": "bid",
    "attributes": {
        "freelancer": {"id": 45, "type": "freelancer", "login": "Other"}
    },
}


class ApiTests(TestCase):
    def setUp(self):
        self.wait = Mock()
        self.api = Client("https://api.invalid/v2", "private", self.wait)
        self.get = Mock()
        self.api.session.get = self.get

    def test_profile_requires_freelancer_resource_type(self):
        self.get.return_value = response(
            {"id": 44, "type": "freelancer", "attributes": {}}
        )
        self.assertEqual(self.api.profile(), 44)
        self.get.return_value = response(
            {"id": 44, "type": "employer", "attributes": {}}
        )
        with self.assertRaises(InvalidResponse):
            self.api.profile()

    def test_pagination_and_backoff(self):
        limited = response(None, 429)
        limited.headers = {"Retry-After": "4"}
        self.get.side_effect = [
            limited,
            requests.Timeout("private"),
            response(
                [project], links={"next": "https://else.invalid/?page%5Bnumber%5D=2"}
            ),
            response([project], links={"next": "?page[number]=3"}),
        ]
        rows, nxt = self.api.page("/projects", 1, Project, 86)
        self.assertEqual(rows[0].row()["client_id"], 5)
        self.assertEqual(nxt, 2)
        self.assertEqual(
            [c.args[0] for c in self.wait.call_args_list if c.args[0] >= 1], [4, 2]
        )
        self.assertEqual(self.api.page("/projects", nxt, Project, 86)[1], 3)
        self.assertEqual(self.get.call_args.args[0], "https://api.invalid/v2/projects")
        self.assertEqual(
            self.get.call_args.kwargs["params"],
            {"filter[skill_id]": 86, "page[number]": 2},
        )
        self.assertFalse(self.get.call_args.kwargs["allow_redirects"])

    def test_documented_terminal_signal(self):
        self.get.side_effect = [
            response([project], links={}),
            response([], links={}),
        ]
        rows, nxt = self.api.page("/projects", 1, Project)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(nxt)
        rows, nxt = self.api.page("/projects", 2, Project)
        self.assertEqual(rows, [])
        self.assertIsNone(nxt)

    def test_missing_or_invalid_links_self(self):
        for links in (None, {"self": None}, {"self": ""}, {"self": 2}):
            with self.subTest(links=links):
                self.get.return_value = response([project], links=links)
                with self.assertRaises(InvalidResponse):
                    self.api.page("/projects", 1, Project)

    def test_empty_page_with_promised_continuation_is_invalid(self):
        self.get.return_value = response([], links={"next": "?page[number]=2"})
        with self.assertRaises(InvalidResponse):
            self.api.page("/projects", 1, Project)

    def test_malformed_pagination(self):
        bad_next = [
            False,
            2,
            [],
            {},
            "",
            "not a URL",
            "garbage?page[number]=2",
            "/bad%ZZ?page[number]=2",
            "///?page[number]=2",
            "https://[invalid/?page[number]=2",
            "https://example.invalid:bad/?page[number]=2",
            "?page[number]=2&page[number]=",
            "?page[number]=2&page[number]=2",
            "?page[number]=3",
            "?page[number]=2#fragment",
            "?page[number]=2\n",
        ]
        for links in (
            [],
            "invalid",
            False,
            1,
            *({"self": "/projects", "next": value} for value in bad_next),
        ):
            with self.subTest(links=links):
                self.get.return_value = response([project], links=links)
                with self.assertRaises(InvalidResponse):
                    self.api.page("/projects", 1, Project)

    def test_missing_promised_bid_page(self):
        self.get.return_value = response(None, 404)
        with self.assertRaises(Missing):
            step(
                self.api,
                44,
                [],
                {"phase": "bids", "page": 2, "ids": [11], "resume": {"phase": "done"}},
            )

    def test_bad_page(self):
        self.get.return_value = response([project], links={"next": "?page[number]=1"})
        with self.assertRaises(InvalidResponse):
            self.api.page("/projects", 1, Project)

    def test_bounded_failure(self):
        self.get.side_effect = requests.ConnectionError("private")
        with self.assertRaises(Transient) as caught:
            self.api.profile()
        self.assertNotIn("private", str(caught.exception))
        self.assertEqual(self.get.call_count, 3)

    def test_classification(self):
        self.assertNotIn("competitor_id", Bid.model_validate(own).row(44))
        self.assertEqual(Bid.model_validate(other).row(44, 11)["competitor_id"], 45)
        self.assertNotIn("competitor_id", Bid.model_validate(other).row(45, 11))
        self.assertIsNone(Bid.model_validate(own).row(44, 11))
        with self.assertRaises(InvalidResponse):
            Bid.model_validate(own).row(44, 12)

    def test_missing_project_bids_are_visible_as_skipped(self):
        self.get.return_value = response(None, 404)
        self.assertEqual(
            step(
                self.api,
                44,
                [],
                {"phase": "bids", "ids": [11], "resume": {"phase": "done"}},
            ),
            ([], {"phase": "done"}, 1),
        )


class QueueTests(TestCase):
    def setUp(self):
        self.db = Mock()
        self.api = Client("https://api.invalid/v2", "private", Mock())
        self.get = Mock()
        self.api.session.get = self.get
        self.stop = threading.Event()
        self.job = {
            "id": "j",
            "owner_id": "u",
            "attempts": 1,
            "payload": {"manual": True, "categories": [86]},
        }
        self.db.request.return_value = [{"freelancer_id": 44, "manual_allowed": True}]
        self.saved = []

        def rpc(name, **params):
            if name == "claim_job":
                return [self.job]
            if name == "save_page":
                self.saved.extend(params["records"])
                self.job["payload"]["cursor"] = params["checkpoint"]
            return True

        self.db.rpc.side_effect = rpc

    def run_job(self):
        return run_one(self.db, self.api, self.stop)

    def test_recover_at_page_boundary(self):
        # Stub the parsed page boundary, without assigning terminal semantics to HTTP.
        def stop_after_mine(*args):
            self.stop.set()
            return [Bid.model_validate(own)], None

        self.get.return_value = response({"id": 44, "type": "freelancer", "attributes": {}})
        self.api.page = Mock(side_effect=stop_after_mine)
        self.assertEqual(self.run_job(), "stopping")
        self.job["attempts"] = 2
        self.stop = threading.Event()
        self.get.side_effect = [response({"id": 44, "type": "freelancer", "attributes": {}}), response(project)]
        self.api.page.side_effect = [
            ([Project.model_validate(project)], None),
            ([Bid.model_validate(other)], None),
        ]
        self.assertEqual(self.run_job(), "completed")
        self.assertEqual(len(self.saved), 4)
        self.assertEqual(self.saved[-1]["competitor_id"], 45)
        self.db.rpc.assert_called_with(
            "finish_job", job_id="j", attempt=2, failure_code=None
        )

    def test_account_binding(self):
        self.get.return_value = response({"id": 45, "type": "freelancer", "attributes": {}})
        self.assertEqual(self.run_job(), "access_denied")
        self.assertFalse(self.saved)

    def test_stale(self):
        self.db.rpc.side_effect = [[self.job], False]
        self.get.side_effect = [
            response({"id": 44, "type": "freelancer", "attributes": {}}),
            response([own], links={"next": "?page[number]=2"}),
        ]
        with self.assertRaises(LeaseLost):
            self.run_job()
        self.assertEqual(self.db.rpc.call_count, 2)

    def test_retry_limit(self):
        r = response(None, 429)
        r.headers = {"Retry-After": "120"}
        self.get.return_value = r
        self.assertEqual(self.run_job(), "retry")
        self.db.rpc.assert_called_with(
            "retry_poll", job_id="j", attempt=1, delay_seconds=120
        )
        self.job["attempts"] = 3
        self.assertEqual(self.run_job(), "retry_exhausted")

    def test_redaction(self):
        self.get.side_effect = [response({"id": 44, "type": "freelancer", "attributes": {}}), response([{"secret": "private"}])]
        with self.assertLogs("worker.durable", level="INFO") as logs:
            self.assertEqual(self.run_job(), "invalid_response")
        self.assertNotIn("private", str(logs.output))
        db = Database("https://db.invalid", "sb_secret_placeholder")
        db.session.request = Mock(side_effect=requests.Timeout("private"))
        with self.assertRaises(DatabaseError) as caught:
            db.rpc("claim_job")
        self.assertNotIn("private", str(caught.exception))
