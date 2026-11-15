#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 站视频内容提取命令行外壳（`GET /v1/bili` 的执行体）。

逻辑全在 `guard/services/bili.py`；接口在 `guard/ports/bili.py`，
本机转写在 `guard/ports/asr.py`。这里只解析参数、打一行 JSON、定退出码。

用法：
    bili_extract.py <BV 号 | 视频页 URL | b23.tv 短链>

退出码沿用旧契约：设计好的失败（目标无效、稿件不可见、试看片段、转写失败）
输出 `{"ok": false, ...}` 后退出 0，调用方按 `ok` 判断；只有真崩溃才非零。

中间产物（音频/模型输出）默认落系统临时目录（GUARD_TMP_DIR 可覆盖），进程退出即删；
不要指到 ~/Documents 下：守护进程树里的 ffmpeg/whisper-cli 没有该目录授权会挂起。
"""
import json
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.services.bili import BiliError, extract  # noqa: E402


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    target = argv[0] if argv else ''
    try:
        payload = extract(target)
    except BiliError as exc:
        payload = exc.envelope()
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
