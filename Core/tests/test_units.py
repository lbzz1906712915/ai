"""资产台账与版本控制器的机械口径测试（不打网络、不碰真实运行时）。"""

import os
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

    def test_external_engine_only_offers_restart(self):
        """外部进程（OpenCode 引擎）守护不拥有生死：只承诺 restart，启停一律拒绝。"""
        serve = units.unit('opencode-serve')
        self.assertTrue(serve['external'])
        self.assertEqual(serve['actions'], ['restart'])
        for verb in ('start', 'stop'):
            with self.assertRaises(PermissionError):
                units.act('opencode-serve', verb)

    def test_external_engine_restart_routes_to_bridge(self):
        """restart 不走 proc.stop/spawn，转给桥自己的换新入口。"""
        with mock.patch('guard.opencode_bridge.restart_serve',
                        return_value={'ok': True, 'servePid': 1234, 'waitSec': 5.0,
                                      'result': '已换新'}) as restart, \
                mock.patch('guard.proc.stop_proc') as stop, \
                mock.patch('guard.proc.spawn') as spawn:
            out = units.act('opencode-serve', 'restart')
        restart.assert_called_once()
        stop.assert_not_called()
        spawn.assert_not_called()
        self.assertTrue(out['ok'])
        self.assertEqual(out['servePid'], 1234)

    def test_external_engine_restart_failure_is_explicit(self):
        with mock.patch('guard.opencode_bridge.restart_serve',
                        return_value={'ok': False, 'result': '桥不在'}):
            with self.assertRaises(units.Conflict):
                units.act('opencode-serve', 'restart')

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

    def test_four_segment_version_beats_build_number(self):
        """Temurin 17.0.21.1+2 比 17.0.21+9 新：第四段是补丁，+9 只是构建号。"""
        self.assertTrue(env_control._newer('17.0.21.1+2', '17.0.21+9'))
        self.assertFalse(env_control._newer('17.0.21+9', '17.0.21.1+2'))

    def test_build_number_breaks_ties_on_same_core(self):
        self.assertTrue(env_control._newer('17.0.21+10', '17.0.21+9'))
        self.assertFalse(env_control._newer('17.0.21+8', '17.0.21+9'))

    def test_prerelease_is_older_than_release(self):
        self.assertTrue(env_control._newer('1.0.0', '1.0.0-beta.2'))
        self.assertFalse(env_control._newer('1.0.0-beta.2', '1.0.0'))

    def test_platform_suffix_is_not_prerelease(self):
        """台账的 9.0.1-arm64 只是平台标记，不能被当成预发布版。"""
        self.assertTrue(env_control._newer('9.0.2', '9.0.1-arm64'))
        self.assertFalse(env_control._newer('9.0.1', '9.0.1-arm64'))


class ProviderPlanTest(unittest.TestCase):
    def test_temurin_plan_picks_matching_binary(self):
        """/assets/version 返回的是 release.binaries，不是 asset.binary；取错会 KeyError。"""
        arch = 'aarch64' if env_providers.host.machine() in ('arm64', 'aarch64') else 'x64'
        os_name = {'darwin': 'mac', 'windows': 'windows'}.get(env_providers.host.SYSTEM, 'linux')
        payload = [{'binaries': [
            {'architecture': 'x64', 'os': 'linux', 'image_type': 'jdk',
             'package': {'name': 'wrong.tar.gz', 'link': 'https://example/wrong.tar.gz', 'checksum': 'x'}},
            {'architecture': arch, 'os': os_name, 'image_type': 'jdk',
             'heap_size': 'normal', 'jvm_impl': 'hotspot',
             'package': {'name': f'jdk-{arch}.tar.gz', 'link': 'https://example/right.tar.gz',
                         'checksum': 'abc123'}},
        ]}]
        with mock.patch.object(env_providers, '_json', return_value=payload):
            spec = env_providers._temurin_plan('17.0.21.1+2')
        self.assertEqual(spec['filename'], f'jdk-{arch}.tar.gz')
        self.assertEqual(spec['sha256'], 'abc123')
        self.assertEqual(spec['archive'], 'tar.gz')

    def test_android_sdk_reads_official_repo_xml(self):
        """Google 仓库里 cmdline-tools;latest 的构建号才是台账口径。"""
        os_name = 'macosx' if env_providers.host.SYSTEM == 'darwin' else (
            'windows' if env_providers.host.SYSTEM == 'windows' else 'linux')
        arch = 'aarch64' if env_providers.host.machine() in ('arm64', 'aarch64') else 'x64'
        xml = f"""<sdk-remote-info>
          <remotePackage path="cmdline-tools;latest">
            <revision><major>23</major><minor>0</minor></revision>
            <archives>
              <archive><complete><url>commandlinetools-linux-999_latest.zip</url></complete>
                <host-os>linux</host-os></archive>
              <archive><complete><url>commandlinetools-mac_arm64-16111833_latest.zip</url></complete>
                <host-os>macosx</host-os><host-arch>aarch64</host-arch></archive>
              <archive><complete><url>commandlinetools-mac_x86_64-16111832_latest.zip</url></complete>
                <host-os>macosx</host-os><host-arch>x64</host-arch></archive>
            </archives>
          </remotePackage>
        </sdk-remote-info>"""
        with mock.patch.object(env_providers, '_text', return_value=xml):
            out, _ = env_providers._android_sdk("android-sdk", "15641748")
        expected = '16111833' if arch == 'aarch64' else '16111832'
        if os_name != 'macosx':
            expected = '999'
        self.assertEqual(out['version'], expected)
        self.assertEqual(out['date'], '23.0')

    def test_android_sdk_plan_points_at_google_archive(self):
        """升级 android-sdk 要拿到 Google 的 zip 和 sha1，否则自动安装无从校验。"""
        xml = """<sdk-remote-info><remotePackage path="cmdline-tools;latest">
          <revision><major>23</major><minor>0</minor></revision>
          <archives>
            <archive><complete><size>1</size><checksum type="sha1">abc123</checksum>
              <url>commandlinetools-mac_arm64-16111833_latest.zip</url></complete>
              <host-os>macosx</host-os><host-arch>aarch64</host-arch></archive>
          </archives>
        </remotePackage></sdk-remote-info>"""
        with mock.patch.object(env_providers, '_text', return_value=xml):
            spec = env_providers._android_sdk_plan('16111833')
        self.assertEqual(spec['filename'], 'commandlinetools-mac_arm64-16111833_latest.zip')
        self.assertTrue(spec['url'].startswith('https://dl.google.com/android/repository/'))
        self.assertEqual(spec['sha1'], 'abc123')
        self.assertEqual(spec['archive'], 'zip')

    def test_ffmpeg_plan_picks_platform_build(self):
        """官方只发源码：macOS 用 osxexperts 静态包，校验值取页面给的二进制 sha256。"""
        digest = '6deb2860c3dc0c08e0f96bab119196c024103046fa3cc7ef72e3a77797d8553c'
        page = (f'<a href="https://www.osxexperts.net/ffmpeg902arm.zip">Download ffmpeg 9.0.2 (Apple Silicon)</a>'
                f'<p>SHA256 checksum of FFmpeg file : {digest}<br>Source used to compile</p>')
        with mock.patch.object(env_providers.host, 'SYSTEM', 'darwin'), \
                mock.patch.object(env_providers.host, 'machine', return_value='arm64'), \
                mock.patch.object(env_providers, '_text', return_value=page):
            spec = env_providers._ffmpeg_plan('9.0.2-arm64')
        self.assertEqual(spec['filename'], 'ffmpeg-9.0.2-arm64.zip')
        self.assertEqual(spec['url'], 'https://www.osxexperts.net/ffmpeg902arm.zip')
        self.assertEqual(spec['bin_sha256'], digest)
        self.assertEqual(spec['archive'], 'zip')

    def test_ffmpeg_post_moves_bare_binary_into_bin(self):
        """martin-riedl 的 zip 只有裸 ffmpeg，入口必须落到 bin/ffmpeg。"""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            staging = pathlib.Path(tmp)
            (staging / 'ffmpeg').write_text('#!/bin/sh\n')
            env_providers._ffmpeg_post('ffmpeg', staging, None)
            self.assertTrue((staging / 'bin' / 'ffmpeg').exists())
            self.assertFalse((staging / 'ffmpeg').exists())
            self.assertTrue(os.access(staging / 'bin' / 'ffmpeg', os.X_OK))

    def test_android_sdk_post_adds_platform_tools(self):
        """cmdline-tools 包里没有 adb：装完要把现有 SDK 的平台与 platform-tools 带进来。"""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            staging = pathlib.Path(tmp) / 'staging'
            (staging / 'bin').mkdir(parents=True)
            (staging / 'lib').mkdir()
            current = pathlib.Path(tmp) / 'current'
            (current / 'platform-tools').mkdir(parents=True)
            (current / 'platform-tools' / 'adb').write_text('')
            (current / 'platforms' / 'android-36').mkdir(parents=True)
            with mock.patch.object(env_providers.subprocess, 'run', side_effect=OSError('no cp')):
                env_providers._android_sdk_post('android-sdk', staging, current)
            self.assertTrue((staging / 'platform-tools' / 'adb').exists())
            self.assertTrue((staging / 'platforms' / 'android-36').is_dir())
            self.assertTrue((staging / 'cmdline-tools' / 'latest' / 'bin').is_dir())
            self.assertFalse((staging / 'bin').exists())

    def test_ffmpeg_reads_official_releases(self):
        html = ('<a href="ffmpeg-9.0.tar.xz">x</a>'
                '<a href="ffmpeg-9.0.2.tar.xz">x</a>'
                '<a href="ffmpeg-8.1.3.tar.xz">x</a>')
        with mock.patch.object(env_providers, '_text', return_value=html):
            out, _ = env_providers._ffmpeg("ffmpeg", "9.0.1-arm64")
        # 台账口径带平台后缀：上游版本也按本机平台出，才能同口径比较
        self.assertTrue(out['version'].startswith('9.0.2-'))

    def test_zstd_reads_official_release(self):
        release = {'tag_name': 'v1.5.7', 'published_at': '2025-02-19T21:50:11Z'}
        with mock.patch.object(env_providers, '_github_release', return_value=release):
            out, _ = env_providers._zstd("zstd", "1.5.7")
        self.assertEqual(out['version'], '1.5.7')
        self.assertEqual(out['date'], '2025-02-19T21:50:11Z')


class CheckTest(unittest.TestCase):
    def test_cached_archive_reuses_only_matching_checksum(self):
        """解包或冒烟失败重试时，校验过的包直接复用，不再重下上百兆。"""
        import hashlib
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cache = pathlib.Path(tmp)
            payload = b'gradle-zip'
            (cache / 'gradle-9.9.1-bin.zip').write_bytes(payload)
            good = hashlib.sha256(payload).hexdigest()
            with mock.patch.object(env_control, 'CACHE_DIR', cache):
                self.assertEqual(env_control._cached_archive({'filename': 'gradle-9.9.1-bin.zip'}, good, 'sha256'),
                                 cache / 'gradle-9.9.1-bin.zip')
                self.assertIsNone(env_control._cached_archive({'filename': 'gradle-9.9.1-bin.zip'}, '0' * 64, 'sha256'))
            self.assertFalse((cache / 'gradle-9.9.1-bin.zip').exists())

    def test_tool_env_points_at_bundled_jdk(self):
        """gradle 脚本靠 JAVA_HOME 找 java；守护进程 env 里没有，冒烟必须自己注入。"""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / 'bin').mkdir()
            with mock.patch.object(env_control.config, 'JAVA_HOME_DEFAULT', tmp):
                env = env_control._tool_env()
        self.assertEqual(env.get('JAVA_HOME'), tmp)
        self.assertTrue(env['PATH'].startswith(tmp))

    def test_zip_unpack_restores_exec_bits(self):
        """zip 默认丢掉可执行位：解包后 gradle 必须还能跑，否则冒烟永远 Permission denied。"""
        import tempfile
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            archive = pathlib.Path(tmp) / 'a.zip'
            with zipfile.ZipFile(archive, 'w') as zf:
                info = zipfile.ZipInfo('bin/tool')
                info.external_attr = 0o755 << 16
                zf.writestr(info, '#!/bin/sh\n')
            dest = pathlib.Path(tmp) / 'out'
            env_control._unpack(archive, dest, 'zip')
            # 只有一个顶层目录时会自动上提，入口最终落在 dest 根
            self.assertTrue(os.access(dest / 'tool', os.X_OK))

    def test_rollback_target_strips_directory_prefix(self):
        """回滚点目录叫 temurin-17.0.21+9.prev-…，对外必须还原成版本号 17.0.21+9。"""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / 'jdk'
            root.mkdir()
            (root / 'temurin-17.0.21+9.prev-1').mkdir()
            with mock.patch.object(units.config, 'RUNTIME_ROOT', tmp):
                self.assertEqual(units._rollback_target('jdk'), '17.0.21+9')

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

    def test_check_on_missing_unit_says_not_installed(self):
        """未安装的单元不该被说成"不同源"：本地没版本，提示装上游最新版。"""
        with mock.patch.object(env_control, '_entry', return_value={'id': 'node'}), \
                mock.patch.object(env_providers, 'latest', return_value={'version': '26.99.0'}):
            out = env_control.check('node')
        self.assertFalse(out['updateAvailable'])
        self.assertIn('未安装', out['note'])

    def test_check_only_unit_reports_update_but_flags_manual_install(self):
        """只登记了查询口径的单元（zstd）：照样报可升级，但说明要手工装。"""
        with mock.patch.object(env_control, '_entry',
                               return_value={'id': 'zstd', 'version': '1.5.6'}), \
                mock.patch.object(units, 'unit',
                                  return_value={'id': 'zstd', 'channel': 'pinned',
                                                'provider': 'zstd-github'}), \
                mock.patch.object(env_providers, 'latest', return_value={'version': '1.5.7'}):
            out = env_control.check('zstd')
        self.assertTrue(out['updateAvailable'])
        self.assertIn('未登记自动安装', out['note'])

    def test_update_requires_confirm(self):
        with mock.patch.object(env_control, '_entry', return_value={'id': 'node', 'version': '1.0'}):
            out = env_control.update('node', '2.0')
        self.assertTrue(out['confirmRequired'])


if __name__ == '__main__':
    unittest.main()
