"""HTTP handler composition: dispatch, static serving, and the final handler.

The original practice_backend.py mixed URL routing, static-file serving, the
connection lifecycle and every domain handler into one class and one giant
file. Here the domain handlers live in ``pycore.mixins`` as focused mixins; the
routing / static / request-shaping logic stays in ``DispatchMixin``; and
``PracticeHandler`` (used as the HTTP server handler class) just composes them.
All routing and response semantics are preserved unchanged.
"""
import http.server
import mimetypes
import traceback
import urllib.parse
from pathlib import PurePosixPath
import hmac
import time
import gzip
import json
from . import config
from .util import GZIP_MIN_BYTES, fail, json_body, send_json
from .mixins.dashboard import DashboardMixin, HealthMixin, ProgressMixin, RecordsMixin, WeakPointsMixin
from .mixins.answer_edits import AnswerEditsMixin
from .mixins.ai_question_sets import AIQuestionSetsMixin
from .mixins.ai_generation import AIGenerationMixin
from .mixins.ai_mindmaps import AIMindmapsMixin
from .mixins.materials import MaterialsMixin
from .mixins.plot import PlotMixin
from .mixins.practice import PracticeMixin
from .mixins.settings import SettingsMixin
from .mixins.question_sets import QuestionSetsMixin
from .mixins.questions import QuestionsMixin
from .mixins.subjects import SubjectsMixin
from .mixins.wrong_book import WrongBookMixin


# 静态文本资源压缩白名单：这些类型压完仍是纯赚（一次仪表盘约 1.25MB → 约 250KB）。
COMPRESSIBLE_SUFFIXES = (
    ".js", ".mjs", ".css", ".html", ".htm", ".svg", ".json", ".map", ".txt", ".webmanifest",
)
# 压缩结果按 (路径, mtime_ns, 长度) 复用，避免每请求重复 gzip 同一份大文件。
_GZIP_CACHE = {}
_GZIP_CACHE_MAX = 48


def _gzip_static(target, stat, data):
    key = (str(target), stat.st_mtime_ns, stat.st_size)
    cached = _GZIP_CACHE.get(key)
    if cached is not None:
        return cached
    packed = gzip.compress(data, 6)
    if len(_GZIP_CACHE) >= _GZIP_CACHE_MAX:
        _GZIP_CACHE.clear()
    _GZIP_CACHE[key] = packed
    return packed


class UtilsMixin:
    """Small shared helpers that the domain mixins rely on."""

    def _body(self):
        return json_body(self)


# Self-describing route table for GET /help. Kept beside _dispatch so route
# changes are likely to touch the same file; AI_API.md stays the prose doc.
HELP_ROUTES = [
    ("GET", "/help", "接口自述：本表 + 调用约定（调用前先查这里）"),
    ("GET", "/health", "健康检查"),
    ("GET", "/plot/function", "函数图渲染：formula（可重复传或用 ; 分隔多条）+ x_min/x_max/width/height/samples/grid/log_y/theme/title，返回 image/png 的 base64 dataUrl"),
    ("GET", "/dashboard", "首页面板聚合"),
    ("GET", "/subjects", "科目列表"),
    ("POST", "/subjects", "新建科目 {name}"),
    ("PUT", "/subjects/{id}", "修改科目"),
    ("DELETE", "/subjects/{id}", "删除科目"),
    ("GET", "/subjects/{sid}/topics", "专题列表"),
    ("POST", "/subjects/{sid}/topics", "新建专题 {name}"),
    ("PUT", "/subjects/{sid}/topics/{tid}", "修改专题"),
    ("DELETE", "/subjects/{sid}/topics/{tid}", "删除专题"),
    ("GET", "/subjects/{sid}/questions", "按科目列题目，可选 topic_id 限定专题"),
    ("POST", "/questions", "新建或带 id 整体覆盖保存题目"),
    ("POST", "/questions/fix-stem", "修改题干/解析文字 {question_id|question_number[,session_id], stem?, explanation?, expect.stem?}：题库与全部历史快照一起改，历史记录立即显示新题面；只动文字，不动作答、判定与统计；expect.stem 不符则 409 不写入"),
    ("GET", "/questions/{id}", "查询单道题目"),
    ("PUT", "/questions/{id}", "局部更新题目（改题干/解析/答案标签，并同步全部历史作答快照）"),
    ("DELETE", "/questions/{id}", "删除题目（软删除，全链路不可见）"),
    ("GET", "/question-sets", "题集列表"),
    ("PUT", "/question-sets/titles", "批量改题集标题 {sets:[{id, title}]}：只改显示名，题集与题目身份不变；会话里的题集名一并同步"),
    ("DELETE", "/question-sets/{id}", "删除题集本身，不删题目"),
    ("DELETE", "/question-sets/{id}/questions/{question_number}", "从指定题集移除页面题号对应的一道题；不删除题库题目，清理进行中会话里的该题，保留历史已提交记录"),
    ("POST", "/question-sets/{id}/reset", "清空题集的作答进度与练习记录，保留题目"),
    ("POST", "/ai/question-sets/validate", "题集只读校验（导入前必须先过）"),
    ("POST", "/ai/question-sets/import", "题集原子导入；题量按 source 分档（ai_special_import 专项精编固定10题；current_affairs_import 时政月度题集 1-120 题且逐题带考点 topic_id）；覆盖需 allow_overwrite=true"),
    ("GET", "/ai/question-sets/{id}/detail", "题集详情（题干/选项/正解/解析/权重）"),
    ("GET", "/ai/topics/{tid}/question-summary", "专题题目摘要（含作答情况）"),
    ("GET", "/materials", "资料列表"),
    ("GET", "/materials/{id}", "资料详情（含 content）"),
    ("PUT", "/materials/{id}", "保存资料 {title, content, ...}"),
    ("GET", "/ai/mindmaps", "导图列表"),
    ("POST", "/ai/mindmaps", "新建导图 {title, content}"),
    ("GET", "/ai/mindmaps/{id}", "导图详情"),
    ("PUT", "/ai/mindmaps/{id}", "修改导图 {content, ...}"),
    ("DELETE", "/ai/mindmaps/{id}", "删除导图（软删除）"),
    ("GET", "/settings", "用户设置（跨端持久化的偏好）：当前返回 settle_mode（'deferred' 交卷时统一结算 / 'immediate' 翻题即判分落库）"),
    ("PUT", "/settings", "保存用户设置 {settle_mode:'deferred'|'immediate'}"),
    ("POST", "/practice-sessions", "开始练习 {question_set_id[,settle_mode:'immediate'|'deferred']}：settle_mode='immediate' 表示翻过一道题就就地判分落库，'deferred'（默认）表示交卷时统一结算"),
    ("GET", "/practice-sessions/incomplete", "查询已作答但未完成的题集会话（只回会话摘要，不包含题目内容）"),
    ("GET", "/practice-sessions/{id}", "载入练习"),
    ("PUT", "/practice-sessions/{id}/answers/{qid}", "保存作答；qid 为本次练习的 session_item_id"),
    ("DELETE", "/practice-sessions/{id}/answers/{qid}", "清空进行中会话的一题作答和即时结算；qid 为 session_item_id，不删除题目或手写草稿"),
    ("PUT", "/practice-sessions/{id}/drafts/{qid}", "保存草稿"),
    ("POST", "/practice-sessions/{id}/settle", "即时结算单题 {session_item_id[,selected_answer]}：当场判分并落库，返回该题对错，不论对错都一并返回正解与解析；只对进行中的会话生效"),
    ("PUT", "/practice-sessions/{id}/state", "保存练习状态"),
    ("POST", "/practice-sessions/{id}/submit", "提交练习"),
    ("POST", "/practice-sessions/{id}/restore-unanswered", "还原为未作答"),
    ("GET", "/records", "练习记录列表（仅未归档的记录：最近保留的真题/模拟/时政练习；归档记录数据保留但只进仪表盘统计，含 printed/printed_at 打印状态与 kind 来源标记，kind='wrong_book' 为错题练习记录）"),
    ("GET", "/records/{id}", "练习记录详情，含 printed 与 printed_at 状态"),
    ("POST", "/records/{id}/printed", "标记某条已提交练习已触发打印（幂等）"),
    ("DELETE", "/records/{id}", "删除练习记录及关联作答"),
    ("GET", "/wrong-book", "错题本：未划掉的错题（按最近一次交卷时间倒序，含题干/选项/解析快照）+ 进行中错题练习状态；只统计真题/时政/模拟卷来源，AI 出题的题不入本"),
    ("POST", "/wrong-book/practice", "开始或继续错题练习：把当前错题本组成练习会话（不挂题集），作答/暂停/交卷走既有 /practice-sessions/{id} 流程；已答超过 20 题即可提前交卷，只归档已作答的题（未答留在错题本），交卷生成 kind='wrong_book' 的练习记录，答对的题从错题本划掉"),
    ("DELETE", "/wrong-book/{question_id}", "从错题本和进行中的错题练习会话同步删除指定题目"),
    ("GET", "/progress", "整体进度：完成率、题量、覆盖科目"),
    ("GET", "/weak-points", "薄弱点列表，需带 subject_id"),
    ("GET", "/ai/sessions/latest/detail", "最近一次已提交练习详情"),
    ("GET", "/ai/wrong-answers/latest", "最近错题（按提交时间倒序），可选 limit"),
    ("GET", "/ai/weak-points/summary", "AI 薄弱点聚合，需带 subject_id"),
    ("GET", "/ai/progress/summary", "AI 进度聚合"),
    ("GET", "/answer-edits/latest", "定位已提交练习的第 N 题作答：默认最近一套，可带 session_id 指定会话；需带 question_number"),
    ("POST", "/answer-edits/latest/verify", "只读核实已提交练习第 N 题（默认最近一套，可带 session_id）：可带 correct_answer 比较题库正解、作答与复核答案，不写入"),
    ("POST", "/answer-edits/latest/fix", "统一改答案 {question_number, correct_answer[,selected_answer][,expect][,session_id]}：correct_answer 是复核后的正解（必填），与题库不符就改题库并重算同题历史；本次作答默认对齐到正解，答对记对，selected_answer 只在想保持答错时传；session_id 指定目标会话（默认最近一套已提交）；expect 可选，不符则 409 不写入"),
    ("POST", "/answer-edits/refresh-snapshots", "把一套已提交练习的题面快照刷新为题库当前内容 {session_id?}：题库题干/解析/选项修正后，历史记录显示的还是做题当时的旧快照，本接口按题库现状重写快照并同步标准答案；只改题面呈现，不动作答、判定与统计；session_id 缺省取最近一套已提交练习"),
    ("POST", "/ai/question-plans/validate", "出题计划只读校验 {plan:[20项 '字母:权重' 或 {key,weight[,point]}]}；答案 A-D 各5、权重 12/6/2，写正文前先过"),
    ("GET", "/ai/llm/config", "出题模型配置：工具服务下发的服务商与模型清单（不含密钥）+ 当前出题模型"),
    ("POST", "/ai/llm/config", "切换出题模型 {provider, model}，写盘后流水线按此调用"),
    ("POST", "/ai/generation/start", "系统主导 AI 出题：{subject_id, topic_id[, context, set_count 1-5, difficulty low/medium/high, dry_run, allow_overwrite]}；多套按套串行、套内批串行（防模型限流）；后台生成→配平→闸门→导入，返回任务。传 mode='unified' + question_count=20/50/100 走联合套题：跨该科目所有考点一次性合并出题、落 1 套题集；20 题仅覆盖约 1/3 考点，50/100 题覆盖全部"),
    ("GET", "/ai/generation/tasks", "出题任务列表（最近 20 条，倒序）"),
    ("GET", "/ai/generation/tasks/{id}", "出题任务状态：status/progress/result（含日志、批次、token、题集 id）"),
    ("POST", "/ai/generation/tasks/{id}/retry", "重试失败/已取消出题任务：同一条记录退回第一个流程重新排队（不新开台账），只补尚未导入的套数"),
    ("DELETE", "/ai/generation/tasks/{id}", "删除失败或已取消的出题任务台账"),
    ("POST", "/ai/generation/cancel/{id}", "取消进行中的出题任务；批次间生效"),
]


class DispatchMixin(UtilsMixin):
    def _help(self):
        return {
            "ok": True,
            "service": "practice",
            "base_path": "/api/v1/practice",
            "discovery": f"本机默认直连 http://127.0.0.1:{config.PORT}/api/v1/practice（统一守护注入 PRACTICE_BACKEND_ADDRESS，优先使用）；连接失败再 GET http://127.0.0.1:8888/status 取 services.practice.port 重新发现",
            "auth": "本机无需认证；公网模式按 X-Android-ID 白名单",
            "conventions": {
                "写操作": "不需要 confirm 字段；失败响应恒含 error 与 message（同一句说明），可机器分支时另带 error_code，逐项校验明细在 errors",
                "题集": "必须 validate → import 两步，只有 ok=true 且 verified=true 才算导入成功；覆盖已有需 allow_overwrite=true",
                "出题计划": "写正文前先 POST /ai/question-plans/validate 卡布局：答案 A-D 各5、权重 12/6/2，共 20 题；通过后再写题干选项",
                "改答案": "先 POST /answer-edits/latest/verify 只读核实，再 POST /answer-edits/latest/fix：传复核后的正确答案，接口先判断题库正解错没错（错则纠正并重算同题历史），再判断本次作答错没错（默认对齐到正解）；默认定位最近一套已提交练习，body 里带 session_id 可指定其他已提交会话；写前核对可直接在 body 里带 expect（题号定位到的题干/原作答/原正解任几项），不符会 409 且不写入，无需先 GET /answer-edits/latest",
                "统计": "改答案接口已自动重建会话计数/每日统计/薄弱点；响应 verified=true 即写入成功，需核对统计时才回读 records",
                "文档": "请求体与响应字段细节见 practice-back/docs/AI_API.md",
            },
            "routes": [
                {"method": m, "path": p, "purpose": d} for (m, p, d) in HELP_ROUTES
            ],
        }

    def _dispatch(self, method, path, query):
        segments = [s for s in path.split("/") if s]

        # help: self-describing route table
        if path == "/help" and method == "GET":
            return self._help()

        # health
        if path == "/health" and method == "GET":
            return self._health()

        # 函数绘图（服务端出图，前端只展示返回的图像）
        if path == "/plot/function" and method == "GET":
            return self._plot_function(query)

        # dashboard
        if path == "/dashboard" and method == "GET":
            return self._dashboard()

        # subjects
        if path == "/subjects" and method == "GET":
            return self._list_subjects()
        if path == "/subjects" and method == "POST":
            return self._create_subject()
        if len(segments) == 2 and segments[0] == "subjects" and method == "PUT":
            return self._update_subject(segments[1])
        if len(segments) == 2 and segments[0] == "subjects" and method == "DELETE":
            return self._delete_subject(segments[1])

        # topics
        if len(segments) == 3 and segments[0] == "subjects" and segments[2] == "topics" and method == "GET":
            return self._list_topics(segments[1])
        if len(segments) == 3 and segments[0] == "subjects" and segments[2] == "topics" and method == "POST":
            return self._create_topic(segments[1])
        if len(segments) == 4 and segments[0] == "subjects" and segments[2] == "topics" and method == "PUT":
            return self._update_topic(segments[1], segments[3])
        if len(segments) == 4 and segments[0] == "subjects" and segments[2] == "topics" and method == "DELETE":
            return self._delete_topic(segments[1], segments[3])

        # questions
        if len(segments) == 3 and segments[0] == "subjects" and segments[2] == "questions" and method == "GET":
            return self._list_questions(segments[1], query.get("topic_id", [None])[0])
        if path == "/questions" and method == "POST":
            return self._save_question()
        if path == "/questions/fix-stem" and method == "POST":
            return self._fix_stem()
        if len(segments) == 2 and segments[0] == "questions" and method == "GET":
            return self._get_question(segments[1])
        if len(segments) == 2 and segments[0] == "questions" and method == "PUT":
            return self._update_question(segments[1])
        if len(segments) == 2 and segments[0] == "questions" and method == "DELETE":
            return self._archive_question(segments[1])

        # materials
        if path == "/materials" and method == "GET":
            return self._list_materials()
        if len(segments) == 2 and segments[0] == "materials" and method == "GET":
            return self._get_material(segments[1])
        if len(segments) == 2 and segments[0] == "materials" and method == "PUT":
            return self._save_material(segments[1])

        # AI question-set workflow: validate internally, then import atomically
        if path == "/ai/question-sets/validate" and method == "POST":
            return self._ai_validate_question_set()
        if path == "/ai/question-sets/import" and method == "POST":
            return self._ai_import_question_set()
        if path == "/ai/question-plans/validate" and method == "POST":
            return self._ai_validate_question_plan()
        if len(segments) == 4 and segments[:2] == ["ai", "topics"] and segments[3] == "question-summary" and method == "GET":
            return self._ai_topic_summary(segments[2])

        # AI 出题：系统主导流水线（生成→归一→配平→闸门→导入），任务后台执行
        if path == "/ai/llm/config" and method == "GET":
            return self._ai_llm_config()
        if path == "/ai/llm/config" and method == "POST":
            return self._ai_llm_select()
        if path == "/ai/generation/start" and method == "POST":
            return self._ai_generation_start()
        if len(segments) == 4 and segments[:3] == ["ai", "generation", "cancel"] and method == "POST":
            return self._ai_generation_cancel(segments[3])
        if len(segments) == 3 and segments[:2] == ["ai", "generation"] and segments[2] == "tasks" and method == "GET":
            return self._ai_generation_tasks()
        if len(segments) == 4 and segments[:2] == ["ai", "generation"] and segments[2] == "tasks" and method == "GET":
            return self._ai_generation_status(segments[3])
        if len(segments) == 5 and segments[:2] == ["ai", "generation"] and segments[2] == "tasks" and segments[4] == "retry" and method == "POST":
            return self._ai_generation_retry(segments[3])
        if len(segments) == 4 and segments[:3] == ["ai", "generation", "tasks"] and method == "DELETE":
            return self._ai_generation_delete(segments[3])
        if len(segments) == 4 and segments[:2] == ["ai", "question-sets"] and segments[3] == "detail" and method == "GET":
            return self._ai_question_set_detail(segments[2])
        if path == "/ai/sessions/latest/detail" and method == "GET":
            return self._ai_latest_session_detail()
        if path == "/ai/weak-points/summary" and method == "GET":
            return self._ai_weak_points_summary(query)
        if path == "/ai/progress/summary" and method == "GET":
            return self._ai_progress_summary()
        if path == "/ai/wrong-answers/latest" and method == "GET":
            return self._ai_latest_wrong(query)

        # AI mindmap CRUD: storage details stay behind the API.
        if path == "/ai/mindmaps" and method == "GET":
            return self._list_ai_mindmaps()
        if path == "/ai/mindmaps" and method == "POST":
            return self._create_ai_mindmap()
        if len(segments) == 3 and segments[:2] == ["ai", "mindmaps"] and method == "GET":
            return self._get_ai_mindmap(segments[2])
        if len(segments) == 3 and segments[:2] == ["ai", "mindmaps"] and method == "PUT":
            return self._update_ai_mindmap(segments[2])
        if len(segments) == 3 and segments[:2] == ["ai", "mindmaps"] and method == "DELETE":
            return self._delete_ai_mindmap(segments[2])

        # question-sets
        if path == "/question-sets" and method == "GET":
            return self._question_sets()
        # 批量改名走独立路径，不复用 /question-sets/{id}：
        # 改的是标题显示名，与删除题集不是一回事。
        if path == "/question-sets/titles" and method == "PUT":
            return self._rename_question_sets()
        if len(segments) == 2 and segments[0] == "question-sets" and method == "DELETE":
            return self._delete_question_set(segments[1])
        if (len(segments) == 4 and segments[0] == "question-sets"
                and segments[2] == "questions" and method == "DELETE"):
            return self._remove_question_from_set(segments[1], segments[3])
        if len(segments) == 3 and segments[0] == "question-sets" and segments[2] == "reset" and method == "POST":
            return self._reset_question_set(segments[1])

        # answer editing: targets the latest submitted practice session by
        # default; an explicit session_id pins any other submitted session.
        if path == "/answer-edits/latest" and method == "GET":
            raw_number = query.get("question_number", [None])[0]
            try:
                question_number = int(raw_number)
            except (TypeError, ValueError):
                return fail(400, "question_number 必须是正整数")
            session_id = self._normalize_session_id(query.get("session_id", [None])[0])
            if not (session_id is None or isinstance(session_id, str)):
                return session_id
            return self._answer_query(question_number, session_id)
        if path == "/answer-edits/latest/verify" and method == "POST":
            return self._verify_latest_answer()
        if path == "/answer-edits/latest/fix" and method == "POST":
            return self._fix_latest_answer()
        if path == "/answer-edits/refresh-snapshots" and method == "POST":
            return self._refresh_snapshots()

        # 用户设置（偏好，跨端持久化）
        if path == "/settings" and method == "GET":
            return self._settings()
        if path == "/settings" and method == "PUT":
            return self._save_settings()

        # practice sessions
        if path == "/practice-sessions" and method == "POST":
            return self._start_session()
        if path == "/practice-sessions/incomplete" and method == "GET":
            return self._incomplete_practice_sessions()
        if len(segments) == 4 and segments[0] == "practice-sessions" and segments[2] == "answers" and method == "DELETE":
            return self._clear_answer(segments[1], segments[3])
        if len(segments) == 2 and segments[0] == "practice-sessions" and method == "GET":
            return self._load_session(segments[1])
        if len(segments) == 4 and segments[0] == "practice-sessions" and segments[2] == "answers" and method == "PUT":
            return self._save_answer(segments[1], segments[3])
        if len(segments) == 4 and segments[0] == "practice-sessions" and segments[2] == "drafts" and method == "PUT":
            return self._save_draft(segments[1], segments[3])
        if len(segments) == 3 and segments[0] == "practice-sessions" and segments[2] == "state" and method == "PUT":
            return self._save_practice_state(segments[1])
        if len(segments) == 3 and segments[0] == "practice-sessions" and segments[2] == "settle" and method == "POST":
            return self._settle_item(segments[1])
        if len(segments) == 3 and segments[0] == "practice-sessions" and segments[2] == "submit" and method == "POST":
            return self._submit_session(segments[1])
        if len(segments) == 3 and segments[0] == "practice-sessions" and segments[2] == "restore-unanswered" and method == "POST":
            return self._restore_session_to_unanswered(segments[1])

        # records
        if path == "/records" and method == "GET":
            return self._records(query)
        if len(segments) == 3 and segments[0] == "records" and segments[2] == "printed" and method == "POST":
            return self._record_printed(segments[1])
        if len(segments) == 2 and segments[0] == "records" and method == "GET":
            return self._record_detail(segments[1])
        if len(segments) == 2 and segments[0] == "records" and method == "DELETE":
            return self._delete_record(segments[1])

        # 错题本（真题/时政/模拟卷错题的回忆与练习）
        if path == "/wrong-book" and method == "GET":
            return self._wrong_book(query)
        if path == "/wrong-book/practice" and method == "POST":
            return self._start_wrong_book()
        if len(segments) == 2 and segments[0] == "wrong-book" and method == "DELETE":
            return self._delete_wrong_book_item(segments[1])
        if path == "/wrong-book/recall/state" and method == "GET":
            return self._wrong_recall_state()
        if path == "/wrong-book/recall/state" and method == "PUT":
            return self._update_wrong_recall_state()

        # progress
        if path == "/progress" and method == "GET":
            return self._progress()

        # weak-points
        if path == "/weak-points" and method == "GET":
            return self._weak_points(query.get("subject_id", [None])[0])

        return fail(404, f"no route: {method} {path}", error_code="NO_ROUTE")


# 组合顺序即 MRO 顺序：领域 mixin 在前，DispatchMixin 提供路由与静态服务，
# 最后落到 BaseHTTPRequestHandler。新增领域 mixin 只改这一处。
MIXINS = (
    HealthMixin,
    DashboardMixin,
    RecordsMixin,
    ProgressMixin,
    WeakPointsMixin,
    SubjectsMixin,
    QuestionsMixin,
    MaterialsMixin,
    PlotMixin,
    QuestionSetsMixin,
    PracticeMixin,
    SettingsMixin,
    WrongBookMixin,
    AnswerEditsMixin,
    AIQuestionSetsMixin,
    AIGenerationMixin,
    AIMindmapsMixin,
    DispatchMixin,
)


class PracticeHandler(*(MIXINS + (http.server.BaseHTTPRequestHandler,))):
    """The composed HTTP handler served by the backend.

    Routing and static serving come from DispatchMixin; every ``_xxx`` endpoint
    handler comes from the domain mixins above.
    """

    # HTTP/1.1：一条连接复用页面十多个资源，不再每个文件重新握手。所有响应路径
    # （send_json、静态文件、304）都明确给出 Content-Length 或无正文，复用安全。
    protocol_version = "HTTP/1.1"
    # 客户端声明了 Content-Length 却迟迟不发送正文时，让该连接超时断开，
    # 避免一个坏客户端永久占住一个服务线程。
    timeout = 20

    # 请求体上限：与 util.json_body 保持同一口径，且在读的时候就拦住。
    MAX_BODY_BYTES = 2 * 1024 * 1024
    # 单条 API 日志文件上限，超过即滚动一份历史。
    API_LOG_MAX_BYTES = 8 * 1024 * 1024
    API_LOG_OUT_BYTES = 24 * 1024

    def _compact(self, value, limit):
        if value is None:
            return None
        try:
            s = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            return {'_text': str(value)}
        if len(s) <= limit:
            return value
        return {'_truncated': True, '_bytes': len(s), '_text': s[:limit]}

    def _capture_req_in(self, method):
        """捕获一次请求的输入：GET 存查询参数，POST/PUT/DELETE 存请求体（读一次并缓存）。

        体积和格式在「读取阶段」就拦住：超大直接 413 并断开，正文不是合法 JSON
        对象则 400 INVALID_JSON。以前解析失败静默降级成 ``{}``，调用方只会看到
        一句误导性的「字段缺失」，排查时方向全错。
        """
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if method == "GET":
            return {'query': dict(query)}
        try:
            n = int(self.headers.get("Content-Length", "0") or "0")
        except (TypeError, ValueError):
            self._body_error = fail(400, "请求体长度无效", error_code="BAD_REQUEST")
            return {}
        if n <= 0:
            return {}
        if n > self.MAX_BODY_BYTES:
            # 只读到上限字节就断开，不把整块超大正文吞进内存。
            try:
                self.rfile.read(self.MAX_BODY_BYTES)
            except OSError:
                pass
            self.close_connection = True
            self._body_error = fail(
                413, f"请求体超过 {self.MAX_BODY_BYTES} 字节上限", error_code="PAYLOAD_TOO_LARGE")
            return {}
        try:
            raw = self.rfile.read(n)
        except OSError:
            self.close_connection = True
            self._body_error = fail(400, "请求体读取中断", error_code="BAD_REQUEST")
            return {}
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._body_error = fail(400, "请求体必须是有效 JSON", error_code="INVALID_JSON")
            return {}
        if not isinstance(body, dict):
            self._body_error = fail(400, "请求体必须是 JSON 对象", error_code="INVALID_JSON")
            return {}
        self._body_cache = body
        return {'body': body}

    # 请求来源通道判定：回环=local（本机），frpc 隧道拨的是本机局域网 IP（tunnel），
    # 其余来源=lan（局域网直连）。局域网地址带 10 秒缓存，避免每条记录跑一次 ifconfig。
    _LAN_ADDR = {'v': None, 'at': 0.0}

    def _peer_via(self, peer):
        if not peer or peer.startswith('127.') or peer in ('::1', '[::1]'):
            return 'local'
        now = time.time()
        cache = PracticeHandler._LAN_ADDR
        if cache['at'] and now - cache['at'] < 10.0:
            lan_ip = cache['v']
        else:
            lan_ip = None
            try:
                import subprocess
                out = subprocess.run(['/sbin/ifconfig'], capture_output=True, text=True,
                                     timeout=3, check=False).stdout
                for line in out.splitlines():
                    line = line.strip()
                    if line.startswith('inet ') and not line.startswith('inet 127.') and '169.254.' not in line:
                        lan_ip = line.split()[1]
                        break
            except Exception:
                lan_ip = None
            cache.update(v=lan_ip, at=now)
        return 'tunnel' if peer == lan_ip else 'lan'

    def _record_api_call(self, method):
        try:
            log_dir = config.API_LOG_DIR
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / f'{config.PORT}.log'
            # 每个请求都追加一行，原先从不轮转（实测单文件已长到 147MB）。
            # 超过上限滚成 .1 并只保留一份；已经远超上限的历史（比如那次 147MB）
            # 直接丢弃——留着只是把同一份负担换个文件名。
            try:
                size = log_path.stat().st_size
                if size > self.API_LOG_MAX_BYTES:
                    if size > self.API_LOG_MAX_BYTES * 4:
                        log_path.unlink(missing_ok=True)
                    else:
                        prev = log_path.with_name(log_path.name + '.1')
                        prev.unlink(missing_ok=True)
                        log_path.replace(prev)
            except OSError:
                pass
            t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            resp = getattr(self, "_resp", None) or {}
            # 大响应不再二次序列化：正文已在网络层发出，日志只留体积，
            # 否则一次 /questions 要在响应之后再 json.dumps 一遍几百 KB。
            size = resp.get('bytes') or 0
            if size > self.API_LOG_OUT_BYTES:
                out = {'_omitted': True, '_bytes': size}
            else:
                out = self._compact(resp.get('out'), 6000)
            rec = {
                't': t,
                'port': config.PORT,
                'm': method,
                'p': self.path,
                'in': self._compact(getattr(self, "_req_in", {}) or {}, 2000),
                'status': resp.get('status'),
                'out': out,
                'via': self._peer_via(self.client_address[0] if self.client_address else ''),
                'd': f'{t} :{config.PORT} {method} {self.path}',
            }
            with log_path.open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(rec, ensure_ascii=False) + '\n')
        except OSError:
            pass

    def _serve(self, method, head_only=False):
        # HTTP/1.1 复用连接时同一个 handler 实例会处理多条请求，
        # 每条都必须清掉上一条的正文缓存与错误，否则正文会串到下一请求。
        self._body_cache = None
        self._body_error = None
        # HEAD 走 GET 的全部逻辑，只在最后一步不落正文（原先 HEAD 直接 501）。
        self._head_only = head_only
        self._req_in = self._capture_req_in(method)
        self._resp = {'status': None, 'out': None}
        self._handle(method)
        self._record_api_call(method)

    def do_GET(self):
        self._serve("GET")

    def do_HEAD(self):
        self._serve("GET", head_only=True)

    def do_POST(self):
        self._serve("POST")

    def do_PUT(self):
        self._serve("PUT")

    def do_DELETE(self):
        self._serve("DELETE")

    def log_message(self, fmt, *args):
        pass  # quiet

    def _handle(self, method):
        # 正文在读取阶段就被判定为非法（超大 / 非 JSON）时，直接按读取阶段的
        # 结论响应，不再进入路由——否则会冒成一句与真实原因无关的校验错误。
        body_error = getattr(self, "_body_error", None)
        if body_error:
            send_json(self, *body_error)
            return
        parsed = urllib.parse.urlparse(self.path)
        raw_path = urllib.parse.unquote(parsed.path or "/")
        path = raw_path.rstrip("/") or "/"
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if method == "GET" and path in ("/api/v1/health", "/health"):
                result = self._health()
                send_json(self, 200, result if isinstance(result, dict) else {"ok": True})
                return
            api_path = self._api_path(path)
            if api_path is not None:
                if api_path != "/health" and not self._authorized():
                    send_json(self, *fail(401, "设备未在允许列表内：需携带 X-Android-ID 或 android_id 参数", error_code="DEVICE_NOT_ALLOWED"))
                    return
                result = self._dispatch(method, api_path, query)
                if isinstance(result, tuple):
                    code, data = result
                    send_json(self, code, data)
                elif isinstance(result, dict):
                    send_json(self, 200, result)
                else:
                    send_json(self, 200, {"ok": True})
                return
            if method == "GET":
                if self._serve_static(raw_path):
                    return
                send_json(self, *fail(404, "file not found", error_code="NOT_FOUND"))
                return
            send_json(self, *fail(404, f"no route: {method} {path}", error_code="NO_ROUTE"))
        except (ValueError, KeyError, TypeError) as e:
            send_json(self, *fail(400, str(e) or "请求参数无效"))
        except Exception:
            traceback.print_exc()
            send_json(self, *fail(500, "服务器内部错误", error_code="INTERNAL_ERROR"))

    def _authorized(self):
        """Require an allowlisted Android ID when public device auth is enabled."""
        if not config.REQUIRE_DEVICE_AUTH:
            return True
        # 本机回环免校验。公网 13981 由 frpc 拨局域网 IP 转入，来源非回环，会走下面的校验。
        peer = self.client_address[0] if self.client_address else ''
        if peer.startswith('127.') or peer in ('::1', '[::1]'):
            return True
        raw = self.headers.get("X-Android-ID", "").strip().lower()
        # WebView 某些版本对 fetch 的自定义请求头支持不稳定；壳同时传递查询参数作为兼容兜底。
        if not raw:
            parsed = urllib.parse.urlparse(self.path)
            raw = urllib.parse.parse_qs(parsed.query).get("android_id", [""])[0].strip().lower()
        return bool(raw) and any(hmac.compare_digest(raw, allowed) for allowed in config.PUBLIC_DEVICE_IDS)

    def _api_path(self, path):
        # Front uses /api/v1/practice/*; Bridge used to strip that prefix.
        if path.startswith("/api/v1/practice"):
            return path[len("/api/v1/practice"):] or "/"
        if path == "/api/v1" or path.startswith("/api/v1/"):
            # keep /api/v1/health handled above; other /api/v1/* not practice
            rest = path[len("/api/v1"):] or "/"
            if rest == "/health" or rest.startswith("/health/"):
                return None
            return rest
        # bare API routes for local tools (e.g. /health, /dashboard)
        if path == "/health" or path == "/help" or path.startswith((
            "/dashboard", "/subjects", "/questions", "/materials",
            "/question-sets", "/ai", "/practice-sessions", "/answer-edits", "/records",
            "/progress", "/weak-points", "/plot", "/wrong-book",
        )):
            return path
        return None

    def _static_cache_control(self, target):
        # Practice 的资源由局域网服务持续热更新。每次页面访问都必须向服务端
        # 校验 ETag：文件没变时只返回 304，不重传；文件一变立即取得新内容。
        # 不设置 7 天 fresh cache，避免 Android WebView 出现新 HTML/CSS 与旧 JS 混用。
        return "no-cache"

    def _serve_static(self, raw_path):
        front_root = config.FRONT_ROOT
        if not front_root.is_dir():
            return False
        rel = raw_path.lstrip("/")
        if rel.startswith("apps/exam/"):
            rel = rel[len("apps/exam/"):]
        if not rel or raw_path.endswith("/"):
            rel = (rel + "pages/dashboard.html") if rel else "pages/dashboard.html"
        # 根路径与历史 /index.html 链接都落到仪表盘（前端已无 index.html 文件）。
        if rel in ("", "index.html"):
            rel = "pages/dashboard.html"
        # 点开头的文件（配置、规则、编辑器的点文件）不属于对外站点，一律不服务。
        if any(part.startswith(".") and part not in (".", "..")
               for part in PurePosixPath(rel).parts):
            return False
        target = (front_root / rel).resolve()
        try:
            target.relative_to(front_root)
        except ValueError:
            send_json(self, *fail(403, "path outside front root", error_code="FORBIDDEN"))
            return True
        if not target.is_file():
            return False
        stat = target.stat()
        suffix = target.suffix.lower()
        # 变体（是否 gzip）参与 ETag，避免客户端把明文与压缩文当成同一份缓存。
        can_gzip = ("gzip" in (self.headers.get("Accept-Encoding") or "").lower()
                    and suffix in COMPRESSIBLE_SUFFIXES)
        etag = f'W/"{stat.st_mtime_ns}-{stat.st_size}{"-g" if can_gzip else ""}"'
        if self.headers.get("If-None-Match") == etag:
            self._resp = {'status': 304, 'out': None}
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", self._static_cache_control(target))
            self.send_header("Vary", "Accept-Encoding")
            self.end_headers()
            return True
        data = target.read_bytes()
        mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if mime.startswith("text/") or suffix in (
            ".js", ".json", ".svg", ".mjs", ".css", ".map", ".webmanifest",
        ):
            mime += "; charset=utf-8"
        sent_gzip = False
        if can_gzip and len(data) >= GZIP_MIN_BYTES:
            data = _gzip_static(target, stat, data)
            sent_gzip = True
        self._resp = {'status': 200, 'out': {'_hint': 'static', '_bytes': len(data)}}
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", self._static_cache_control(target))
        self.send_header("Vary", "Accept-Encoding")
        if sent_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        if not getattr(self, "_head_only", False):
            try:
                self.wfile.write(data)
            except OSError:
                pass
        return True

