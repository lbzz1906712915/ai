"""额度页密钥仓库测试：守护只发密钥，不再代跑任何一家的额度。

额度改由 App 直连供应商（见 GuardServiceManager 的 QuotaDirect.kt）之后，
守护这边只剩两件事：把密钥和换算口径发出去，以及确保"缓存/预取"不会被谁偷偷加回来。

b.ai 手机直连不到，密钥里另带一份 Mac 代理地址（proxy{host,port,open}），
open 由一次局域网 TCP 探测定出——单测一律打桩，绝不为断言去连真网络。
"""
import socket
import unittest
from unittest import mock

from guard import config, control, snapshot

_PROXY = {'host': '192.0.2.7', 'port': 7897, 'open': True}


class ProviderCredentialsTest(unittest.TestCase):
    def test_shape_and_units(self):
        with mock.patch.object(snapshot, 'quota_proxy', return_value=dict(_PROXY)):
            d = snapshot.provider_credentials()
        self.assertTrue(d['ok'])
        self.assertIn('updatedAt', d)
        providers = d['providers']
        # 元衡（meta）2026-11-13 已整体删除；Command Code（cmd）2026-11-15 加入；
        # TokenHub 2026-12-07 重新接回额度页（快照里带 base 与密钥，App 直连）。
        self.assertEqual({'deepseek', 'bai', 'opencode-go', 'cmd', 'tokenhub'}, set(providers))
        for pid in ('deepseek', 'bai', 'opencode-go', 'cmd', 'tokenhub'):
            self.assertTrue(providers[pid]['base'].startswith('https://'), pid)
            self.assertIn('apiKey', providers[pid])
            self.assertIsInstance(providers[pid]['configured'], bool)
        # Command Code 的额度与推理同域：base 只给 host，App 自己拼 /alpha/* 与 /provider/v1
        self.assertEqual(providers['cmd']['base'], config.CMD_API_BASE)
        # App 端换算必须与守护旧实现同口径，两边不一致就会出现"金额对不上"
        self.assertEqual(d['units']['baiCreditsPerUsd'], 1_500_000.0)
        self.assertAlmostEqual(d['units']['baiRmbPerUsd'], 7.51, places=4)
        self.assertNotIn('metaQuotaPerCny', d['units'])
        # 只有实测直连不到的家挂代理，其余家不给：全挂就会把内网可达的也绕一圈
        self.assertEqual(d['providers']['bai']['proxy'], _PROXY)
        for pid in ('deepseek', 'opencode-go', 'cmd', 'tokenhub'):
            self.assertNotIn('proxy', d['providers'][pid], pid)

    def test_unconfigured_key_is_reported_not_faked(self):
        with mock.patch.object(snapshot, 'quota_proxy', return_value=dict(_PROXY)), \
                mock.patch.object(config, 'provider_api_key', return_value=''):
            d = snapshot.provider_credentials()
        for pid in ('deepseek', 'bai'):
            self.assertEqual(d['providers'][pid]['apiKey'], '')
            self.assertFalse(d['providers'][pid]['configured'], pid)

    def test_proxy_open_reflects_lan_probe(self):
        # 端口在局域网地址上连得上才算 open；连不上必须如实给 false，App 才会先试直连再标未代理
        with mock.patch.object(snapshot, 'lan_address', return_value='192.0.2.7'), \
                mock.patch.object(socket, 'create_connection') as conn:
            conn.return_value = mock.MagicMock()
            out = snapshot.quota_proxy()
            self.assertEqual((out['host'], out['open']), ('192.0.2.7', True))
            # 探得到就先给守护自己的转发口，具体形状由 test_quota_relay 钉住
            self.assertEqual(out['port'], config.QUOTA_RELAY_PORT)
            conn.side_effect = OSError('refused')
            self.assertFalse(snapshot.quota_proxy()['open'])
        with mock.patch.object(snapshot, 'lan_address', return_value=None):
            out = snapshot.quota_proxy()
            self.assertEqual((out['host'], out['open']), ('', False))
            self.assertEqual(out['port'], config.QUOTA_PROXY_PORT)

    def test_no_daemon_side_quota_path_left(self):
        # 额度只有一条路：App 直连。守护侧的缓存、强制刷新、定时预取必须彻底没有，
        # 否则"刷新秒回"这种假实时问题会原样复发。
        for name in ('provider_quotas', 'start_quota_prefetch', 'refresh_quota_cache',
                     'meta_provider', 'bai_provider', 'tokenhub_provider', 'deepseek_provider'):
            self.assertFalse(hasattr(snapshot, name), name)
        self.assertFalse(any(k.startswith('_QUOTA_') for k in vars(snapshot)))

    def test_credentials_route_is_documented_and_quota_route_gone(self):
        routes = {r['path'] for r in control.control_help()['routes']}
        self.assertIn('/api/v1/providers/credentials', routes)
        self.assertNotIn('/api/v1/providers/quota', routes)


if __name__ == '__main__':
    unittest.main()
