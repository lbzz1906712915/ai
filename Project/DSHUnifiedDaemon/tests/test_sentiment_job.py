"""sentiment_job 任务本体：抓取子进程的每种结局都要收敛成布尔值（排班计算已归 schedule，见 test_schedule.py）。"""
import json
import subprocess
import unittest
from unittest import mock

from unified_daemon import config, sentiment_job


class SnapshotOnceTest(unittest.TestCase):
    def _run(self, result=None, side_effect=None):
        logger = mock.Mock()
        with mock.patch.object(sentiment_job.subprocess, 'run',
                              return_value=result, side_effect=side_effect) as run:
            return sentiment_job.snapshot_once(logger), logger, run

    def test_stored_sample_is_success(self):
        out = mock.Mock(returncode=0, stderr='',
                        stdout=json.dumps({'ok': True, 'tradeDate': '2026-09-04', 'stored': 30}))
        ok, logger, run = self._run(result=out)
        self.assertTrue(ok)
        self.assertIn('2026-09-04', logger.info.call_args.args[0])

    def test_upstream_failure_is_failure(self):
        out = mock.Mock(returncode=0, stderr='',
                        stdout=json.dumps({'ok': False, 'errorCode': 'UPSTREAM_TIMEOUT',
                                           'message': '板块接口超时'}))
        ok, logger, _ = self._run(result=out)
        self.assertFalse(ok)
        self.assertIn('UPSTREAM_TIMEOUT', logger.error.call_args.args[0])

    def test_nonzero_rc_non_json_and_timeout_all_false(self):
        self.assertFalse(self._run(result=mock.Mock(returncode=1, stdout='', stderr='boom'))[0])
        self.assertFalse(self._run(result=mock.Mock(returncode=0, stdout='not json', stderr=''))[0])
        self.assertFalse(self._run(side_effect=subprocess.TimeoutExpired('fetch', 300))[0])

    def test_command_uses_declared_python_and_store_flag(self):
        out = mock.Mock(returncode=0, stdout='{"ok": true}', stderr='')
        _, _, run = self._run(result=out)
        argv = run.call_args.args[0]
        self.assertEqual(argv[0], config.PYTHON_BIN)     # 用配置里的 Python 真身，不绕 TCC 授权
        self.assertEqual(argv[1], sentiment_job.FETCH_SCRIPT)
        self.assertIn('--store', argv)
        self.assertIn('--guba', argv)
        self.assertEqual(run.call_args.kwargs['timeout'], sentiment_job.FETCH_TIMEOUT)


if __name__ == '__main__':
    unittest.main()
