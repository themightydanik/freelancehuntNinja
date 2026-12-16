"""Lease-aware processing. A lost RPC response is never proof of rollback."""

import logging
import os
import time
from urllib.parse import urlsplit

import requests

from .freelancehunt import (
    Client,
    Credentials,
    Denied,
    InvalidResponse,
    Missing,
    ProviderPermission,
    Transient,
    retry_after,
)
from .sync import step

log = logging.getLogger(__name__)


class DatabaseError(Exception):
    code = "database_error"


class DatabaseCredentials(DatabaseError):
    code = "database_credentials"


class DatabasePermission(DatabaseError):
    code = "database_permission"


class SchemaError(DatabaseError):
    code = "database_schema"


class DatabaseResponse(DatabaseError):
    code = "database_response"


class AmbiguousWrite(DatabaseError):
    code = "write_unconfirmed"


class LeaseLost(DatabaseError):
    code = "lease_lost"


def check_response(res, write):
    status = res.status_code
    if status == 401:
        raise DatabaseCredentials
    if status == 403:
        raise DatabasePermission
    if status == 429:
        raise Transient(retry_after(res.headers.get("Retry-After", "")))
    if status == 408 or status >= 500:
        # A proxy may time out after the transaction committed.
        if write:
            raise AmbiguousWrite
        raise Transient(retry_after(res.headers.get("Retry-After", "")))
    if status != 200:
        if 400 <= status < 500:
            try:
                body = res.json()
            except ValueError:
                body = None
            code = body.get("code") if isinstance(body, dict) else None
            if code == "42501":
                raise DatabasePermission
            if code in ("42P01", "42703", "42883", "PGRST202", "PGRST204", "PGRST205"):
                raise SchemaError
            raise DatabaseError
        raise AmbiguousWrite if write else DatabaseResponse
    try:
        return res.json()
    except ValueError:
        raise (AmbiguousWrite if write else DatabaseResponse) from None


class Database:
    def __init__(self, url, key, wait=time.sleep):
        origin = urlsplit(url)
        if (
            origin.scheme != "https"
            or not origin.hostname
            or origin.username
            or origin.query
            or origin.fragment
            or not key.startswith("sb_secret_")
            or not key.isascii()
            or not key.isprintable()
            or not key.removeprefix("sb_secret_").strip()
        ):
            raise ValueError("configuration")
        self.url = url.rstrip("/") + "/rest/v1/"
        self.session = requests.Session()
        self.session.headers.update({"apikey": key})
        self.wait = wait

    def request(self, path, data=None):
        write = data is not None
        for attempt in range(3):
            try:
                try:
                    res = self.session.request(
                        "POST" if write else "GET",
                        self.url + path,
                        json=data,
                        timeout=(5, 20),
                        allow_redirects=False,
                    )
                except requests.ConnectTimeout:
                    # requests guarantees no connection was established.
                    raise Transient(0) from None
                except requests.RequestException:
                    if write:
                        raise AmbiguousWrite from None
                    raise Transient(0) from None
                result = check_response(res, write)
                if not write and (
                    not isinstance(result, list)
                    or any(not isinstance(r, dict) for r in result)
                ):
                    raise DatabaseResponse
                return result
            except Transient as exc:
                delay = max(2**attempt, exc.delay)
                if attempt == 2 or delay > 15:
                    raise
                self.wait(delay)
        raise AssertionError

    def rpc(self, name, **args):
        try:
            result = self.request("rpc/" + name, args)
            if name in ("save_page", "retry_poll"):
                valid = isinstance(result, bool)
            else:
                valid = (
                    isinstance(result, list)
                    and len(result) <= 1
                    and all(isinstance(r, dict) for r in result)
                )
            if not valid:
                raise AmbiguousWrite
            return result
        except DatabaseError as exc:
            log.error("rpc=%s code=%s", name, exc.code)
            raise


def configured():
    return (
        Database(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SECRET_KEY"]),
        Client(
            os.getenv("FREELANCEHUNT_API_URL", "https://api.freelancehunt.com/v2"),
            os.environ["FREELANCEHUNT_TOKEN"],
        ),
    )


def process_pages(db, api, stop, job, lease):
    payload = job["payload"]
    cursor = payload.get("cursor", {})
    bindings = db.request(
        f"sync_accounts?owner_id=eq.{job['owner_id']}&select=freelancer_id,manual_allowed"
    )
    if not bindings or (payload.get("manual") and not bindings[0]["manual_allowed"]):
        raise Denied
    account = bindings[0]["freelancer_id"]
    log.info("fetch phase=profile")
    if api.profile() != account:
        raise Denied
    while cursor.get("phase") != "done":
        if stop.is_set():
            return False
        if not payload.get("manual"):
            settings = db.request(
                f"monitoring?owner_id=eq.{job['owner_id']}&select=enabled"
            )
            if not settings or not settings[0]["enabled"]:
                raise Denied
        phase = cursor.get("phase", "mine")
        if phase not in ("mine", "projects", "detail", "bids"):
            raise InvalidResponse
        log.info("fetch phase=%s", phase)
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
    return True


def defer(db, lease, delay):
    attempt = lease["attempt"]
    if attempt >= 3:
        return "retry_exhausted"
    seconds = max(delay, 10**attempt)
    try:
        if not db.rpc("retry_poll", **lease, delay_seconds=seconds):
            raise LeaseLost
    except (LeaseLost, AmbiguousWrite):
        raise
    except DatabaseError as exc:
        return exc.code
    log.warning("attempt=%d retry_seconds=%d", attempt, seconds)
    return "retry"


def run_one(db, api, stop, on_claim=None):
    jobs = db.rpc("claim_job")
    if not jobs:
        return "idle"
    job = jobs[0]
    if (
        not job.get("id")
        or type(job.get("attempts")) is not int
        or not 1 <= job["attempts"] <= 3
    ):
        raise AmbiguousWrite
    lease = {"job_id": job["id"], "attempt": job["attempts"]}
    if on_claim:
        on_claim()
    log.info("claimed attempt=%d", lease["attempt"])
    failure = None
    try:
        if not process_pages(db, api, stop, job, lease):
            return "stopping"
    except (LeaseLost, AmbiguousWrite):
        raise
    except DatabaseError as exc:
        failure = exc.code
    except Transient as exc:
        failure = defer(db, lease, exc.delay)
        if failure == "retry":
            return failure
    except Missing:
        failure = "provider_endpoint"
    except ProviderPermission:
        failure = "provider_permission"
    except Credentials:
        failure = "provider_credentials"
    except Denied:
        failure = "access_denied"
    except (InvalidResponse, ValueError):
        failure = "invalid_response"
    except (KeyError, TypeError, AttributeError, IndexError):
        failure = "invalid_job"
    if failure:
        log.error("attempt=%d failure=%s", lease["attempt"], failure)
    if not db.rpc("finish_job", **lease, failure_code=failure):
        raise LeaseLost
    return failure or "completed"
