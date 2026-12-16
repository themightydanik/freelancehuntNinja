from unittest import TestCase
from unittest.mock import Mock

from worker.jobs import process_one
from worker.local import LocalQueue, handlers


class Dispatch(TestCase):
    def test_dry_run(self):
        queue = LocalQueue()
        for kind in ("poll", "analyze", "extract", "ocr"):
            queue.enqueue(kind, {"project_id": "1", "attachment_id": "2"})
            self.assertTrue(process_one(queue, handlers))
        self.assertEqual(queue.completed, 4)
        self.assertFalse(process_one(queue, handlers))

    def test_fail_closed(self):
        queue = LocalQueue()
        submit = Mock()
        queue.enqueue("submit", {})
        queue.enqueue("ocr", {})
        with self.assertLogs(level="ERROR"):
            process_one(queue, {"submit": submit})
            process_one(queue, handlers)
        submit.assert_not_called()
        self.assertEqual(queue.failed, 2)
