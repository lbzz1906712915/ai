# TOOLS.md — Agent 工具资料入口

> 这里只保留稳定入口，不记录动态端口、设备地址、进程、服务状态或模型配置。

- 工具和项目边界：进入对应项目的 `README.md` 或对应技能的 `SKILL.md`
- DSH 工具服务项目：`Project/DSHToolService/README.md`；运行副本由部署流程同步到 `/Users/mac/Documents/dsh/`
- 可复用流程：匹配技能目录中的 `skill/*/SKILL.md`
- 项目专属命令和接口：以项目自己的文档为准
- 历史故障和一次性操作：按需查 `memory/archive/history/`
- 敏感凭据：只放 `~/Documents/Secrets`

## DSH 工具服务

Android APK 的构建、打包、安装统一使用 Agent 工具 `dsh_android_build_install`，底层服务为 `http://127.0.0.1:18883`。先用 `GET /v1/projects` 查看支持项目，再调用 `POST /v1/android/build`。支持 `harness`、`practice`、`service-manager`；`harness` 对应原 Harness Android 壳；默认构建并安装，指定 `install:false` 只构建。服务由统一守护程序托管，状态入口为 `http://127.0.0.1:8888/status`。
