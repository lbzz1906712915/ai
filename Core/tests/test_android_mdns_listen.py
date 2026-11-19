"""mDNS 上线监听的解析口径：真实 dns-sd 输出行 → 只认清单内设备的 Add 事件。"""
import unittest

from guard import android_mdns_listen as L


class ParseAddEventTestCase(unittest.TestCase):
    def test_add_for_known_devices(self):
        # 2026-11-08 实测 dns-sd -B _adb-tls-connect._tcp 回放的真实行
        for line, label in [
            ('10:22:20.380  Add        3  11 local.               '
             '_adb-tls-connect._tcp. adb-c43806ba-WxsNGj', '平板'),
            ('10:22:20.381  Add        2  8 local.               '
             '_adb-tls-connect._tcp. adb-7PZHLB6DQKXWYDJN-mnJNt3', '手机'),
        ]:
            out = L._parse_add_event(line)
            self.assertIsNotNone(out, line)
            instance, got = out
            self.assertEqual(got, label)

    def test_unknown_serial_ignored(self):
        line = ('10:22:20.382  Add        2  8 local.               '
                '_adb-tls-connect._tcp. adb-abcd1234-eagle')
        self.assertIsNone(L._parse_add_event(line))

    def test_remove_and_noise_ignored(self):
        self.assertIsNone(L._parse_add_event(
            '10:23:01.000  Rmv        0  11 local.               '
            '_adb-tls-connect._tcp. adb-c43806ba-WxsNGj'))
        self.assertIsNone(L._parse_add_event('10:22:20.379  ...STARTING...'))
        self.assertIsNone(L._parse_add_event(
            'Timestamp     A/R    Flags  if Domain               Instance Name'))


if __name__ == '__main__':
    unittest.main()
