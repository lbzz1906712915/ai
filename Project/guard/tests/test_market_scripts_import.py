"""脚本层导入闸门：`scripts/market/` 下每份脚本都必须能被真正 import 起来。

为什么要有这一条：脚本之间用裸模块名互相引用（`from quote import norm`、`import
sentiment_store`、`import fundamental`），`quote.py` 从"一个大文件"被拆成分层实现以后，
这些名字只剩一层过渡期转发。转发一旦少写一个名字，受影响的不是 `quote.py` 自己，而是
**别的脚本**——而且只在真的被调用那一刻炸 `ImportError`，跑单元测试、跑 golden 都不会发现。
所以这里按实际运行方式（工作目录在脚本目录、模块按裸名 import）逐个起子进程导入一遍。

代价是每份脚本一个子进程，全部加起来一秒左右；换来的是"改一份脚本不会静默弄坏另一份"。
"""
import pathlib
import subprocess
import sys
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / 'scripts' / 'market'

# 明确只做命令行入口、没有可导入内容的脚本不需要（目前没有）。
SKIP = set()


def _module_names():
    return sorted(p.stem for p in SCRIPTS.glob('*.py')
                  if p.stem != '__init__' and p.stem not in SKIP)


class ScriptsImportTest(unittest.TestCase):
    def test_每份脚本都能按实际运行方式导入(self):
        names = _module_names()
        self.assertGreater(len(names), 10, '脚本目录不在预期位置？')
        broken = []
        for name in names:
            # 与真实调用一致：工作目录是脚本目录、模块按裸名找（守护就是这么跑子进程的）。
            proc = subprocess.run(
                [sys.executable, '-c', f'import {name}'],
                cwd=str(SCRIPTS), capture_output=True, text=True, timeout=120)
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or '').strip().splitlines()[-6:]
                broken.append(f'{name}:\n    ' + '\n    '.join(tail))
        self.assertEqual(broken, [], '这些脚本导入失败（多半是脚本间引用的旧名字没了）：\n'
                         + '\n'.join(broken))


if __name__ == '__main__':
    unittest.main()
