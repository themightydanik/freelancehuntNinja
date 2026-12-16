"""PostgREST calls use the server apikey only. No retries of ambiguous writes."""

import logging
import os
from urllib.parse import urlsplit

import requests

from .freelancehunt import Client, Denied, InvalidResponse, Transient
from .sync import step

log = logging.getLogger(__name__)


class DatabaseError(Exception):
    pass


class LeaseLost(Exception):
    pass


class Database:
    def __init__(self, url, key):
        if urlsplit(url).scheme != "https" or not key.startswith("sb_secret_"):
            raise ValueError("configuration")
        self.url = url.rstrip("/") + "/rest/v1/"
        self.session = requests.Session()
        self.session.headers.update({"apikey": key})

    def request(self, path, data=None):
        try:
            res = self.session.request(
                "GET" if data is None else "POST",
                self.url + path,
                json=data,
                timeout=(5, 20),
                allow_redirects=False,
            )
            if res.status_code != 200:
                raise DatabaseError
            return res.json()
        except (requests.RequestException, ValueError):
            raise DatabaseError from None

    def rpc(self, name, **args):
        return self.request("rpc/" + name, args)


def configured():
    return (
        Database(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"]),
        Client(
            os.getenv("FREELANCEHUNT_API_URL", "https://api.freelancehunt.com/v2"),
            os.environ["FREELANCEHUNT_TOKEN"],
        ),
    )


def run_one(db, api, stop, on_claim=None):
    jobs = db.rpc("claim_job")
    if not jobs:
        return "idle"
    job = jobs[0]
    if on_claim:
        on_claim()
    lease = {"job_id": job["id"], "attempt": job["attempts"]}
    payload = job["payload"]
    cursor = payload.get("cursor", {})
    failure = None
    log.info("claimed attempt=%d", job["attempts"])
    try:
        bindings = db.request(
            f"sync_accounts?owner_id=eq.{job['owner_id']}&select=freelancer_id,manual_allowed"
        )
        if not bindings or (
            payload.get("manual") and not bindings[0]["manual_allowed"]
        ):
            raise Denied
        account = bindings[0]["freelancer_id"]
        if api.profile() != account:
            raise Denied
        while cursor.get("phase") != "done":
            if stop.is_set():
                return "stopping"  # expire and reclaim the last durable checkpoint
            if not payload.get("manual"):
                settings = db.request(
                    f"monitoring?owner_id=eq.{job['owner_id']}&select=enabled"
                )
                if not settings or not settings[0]["enabled"]:
                    raise Denied
            rows, cursor, omitted = step(
                api, account, payload.get("categories", []), cursor
            )
            if not db.rpc(
                "save_page",
                **lease,
                account_id=account,
                records=rows,
                checkpoint=cursor,
                omitted=omitted,
            ):
                raise LeaseLost
            log.info("page_saved records=%d skipped=%d", len(rows), omitted)
    except Transient as exc:
        if job["attempts"] < 3:
            if not db.rpc(
                "retry_poll",
                **lease,
                delay_seconds=max(exc.delay, 10 ** job["attempts"]),
            ):
                raise LeaseLost from None
            return "retry"
        failure = "retry_exhausted"
    except Denied:
        failure = "access_denied"
    except (InvalidResponse, ValueError):
        failure = "invalid_response"
    if not db.rpc("finish_job", **lease, failure_code=failure):
        raise LeaseLost
    return failure or "completed"
