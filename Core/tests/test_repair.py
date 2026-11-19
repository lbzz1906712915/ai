import unittest
from unittest.mock import patch

from guard import repair


class RepairTests(unittest.TestCase):
    @patch.object(repair, '_bridge_run')
    def test_run_goes_through_bridge(self, br):
        """Goose 删除后修复只走 Bridge（OpenCode）：模型透传、结论原样返回。"""
        br.return_value = {'ok': True, 'via': 'bridge'}
        out = repair.run('m')
        self.assertTrue(out['ok'])
        self.assertEqual(out['via'], 'bridge')
        br.assert_called_once_with('m')

    @patch.object(repair, '_bridge_run')
    def test_run_blank_model_is_normalized_to_none(self, br):
        br.return_value = {'ok': True, 'via': 'bridge'}
        repair.run('   ')
        br.assert_called_once_with(None)

    @patch.object(repair.model_catalog, 'list_models')
    def test_models_are_flattened_for_app(self, list_models):
        list_models.return_value = {'ok': True, 'providers': [{'id': 'p', 'name': 'Provider', 'models': [{'id': 'm', 'name': 'Model', 'enabled': True}]}]}
        out = repair.models()
        self.assertEqual(out['models'], [{'id': 'm', 'name': 'Model', 'enabled': True, 'provider': 'p', 'providerName': 'Provider'}])


if __name__ == '__main__':
    unittest.main()
