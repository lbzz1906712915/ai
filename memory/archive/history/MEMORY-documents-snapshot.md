# Memory

## DSH (DeepSeek Harness) 插件开发流程

### 安装插件（正确方式）

```bash
# 使用 dsh plugin 命令安装
dsh plugin --profile web add <npm-package-name>

# 示例：安装会话删除插件
dsh plugin --profile web add dsh-native-session-delete
```

**注意：**
- 不要手动修改 `~/.dsh/profiles/web/package.json`
- 不要手动创建符号链接
- 不要直接修改 npm 包文件
- 安装后**无需重启** DSH 服务，刷新浏览器即可

### 插件持久化

- 插件通过 pnpm 安装到 `~/.dsh/profiles/web/node_modules/`
- 自动注册到 profile 的 `package.json` 和 `pnpm-lock.yaml`
- 重启 DSH、系统重启后插件都会保留

### 现有会话删除插件

| 包名 | 功能 |
|------|------|
| `dsh-native-session-delete` | 会话管理器，支持搜索、恢复、删除归档会话 |
| `dsh-session-delete` | 简单的会话删除，带确认对话框 |
| `dsh-session-cleaner` | 管理和删除对话记录 |

### 插件开发结构

```
~/.dsh/plugins/<plugin-name>/
├── package.json          # 必须包含 dsh.bundle.patch
├── cordis.patch.yml      # 插件注册配置
├── lib/
│   └── index.js          # Host 端代码
└── client/
    └── client.js         # Client 端代码（可选）
```

### 安装已有插件示例

```bash
# 安装会话删除
dsh plugin --profile web add dsh-native-session-delete

# 安装插件市场
dsh plugin --profile web add dshmarket

# 卸载插件
dsh plugin --profile web remove <package-name>
```

### 调试插件

- 检查插件是否加载：查看页面 HTML 中的 `__DSH_BOOT__` entries
- 客户端代码：`/plugins/<package-name>/client.js`
- 服务状态：`curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3080`

---

- `tool-service-cohesion.md` — DSH 工具服务作为整体建设，优先抽取共享方法，避免实现和规范过度分散。

---

## 在 Harness 正确添加 / 配置模型（b.ai 等 OpenAI 兼容供应商）

### 正确方式（通过 GUI，不会触发本机可信请求保护）
- 打开 `http://127.0.0.1:3080` → 设置 → 模型。
- 在模型页直接编辑供应商：填 `displayName`、`apiKeyEnv`、`api`（OpenAI 兼容用 `openai-completions`）、`baseURL`。
- `baseURL` 必须带 `/v1`：`https://api.b.ai/v1`（发现接口会拼成 `…/v1/models`，聊天接口拼成 `…/v1/chat/completions`）。**不要在 URL 末尾再写 `/chat/completions`。**
- 模型列表可手工声明（`id` + 可选 `name`/`contextWindow`/`maxTokens`），也可点“获取模型”自动发现。
- 点“获取模型”走的是浏览器同源 RPC（`llm.discoverModels`），受 Harness 本机可信请求保护，**正常 GUI 操作不会被拦截**。

### 为什么直接 curl 调 `/api/llm.discoverModels` 会 403
- Harness 对每个 `/api/*` 做本机可信请求保护：要求请求带浏览器同源 `Origin: http://127.0.0.1:3080`。
- 用 `curl` 直接打会缺 `Origin`，返回 `403 forbidden` —— 这是保护机制，不是 b.ai 配置错误。
- 带同源头即可正常返回：`curl -X POST http://127.0.0.1:3080/api/<method> -H 'Origin: http://127.0.0.1:3080' -H 'Host: 127.0.0.1:3080' -H 'Content-Type: application/json' -d '{"type":"client-request","rpcId":"x","method":"<method>","payload":{}}'`

### b.ai 访问前提
- b.ai 需要代理（Clash Verge，`http://127.0.0.1:7897`）；Harness 启动进程需带 `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY=127.0.0.1,localhost` + `NODE_OPTIONS=--use-env-proxy`。
- 凭据存于 `~/.dsh/.credentials.yaml` 的 `BAI_API_KEY`，配置里用 `apiKeyEnv: BAI_API_KEY` 引用，**不要把密钥写进 settings.yaml**。

### 模型页“加载不出来”的排查（已验证排查项）
- 先确认当前只跑 3080 这一份 Harness；旧端口（如 1906/8888）的标签页是旧进程，会卡在加载。
- 后端数据路径正常时，问题多为**浏览器标签页指向旧端口或缓存了旧 bundle rev**：在 3080 标签页硬刷新（Cmd+Shift+R）即可。
- 验证后端是否健康，按上面的 curl 同原头调 `settings.describe`、`llm.providers`、`credentials.describe`、`llm.models` 四个接口，均应 `ok:true`。

---

*最后更新: 2026-08-27*
