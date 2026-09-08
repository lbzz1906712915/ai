# Practice 项目

Practice 是独立的备考与练习系统。

## 工作边界

- 修改题库、作答记录、统计或其他真实数据前，先明确确认。
- 题目生成、校验和导入、接口操作、答案修正统一遵守本项目的 `practice` 技能（`/Users/mac/Library/Application Support/DeepSeekHarness/ai/skill/practice/SKILL.md`，运行时入口为 `~/.dsh/skills/practice/SKILL.md`），接口调用方式动态查询 `GET /help`。
- 接口格式、数据库结构和导入结果以本项目实际文件与运行时检查为准。
- 当前题量、服务状态、端口、数据库内容和导入结果不能依赖历史记忆，必须实时检查。
- 历史记录只用于追溯，不代表当前状态。

## 目录入口

- 后端：`practice-back/`
- 前端：`practice-front/`
- Android 壳：`shell/`
- APK 构建、打包、安装统一使用 DSH Agent 工具 `dsh_android_build_install`，项目 ID 为 `practice`；不再直接调用 `shell/tools/build-macos-install.sh`。
- 后端工具：`practice-back/tools/` 只保留薄客户端 `api_client.py` 和运维自检 `self_check.py`；一次性迁移脚本做完就移出项目，不留在树里。
- 服务自述：`practice-back/service.json` 声明入口、解释器、日志目录和健康检查路径；统一守护按这份声明拉起进程，不在自己代码里写死本项目布局。
- 测试：在 `practice-back/` 下执行 `python3 -m unittest discover -s tests -q`，零依赖可离线跑；后端未启动时在线用例自动跳过，不算失败。
- 运行数据、日志和缓存：`practice-back/runtime/`，不作为说明资料。

## 公网设备白名单（2026-08-27）

- Practice 公网 FRP 入口使用 `13981`，目标必须是本机 `19531`；旧的 `18882`、`19530` 和无服务的 `8080` 不得作为目标。
- 业务请求必须携带 `X-Android-ID`（或 `android_id` 参数），由统一守护通过 `/Users/mac/.dsh/practice-device-allowlist` 注入白名单（`PRACTICE_REQUIRE_DEVICE_AUTH=1`，2026-09-01 起重新启用）；`/api/v1/health` 免校验。改清单后需重启 practice 生效。
- **维持规则（2026-09-06 定）：白名单始终只保持 2 台设备，超过就删最旧的一个。** 现登记手机 `7a5162abc530f941`、平板 `6b8f0f5ac0c7c504`；当天清理了 2 个 0 请求旧 ID（`b03a66d85b6472f0`、`38bbbe16b994c569`，设备重置/重装前残留，判定依据是 `~/.dsh/api-logs/19531.log` 自 8/28 起 0 请求，在用两台当天均有流量）。在用设备以接口日志为准，别信 ADB 读到的 ANDROID_ID（按应用签名隔离，和 App 实际上报值可能不同）。
- 设备 ID 只是访问门槛，不等于加密身份；正式公网入口仍应使用 HTTPS/反向代理和限流，Practice 主端口不要直接暴露给公网。
- `8888` 用于服务发现和控制（局域网 + 公网 16178）；除 `GET /health` 外同样要求白名单设备标识，与 Practice 共用同一份清单。

## 相关技能

- Practice 全能力入口（接口操作、答案修正、出题导入）：`/Users/mac/Library/Application Support/DeepSeekHarness/ai/skill/practice/SKILL.md`（运行时入口为 `~/.dsh/skills/practice/SKILL.md`）
- 项目开发与验证：`/Users/mac/Library/Application Support/DeepSeekHarness/ai/skill/project-development/SKILL.md`
