"""Run a single read-only consumer. Network access requires --shadow."""

import argparse
import json
import logging
import os
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .jobs import process_one
from .local import LocalQueue, handlers

log = logging.getLogger(__name__)


class JsonLog(logging.Formatter):
    def format(self, record):
        return json.dumps({"level": record.levelname, "event": record.getMessage()})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--shadow", action="store_true")
    parser.add_argument("--inspect-api", action="store_true")
    args = parser.parse_args()
    sink = logging.StreamHandler()
    sink.setFormatter(JsonLog())
    logging.basicConfig(level=logging.INFO, handlers=[sink])
    if args.inspect_api:
        from .freelancehunt import Client
        from .inspect import inspect_api

        try:
            api = Client(
                os.getenv("FREELANCEHUNT_API_URL", "https://api.freelancehunt.com/v2"),
                os.environ["FREELANCEHUNT_TOKEN"],
            )
            report = inspect_api(api)
        except Exception:  # noqa: BLE001 - never print provider data or exception text
            log.error("api_inspection_failed")
            return 1
        print(json.dumps(report, sort_keys=True))
        # A completed inspection is successful even when it finds schema mismatches.
        # Exit zero prevents Railway's restart policy from repeating read-only API calls.
        return 0
    interval = int(os.getenv("POLL_SECONDS", "10" if args.shadow else "300"))
    if not 1 <= interval <= 3600:
        parser.error("POLL_SECONDS must be 1..3600")
    stop = threading.Event()

    def shutdown(*_):
        stop.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    state = {
        "mode": "shadow" if args.shadow else "dry-run",
        "ready": False,
        "completed": 0,
        "failed": 0,
        "last": "starting",
        "last_error": None,
        "deferred": 0,
    }
    if args.shadow:
        from .durable import DatabaseError, configured, run_one
        from .freelancehunt import Transient

        try:
            db, api = configured()
        except (KeyError, ValueError):
            log.error("code=configuration_error")
            return 2

        def tick():
            try:
                return run_one(
                    db, api, stop, lambda: state.update(ready=True, last="running")
                )
            except DatabaseError as exc:
                return exc.code
            except Transient as exc:
                state["backoff_seconds"] = exc.delay
                return "database_unavailable"
    else:
        queue = LocalQueue()

        def tick():
            queue.enqueue("poll", {})
            process_one(queue, handlers)
            return "completed" if not queue.failed else "failed"

    class Health(BaseHTTPRequestHandler):
        timeout = 5

        def do_GET(self):
            if self.path not in ("/health", "/ready"):
                self.send_error(404)
                return
            self.send_response(200 if self.path == "/health" or state["ready"] else 503)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(state).encode())

        def log_message(self, *args):
            pass

    server = None
    if not args.once:
        server = ThreadingHTTPServer(
            (
                "0.0.0.0" if "RAILWAY_ENVIRONMENT" in os.environ else "127.0.0.1",
                int(os.getenv("PORT", "8090")),
            ),
            Health,
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        while not stop.is_set():
            try:
                result = tick()
            except Exception:  # noqa: BLE001 - never log provider payloads
                result = "internal_error"
            state["last"] = result
            state["ready"] = result in ("idle", "completed")
            if result == "completed":
                state["completed"] += 1
                state["last_error"] = None
            elif result == "retry":
                state["deferred"] += 1
            elif not state["ready"] and result != "stopping":
                state["failed"] += 1
                state["last_error"] = result
            log.log(
                logging.INFO if state["ready"] else logging.ERROR, "cycle=%s", result
            )
            if args.once:
                return int(not state["ready"])
            stop.wait(max(interval, state.pop("backoff_seconds", 0)))
    finally:
        if server:
            server.shutdown()
            server.server_close()
        log.info("stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
