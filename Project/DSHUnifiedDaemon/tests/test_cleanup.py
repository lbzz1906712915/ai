"""cleanup 临时目录清理测试（使用隔离的临时目录，不触碰真实 ai/.tmp）。"""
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
        # 清理目标指到隔离目录，保留期钉成 1 个自然日：测试结论不受线上环境变量影响
        for target, value in (('TMP_DIR', self.tmp), ('TMP_MAX_AGE_DAYS', 1)):
            patcher = mock.patch('unified_daemon.cleanup.config.%s' % target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _age_file(self, path, mtime):
        # 文件先写内容；目录无需写，直接设 mtime 即可
        if path.is_dir() is False:
            path.write_text('x', encoding='utf-8')
        os.utime(path, (mtime, mtime))

    def test_keeps_today_and_clears_overnight(self):
        """保留 1 个自然日：今天碰过的留着，昨天及更早的每次清理都走。"""
        midnight = cleanup.cutoff_ts()
        fresh = self.tmp / 'fresh.tmp'                    # 刚才（必然落在今天）
        overnight = self.tmp / 'overnight.tmp'            # 昨天 23:59
        self._age_file(fresh, time.time())
        self._age_file(overnight, midnight - 60)
        out = cleanup.cleanup_tmp_once()
        self.assertTrue(fresh.exists())
        self.assertFalse(overnight.exists())
        self.assertEqual(out['removed'], 1)

    def test_cutoff_follows_calendar_days_not_rolling_24h(self):
        """N=2 时保留昨天和今天；分界点必须落在零点上，不是"现在往前 48 小时"。"""
        midnight = cleanup.cutoff_ts()
        noon = midnight + 12 * 3600                       # 今天中午
        self.assertEqual(cleanup.cutoff_ts(noon), midnight)      # 分界与当天时刻无关
        with mock.patch('unified_daemon.cleanup.config.TMP_MAX_AGE_DAYS', 2):
            self.assertEqual(cleanup.cutoff_ts(noon), midnight - 86400)
        with mock.patch('unified_daemon.cleanup.config.TMP_MAX_AGE_DAYS', 0):
            self.assertEqual(cleanup.cutoff_ts(noon), midnight)  # 0/负数不许变成"全清"

    def test_removes_expired_directory_recursively(self):
        old_dir = self.tmp / 'old-dir'
        old_dir.mkdir()
        (old_dir / 'inner').write_text('x', encoding='utf-8')
        self._age_file(old_dir, cleanup.cutoff_ts() - 3600)
        cleanup.cleanup_tmp_once()
        self.assertFalse(old_dir.exists())

    def test_tmp_dir_missing_is_noop(self):
        missing = pathlib.Path(tempfile.mkdtemp()) / 'nope'
        with mock.patch('unified_daemon.cleanup.config.TMP_DIR', missing):
            cleanup.cleanup_tmp_once()  # 不应抛异常


if __name__ == '__main__':
    unittest.main()
