"""设备令牌分发单测：真相是 DEVICE_TOKENS，清单文件只是分发产物（全部离线，临时文件）。"""
import os
import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

from unified_daemon import config, proc


class DeviceAllowlistSyncTest(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix='dsh-allowlist-'))
        self.path = self.dir / 'practice-device-allowlist'
        patcher = mock.patch.object(config, 'DEVICE_ALLOWLIST', self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: shutil.rmtree(self.dir, ignore_errors=True))

    def write_lines(self, lines):
        self.path.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    def read_lines(self):
        return [line.strip() for line in
                self.path.read_text(encoding='utf-8').splitlines() if line.strip()]

    def test_tokens_are_lowercased_deduped_key_ordered(self):
        with mock.patch.object(proc.config, 'DEVICE_TOKENS',
                               {'phone': 'AA-BB', 'tablet': 'aa-bb', 'spare': '  cc12  '}):
            self.assertEqual(proc.device_tokens(), ['aa-bb', 'cc12'])

    def test_sync_drops_ghost_ids_not_in_tokens(self):
        # 清单里混着 adb shell 读来的 ANDROID_ID（App 从不发送），分发后只剩真实两台
        self.write_lines(['7a5162abc530f941', '6b8f0f5ac0c7c504',
                          '38bbbe16b994c569', 'b03a66d85b6472f0'])
        ids = proc.sync_device_allowlist()
        self.assertEqual(ids, ['7a5162abc530f941', '6b8f0f5ac0c7c504'])
        self.assertEqual(self.read_lines(), ids)

    def test_sync_is_idempotent(self):
        proc.sync_device_allowlist()
        stamp = os.stat(self.path).st_mtime_ns
        proc.sync_device_allowlist()
        self.assertEqual(os.stat(self.path).st_mtime_ns, stamp)

    def test_empty_tokens_never_lock_out_devices(self):
        self.write_lines(['keepme'])
        with mock.patch.object(proc.config, 'DEVICE_TOKENS', {}), \
                mock.patch.object(proc.log, 'get_logger') as logger:
            self.assertEqual(proc.sync_device_allowlist(), [])
        self.assertEqual(self.read_lines(), ['keepme'])
        self.assertTrue(logger.return_value.warning.called)

    def test_sync_creates_missing_parent_dir(self):
        target = self.dir / 'nested' / 'allowlist'
        with mock.patch.object(config, 'DEVICE_ALLOWLIST', target):
            self.assertEqual(proc.sync_device_allowlist(),
                             ['7a5162abc530f941', '6b8f0f5ac0c7c504'])
        self.assertTrue(target.exists())


if __name__ == '__main__':
    unittest.main()
