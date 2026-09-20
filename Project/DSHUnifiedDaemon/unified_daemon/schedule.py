"""定时任务统一调度：守护进程里所有"到点自己跑"的活儿，只在这里登记、只在这里排班。

替代此前散在 learner / sentiment_job / cleanup / frp88 / snapshot 的五个手写 while 循环。
那五个循环各算各的下次触发、各自 sleep，既没有统一开关，也读不到运行外的改动——守护 App
要列出来并管理它们，就必须先有单一真相源：本模块（清单与排班）+ SCHEDULE_STATE_PATH
（开关、触发时刻、上次运行结果）。

纪律：
- 任务本体仍归各业务模块（learner.run_once、sentiment_job.snapshot_once 等），
  本模块只决定"什么时候跑、跑完记什么、失败隔多久重试"；
- 开关与点分的**持久值优先于环境变量默认值**：App 改完立即生效（唤醒调度线程重算），
  不等守护重启；
- 列表回包绝不打网络：只读持久状态与本地文件，守护 App 的定时任务页必须秒开；
- 同一个任务同时只有一个实例在跑（定时触发、启动补跑、手动运行共用一把任务锁）。
"""
import datetime
import threading
import time

from . import cleanup, config, frp88, learner, log, runtime, sentiment_job, snapshot, util

WEEKDAY_NAMES = '一二三四五六日'   # Python weekday()：0=周一 … 6=周日
ALL_DAYS = (0, 1, 2, 3, 4, 5, 6)
WORKDAYS = (0, 1, 2, 3, 4)

JOBS = {}      # id → 任务定义（含运行态 startup_pending / retries_left）
_ORDER = []    # 展示顺序：按登记顺序，不随开关变化跳动
_COND = threading.Condition()          # 开关/点分变更唤醒：所有正在长睡的线程立刻重算
_STATE_LOCK = threading.Lock()         # 状态文件读改写串行（并发落笔会互相覆盖）


# ---------------------------------------------------------------- 状态文件（持久层）
def _state_path():
    return config.SCHEDULE_STATE_PATH


def _load_state():
    data = util.read_json_file(_state_path())
    jobs = data.get('jobs') if isinstance(data, dict) else None
    return jobs if isinstance(jobs, dict) else {}


def _job_state(job_id, jobs=None):
    entry = (jobs if jobs is not None else _load_state()).get(job_id)
    return entry if isinstance(entry, dict) else {}


def _update_state(job_id, patch):
    """读—改—写一次任务状态；整档原子替换（util.write_json_file），不留半截 JSON。"""
    with _STATE_LOCK:
        jobs = _load_state()
        entry = dict(jobs.get(job_id) or {})
        entry.update(patch)
        jobs[job_id] = entry
        util.write_json_file(_state_path(), {'version': 1, 'jobs': jobs})


# 每次运行都留一条流水，最多留这么多：状态文件按 5 个任务 × 20 条算不过几十 KB，
# 再长就是拿守护状态文件当日志本，日志本来就有 ~/.dsh/unified-daemon.log。
RUN_HISTORY_KEEP = 20


def _record_run(job_id, trigger, out):
    """落一次运行记录：lastRun* 给列表用，runs[] 是给「点进去看执行情况」的流水（新→旧）。"""
    at = int(time.time() * 1000)
    run = {'at': at, 'trigger': trigger, 'ok': bool(out.get('ok')),
           'seconds': out.get('seconds'), 'result': (out.get('result') or '')[:200]}
    with _STATE_LOCK:
        jobs = _load_state()
        entry = dict(jobs.get(job_id) or {})
        history = entry.get('runs')
        history = list(history) if isinstance(history, list) else []
        history.insert(0, run)
        del history[RUN_HISTORY_KEEP:]
        entry.update({'lastRunAt': at, 'lastOk': run['ok'], 'lastResult': out.get('result'),
                      'lastTrigger': trigger, 'runs': history})
        jobs[job_id] = entry
        util.write_json_file(_state_path(), {'version': 1, 'jobs': jobs})


def runs(job_id):
    """最近的运行流水（新→旧）；没有记录时给空表，不猜。"""
    history = _job_state(job_id).get('runs')
    return [dict(r) for r in history if isinstance(r, dict)] if isinstance(history, list) else []


def task_detail(job_id):
    """单任务详情：排班状态 + 运行流水。清单只给最后一次，"点进去看执行情况"读的是这里。"""
    if job_id not in JOBS:
        return None
    history = runs(job_id)
    ok_count = sum(1 for r in history if r.get('ok'))
    return {'ok': True, 'task': task(job_id), 'runs': history,
            'runStats': {'kept': len(history), 'ok': ok_count, 'fail': len(history) - ok_count},
            'serverTime': int(time.time() * 1000), 'timeZone': time.strftime('%Z') or 'local'}


# ---------------------------------------------------------------- 任务定义
def _register(job_id, name, tag, purpose, run, time_default, weekdays=ALL_DAYS,
              done=None, retry_in=None, max_retries=0, run_on_start=False,
              editable=True, detail=None, done_local=False):
    """登记一个定时任务。

    run(logger) → {'ok','result','retryIn'}   任务本体（必填）
    done()      → bool                        今天这一班是否已经交差（签到类用它去重）
    done_local  bool                          done() 是否只读本地文件：True 才允许列表接口
                                              顺手回显 doneToday，网络型判定留给排班线程
    retry_in / max_retries                    失败重试间隔与次数（max_retries=None=不限，
                                              签到类要一直补到成功；抓取类给 2 次封顶，
                                              免得夜里没完没了地打上游）
    run_on_start                              守护启动先补一次（当天没跑过才补）
    detail()                                  附加展示信息，只许读本地文件
    """
    JOBS[job_id] = {
        'id': job_id, 'name': name, 'tag': tag, 'purpose': purpose,
        'run': run, 'done': done, 'detail': detail, 'doneLocal': bool(done_local),
        'timeDefault': time_default, 'weekdays': tuple(weekdays),
        'retryIn': retry_in, 'maxRetries': max_retries,
        'runOnStart': run_on_start, 'editable': editable,
        'lock': threading.Lock(), 'startupPending': bool(run_on_start),
    }
    _ORDER.append(job_id)


def _normalize(job_id, fn, ok_keys=('ok',)):
    """跑一次任务本体并把各种返回形状收敛成 {ok,result,retryIn}；异常也算一次失败运行。"""
    logger = log.get_logger()
    try:
        r = fn(logger)
    except Exception as exc:  # noqa: BLE001 — 定时任务绝不能把调度线程带走
        logger.error(f'定时任务 {job_id} 异常：{str(exc)[:200]}')
        return {'ok': False, 'result': f'error: {str(exc)[:160]}'}
    if not isinstance(r, dict):
        r = {'ok': bool(r), 'result': '' if r is None else str(r)[:200]}
    ok = bool(r.get('ok', True))
    for key in ok_keys:
        ok = ok and bool(r.get(key, True))
    return {'ok': ok,
            'result': str(r.get('result') or r.get('message') or r.get('error') or
                           ('成功' if ok else '失败'))[:240],
            'retryIn': r.get('retryIn')}


# ---- 任务本体适配：一行一个，业务实现都在各自模块里 ----
def _run_frp88_checkin(logger):
    r = frp88.tunnel_checkin()
    # 面板回"今日已签到"按成功处理（与手动签到按钮同口径）；没签成才继续补跑：
    # 账号没配好一小时后看一眼，其他失败十分钟重试一次。
    retry = 3600 if r.get('configured') is False else (None if r.get('signed') else 600)
    r = dict(r)
    r.update(ok=bool(r.get('ok')) and bool(r.get('signed')),
             result=r.get('message') or r.get('error') or '', retryIn=retry)
    return r


def _run_meta_checkin(logger):
    r = snapshot.meta_checkin()
    # 站点把签到关了（disabled）不是失败，今天没有可签的班；未配密码一小时后再看。
    signed = bool(r.get('ok')) and (bool(r.get('signed')) or bool(r.get('disabled')))
    retry = None if signed else (3600 if r.get('configured') is False else 600)
    r = dict(r)
    r.update(ok=signed, result=r.get('message') or '签到完成', retryIn=retry)
    return r


def _run_learner(logger):
    # 这一班能确证的只有"投递成功"：提炼在专用会话里异步跑，成不成看技能落的台账。
    out = learner.run_once(logger)
    tail = '复用专用会话' if out.get('delivered') == 'reused' else '新建专用会话'
    return {'ok': True, 'result': f'提炼任务已投递（{tail}），进展看 archive-learner 台账'}


def _run_sentiment(logger):
    ok = sentiment_job.snapshot_once(logger)
    return {'ok': bool(ok), 'result': '样本已入库' if ok else '抓取失败（见守护日志）'}


def _run_cleanup(logger):
    removed = cleanup.cleanup_tmp_once() or {}
    return {'ok': True,
            'result': f"删除 {removed.get('removed', 0)} 项超期临时文件"
                      if removed.get('removed') else '无超期临时文件'}


def _learner_detail():
    state = util.read_json_file(config.LEARNER_STATE_FILE)
    if not isinstance(state, dict):
        return {}
    return {'scratchSessionId': state.get('scratchSessionId')}


_register('learner', '每日记忆提炼', '记忆',
          '每天给守护自建的专用提炼会话投递 archive-learner 任务，把已归档会话提炼进长期记忆并清理；'
          '只投递给自己的专用会话，绝不注入既有会话。',
          lambda logger: _normalize('learner', _run_learner), config.LEARNER_TIME,
          run_on_start=False, detail=_learner_detail)
_register('sentiment', '板块情绪面样本', '行情',
          '工作日收盘后抓一次全市场板块情绪面（含板块吧讨论）写进守护侧 SQLite，'
          '攒日线样本供低吸决策使用；守护每次启动都会先补抓一次，失败再重试 2 次。',
          lambda logger: _normalize('sentiment', _run_sentiment), config.SENTIMENT_TIME,
          weekdays=WORKDAYS, retry_in=900, max_retries=2, run_on_start=True)
_register('cleanup', '临时目录清理', '运维',
          f'每天清理兜底临时目录 ai/.tmp 里隔夜未动的条目（保留 {config.TMP_MAX_AGE_DAYS} 个自然日）；'
          '项目内的 tmp/ 不归守护管。',
          lambda logger: _normalize('cleanup', _run_cleanup), config.CLEANUP_TIME,
          run_on_start=True)
_register('frp88_checkin', '隧道每日签到', '额度',
          '每天在 88FRP 面板签到并把赠送流量自动兑换进套餐；当天没签到成功会每隔 10 分钟补跑。',
          lambda logger: _normalize('frp88_checkin', _run_frp88_checkin), config.CHECKIN_TIME,
          done=frp88.checkin_done_today, done_local=True,
          retry_in=600, max_retries=None, run_on_start=True)
_register('meta_checkin', '元衡每日签到', '额度',
          '每天在元衡控制台签到领点数（站点侧关闭签到时自动跳过）；未签到时每 10 分钟补跑。'
          '额度余额由守护 App 直连供应商读取，与本任务无关。',
          lambda logger: _normalize('meta_checkin', _run_meta_checkin), config.CHECKIN_TIME,
          done=snapshot.meta_checked_in_today, retry_in=600, max_retries=None, run_on_start=True)


# ---------------------------------------------------------------- 读：开关 / 点分 / 排班
def parse_time(text, fallback='03:30'):
    """'HH:MM' → (hour, minute)；非法值回退（默认 03:30，与提炼任务的历史口径一致）。"""
    parts = str(text or '').split(':')
    try:
        hour, minute = int(parts[0]), int(parts[1])
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except (IndexError, ValueError):
        pass
    fb = fallback if isinstance(fallback, tuple) else _split_clock(fallback)
    return fb or (3, 30)


def _split_clock(text):
    parts = str(text or '').split(':')
    try:
        hour, minute = int(parts[0]), int(parts[1])
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except (IndexError, ValueError):
        pass
    return None


def valid_time(text):
    """写入口的合法性判定：只有真正的 HH:MM 才收下，不做静默回退。"""
    return _split_clock(text) is not None


def job(job_id):
    return JOBS.get(job_id)


def is_enabled(job_id):
    """开关真相：持久状态优先，没设过用任务默认值（提炼任务默认值来自 DSH_LEARNER_ENABLED）。"""
    entry = _job_state(job_id)
    if isinstance(entry.get('enabled'), bool):
        return entry['enabled']
    return _default_enabled(job_id)


def _default_enabled(job_id):
    if job_id == 'learner':
        return bool(config.LEARNER_ENABLED)
    return True


def is_removed(job_id):
    """删除标记：任务清单是代码登记的，删不掉定义本体，删的是"这台守护还认这条排班"。

    删掉之后：不再排班、不再启动补跑、手动运行和改配置一律拒绝，App 里归到「已删除」。
    恢复只是把标记摘掉：被删除时清掉的个性化（时刻/开关）不回滚，回到代码默认值。
    """
    return bool(_job_state(job_id).get('removed'))


def is_scheduled(job_id):
    """是否参与排班：既要没被删除，也要开关开着。"""
    return is_enabled(job_id) and not is_removed(job_id)


def schedule_time(job_id):
    """当前生效的触发时刻 'HH:MM'（持久值优先）。"""
    j = JOBS[job_id]
    entry = _job_state(job_id)
    return '%02d:%02d' % parse_time(entry.get('time') or j['timeDefault'], j['timeDefault'])


def schedule_label(job_id):
    days = set(JOBS[job_id]['weekdays'])
    if days == set(ALL_DAYS):
        head = '每天'
    elif days == set(WORKDAYS):
        head = '工作日'
    else:
        head = '周' + '、周'.join(WEEKDAY_NAMES[d] for d in sorted(days))
    return f'{head} {schedule_time(job_id)}'


def next_run_at(job_id, now=None):
    """下一个计划时刻（本地）；任务停用或已删除返回 None。只看计划，不看"今天是否已经跑过"。"""
    j = JOBS.get(job_id)
    if not j or not is_scheduled(job_id):
        return None
    now = now or datetime.datetime.now()
    hour, minute = parse_time(schedule_time(job_id), j['timeDefault'])
    days = set(j['weekdays'])
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    for _ in range(8):   # 8 天内必命中允许的工作日
        if candidate.weekday() in days and candidate > now:
            return candidate
        candidate = (candidate + datetime.timedelta(days=1)).replace(hour=hour, minute=minute)
    return None


def seconds_to_next(job_id, now=None):
    nxt = next_run_at(job_id, now)
    if nxt is None:
        return None
    return max(0.0, (nxt - (now or datetime.datetime.now())).total_seconds())


def is_done_today(job_id):
    """当天这一班是否已交差；没有 done 判定的任务永远按"未完成"排下一次。"""
    j = JOBS.get(job_id)
    if not j or not j['done']:
        return False
    try:
        return bool(j['done']())
    except Exception:  # noqa: BLE001 — 判定失败按未完成，交给正常排班再跑一次
        return False


def task(job_id):
    """单个任务的完整状态（守护 App 列表与写操作回包共用这一份构造）。"""
    j = JOBS.get(job_id)
    if not j:
        return None
    entry = _job_state(job_id)
    enabled = is_enabled(job_id)
    nxt = next_run_at(job_id)
    out = {
        'id': job_id,
        'name': j['name'],
        'tag': j['tag'],
        'purpose': j['purpose'],
        'enabled': enabled,
        'time': schedule_time(job_id),
        'defaultTime': '%02d:%02d' % parse_time(j['timeDefault'], j['timeDefault']),
        'weekdays': list(j['weekdays']),
        'scheduleLabel': schedule_label(job_id),
        'nextRunAt': int(nxt.timestamp() * 1000) if nxt else None,
        'lastRunAt': entry.get('lastRunAt'),
        'lastOk': entry.get('lastOk'),
        'lastResult': entry.get('lastResult'),
        'lastTrigger': entry.get('lastTrigger'),
        'runOnStart': bool(j['runOnStart']),
        'timeEditable': bool(j['editable']),
        'removed': is_removed(job_id),
        'doneToday': is_done_today(job_id) if (j['done'] and j['doneLocal']) else None,
    }
    if j['detail']:
        try:
            out['detail'] = j['detail']()
        except Exception:  # noqa: BLE001 — 附加信息读不到不影响主状态
            out['detail'] = {}
    return out


def tasks():
    """全部任务状态，按登记顺序；纯本地读取，不打网络。"""
    return [task(jid) for jid in _ORDER]


def tasks_payload():
    return {'ok': True, 'tasks': tasks(), 'serverTime': int(time.time() * 1000),
            'timeZone': time.strftime('%Z') or 'local'}


# ---------------------------------------------------------------- 写：开关 / 点分 / 手动跑
def _require(job_id):
    """任务清单是代码登记的，不存在"未知 id 也能写状态"：写操作前先验存在。"""
    if job_id not in JOBS:
        raise KeyError(job_id)
    return JOBS[job_id]


def _require_live(job_id):
    """写操作只认还在排班里的任务：已删除的改开关/改时刻/手动跑一律拒绝，恢复除外。"""
    j = _require(job_id)
    if is_removed(job_id):
        raise ValueError(f'「{j["name"]}」已删除，恢复之后才能改配置或运行')
    return j


def _wake():
    with _COND:
        _COND.notify_all()


def set_enabled(job_id, enabled):
    _require_live(job_id)
    _update_state(job_id, {'enabled': bool(enabled)})
    _wake()   # 停用要立刻止住重试与等待，启用要立刻重算下次触发
    return task(job_id)


def set_time(job_id, text):
    """改触发时刻（守护 App 定时任务页的点分编辑）；非法格式直接报错，不静默回退成默认值。"""
    j = _require_live(job_id)
    if not j['editable']:
        raise ValueError(f'{j["name"]} 不支持修改触发时刻')
    if not valid_time(text):
        raise ValueError('触发时刻要写成 HH:MM（24 小时制），例如 03:30')
    hour, minute = parse_time(text)
    _update_state(job_id, {'time': '%02d:%02d' % (hour, minute)})
    _wake()
    return task(job_id)


def remove_task(job_id):
    """删除任务：登记定义在代码里删不掉，删除的是这条排班——抹掉它的全部个性化状态与运行记录。

    恢复后回到代码默认时刻与默认开关，等于"刚出厂"；删除动作本身是可逆的。
    """
    j = _require(job_id)
    with _STATE_LOCK:
        jobs = _load_state()
        jobs.pop(job_id, None)
        jobs[job_id] = {'removed': True}
        util.write_json_file(_state_path(), {'version': 1, 'jobs': jobs})
    j['startupPending'] = False   # 已删除的任务不再欠守护一次启动补跑
    _wake()
    return task(job_id)


def restore_task(job_id):
    """恢复被删除的任务：摘掉删除标记，个性化仍是代码默认值。"""
    j = _require(job_id)
    _update_state(job_id, {'removed': False})
    _wake()   # 立刻重算下次触发，不等下一轮轮询
    return task(job_id)


def run_now(job_id):
    """手动跑一次（不受开关约束，与"启用只约束定时排班"的既有口径一致）。

    与定时触发共用任务锁：定时那一班正在跑时，这里会排队等它跑完，绝不双跑。
    手动跑不改计划时刻，也不重试（用户要的是这一次的真实结果）。
    """
    j = _require_live(job_id)
    with j['lock']:
        out = _invoke(j, 'manual')
    _wake()
    return out


# ---------------------------------------------------------------- 引擎
def _invoke(j, trigger):
    """执行一次任务并落运行记录；返回归一化结果。调用方必须已持有任务锁。"""
    started = time.time()
    try:
        out = j['run'](log.get_logger())
    except Exception as exc:  # noqa: BLE001 — 兜住 _normalize 之外的任何意外
        out = {'ok': False, 'result': f'error: {str(exc)[:160]}'}
    out = dict(out)
    out['seconds'] = round(time.time() - started, 1)
    _record_run(j['id'], trigger, out)
    log.get_logger().info(f"定时任务 {j['id']} [{trigger}] {'ok' if out.get('ok') else 'fail'} "
                          f"{out['seconds']}s：{out.get('result')}")
    return out


def _wait(seconds):
    """可打断的分段等待：停机信号、开关/点分变更都能立刻醒来。返回 True=该停机了。"""
    deadline = time.monotonic() + max(0.0, float(seconds))
    while not runtime.STOPPING:
        remain = deadline - time.monotonic()
        if remain <= 0:
            return False
        with _COND:
            _COND.wait(min(remain, 5.0))
    return True


def _sleep_to_next(job_id):
    """睡到下一个计划时刻；期间开关或点分变了就立刻醒来重算。"""
    while not runtime.STOPPING:
        delay = seconds_to_next(job_id)
        if delay is None or delay <= 0:
            return
        if _wait(delay):
            return


def _run_occurrence(j, trigger):
    """一个计划班次：跑一次，失败按 retryIn/maxRetries 重试，重试期间尊重停机。"""
    attempt = 0
    out = {}
    while not runtime.STOPPING:
        out = _invoke(j, trigger if attempt == 0 else 'retry')
        if out.get('ok'):
            return out
        if j['retryIn'] is None and out.get('retryIn') is None:
            return out
        if j['maxRetries'] is not None and attempt >= j['maxRetries']:
            return out
        attempt += 1
        if _wait(out.get('retryIn') or j['retryIn']):
            return out


def _job_loop(job_id):
    j = JOBS[job_id]
    logger = log.get_logger()
    if is_removed(job_id):
        logger.info(f'定时任务 {job_id} 已被删除，线程待命不排班（App 里恢复即生效）')
    else:
        logger.info(f'定时任务 {job_id} 排班中：{schedule_label(job_id)}'
                    + ('（启动补跑）' if j['runOnStart'] else ''))
    while not runtime.STOPPING:
        try:
            if not is_scheduled(job_id):
                # 停用与删除都走这条：线程只待命。开关/删除标记一变，_wake 立刻把它叫醒。
                if _wait(30):
                    return
                continue
            if j['startupPending']:
                j['startupPending'] = False
                if not is_done_today(job_id):
                    with j['lock']:
                        _run_occurrence(j, 'startup')
                continue
            if is_done_today(job_id):
                _sleep_to_next(job_id)
                continue
            delay = seconds_to_next(job_id)
            if delay is None:
                if _wait(30):
                    return
                continue
            if delay > 0:
                _sleep_to_next(job_id)
                continue
            with j['lock']:
                _run_occurrence(j, 'schedule')
        except Exception as exc:  # noqa: BLE001 — 单个任务排班出错只影响它自己
            logger.error(f'定时任务循环异常 {job_id}：{exc}')
            if _wait(60):
                return


def start():
    """为每个任务起一条排班线程（守护启动调用；任务数就是线程数）。"""
    threads = []
    for job_id in _ORDER:
        t = threading.Thread(target=_job_loop, args=(job_id,), daemon=True,
                             name=f'dsh-schedule-{job_id}')
        t.start()
        threads.append(t)
    return threads
