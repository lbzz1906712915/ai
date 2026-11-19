"""隧道配置动态刷新（proc._frpc_toml_with_localip）单测。"""
import unittest
from unittest import mock

from guard import config, proc

TOML = f'''\
serverAddress = "example"

[[proxies]]
type = "tcp"
name = "practice"
localIP = "127.0.0.1"
localPort = {config.PRACTICE_PORT}
remotePort = 13981

[[proxies]]
type = "tcp"
name = "control"
localIP = "127.0.0.1"
localPort = {config.CONTROL_PORT}
remotePort = 16178

[[proxies]]
type = "tcp"
name = "websearch"
localIP = "127.0.0.1"
localPort = {config.WEBSEARCH_PORT}
remotePort = 18893
'''


class FrpcLocalIpTests(unittest.TestCase):
    def test_only_business_proxies_rewritten(self):
        text, changed = proc._frpc_toml_with_localip(TOML, '10.0.0.8')
        self.assertTrue(changed)
        self.assertEqual(text.count('localIP = "10.0.0.8"'), 2)
        # 非业务代理保持回环，隧道端口与其余字段不动。
        self.assertIn(f'localIP = "127.0.0.1"\nlocalPort = {config.WEBSEARCH_PORT}', text)
        self.assertIn('remotePort = 13981', text)

    def test_idempotent(self):
        text, _ = proc._frpc_toml_with_localip(TOML, '10.0.0.8')
        again, changed = proc._frpc_toml_with_localip(text, '10.0.0.8')
        self.assertFalse(changed)
        self.assertEqual(again, text)


class ProcessLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.procs = proc.runtime.PROCS.copy()
        self.handles = proc.runtime.LOG_HANDLES.copy()

    def tearDown(self):
        proc.runtime.PROCS.clear()
        proc.runtime.PROCS.update(self.procs)
        proc.runtime.LOG_HANDLES.clear()
        proc.runtime.LOG_HANDLES.update(self.handles)

    def test_stop_does_not_kill_unregistered_process(self):
        # 未登记的实例绝不按端口/命令行误杀：平台层终止函数一次都不该被调用。
        with mock.patch.object(proc.host, 'terminate') as terminate:
            self.assertFalse(proc.stop_proc('practice'))
        terminate.assert_not_called()

    def test_stop_cleans_registered_process_and_log_handle(self):
        child = mock.Mock(pid=123, poll=mock.Mock(return_value=None))
        handle = mock.Mock()
        proc.runtime.PROCS['practice'] = child
        proc.runtime.LOG_HANDLES['practice'] = handle
        with mock.patch.object(proc.host, 'terminate') as terminate:
            self.assertTrue(proc.stop_proc('practice'))
        terminate.assert_called_once_with(123)
        child.wait.assert_called_once_with(timeout=8)
        handle.close.assert_called_once_with()
        self.assertNotIn('practice', proc.runtime.PROCS)
        self.assertNotIn('practice', proc.runtime.LOG_HANDLES)


if __name__ == '__main__':
    unittest.main()
