import argparse
import json
import logging
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from .jobs import process_one
from .local import LocalQueue, handlers


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    queue = LocalQueue()

    def tick():
        queue.enqueue("poll", {})
        process_one(queue, handlers)

    tick()
    if args.once:
        return int(bool(queue.failed))
    interval = int(os.getenv("POLL_SECONDS", "300"))
    if interval < 60:
        parser.error("POLL_SECONDS must be at least 60")

    class Health(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/health":
                self.send_error(404)
                return
            self.send_response(503 if queue.failed else 200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "mode": "dry-run",
                        "completed": queue.completed,
                        "failed": queue.failed,
                    }
                ).encode()
            )

        def log_message(self, *args):
            pass

    class Server(HTTPServer):
        next_run = time.monotonic() + interval

        def get_request(self):
            conn, addr = super().get_request()
            conn.settimeout(2)
            return conn, addr

        def service_actions(self):
            if time.monotonic() >= self.next_run:
                tick()
                self.next_run = time.monotonic() + interval

    with Server(
        (
            "0.0.0.0" if "RAILWAY_ENVIRONMENT" in os.environ else "127.0.0.1",
            int(os.getenv("PORT", "8090")),
        ),
        Health,
    ) as server:
        server.serve_forever()


if __name__ == "__main__":
    raise SystemExit(main())
