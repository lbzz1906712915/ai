"""etf_job 任务本体：直调服务层的每种结局都要收敛成布尔值（排班计算已归 schedule，见 test_schedule.py）。

2026-11-15（P3）：收盘任务从"起 etf_flows.py 子进程再解析 stdout"改成进程内直调
`guard.services.etf_flows.report`。份额是 T+1 披露口径，跑失败只记日志、不回滚
已入库的旧样本，排班线程照旧按返回值决定下轮是否重试。
"""
import unittest
from unittest import mock

from guard import etf_job


class SnapshotOnceTest(unittest.TestCase):
    def _run(self, payload=None, side_effect=None):
        logger = mock.Mock()
        with mock.patch.object(etf_job.etf_flows, 'report',
                               return_value=payload, side_effect=side_effect) as report:
            return etf_job.snapshot_once(logger), logger, report

    def test_stored_snapshot_is_success(self):
        payload = {'ok': True, 'asOf': '2026-09-04', 'stored': 12,
                   'items': [{'symbol': '510300'}], 'warnings': []}
        ok, logger, report = self._run(payload=payload)
        self.assertTrue(ok)
        self.assertIn('2026-09-04', logger.info.call_args.args[0])
        self.assertIn('stored=12', logger.info.call_args.args[0])
        self.assertEqual(report.call_args.kwargs, {'days': 5, 'do_store': True})

    def test_upstream_failure_is_failure(self):
        payload = {'ok': False, 'error': 'UPSTREAM_EMPTY', 'message': '份额上游未返回数据'}
        ok, logger, _ = self._run(payload=payload)
        self.assertFalse(ok)
        self.assertIn('UPSTREAM_EMPTY', logger.error.call_args.args[0])

    def test_timeout_and_unexpected_exception_are_false(self):
        ok, logger, _ = self._run(side_effect=etf_job.util.CallTimeout('超时'))
        self.assertFalse(ok)
        self.assertIn('超时', logger.error.call_args.args[0])
        ok, logger, _ = self._run(side_effect=RuntimeError('boom'))
        self.assertFalse(ok)
        self.assertIn('RuntimeError', logger.error.call_args.args[0])

    def test_timeout_uses_declared_budget(self):
        logger = mock.Mock()
        with mock.patch.object(etf_job.util, 'call_with_timeout',
                               return_value={'ok': True}) as call:
            self.assertTrue(etf_job.snapshot_once(logger))
        self.assertEqual(call.call_args.kwargs['seconds'], etf_job.FETCH_TIMEOUT)


if __name__ == '__main__':
    unittest.main()
