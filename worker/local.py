"""In-memory dry run. No credentials or external calls."""

import logging
from collections import deque
from uuid import uuid4

from .jobs import Handler, Job


class LocalQueue:
    def __init__(self):
        self.pending = deque()
        self.completed = 0
        self.failed = 0

    def enqueue(self, kind, payload):
        self.pending.append(Job(str(uuid4()), kind, payload))

    def claim(self):
        return self.pending.popleft() if self.pending else None

    def finish(self, job, error):
        if error:
            self.failed += 1
            logging.getLogger(__name__).error("job=%s error=%s", job.id, error)
        else:
            self.completed += 1
            logging.getLogger(__name__).info("job=%s dry-run completed", job.id)


def simulate(kind, required) -> Handler:
    def validate(payload):
        if required and not payload.get(required):
            raise ValueError(required)
        logging.getLogger(__name__).info("dry-run kind=%s", kind)

    return validate


handlers = {
    "poll": simulate("poll", None),
    "analyze": simulate("analyze", "project_id"),
    "extract": simulate("extract", "attachment_id"),
    "ocr": simulate("ocr", "attachment_id"),
}
