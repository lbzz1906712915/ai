"""脚本层导入闸门：`scripts/market/` 下每份脚本都必须能被真正 import 起来。

为什么要有这一条：脚本会被守护按"工作目录在脚本目录、模块按裸名 import"的方式起子进程
（`python quote.py`、`python sentiment_fetch.py`），脚本自己也会 import 同级模块或
`guard.*`。任何一处 sys.path 或名字写错，都只在真的被调用那一刻炸 `ImportError`——
跑单元测试、跑 golden 都不会发现。所以这里按实际运行方式逐个起子进程导入一遍。

2026-11-15：脚本间的裸名互相引用（`from quote import norm` 这类过渡期转发）已随 B 类脚本
搬到服务层而清零，这条闸门现在守的是"脚本自己能起来"，口径不变。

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
