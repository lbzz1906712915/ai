#!/usr/bin/env python3
"""统一守护程序入口（兼容 launchd 原路径）。

实际实现已按功能拆分为 guard/ 包；本文件仅负责把包目录加入
sys.path 并调用入口，保持 launchd 的 ProgramArguments 无需改动。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 代理只留给 BAI 额度查询（bai_quota 显式走 Clash），守护其余出网一律直连。
# 不设这层豁免的话 Python urllib 会继承 macOS 系统代理，Clash 一重启/挂掉，
# 签到、面板、行情等所有出网调用跟着挂——2026-11-03 换代理后 App 连不上就是这个连锁。
os.environ.setdefault('no_proxy', '*')
os.environ.setdefault('NO_PROXY', '*')

from guard.main import main

if __name__ == '__main__':
    main()
