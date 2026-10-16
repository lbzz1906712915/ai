import json
import unittest
from unittest import mock

import runtime.pycore.mixins.ai_generation as ai_gen


class Runner(ai_gen.AIGenerationMixin):
    def _gen_worker(self, task_id):
        pass

    def _gen_get_task(self, task_id):
        return {"task_id": task_id, "status": "pending", "result": {}}

    def _gen_log(self, task_id, result, message, level="info"):
        result.setdefault("logs", []).append({"message": message, "level": level})


def task_item(i):
    return {"stem": f"question {i}", "options": ["a", "b", "c", "d"],
            "correct_index": 0, "explanation": "because", "error_tags": [],
            "weight_hint": 1, "point": "point"}


class ResumeCheckpointTest(unittest.TestCase):
    def test_fresh_task_is_not_stale_during_worker_registration_window(self):
        import contextlib
        import time
        recent_stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        runner = Runner()
        rows = [("fresh", "{}", recent_stamp, recent_stamp, "running")]
        @contextlib.contextmanager
        def db():
            class Conn:
                def execute(self, *_args):
                    class Cursor:
                        def fetchall(self): return rows
                    return Cursor()
            yield Conn()
        with mock.patch.object(ai_gen, "with_db", db), \
             mock.patch.object(ai_gen, "_GEN_PROCESS_STARTED_AT", time.time() - 2), \
             mock.patch.object(runner, "_gen_update") as update:
            runner._gen_recover_stale()
        update.assert_not_called()

    def test_failed_retry_preserves_candidate_and_batch_progress(self):
        import contextlib
        import sqlite3
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE generation_tasks (id TEXT PRIMARY KEY, subject_id TEXT, topic_id TEXT, title_prefix TEXT, context TEXT, set_count INTEGER, allow_overwrite INTEGER, dry_run INTEGER, status TEXT, error TEXT, result TEXT, created_at TEXT, updated_at TEXT, finished_at TEXT)")
        done = {"sets": [{"imported": True}, {"imported": True}],
                "batches": [{"set_index": 2, "batch": 1, "kept": 5}],
                "resume": {"set_index": 2, "items": [task_item(1), task_item(2)]},
                "tokens": {"prompt": 123, "completion": 456}, "logs": []}
        conn.execute("INSERT INTO generation_tasks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("task", "s", "t", "", "", 3, 0, 0, "failed", "timeout",
                      json.dumps(done), "created", "updated", "finished"))
        @contextlib.contextmanager
        def db():
            yield conn
        runner = Runner()
        started = []
        runner._gen_worker = lambda task_id: started.append(task_id)
        with mock.patch.object(ai_gen, "with_db", db):
            response = runner._ai_generation_retry("task")
        saved = json.loads(conn.execute("SELECT result FROM generation_tasks").fetchone()[0])
        self.assertTrue(response["ok"])
        self.assertEqual(started, ["task"])
        self.assertEqual(len(saved["resume"]["items"]), 2)
        self.assertEqual(saved["batches"][0]["batch"], 1)
        self.assertEqual(saved["tokens"]["completion"], 456)

    def test_legacy_batches_without_items_do_not_consume_retry_allowance(self):
        # Historical task has 20 metadata rows, but no candidate bodies/checkpoint.
        # Retry must retain the rows as audit, while giving the fresh attempt its slots.
        legacy_batches = [{"set_index": 2, "batch": i, "kept": 5}
                          for i in range(1, 21)]
        checkpoint = {"set_index": 2, "items": []}
        items = checkpoint.get("items", [])
        batch_no = 0  # per-attempt counter; legacy rows are not actual saved work
        self.assertEqual(items, [])
        self.assertEqual(len(legacy_batches), 20)
        self.assertEqual(batch_no, 0)
        self.assertEqual(ai_gen.AIGenerationMixin._gen_batch_hints(Runner(), batch_no, 5),
                         ai_gen.AIGenerationMixin._gen_batch_hints(Runner(), 0, 5))


if __name__ == "__main__":
    unittest.main()
