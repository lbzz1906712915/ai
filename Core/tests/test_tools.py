"""tools 工具面测试：Git 资产同步入参、安全判定与别名表真实性等。"""
import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from guard import config, tools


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
            tools.git_sync({'repos': ['/Users/mac/AI']})
        self.assertIn('/Users/mac/AI', run.call_args.args[1])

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
                     'guard/backup_job.py', 'notes/backup.md', 'db/main.sqlite3',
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

    def test_daily_groups_by_top_level_dir(self):
        """推送分组：Project/<子项目> 各自一组，其余按顶层目录，根文件单独一组。"""
        group_of = self._asset_sync().group_of
        self.assertEqual(group_of('Project/guard/guard/schedule.py'), 'Project/guard')
        self.assertEqual(group_of('Project/fangcun/android/app/a.kt'), 'Project/fangcun')
        self.assertEqual(group_of('assets/memory/a.md'), 'assets')
        self.assertEqual(group_of('AGENTS.md'), '__root__')

    def test_daily_commit_message_is_mechanical_and_elided(self):
        mod = self._asset_sync()
        files = [f'Project/guard/f{i}.py' for i in range(20)]
        msg = mod.commit_message('Project/guard', files, '20 files changed, 3 insertions(+)')
        self.assertTrue(msg.startswith('chore(auto): 同步 Project/guard（20 个文件）'))
        self.assertIn('另有 5 个文件', msg)
        self.assertIn('20 files changed', msg)

    def test_daily_makes_one_commit_per_group_and_pushes_once(self):
        """每日推送：一个目录一条提交，注释机械生成，最后只推一次（离线裸仓库验全程）。"""
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            bare = root / 'lbzz1906712915' / 'drill.git'
            bare.parent.mkdir(parents=True)
            subprocess.run(['git', 'init', '--bare', '-q', str(bare)], check=True)
            repo = self._scratch_repo(root, str(bare))
            (repo / 'Project' / 'guard').mkdir(parents=True)
            (repo / 'Project' / 'guard' / 'a.py').write_text('x = 1\n', encoding='utf-8')
            (repo / 'assets').mkdir()
            (repo / 'assets' / 'm.md').write_text('# m\n', encoding='utf-8')
            item = self._asset_sync().daily('drill', repo)
            self.assertEqual(item['status'], 'pushed', item)
            groups = {c['group'] for c in item['commits']}
            self.assertEqual(groups, {'__root__', 'Project/guard', 'assets'})
            self.assertTrue(all(c['commit'] for c in item['commits']), item['commits'])
            subjects = subprocess.run(['git', '-C', str(repo), 'log', '--format=%s'],
                                      capture_output=True, text=True).stdout.strip().splitlines()
            self.assertEqual(len(subjects), 3)
            for line in subjects:
                self.assertTrue(line.startswith('chore(auto): 同步 '), line)
            remote_count = subprocess.run(['git', '-C', str(bare), 'rev-list', '--count', 'HEAD'],
                                          capture_output=True, text=True).stdout.strip()
            self.assertEqual(remote_count, '3', '三条提交都该推到 origin')

    def test_daily_stages_deletions(self):
        """删掉的文件也要能进提交：`git add -- 已删路径` 会 pathspec 报错，必须用 -A。"""
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            bare = root / 'lbzz1906712915' / 'drill.git'
            bare.parent.mkdir(parents=True)
            subprocess.run(['git', 'init', '--bare', '-q', str(bare)], check=True)
            repo = self._scratch_repo(root, str(bare))
            (repo / 'gone.md').write_text('bye\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(repo), 'add', '-A'], check=True)
            subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'seed'], check=True)
            (repo / 'gone.md').unlink()
            item = self._asset_sync().daily('drill', repo)
            self.assertEqual(item['status'], 'pushed', item)
            names = subprocess.run(['git', '-C', str(repo), 'show', '--name-status', '--format='],
                                   capture_output=True, text=True).stdout.split()
            self.assertEqual(names[0], 'D')
            self.assertEqual(names[1], 'gone.md')

    def test_daily_blocks_oversized_file_before_commit(self):
        """单文件超 100MB 推上去也会被 GitHub 拒，脚本要在提交前就拦下。"""
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            bare = root / 'lbzz1906712915' / 'drill.git'
            bare.parent.mkdir(parents=True)
            subprocess.run(['git', 'init', '--bare', '-q', str(bare)], check=True)
            repo = self._scratch_repo(root, str(bare))
            big = repo / 'big.bin'
            with open(big, 'wb') as fh:
                fh.write(b'0')
                fh.seek(101 * 1024 * 1024)
                fh.write(b'0')
            mod = self._asset_sync()
            item = mod.daily('drill', repo)
            self.assertEqual(item['status'], 'blocked', item)
            self.assertIn('big.bin', item['bigPaths'])
            no_head = subprocess.run(['git', '-C', str(repo), 'rev-parse', '--verify', 'HEAD'],
                                     capture_output=True, text=True)
            self.assertNotEqual(no_head.returncode, 0, '拦下的文件不该产生任何提交')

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
                tools.build_project({'project': 'service-manager'})
        self.assertEqual(ctx.exception.code, 'DEVICE_BUSY')
        self.assertEqual(ran, [], '默认目标全部繁忙时连构建命令都不能起')

    def test_build_without_any_device_drops_artifact_to_tmp(self):
        """一台都没连：照常构建、不安装，产物落临时目录并回路径（2026-11-01 用户定）。"""
        root = pathlib.Path(self.tmp.name) / 'proj'
        apk = root / 'out' / 'app-debug.apk'
        apk.parent.mkdir(parents=True)
        apk.write_bytes(b'apk-bytes')
        project = {'root': str(root), 'apk': 'out/app-debug.apk', 'name': 'Drill',
                   'build': ['/bin/true']}
        ok = {'ok': True, 'stdout': '', 'stderr': '', 'exitCode': 0, 'timedOut': False}
        judged = {'devices': [], 'debugTarget': {'usable': False, 'reason': '无设备'}}
        with mock.patch.object(tools, 'PROJECTS', {'drill': project}), \
             mock.patch.object(tools, 'connected_devices',
                               side_effect=tools.ToolError('DEVICE_NOT_FOUND', 'none', 409, True)), \
             mock.patch.object(tools, 'run', return_value=ok), \
             mock.patch.object(tools, 'install_apk') as inst, \
             mock.patch.object(tools.config, 'TMP_DIR', pathlib.Path(self.tmp.name) / 'ai-tmp'), \
             mock.patch.object(tools.config, 'DL_ROOT', pathlib.Path(self.tmp.name) / 'dl'), \
             mock.patch.object(tools, 'debug_targets', return_value=judged):
            payload = tools.build_project({'project': 'drill'})
        inst.assert_not_called()
        self.assertTrue(payload['noDevice'])
        self.assertFalse(payload['installed'])
        # 无设备也要发布：对外链接必须跟着最新构建走
        self.assertTrue(payload['published']['ok'])
        self.assertEqual(payload['published']['url'], '/dl/drill-latest.apk')
        self.assertEqual(payload['debugTarget'], judged['debugTarget'])
        dropped = pathlib.Path(payload['artifactPath'])
        self.assertTrue(dropped.exists())
        self.assertEqual(dropped.read_bytes(), b'apk-bytes')

    def test_build_explicit_missing_device_still_errors(self):
        """明确点名了设备却找不到：仍报 DEVICE_NOT_FOUND，不静默降级成只构建。"""
        with mock.patch.object(tools, 'connected_devices',
                               side_effect=tools.ToolError('DEVICE_NOT_FOUND', 'x', 409, True)), \
             mock.patch.object(tools, 'run') as run_mock:
            with self.assertRaises(tools.ToolError) as ctx:
                tools.build_project({'project': 'service-manager', 'device': 'phone'})
        self.assertEqual(ctx.exception.code, 'DEVICE_NOT_FOUND')
        run_mock.assert_not_called()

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
             mock.patch.object(tools.config, 'DL_ROOT', pathlib.Path(self.tmp.name) / 'dl'), \
             mock.patch.object(tools, 'debug_targets', return_value=judged):
            payload = tools.build_project({'project': 'service-manager'})
        self.assertEqual(payload['installedDeviceIds'], ['PHYS-FREE'])
        self.assertEqual(payload['debugTarget'], judged['debugTarget'])


class DeviceDiscoveryCacheTest(unittest.TestCase):
    """设备发现快慢路拆分（2026-11-11）：/status 快路吃缓存不碰 adb，繁忙态仍即时生效。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.busy_file = pathlib.Path(self.tmp.name) / 'device-busy.json'
        patcher = mock.patch.object(tools, 'BUSY_FILE', self.busy_file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_debug_targets_with_discovery_never_probes(self):
        """传缓存发现卡时不做任何实时探测；空闲在线的照旧给调试目标（口径不因缓存改变）。"""
        cards = [{'key': 'phone', 'name': 'Drill Phone', 'serial': 'PHYS-PHONE',
                  'transport': 't-phone', 'discovered': True},
                 {'key': 'tablet', 'name': 'Drill Tab', 'serial': 'drill-tab-serial',
                  'transport': '', 'discovered': False}]
        with mock.patch.object(tools, 'connected_devices') as probe, \
             mock.patch.object(tools, '_physical_serial') as serial:
            out = tools.debug_targets(discovery=cards)
        probe.assert_not_called()
        serial.assert_not_called()
        by_key = {c['key']: c for c in out['devices']}
        self.assertTrue(by_key['phone']['discovered'])
        self.assertFalse(by_key['phone']['busy'])
        self.assertTrue(by_key['phone']['debuggable'])
        self.assertFalse(by_key['tablet']['discovered'])
        self.assertTrue(out['debugTarget']['usable'])
        self.assertEqual(out['debugTarget']['key'], 'phone',
                         '唯一空闲在线设备的判定与现场发现同一口径')

    def test_busy_toggle_applies_live_over_cached_discovery(self):
        """缓存是发现快照，busy 是现贴文件读：开关状态不随缓存迟到。"""
        cards = [{'key': 'phone', 'name': 'Drill Phone', 'serial': 'PHYS-PHONE',
                  'transport': 't-phone', 'discovered': True},
                 {'key': 'tablet', 'name': 'Drill Tab', 'serial': 'drill-tab-serial',
                  'transport': '', 'discovered': False}]
        # 先在不打桩发现的条件下登记（设备不在线时折算成字面键），再让判定吃缓存
        with mock.patch.object(tools, 'connected_devices',
                               side_effect=tools.ToolError('DEVICE_NOT_FOUND', 'x', 409, True)):
            tools.set_busy({'deviceSerial': 'PHYS-PHONE', 'note': '占用中'})
        with mock.patch.object(tools, 'connected_devices') as probe, \
             mock.patch.object(tools, '_physical_serial') as serial:
            out = tools.debug_targets(discovery=cards)
        probe.assert_not_called()
        serial.assert_not_called()
        by_key = {c['key']: c for c in out['devices']}
        self.assertTrue(by_key['phone']['busy'])
        self.assertFalse(by_key['phone']['debuggable'], '繁忙中的设备不许给调试目标')

    def test_cache_serves_stale_without_blocking(self):
        """/status 快路：有缓存（哪怕过期）立刻回旧值，后台刷新只是被点起、不占请求线。"""
        from guard import snapshot
        cards = [{'key': 'phone', 'serial': 'S', 'transport': 't', 'discovered': True, 'name': 'x'},
                 {'key': 'tablet', 'serial': '', 'transport': '', 'discovered': False, 'name': 'y'}]
        with mock.patch.object(snapshot, '_discovery_cache',
                               {'cards': cards, 'at': 0.0}), \
             mock.patch.object(snapshot, '_discovery_refresh_async') as refresh:
            got = snapshot.device_discovery_cached()
        self.assertEqual(got, cards, '过期缓存也要立刻回，绝不在请求线上等发现')
        refresh.assert_called_once_with()

    def test_cache_warm_only_kicks_background(self):
        """warm=True 供守护启动预热：只点后台扫描，不返回值、不现场算。"""
        from guard import snapshot
        with mock.patch.object(snapshot, '_discovery_cache', {'cards': None, 'at': 0.0}), \
             mock.patch.object(snapshot, '_discovery_refresh_async') as refresh, \
             mock.patch.object(tools, 'discover_cards') as disc:
            got = snapshot.device_discovery_cached(warm=True)
        self.assertIsNone(got)
        refresh.assert_called_once_with()
        disc.assert_not_called()

    def test_cache_first_call_computes_inline(self):
        """没缓存（守护刚启动）才现场算一遍，算完落缓存。"""
        from guard import snapshot
        cards = [{'key': 'phone', 'serial': 'S', 'transport': '', 'discovered': False, 'name': 'x'},
                 {'key': 'tablet', 'serial': '', 'transport': '', 'discovered': False, 'name': 'y'}]
        with mock.patch.object(snapshot, '_discovery_cache', {'cards': None, 'at': 0.0}), \
             mock.patch.object(tools, 'discover_cards', return_value=cards) as disc:
            got = snapshot.device_discovery_cached()
            disc.assert_called_once_with()
            self.assertEqual(got, cards)
            self.assertEqual(snapshot._discovery_cache['cards'], cards)

    def test_snapshot_passes_cached_discovery(self):
        """/status 主路只把缓存卡递给 debug_targets，不再让它自己现场发现。"""
        from guard import snapshot
        cards = [{'key': 'phone', 'serial': 'S', 'transport': '', 'discovered': False, 'name': 'x'},
                 {'key': 'tablet', 'serial': '', 'transport': '', 'discovered': False, 'name': 'y'}]
        judged = {'devices': [], 'debugTarget': {'usable': False, 'reason': 'r'}}
        with mock.patch.object(snapshot, 'device_discovery_cached', return_value=cards) as cached, \
             mock.patch.object(tools, 'debug_targets', return_value=judged) as dt, \
             mock.patch.object(tools, 'discover_cards') as disc, \
             mock.patch.object(snapshot, 'discover_listeners', return_value=({}, {})), \
             mock.patch.object(snapshot, 'mac_processes', return_value=[]):
            payload = snapshot.snapshot('')
        cached.assert_called_once_with()
        dt.assert_called_once_with(discovery=cards)
        disc.assert_not_called()
        self.assertEqual(payload['debugTarget'], judged['debugTarget'])


class StaleWirelessTransportTest(unittest.TestCase):
    """adb 列表里的"假在线"：无线调试重开后端口变了，旧传输还挂着 device。

    不摘就会一路当在线——设备卡显示已连接、保活闸门判"都在线"从此不再重连
    （2026-11-13 平板实录）。"""

    def setUp(self):
        tools._TRANSPORT_ALIVE.clear()
        self.addCleanup(tools._TRANSPORT_ALIVE.clear)

    def test_dead_port_is_disconnected_and_device_reported_missing(self):
        state = {'devices': 'List of devices attached\n192.168.1.64:33917\tdevice\n'}
        calls = []

        def fake_run(binary, args, cwd, env, timeout):
            calls.append(list(args))
            if args[:1] == ['disconnect']:
                state['devices'] = 'List of devices attached\n'
            return {'ok': True, 'stdout': state['devices'] if args[:1] == ['devices'] else '',
                    'stderr': ''}

        class FakeClient:
            port_probe = staticmethod(lambda host, port, timeout=1: False)

            def autoconnect(self, force=False):
                return {'connected': []}

        with mock.patch.object(tools, 'run', side_effect=fake_run), \
             mock.patch.object(tools, '_wireless_autoconnect', return_value=FakeClient()):
            with self.assertRaises(tools.ToolError) as ctx:
                tools.connected_devices('tablet')
        self.assertEqual(ctx.exception.code, 'DEVICE_NOT_FOUND')
        self.assertTrue(any(c[:1] == ['disconnect'] for c in calls), '端口不通的旧传输要断开')

    def test_probe_result_is_cached_for_ttl(self):
        """探活结论 15 秒内复用：/status 每几秒判两台设备，不能每次都现探。"""
        hits = []

        class FakeClient:
            def port_probe(self, host, port, timeout=1):
                hits.append((host, port))
                return True

        with mock.patch.object(tools, '_wireless_autoconnect', return_value=FakeClient()):
            self.assertFalse(tools._wireless_transport_dead('192.168.1.64:33917'))
            self.assertFalse(tools._wireless_transport_dead('192.168.1.64:33917'))
        self.assertEqual(len(hits), 1)

    def test_usb_transport_is_never_probed(self):
        """序列号/USB 传输不做 TCP 探活（没有 ip:port 可探）。"""
        with mock.patch.object(tools, '_wireless_autoconnect') as client:
            self.assertFalse(tools._wireless_transport_dead('7PZHLB6DQKXWYDJN'))
        client.assert_not_called()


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


class InstallRetryTest(unittest.TestCase):
    """-r 报重复包时自动换 --no-streaming 重试一次（HyperOS 实测踩到，别让调用方手工补 adb）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(tools, 'BUSY_FILE', pathlib.Path(self.tmp.name) / 'device-busy.json')
        patcher.start()
        self.addCleanup(patcher.stop)
        apk = pathlib.Path(self.tmp.name) / 'drill.apk'
        apk.write_bytes(b'apk')
        self.project = {'root': self.tmp.name, 'apk': str(apk), 'packageName': 'com.drill'}
        self.calls = []

    def _ok(self, stdout=''):
        return {'ok': True, 'exitCode': 0, 'signal': None, 'stdout': stdout,
                'stderr': '', 'timedOut': False}

    def _adb(self, retry_ok=True):
        def fake(command, args, cwd, env=None, timeout_ms=120000):
            self.calls.append(list(args))
            if 'install' in args:
                if '--no-streaming' in args:
                    return self._ok('Success') if retry_ok else {
                        'ok': False, 'exitCode': 1, 'signal': None, 'stdout': '',
                        'stderr': 'adb: failed to install: INSTALL_FAILED_DUPLICATE_PACKAGE',
                        'timedOut': False}
                return {'ok': False, 'exitCode': 1, 'signal': None, 'stdout': '',
                        'stderr': 'adb: failed to install x.apk: Failure '
                                  '[INSTALL_FAILED_DUPLICATE_PACKAGE: Scanning Failed]',
                        'timedOut': False}
            if 'get' in args:
                return self._ok('null')
            if 'pm' in args:
                return self._ok('package:/data/app/com.drill/base.apk')
            return self._ok()
        return fake

    def _install(self, retry_ok=True):
        with mock.patch.object(tools, 'connected_devices', return_value=['t1']), \
             mock.patch.object(tools, '_physical_serial', return_value='PHYS-1'), \
             mock.patch.object(tools, 'run', side_effect=self._adb(retry_ok)):
            return tools.install_apk(self.project, None)

    def test_重复包自动换_no_streaming_重试(self):
        payload = self._install()
        self.assertEqual(payload['installedDeviceIds'], ['PHYS-1'])
        self.assertTrue(any('--no-streaming' in call for call in self.calls),
                        '第一次报了重复包，必须自动重试而不是直接抛错')

    def test_重试仍失败才报错且摘要给_adb_行(self):
        with self.assertRaises(tools.ToolError) as ctx:
            self._install(retry_ok=False)
        self.assertEqual(ctx.exception.code, 'INSTALL_FAILED')
        summary = ctx.exception.details['summary']
        self.assertIn('INSTALL_FAILED_DUPLICATE_PACKAGE', summary)
        self.assertNotIn('Performing Streamed Install', summary)


class FailureSummaryTest(unittest.TestCase):
    """失败摘要必须给定位行，不能拿 Gradle 的任务统计冒充（2026-11-20 实测：14 次构建里 5 次看不清真错）。"""

    def _summary(self, stdout='', stderr='', exit_code=1, timed_out=False):
        return tools._failure_summary({'stdout': stdout, 'stderr': stderr,
                                       'exitCode': exit_code, 'timedOut': timed_out})

    def test_优先编译器定位行(self):
        got = self._summary(
            stdout='> Task :app:compileDebugKotlin FAILED\n59 actionable tasks: 2 executed\n',
            stderr="e: file:///x/Foo.kt:12:5 Unresolved reference 'Bar'\n"
                   'FAILURE: Build failed with an exception.\n')
        self.assertTrue(got.startswith("e: file:///x/Foo.kt:12:5"), got)

    def test_没有编译错误时给失败任务(self):
        got = self._summary(stdout='> Task :app:packageDebug FAILED\n88 actionable tasks: 11 executed\n',
                            stderr='FAILURE: Build failed with an exception.\n')
        self.assertEqual(got, '> Task :app:packageDebug FAILED')

    def test_都没有就说清楚并指路_full(self):
        got = self._summary(stdout='> Task :app:packageDebug\n59 actionable tasks: 2 executed\n',
                            stderr='FAILURE: Build failed with an exception.\n'
                                   '> Run with --stacktrace option to get the stack trace.\n')
        self.assertIn('full=true', got)
        self.assertNotIn('actionable tasks', got)

    def test_详情不再重复塞一份_output(self):
        details = tools._process_failure_details(
            {'stdout': 'o', 'stderr': 'adb: failed to install: boom', 'exitCode': 1,
             'timedOut': False}, 'build', ['x'], '/tmp')
        self.assertNotIn('output', details)
        self.assertEqual(details['summary'], 'adb: failed to install: boom')


class MarketSentimentTest(unittest.TestCase):
    """kind=sentiment：入参校验与服务层直调入参（不碰网络）。

    2026-11-15：网关从"起 sentiment_fetch.py 子进程"改成进程内直调
    `guard.services.sentiment.report`（P3），断言随之从"脚本参数数组 + 超时"改成
    "服务函数 + 入参 + 超时"，校验点不变。
    """

    def test_boards_validation(self):
        for bad in ('xx', 'BK0433;rm', 'BK0433,'):
            with self.subTest(bad=bad):
                with self.assertRaises(tools.ToolError) as ctx:
                    tools.market_sentiment({'boards': [bad]})
                self.assertEqual(ctx.exception.code, 'INVALID_SYMBOL')

    def _spy(self, result):
        captured = {}
        orig = tools.run_service

        def fake(operation, fn, *args, timeout_ms=30000, **kwargs):
            captured.update(operation=operation, fn=fn, args=args, timeout=timeout_ms,
                            kwargs=kwargs)
            return result

        tools.run_service = fake
        self.addCleanup(setattr, tools, 'run_service', orig)
        return captured

    def test_args_passthrough(self):
        captured = self._spy({'ok': True, 'warnings': ['w1']})
        payload, warn = tools.market_sentiment({})
        self.assertIs(captured['fn'], tools.sentiment_service.report)
        self.assertEqual(captured['operation'], '情绪面')
        self.assertEqual(captured['kwargs'], {'guba': False, 'boards_filter': None})
        self.assertEqual(captured['timeout'], 60000)
        self.assertEqual(warn, ['w1'], 'payload 的 warnings 必须上提到返回元组')
        self.assertNotIn('warnings', payload)

        payload, warn = tools.market_sentiment({'guba': ['true'], 'boards': ['BK0433,BK0475']})
        self.assertEqual(captured['kwargs'], {'guba': True,
                                             'boards_filter': ['BK0433', 'BK0475']})
        self.assertEqual(captured['timeout'], 120000)

    def test_dispatch_market_extracts_tuple_warnings(self):
        self._spy({'ok': True, 'warnings': ['sentiment-history-building: x']})
        op, payload, warn = tools.dispatch_market({'kind': ['sentiment']})
        self.assertEqual(op, 'market.sentiment')
        self.assertEqual(warn, ['sentiment-history-building: x'])
        self.assertNotIn('warnings', payload)

class RunServiceTest(unittest.TestCase):
    """行情服务直调（2026-11-15 P3）：超时翻译、异常透传、整数浮点整形。

    旧的子进程路径靠"stdout 为空/不是 JSON/超时"三种判据报错；进程内直调后这些
    中间态不存在了，只剩三件事要守：超时口径不变、异常原样抛回、数字整形一致。
    """

    def test_结果按旧契约整形(self):
        out = tools.run_service('整形', lambda: {'a': 3.0, 'nested': [2.0, 1.5]})
        self.assertIsInstance(out['a'], int)
        self.assertEqual(out['nested'], [2, 1.5])

    def test_异常原样抛回(self):
        with self.assertRaises(ValueError):
            tools.run_service('异常', lambda: (_ for _ in ()).throw(ValueError('炸了')))

    def test_超时翻成_UPSTREAM_TIMEOUT(self):
        with self.assertRaises(tools.ToolError) as ctx:
            tools.run_service('慢查询', time.sleep, 0.3, timeout_ms=50)
        self.assertEqual(ctx.exception.code, 'UPSTREAM_TIMEOUT')
        self.assertEqual(ctx.exception.status, 504)
        self.assertTrue(ctx.exception.retryable)


class MarketServiceWiringTest(unittest.TestCase):
    """kind=quote / decision：网关把 HTTP 参数翻成服务层入参（不碰网络）。"""

    def test_quote_全量同时打开分时(self):
        captured = {}
        with mock.patch.object(tools.quotes_service, 'quote',
                               side_effect=lambda symbol, **kw: captured.update(
                                   symbol=symbol, **kw) or {'price': 1}):
            tools.market_quote({'symbol': ['600519'], 'all': ['true']})
        self.assertEqual(captured, {'symbol': '600519', 'all_': True, 'intraday': True,
                                    'kline_n': 0})

    def test_quote_analysis_默认取_60_根日K(self):
        captured = {}
        with mock.patch.object(tools.quotes_service, 'quote',
                               side_effect=lambda symbol, **kw: captured.update(
                                   symbol=symbol, **kw) or {'price': 1}):
            out = tools.market_quote({'symbol': ['600519'], 'analysis': ['true']})
        self.assertEqual(captured['kline_n'], 60)
        self.assertTrue(captured['all_'])
        self.assertIs(out['analysisRequested'], True)

    def test_decision_失败回旧信封不抛错(self):
        err = tools.decision_service.DecisionError('UPSTREAM_FAILED', '全挂', 502, True)
        with mock.patch.object(tools.decision_service, 'audit', side_effect=err):
            payload, warn = tools.market_decision({'symbol': ['600346']})
        self.assertEqual(payload, {'ok': False, 'errorCode': 'UPSTREAM_FAILED',
                                   'message': '全挂', 'status': 502, 'retryable': True})
        self.assertEqual(warn, [])

    def test_decision_意外异常翻_INTERNAL(self):
        with mock.patch.object(tools.decision_service, 'audit', side_effect=ValueError('炸了')):
            payload, _ = tools.market_decision({'symbol': ['600346']})
        self.assertEqual(payload['errorCode'], 'INTERNAL')
        self.assertIn('ValueError', payload['message'])


class EnvelopeReservedTest(unittest.TestCase):
    """payload 不得覆盖 Envelope 保留键（含平铺后的 data/operation，2026-09-14 审计）。"""

    def test_payload_cannot_clobber_envelope(self):
        from guard import tools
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
