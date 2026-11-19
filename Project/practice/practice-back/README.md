# practice-back

Practice 的后端：单进程 stdlib HTTP 服务（Python 3.14，`ThreadingHTTPServer`），同时提供 JSON 接口和 `practice-front/` 静态页，数据落在一个 SQLite 文件里。解释器在 `.venv`（由 `~/AI/assets/runtime/python/cpython-3.14.10` 创建），无第三方依赖。

## 运行

由统一守护按 `service.json` 拉起（入口 `runtime/practice_backend.py`，健康检查 `/api/v1/health`），默认监听 `127.0.0.1:19531`。手工跑一次：

```
python3 runtime/practice_backend.py
```

改了 `runtime/pycore/**` 必须重启服务才生效；前端是静态文件，刷新即生效。重启会打断正在跑的出题任务，重启前先查 `GET /api/v1/practice/ai/generation/tasks`。

## 目录

- `runtime/pycore/` 服务代码：`handler.py` 组装 `MIXINS`（16 个 Mixin）与 dispatch，`util.py` 是响应/编码单点（`fail`、`send_json`、gzip），`schema.py` 建表与迁移，`config.py` 集中路径与环境变量，`generation.py`/`llm.py`/`wenzhi.py`/`plot.py` 是被接口调用的能力模块。
- `runtime/pycore/mixins/` 按业务域切分的路由实现，一个文件管一组端点。
- `runtime/data/exam.sqlite3` 唯一业务数据库；`runtime/logs/`、`runtime/cache/`、`runtime/uploads/` 均为运行产物，不当文档看。
- `docs/` 接口与流程真相源：`AI_API.md`（含传输与缓存约定）、`AI_GENERATION_PIPELINE.md`。
- `tools/` 只留薄客户端 `api_client.py` 与运维自检 `self_check.py`。
- `tests/` 零依赖离线用例。

## 环境变量

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `PRACTICE_BACKEND_ADDRESS` | 监听地址端口 | `127.0.0.1:19531` |
| `PRACTICE_FRONT_ROOT` | 静态根目录 | `../practice-front` |
| `PRACTICE_API_LOG_DIR` | 接口调用日志目录 | `~/.guard/api-logs`（守护启动时注入其状态目录） |
| `PRACTICE_TMP_DIR` | 导入与改答案前的备份目录 | `ai/.tmp`（由项目位置反推，守护每天清理超 2 天条目） |
| `PRACTICE_REQUIRE_DEVICE_AUTH` | 公网设备白名单开关 | `0` |
| `PRACTICE_PUBLIC_DEVICE_IDS` | 白名单设备 ID，逗号分隔；由守护按 `DEVICE_TOKENS` 分发注入，不在本机手改 | 空 |

## 验证

- `python3 -m unittest discover -s tests -q`：单元与契约测试，服务未启动时在线用例自动跳过。
- `python3 tools/self_check.py`：对着活服务核对 60 条路由与错误响应形状，改 dispatch 或文档后必跑。
- 接口清单以 `GET /api/v1/practice/help` 为准，动态查询，不靠记忆。
