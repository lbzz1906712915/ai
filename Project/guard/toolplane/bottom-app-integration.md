# 盘中低吸（kind=bottom）接入守护 APP · 接口设计 v1

2026-09-09 设计定稿，待用户确认集成形态后实施。

## 0. 现状（已实测）

- 后端已上线：`GET /v1/market?kind=bottom`（脚本 `scripts/market/intraday_bottom.py`，网关派发 `market_bottom`，单测 11 项全过）。
- `/help` 已自述：routes 的 /v1/market purpose 含 bottom；`dict.segments['bottom']='低吸'`——APP 日志行按词典自动译为「行情 · 低吸」。
- 守护 APP（`Project/fangcun/android/app/src/main/java/com/lbzz/servicemanager/MainActivity.kt`，单 Activity）现为纯控制台：服务卡/日志流/文件/Practice，无行情 UI。

## 1. 调用契约（冻结）

```
GET {base}/v1/market?kind=bottom&symbol=600346&budget=20000
```

- base：平板/手机局域网直连 `http://192.168.1.65:8888`；非回环来源需带 `X-Android-ID`（APP 已实现，与管理面共用 `config.DEVICE_ALLOWLIST` 白名单）。
- 参数：`symbol` 必填（6 位，可带 sh/sz/bj）；`budget` 可选整数（元，传则折算 40/30/30 档位股数）；`kline` 可选 60-750，默认 500。
- 建议客户端超时 15s（实测 2-5s；网关层上限 60s）。
- Envelope 1.1：`ok/data/warnings/error`；错误码 `INVALID_SYMBOL`、`UPSTREAM_FAILED`(502, retryable)。
- 通道标识：平板调用 via=lan → 绿「局域网」；本机测试 via=local → 灰。

## 2. data 字段 → 展示映射

| 字段 | 内容 | 展示 |
|---|---|---|
| realtime `{name,price,pct}` | 名称/现价/涨跌幅 | 标题行「恒力石化 19.10 +1.65%」 |
| intraday `{price,time,vwap,sessionLow{price,time}}` | 现价/HHMM/分时均价/日内最低 | 副行「分时均价 18.83 ｜ 日内最低 18.39@09:43」 |
| position `{prevLow,low5,ma20,halfYear{positionPct,basis},liehuo500{valid,boxWidthPct,positionPct}}` | 位置层五参考位 | 位置层卡：昨低/近5日低/MA20/半年箱位%；烈火500 valid=false 灰显「无箱体→看趋势」 |
| signals `{s1,s2,vwapFilter,summary}` | 信号状态机 | 状态区（§3），summary 原文做单行大字 |
| ladder `{state,ladder[]{zone,role,pct,budget,shares}}` | 档位预案 | 档位表；budget 未传则无金额/股数列 |
| disclaimer | 非指令声明 | 固定页脚小字 |

## 3. 信号状态色（沿用 APP 现有三色体系）

- `fired` → green「已触发」
- `counting` / vwapFilter `warn` → amber「计数中」「追高警戒」
- `waiting` → muted 灰
- `stale` → amber +「结构过期」
- ladder `no-zone` → 灰（现价低于全部参考位，不追高）

## 4. 集成形态

**A · 零代码（推荐先行）**：不加 APP 界面。交易中平板浏览器开书签
`http://192.168.1.65:8888/v1/market?kind=bottom&symbol=600346`——JSON 直接可读；
APP 日志页自动出现「行情 · 低吸」记录（词典已生效，无需发版）。

**B · APP 低吸页（二期）**：首页加「盘中低吸」入口卡 → 新页：
代码输入框（记住上次）+ budget 框（可选，记住上次）+「查询」按钮；
结果按 §2 渲染；手动刷新，不做后台轮询（省电、避免刷接口）。
实现点：MainActivity 加一个 Panel 入口；网络层复用现有 X-Android-ID 客户端；词典无需再动。

## 5. 边界与已知项

- 阈值样本 = 2026-09-09 单日回测；S1/S2 是规则状态不是买卖指令；disclaimer 已内置响应。
- 盘前（无分时）会回 `UPSTREAM_FAILED`——形态 B 应捕获并降级只显示位置层；是否后端加 `session` 字段二期再定。
- 新设备首次调用要把其 android_id 加入 `DEVICE_ALLOWLIST`，否则 401/403。
- S1/S2 状态与「价位档」独立：信号 fired ≠ 现价在档位区，两者都满足才算「可执行」。

## 6. 验收清单（形态 B）

1. ~~平板局域网查 600346 → 三区可见，接口行 via=绿「局域网」。~~ → 2026-09-09 改在手机（REDMI K80 Ultra）实测通过：600346 三区可见。前置修复：8888 `/v1/*` 原为仅回环闸门，现对允许清单设备开放只读 `GET /v1/market`（其余工具路由仍仅回环）。
2. 日志行词典翻译「行情 · 低吸」（control.py 词典 'bottom': '低吸'，日志流已见「低吸」）。
3. 错误路径：非法代码 → APP 层 ^\d{6}$ 拦截；6 位未知代码 → 守护 502 UPSTREAM_FAILED，APP 显示「实时/分时渠道失败（502），已降级为位置层」（2026-09-09 手机实测）；断网 → request() 超时提示（代码路径在）。
4. budget=20000 → 档位含金额/股数列（2026-09-09 手机实测 18.50→400 股、18.12→300 股）。
5. 收盘后查询 → 以全天数据复核 S1/S2（当日 600346：S1 0946 触发、S2 1455 触发）。
6. 2026-09-09 追加修复：paintBottom 先剥 envelope（data 优先，兼容顶层平铺），否则 502 降级时界面空白无提示。
