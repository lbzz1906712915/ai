"""Harness 模型目录与兼容开关：只测状态变换，不触碰真实 Harness 配置。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from unified_daemon import harness_models


class HarnessModelsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / 'models.json'
        self.patcher = mock.patch.object(harness_models, '_STATE_FILE', self.state)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.configurable = [{'provider': 'tokenhub-gpt', 'displayName': 'TokenHub',
                              'settingsNs': 'llm-pi-ai', 'settingsPath': ['providers', 'tokenhub-gpt']}]
        # baseURL 是给 _discover_provider 用的：没有它就不查上游目录，
        # 已关闭的模型不会出现在返回里，也就没有重新打开的入口。
        self.catalog_json = json.dumps({'data': [{'id': 'glm-5.3', 'name': 'glm'},
                                                 {'id': 'qwen3.8', 'name': 'Qwen'}]}).encode('utf-8')
        self.namespace = {
            'ns': 'llm-pi-ai', 'revision': 7,
            'value': {'providers': {'tokenhub-gpt': {'baseURL': 'https://example.invalid/v1',
                                                     'apiKeyEnv': 'DSH_TEST_MODEL_KEY', 'models': [
                {'id': 'glm-5.3', 'name': 'glm', 'maxTokens': 32768},
                {'id': 'qwen3.8', 'name': 'Qwen', 'contextWindow': 128000},
            ]}}},
        }
        self.catalog = {'groups': [{'id': 'tokenhub-gpt', 'name': 'TokenHub', 'models': [
            {'id': 'glm-5.3', 'name': 'glm'}, {'id': 'qwen3.8', 'name': 'Qwen'}]}]}

    def test_disable_preserves_full_model_and_reenable_restores(self):
        def rpc(method, args=None):
            if method == 'llm/listConfigurableProviders': return self.configurable
            if method == 'settings/describe': return {'namespaces': [self.namespace]}
            if method == 'session/modelCatalog': return self.catalog
            # 2026-09-21：供应商列表改走官方 RPC（_visible_rows 调 llm/listProviders），
            # 桩少了这一路就整条测试红。
            if method == 'llm/listProviders': return [{'id': 'tokenhub-gpt', 'name': 'TokenHub'}]
            if method == 'settings/mutate':
                self.namespace['value']['providers']['tokenhub-gpt']['models'] = args['ops'][0]['value']
                self.namespace['revision'] += 1
                return {}
            raise AssertionError(method)

        with mock.patch.object(harness_models, '_rpc', side_effect=rpc), \
             mock.patch.dict(os.environ, {'DSH_TEST_MODEL_KEY': 'test-key'}), \
             mock.patch.object(harness_models.urllib.request, 'urlopen') as urlopen:
            # 上游 GET /models 用桩：只喂目录，不发真实请求。
            urlopen.return_value.__enter__.return_value.read.return_value = self.catalog_json
            urlopen.return_value.__enter__.return_value.status = 200
            out = harness_models.set_enabled('tokenhub-gpt', 'qwen3.8', False)
            models = {m['id']: m for m in out['providers'][0]['models']}
            self.assertTrue(models['glm-5.3']['enabled'])
            self.assertFalse(models['qwen3.8']['enabled'])
            saved = json.loads(self.state.read_text())
            self.assertEqual(saved['disabled']['tokenhub-gpt']['qwen3.8']['contextWindow'], 128000)
            harness_models.set_enabled('tokenhub-gpt', 'qwen3.8', True)

        models = self.namespace['value']['providers']['tokenhub-gpt']['models']
        self.assertEqual([m['id'] for m in models], ['glm-5.3', 'qwen3.8'])
        self.assertEqual(models[1]['contextWindow'], 128000)

    def test_never_allows_default_model_to_be_disabled(self):
        self.namespace['value']['providers']['tokenhub-gpt']['models'] = [{'id': 'glm-5.3'}]
        with mock.patch.object(harness_models, '_rpc', side_effect=[self.configurable,
                                                                      {'namespaces': [self.namespace, {'ns': 'agent-default-model', 'value': {'provider': 'tokenhub-gpt', 'model': 'glm-5.3'}}]}]):
            with self.assertRaisesRegex(ValueError, '默认模型不能关闭'):
                harness_models.set_enabled('tokenhub-gpt', 'glm-5.3', False)

    def test_never_allows_last_model_to_be_disabled(self):
        self.namespace['value']['providers']['tokenhub-gpt']['models'] = [{'id': 'glm-5.3'}]
        with mock.patch.object(harness_models, '_rpc', side_effect=[self.configurable,
                                                                      {'namespaces': [self.namespace]}]):
            with self.assertRaisesRegex(ValueError, '至少保留一个'):
                harness_models.set_enabled('tokenhub-gpt', 'glm-5.3', False)


if __name__ == '__main__':
    unittest.main()
