"""cleanup 临时目录清理测试（使用隔离的临时目录，不触碰真实 practice/.tmp）。"""
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

from unified_daemon import cleanup


class CleanupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        # 把清理目标指向隔离目录
        self.patcher = mock.patch('unified_daemon.cleanup.config.TMP_DIR', self.tmp)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def _age_file(self, path, days_ago):
        # 文件先写内容；目录无需写，直接设 mtime 即可
        if path.is_dir() is False:
            path.write_text('x', encoding='utf-8')
        old = time.time() - days_ago * 86400
        os.utime(path, (old, old))

    def test_removes_expired_and_keeps_fresh(self):
        expired = self.tmp / 'expired.tmp'
        fresh = self.tmp / 'fresh.tmp'
        self._age_file(expired, days_ago=8)
        self._age_file(fresh, days_ago=1)
        cleanup.cleanup_tmp_once()
        self.assertFalse(expired.exists())
        self.assertTrue(fresh.exists())

    def test_removes_expired_directory_recursively(self):
        old_dir = self.tmp / 'old-dir'
        old_dir.mkdir()
        (old_dir / 'inner').write_text('x', encoding='utf-8')
        self._age_file(old_dir, days_ago=10)
        cleanup.cleanup_tmp_once()
        self.assertFalse(old_dir.exists())

    def test_tmp_dir_missing_is_noop(self):
        missing = pathlib.Path(tempfile.mkdtemp()) / 'nope'
        with mock.patch('unified_daemon.cleanup.config.TMP_DIR', missing):
            cleanup.cleanup_tmp_once()  # 不应抛异常


if __name__ == '__main__':
    unittest.main()
