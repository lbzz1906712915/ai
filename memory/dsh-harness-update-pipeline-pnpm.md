---
name: dsh-harness-update-pipeline-pnpm
description: Harness 更新只能走 pnpm + 锁版本 + 启动校验，内置入口是守护 POST /v1/dsh；插件版本与宿主耦合
type: project
scope: global
created: 2026-09-19
updated: 2026-09-19
---

Harness 本体的更新入口只有一个：守护工具面 `POST http://127.0.0.1:8888/v1/dsh`，body 可带 `{"version":"<版本号|latest>","restart":true|false}`。`scripts/update-dsh.js` 只投递请求（写 `~/.dsh/dsh-updater/request.json`）并等结果，真正干活的常驻 `com.dsh.harness-updater` 跑 `scripts/dsh-updater.js`。状态查询 `GET /v1/dsh` 会回报 `version / pinned / latest / upToDate / updaterRunning`。

**Why:** 2026-09-19 更新 `@deepseek-ai/dsh` 时把这条链彻底修好，此前它一次性踩了四个坑，每个都会让"更新"变成把服务弄挂：

1. **安装树是 pnpm 建的，不能用 npm**。`npm install` 会重算 pnpm 的软链树，本机 8G 内存直接 `FATAL ERROR: JavaScript heap out of memory`（旧版 `dsh-updater.js` 就是这么失败的）。
2. **只改 package.json 不够，必须删锁 + 写 overrides**。`@deepseek-ai/dsh` 的兄弟包互相声明 `^0.1.x`，pnpm 只要锁文件里旧版本仍落在范围内就不再重算，`overrides` 也不会生效：实测装 0.1.5-rc.1 结果是 CLI 一个版本、231 个 `@deepseek-ai/dsh-*` 兄弟包停在 rc.2，起得来但属混装。pnpm 11 不再读 `package.json` 的 `pnpm` 字段，overrides 必须写在 `pnpm-workspace.yaml`。
3. **pnpm 11 默认不跑依赖安装脚本**，原生模块（node-pty、koffi、`dsh-subprocess-local`）会被跳过且退出码非 0；非交互模式下 pnpm 还会往 `allowBuilds` 写 `set this to true or false` 占位符。安装器要把被跳过的包名回写成 `true` 再重装一次。
4. **"进程活着"不等于"更新成功"**。插件与宿主不兼容时端口照听、页面 404、stderr 全是插件加载崩溃（0.1.5-rc.2 的 `webServer` 注入回归 + 旧 `@wenbin_wb/dsh-bridge` 2.10.8 即此例）。所以校验口径是：重启后 3080 有进程、8 秒后仍是同一 pid、首页不是 404、启动后 stderr 无新增 `Error`；任一条不满足就恢复快照、重装原版本、重新拉起，回滚结果放在 `details.rollback`。

**How to apply:**
- 升级 Harness 前先确认 `~/.dsh/profiles/web` 里的插件在兼容区间内（`@wenbin_wb/dsh-bridge` ≥2.10.9 起在插件侧兜住宿主 0.1.5 系列的 `webServer` 注入回归，实测 2.10.8 会让 0.1.5-rc.2 起不来、报 `failed to apply loader entry dsh-bridge: cannot get property "webServer" without inject`）。该 profile 是 pnpm hoisted + `patchedDependencies`，2.10.12 起 `HTML_HEAD_INJECTIONS` 变成 `HTML_INJECTION_PARTS` 数组，本地 ownsHost 传输声明补丁要按新结构重做，不能沿用旧版 patch 文件。
- 安装目录 `patches/` 下 `apply-*.js` 是用户改前端产物的补丁，`pnpm install` 必然覆盖它们：装完必须重跑（安装器已内置，逐条回报成败）。这类脚本要按"当前 CLI 实际版本"定位 `.pnpm` 目录，按目录名第一个匹配会打到升级残留的旧版本上，白打还不报错。
- 读已装版本别用 `require('.../package.json')`（Node 缓存会让装完再读仍是旧版本号），用 `fs.readFileSync` + `JSON.parse`。
- 装包期间把 `com.dsh.harness` 先 `bootout`、装完 `bootstrap` + `kickstart`，否则 launchd 会拿着改到一半的 node_modules 反复拉活、把 err 日志刷爆；任何失败路径都要兜底把作业装回去。
- 当前实装：`@deepseek-ai/dsh` 0.1.5-rc.2、`@wenbin_wb/dsh-bridge` 2.10.12，本地/局域网(3082)/公网 FRP(10585) 三入口均通，`node_modules` 由 606M 收敛到 273M。
- 契约随实现同步：`toolplane/openapi.yaml` 的 `DshUpdateRequest.version`、`DshStatus`、`DshUpdateResult` 已改写，改完跑 `python3 scripts/validate-contract.py`。

**升级后新会话全起不来的三类残留（2026-09-19 实测，用户症状：无法发起会话、新会话选不了工作区）**
- 守护 `GET /status`、首页 200、stderr 干净都**不能**证明可用：预设（`~/.dsh/.agent-presets/ai-agent`）是**每个新会话挂载一次**，老会话不受影响，所以只有 `session/create` 真调一次才看得见（复现口径：守护项目里 `python3 -c "from unified_daemon import archive; archive._rpc('session/create',{'request':{}})"`）。
- 预设里插件用绝对路径 import `<安装目录>/node_modules/@deepseek-ai/dsh-tools/lib/index.js`：安装目录搬家（文稿→Application Support）后必须逐份改；pnpm 隔离树下 `dsh-tools` 不是顶层包，要在安装目录 `package.json` 里把它提成直依赖才有那条稳定软链（npm 时代是平铺的，所以以前碰巧能用到）。
- `dsh-persona` 0.1.5 把配置字段 `text` 改名 `prefix`（新增 suffix/complete/includeRuntimeContext）；预设沿用旧字段 → 整个预设挂载失败。同类风险：任何一次升级都要顺手核对预设里每行的参数名。
- pnpm 的 `minimumReleaseAgeExclude` 是**逐包点名**的清单：漏点名的包会被退回旧版本（dsh-tools 被装成 0.0.1-rc.1 即此因），overrides 也拦不住直依赖——直依赖的 spec 优先于 overrides。更新器现在钉版本时一并：所有 `@deepseek-ai/*` 直依赖同版本、整张排除清单按目标版本重写、装完发现版本不齐再补名重装一次。
- 顺带：`POST /v1/dsh` 的 Agent 侧工具（预设里的 `dsh_update`）描述与参数也要跟着改口径，不然模型仍以为走 npm。
