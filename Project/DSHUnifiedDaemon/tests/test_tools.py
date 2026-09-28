"""tools 工具面测试：插件预设根可沙箱化 + 插件形状告警 + Git 资产同步入参、安全判定与别名表真实性。"""
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from unified_daemon import config, tools


class PresetRootSandboxTest(unittest.TestCase):
    def test_env_moves_preset_root(self):
        """DSH_PRESET_ROOT 必须决定预设根，演练实例才不会写线上预设。"""
        probe = ('import os; os.environ["DSH_PRESET_ROOT"] = "/tmp/dsh-drill-root"; '
                 'import sys; sys.path.insert(0, os.getcwd()); '
                 'from unified_daemon import config; print(config.PRESET_ROOT)')
        project = pathlib.Path(tools.__file__).resolve().parent.parent
        out = subprocess.run([sys.executable, '-c', probe], capture_output=True, text=True, cwd=str(project))
        self.assertEqual(out.stdout.strip(), '/tmp/dsh-drill-root', out.stderr[-300:])

    def test_persist_writes_only_into_given_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            preset = root / 'ai-agent'
            preset.mkdir()
            (preset / 'agent.cordis.yml').write_text('plugins:\n', encoding='utf-8')
            with mock.patch.object(tools, 'PRESETS_ROOT', root):
                payload = tools.persist_plugin({'toolId': 'drill-case',
                                                'source': 'export function apply(ctx) {}\n'})
            self.assertTrue(payload['created'])
            self.assertTrue((preset / 'drill-case.mjs').exists())
            self.assertIn('drill-case', (preset / 'agent.cordis.yml').read_text(encoding='utf-8'))
            # 线上预设绝不能被演练产物污染
            self.assertFalse((config.PRESET_ROOT / 'ai-agent' / 'drill-case.mjs').exists())


class PluginShapeWarningTest(unittest.TestCase):
    def test_missing_apply_export_warns(self):
        warnings = tools.plugin_shape_warnings('export const x=1\n')
        self.assertEqual(len(warnings), 1)
        item = warnings[0]
        # Envelope 约定 warnings[] 条目恒为 {code, message} 对象，不得是裸字符串
        self.assertIsInstance(item, dict)
        self.assertEqual(item['code'], 'PLUGIN_MISSING_APPLY')
        self.assertIn('apply', item['message'])

    def test_accepted_shapes_are_silent(self):
        for source in ('export function apply(ctx) {}',
                       'export async function apply(ctx) {}',
                       'export const apply = (ctx) => {}',
                       'export { apply } from "./inner.mjs"',
                       'export default { apply() {} }'):
            self.assertEqual(tools.plugin_shape_warnings(source), [], source)

    def test_empty_source_is_silent_because_persist_rejects_it(self):
        self.assertEqual(tools.plugin_shape_warnings(None), [])
        with self.assertRaises(tools.ToolError):
            tools.persist_plugin({'toolId': 'x', 'source': '   '})


class EnvelopeShapeTest(unittest.TestCase):
    """契约一致性：Envelope 保留键不得被上游 payload 覆盖（schema 里是 const "1.1"）。"""

    def test_payload_cannot_override_reserved_fields(self):
        body = tools.envelope('market.quote', 'rid-1', {
            'schemaVersion': '2.0', 'fetchedAt': '2020-01-01T00:00:00+08:00', 'ok': False, 'price': 1})
        self.assertEqual(body['schemaVersion'], tools.SCHEMA_VERSION)
        self.assertIs(body['ok'], True)
        self.assertTrue(body['fetchedAt'].endswith('Z'), 'fetchedAt 必须是 now_iso() 的 UTC 口径')
        self.assertEqual(body['data']['schemaVersion'], '2.0', '上游原值仍需在 data 里可取')
        self.assertEqual(body['price'], 1, '非保留键照常平铺到顶层')

    def test_warnings_entries_are_objects_with_code_and_message(self):
        for item in tools.plugin_shape_warnings('export const x=1\n'):
            self.assertIsInstance(item, dict)
            self.assertTrue({'code', 'message'} <= set(item))


class GitSyncTest(unittest.TestCase):
    """Git 资产同步：入参校验在 tools.py，安全判定在 scripts/git/asset-sync.py（全程不碰网络）。"""

    def _scratch_repo(self, root: pathlib.Path, remote: str) -> pathlib.Path:
        repo = root / 'drill'
        repo.mkdir()
        for args in (['init', '-q'], ['config', 'user.email', 'drill@example.com'],
                     ['config', 'user.name', 'drill'], ['remote', 'add', 'origin', remote]):
            subprocess.run(['git', *args], cwd=str(repo), check=True, capture_output=True)
        (repo / 'a.md').write_text('hello\n', encoding='utf-8')
        return repo

    @staticmethod
    def _asset_sync():
        spec = importlib.util.spec_from_file_location(
            'asset_sync_probe', pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'git' / 'asset-sync.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_alias_table_holds_only_real_repositories(self):
        """别名表是仓库清单的真相源；死别名会让调用方误判"有仓库没推"
        （2026-09-21 清理：practice 只是 ai 的子目录，Secrets/crush/MobileClaw 本机已不存在）。"""
        mod = self._asset_sync()
        for name, path in mod.ALIASES.items():
            self.assertTrue(pathlib.Path(path).is_dir(), f'别名 {name} 指向不存在的目录')
            probed = subprocess.run(['git', '-C', str(path), 'rev-parse', '--is-inside-work-tree'],
                                    capture_output=True, text=True)
            self.assertEqual(probed.stdout.strip(), 'true', f'别名 {name} 不是 Git 仓库')

    def test_absolute_repo_path_with_spaces_is_valid(self):
        """Application Support 路径含空格时仍能进入仓库脚本，由脚本判断仓库状态。"""
        with mock.patch.object(tools, 'run', return_value={
                'timedOut': False, 'stdout': '{"ok":true,"repos":[]}', 'stderr': ''}) as run:
            tools.git_sync({'repos': ['/Users/mac/Library/Application Support/DeepSeekHarness/ai']})
        self.assertIn('/Users/mac/Library/Application Support/DeepSeekHarness/ai', run.call_args.args[1])

    def test_argument_validation(self):
        cases = [({'repos': None}, 'INVALID_REPOS'), ({'repos': []}, 'INVALID_REPOS'),
                 ({'repos': ['a'] * 11}, 'INVALID_REPOS'), ({'repos': [';rm -rf /']}, 'INVALID_REPOS'),
                 ({'repos': ['drill'], 'apply': True}, 'INVALID_MESSAGE'),
                 ({'repos': ['drill'], 'apply': True, 'message': 'x' * 4001}, 'MESSAGE_TOO_LARGE')]
        for args, code in cases:
            with self.subTest(args=args), self.assertRaises(tools.ToolError) as ctx:
                tools.git_sync(args)
            self.assertEqual(ctx.exception.code, code)

    def test_backup_filter_keeps_source_named_backup(self):
        """备份排除只认"这名字本身是备份件"；源码类文件带 backup 一词必须照常提交
        （2026-09-21 实测：test_backup_retention.py 被整词判定退回，卡在本地没推上去）。"""
        is_backup = self._asset_sync().is_backup
        for path in ('Project/practice/practice-back/tests/test_backup_retention.py',
                     'unified_daemon/backup_job.py', 'notes/backup.md', 'db/main.sqlite3',
                     'scripts/backup.py', 'pages/quiz.js'):
            self.assertFalse(is_backup(path), f'{path} 是正式文件，不该被当备份退回')
        for path in ('frpc-mac.toml.bak', 'seed.sql.bak', 'backup/2026-09-20.sql',
                     'PracticeBackup.zip', 'data-backup-2026.tar', 'notes.txt~'):
            self.assertTrue(is_backup(path), f'{path} 是备份件，不该进提交')

    def test_inventory_reports_changes_without_writing(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._scratch_repo(pathlib.Path(td), 'git@github.com:lbzz1906712915/drill.git')
            payload = tools.git_sync({'repos': [str(repo)]})
            item = payload['repos'][0]
            self.assertEqual(item['status'], 'ready', item)
            self.assertEqual(item['changed'], ['a.md'])
            self.assertEqual(item['branch'], 'main')
            self.assertEqual(tools.run('git', ['status', '--porcelain'], repo)['stdout'].strip(),
                             '?? a.md', '盘点必须是只读的')

    def test_foreign_origin_is_blocked_before_any_write(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._scratch_repo(pathlib.Path(td), 'git@github.com:someoneelse/drill.git')
            payload = tools.git_sync({'repos': [str(repo)], 'apply': True, 'message': 'x'})
            item = payload['repos'][0]
            self.assertEqual(item['status'], 'blocked', item)
            self.assertIn('lbzz1906712915', item['reason'])
            self.assertEqual(tools.run('git', ['log', '--oneline'], repo)['exitCode'], 128,
                             '被拦下时不得产生提交')

    def test_new_secret_like_file_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._scratch_repo(pathlib.Path(td), 'git@github.com:lbzz1906712915/drill.git')
            (repo / 'token.txt').write_text('ghp_' + 'A' * 36 + '\n', encoding='utf-8')
            payload = tools.git_sync({'repos': [str(repo)], 'apply': True, 'message': 'x'})
            item = payload['repos'][0]
            self.assertEqual(item['status'], 'blocked', item)
            self.assertEqual(item['secretPaths'], ['token.txt'])


class SecretStoreTest(unittest.TestCase):
    """统一密钥库：按分类读写明文密钥/配置，0600 落盘，整分类覆盖。"""

    def _vault_file(self, td):
        self.vault = pathlib.Path(td) / 'vault.json'
        self._patcher = mock.patch.object(tools, 'VAULT_FILE', self.vault)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)
        return self.vault

    def test_store_requires_data(self):
        with tempfile.TemporaryDirectory() as td:
            self._vault_file(td)
            for body in ({}, {'note': 'x'}, {'data': None}, {'data': 'str'}):
                with self.subTest(body=body), self.assertRaises(tools.ToolError) as ctx:
                    tools.secret_store('github', body)
                self.assertEqual(ctx.exception.code, 'INVALID_ARGUMENT')

    def test_category_must_be_valid_slug(self):
        with tempfile.TemporaryDirectory() as td:
            self._vault_file(td)
            for cat in ('Github', 'has space', 'a/b', '',):
                with self.subTest(cat=cat), self.assertRaises(tools.ToolError) as ctx:
                    tools.secret_get(cat)
                self.assertEqual(ctx.exception.code, 'INVALID_ARGUMENT')

    def test_store_persists_to_sandboxed_file(self):
        with tempfile.TemporaryDirectory() as td:
            vault = self._vault_file(td)
            payload = tools.secret_store('github', {'data': {'token': 'ghp_ABC'}, 'note': '第一次'})
            self.assertTrue(payload['exists'])
            self.assertEqual(payload['category'], 'github')
            self.assertTrue(vault.exists(), '密钥库文件应已落盘')
            # 含明文密钥的文件必须 0600
            self.assertEqual(vault.stat().st_mode & 0o777, 0o600)
            self.assertIn('ghp_ABC', vault.read_text(encoding='utf-8'))
            # 实现写入的是模块级 VAULT_FILE（已被钉到沙箱路径），真实路径不会被碰
            self.assertTrue(tools.VAULT_FILE == self.vault)

    def test_get_returns_stored_category(self):
        with tempfile.TemporaryDirectory() as td:
            self._vault_file(td)
            tools.secret_store('frp', {'data': {'server': {'host': '8.137.213.214'}}, 'note': '备注'})
            data = tools.secret_get('frp')
            self.assertTrue(data['exists'])
            self.assertEqual(data['category'], 'frp')
            self.assertEqual(data['data']['server']['host'], '8.137.213.214')
            self.assertEqual(data['note'], '备注')

    def test_get_missing_category_is_not_error(self):
        with tempfile.TemporaryDirectory() as td:
            self._vault_file(td)
            data = tools.secret_get('missing-cat')
            self.assertFalse(data['exists'])
            self.assertIsNone(data['data'])

    def test_store_overwrites_same_category_only(self):
        with tempfile.TemporaryDirectory() as td:
            self._vault_file(td)
            tools.secret_store('github', {'data': {'token': 'old'}})
            tools.secret_store('github', {'data': {'token': 'new'}})
            tools.secret_store('frp', {'data': {'proxies': [{'remotePort': 13981}]}})
            gh = tools.secret_get('github')
            self.assertEqual(gh['data']['token'], 'new', '同分类覆盖为新值')
            self.assertEqual(tools.secret_get('frp')['data']['proxies'][0]['remotePort'], 13981)
            self.assertEqual(tools.secret_list()['count'], 2, '不同分类各自保留')

    def test_list_and_source(self):
        with tempfile.TemporaryDirectory() as td:
            self._vault_file(td)
            tools.secret_store('llm', {'data': {'providers': []}, 'source': 'manual'})
            lst = tools.secret_list()
            self.assertEqual(lst['count'], 1)
            self.assertEqual(lst['categories'][0]['name'], 'llm')
            self.assertEqual(tools.secret_get('llm')['source'], 'manual')


class DeviceBusyTest(unittest.TestCase):
    """繁忙设备：状态文件可沙箱化，登记/解除/守卫全程不碰真机。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.busy_file = pathlib.Path(self.tmp.name) / 'device-busy.json'
        patcher = mock.patch.object(tools, 'BUSY_FILE', self.busy_file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_empty_state_means_all_allowed(self):
        payload = tools.busy_devices()
        self.assertEqual(payload['busy'], [])
        self.assertEqual(payload['busyCount'], 0)
        self.assertIn('默认可安装调试', payload['policy'])

    def test_set_and_unset_roundtrip(self):
        out = tools.set_busy({'deviceSerial': 'drill-serial', 'note': '测试中'})
        self.assertTrue(out['applied'])
        self.assertTrue(out['busy'], 'busy 键保持清单列表，不被动作布尔覆盖')
        self.assertEqual(out['deviceSerial'], 'drill-serial')
        stored = tools.busy_devices()
        self.assertEqual([e['deviceSerial'] for e in stored['busy']], ['drill-serial'])
        self.assertEqual(stored['busy'][0]['note'], '测试中')
        # 状态只落沙箱文件；线上文件即便存在也绝不混入演练序列号
        self.assertTrue(self.busy_file.exists())
        live = config.STATE_DIR / 'device-busy.json'
        self.assertNotIn('drill-serial', live.read_text(encoding='utf-8') if live.exists() else '')
        out = tools.set_busy({'deviceSerial': 'drill-serial', 'busy': False})
        self.assertFalse(out['applied'])
        self.assertEqual(tools.busy_devices()['busyCount'], 0)

    def test_unset_missing_is_idempotent(self):
        out = tools.set_busy({'deviceSerial': 'ghost', 'busy': False})
        self.assertFalse(out['applied'])

    def test_serial_validation(self):
        cases = [{}, {'deviceSerial': '   '}, {'deviceSerial': 123},
                 {'deviceSerial': 'x' * 201}, {'deviceSerial': 'x', 'busy': 'yes'},
                 {'deviceSerial': 'x', 'note': 1}]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(tools.ToolError):
                tools.set_busy(args)

    def test_key_folds_to_physical_serial(self):
        with mock.patch.object(tools, 'connected_devices', return_value=['t1']), \
             mock.patch.object(tools, '_physical_serial', return_value='PHYS-1'):
            self.assertEqual(tools.busy_key_for_device('whatever-name'), 'PHYS-1')
        # 离线：没有探测对象，别名仍要折算，字面值兜底
        with mock.patch.object(tools, 'DEVICE_ALIASES', {'tab': 'drill-tab-serial'}), \
             mock.patch.object(tools, 'connected_devices',
                               side_effect=tools.ToolError('DEVICE_NOT_FOUND', 'x', 409, True)):
            self.assertEqual(tools.busy_key_for_device('tab'), 'drill-tab-serial')
            self.assertEqual(tools.busy_key_for_device('raw-serial'), 'raw-serial')

    def test_install_skips_busy_device_and_rejects_when_all_busy(self):
        apk = pathlib.Path(self.tmp.name) / 'drill.apk'
        apk.write_bytes(b'apk')
        project = {'root': self.tmp.name, 'apk': str(apk), 'packageName': 'com.drill'}
        ok = {'ok': True, 'stdout': 'Success', 'stderr': '', 'exitCode': 0, 'timedOut': False}
        verify = {'ok': True, 'stdout': 'package:/data/app/com.drill/base.apk',
                  'stderr': '', 'exitCode': 0, 'timedOut': False}
        run_stub = lambda *a, **k: (verify if 'pm' in a[1]
                                    else ({**ok, 'stdout': ''} if 'settings' in a[1] else ok))
        dev = mock.patch.object(tools, 'connected_devices', return_value=['t-busy', 't-free'])
        phys = mock.patch.object(tools, '_physical_serial',
                                 side_effect=lambda t: 'PHYS-BUSY' if t == 't-busy' else 'PHYS-FREE')
        with dev, phys:
            tools.set_busy({'deviceSerial': 'PHYS-BUSY', 'note': '占用中'})
        with dev, phys, mock.patch.object(tools, 'run', side_effect=run_stub):
            payload = tools.install_apk(project, None)
        self.assertEqual(payload['installedDeviceIds'], ['PHYS-FREE'])
        self.assertEqual(payload['skippedDevices'][0]['deviceSerial'], 'PHYS-BUSY')
        # 两台全忙：不装任何一台，409 明示
        with mock.patch.object(tools, 'connected_devices', return_value=['t-free']), \
             mock.patch.object(tools, '_physical_serial', return_value='PHYS-FREE'):
            tools.set_busy({'deviceSerial': 'PHYS-FREE'})
        with dev, phys, mock.patch.object(tools, 'run', side_effect=run_stub) as run_mock:
            with self.assertRaises(tools.ToolError) as ctx:
                tools.install_apk(project, None)
        self.assertEqual(ctx.exception.code, 'DEVICE_BUSY')
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.details['busyDevices'], ['PHYS-BUSY', 'PHYS-FREE'])
        run_mock.assert_not_called()

    def test_build_rejected_before_any_build_when_all_default_targets_busy(self):
        ran = []
        with mock.patch.object(tools, 'connected_devices', return_value=['t1']), \
             mock.patch.object(tools, '_physical_serial', return_value='PHYS-1'), \
             mock.patch.object(tools, 'run', side_effect=lambda *a, **k: ran.append(a)):
            tools.set_busy({'deviceSerial': 'PHYS-1'})
            with self.assertRaises(tools.ToolError) as ctx:
                tools.build_project({'project': 'harness'})
        self.assertEqual(ctx.exception.code, 'DEVICE_BUSY')
        self.assertEqual(ran, [], '默认目标全部繁忙时连构建命令都不能起')

    def test_corrupt_state_fails_closed(self):
        self.busy_file.write_text('{oops', encoding='utf-8')
        with self.assertRaises(tools.ToolError) as ctx:
            tools.busy_devices()
        self.assertEqual(ctx.exception.code, 'DEVICE_BUSY_STATE_UNREADABLE')

    def test_build_reply_carries_debug_target_judgment(self):
        """装完回执带的是开关判定出来的调试目标（可能不是装过的那台），不是"装过哪台"。"""
        ok = {'ok': True, 'stdout': '', 'stderr': '', 'exitCode': 0, 'timedOut': False}
        judged = {'devices': [], 'debugTarget': {
            'usable': True, 'key': 'phone', 'name': 'Redmi K80 Ultra', 'serial': 'PHYS-PHONE',
            'transport': 't-phone', 'reason': '唯一空闲在线设备（设备卡开关打开），设备侧调试就用它'}}
        with mock.patch.object(tools, 'connected_devices', return_value=['t-free']), \
             mock.patch.object(tools, '_physical_serial', return_value='PHYS-FREE'), \
             mock.patch.object(tools, 'run', return_value=ok), \
             mock.patch.object(tools, 'install_apk', return_value={'installedDeviceIds': ['PHYS-FREE']}), \
             mock.patch.object(tools, 'debug_targets', return_value=judged):
            payload = tools.build_project({'project': 'harness'})
        self.assertEqual(payload['installedDeviceIds'], ['PHYS-FREE'])
        self.assertEqual(payload['debugTarget'], judged['debugTarget'])


class RotationGuardTest(unittest.TestCase):
    """横竖屏锁定复原：厂商安装器装机期间会改掉它，工具必须装后写回用户装前的值（全打桩，不碰真机）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(tools, 'BUSY_FILE', pathlib.Path(self.tmp.name) / 'device-busy.json')
        patcher.start()
        self.addCleanup(patcher.stop)
        apk = pathlib.Path(self.tmp.name) / 'drill.apk'
        apk.write_bytes(b'apk')
        self.project = {'root': self.tmp.name, 'apk': str(apk), 'packageName': 'com.drill'}

    def _adb(self, states, writes, flip=None, install_ok=True):
        def done(stdout=''):
            return {'ok': True, 'exitCode': 0, 'signal': None, 'stdout': stdout,
                    'stderr': '', 'timedOut': False}

        def fake(command, args, cwd, env=None, timeout_ms=120000):
            if 'install' in args:
                if flip:
                    states.update(flip)   # 装机过程中厂商安装器把开关改了
                return done('Success') if install_ok else {'ok': False, 'exitCode': 1, 'signal': None,
                                                           'stdout': '', 'stderr': 'INSTALL_FAILED_TO_USER',
                                                           'timedOut': False}
            if 'get' in args:
                return done(states.get(args[-1], 'null'))
            if 'put' in args:
                writes.append((args[-2], args[-1]))
                states[args[-2]] = args[-1]
                return done()
            if 'pm' in args:
                return done('package:/data/app/com.drill/base.apk')
            return done('')
        return fake

    def _install(self, states, flip=None, install_ok=True):
        self.states, self.writes = states, []
        with mock.patch.object(tools, 'connected_devices', return_value=['t1']), \
             mock.patch.object(tools, '_physical_serial', return_value='PHYS-1'), \
             mock.patch.object(tools, 'run',
                               side_effect=self._adb(states, self.writes, flip, install_ok)):
            payload = tools.install_apk(self.project, None)
        return payload

    def test_flip_during_install_is_restored(self):
        """被改动就复原：写回的是用户装前的值，回执里说清动了哪几项。"""
        payload = self._install({'accelerometer_rotation': '1', 'user_rotation': '0'},
                                flip={'accelerometer_rotation': '0'})
        self.assertEqual(self.writes, [('accelerometer_rotation', '1')], '只写被改掉的那一项')
        self.assertEqual(self.states, {'accelerometer_rotation': '1', 'user_rotation': '0'},
                         '设备状态回到装前')
        guard = payload['rotationGuard'][0]
        self.assertEqual(guard['deviceSerial'], 'PHYS-1')
        self.assertEqual(guard['before'], {'accelerometer_rotation': '1', 'user_rotation': '0'})
        self.assertEqual([r['key'] for r in guard['restored']], ['accelerometer_rotation'])
        self.assertEqual(guard['restored'][0]['flippedTo'], '0')

    def test_unchanged_lock_writes_nothing(self):
        """没人改动时一个字节都不写：守卫不是"每次装完都 put 一遍"。"""
        payload = self._install({'accelerometer_rotation': '0', 'user_rotation': '0'})
        self.assertEqual(self.writes, [])
        guard = payload['rotationGuard'][0]
        self.assertTrue(guard['baseline'])
        self.assertEqual(guard['restored'], [])

    def test_no_baseline_never_writes(self):
        """装前读不到基准（旧系统、无权限）就不许写：没有基准的"复原"就是瞎猜。"""
        payload = self._install({}, flip={'accelerometer_rotation': '0'})
        self.assertEqual(self.writes, [])
        guard = payload['rotationGuard'][0]
        self.assertFalse(guard['baseline'])
        self.assertEqual(guard['restored'], [])

    def test_failed_install_still_restores(self):
        """装失败也要收尾复原：厂商安装器可能已经改过了，异常不能把活儿漏掉。"""
        with self.assertRaises(tools.ToolError):
            self._install({'accelerometer_rotation': '1'}, flip={'accelerometer_rotation': '0'},
                          install_ok=False)
        self.assertEqual(self.writes, [('accelerometer_rotation', '1')])


class BiliExtractTest(unittest.TestCase):
    """GET /v1/bili：入参校验 + 脚本失败码透传（不联网，run 打桩）。"""

    def _fake_run(self, stdout='', timed_out=False):
        return mock.patch.object(
            tools, 'run',
            return_value={'ok': True, 'exitCode': 0, 'signal': None, 'stdout': stdout,
                          'stderr': '', 'timedOut': timed_out})

    def test_url_is_required(self):
        with self.assertRaises(tools.ToolError) as ctx:
            tools.bili_extract({'url': ['']})
        self.assertEqual(ctx.exception.code, 'INVALID_ARGUMENT')

    def test_success_passthrough(self):
        payload = {'ok': True, 'video': {'bvid': 'BV18J8i6cEji'}, 'segmentCount': 2,
                   'transcript': '今天交大会怎么简单看估值', 'segments': []}
        with self._fake_run(stdout=json.dumps(payload, ensure_ascii=False)):
            warn, out = tools.bili_extract({'url': ['BV18J8i6cEji']})
        self.assertEqual(out['video']['bvid'], 'BV18J8i6cEji')
        self.assertEqual(out['segmentCount'], 2)
        self.assertEqual(warn, [])

    def test_warnings_extracted_from_payload(self):
        payload = {'ok': True, 'video': {}, 'segmentCount': 1, 'transcript': 'x',
                   'segments': [], 'warnings': ['bili-audio-partial: 仅覆盖 35%']}
        with self._fake_run(stdout=json.dumps(payload, ensure_ascii=False)):
            warn, out = tools.bili_extract({'url': ['BV18J8i6cEji']})
        self.assertEqual(warn, ['bili-audio-partial: 仅覆盖 35%'])
        self.assertNotIn('warnings', out)

    def test_script_failure_code_passthrough(self):
        fail_doc = json.dumps({'ok': False, 'errorCode': 'BILI_VIDEO_NOT_FOUND',
                               'message': '视频信息获取失败', 'status': 404, 'retryable': False},
                              ensure_ascii=False)
        with self._fake_run(stdout=fail_doc):
            with self.assertRaises(tools.ToolError) as ctx:
                tools.bili_extract({'url': ['BV0000000000']})
        self.assertEqual(ctx.exception.code, 'BILI_VIDEO_NOT_FOUND')
        self.assertEqual(ctx.exception.status, 404)
        self.assertFalse(ctx.exception.retryable)

    def test_empty_output_maps_to_bili_upstream(self):
        with self._fake_run(stdout='  '):
            with self.assertRaises(tools.ToolError) as ctx:
                tools.bili_extract({'url': ['BV18J8i6cEji']})
        self.assertEqual(ctx.exception.code, 'BILI_UPSTREAM')
        self.assertTrue(ctx.exception.retryable)

    def test_timeout_maps_to_upstream_timeout(self):
        with self._fake_run(timed_out=True):
            with self.assertRaises(tools.ToolError) as ctx:
                tools.bili_extract({'url': ['BV18J8i6cEji']})
        self.assertEqual(ctx.exception.code, 'UPSTREAM_TIMEOUT')
        self.assertTrue(ctx.exception.retryable)


class MarketSentimentTest(unittest.TestCase):
    """kind=sentiment：入参校验与脚本参数透传（不碰网络）。"""

    def test_boards_validation(self):
        for bad in ('xx', 'BK0433;rm', 'BK0433,'):
            with self.subTest(bad=bad):
                with self.assertRaises(tools.ToolError) as ctx:
                    tools.market_sentiment({'boards': [bad]})
                self.assertEqual(ctx.exception.code, 'INVALID_SYMBOL')

    def test_args_passthrough(self):
        captured = {}
        orig = tools.run_json_command

        def fake(script, args, op, timeout_ms=30000):
            captured.update(script=script, args=list(args), timeout=timeout_ms)
            return {'ok': True, 'warnings': ['w1']}

        tools.run_json_command = fake
        try:
            payload, warn = tools.market_sentiment({})
            self.assertEqual(captured['script'], 'sentiment_fetch.py')
            self.assertEqual(captured['args'], [])
            self.assertEqual(captured['timeout'], 60000)
            self.assertEqual(warn, ['w1'], 'payload 的 warnings 必须上提到返回元组')
            self.assertNotIn('warnings', payload)
            payload, warn = tools.market_sentiment({'guba': ['true'], 'boards': ['BK0433,BK0475']})
            self.assertEqual(captured['args'], ['--guba', '--boards', 'BK0433,BK0475'])
            self.assertEqual(captured['timeout'], 120000)
        finally:
            tools.run_json_command = orig

    def test_dispatch_market_extracts_tuple_warnings(self):
        orig = tools.run_json_command

        def fake(script, args, op, timeout_ms=30000):
            return {'ok': True, 'warnings': ['sentiment-history-building: x']}

        tools.run_json_command = fake
        try:
            op, payload, warn = tools.dispatch_market({'kind': ['sentiment']})
            self.assertEqual(op, 'market.sentiment')
            self.assertEqual(warn, ['sentiment-history-building: x'])
            self.assertNotIn('warnings', payload)
        finally:
            tools.run_json_command = orig

class EnvelopeReservedTest(unittest.TestCase):
    """payload 不得覆盖 Envelope 保留键（含平铺后的 data/operation，2026-09-14 审计）。"""

    def test_payload_cannot_clobber_envelope(self):
        from unified_daemon import tools
        payload = {'schemaVersion': '2.0', 'ok': False, 'fetchedAt': 'naive-local',
                   'operation': 'fake-op', 'data': 'inner', 'service': 'evil', 'value': 1}
        env = tools.envelope('op/test', 'rid-1', payload)
        self.assertEqual(env['schemaVersion'], tools.SCHEMA_VERSION)
        self.assertIs(env['ok'], True)
        self.assertNotEqual(env['fetchedAt'], 'naive-local')
        self.assertEqual(env['operation'], 'op/test')
        self.assertEqual(env['service'], tools.SERVICE_ID)
        self.assertEqual(env['data'], payload)
        self.assertEqual(env['value'], 1)


if __name__ == '__main__':
    unittest.main()
