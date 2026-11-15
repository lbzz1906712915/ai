"""sentiment_job 任务本体：直调服务层的每种结局都要收敛成布尔值（排班计算已归 schedule，见 test_schedule.py）。

2026-11-15（P3）：收盘任务从"起 sentiment_fetch.py 子进程再解析 stdout"改成进程内
直调 `guard.services.sentiment.report`，断言随之改为 mock 服务层函数——不再有
returncode／非 JSON 输出这两类中间态，但"成功、上游失败、超时、意外异常"四种结局
仍必须各自收敛成布尔值，排班线程不能被打断。
"""
import unittest
from unittest import mock

from guard import sentiment_job


class SnapshotOnceTest(unittest.TestCase):
    def _run(self, payload=None, side_effect=None):
        logger = mock.Mock()
        with mock.patch.object(sentiment_job.sentiment, 'report',
                               return_value=payload, side_effect=side_effect) as report:
            return sentiment_job.snapshot_once(logger), logger, report

    def test_stored_sample_is_success(self):
        payload = {'ok': True, 'tradeDate': '2026-09-04', 'stored': 30, 'gubaMeta': {},
                   'warnings': []}
        ok, logger, report = self._run(payload=payload)
        self.assertTrue(ok)
        self.assertIn('2026-09-04', logger.info.call_args.args[0])
        self.assertIn('stored=30', logger.info.call_args.args[0])
        self.assertEqual(report.call_args.kwargs, {'guba': True, 'store': True})

    def test_upstream_failure_is_failure(self):
        payload = {'ok': False, 'errorCode': 'UPSTREAM_EMPTY', 'message': '板块资金流上游未返回数据'}
        ok, logger, _ = self._run(payload=payload)
        self.assertFalse(ok)
        self.assertIn('UPSTREAM_EMPTY', logger.error.call_args.args[0])

    def test_timeout_and_unexpected_exception_are_false(self):
        ok, logger, _ = self._run(side_effect=sentiment_job.util.CallTimeout('超时'))
        self.assertFalse(ok)
        self.assertIn('超时', logger.error.call_args.args[0])
        ok, logger, _ = self._run(side_effect=RuntimeError('boom'))
        self.assertFalse(ok)
        self.assertIn('RuntimeError', logger.error.call_args.args[0])

    def test_timeout_uses_declared_budget(self):
        logger = mock.Mock()
        with mock.patch.object(sentiment_job.util, 'call_with_timeout',
                               return_value={'ok': True}) as call:
            self.assertTrue(sentiment_job.snapshot_once(logger))
        self.assertEqual(call.call_args.kwargs['seconds'], sentiment_job.FETCH_TIMEOUT)


if __name__ == '__main__':
    unittest.main()
