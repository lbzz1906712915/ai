import unittest
from unittest.mock import patch

from unified_daemon import repair


class RepairTests(unittest.TestCase):
    @patch.object(repair.archive, '_rpc')
    def test_harness_creates_and_prompts_new_session(self, rpc):
        rpc.side_effect = [{'sessionId': 'session-repair'}, {'accepted': True}]
        out = repair.run('demo-model')
        self.assertTrue(out['ok'])
        self.assertEqual(out['via'], 'harness')
        self.assertEqual([call.args[0] for call in rpc.call_args_list], ['session/create', 'session/prompt'])
        self.assertEqual(rpc.call_args_list[0].args[1]['request']['model'], 'demo-model')

    @patch.object(repair.harness_models, 'list_models')
    def test_models_are_flattened_for_app(self, list_models):
        list_models.return_value = {'ok': True, 'providers': [{'id': 'p', 'name': 'Provider', 'models': [{'id': 'm', 'name': 'Model', 'enabled': True}]}]}
        out = repair.models()
        self.assertEqual(out['models'], [{'id': 'm', 'name': 'Model', 'enabled': True, 'provider': 'p', 'providerName': 'Provider'}])

    @patch.object(repair, '_goose')
    @patch.object(repair, '_harness', side_effect=RuntimeError('down'))
    def test_falls_back_to_goose(self, harness, goose):
        goose.return_value = {'ok': True, 'via': 'goose'}
        out = repair.run('m')
        self.assertTrue(out['ok'])
        self.assertEqual(out['via'], 'goose')
        self.assertEqual(out['harnessError'], 'down')


if __name__ == '__main__':
    unittest.main()
