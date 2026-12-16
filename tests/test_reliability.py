"""Exercise the real HTTP adapters against simulated provider and queue responses."""

import json
from copy import deepcopy
from pathlib import Path
from threading import Event
from unittest import TestCase
from unittest.mock import Mock
from urllib.parse import urlsplit

import requests

from worker.durable import AmbiguousWrite, Database, run_one
from worker.freelancehunt import Bid, Client, InvalidResponse, Project, parse

SAMPLES = json.loads(
    (Path(__file__).parent / "fixtures/freelancehunt.json").read_text()
)
PRIVATE = "sensitive-response-marker"


def reply(body, status=200, delay=0):
    result = Mock(status_code=status, headers={"Retry-After": str(delay)})
    result.json.return_value = body
    return result


class QueueTransport:
    """Stateful PostgREST double, including failures after a simulated commit."""

    def __init__(self):
        self.job = {
            "id": "j",
            "owner_id": "u",
            "payload": {"manual": True},
            "attempts": 0,
            "status": "queued",
        }
        self.expired = False
        self.calls = []
        self.before = {}
        self.drop_after = None
        self.rows = {}
        self.delay = 0

    def __call__(self, method, url, json, **kwargs):
        name = urlsplit(url).path.split("/")[-1]
        self.calls.append(name)
        if name in self.before:
            outcome = self.before[name]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        job = self.job
        if name == "claim_job":
            if job["status"] != "queued" and not (
                job["status"] == "running" and self.expired
            ):
                return reply([])
            self.expired = False
            job["attempts"] += 1
            job["status"] = "running"
            result = [deepcopy(job)]
        elif name == "sync_accounts":
            return reply([{"freelancer_id": 401, "manual_allowed": True}])
        else:
            if (
                job["status"] != "running"
                or self.expired
                or json["attempt"] != job["attempts"]
            ):
                return reply([] if name == "finish_job" else False)
            if name == "save_page":
                for record in json["records"]:
                    self.rows[(record["project_id"], record.get("bid_id"))] = record
                job["payload"]["cursor"] = json["checkpoint"]
                result = True
            elif name == "retry_poll":
                self.delay = json["delay_seconds"]
                job["status"] = "queued"
                result = True
            elif name == "finish_job":
                job["error_code"] = json["failure_code"]
                job["status"] = "failed" if job["error_code"] else "completed"
                result = [deepcopy(job)]
            else:
                raise AssertionError(name)
        if name == self.drop_after:
            self.drop_after = None
            raise requests.ReadTimeout(PRIVATE)
        return reply(result)


class Reliability(TestCase):
    def setUp(self):
        self.queue = QueueTransport()
        self.wait = Mock()
        self.api = Client(
            "https://example.invalid/v2", "private-provider-token", self.wait
        )
        self.api.session.get = Mock(side_effect=self.provider)

    def provider(self, url, **kwargs):
        if url.endswith("/my/profile"):
            return reply({"data": {"id": 401, "type": "freelancer", "attributes": {}}})
        if url.endswith("/my/bids"):
            return reply(
                {"data": [SAMPLES["bid"]], "links": {"self": "/my/bids", "next": "?page[number]=2"}}
            )
        raise AssertionError("unexpected provider path")

    def simulate_completion(self):
        # Queue-only tests inject a parsed end, never a made-up terminal HTTP response.
        real_page = self.api.page

        def page(path, number, *args):
            if path == "/my/bids" and number == 1:
                return real_page(path, number, *args)
            self.assertIn((path, number), (("/my/bids", 2), ("/projects", 1)))
            return [], None

        self.api.page = page

    def cycle(self):
        db = Database("https://db.invalid", "sb_secret_marker", self.wait)
        db.session.request = self.queue
        return run_one(db, self.api, Event())

    def test_network_read_requeues_then_completes(self):
        self.simulate_completion()
        self.queue.before["sync_accounts"] = requests.Timeout(PRIVATE)
        self.assertEqual(self.cycle(), "retry")
        self.assertEqual(self.queue.job["status"], "queued")
        self.assertEqual(self.queue.delay, 10)
        self.queue.before.clear()
        self.assertEqual(self.cycle(), "completed")
        self.assertEqual(self.queue.job["attempts"], 2)

    def test_rate_limit(self):
        self.queue.before["save_page"] = reply({}, 429, 120)
        self.assertEqual(self.cycle(), "retry")
        self.assertEqual(self.queue.delay, 120)
        self.assertEqual(self.queue.job["status"], "queued")
        self.assertEqual(self.queue.calls.count("save_page"), 1)
        self.assertFalse(self.queue.rows)

    def test_server_failure_bounded(self):
        self.queue.before["sync_accounts"] = reply({}, 503)
        for delay in [10, 100]:
            self.assertEqual(self.cycle(), "retry")
            self.assertEqual(self.queue.delay, delay)
        self.assertEqual(self.cycle(), "retry_exhausted")
        self.assertEqual(self.queue.job["status"], "failed")
        self.assertEqual(self.queue.job["attempts"], 3)
        self.assertEqual(self.queue.calls.count("sync_accounts"), 9)
        self.assertEqual([c.args[0] for c in self.wait.call_args_list], [1, 2] * 3)

    def test_credentials_and_permissions(self):
        for status, code in [
            (401, "provider_credentials"),
            (403, "provider_permission"),
        ]:
            with self.subTest(status=status):
                self.queue = QueueTransport()
                self.api.session.get = Mock(
                    return_value=reply({"message": PRIVATE}, status)
                )
                self.assertEqual(self.cycle(), code)
                self.assertEqual(self.queue.job["status"], "failed")
                self.assertEqual(self.queue.job["error_code"], code)
                self.assertEqual(self.api.session.get.call_count, 1)

    def test_rejected_save_and_sanitized_logs(self):
        for status, code in [
            (401, "database_credentials"),
            (403, "database_permission"),
            (404, "database_schema"),
            (400, "database_error"),
        ]:
            with self.subTest(status=status):
                self.queue = QueueTransport()
                body = {
                    "code": "PGRST202" if status == 404 else "other",
                    "message": PRIVATE,
                    "Authorization": "Bearer private-provider-token",
                }
                self.queue.before["save_page"] = reply(body, status)
                with self.assertLogs("worker", level="INFO") as logs:
                    self.assertEqual(self.cycle(), code)
                self.assertEqual(self.queue.job["status"], "failed")
                self.assertEqual(self.queue.job["error_code"], code)
                self.assertIn(code, str(logs.output))
                for marker in (
                    PRIVATE,
                    "Authorization",
                    "Bearer",
                    "private-provider-token",
                    "sb_secret_marker",
                    "Example proposal",
                ):
                    self.assertNotIn(marker, str(logs.output))

    def test_invalid_first_page_never_saves(self):
        for data in ([], [SAMPLES["bid"]]):
            with self.subTest(empty=not data):
                self.queue = QueueTransport()
                self.api.session.get.side_effect = [
                    reply({"data": {"id": 401, "type": "freelancer", "attributes": {}}}),
                    reply({"data": data}),
                ]
                self.assertEqual(self.cycle(), "invalid_response")
                self.assertNotIn("save_page", self.queue.calls)
                self.assertNotIn("cursor", self.queue.job["payload"])
                self.assertEqual(self.queue.job["status"], "failed")

    def test_unverified_terminal_keeps_last_committed_page(self):
        self.api.session.get.side_effect = [
            reply({"data": {"id": 401, "type": "freelancer", "attributes": {}}}),
            reply({"data": [SAMPLES["bid"]], "links": {"self": "/my/bids", "next": "?page[number]=2"}}),
            reply({"data": [], "links": {"next": None}}),
        ]
        self.assertEqual(self.cycle(), "invalid_response")
        self.assertEqual(self.queue.job["status"], "failed")
        self.assertEqual(self.queue.job["error_code"], "invalid_response")
        self.assertEqual(self.queue.calls.count("save_page"), 1)
        self.assertEqual(
            self.queue.job["payload"]["cursor"], {"phase": "mine", "page": 2}
        )

    def test_invalid_response_terminates(self):
        self.api.session.get = Mock(
            side_effect=[
                reply({"data": {"id": 401, "type": "freelancer", "attributes": {}}}),
                reply({"data": [{"attributes": PRIVATE}]}),
            ]
        )
        with self.assertLogs("worker", level="INFO") as logs:
            self.assertEqual(self.cycle(), "invalid_response")
        self.assertEqual(self.queue.job["status"], "failed")
        self.assertNotIn(PRIVATE, str(logs.output))

    def test_checkpoint_after_lost_write_and_restart(self):
        self.simulate_completion()
        self.queue.drop_after = "save_page"
        with self.assertRaises(AmbiguousWrite):
            self.cycle()
        self.assertEqual(self.queue.job["status"], "running")
        self.assertEqual(self.queue.calls.count("save_page"), 1)
        self.assertEqual(
            self.queue.job["payload"]["cursor"], {"phase": "mine", "page": 2}
        )
        self.assertEqual(self.cycle(), "idle")
        self.queue.expired = True
        self.assertEqual(self.cycle(), "completed")
        self.assertEqual(self.queue.job["attempts"], 2)
        self.assertEqual(len(self.queue.rows), 1)
        self.assertEqual(
            sum(
                c.args[0].endswith("/my/bids")
                for c in self.api.session.get.call_args_list
            ),
            1,
        )

    def test_unconfirmed_finish_or_retry_never_replayed(self):
        self.simulate_completion()
        for operation, status in [
            ("finish_job", "completed"),
            ("retry_poll", "queued"),
        ]:
            with self.subTest(operation=operation):
                self.queue = QueueTransport()
                self.queue.drop_after = operation
                if operation == "retry_poll":
                    self.queue.before["sync_accounts"] = reply({}, 429, 60)
                with self.assertRaises(AmbiguousWrite):
                    self.cycle()
                self.assertEqual(self.queue.job["status"], status)
                self.assertEqual(self.queue.calls.count(operation), 1)

    def test_lost_claim_is_not_reissued(self):
        self.simulate_completion()
        self.queue.drop_after = "claim_job"
        with self.assertRaises(AmbiguousWrite):
            self.cycle()
        self.assertEqual(self.queue.calls, ["claim_job"])
        self.assertEqual(self.queue.job["status"], "running")
        self.assertEqual(self.cycle(), "idle")
        self.queue.expired = True
        self.assertEqual(self.cycle(), "completed")
        self.assertEqual(self.queue.job["attempts"], 2)

    def test_permission_on_competitor_page_is_not_empty_success(self):
        self.queue.job["payload"]["cursor"] = {
            "phase": "bids",
            "ids": [101],
            "resume": {"phase": "done"},
        }
        self.api.session.get.side_effect = [
            reply({"data": {"id": 401, "type": "freelancer", "attributes": {}}}),
            reply({}, 403),
        ]
        self.assertEqual(self.cycle(), "provider_permission")
        self.assertEqual(self.queue.job["status"], "failed")
        self.assertFalse(self.queue.rows)

    def test_retry_rpc_missing_becomes_terminal(self):
        self.queue.before["sync_accounts"] = reply({}, 503)
        self.queue.before["retry_poll"] = reply({"code": "PGRST202"}, 404)
        self.assertEqual(self.cycle(), "database_schema")
        self.assertEqual(self.queue.job["status"], "failed")

    def test_gateway_failure_during_write_keeps_lease(self):
        self.queue.before["save_page"] = reply({}, 502)
        with self.assertRaises(AmbiguousWrite):
            self.cycle()
        self.assertEqual(self.queue.calls.count("save_page"), 1)
        self.assertEqual(self.queue.job["status"], "running")
        self.assertNotIn("finish_job", self.queue.calls)


class Shapes(TestCase):
    def test_json_api_resource_type_is_required(self):
        for key, model in (("project", Project), ("bid", Bid)):
            item = deepcopy(SAMPLES[key])
            item.pop("type")
            with self.subTest(resource=key), self.assertRaises(InvalidResponse):
                parse(model, item)

        bid = deepcopy(SAMPLES["bid"])
        bid["attributes"]["project"].pop("type")
        with self.assertRaises(InvalidResponse):
            parse(Bid, bid)

        bid = deepcopy(SAMPLES["bid"])
        bid["attributes"]["freelancer"].pop("type")
        with self.assertRaises(InvalidResponse):
            parse(Bid, bid)

        project = deepcopy(SAMPLES["project"])
        project["attributes"]["employer"].pop("type")
        with self.assertRaises(InvalidResponse):
            parse(Project, project)

    def test_nested_budgets_and_identity(self):
        project = parse(Project, SAMPLES["project"]).row()
        self.assertEqual(
            (project["budget"], project["currency"], project["client_id"]),
            (2000, "UAH", 201),
        )
        bid = parse(Bid, SAMPLES["bid"])
        own = bid.row(401)
        self.assertEqual((own["price"], own["bid_currency"]), (18000, "UAH"))
        self.assertNotIn("competitor_id", own)
        self.assertEqual(bid.row(402, 101)["competitor_id"], 401)
        with self.assertRaises(InvalidResponse):
            bid.row(402)

    def test_missing_optional_values(self):
        project = deepcopy(SAMPLES["project"])
        project["attributes"].update(budget=None, employer=None, description=" ")
        row = parse(Project, project).row()
        self.assertNotIn("client_id", row)
        self.assertNotIn("budget", row)
        self.assertIsNone(row["description"])
        bid = deepcopy(SAMPLES["bid"])
        bid["attributes"]["freelancer"] = None
        self.assertIsNone(parse(Bid, bid).row(401, 101))

    def test_documented_ruble_currency_is_supported(self):
        item = deepcopy(SAMPLES["bid"])
        item["attributes"]["budget"] = {"amount": 1500, "currency": "RUB"}
        row = parse(Bid, item).row(401)
        self.assertEqual((row["price"], row["bid_currency"]), (1500, "RUB"))

    def test_unknown_money_is_not_coerced(self):
        for amount, currency in [
            ("100", "UAH"),
            (True, "USD"),
            (1.234, "EUR"),
            (-1, "UAH"),
            (1, "unknown"),
            (1, None),
        ]:
            for model, key in [(Bid, "bid"), (Project, "project")]:
                item = deepcopy(SAMPLES[key])
                item["attributes"]["budget"] = {"amount": amount, "currency": currency}
                with self.assertRaises(InvalidResponse):
                    parse(model, item)
