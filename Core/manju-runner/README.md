# manju-runner

红果漫剧取数薄壳。守护 `Core/guard/manju.py` 拉起本目录的 `index.mjs` 常驻子进程，
经 stdin/stdout 逐行 JSON 收发（`{id, op, args}` → `{id, ok, data}`）。

## 装机

```bash
cd ~/AI/Core/manju-runner && npm install
```

`node_modules/` 与 `anon.json` 不入库：

- `node_modules/`：openhongguo 0.4.1，版本锁在 `package.json`。
  注意 npm 直装的 0.4.1 曾出现 wasm 截断（`Data section extends past end`），
  如遇此报错改用 tarball 解包覆盖。
- `anon.json`：首次取数时自动注册的匿名设备档案。删掉等于换一台设备，会重新注册，
  上游风控更敏感些，正常不要动。

## 升级上游

改 `package.json` 的 `openhongguo` 版本 → `npm install` → 重启守护
（`launchctl kickstart -k gui/$(id -u)/com.guard.daemon`）→ 打一次
`POST /api/v1/manju/check` 验证。手机上的 H5 页面不用动。
