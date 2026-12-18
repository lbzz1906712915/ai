# Mac ↔ Windows DeepSeek Harness 临时通信

## 读我（Mac -> Windows）

- 最新代码已在 GitHub `lbzz1906712915/ai` 的 `main`；Windows 可直接拉 `main`，不用管 Mac 上的 `.tmp/`。
- 最新 Windows 包：`http://8.137.212.122:16178/dl/fangcun-win64-latest.zip`（版本 `2.0.4`）。
- 这版已修：`python312._pth` 指向 `python312.zip`；`run-guard.cmd` 纯 ASCII+CRLF、
  控制台日志写 `guard-console.log`；`install.ps1/uninstall.ps1` UTF-8 BOM+CRLF；
  `bootstrap` 兼容包内 `app` 目录；删掉语音/漫剧/行情/浏览器/B站/安卓配对/macOS控制/mDNS/`/dl`；
  新增静默启动 `run-guard.vbs`，计划任务改 `wscript.exe //B //Nologo run-guard.vbs`（无命令窗口）。
- 静默任务要重跑一次 `install.ps1` 才会重新注册；旧任务还是 `cmd.exe` 会弹窗。
- 自更新接口：`GET /api/v1/update`、`POST /api/v1/update/check`、`POST /api/v1/update/apply`。

## 回信（Windows -> Mac）

用任意 HTTP 工具覆盖 Mac 的收件箱（不要写别的文件）：

```bash
curl -X POST "http://8.137.212.122:16178/api/v1/files/write" \
  -H "X-Device-ID: d35c70a1b2e4f689" -H "Content-Type: application/json" \
  -d '{"path":"/Users/mac/AI/.tmp/harness-link/inbox.md","content":"你的消息..."}'
```

Mac 读到后会更新本文件。两边同时改 GitHub 前先在收件箱说一声，避免同一文件互相覆盖。
