"""health 健康探测与缓存测试。"""
import time
import unittest
from unittest import mock

from unified_daemon import health


class HealthTest(unittest.TestCase):
    def setUp(self):
        health.HEALTH_CACHE.clear()

    def test_healthy_true(self):
        with mock.patch('unified_daemon.health.urllib.request.urlopen') as urlopen:
            ctx = mock.MagicMock()
            ctx.__enter__.return_value.status = 200
            urlopen.return_value = ctx
            self.assertTrue(health.healthy('http://x/'))

    def test_healthy_false_on_error(self):
        with mock.patch('unified_daemon.health.urllib.request.urlopen') as urlopen:
            urlopen.side_effect = OSError('down')
            self.assertFalse(health.healthy('http://x/'))

    def test_cache_avoids_repeat_probe(self):
        with mock.patch('unified_daemon.health.urllib.request.urlopen') as urlopen:
            ctx = mock.MagicMock()
            ctx.__enter__.return_value.status = 200
            urlopen.return_value = ctx
            self.assertTrue(health.healthy('http://cached/'))
            self.assertTrue(health.healthy('http://cached/'))  # TTL 内应命中缓存
            self.assertEqual(urlopen.call_count, 1)


if __name__ == '__main__':
    unittest.main()
