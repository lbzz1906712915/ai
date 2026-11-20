---
name: macos-and-local-runtime-gotchas（已退役）
description: 守护自带 Python 默认 CA 包缺新根：config 导入时把 SSL_CERT_FILE 指到 Homebrew ca-certif
aliases: macOS 坑, 电池温度, spctl, WAL, 本机运行时
type: note
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-4b71e3 kind=judgment since=2026-10-25 links=- -->
### 电池实时温度
电池实时温度：新版 macOS 的实时温度存放在 IORegistry 的 `AppleSmartBatteryPack` 节点，单位 0.01°C（除以 100 得 °C）；旧的电池节点路径只保留历史平均值，按旧路径读取不会报错，只会拿到一个看似正常的陈旧数值。守护程序 Mac 指标温度显示不可用就排查到这里。

<!-- claim: id=C-b573ec kind=rule since=2026-10-25 links=- -->
### spctl 生效判定
spctl 生效判定：`sudo spctl --global-disable` 等命令执行成功只代表命令本身通过，「任意来源」等选项要生效必须在「系统设置 → 隐私与安全性」完成二次确认；系统可能不弹确认框，导致最后一步卡住。状态一律用 `spctl --status` 实测验证，不凭命令退出码断言生效；恢复用 `sudo spctl --global-enable`。

<!-- claim: id=C-ed4228 kind=rule since=2026-10-25 links=- -->
### sqlite WAL 只读连接
sqlite WAL 只读连接：库是 WAL 模式、且 `-wal`/`-shm` 辅助文件被清掉时，`sqlite3.connect('file:...?mode=ro', uri=True)` **能成功返回连接对象**，但真正执行 SQL 才抛 `unable to open database file`（只读连接无法重建 shm）。所以"连接是否抛异常"不能当作可用性判据，必须执行一条探针 SELECT（如 `SELECT 1 FROM <table> LIMIT 1`）才算活；探针失败再退回普通连接（进程内只有 SELECT 时安全）。桌面端退出后会清掉 WAL 辅助文件，守护进程随后读库全线 502——只看 connect 是否抛异常会误判成"库不可用"，根因被掩盖。涉及 Goose 会话库 `/Users/mac/AI/agents/goose/data/sessions/sessions.db`。

<!-- claim: id=C-be7d25 kind=rule since=2026-10-25 links=- -->
### python 入口必须是真身
python 入口必须是真身：所有项目跑 Python 一律用 CommandLineTools 的 `Python.app` 真身，不用 `/usr/bin/python3`（它是 xcode 壳）。真身路径随版本变化，运行机用 `python3 -c "import sys;print(sys.executable)"` 探测；入口统一读 `config.PYTHON_BIN`（可被 `GUARD_PYTHON_BIN` 覆盖），新项目复用该常量。授权在「系统设置 → 隐私与安全性 → 完整磁盘访问」选 `Python.app` 包本体一次即够，按包标识 `com.apple.python3` + Apple 签名匹配，CommandLineTools 升级后无需重授。授权只落在守护进程，practice/frpc 等子进程继承；脱离守护树单独跑的 Python 要另授。症状是"以前能读文件、没动 Python 却突然读不了"——根因是 TCC 把责任记在 `tool-shim-public` 上，授权到不了解释器。

<!-- claim: id=C-933f95 kind=judgment since=2026-10-25 links=- -->
### LaunchAgent plist 写坏不会报错
LaunchAgent plist 写坏不会报错：plist 一旦被覆盖成非 XML 内容（把命令输出重定向进文件、脚本整段覆盖那类操作），launchd 直接不加载该任务，表现为服务"突然消失"、重启也不回来——排障第一步回读 plist 完整性（`plutil -lint`），再查 launchd 状态，别先去翻业务日志。

**Why:** 这些坑的共同点是失败不抛异常、静默返回看似正常的旧值或半可用连接，最容易被误判成"展示层问题"或"库不可用"。

**How to apply:** 读 macOS 硬件实时指标先确认数据节点是当前系统版本的实时源，再用一个已知参照核对数值合理性，不要因读取成功就认定数据新鲜。涉及 spctl/Gatekeeper 时命令执行后明确告知用户需到系统设置点确认，并用 `spctl --status` 回读，读不到生效状态就报未完成。打开外部 sqlite 库统一走"探针 SELECT + 失败回退"两段式，不要用 `try: connect()` 代替可用性检查。Python 相关报权限错先确认进程树是不是从 `Python.app` 真身起的，再谈授权。Mac 上的常驻任务莫名不启动或启动后消失，先 `plutil -lint` 校验 plist、再 `launchctl print` 看加载状态，最后才查业务代码。

<!-- claim: id=C-1298bd kind=rule since=2026-11-18 links=- -->
### Homebrew Python 与 TCC
Homebrew Python 与 TCC：守护 2026-11-18 从 CommandLineTools 的 3.9.6 换成 brew python@3.14 的 venv（`/Users/mac/AI/Core/.venv314`），launchd plist 的 `ProgramArguments[0]` 与 `GUARD_PYTHON_BIN` 同指 `.venv314/bin/python`。brew 版二进制是 `.../Frameworks/Python.framework/Versions/3.14/Resources/Python.app`，包标识 `org.python.python`，与 CLT 的 `com.apple.python3` **不是同一个授权对象**：没单独授权时守护在 `os.listdir(~/Documents)` 上永久挂住（栈停 `__opendir2`、0% CPU、无任何报错），不是 EPERM。判活靠启停后 `/status` 的 `full_disk_access.ok` 与 `interpreter` 两字段。brew 升级会换 Cellar 版本目录，必须按新路径重新添加授权。

**Why:** 「后台进程静默挂死、日志里一行报错都没有」最容易误判成代码 bug，实际是 TCC 把无授权的查询挂起而非拒绝；按包标识换人后授权不会自动跟随。

**How to apply:** 改解释器后先给新的 `Python.app` 授完整磁盘访问权限再切 plist；切换用 `bootout`+`bootstrap`（`kickstart -k` 不重读 plist），起不来 5–8 秒内 `/status` 不通就当场回滚。

<!-- claim: id=C-f74d23 kind=judgment since=2026-10-25 links=- -->
## launchd 下只能直接启动 Python.app 真身，软链路径会撞 TCC（2026-11-18 实测）
同一台机、同一个 brew Python 3.14.10，在 launchd 任务里读 `~/Documents` 的结果取决于启动的是哪条路径：

- `/opt/homebrew/opt/python@3.14/Frameworks/Python.framework/Versions/3.14/Resources/Python.app/Contents/MacOS/Python` → 成功，1 秒内返回
- `/Users/mac/AI/Core/.venv314/bin/python`（软链到 `/opt/homebrew/opt/python@3.14/bin/python3.14`）→ 15 秒无任何返回，进程停在 `os.listdir` 的 `__opendir2` 上，0% CPU、无报错

根因是授权目标、启动器、责任进程三者不一致：完整磁盘访问授给的是 `Python.app`（bundle id `org.python.python`），经 venv 软链启动时 TCC 认不到同一条记录，读 `~/Documents` 就永久挂起（不是 EPERM，是挂死，日志里不会有任何一行）。

修法：plist 的 `ProgramArguments[0]` 与 `GUARD_PYTHON_BIN` 都写 Python.app 里的真身二进制，再用 `PYTHONPATH` 指向 venv 的 site-packages 拿到 numpy/pypdf 等依赖。注意 `PYTHONPATH` 会被所有子 Python 继承，别的项目若用自带解释器起服务，需要显式剥掉。

**Why:** 守护切换解释器后 8888 端口整段不监听、守护日志停在重启前一行，最容易误判成启动崩溃；实际是 launchd 身份与 TCC 记录对不上。

**How to apply:** 换解释器时先跑一次 launchd 探针（`~/AI/.tmp/tcc-probe.sh`），确认新路径能读 `~/Documents` 再切 plist；切完用 `/status` 的 `full_disk_access.interpreter` 核对真实生效路径。

<!-- claim: id=C-b75829 kind=rule since=2026-11-19 links=- -->
## 守护解释器切到 python-build-standalone 3.14.10（2026-11-19 实测）
- 运行路径：`~/AI/assets/runtime/python/cpython-3.14.10/bin/python3.14`，plist 的 `ProgramArguments[0]` 与 `GUARD_PYTHON_BIN` 都写真身；依赖经 `PYTHONPATH=/Users/mac/AI/Core/.venv314s/lib/python3.14/site-packages` 拿到 pyyaml/pypdf（旧 `.venv314` 是 brew 版 venv，仅留作回滚）。
- 完整磁盘访问授权按**二进制路径**绑定：同目录复制成 `python-copy` 立刻 `PermissionError`，而经 `assets/runtime/python/current/bin/python3.14` 软链启动仍能读 `~/Library/Mail`——所以「换路径必须重授」仍成立，同一路径换软链写法不影响。
- 切换前判活用 launchd 探针（`~/AI/.tmp/tcc-probe-py314.sh`），切完核对 `/status` 的 `full_disk_access.ok` 与 `full_disk_access.interpreter`，再用 `ps` 确认进程命令行指向新真身。

**Why:** adhoc 签名的裸二进制没有包标识可跟随，TCC 只能按路径记一条，路径一变就静默失权；守护一旦失权不是报错而是挂死。

**How to apply:** 换 Python 版本＝落新版本目录、按新路径重新添加完整磁盘访问、改 plist 两处真身路径、`bootout`+`bootstrap`，5–8 秒内 `/status` 不通就回滚旧 plist。

2026-11-19 补：assets/runtime 下的 `current` 软链已全部删除（用户定），上文出现的 `assets/runtime/python/current/bin/python3.14` 路径不再存在；结论仍是「授权按真身路径绑定」，只是不再保留软链入口。

2026-11-19 更新：解释器已统一为 `~/AI/assets/runtime/python/cpython-3.14.10/bin/python3.14`（python-build-standalone）；上面关于 CommandLineTools Python 3.9 与 brew `.venv314` 的写法都是历史取证。`.venv314` 已删除，守护依赖走 `.venv314s`。

<!-- claim: id=C-9928e2 kind=rule since=2026-10-25 links=- -->
## 本机音视频与语音转写工具链（2026-11-20 实测）
- 转写后端只有 mlx-whisper：本机没有 whisper.cpp 的二进制与模型，装它也白费；mlx-whisper 要求 Apple Silicon。
- 不建常驻 venv，用 `uv run --no-project --quiet --with mlx-whisper --python 3.12 <runner>`：uv 缓存首次约 25 秒，之后约 1 秒起；3.14 装不上 torch 系依赖。
- mlx-whisper 内部直接 exec `ffmpeg`，子进程 PATH 里没有 runtime 目录就报"找不到命令"；拉起第三方工具时用 `config.child_env()` 补 PATH，不裸调也不写死路径。
- huggingface.co 本机直连 12 秒超时，模型下载必须 `HF_ENDPOINT=https://hf-mirror.com`（首次拉模型约 1.5G，落在 `~/.cache/huggingface`）。
- 口径：先 1.5 倍速转写再乘回时间轴，20 秒切片首次 32.6 秒、二次 4.7 秒（转写本体 3.5–5.3 秒）。

**Why:** 这些都不是代码 bug：没有二进制、PATH 缺项、直连被墙，三种失败都表现为"转写失败"或"卡住"，不查这几条会反复装环境。

**How to apply:** 接到"把音频/视频转成文字"的活，先确认走守护的转写能力（`guard_search_all` 查 bili / 转写），别在 `.tmp` 里自建 venv 和脚本——凌晨清理会连环境一起删掉。

<!-- claim: id=C-ca0001 kind=rule since=2026-11-20 links=- -->
### 出网 HTTPS 用完整 CA 包（2026-11-20 实测）
**出网 HTTPS 用完整 CA 包（2026-11-20 实测）**：守护自装的 Python（`assets/runtime/python`，自带 OpenSSL 3.5）默认走 macOS 那套 `/private/etc/ssl/cert.pem`（LibreSSL 包，123 张），缺部分新根——`https://example.com` 这类 `Cloudflare → SSL.com TLS ECC Root CA 2022` 链在站点明明可达（curl 200）时，urllib 报 `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`，浏览器代下与其它出网取数整体失败。`guard/config.py` 导入时把 `SSL_CERT_FILE` 指到 Homebrew 的 `/opt/homebrew/etc/ca-certificates/cert.pem`（181 张，含新根），所有 `urllib` / `http.client` 默认上下文一起生效；`GUARD_CA_BUNDLE` 优先，第二回落到 `openssl@3/cert.pem`。

**Why:** 症状像"目标站点不可达"，实际是本地信任链不全；逐处给 `urlopen` 传 context 是补丁式修法，换一个调用点就复发。
**How to apply:** 出网失败先跑一遍 `urllib.request.urlopen` 与原站点 `curl` 对照，两者不一致就往证书包查；别再单个调用点传 context，也别 `verify_mode=CERT_NONE` 绕。
