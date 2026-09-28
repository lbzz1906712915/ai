"""unified_daemon 核心逻辑单元测试。

运行：cd ai/Project/DSHUnifiedDaemon && python3 -m unittest discover -s tests -v

**跑测试前先把状态目录整体指到临时目录**（本文件在任何测试模块 import config 之前生效）：
config 在导入时就把签到记忆、排班状态、密钥库、日志与 api 日志路径全部派生出来，
不设这道闸等于拿线上 ~/.dsh 当演练场——2026-09-26 一次 `unittest discover` 真的往
`~/.dsh/88frp-checkin-state.json` 写了"当天已签到"，守护据此以为那一班交差了，整天没跑自动签到，
用户在 App 上看到的就是"未签到"。个别用例再按需 mock 自己的文件，但兜底必须是这里。
"""
import os
import pathlib
import tempfile

_SANDBOX = pathlib.Path(tempfile.mkdtemp(prefix='dsh-tests-'))
os.environ.setdefault('DSH_STATE_DIR', str(_SANDBOX))
os.environ.setdefault('DSH_PRESET_ROOT', str(_SANDBOX / 'presets'))
