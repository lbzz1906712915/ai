"""导入前快照的留存上限（2026-09-14 审计加）。

钉三件事：只清 <db>.<时间戳>.bak 这一种命名；固定名的 answer-edit 备份不许被误删；
写入新快照后目录里最多留 IMPORT_BACKUP_KEEP 份。
"""
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import config  # noqa: E402
from pycore.mixins import ai_question_sets as aqs  # noqa: E402


class SnapshotNamingTest(unittest.TestCase):
    def test_only_timestamped_snapshots_match(self):
        cases = [
            ("exam.sqlite3.20260914T120323Z.bak", True),
            ("exam.sqlite3.answer-edit.bak", False),
            ("exam.sqlite3.bak", False),
            ("exam.sqlite3.20260914T120323Z.bak-wal", False),
            ("exam.sqlite3.20260914T120323Z.bak.tmp", False),
            ("other.sqlite3.20260914T120323Z.bak", False),
            ("exam.sqlite3.20260914T12032.bak", False),
        ]
        for name, want in cases:
            self.assertEqual(aqs.is_import_snapshot(name, "exam.sqlite3"), want, name)


class PruneTest(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="practice-bak-"))
        self.addCleanup(lambda: shutil.rmtree(self.dir, ignore_errors=True))

    def touch(self, name, mtime):
        path = self.dir / name
        path.write_bytes(b"x")
        os.utime(path, (mtime, mtime))
        return path

    def test_keeps_newest_and_spares_other_backups(self):
        base = 1700000000
        for i in range(8):
            self.touch("exam.sqlite3.2026091%dT10000%dZ.bak" % (i, i), base + i)
        keeper = self.touch("exam.sqlite3.answer-edit.bak", base)
        self.touch("exam.sqlite3-wal", base)

        kept = aqs.prune_import_backups(self.dir, "exam.sqlite3")

        self.assertEqual(kept, ["exam.sqlite3.20260917T100007Z.bak",
                                "exam.sqlite3.20260916T100006Z.bak",
                                "exam.sqlite3.20260915T100005Z.bak",
                                "exam.sqlite3.20260914T100004Z.bak",
                                "exam.sqlite3.20260913T100003Z.bak"])
        self.assertTrue(keeper.exists())
        self.assertEqual(len(list(self.dir.glob("*.bak"))), aqs.IMPORT_BACKUP_KEEP + 1)

    def test_empty_dir_is_noop(self):
        self.assertEqual(aqs.prune_import_backups(self.dir, "exam.sqlite3"), [])


class BackupWriterTest(unittest.TestCase):
    def test_backup_prunes_after_writing_new_snapshot(self):
        root = pathlib.Path(tempfile.mkdtemp(prefix="practice-bakwrite-"))
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        db_path = root / "exam.sqlite3"
        sqlite3.connect(str(db_path)).close()
        backup_dir = root / "tmp"
        backup_dir.mkdir()
        base = 1700000000
        for i in range(7):
            snap = backup_dir / ("exam.sqlite3.2026091%dT10000%dZ.bak" % (i, i))
            snap.write_bytes(b"x")
            os.utime(snap, (base + i, base + i))

        old_db, old_tmp = config.DB, config.TMP_DIR
        try:
            config.DB, config.TMP_DIR = db_path, backup_dir
            target = aqs.AIQuestionSetsMixin._backup_before_import(object())
        finally:
            config.DB, config.TMP_DIR = old_db, old_tmp

        self.assertTrue(pathlib.Path(target).exists())
        snaps = [p for p in backup_dir.glob("*.bak")
                 if aqs.is_import_snapshot(p.name, "exam.sqlite3")]
        self.assertEqual(len(snaps), aqs.IMPORT_BACKUP_KEEP)
        self.assertIn(pathlib.Path(target).name, [p.name for p in snaps])


if __name__ == "__main__":
    unittest.main()
