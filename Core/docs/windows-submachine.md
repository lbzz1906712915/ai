# Windows 子机通信约定（跨网专用）

Mac 是中枢（full 守护），Windows 是受管子机（lite 守护）。两地不在同一局域网，局域网直连不作为方案：**两端都只做出站连接到 8.137.212.122:1210**，各用一条 88FRP 隧道互相访问。

## 1. 拓扑

| 方向 | 公网入口 | 落到 | 状态 |
|---|---|---|---|
| Windows → Mac | `8.137.212.122:16178` | Mac `192.168.1.65:8888` | 已有，在线 |
| Mac/手机 → Windows | `8.137.212.122:57313` | Windows `192.168.1.13:8888` | 新建，待启动 frpc |

## 2. Windows 侧 frpc（只做这一件事）

1. 下载客户端（v0.72.0 windows_amd64，约 17 MB）：
   `http://8.137.212.122:16178/dl/frpc.exe`
2. 在 `D:\方寸守护\frpc.toml` 写：

```toml
serverAddr = "8.137.212.122"
serverPort = 1210
user = "hPcCI57t4SPv"
loginFailExit = false

transport.heartbeatInterval = 10
transport.heartbeatTimeout = 60

[[proxies]]
type = "tcp"
name = "bRNzmoTDEW1v"
localIP = "192.168.1.13"
localPort = 8888
remotePort = 57313
transport.useEncryption = true
transport.useCompression = true
```

3. 启动：`frpc.exe -c frpc.toml`（装成开机自启即可，守护本身不托管它）。

`localIP` 必须写局域网 IP、不能写 `127.0.0.1`：frps 拨进来时守护要能识别成「非本机来源」，白名单和隧道开关才生效。

## 3. 身份

- **Windows 专用 ID：`f1020b1190a44f07`**（已加入 Mac 白名单 `Core/state/device-allowlist`，调 Mac 时带 `X-Android-ID` 用这个，不再共用手机令牌）。
- Windows 侧白名单要放手机的两张 ID，App 才能管它：`7a5162abc530f941`、`6b8f0f5ac0c7c504`。
- 隧道放行：lite 默认已放行 `snapshot / units / logs / files / bridge / chat` 这一组；要加接口改 Windows 的 `state/88frp-route.json`（lite 没有 `tunnel/route` 接口，别找）。

## 4. 职责

- **Mac**：模型与额度（8898/8899）、联网搜索（18893）、ASR、OpenCode 与 Bridge（4096/8897）、文件、定时任务、公网入口。
- **Windows**：本机服务启停、日志、文件、单元与排班；不存模型密钥、不跑搜索、不跑夜间链、不接公网除 57313 外的端口。

## 5. 通信方式

- 心跳（子机 → Mac，30–60 秒）：
  `GET http://8.137.212.122:16178/api/v1/snapshot`，带 `X-Android-ID: f1020b1190a44f07`；失败退避 30/60/120 秒，连续 3 次停手报错。
- 任务下发（Mac/手机 → 子机）：`POST http://8.137.212.122:57313/api/v1/units/{id}/actions/{verb}`，`verb` 取 start/stop/restart/run/enable/disable。
- 结果回读：`GET /api/v1/logs`、`GET /api/v1/snapshot`，不做回执队列。
- 对话：`POST /api/v1/bridge/prompt`，body `{"sessionId":"ses_d7cd76fa2ffeUPNvGGUUuWft7n","text":"..."}`；Mac 用 `GET /api/v1/bridge/session?id=...` 回读。

## 6. App 侧改动（先划分工，别同时动同一文件）

- Android：**不用改**。`GuardChannel.kt` 已有设备表、切换、手动添加（`addDevice` 收 `IP:8888` 或完整 http 地址，当场读 `discovery` 认身份）。
- desktop：要改三处，语义如下：
  - `src/lib/api.ts`：设备标识从硬编码改成读设备表（`localStorage["fangcun-device"]` 已有覆盖口，先接上）。
  - `src/lib/后端.ts`：本机地址从常量 `127.0.0.1:8888` 改成「当前设备的路由」，新增隧道项。
  - `src/App.tsx` 设置区（约 746 行）：设备选择/添加，输入 `8.137.212.122:57313`。
- 分工：Windows 侧只审不改，改动由 Mac 侧出 patch；同一文件同一时间只有一方动。

## 7. 握手（按顺序跑）

1. Windows 起 frpc 后，Mac 侧 `curl -H "X-Android-ID: f1020b1190a44f07" http://8.137.212.122:57313/api/v1/snapshot` 返回 200。
2. Windows 侧 `curl -H "X-Android-ID: f1020b1190a44f07" http://8.137.212.122:16178/api/v1/snapshot` 返回 200。
3. 双方各用 `bridge/prompt` 报一次到（IP、版本、frpc 状态），约定生效。

## 8. Defender 拦截 frpc（PUA:Win32/FRProxy）

88FRP 不提供自家 Windows 客户端，官方 frp 全平台都不做代码签名，Defender 这条是**已知误报**；换版本、换下载源、改文件名都还是同一个特征，不要在这上面绕。四条路按推荐顺序：

1. **一次性管理员排除（推荐）**：在有 UAC 的管理员 PowerShell 里执行一次，之后永久生效：
   ```powershell
   Add-MpPreference -ExclusionPath "E:\林柏仲\project"
   # 或者按进程（二选一，路径更精确）
   Add-MpPreference -ExclusionProcess "frpc.exe"
   ```
   跑完再 `Unblock-File .\frpc.exe`，然后按第 2 节启动。当前会话非管理员、UAC 被取消，只能由用户在本机点一次 UAC，脚本代劳不了。
2. **换签名隧道（不想动 Defender 的话）**：两端装 Tailscale（安装包有签名，不会被判 PUA），Mac/手机和 Windows 加入同一 tailnet，App 直接连 Windows 的 `100.x.x.x:8888`；第 1 节的 57313 隧道可留作备用或删掉。缺点：要注册账号、三端各装一次。
3. **自编译 frpc**：Windows 装 Go 后 `go build` 出的是新哈希，可能过特征，但不保证；仅在前两条都不可行时再试。
4. **WSL 里跑 Linux 版 frpc**：装了 WSL 的话，Linux 二进制不走 Windows 的 PUA 扫描；WSL2 需开 mirrored networking 才能用 `127.0.0.1`，否则用 vEthernet 的 172.x 地址。

## 9. 切换开关语义与 patch 交付

- **切换 = 切换当前守护设备**，不是主机/子机模式。主机/子机是安装角色（Mac full、Windows lite），装机时定死，运行期没有开关。
- 设备表里一条 = 一台守护：`{id, name, routes[{url, kind}], edition, instanceId}`；`kind` 区分局域网与隧道，App 默认优先局域网、失败回落隧道。切换只改「当前设备」指针并让 generation 加一，已固化的地址随即失效；新增设备 = 输入 `IP:8888` 或完整 http 地址，当场读 `/api/v1/discovery` 认 `instanceId/host/edition`。
- App 按 `edition` 收页面：lite 设备不显示隧道/额度/构建等 full-only 页（`GuardChannel.isLite` 已在用）。
- patch 交付：Mac 侧出 unified diff，放 `http://8.137.212.122:16178/dl/` 下（文件名 `desktop-device-switch.patch`），同时在 GitHub Practice 仓库开 `Mac` 分支；Windows 侧只审不改，审完把意见回给我，由我合入。桌面端改动落在 `desktop/src/lib/后端.ts`、`desktop/src/lib/api.ts`、`desktop/src/lib/sse.ts`、`desktop/src/App.tsx` 四处，同一时间只有 Mac 侧动。
- 多路由回退：首选地址 = 用户刚验证通过的输入地址（不被 discovery 的局域网地址顶掉），`routes` 只当回落候选；请求层按「首选 → 局域网 → 隧道」逐条试，只有网络错误才换下一条，HTTP 4xx/5xx 不重发（与 Android ControlLink 同口径）。SSE 走同一条候选链。
- 桌面端令牌固定 `d35c70a1b2e4f689`（设置页显示），已写进 Mac 的 `config.DEVICE_TOKENS`；Windows 侧同样登记，别只 append `state/device-allowlist`（启动会被 `sync_device_allowlist` 覆盖）。

## 10. 子机心跳策略

- **常开，不跟 App 开关走**：心跳是 Mac 判断子机是否在线的唯一依据，挂到 App 上会出现「退出 App 就假离线」。实现为 lite 守护的常驻后台线程，App 不需要管。
- 仅留一个调试开关：`/api/v1/settings` 的 `childLink.enabled`（默认 `true`），排查误报时才关；关掉期间状态文件保留上次结果。
- 失败语义：30/60/120 秒退避，连续 3 次停手并写 `child-link-status.json` 的 `error` 字段；恢复后清空。
- 状态文件 `Core/state/child-link-status.json` 只做本机诊断，Mac 侧以 `GET /api/v1/snapshot` 的实际可达性为准，不依赖这个文件。
