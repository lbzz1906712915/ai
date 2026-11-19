# Windows 安装（当前用户级，不需要管理员）

克隆仓库后，在仓库根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File Core\packaging\windows\install.ps1
```

它会：

1. 用系统 Python（`py -3`，没有则 `python`）跑 `python -m guard.bootstrap`，把守护自身要用的
   python / node / opencode 装到 `assets/runtime` 并改写 `runtime.json`；
2. 注册计划任务 `FangcunGuard`（登录时启动、退出后 1 分钟自动重启），立即启动；
3. 日志写到 `Core\state\guard.log`。

全部装在仓库目录内；不需要安装器、不写注册表（计划任务除外）。卸载：

```powershell
powershell -ExecutionPolicy Bypass -File Core\packaging\windows\uninstall.ps1
```

没有系统等价物的能力（mDNS 设备发现、完整磁盘访问检查、macOS 音频播放）
在 Windows 上显式返回"不支持"，守护其余功能照常运行。
