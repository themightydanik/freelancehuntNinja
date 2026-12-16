"""Job dispatch. Submission is intentionally outside this worker."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    payload: Mapping[str, str]


class Queue(Protocol):
    def claim(self) -> Job | None: ...
    def finish(self, job: Job, error: str | None) -> None: ...


Handler = Callable[[Mapping[str, str]], None]


def process_one(queue: Queue, handlers: Mapping[str, Handler]) -> bool:
    job = queue.claim()
    if job is None:
        return False
    error = None
    if (
        job.kind not in {"poll", "analyze", "extract", "ocr"}
        or job.kind not in handlers
    ):
        error = "unsupported_job"
    else:
        try:
            handlers[job.kind](job.payload)
        except Exception as exc:  # noqa: BLE001 - isolate each job and redact provider errors
            logging.getLogger(__name__).error(
                "job=%s failed type=%s", job.id, type(exc).__name__
            )
            error = "handler_failed"
    queue.finish(job, error)
    return True
