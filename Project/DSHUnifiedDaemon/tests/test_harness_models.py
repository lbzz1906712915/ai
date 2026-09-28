"""模型库与投影：只测状态变换与投影产物，不触碰真实 Harness/Goose。

库（model_store）是真相源，Harness settings 与 Goose 供应商 JSON 都是投影产物，
所以这里既验库里的状态，也验投影出去的内容。

上游是禁区：清单只由库决定，测试里把 urllib.request.urlopen 换成直接报错，
任何"顺手去上游拿一下模型目录"的改动都会当场失败。
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from unified_daemon import config, harness_models, model_store


class HarnessModelsTest(unittest.TestCase):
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
        self.legacy = root / 'harness-model-visibility.json'
        self.legacy_patch = mock.patch.object(harness_models, '_LEGACY_STATE_FILE', self.legacy)
        self.legacy_patch.start()
        self.addCleanup(self.legacy_patch.stop)
        self.default = {'provider': 'tokenhub-gpt', 'model': 'glm-5.3'}
        self.namespace = {
            'ns': 'llm-pi-ai', 'revision': 7,
            'value': {'providers': {'tokenhub-gpt': {
                'baseURL': 'https://example.invalid/v1', 'apiKeyEnv': 'DSH_TEST_MODEL_KEY',
                'models': [
                    {'id': 'glm-5.3', 'name': 'glm', 'maxTokens': 32768, 'thinking': 'enabled'},
                    {'id': 'qwen3.8', 'name': 'Qwen', 'contextWindow': 128000},
                ]}}},
        }
        self.configurable = [{'provider': 'tokenhub-gpt', 'displayName': 'TokenHub',
                              'settingsNs': 'llm-pi-ai', 'settingsPath': ['providers', 'tokenhub-gpt']}]
        self.mutations = []

    def _rpc(self, method, args=None):
        if method == 'llm/listConfigurableProviders':
            return self.configurable
        if method == 'settings/describe':
            return {'namespaces': [self.namespace,
                                   {'ns': 'agent-default-model', 'value': self.default}]}
        if method == 'llm/listProviders':
            return [{'id': 'tokenhub-gpt', 'name': 'TokenHub'}]
        if method == 'settings/mutate':
            self.mutations.append(args)
            self.namespace['value']['providers']['tokenhub-gpt']['models'] = args['ops'][0]['value']
            self.namespace['revision'] += 1
            return {}
        raise AssertionError(method)

    def _run(self, fn, *args, **kwargs):
        with mock.patch.object(harness_models, '_rpc', side_effect=self._rpc), \
             mock.patch('urllib.request.urlopen',
                        side_effect=AssertionError('模型清单不许访问供应商上游')):
            return fn(*args, **kwargs)

    def _models(self, payload):
        return {m['id']: m for m in payload['providers'][0]['models']}

    def _harness_models(self):
        return self.namespace['value']['providers']['tokenhub-gpt']['models']

    # ---- 种子与吸收 ----

    def test_seed_imports_harness_config_and_legacy_disabled(self):
        """首次读取：库空 → 从 Harness 现有配置种，旧可见性覆盖层里的关闭记录不丢。"""
        self.legacy.write_text(json.dumps({'disabled': {'tokenhub-gpt': {
            'gpt-5.6-sol': {'id': 'gpt-5.6-sol', 'name': 'SOL', 'contextWindow': 128000}}}}),
            encoding='utf-8')
        payload = self._run(harness_models.list_models)
        models = self._models(payload)
        self.assertTrue(models['glm-5.3']['enabled'])
        self.assertTrue(models['qwen3.8']['enabled'])
        self.assertFalse(models['gpt-5.6-sol']['enabled'])
        # 种进库后参数原样保留
        self.assertEqual(model_store.get_model('tokenhub-gpt', 'gpt-5.6-sol')['contextWindow'], 128000)

    def test_provider_name_and_configured_flag_come_from_config(self):
        """清单里的供应商名称取自配置，供 App 直接展示，不用自己写死名字。"""
        payload = self._run(harness_models.list_models)
        self.assertEqual(payload['providers'][0]['name'], 'TokenHub')
        self.assertTrue(payload['providers'][0]['configured'])

    def test_manual_harness_edit_is_absorbed_not_clobbered(self):
        """有人手工往 Harness 配置里加了模型：吸收进库并保持启用，不被下次投影抹掉。"""
        self._run(harness_models.list_models)
        self._harness_models().append({'id': 'gpt-5.6-terra', 'name': 'TERRA', 'maxTokens': 65536})
        payload = self._run(harness_models.list_models)
        self.assertTrue(self._models(payload)['gpt-5.6-terra']['enabled'])
        self.assertTrue(model_store.get_model('tokenhub-gpt', 'gpt-5.6-terra')['enabled'])
        self.assertEqual(model_store.get_model('tokenhub-gpt', 'gpt-5.6-terra')['maxTokens'], 65536)

    def test_manual_harness_deletion_is_reconciled_on_read(self):
        """手工从 Harness 配置里删模型不算下架：读取时对齐一次，配置里补回来。"""
        self._run(harness_models.list_models)
        self.namespace['value']['providers']['tokenhub-gpt']['models'] = [{'id': 'glm-5.3'}]
        payload = self._run(harness_models.list_models)
        self.assertTrue(self._models(payload)['qwen3.8']['enabled'])
        self.assertEqual([m['id'] for m in self._harness_models()], ['glm-5.3', 'qwen3.8'])
        self.assertEqual(payload['reconciled']['tokenhub-gpt']['after'], ['glm-5.3', 'qwen3.8'])

    def test_consistent_state_writes_nothing(self):
        """库与配置本来就一致：读取不该产生任何写入（否则每次刷新都在改配置）。"""
        self._run(harness_models.list_models)
        self.mutations.clear()
        payload = self._run(harness_models.list_models)
        self.assertEqual(self.mutations, [])
        self.assertNotIn('reconciled', payload)

    def test_goose_only_model_is_not_seeded(self):
        """Goose 文件里独有、Harness 配置里没有的模型不进库：库整理的是现有 Harness 配置。"""
        (self.goose_dir / 'tokenhub.json').write_text(json.dumps({'name': 'tokenhub', 'models': [
            {'name': 'glm-5.3', 'max_tokens': 32768},
            {'name': 'gpt-5.6-terra', 'max_tokens': 65536}]}), encoding='utf-8')
        payload = self._run(harness_models.list_models)
        self.assertIsNone(model_store.get_model('tokenhub-gpt', 'gpt-5.6-terra'))
        self.assertNotIn('gpt-5.6-terra', self._models(payload))

    def test_goose_projection_preserves_unknown_entries(self):
        """投影不删库里压根不认识的 Goose 条目：只补/改，不借一次开关悄悄抹掉配置。"""
        goose = self.goose_dir / 'tokenhub.json'
        goose.write_text(json.dumps({'name': 'tokenhub', 'models': [
            {'name': 'glm-5.3', 'max_tokens': 32768},
            {'name': 'gpt-5.6-terra', 'max_tokens': 65536}]}), encoding='utf-8')
        out = self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', False)
        document = json.loads(goose.read_text())
        self.assertEqual([m['name'] for m in document['models']], ['glm-5.3', 'gpt-5.6-terra'])
        self.assertEqual(out['projection']['goose']['kept'], ['gpt-5.6-terra'])

    def test_goose_projection_drops_disabled_model(self):
        """库里认识但被关掉的模型必须从 Goose 拿掉，否则"关掉"在 Goose 侧等于没生效。"""
        goose = self.goose_dir / 'tokenhub.json'
        goose.write_text(json.dumps({'name': 'tokenhub', 'models': [
            {'name': 'glm-5.3', 'max_tokens': 32768},
            {'name': 'qwen3.8', 'context_limit': 128000},
            {'name': 'gpt-5.6-terra', 'max_tokens': 65536}]}), encoding='utf-8')
        out = self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', False)
        document = json.loads(goose.read_text())
        self.assertEqual([m['name'] for m in document['models']], ['glm-5.3', 'gpt-5.6-terra'])
        self.assertEqual(out['projection']['goose']['kept'], ['gpt-5.6-terra'])

    def test_goose_projection_keeps_existing_params_when_store_has_none(self):
        """库里没参数、Goose 现有条目里有：沿用原值，不无故丢配置也不写死默认值。"""
        goose = self.goose_dir / 'tokenhub.json'
        goose.write_text(json.dumps({'name': 'tokenhub', 'models': [
            {'name': 'glm-5.3', 'context_limit': 200000, 'max_tokens': 32768}]}), encoding='utf-8')
        self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', False)
        entry = json.loads(goose.read_text())['models'][0]
        self.assertEqual((entry['context_limit'], entry['max_tokens']), (200000, 32768))

    # ---- 开关与投影 ----

    def test_disable_projects_to_harness_and_goose_then_enable_restores(self):
        goose = self.goose_dir / 'tokenhub.json'
        goose.write_text(json.dumps({'name': 'tokenhub', 'engine': 'openai',
                                     'display_name': 'TokenHub', 'description': '保留我',
                                     'api_key_env': 'OLD_ENV', 'base_url': 'https://old.invalid/v1',
                                     'models': [], 'supports_streaming': True,
                                     'requires_auth': True}), encoding='utf-8')
        out = self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', False)
        models = self._models(out)
        self.assertTrue(models['glm-5.3']['enabled'])
        self.assertFalse(models['qwen3.8']['enabled'])
        # 投影到 Harness：数组里只剩启用的，且不管理的字段（thinking）原样带回
        projected = self._harness_models()
        self.assertEqual([m['id'] for m in projected], ['glm-5.3'])
        self.assertEqual(projected[0]['thinking'], 'enabled')
        self.assertEqual(projected[0]['maxTokens'], 32768)
        # 投影到 Goose：顶层既有键保留，基址/密钥环境变量按 Harness 现状刷新
        document = json.loads(goose.read_text())
        self.assertEqual([m['name'] for m in document['models']], ['glm-5.3'])
        self.assertEqual(document['description'], '保留我')
        self.assertEqual(document['base_url'], 'https://example.invalid/v1')
        self.assertEqual(document['api_key_env'], 'DSH_TEST_MODEL_KEY')
        # 关掉再打开，参数不丢
        self._run(harness_models.set_enabled, 'tokenhub-gpt', 'qwen3.8', True)
        restored = {m['id']: m for m in self._harness_models()}
        self.assertEqual(restored['qwen3.8']['contextWindow'], 128000)
        self.assertEqual([m['name'] for m in json.loads(goose.read_text())['models']],
                         ['glm-5.3', 'qwen3.8'])

    def test_never_allows_default_model_to_be_disabled(self):
        with self.assertRaisesRegex(ValueError, '默认模型不能关闭'):
            self._run(harness_models.set_enabled, 'tokenhub-gpt', 'glm-5.3', False)

    def test_never_allows_last_model_to_be_disabled(self):
        self.namespace['value']['providers']['tokenhub-gpt']['models'] = [{'id': 'glm-5.3'}]
        self.default = {'provider': 'other', 'model': 'x'}
        with self.assertRaisesRegex(ValueError, '至少保留一个'):
            self._run(harness_models.set_enabled, 'tokenhub-gpt', 'glm-5.3', False)

    def test_enable_unknown_model_is_rejected(self):
        """库里没有的模型不能靠开关凭空启用：不去上游问，要加就 upsert 带参数加。"""
        with self.assertRaisesRegex(ValueError, '新增模型请用 upsert'):
            self._run(harness_models.set_enabled, 'tokenhub-gpt', 'gpt-5.6-sol', True)
        self.assertIsNone(model_store.get_model('tokenhub-gpt', 'gpt-5.6-sol'))

    # ---- 增删改 ----

    def test_upsert_adds_model_with_params_and_projects(self):
        goose = self.goose_dir / 'tokenhub.json'
        goose.write_text(json.dumps({'name': 'tokenhub', 'models': []}), encoding='utf-8')
        out = self._run(harness_models.upsert_model, 'tokenhub-gpt', 'deepseek-v4.1-flash',
                        name='DeepSeek-Flash', context_window=128000, max_tokens=131072)
        self.assertTrue(self._models(out)['deepseek-v4.1-flash']['enabled'])
        stored = model_store.get_model('tokenhub-gpt', 'deepseek-v4.1-flash')
        self.assertEqual((stored['name'], stored['contextWindow'], stored['maxTokens']),
                         ('DeepSeek-Flash', 128000, 131072))
        projected = {m['id']: m for m in self._harness_models()}['deepseek-v4.1-flash']
        self.assertEqual(projected['maxTokens'], 131072)
        entry = {m['name']: m for m in json.loads(goose.read_text())['models']}['deepseek-v4.1-flash']
        self.assertEqual((entry['context_limit'], entry['max_tokens']), (128000, 131072))

    def test_upsert_keeps_unspecified_fields_and_rejects_bad_params(self):
        self._run(harness_models.list_models)
        self._run(harness_models.upsert_model, 'tokenhub-gpt', 'qwen3.8', max_tokens=65536)
        stored = model_store.get_model('tokenhub-gpt', 'qwen3.8')
        self.assertEqual((stored['name'], stored['contextWindow'], stored['maxTokens']),
                         ('Qwen', 128000, 65536))
        for bad in ({'context_window': 0}, {'max_tokens': -1}, {'name': '  '}):
            with self.assertRaises(ValueError):
                self._run(harness_models.upsert_model, 'tokenhub-gpt', 'qwen3.8', **bad)

    def test_remove_drops_from_store_and_projection(self):
        self._run(harness_models.list_models)
        out = self._run(harness_models.remove_model, 'tokenhub-gpt', 'qwen3.8')
        self.assertIsNone(model_store.get_model('tokenhub-gpt', 'qwen3.8'))
        self.assertEqual([m['id'] for m in self._harness_models()], ['glm-5.3'])
        # 不再有上游兜底：删掉就是从清单消失，不会被上游目录"复活"成关闭态
        self.assertEqual(sorted(self._models(out)), ['glm-5.3'])

    def test_remove_drops_hand_added_model_from_list_entirely(self):
        self._run(harness_models.upsert_model, 'tokenhub-gpt', 'hand-added',
                  name='手工加的', max_tokens=4096)
        self.assertIn('hand-added', self._models(self._run(harness_models.list_models)))
        out = self._run(harness_models.remove_model, 'tokenhub-gpt', 'hand-added')
        self.assertNotIn('hand-added', self._models(out))

    def test_remove_refuses_enabled_last_model(self):
        self.namespace['value']['providers']['tokenhub-gpt']['models'] = [{'id': 'glm-5.3'}]
        self.default = {'provider': 'other', 'model': 'x'}
        with self.assertRaisesRegex(ValueError, '至少保留一个'):
            self._run(harness_models.remove_model, 'tokenhub-gpt', 'glm-5.3')

    # ---- 失败回报 ----

    def test_projection_failure_is_reported_not_swallowed(self):
        def failing_rpc(method, args=None):
            if method == 'settings/mutate':
                raise RuntimeError('revision conflict')
            return self._rpc(method, args)
        with mock.patch.object(harness_models, '_rpc', side_effect=failing_rpc), \
             mock.patch('urllib.request.urlopen',
                        side_effect=AssertionError('模型清单不许访问供应商上游')):
            out = harness_models.set_enabled('tokenhub-gpt', 'qwen3.8', False)
        self.assertFalse(out['projection']['harness']['ok'])
        self.assertIn('revision conflict', out['projection']['harness']['message'])

    def test_unknown_provider_is_rejected(self):
        with self.assertRaisesRegex(ValueError, '未知或未配置的供应商'):
            self._run(harness_models.set_enabled, 'nope', 'x', True)


if __name__ == '__main__':
    unittest.main()
