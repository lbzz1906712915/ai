"""隧道配置动态刷新（proc._frpc_toml_with_localip）单测。"""
import unittest

from unified_daemon import config, proc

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
name = "harness"
localIP = "127.0.0.1"
localPort = 3082
remotePort = 10585
'''


class FrpcLocalIpTests(unittest.TestCase):
    def test_only_business_proxies_rewritten(self):
        text, changed = proc._frpc_toml_with_localip(TOML, '10.0.0.8')
        self.assertTrue(changed)
        self.assertEqual(text.count('localIP = "10.0.0.8"'), 2)
        # Harness 代理保持回环，隧道端口与其余字段不动。
        self.assertIn('localIP = "127.0.0.1"\nlocalPort = 3082', text)
        self.assertIn('remotePort = 13981', text)

    def test_idempotent(self):
        text, _ = proc._frpc_toml_with_localip(TOML, '10.0.0.8')
        again, changed = proc._frpc_toml_with_localip(text, '10.0.0.8')
        self.assertFalse(changed)
        self.assertEqual(again, text)


if __name__ == '__main__':
    unittest.main()
