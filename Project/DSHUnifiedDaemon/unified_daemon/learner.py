"""每日自动提炼调度（只读版）：守护进程内线程，每天固定时刻触发一次 archive-learner。

与旧 dsh-better 定时任务的本质区别（2026-09-10 事故的根治）：
- 旧方式把提示词 followup 注入主工作区的 root 会话，无人值守时会"冷恢复"归档会话，
  把它们挂回进程，第二天 dsh-better 删除时 409 session-live；
- 本模块只往守护自建的专用"提炼会话"发 session/prompt（已挂载直接投递，冷会话由
  Harness 自动恢复），绝不触碰既有会话；提炼会话不进归档清单，purge 不会删它，
  每晚复用同一个，不积累驻留。

状态落 LEARNER_STATE_FILE（scratchSessionId/lastRunAt/lastResult），进程重启不丢。
"""
import datetime
import json
import threading
import time
import uuid

from . import archive, config, log, runtime

_LOCK = threading.Lock()  # 串行化手动触发与定时触发，防止同刻双投递


def _parse_time(text):
    """'HH:MM' → (hour, minute)；非法值回退 03:30。"""
    parts = str(text).split(':')
    try:
        hour, minute = int(parts[0]), int(parts[1])
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except (IndexError, ValueError):
        pass
    return 3, 30


def schedule_time():
    return _parse_time(config.LEARNER_TIME)


def next_run_at(now=None):
    """下一个触发时刻（每天一次，含周末）。"""
    now = now or datetime.datetime.now()
    hour, minute = schedule_time()
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += datetime.timedelta(days=1)
    return candidate


def _load_state():
    try:
        with open(config.LEARNER_STATE_FILE, encoding='utf-8') as fh:
            state = json.load(fh)
        if isinstance(state, dict):
            return state
    except (OSError, ValueError):
        pass
    return {}


def _save_state(state):
    with open(config.LEARNER_STATE_FILE, 'w', encoding='utf-8') as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)


def learner_prompt():
    """每晚发给提炼会话的任务提示词；规则与 ai/skill/archive-learner/SKILL.md 对齐。"""
    return (
        '每日自动提炼（守护进程定时触发，直接干活，不要寒暄）：'
        '调用 skill 工具加载 archive-learner 技能，按技能完整流程处理所有已归档会话：'
        'GET /v1/archive/sessions 列清单；逐条 GET /v1/archive/digest 读正文，'
        '按技能规则提炼、去重、更新长期记忆（含“结论被实测推翻时更新原文档”规则）；'
        'POST /v1/archive/ledger 落台账；全部完成后 POST /v1/archive/purge 删除对应归档会话，'
        '再用 /v1/archive/sessions 复核清零。'
        '硬规则：digest messageCount:0 且 headerFound:false 的会话无需提炼直接 purge；'
        '会话仍在运行或 purge 返回 session-live 时保留会话，不得强制删除。'
    )


def _create_scratch():
    answer = archive._rpc('session/create', {'request': {}})
    session_id = (answer or {}).get('sessionId')
    if not session_id:
        raise archive.HarnessUnavailable(f'session/create 未返回 sessionId: {answer}')
    return session_id


def _prompt_scratch(session_id):
    answer = archive._rpc('session/prompt', {'request': {
        'requestId': f'learner-{uuid.uuid4().hex[:12]}',
        'sessionId': session_id,
        'mode': 'queue',
        'content': [{'type': 'text', 'text': learner_prompt()}],
    }})
    if not (answer or {}).get('accepted'):
        raise archive.HarnessUnavailable(f'session/prompt 未接受: {answer}')


def run_once(logger=None):
    """投递一次提炼任务；返回状态字典。已挂载直接投递，冷会话由 Harness 恢复。"""
    logger = logger or log.get_logger()
    with _LOCK:
        state = _load_state()
        scratch = state.get('scratchSessionId')
        if scratch:
            try:
                _prompt_scratch(scratch)
                state.update(lastRunAt=_now_ms(), lastResult='prompt accepted (reused scratch)')
                _save_state(state)
                logger.info(f'每日提炼已投递 scratch={scratch}')
                return learner_status(state)
            except (ValueError, archive.HarnessUnavailable, OSError) as exc:
                logger.warning(f'提炼会话投递失败，重建专用会话：{scratch} {str(exc)[:120]}')
        scratch = _create_scratch()
        state['scratchSessionId'] = scratch
        _save_state(state)  # 先落盘：会话已真实存在，投递失败也不该下次重复新建
        _prompt_scratch(scratch)
        state.update(lastRunAt=_now_ms(), lastResult='prompt accepted (new scratch)')
        _save_state(state)
        logger.info(f'每日提炼已投递 新建scratch={scratch}')
        return learner_status(state)


def _now_ms():
    return int(time.time() * 1000)


def learner_status(state=None):
    state = state if state is not None else _load_state()
    nxt = next_run_at()
    return {
        'enabled': bool(config.LEARNER_ENABLED),
        'scheduleTime': '%02d:%02d' % schedule_time(),
        'nextRunAt': int(nxt.timestamp() * 1000),
        'scratchSessionId': state.get('scratchSessionId'),
        'lastRunAt': state.get('lastRunAt'),
        'lastResult': state.get('lastResult'),
    }


def learner_run_now():
    """手动触发一次；enabled 只约束定时循环，用户显式触发始终执行。"""
    return run_once()


def learner_loop():
    logger = log.get_logger()
    if not config.LEARNER_ENABLED:
        logger.info('每日提炼调度已停用（DSH_LEARNER_ENABLED=0）')
        return
    while not runtime.STOPPING:
        try:
            delay = (next_run_at() - datetime.datetime.now()).total_seconds()
            logger.info(f'每日提炼调度：{_delay_desc(delay)}后运行')
            if _sleep_with_stop(delay):
                return
            try:
                run_once(logger)
            except Exception as exc:
                logger.error(f'每日提炼投递异常：{str(exc)[:200]}')
                state = _load_state()
                state.update(lastRunAt=_now_ms(), lastResult=f'error: {str(exc)[:160]}')
                _save_state(state)
        except Exception as exc:
            logger.error(f'每日提炼循环异常：{exc}')
            time.sleep(60)


def _delay_desc(delay):
    if delay < 90:
        return f'{int(delay)} 秒'
    return f'{delay / 3600:.1f} 小时'


def _sleep_with_stop(delay):
    end = time.monotonic() + delay
    while not runtime.STOPPING:
        remain = end - time.monotonic()
        if remain <= 0:
            return False
        time.sleep(min(remain, 60))
    return True
