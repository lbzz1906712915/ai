# TOOLS.md — Agent 工具资料入口

> 这里只保留稳定入口，不记录动态端口、设备地址、进程、服务状态或模型配置。

- 工具和项目边界：进入对应项目的 `README.md` 或对应技能的 `SKILL.md`；股票行情统一查看 `skill/stock-quote/SKILL.md`
- DSH 工具服务项目：`Project/DSHToolService/README.md`；运行副本由部署流程同步到 `/Users/mac/Documents/dsh/`
- 可复用流程：匹配技能目录中的 `skill/*/SKILL.md`
- 项目专属命令和接口：以项目自己的文档为准
- 历史故障和一次性操作：按需查 `memory/archive/history/`
- 敏感凭据：只放 `~/Documents/Secrets`

## DSH 工具服务

DSH 工具服务统一提供市场行情只读查询、Android APK 构建安装和Agent插件持久化。完整接口契约以 `Project/DSHToolService/openapi.yaml` 为准，项目说明以该目录 `README.md` 为准。股票行情、全球指数、黄金、SOX、公告的领域口径见 `skill/stock-quote/SKILL.md`，完整接口契约见 `Project/DSHToolService/openapi.yaml`。Android APK 的构建、打包、安装统一使用 Agent 工具 `dsh_android_build_install`，底层服务为 `http://127.0.0.1:18883`。先用 `GET /v1/catalog/capabilities` 查看能力、再用 `GET /v1/catalog/projects` 查看支持项目，然后调用 `POST /v1/android/build`。所有HTTP响应遵循统一Envelope，优先检查 `ok`、`error` 和 `requestId`。工具始终构建并安装，不提供 `install` 开关；可选传 `device_serial` 指定设备，否则安装到所有已连接且已授权设备。设备别名 `LBZZ` 指向红米 K80 Ultra；成功后直接返回 `installedDeviceIds`，安装后不启动应用。支持 `harness`、`practice`、`service-manager`；`harness` 对应 Harness Android 壳。服务由统一守护程序托管，状态入口默认是 `http://127.0.0.1:17890/status`，端口以运行时配置为准。
