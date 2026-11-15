"""打包（P6）机械检查：模板齐不齐、路径能不能靠环境变量改、包里不夹带业务数据。

真打一次包要拷 178 MB，太慢，不进单测；真跑验收在 `scripts/build_dist.py --verify`
（解压到临时目录、备用端口起一遍、查 /status 与 /help）。这里只守模板与配置口径，
防止有人改了启动器路径却没改模板、或把 state/ 塞进包里。
"""
import json
import os
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
TPL = ROOT / 'packaging' / 'macos'


class PackagingTemplateTest(unittest.TestCase):
    def read(self, name):
        return (TPL / name).read_text(encoding='utf-8')

    def test_info_plist_points_at_bundled_launcher(self):
        text = self.read('Info.plist')
        self.assertIn('<string>fangcun</string>', text)
        self.assertIn('LSUIElement', text)   # 后台常驻，不往 Dock 塞图标
        self.assertIn('{{VERSION}}', text)   # 版本由打包脚本注入

    def test_launcher_uses_only_bundled_runtime(self):
        text = self.read('launcher.sh')
        self.assertIn('PY="$RES/python/bin/python3"', text)  # 解释器按包自身位置解析
        self.assertIn('export PYTHONPATH="$RES/site-packages"', text)
        # 守护内部起的 Python 子进程必须跟主进程同一个解释器，否则换机器就找不到
        self.assertIn('export GUARD_PYTHON_BIN="$PY"', text)
        # 并跑演练/自检要能把日志挪出 ~/Library/Logs
        self.assertIn('GUARD_LOG_FILE', text)
        self.assertNotIn('/usr/bin/python3', text)

    def test_install_keeps_existing_launchd_label(self):
        text = self.read('install.command')
        self.assertIn('com.guard.daemon', text)      # 与旧版同标签，App 的启停按钮照旧
        self.assertIn('launchctl bootstrap', text)
        self.assertIn('.bak-', text)                 # 覆盖前先备份旧配置
        self.assertIn('kickstart', text)

    def test_uninstall_restores_backup(self):
        text = self.read('uninstall.command')
        self.assertIn('bootout', text)
        self.assertIn('.bak-', text)

    def test_bundle_excludes_user_data(self):
        text = (ROOT / 'scripts' / 'build_dist.py').read_text(encoding='utf-8')
        self.assertIn("APP_ITEMS = ['guard', 'config', 'h5', 'toolplane', 'scripts', "
                      "'openapi.yaml', 'guard.py']", text)
        for leak in ("'state'", "'dl'", "'data'", "'vog'", 'GuardServiceManager'):
            self.assertNotIn(leak, text.split('APP_ITEMS = ')[1].split('\n')[0],
                             f'打包清单里不该有 {leak}（业务数据不随程序走）')


class PathOverrideTest(unittest.TestCase):
    """AI 资产根与被管项目根要能用环境变量指走：程序包放哪都能找到同一份数据。"""

    def _load(self, env):
        code = ('import json, sys; sys.path.insert(0, %r);'
                ' from guard import config;'
                ' print(json.dumps([str(config.AI_ROOT), str(config.PRACTICE_ROOT),'
                ' str(config.STATE_DIR)]))' % str(ROOT))
        # 测试环境自己会带 GUARD_STATE_DIR 之类的覆盖（隔离临时目录），这里一律清掉再按用例给值
        base = {k: v for k, v in os.environ.items() if not k.startswith('GUARD_')}
        out = subprocess.run([sys.executable, '-c', code], env={**base, **env},
                             capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def test_defaults_follow_home_ai(self):
        ai, practice, state = self._load({})
        home = str(pathlib.Path.home())
        self.assertEqual(ai, home + '/AI')
        self.assertEqual(practice, home + '/AI/Project/practice/practice-back')
        self.assertEqual(state, home + '/AI/Project/guard/state')

    def test_env_moves_all_three(self):
        ai, practice, state = self._load({'GUARD_AI_ROOT': '/tmp/guard-probe'})
        self.assertEqual(ai, '/tmp/guard-probe')
        self.assertEqual(practice, '/tmp/guard-probe/Project/practice/practice-back')
        self.assertEqual(state, '/tmp/guard-probe/Project/guard/state')

    def test_explicit_practice_root_wins(self):
        _, practice, _ = self._load({'GUARD_AI_ROOT': '/tmp/guard-probe',
                                     'GUARD_PRACTICE_ROOT': '/tmp/elsewhere'})
        self.assertEqual(practice, '/tmp/elsewhere')


if __name__ == '__main__':
    unittest.main()
