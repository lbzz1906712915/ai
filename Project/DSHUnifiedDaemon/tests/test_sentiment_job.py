"""sentiment_job：工作日 03:30 调度计算（不碰网络）。"""
import datetime
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from unified_daemon.sentiment_job import _next_run_seconds  # noqa: E402


class SentimentJobScheduleTest(unittest.TestCase):
    # 2026-09-04 周五、09-05 周六、09-07 周一；收盘后 15:30
    def test_weekday_before_run(self):
        now = datetime.datetime(2026, 9, 4, 14, 0)  # 周五 14:00 → 当天 15:30
        self.assertEqual(_next_run_seconds(now), 1.5 * 3600)

    def test_weekday_after_run_goes_to_next_weekday(self):
        now = datetime.datetime(2026, 9, 4, 16, 0)  # 周五 16:00 → 下周一 15:30
        self.assertEqual(_next_run_seconds(now), 71.5 * 3600)

    def test_weekend_goes_to_monday(self):
        now = datetime.datetime(2026, 9, 5, 10, 0)  # 周六 10:00 → 下周一 15:30
        self.assertEqual(_next_run_seconds(now), 53.5 * 3600)

    def test_exactly_at_run_time_skips_to_next_day(self):
        now = datetime.datetime(2026, 9, 7, 15, 30)  # 周一 15:30 整 → 周二 15:30
        self.assertEqual(_next_run_seconds(now), 24 * 3600)


if __name__ == '__main__':
    unittest.main()
