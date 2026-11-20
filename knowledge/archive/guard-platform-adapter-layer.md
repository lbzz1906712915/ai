---
name: 守护平台适配层（guard/platform）（已退役）
description: 守护系统命令收口到 guard/platform：门面+macos/windows 双实现、缺能力抛 Unsupported；列出已收口能力
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



# 守护平台适配层（guard/platform）

<!-- claim: id=C-1a0eb7 kind=judgment since=2026-11-19 links=- -->
## 结构：`guard/platform/__init__…
- `guard/platform/__init__.py`：唯一门面，按 sys.platform 选 macos/windows，未知平台落 NullImpl（全部抛 Unsupported）；另提供 `exe()`（Windows 补 .exe）。
- `macos.py`：现网实现，命令串与解析口径从原调用点原样搬来（电池温度仍取 AppleSmartBatteryPack 的 0.01°C、内存仍按 active+wired+compressor 页数、监听端口仍走 lsof、认领仍走 pgrep/lsof）。
- `windows.py`：netstat/tasklist/Get-Process/Get-CimInstance/ffprobe/ffplay 的等价实现；未在真机 Windows 验证，迁移时先复核 processes/applications/metrics 三处字段。
- `base.py`：run()（超时折成 CompletedProcess）、disk_percent()、Unsupported、NullImpl。

<!-- claim: id=C-659c0c kind=judgment since=2026-11-19 links=- -->
## 已收口的能力
listeners / lan_address / preferred_lan_address / processes / applications / boot_seconds / metrics / disk_percent / instance_id / current_user / pid_owner / pid_listening / pids_matching / kill_pids / audio_duration / play_audio / stop_audio / interface_address / mdns_browse / mdns_resolve / mdns_listen / run_script / script_shell / restart_daemon / try_lock / unlock。

<!-- claim: id=C-f23821 kind=fact since=2026-11-19 links=- -->
## Windows 四处没有等价物
1. launchd 自启与守护自重启：需先注册 Windows 服务，restart_daemon 读 GUARD_SERVICE_NAME，否则回 False。
2. dns-sd 浏览/常驻订阅：Windows 返回 None，设备上线事件通道关闭；无线调试仍走 `adb mdns` + 端口扫描。
3. zsh 构建脚本：script_shell 抛 Unsupported，项目 .sh 要改写 PowerShell/.bat 后由 tools 显式调用。
4. TCC 完整磁盘访问：Windows 没有这个概念，权限失败就是普通 ACL 错误，main 的磁盘自检语义需重写。

<!-- claim: id=C-b16e77 kind=rule since=2026-11-19 links=- -->
## 验证方式
`python -m unittest discover -s tests`（904 条全绿，含新增 tests/test_platform.py）、compileall，再 `launchctl kickstart -k gui/$(id -u)/com.guard.daemon` 后看 /status：8 个被管服务全部 running+healthy，/api/v1/mac/processes 返进程与程序清单，/api/v1/voice/stop 正常。

**Why:** 原先 ps/lsof/launchctl/dns-sd/afplay 等散落在 9 个业务模块，迁 Windows 时一处都不可用，逐个改调用点等于把平台判断撒进业务层；收口后换平台只新增一个实现文件，macOS 行为可逐字保持等价。

**How to apply:** 系统命令只写在 guard/platform/ 里，业务模块一律调门面函数；新增能力先加 __init__.py 门面，再在 macos.py 与 windows.py 各实现一份，缺等价物就抛 Unsupported 让调用方降级，不伪造结果；base 只依赖标准库，禁止 config/util 反向引用。

**Windows 移植已放弃（2026-11-19 用户定）**：虚拟机路线验证后整体放弃——UTM、虚拟机与 Windows 分支全部删除，守护继续只在 macOS 上跑；`windows.py` 留在仓库但不作为维护目标，不再提 Windows 部署方案。GitHub Actions 的 `windows-latest` 只是临时无桌面执行机（跑完即销毁、连不到局域网），只能验证「守护能起来、接口正常」，不能当电脑用，也做不了 adb 真机验证。

**Why:** 用户要的是能管本机服务与家里手机的守护，云机连不到局域网；本地虚拟机占 20 多 GB 且只验证移植，收益不抵成本。

**修正（2026-11-19）：** 上条 How to apply 里「新增能力在 macos.py 与 windows.py 各实现一份」只保留 macOS 一侧；Windows 已放弃，新增能力不再补 windows.py。
