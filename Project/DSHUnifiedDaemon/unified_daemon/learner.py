"""每日自动提炼（只读版）：把归档会话提炼进长期记忆，跑法由 schedule.py 排班。

与旧 dsh-better 定时任务的本质区别（2026-09-10 事故的根治）：
- 旧方式把提示词 followup 注入主工作区的 root 会话，无人值守时会"冷恢复"归档会话，
  把它们挂回进程，第二天 dsh-better 删除时 409 session-live；
- 本模块只往守护自建的专用"提炼会话"发 session/prompt（已挂载直接投递，冷会话由
  Harness 自动恢复），绝不触碰既有会话；提炼会话不进归档清单，purge 不会删它，
  每晚复用同一个，不积累驻留。

专用会话身份落 LEARNER_STATE_FILE（只有 scratchSessionId 一件）；触发时刻、开关、下次运行、
每班的成败/耗时/流水只由统一调度器记一处（schedule.py → ~/.dsh/schedule-state.json），
本模块不再自留 lastRun*——两处各记一份必然漂移。
"""
import json
import threading
import uuid

from . import archive, config, log

_LOCK = threading.Lock()  # 串行化投递编排：手动与定时同刻也只走一遍建会话/投递流程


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
    """每晚发给提炼会话的任务提示词。

    流程与判定规则只在 ai/skill/archive-learner/SKILL.md 一处，这里不复述（复述就会漂移），
    只给入口加两条不许让的红线：失败保留、不自行解析内部存储做删除。
    """
    return (
        '每日自动提炼（守护进程定时触发，直接干活，不要寒暄）：'
        '调用 skill 工具加载 archive-learner 技能，按技能正文的完整流程处理所有已归档会话'
        '（清单 → 读正文提炼 → 查重与写后自检 → 落台账 → 清理 → 复核清零）。'
        '硬红线：正文不可读、记忆写入未核对、会话仍在运行或删除接口报错时保留该会话，不得强删；'
        '清理只走技能约定的守护接口，不自行解析内部存储文件。'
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
    """投递一次提炼任务，返回 {'scratchSessionId':…, 'delivered': 'reused'|'new'}。

    已挂载直接投递，冷会话由 Harness 恢复。这里只回答"这一班投进去了没、用的是哪个会话"；
    提炼本身在会话里异步跑，成败由技能落台账，不由本函数下结论。
    """
    logger = logger or log.get_logger()
    with _LOCK:
        state = _load_state()
        scratch = state.get('scratchSessionId')
        if scratch:
            try:
                _prompt_scratch(scratch)
                logger.info(f'每日提炼已投递 scratch={scratch}')
                return {'scratchSessionId': scratch, 'delivered': 'reused'}
            except (ValueError, archive.HarnessUnavailable, OSError) as exc:
                logger.warning(f'提炼会话投递失败，重建专用会话：{scratch} {str(exc)[:120]}')
        scratch = _create_scratch()
        state['scratchSessionId'] = scratch
        _save_state(state)  # 先落盘：会话已真实存在，投递失败也不该下次重复新建
        _prompt_scratch(scratch)
        logger.info(f'每日提炼已投递 新建scratch={scratch}')
        return {'scratchSessionId': scratch, 'delivered': 'new'}


def learner_status(state=None):
    """提炼任务状态：排班与运行记录全部取自统一调度器，本模块只补专用会话身份。"""
    state = state if state is not None else _load_state()
    # 延迟导入：schedule 登记时引用本模块，模块级互相 import 会成环。
    from . import schedule
    t = schedule.task('learner') or {}
    return {
        'enabled': t.get('enabled'),
        'scheduleTime': t.get('time'),
        'nextRunAt': t.get('nextRunAt'),
        'lastRunAt': t.get('lastRunAt'),
        'lastOk': t.get('lastOk'),
        'lastTrigger': t.get('lastTrigger'),
        'lastResult': t.get('lastResult'),
        'scratchSessionId': state.get('scratchSessionId'),
    }


def learner_run_now():
    """手动触发一次；enabled 只约束定时排班，用户显式触发始终执行。

    走调度器而不是直接 run_once：这样手动跑与定时那一班共用同一把任务锁，
    绝不双投递，运行结果也进同一份记录（App 列表看得到"刚刚跑过"）。
    """
    from . import schedule
    out = schedule.run_now('learner') or {}
    status = learner_status()
    status['ok'] = out.get('ok')
    status['seconds'] = out.get('seconds')
    return status
