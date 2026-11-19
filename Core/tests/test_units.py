"""资产台账与版本控制器的机械口径测试（不打网络、不碰真实运行时）。"""

import pathlib
import unittest
from unittest import mock

from guard import env_control, env_providers, units

ROOT = pathlib.Path(__file__).resolve().parents[1]


class CatalogTest(unittest.TestCase):
    def test_catalog_loads_and_validates(self):
        items = units.units()
        ids = [item['id'] for item in items]
        self.assertEqual(len(ids), len(set(ids)), '台账 id 必须唯一')
        self.assertIn('practice', ids)
        self.assertIn('python', ids)
        self.assertTrue(any(item['kind'] == 'task' for item in items))
        self.assertTrue(any(item['kind'] == 'knowledge' for item in items))

    def test_alias_resolves_to_real_unit(self):
        self.assertEqual(units.canonical('practice-front'), 'practice')
        self.assertEqual(units.unit('practice-front')['id'], 'practice')

    def test_service_units_carry_actions(self):
        practice = units.unit('practice')
        self.assertEqual(practice['kind'], 'service')
        self.assertIn('start', practice['actions'])
        self.assertTrue(practice['port'])

    def test_unsupported_verb_is_rejected_before_dispatch(self):
        with self.assertRaises(PermissionError):
            units.act('memory', 'restart')

    def test_unknown_unit_raises(self):
        with self.assertRaises(KeyError):
            units.act('no-such-unit', 'start')

    def test_services_order_only_holds_service_slots(self):
        snap = units.snapshot()
        ids = set(snap['servicesOrder'])
        slots = {u['id'] for u in snap['units'] if u.get('slot')}
        self.assertEqual(ids, slots)
        # 纯排班任务（情绪面、ETF 这些）不是首页服务卡
        self.assertNotIn('sentiment', ids)
        self.assertIn('practice', ids)

    def test_keepalive_is_a_task_unit(self):
        """无线设备保活 2026-11-19 起是任务单元：没有服务槽位，也不再和服务 id 并存。"""
        item = units.unit('android_keepalive')
        self.assertEqual(item['kind'], 'task')
        self.assertFalse(item.get('slot'))
        self.assertFalse(item.get('hidden'))
        self.assertNotIn('android-keepalive', {u['id'] for u in units.units()})

    def test_service_unit_detail_matches_status_row(self):
        """资产面单元要能独立撑起首页服务卡：pid/selfHeal/tag 都在 detail 里。"""
        item = units.unit('practice')
        self.assertEqual(item['kind'], 'service')
        self.assertIn('pid', item['detail'])
        self.assertIn('healthy', item['detail'])

    def test_task_unit_carries_schedule_fields(self):
        item = units.unit('sentiment')
        self.assertEqual(item['kind'], 'task')
        self.assertIn(item['status'], ('enabled', 'disabled'))
        self.assertIn('scheduleLabel', item['detail'])

    def test_runtime_unit_carries_channel_and_rollback_point(self):
        """环境管理页直接渲染这份口径：版本、通道、有无上一版。"""
        item = units.unit('python')
        self.assertEqual(item['kind'], 'runtime')
        self.assertEqual(item['channel'], 'stable')
        self.assertIn('update', item['actions'])
        # 没留过回滚点时为 None（App 据此不画"回滚"按钮）
        self.assertIn('rollbackTo', item)
        self.assertTrue(item['rollbackTo'] is None or isinstance(item['rollbackTo'], str))


class ProviderTest(unittest.TestCase):
    def test_dir_name_roundtrip(self):
        for unit_id, version in (('node', '26.13.1'), ('python', '3.14.10'),
                                 ('jdk', '17.0.21+9'), ('uv', '0.13.9')):
            name = env_providers.dir_name(unit_id, version)
            self.assertEqual(env_providers.version_from_dir(unit_id, name), version)

    def test_bin_rel_uses_current_platform(self):
        rel = env_providers.bin_rel('node')
        self.assertTrue(rel.endswith('node') or rel.endswith('node.exe'))

    def test_unregistered_provider_is_explicit(self):
        with self.assertRaises(ValueError):
            env_providers.plan('manual', 'ffmpeg', '9.0')


class VersionCompareTest(unittest.TestCase):
    def test_numeric_compare(self):
        self.assertTrue(env_control._newer('26.14.0', '26.13.1'))
        self.assertFalse(env_control._newer('26.13.1', '26.13.1'))
        self.assertFalse(env_control._newer('26.13.0', '26.13.1'))

    def test_far_major_version_is_not_treated_as_upgrade(self):
        # 本地 2.x 是内部构建，上游 1.x 不该把本地"降级"
        self.assertFalse(env_control._newer('1.19.6', '2.3.2'))


class CheckTest(unittest.TestCase):
    def test_check_reports_without_installing(self):
        with mock.patch.object(env_providers, 'latest',
                               return_value={'version': '26.99.0', 'date': '2026-01-01'}):
            out = env_control.check('node')
        self.assertTrue(out['ok'])
        self.assertTrue(out['updateAvailable'])
        self.assertEqual(out['latest'], '26.99.0')

    def test_check_survives_upstream_failure(self):
        with mock.patch.object(env_providers, 'latest', side_effect=OSError('offline')):
            out = env_control.check('node')
        self.assertTrue(out['ok'])
        self.assertFalse(out['updateAvailable'])
        self.assertIn('offline', out['note'])

    def test_update_requires_confirm(self):
        with mock.patch.object(env_control, '_entry', return_value={'id': 'node', 'version': '1.0'}):
            out = env_control.update('node', '2.0')
        self.assertTrue(out['confirmRequired'])


if __name__ == '__main__':
    unittest.main()
