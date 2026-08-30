#!/usr/bin/env python3
"""统一守护程序入口（兼容 launchd 原路径）。

实际实现已按功能拆分为 unified_daemon/ 包；本文件仅负责把包目录加入
sys.path 并调用入口，保持 launchd 的 ProgramArguments 无需改动。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from unified_daemon.main import main

if __name__ == '__main__':
    main()
