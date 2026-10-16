"""守护侧模型库：只测库的状态变换与 Goose 投影产物。

2026-10-04 定案：守护配置的模型与 Harness 已斩断联系——本模块不许读写 Harness，
所以这里既不起 Harness RPC 的桩，也不验任何 Harness 侧产物；测试里把 archive._rpc
换成直接报错，任何"顺手往 Harness 写一笔"的改动都会当场失败。

上游同样是禁区：清单只由库决定，urllib.request.urlopen 换成报错即可拦住。
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from unified_daemon import archive, config, harness_models, model_store

_NO_HARNESS = mock.patch.object(archive, '_rpc',
                                side_effect=AssertionError('模型库不许触碰 Harness'))
_NO_UPSTREAM = mock.patch('urllib.request.urlopen',
                          side_effect=AssertionError('模型清单不许访问供应商上游'))


class ModelsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.db_patch = mock.patch.object(config, 'MODELS_DB_PATH', root / 'models.db')
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        model_store.reset_connection()
        self.addCleanup(model_store.reset_connection)
        self.goose_dir = root / 'goose'
        self.goose_dir.mkdir()
        self.goose_patch = mock.patch.object(config, 'GOOSE_PROVIDERS_DIR', self.goose_dir)
        self.goose_patch.start()
        self.addCleanup(self.goose_patch.stop)
        # goose 重启是副作用，测试里不碰真进程。
        restart = mock.patch.object(harness_models, '_restart_goose',
                                    return_value=(False, '测试不重启'))
        restart.start()
        self.addCleanup(restart.stop)
        self.goose = self.goose_dir / 'tokenhub.json'
        self.goose.write_text(json.dumps({
            'name': 'tokenhub', 'engine': 'openai', 'display_name': 'TokenHub',
            'description': '保留我', 'api_key_env': 'TOKENHUB_API_KEY',
            'base_url': 'https://api.tokenhub.market/v1',
            'models': [
                {'name': 'glm-5.3', 'context_limit': 524288, 'max_tokens': 131072},
                {'name': 'qwen3.8', 'context_limit': 128000, 'max_tokens': 65536},
            ],
            'supports_streaming': True, 'requires_auth': True}), encoding='utf-8')
        model_store.replace_provider('tokenhub-gpt', [
            {'id': 'glm-5.3', 'name': 'glm', 'contextWindow': 524288, 'maxTokens': 131072},
            {'id': 'qwen3.8', 'name': 'Qwen', 'contextWindow': 128000, 'maxTokens': 65536},
        ])

    def _run(self, fn, *args, **kwargs):
        with _NO_HARNESS, _NO_UPSTREAM:
            return fn(*args, **kwargs)

    def _models(self, payload):
        return {m['id']: m for p in payload['providers'] if p['id'] == 'tokenhub-gpt'
                for m in p['models']}

    def _goose_models(self):
        return {m['name']: m for m in json.loads(self.goose.read_text())['models']}

    # ---- 读取 ----

    def test_list_reads_the_store_only(self):
        """清单来自库：不碰 Harness、不打上游，供应商名取 Goose 文件里的 display_name。"""
        payload = self._run(harness_models.list_models)
        self.assertEqual(self._models(payload),
                         {'glm-5.3': {'id': 'glm-5.3', 'name': 'glm', 'enabled': True},
                          'qwen3.8': {'id': 'qwen3.8', 'name': 'Qwen', 'enabled': True}})
        self.assertEqual(payload['providers'][0]['name'], 'TokenHub')
        self.assertTrue(payload['providers'][0]['configured'])

    def test_module_has_no_harness_surface_left(self):
        """斩断得彻底：投影层里不再有任何 Harness 读写入口。"""
        for name in ('_rpc', '_provider_entries', '_project_harness', '_absorb',
                     '_reconcile', '_seed_if_empty', '_default_selection'):
            self.assertFalse(hasattr(harness_models, name), f'{name} 还留在模块里')

    def test_provider_name_falls_back_to_built_in_map(self):
        """没有 Goose 文件的供应商：展示名用内置表，不依赖 Harness 的 displayName。"""
        model_store.upsert_model('deepseek-official', 'deepseek-v4-flash', name='DeepSeek-V4-Flash')
        payload = self._run(harness_models.list_models)
        names = {p['id']: p['name'] for p in payload['providers']}
        self.assertEqual(names['deepseek-official'], 'DeepSeek')

    # ---- Goose 投影 ----

    def test_disable_projects_to_goose_and_enable_restores(self):
        out = self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', False)
        self.assertFalse(self._models(out)['qwen3.8']['enabled'])
        self.assertNotIn('qwen3.8', self._goose_models())
        self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', True)
        self.assertEqual(self._goose_models()['qwen3.8']['context_limit'], 128000)
        # 顶层既有键原样保留
        document = json.loads(self.goose.read_text())
        self.assertEqual(document['description'], '保留我')
        self.assertEqual(document['base_url'], 'https://api.tokenhub.market/v1')

    def test_goose_projection_preserves_unknown_entries(self):
        """库里压根不认识的 Goose 条目原样保留：投影不是删配置的入口。"""
        self.goose.write_text(json.dumps({'name': 'tokenhub', 'models': [
            {'name': 'glm-5.3', 'max_tokens': 131072},
            {'name': 'gpt-5.6-terra', 'max_tokens': 65536}]}), encoding='utf-8')
        out = self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', False)
        self.assertEqual(sorted(self._goose_models()), ['glm-5.3', 'gpt-5.6-terra'])
        self.assertEqual(out['projection']['goose']['kept'], ['gpt-5.6-terra'])

    def test_remove_only_drops_the_removed_model_from_goose(self):
        """明确下架只动被删的那一条，其余未知条目照旧保留。"""
        self.goose.write_text(json.dumps({'name': 'tokenhub', 'models': [
            {'name': 'glm-5.3', 'max_tokens': 131072},
            {'name': 'qwen3.8', 'max_tokens': 65536},
            {'name': 'gpt-5.6-terra', 'max_tokens': 65536}]}), encoding='utf-8')
        out = self._run(harness_models.remove_model, 'tokenhub-gpt', 'qwen3.8')
        self.assertEqual(sorted(self._goose_models()), ['glm-5.3', 'gpt-5.6-terra'])
        self.assertEqual(out['projection']['goose']['kept'], ['gpt-5.6-terra'])

    def test_goose_projection_falls_back_to_existing_params(self):
        """库里没参数、Goose 条目里有：沿用原值，不写死默认值。"""
        model_store.remove_model('tokenhub-gpt', 'glm-5.3')
        self.goose.write_text(json.dumps({'name': 'tokenhub', 'models': [
            {'name': 'glm-5.3', 'context_limit': 200000, 'max_tokens': 32768},
            {'name': 'qwen3.8', 'context_limit': 128000, 'max_tokens': 65536}]}), encoding='utf-8')
        self._run(harness_models.upsert_model, 'tokenhub-gpt', 'glm-5.3', name='glm')
        entry = self._goose_models()['glm-5.3']
        self.assertEqual((entry['context_limit'], entry['max_tokens']), (200000, 32768))

    def test_provider_without_goose_mapping_is_skipped(self):
        """库里认识、但没有 Goose 文件映射的供应商：投影跳过并如实说明，不凭空造文件。"""
        model_store.upsert_model('deepseek-official', 'deepseek-v4-flash',
                                 name='DeepSeek-V4-Flash', max_tokens=64000)
        out = self._run(harness_models.upsert_model, 'deepseek-official', 'deepseek-v4-flash',
                        name='DeepSeek-V4-Flash', max_tokens=64000)
        self.assertIn('没有对应的 goose 配置文件', out['projection']['goose']['skipped'])
        self.assertFalse(any((self.goose_dir / name).exists()
                             for name in ('deepseek-official.json', 'deepseek.json')))

    def test_missing_goose_file_is_not_created(self):
        """只为已有文件投影：映射里有供应商但目录里没文件，不凭空造一份。"""
        out = self._run(harness_models.upsert_model, 'meta', 'gpt-6.1-sol',
                        name='SOL', context_window=1048576, max_tokens=131072)
        self.assertIn('goose 供应商文件不存在', out['projection']['goose']['skipped'])
        self.assertFalse((self.goose_dir / 'meta.json').exists())

    # ---- 增删改与硬线 ----

    def test_upsert_adds_model_with_params_and_projects(self):
        out = self._run(harness_models.upsert_model, 'tokenhub-gpt', 'deepseek-v4.1-flash',
                        name='DeepSeek-Flash', context_window=524288, max_tokens=131072)
        self.assertTrue(self._models(out)['deepseek-v4.1-flash']['enabled'])
        stored = model_store.get_model('tokenhub-gpt', 'deepseek-v4.1-flash')
        self.assertEqual((stored['name'], stored['contextWindow'], stored['maxTokens']),
                         ('DeepSeek-Flash', 524288, 131072))
        entry = self._goose_models()['deepseek-v4.1-flash']
        self.assertEqual((entry['context_limit'], entry['max_tokens']), (524288, 131072))

    def test_upsert_keeps_unspecified_fields_and_rejects_bad_params(self):
        self._run(harness_models.upsert_model, 'tokenhub-gpt', 'qwen3.8', max_tokens=32768)
        stored = model_store.get_model('tokenhub-gpt', 'qwen3.8')
        self.assertEqual((stored['name'], stored['contextWindow'], stored['maxTokens']),
                         ('Qwen', 128000, 32768))
        for bad in ({'context_window': 0}, {'max_tokens': -1}, {'name': '  '}):
            with self.assertRaises(ValueError):
                self._run(harness_models.upsert_model, 'tokenhub-gpt', 'qwen3.8', **bad)

    def test_enable_unknown_model_is_rejected(self):
        """库里没有的模型不能靠开关凭空启用：不去上游问，要加就 upsert 带参数加。"""
        with self.assertRaisesRegex(ValueError, '新增模型请用 upsert'):
            self._run(harness_models.set_enabled, 'tokenhub-gpt', 'gpt-5.6-sol', True)
        self.assertIsNone(model_store.get_model('tokenhub-gpt', 'gpt-5.6-sol'))

    def test_last_enabled_model_cannot_be_disabled(self):
        """每组至少留一个启用模型：关到最后一个就拦住。"""
        self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', False)
        with self.assertRaisesRegex(ValueError, '至少保留一个'):
            self._run(harness_models.set_enabled, 'tokenhub-gpt', 'glm-5.3', False)
        self.assertTrue(model_store.get_model('tokenhub-gpt', 'glm-5.3')['enabled'])

    def test_last_enabled_model_cannot_be_removed(self):
        self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', False)
        with self.assertRaisesRegex(ValueError, '至少保留一个'):
            self._run(harness_models.remove_model, 'tokenhub-gpt', 'glm-5.3')

    def test_remove_drops_from_store_and_projection(self):
        """删掉即从清单消失，并从 Goose 拿掉：明确下架的模型不许以"未知条目"名义留下。"""
        out = self._run(harness_models.remove_model, 'tokenhub-gpt', 'qwen3.8')
        self.assertIsNone(model_store.get_model('tokenhub-gpt', 'qwen3.8'))
        self.assertEqual(sorted(self._models(out)), ['glm-5.3'])
        self.assertEqual(sorted(self._goose_models()), ['glm-5.3'])
        self.assertEqual(self._run(harness_models.list_models)['providers'][0]['models'],
                         [{'id': 'glm-5.3', 'name': 'glm', 'enabled': True}])

    def test_unknown_provider_is_rejected(self):
        with self.assertRaisesRegex(ValueError, '未知或未配置的供应商'):
            self._run(harness_models.set_enabled, 'nope', 'x', True)

    def test_projection_result_is_reported(self):
        """投影失败要如实回报，不能当成功。"""
        with _NO_HARNESS, _NO_UPSTREAM, \
             mock.patch.object(harness_models, '_project_goose',
                               side_effect=RuntimeError('disk gone')):
            with self.assertRaises(RuntimeError):
                harness_models.set_enabled('tokenhub-gpt', 'qwen3.8', False)


if __name__ == '__main__':
    unittest.main()
