"""额度页密钥仓库测试：守护只发密钥，不再代跑任何一家的额度。

额度改由 App 直连供应商（见 GuardServiceManager 的 QuotaDirect.kt）之后，
守护这边只剩两件事：把密钥发出去，以及确保"缓存/预取"不会被谁偷偷加回来。
"""
import unittest
from unittest import mock

from guard import config, control, snapshot


class ProviderCredentialsTest(unittest.TestCase):
    def test_shape(self):
        d = snapshot.provider_credentials()
        self.assertTrue(d['ok'])
        self.assertIn('updatedAt', d)
        providers = d['providers']
        # 元衡（meta）2026-11-13、b.ai 2026-12-18 整组删除；Command Code（cmd）2026-11-15 加入；
        # TokenHub 2026-12-07 重新接回额度页（快照里带 base 与密钥，App 直连）。
        self.assertEqual({'deepseek', 'opencode-go', 'cmd', 'tokenhub'}, set(providers))
        for pid in ('deepseek', 'opencode-go', 'cmd', 'tokenhub'):
            self.assertTrue(providers[pid]['base'].startswith('https://'), pid)
            self.assertIn('apiKey', providers[pid])
            self.assertIsInstance(providers[pid]['configured'], bool)
        # Command Code 的额度与推理同域：base 只给 host，App 自己拼 /alpha/* 与 /provider/v1
        self.assertEqual(providers['cmd']['base'], config.CMD_API_BASE)
        self.assertNotIn('units', d)
        self.assertNotIn('metaQuotaPerCny', d)
        # 手机直连模式：不再有任何一家挂代理
        self.assertFalse(any('proxy' in p for p in providers.values()))

    def test_unconfigured_key_is_reported_not_faked(self):
        with mock.patch.object(config, 'provider_api_key', return_value=''):
            d = snapshot.provider_credentials()
        for pid in ('deepseek', 'opencode-go'):
            self.assertEqual(d['providers'][pid]['apiKey'], '')
            self.assertFalse(d['providers'][pid]['configured'], pid)

    def test_no_daemon_side_quota_path_left(self):
        # 额度只有一条路：App 直连。守护侧的缓存、强制刷新、定时预取必须彻底没有，
        # 否则"刷新秒回"这种假实时问题会原样复发。
        for name in ('provider_quotas', 'start_quota_prefetch', 'refresh_quota_cache',
                     'meta_provider', 'tokenhub_provider', 'deepseek_provider'):
            self.assertFalse(hasattr(snapshot, name), name)
        self.assertFalse(any(k.startswith('_QUOTA_') for k in vars(snapshot)))

    def test_credentials_route_is_documented_and_quota_route_gone(self):
        routes = {r['path'] for r in control.control_help()['routes']}
        self.assertIn('/api/v1/providers/credentials', routes)
        self.assertNotIn('/api/v1/providers/quota', routes)


if __name__ == '__main__':
    unittest.main()
