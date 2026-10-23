"""每日自动提炼：触发点搬到了 Harness 侧「自动化任务」，本模块管专用会话与状态回读。

2026-10-04 改造（为什么不再由守护排这一班）：
- Harness 侧边栏「自动化任务」读的是 Harness 自带调度器（dsh-schedule 的 schedule/catalog），
  与守护调度器（schedule.py → ~/.dsh/schedule-state.json）互不相通：守护排得再准，
  那一页也永远看不到。
- 于是一个触发点只能留一处：每天 03:00 的提醒建在专用提炼会话里（TASK_TITLE），
  由 Harness 投递，守护不再排 03:00 那一班——两处都排就是一天跑两遍。
- dsh-schedule 没有给外部程序留创建通道（schedule/create 路由 404，ScheduleService.create
  没有 @Remote），唯一能建提醒的是会话内的 schedule_create 工具，所以建/自愈只能
  "在专用会话里发一条一次性配置提示词"，再由本模块回读确认，不凭投递成功就下结论。

与旧 dsh-better 定时任务的本质区别（2026-09-10 事故的根治）不变：
- 提示词只进守护自建的专用"提炼会话"，绝不注入既有会话；
- 提炼会话不进归档清单（万一进了，_ensure_scratch_unarchived 用官方接口摘出来），
  purge 不会删它；每晚复用同一个，不积累驻留；
- 建专用会话点名默认工作区（workspaceId）：不点名时 cwd 落到 Harness 进程工作目录、
  不挂任何工作区，侧边栏就每次重建都多一条「未分组」会话（2026-10-22 用户反馈）。

专用会话身份落 LEARNER_STATE_FILE（`scratchSessionId` + 建它会话时点名的 `agentPreset`：
会话的组合在第一条消息之后就被 Harness 锁死，预设换了只能换会话，不记下这一件就判不出过期）；
排班真相在 Harness（~/.dsh/storages/schedule.json），本模块只回读、不另存一份以免漂移。
"""
import json
import os
import threading
import time
import uuid

from . import archive, config, log

_LOCK = threading.Lock()  # 串行化建会话/投递/自愈：手动与启动对账同刻也只走一遍

TASK_TITLE = '每日归档提炼'      # Harness「自动化任务」页里那一行的标题（回读靠它认领）
TASK_TIME_ZONE = 'Asia/Shanghai'
_CREATE_TIMEOUT = 45.0           # 会话里建提醒是异步的：发出指令后回读确认的上限
_CREATE_POLL = 3.0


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
    """每晚发给提炼会话的任务提示词（同时是 Harness 提醒里存的那段原文）。

    流程与判定规则只在 ai/skill/archive-learner/SKILL.md 一处，这里不复述（复述就会漂移），
    只给入口加两条不许让的红线：失败保留、不自行解析内部存储做删除。
    """
    return (
        '每日自动提炼（守护进程定时触发，直接干活，不要寒暄）：'
        '调用 skill 工具加载 archive-learner 技能，按技能正文的完整流程处理所有已归档会话'
        '（清单 → 读正文提炼 → 查重与写后自检 → 落台账 → 清理 → 复核清零）。'
        '硬红线：正文不可读、记忆写入未核对、会话仍在运行或删除接口报错时保留该会话，不得强删；'
        '清理只走技能约定的守护接口，不自行解析内部存储文件。'
        '提炼从紧：默认不写记忆，只有长期有价值的才写；无价值会话落台账后照常清理，不许为了凑条目而写。'
        '以本轮实测为准：第一步必须实调技能正文里的归档清单接口，把本轮拿到的 HTTP 状态码与 count '
        '原样写出来；本会话历史里关于"守护不可用/503"的旧结论一律不算数，禁止凭印象或照抄历史回复下结论。'
        '只要清单里还有未提炼会话，就继续处理，做完一个立刻做下一个，直到清单为空或撞上硬红线才结束本轮；'
        '结束时报告本轮处理数与剩余 pending。'
    )


def setup_prompt():
    """一次性配置提示词：只建/认领那条每日提醒，本轮不许提炼。

    Harness 提醒的存在与否是自愈的对象，所以提示词里先让会话自己 schedule_list 认领，
    避免"对账重发 + 上一条还没处理完"时建出两条同名提醒。
    """
    return (
        f'【一次性配置，不要提炼】只做一件事：让 Harness「自动化任务」里有标题为「{TASK_TITLE}」的每日提醒。\n'
        f'1) 先调用 schedule_list 看本会话是否已有同标题提醒；有就回报它的 id，什么都不要建。\n'
        f'2) 没有就调用 schedule_create 建一条，参数照抄：\n'
        f'   title: {TASK_TITLE}\n'
        f'   daily: {{"time": "{config.LEARNER_TIME}:00", "time_zone": "{TASK_TIME_ZONE}"}}\n'
        f'   prompt: 下面横线之间的原文，逐字复制，不要改写、不要加前后缀\n'
        f'---\n{learner_prompt()}\n---\n'
        f'3) 回报新建提醒的 id。除此之外什么都不做：本轮不要读归档清单、不要提炼、不要清理。'
    )


def _ensure_scratch_unarchived(session_id, logger=None):
    """专用提炼会话必须留在归档清单外，否则每天都是"投递成功但一步不跑"。

    DSH 0.2.0 官方 archived-session-gate（dsh-api-session-controller）会 reject 归档会话的
    模型步进：session/prompt 照收，模型步进被拒，于是调度器只看到"投递成功"。
    2026-10-04 发现专用会话 session-877895cb… 就在归档清单里，此前每班 03:00 都这么空转。
    这里按官方 workspaceRegistry/unarchiveSession 自愈（幂等：不在清单里就原样返回）。
    """
    try:
        archived = {item['id'] for item in archive._archived_items()}
        if session_id not in archived:
            return False
        archive._rpc('workspaceRegistry/unarchiveSession', {'sessionId': session_id})
    except (ValueError, archive.HarnessUnavailable, OSError) as exc:
        if logger:
            logger.warning(f'提炼会话归档态自愈失败（本班可能空转）：{session_id} {str(exc)[:120]}')
        return False
    if logger:
        logger.info(f'提炼会话曾被归档，已用官方接口恢复可见性：{session_id}')
    return True


def _default_workspace_id():
    """默认工作区 id：读 Harness 工作区台账里第一个目录还在的工作区。

    session/create 不给 workspaceId 时，cwd 用 Harness 进程工作目录、且不挂任何工作区，
    专用会话每次重建都会落到侧边栏「未分组」。点名 workspaceId 会同时拿到工作区 cwd 并
    被官方 attachSession 挂进分组。台账读不到、没有可用目录的工作区时返回 None，
    退回旧行为（宁可还是未分组，也不因此拦住投递）。
    """
    try:
        with open(config.WORKSPACES_FILE, encoding='utf-8') as fh:
            data = json.load(fh)
        workspaces = ((data if isinstance(data, dict) else {}).get('tables') or {}).get('workspaces') or {}
        for workspace_id, record in workspaces.items():
            path = str((record or {}).get('path') or '')
            if workspace_id and path and os.path.isdir(path):
                return workspace_id
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return None


def _create_scratch():
    """新建专用提炼会话，显式点名预设与工作区。

    不点名等于"部署当时的默认预设"，而会话的组合在第一条消息之后就锁死
    （agent-preset/locked）：2026-10-04 那个专用会话建在 ptc 上，后来组合挂载失败，
    被永久钉成"只剩 19 个插件工具、没有 bash/read/run_code"——每晚照投递、每晚空转。
    点名纯内置的 standard 预设，才敢把无人值守的一班交给它。
    不点名工作区则会让每次重建的专用会话都掉进侧边栏「未分组」（2026-10-22 反馈）。
    """
    request = {'agentPreset': config.LEARNER_AGENT_PRESET} if config.LEARNER_AGENT_PRESET else {}
    workspace_id = _default_workspace_id()
    if workspace_id:
        request['workspaceId'] = workspace_id
    answer = archive._rpc('session/create', {'request': request})
    session_id = (answer or {}).get('sessionId')
    if not session_id:
        raise archive.HarnessUnavailable(f'session/create 未返回 sessionId: {answer}')
    return session_id


def _preset_stale(state):
    """状态里记的预设与当前配置不一致 → 这个会话得换掉。

    只认"记过预设"的状态：没记过的（引入本字段之前建的会话）不猜、不强换，
    免得守护一升级就把还能用的会话拆了。
    """
    recorded = state.get('agentPreset')
    return recorded is not None and recorded != config.LEARNER_AGENT_PRESET


def _scratch_missing(session_id):
    """专用会话是不是已经不存在了（用户在会话列表里把它删掉了）。

    Harness 那条提醒按 id 投递，会话被永久删除后提醒不会自己消失：不换会话的话，
    每天 03:00 都会投进一个不存在的会话，且状态回读还显示 enabled=true，属于
    "看着正常、实际空转"。只认正文文件缺席（FileNotFoundError）；其它 OSError
    当作暂时读不到，不因此拆会话。
    """
    if not session_id:
        return False
    try:
        archive._session_file(session_id)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def _remember_scratch(state, session_id):
    """专用会话身份落盘：先落盘再投递（会话已真实存在，投递失败也不该下次重复新建）。

    整份重写而不是原地加两个键：这个文件只装专用会话身份，老版本留下的 `lastRun*`
    这类键要顺手清掉——两处各记一份运行记录必然漂移。
    """
    state.clear()
    state['scratchSessionId'] = session_id
    state['agentPreset'] = config.LEARNER_AGENT_PRESET
    _save_state(state)


def _prompt_scratch(session_id, text=None):
    answer = archive._rpc('session/prompt', {'request': {
        'requestId': f'learner-{uuid.uuid4().hex[:12]}',
        'sessionId': session_id,
        'mode': 'queue',
        'content': [{'type': 'text', 'text': text or learner_prompt()}],
    }})
    if not (answer or {}).get('accepted'):
        raise archive.HarnessUnavailable(f'session/prompt 未接受: {answer}')


def _catalog():
    """Harness 侧全部提醒（Host 目录，跨会话）：侧边栏「自动化任务」读的就是这一份。"""
    rows = archive._rpc('schedule/catalog', {})
    return [row for row in (rows or []) if isinstance(row, dict)]


def _record_of(entry):
    """目录行可能是拍平的记录，也可能带 record 字段（存储行形态），两种都认。"""
    record = entry.get('record')
    return record if isinstance(record, dict) else entry


def _task_of(entries, session_id):
    """认领属于专用会话的那条每日提醒（标题 + 活跃 + 绑本会话）。"""
    for entry in entries:
        if entry.get('status') != 'active':
            continue
        record = _record_of(entry)
        if record.get('title') != TASK_TITLE:
            continue
        if session_id is None or entry.get('sessionId') == session_id:
            return entry
    return None


def _epoch_ms(value):
    """ISO-8601 串或已是毫秒数 → epoch 毫秒；认不出就 None（绝不猜）。"""
    import datetime
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace('Z', '+00:00')
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return int(moment.timestamp() * 1000)


def run_once(logger=None):
    """投递一次提炼任务，返回 {'scratchSessionId':…, 'delivered': 'reused'|'new'}。

    已挂载直接投递，冷会话由 Harness 恢复。这里只回答"这一班投进去了没、用的是哪个会话"；
    提炼本身在会话里异步跑，成败由技能落台账，不由本函数下结论。
    """
    logger = logger or log.get_logger()
    with _LOCK:
        state = _load_state()
        scratch = state.get('scratchSessionId')
        if scratch and _preset_stale(state):
            logger.warning(f'专用提炼会话的预设与配置不符（{state.get("agentPreset")!r} → '
                           f'{config.LEARNER_AGENT_PRESET!r}），本班换新会话：{scratch}')
            scratch = None
        if scratch and _scratch_missing(scratch):
            logger.warning(f'专用提炼会话已不存在（被删除），本班换新会话：{scratch}')
            scratch = None
        if scratch:
            _ensure_scratch_unarchived(scratch, logger)
            try:
                _prompt_scratch(scratch)
                logger.info(f'每日提炼已投递 scratch={scratch}')
                return {'scratchSessionId': scratch, 'delivered': 'reused'}
            except (ValueError, archive.HarnessUnavailable, OSError) as exc:
                logger.warning(f'提炼会话投递失败，重建专用会话：{scratch} {str(exc)[:120]}')
        scratch = _create_scratch()
        _remember_scratch(state, scratch)  # 先落盘：会话已真实存在，投递失败也不该下次重复新建
        _prompt_scratch(scratch)
        logger.info(f'每日提炼已投递 新建scratch={scratch}')
        return {'scratchSessionId': scratch, 'delivered': 'new'}


def ensure_daily_task(logger=None):
    """守护启动对账：Harness 侧要有那条每日提醒，专用会话不能躺在归档清单里。

    返回 {'ok', 'created', 'pending', 'taskId', 'scratchSessionId', 'error'}。
    唯一的创建通道是"专用会话里的 schedule_create 工具"，所以缺了就发一条一次性配置
    提示词、再回读确认；回读不到只报 pending，不重发（重发会把同一件事排两遍）。
    专用会话的预设与配置不符时先换会话：旧会话上的那条提醒会被下面的同名清理删掉，
    再由新会话重建，避免侧边栏里留一条绑在废会话上的死任务。
    """
    logger = logger or log.get_logger()
    out = {'ok': False, 'created': False, 'pending': False,
           'taskId': None, 'scratchSessionId': None, 'error': None}
    with _LOCK:
        state = _load_state()
        scratch = state.get('scratchSessionId')
        if scratch and _preset_stale(state):
            logger.warning(f'专用提炼会话的预设与配置不符（{state.get("agentPreset")!r} → '
                           f'{config.LEARNER_AGENT_PRESET!r}），重建专用会话并重绑提醒：{scratch}')
            scratch = None
        if scratch and _scratch_missing(scratch):
            logger.warning(f'专用提炼会话已被删除，重建专用会话并重绑提醒：{scratch}')
            scratch = None
        if scratch:
            _ensure_scratch_unarchived(scratch, logger)
        else:
            scratch = _create_scratch()
            _remember_scratch(state, scratch)
            logger.info(f'提炼专用会话已新建：{scratch}'
                        f'（预设 {config.LEARNER_AGENT_PRESET or "部署默认"}）')
        out['scratchSessionId'] = scratch
        try:
            entries = _catalog()
        except (ValueError, archive.HarnessUnavailable, OSError) as exc:
            out['error'] = str(exc)[:200]
            return out
        mine = _task_of(entries, scratch)
        if mine is not None:
            out.update(ok=True, taskId=_record_of(mine).get('id') or mine.get('id'))
            return out
        # 同名提醒绑在别的会话上（多半是专用会话被重建过）：留着侧边栏就是一条死任务。
        for stale in entries:
            record = _record_of(stale)
            if record.get('title') != TASK_TITLE or stale.get('sessionId') == scratch:
                continue
            try:
                archive._rpc('schedule/delete', {'request': {
                    'sessionId': stale.get('sessionId'), 'id': record.get('id') or stale.get('id')}})
                logger.info(f'清理绑在旧会话上的提炼提醒：{stale.get("id")} {stale.get("sessionId")}')
            except (ValueError, archive.HarnessUnavailable, OSError) as exc:
                logger.warning(f'清理旧提炼提醒失败：{stale.get("id")} {str(exc)[:120]}')
                out['error'] = f'已存在同标题提醒但绑在会话 {stale.get("sessionId")} 上，且清理失败：{str(exc)[:120]}'
                return out
        if not config.LEARNER_ENABLED:
            out['error'] = 'DSH_LEARNER_ENABLED=0：守护不自动创建/自愈这条 Harness 提醒'
            return out
        try:
            _prompt_scratch(scratch, setup_prompt())
        except (ValueError, archive.HarnessUnavailable, OSError) as exc:
            out['error'] = f'创建指令未投递：{str(exc)[:200]}'
            return out
        logger.info(f'已请提炼会话在 Harness 侧创建每日提醒（{TASK_TITLE} {config.LEARNER_TIME}）')
        deadline = time.monotonic() + _CREATE_TIMEOUT
        while time.monotonic() < deadline:
            time.sleep(_CREATE_POLL)
            try:
                entries = _catalog()
            except (ValueError, archive.HarnessUnavailable, OSError) as exc:
                out['error'] = str(exc)[:200]
                continue
            mine = _task_of(entries, scratch)
            if mine is not None:
                task_id = _record_of(mine).get('id') or mine.get('id')
                out.update(ok=True, created=True, taskId=task_id, error=None)
                logger.info(f'Harness 每日提醒已建：{task_id} {TASK_TITLE}')
                return out
        out['pending'] = True
        out['error'] = f'已发出创建指令，{int(_CREATE_TIMEOUT)} 秒内没回读到提醒（下次对账/查状态可见）'
        return out


def learner_status(state=None):
    """提炼任务状态：排班字段回读 Harness 侧那条真实提醒，本模块只补专用会话身份。

    守护调度器不再排这一班，所以这里绝不回显守护自己的排班表——那个表里根本没有它。
    Harness 不可达或提醒不在时 enabled=False 并把原因放 error，不编造时刻与下次运行时间。
    """
    state = state if state is not None else _load_state()
    scratch = state.get('scratchSessionId')
    status = {
        'enabled': False, 'scheduleTime': None, 'timeZone': None, 'kind': None,
        'title': TASK_TITLE, 'nextRunAt': None, 'taskId': None, 'taskSessionId': None,
        'promptMatches': None, 'sessionMatches': None,
        'lastRunAt': None, 'lastOk': None, 'lastTrigger': None, 'lastResult': None,
        'scratchSessionId': scratch, 'agentPreset': state.get('agentPreset'),
        'presetStale': _preset_stale(state), 'scratchMissing': _scratch_missing(scratch),
        'source': 'harness-schedule', 'error': None,
    }
    try:
        entries = _catalog()
    except (ValueError, archive.HarnessUnavailable, OSError) as exc:
        status['error'] = str(exc)[:200]
        return status
    task = _task_of(entries, scratch)
    if task is None:
        status['error'] = f'Harness「自动化任务」里没有启用的「{TASK_TITLE}」提醒'
        return status
    record = _record_of(task)
    clock = record.get('time')
    status.update(
        enabled=True,
        taskId=record.get('id') or task.get('id'),
        taskSessionId=task.get('sessionId'),
        sessionMatches=task.get('sessionId') == scratch,
        kind=record.get('kind'),
        timeZone=record.get('timeZone'),
        scheduleTime=clock[:5] if isinstance(clock, str) and len(clock) >= 5 else None,
        nextRunAt=_epoch_ms(record.get('scheduledAt')),
        promptMatches=record.get('prompt') == learner_prompt(),
    )
    delivery = task.get('lastDelivery')
    if isinstance(delivery, dict) and delivery:
        status['lastRunAt'] = _epoch_ms(delivery.get('deliveredAt') or delivery.get('scheduledAt'))
        status['lastOk'] = True
        status['lastTrigger'] = 'scheduled'
        where = f'（messageId {delivery.get("messageId")}）' if delivery.get('messageId') else ''
        status['lastResult'] = f'Harness 已投递到专用提炼会话{where}'
    return status


def learner_run_now():
    """手动触发一次：直接往专用会话投递提炼任务。

    enabled 只约束定时，用户显式触发始终执行；不再走 schedule.run_now——守护已不排
    这一班，走调度器只剩空壳。投递锁仍在 run_once 里，并发调用不会双投递。
    """
    started = time.monotonic()
    out = run_once()
    status = learner_status()
    status['ok'] = True
    status['seconds'] = round(time.monotonic() - started, 3)
    status['delivered'] = out.get('delivered')
    tail = '复用专用会话' if out.get('delivered') == 'reused' else '新建专用会话'
    status['lastResult'] = f'提炼任务已投递（{tail}），进展看 archive-learner 台账'
    return status
