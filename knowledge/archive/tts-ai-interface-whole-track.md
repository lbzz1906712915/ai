---
name: tts-ai-interface-whole-track（已退役）
description: 朗读合成从 App 移到 AI 侧接口（/v1/tts/*，MCP guard_tts_*）——整篇分块合成＋基频对齐，验收口径是“像一个人
aliases: 朗读, TTS, 整篇合成, 语音, 基频
type: project
scope: global
status: archived
created: 2026-11-20
updated: 2026-11-20
---

> 2026-11-20 退役：这类开发经验属「代码里随时能查到」的实现细节，不进现行记忆；原文留档仅供取证，不作现行口径。



<!-- claim: id=C-bcb766 kind=judgment since=2026-11-12 links=- -->
### 2026-11-12 用户定
2026-11-12 用户定：守护 App 里的 TTS 功能整体摘掉（`guard/tool_manifest.py` 不再有 `tts` 条目，核心坞只剩文件/定时任务），改成给自己用的 AI 侧接口，实现落在 `guard/tts.py`：

<!-- claim: id=C-4ca2b5 kind=fact since=2026-11-12 links=- -->
### POST /v1/tts/synthesize` 起任务（text 或 path…
- `POST /v1/tts/synthesize` 起任务（text 或 path、voice、instruct、chunkChars、alignPitch、out），立刻回 jobId；
- `GET /v1/tts/job` 查进度/结果；
- `POST /v1/tts/analyze` 量语气波动；
- MCP 名：`guard_tts_synthesize` / `guard_tts_job` / `guard_tts_analyze`。任务清单落 `state/tts/jobs.json`，守护重启后仍可查结果。

<!-- claim: id=C-a7d600 kind=judgment since=2026-11-12 links=- -->
### 验收口径（用户原话）
验收口径（用户原话）：要“像一个人在念”，起伏不必大，但不能是微软 Edge 那种没有语气波动的机器声。**按声学实测定做法**：逐句合成每句从零起步、说话人基频随机漂，22 句句间中值极差 5.5 个半音，听感就是“每句换个人”；自然朗读句内起伏 2~3 个半音，Edge 单句只有 2.2，所以“平”的是 Edge 而不是本地模型。

<!-- claim: id=C-4ecfda kind=judgment since=2026-11-12 links=- -->
### 药方两条
药方两条：**少切分**（chunkChars 默认 500、实测 600 字/块不截断）× **合成后按测量值对齐**（每块测基频中值，rubberband `--formant -p` 拉向中位数，上限 ±2.5 半音；再按中位 RMS 对齐响度）。Qwen3-TTS CLI 没有 `--seed`，`--pitch` 实测几乎无效（1.08 只抬 0.2 半音），所以只能后处理，不能靠生成参数。

<!-- claim: id=C-659bc5 kind=judgment since=2026-11-12 links=- -->
### 判读指标别用句级极差
判读指标别用句级极差：句尾下压+句首上扬天然 6~8 半音，那是语调不是换人。**说话人一致性看 30 秒窗口极差**（`between_window_range_semitone`）：<1.5 是同一个人；旧逐句链路 5.5、新整轨实测 1.15。

<!-- claim: id=C-c5656e kind=rule since=2026-11-12 links=- -->
### 实测量级
实测量级：81 条国防军队必背 5971 字 → 11 块 → 整轨 23 分 27 秒（1406.8s / 22.5MB @128k），总耗时 36 分钟，单块约 3.5 分钟（含每次 CLI 重新加载模型约 1 分钟，速度≈实时）。

**Why:** App 里的逐句页是给人手工调发音用的，AI 要的是“给稿子拿整轨”一条命令；而逐句合成天然会换人，长度越长越明显，必须先解决再谈接口形态。

**How to apply:** 要出朗读音频就走 MCP `guard_tts_synthesize`（给稿子路径或正文，out 默认覆盖 `~/AI/output/时政早听.mp3` 即发布给定时任务），用 `guard_tts_job` 盯进度（30 分钟量级别在请求里等），出片后用 `guard_tts_analyze` 看窗口极差是否 <1.5。数字写进稿子前先转中文读法；App 侧不再有 TTS 入口，别再改 tool_manifest 加回去。
