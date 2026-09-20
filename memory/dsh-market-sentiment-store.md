# 板块情绪面样本库与抓取风控现状

**Fact:** 样本库只有一个：`DSHUnifiedDaemon/data/sentiment.db`（`DSH_SENTIMENT_DB` 可覆写，唯一写入者是 `scripts/market/sentiment_fetch.py --store`，由守护排班任务 `sentiment` 每个工作日 15:30 起子进程跑）。两张表：`snapshot`（一天一行市场宽度）+ `board_daily`（一天 1000 行板块原料，496 行业 + 504 概念）。**2026-09-20 用户要求把已攒样本全部清除，并把 `sentiment` 这条排班删掉**：库里 11 个交易日 / 11000 行已删（现为 0 行的空表），任务 `POST /api/v1/schedule/tasks/sentiment/remove` 已生效（`removed=true`、`nextRunAt=null`、守护 App 列表不再显示）。任务定义与抓取脚本仍在，随时可 `restore` 重新排班（恢复后回到代码默认 15:30，历史从 0 重新攒）。

**抓取源现状（2026-09-20 实测）：** 东财桌面板块吧列表页 `guba.eastmoney.com/list,<code>.html` 已上风控——HTTP 200 但只有 2.8KB 的「身份核实」人机验证空壳，帖子 0 条，所以样本里 `posts/replies/reads/neg_title_ratio` 全缺（11000 行里仅 225 行有讨论数据）。同一个板块换手机站 `mguba.eastmoney.com/mguba/list/<code>` 能拿到 243KB 真页面（含帖子），要恢复讨论维度得改 `fetch_guba()` 的 URL + 解析，并且**历史帖子不可回溯**，只能从改完当天开始攒。

**How to apply:** 情绪面分位类指标（backfill/crowd/retailNet）需要 ≥5 个既往交易日（`MIN_HISTORY=5`），历史清零后这些分数一律 `null`，不是 0——消费端（含守护 App）不许把 null 渲染成"很低"。只读接口 `GET /v1/market?kind=sentiment` 不带 `--store`，不写样本，可放心调；样本库文件被删掉后只读路径必须仍答"零天"（`sentiment_store.connect()` 现在顺手 `init(conn)` 建表，之前直接抛 `no such table` 导致工具面 502，已修并有回归测试 `tests/test_sentiment_store.py::test_missing_db_file_reads_as_zero_history`）。改动 `sentiment_store.py` / `sentiment_fetch.py` 不需要重启守护（每次抓取都是新子进程）。
