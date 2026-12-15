"""定时任务统一调度：守护进程里所有"到点自己跑"的活儿，只在这里登记、只在这里排班。

替代此前散在 sentiment_job / cleanup / frp88 / snapshot 的手写 while 循环。
那些循环各算各的下次触发、各自 sleep，既没有统一开关，也读不到运行外的改动——守护 App
要列出来并管理它们，就必须先有单一真相源：本模块（清单与排班）+ SCHEDULE_STATE_PATH
（开关、触发时刻、上次运行结果）。

纪律：
- 任务本体仍归各业务模块（sentiment_job.snapshot_once、cleanup 等），
  本模块只决定"什么时候跑、跑完记什么、失败隔多久重试"；
- 开关与点分的**持久值优先于环境变量默认值**：App 改完立即生效（唤醒调度线程重算），
  不等守护重启；
- 列表回包绝不打网络：只读持久状态与本地文件，守护 App 的定时任务页必须秒开；
- 同一个任务同时只有一个实例在跑（定时触发、启动补跑、手动运行共用一把任务锁）。
"""
import datetime
import os
import subprocess
import threading
import time

from . import (bai_quota, cleanup, config, dream, etf_job, frp88, git_daily, log,
               morning_audio, opencode_bridge, opencode_distill, platform as host, proc,
               runtime, sentiment_job, snapshot, util)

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


def _load_doc():
    """读整档并归一：jobs = 只装**还在排班里**的任务的状态，deleted = 已删除的任务 id 清单。

    旧格式（version 1）把删除写成 jobs 里一个 `{'removed': true}` 存根，等于"已经删掉的任务
    还在排班表里占一行"——用户 2026-09-27 点名要排班表与定时任务完全同步：删除的任务不留行，
    只在 deleted 里记一个 id。读到旧存根就地挪走（行丢掉、id 进 deleted），下次写盘自然收敛。
    """
    data = util.read_json_file(_state_path())
    if not isinstance(data, dict):
        return {}, []
    raw = data.get('jobs') if isinstance(data.get('jobs'), dict) else {}
    deleted = [str(x) for x in (data.get('deleted') or []) if isinstance(x, str)]
    jobs = {}
    for jid, entry in raw.items():
        if not isinstance(entry, dict):
            continue
        if entry.get('removed'):
            if str(jid) not in deleted:
                deleted.append(str(jid))
            continue
        entry = dict(entry)
        entry.pop('removed', None)   # 删除凭据只留一份（deleted 清单），活行里不留半截标记
        jobs[str(jid)] = entry
    return jobs, deleted


def _write_doc(jobs, deleted):
    """整档原子替换（util.write_json_file）：并发读改写由 _STATE_LOCK 串行，不留半截 JSON。"""
    util.write_json_file(_state_path(), {'version': 2, 'jobs': jobs, 'deleted': sorted(set(deleted))})


def _load_state():
    """还在排班里的任务状态（jobs 段）；已删除的任务不在这里，看 deleted_ids()。"""
    return _load_doc()[0]


def deleted_ids():
    """这台守护已删除（不再排班）的任务 id；顺序稳定，供清单与恢复判定。"""
    return _load_doc()[1]


def _job_state(job_id, jobs=None):
    entry = (jobs if jobs is not None else _load_state()).get(job_id)
    return entry if isinstance(entry, dict) else {}


def _update_state(job_id, patch):
    """读—改—写一次任务状态；已删除的任务不留行（它的个性化与运行记录早该清空）。"""
    with _STATE_LOCK:
        jobs, deleted = _load_doc()
        if job_id in deleted:
            return
        entry = dict(jobs.get(job_id) or {})
        entry.update(patch)
        jobs[job_id] = entry
        _write_doc(jobs, deleted)


# 每次运行都留一条流水，最多留这么多：状态文件按 5 个任务 × 20 条算不过几十 KB，
# 再长就是拿守护状态文件当日志本，日志本来就有 ~/.guard/guard.log。
RUN_HISTORY_KEEP = 20


def _record_run(job_id, trigger, out):
    """落一次运行记录：lastRun* 给列表用，runs[] 是给「点进去看执行情况」的流水（新→旧）。

    已删除的任务不留行：删除就是把它从排班表里彻底拿掉，别在写运行记录时又偷偷塞回去。
    """
    at = int(time.time() * 1000)
    run = {'at': at, 'trigger': trigger, 'ok': bool(out.get('ok')),
           'seconds': out.get('seconds'), 'result': (out.get('result') or '')[:200]}
    with _STATE_LOCK:
        jobs, deleted = _load_doc()
        if job_id in deleted:
            return
        entry = dict(jobs.get(job_id) or {})
        history = entry.get('runs')
        history = list(history) if isinstance(history, list) else []
        history.insert(0, run)
        del history[RUN_HISTORY_KEEP:]
        entry.update({'lastRunAt': at, 'lastOk': run['ok'], 'lastResult': out.get('result'),
                      'lastTrigger': trigger, 'runs': history})
        jobs[job_id] = entry
        _write_doc(jobs, deleted)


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
def _on_date(text):
    """'YYYY-MM-DD' → date；缺省或写错给 None（= 不设这一端）。"""
    try:
        return datetime.date.fromisoformat(str(text or ''))
    except ValueError:
        return None


def _register(job_id, name, tag, purpose, run, time_default, weekdays=ALL_DAYS,
              done=None, retry_in=None, max_retries=0, run_on_start=False,
              editable=True, detail=None, done_local=False, every_seconds=None, ai=False,
              hidden=False, retires_on=None, late_minutes=None):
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
    every_seconds                             巡检类任务：不走每日点分，排班线程每轮跑一次
                                              后睡 N 秒（开关/删除/停机即时生效）
    ai                                        这一班要模型/语音合成参与：App 任务卡上打「AI」角标
    hidden                                    不在定时任务清单里展示（内部巡检类任务用：
                                              显式 hidden=True 才隐藏）
    retires_on                                'YYYY-MM-DD'：最后一天；那天这一班跑完排班自毁，
                                              过了这天还没跑也不再跑，直接摘掉（App 里可恢复）
    late_minutes                              错过计划时刻后只在这个窗口内补跑；定点播报类配它，
                                              免得上午十点才把「早上好」推出去
    """
    JOBS[job_id] = {
        'id': job_id, 'name': name, 'tag': tag, 'purpose': purpose,
        'run': run, 'done': done, 'detail': detail, 'doneLocal': bool(done_local),
        'timeDefault': time_default, 'weekdays': tuple(weekdays),
        'retryIn': retry_in, 'maxRetries': max_retries,
        'everySeconds': every_seconds, 'ai': bool(ai),
        'runOnStart': run_on_start, 'editable': editable, 'hidden': bool(hidden),
        'retiresOn': _on_date(retires_on),
        'lateMinutes': None if late_minutes is None else max(0, int(late_minutes)),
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


def _run_tunnel_check(logger):
    """隧道巡检：探测两条通道；不通就由 frp88 选节点，这里负责重启 frpc 并复验。
    与无线设备保活同班执行，每 1.5 小时一次（2026-12-14 用户定）。"""
    result = frp88.tunnel_healthcheck()
    note = str(result.get('detail') or '')
    if not result.get('needRestart'):
        return {'ok': bool(result.get('ok')), 'result': note or '隧道巡检完成',
                'retryIn': None if result.get('ok') else 1800}
    action = result.get('action')
    restart_ok, restart_note = _restart_managed('tunnel')
    note = f'{note}；{restart_note}'.strip('；')
    if restart_ok:
        time.sleep(3)  # 等 frpc 完成登录与代理注册，再复验公网通道
        live = frp88.probe_tunnels()
        healed = bool(live) and all(v == '运行中' for v in live.values())
        note = f'{note}；切换后探测：{"通畅" if healed else "仍不通"}'
        return {'ok': healed, 'result': note[:240],
                'retryIn': None if healed else 1800}
    return {'ok': False, 'result': f'{note}（action={action}）'[:240], 'retryIn': 1800}


def _run_keepalive_tunnel(logger):
    """连接保活与隧道巡检同班：两条都是 1.5 小时一轮的运维巡检，并成一条任务。

    2026-12-14 用户定：隧道不能只在凌晨查，跟无线设备保活一起每 1.5 小时看一次。
    设备与隧道互相独立，一边失败不拦另一边；真的失败才整班标红，结果两段拼接展示。
    保活已把"手机离线"判成正常（见 _run_android_keepalive），这里只看它给的成功位。
    """
    keep = _run_android_keepalive(logger)
    tunnel = _run_tunnel_check(logger)
    parts = [str(keep.get('result') or ''), str(tunnel.get('result') or '')]
    return {'ok': bool(keep.get('ok')) and bool(tunnel.get('ok')),
            'result': ' · '.join(p for p in parts if p)[:240]}



    ok = sentiment_job.snapshot_once(logger)
    return {'ok': bool(ok), 'result': '样本已入库' if ok else '抓取失败（见守护日志）'}


def _run_etf(logger):
    ok = etf_job.snapshot_once(logger)
    return {'ok': bool(ok), 'result': '份额快照已入库' if ok else '抓取失败（见守护日志）'}


def _run_cleanup(logger):
    removed = cleanup.cleanup_tmp_once() or {}
    return {'ok': True,
            'result': f"删除 {removed.get('removed', 0)} 项超期临时文件"
                      if removed.get('removed') else '无超期临时文件'}


def _busy_jobs(exclude=()):
    """正在跑的任务 id（排除指定 id）：换新与推送都靠它避让，别半路腰斩别人的一班。

    android_keepalive 是几秒级的隐藏保活（只探端口、备份 adb 密钥），既不写记忆文件也不
    占对话，不该因为它刚好在跑就把换新/推送推迟一整轮。
    """
    skip = {'android_keepalive', *exclude}
    return [jid for jid, job in JOBS.items()
            if jid not in skip and job.get('lock') is not None and job['lock'].locked()]


# 换新撞上"别的任务在跑"或"有会话在跑"时不阻塞等待：本步返回未交差，夜间链自己会按
# retry_in=900 / max_retries=2 稍后补跑这一步（约半小时窗口）。
# 会话连着三轮都挂着就强换——挂着的多半已经僵住，serve 一直吃旧内存更糟；
# 别的定时任务在跑则绝不强换，宁可明晚再说。
STACK_RESTART_MAX_TRIES = 3


def _restart_tries():
    """今晚已经因为"有会话在跑"延后过几轮（按天作废）。"""
    steps = _job_state('nightly').get('steps')
    if not isinstance(steps, dict) or steps.get('day') != _nightly_day():
        return 0
    try:
        return max(0, int(steps.get('restartTries') or 0))
    except (TypeError, ValueError):
        return 0


def _bump_restart_tries():
    _update_state('nightly', {'steps': {'day': _nightly_day(), 'done': sorted(_nightly_done()),
                                        'restartTries': _restart_tries() + 1}})


def _run_stack_restart(logger, include_guard=True, max_tries=STACK_RESTART_MAX_TRIES):
    """凌晨进程换新：serve 换新之后，依次换掉"改完不重启就一直在跑旧代码"的常驻进程。

    `include_guard=False` 只换 serve/bridge，守护自己留给夜间链的最后一步：
    launchd 换新会在几秒后杀掉本进程，放在链中间会把后面的巡检/巩固/推送一起腰斩。

    撞上别的任务或正在对话时不阻塞、不强换，返回未交差让夜间链稍后补跑这一步：
    阻塞 sleep 会把整条夜间链（巡检/巩固/推送）一起拖后。
    """
    busy = _busy_jobs(exclude=('nightly',))
    if busy:
        logger.info('进程换新延后：另有任务在跑（%s），交给夜间链稍后重试', '/'.join(busy[:3]))
        return {'ok': False, 'result': f"另有任务在跑（{'/'.join(busy[:3])}），稍后重试"}
    notes, ok = [], True

    # serve：先避让活跃会话；被跳过就记一轮，够 max_tries 轮后照换
    tries = _restart_tries()
    r = opencode_bridge.restart_serve(skip_if_busy=tries < max_tries - 1)
    if r.get('skipped'):
        _bump_restart_tries()
        logger.info('进程换新延后：有会话在跑（今晚第 %d 轮），交给夜间链稍后重试', tries + 1)
        return {'ok': False, 'result': f'有会话在跑，serve 稍后重试（今晚第 {tries + 1} 轮）'}
    ok = ok and bool(r.get('ok'))
    notes.append(str(r.get('result') or 'serve 换新失败'))

    for name in config.STACK_RESTART_TARGETS:
        if name == 'guard':
            if include_guard:
                step_ok, note = _guard_restart_deferred(logger)
                ok = ok and step_ok
                notes.append(note)
            continue
        step_ok, note = _restart_managed(name)
        ok = ok and step_ok
        notes.append(note)
    return {'ok': ok, 'result': ' · '.join(n for n in notes if n)[:240]}


def _restart_managed(name, wait_sec=20):
    """停→起一个受管服务，并等它真的活过来（running + healthy）才算换新成功。

    这里不复用控制面的 HTTP 接口：同一进程内直接走 proc，少一次自打网络，
    也不会被 /api/v1/services 的 409（自动拉起开启时禁止 stop）挡住。
    """
    try:
        proc.stop_proc(name)
        time.sleep(1)
        proc.spawn(name)
    except Exception as exc:  # noqa: BLE001 — 单个服务换不起来不能把整班任务炸掉
        return False, f'{name} 换新异常: {str(exc)[:80]}'
    deadline = time.time() + wait_sec
    state = {}
    while time.time() < deadline:
        state = (snapshot.snapshot().get('services') or {}).get(name) or {}
        if state.get('running') and state.get('healthy'):
            return True, f"{name} pid={state.get('pid')}"
        time.sleep(1)
    state = (snapshot.snapshot().get('services') or {}).get(name) or {}
    return False, f"{name} 未就绪（running={state.get('running')}）"


def _guard_restart_deferred(logger):
    """守护自己交给 launchd 换新：先编译自检，再把 kickstart 丢进脱离的子 shell 延时执行。

    三处保守：
    - 编译自检不过就不换——凌晨把跑得好的旧进程换成起不来的新代码，比不换糟糕得多；
    - 别的定时任务还在跑（记忆精炼可能正开着会话）就不换，改天再说，不做半路腰斩；
    - kickstart 延时几秒，让这一班的运行记录先落盘，守护被杀时不留半截状态。
    """
    try:
        check = subprocess.run(
            [config.PYTHON_BIN, '-m', 'compileall', '-q', str(config.PROJECT_ROOT / 'guard')],
            cwd=str(config.PROJECT_ROOT), capture_output=True, text=True, timeout=120)
    except Exception as exc:  # noqa: BLE001
        return False, f'守护自检没跑成: {str(exc)[:80]}'
    if check.returncode != 0:
        return False, f"守护代码编译不过，不换新: {(check.stderr or check.stdout or '').strip()[:80]}"
    busy = _busy_jobs(exclude=('nightly',))
    if busy:
        return False, f"另有任务在跑（{'/'.join(busy[:3])}），守护本轮不换新"
    delay = max(1, int(config.STACK_RESTART_SELF_DELAY_SEC))
    try:
        ok, message = host.restart_daemon(delay)
    except Exception as exc:  # noqa: BLE001
        return False, f'守护换新没能排上: {str(exc)[:80]}'
    if not ok:
        return False, message
    return True, message


def _run_opencode_distill(logger):
    """提炼班次：先把容量腾出来再提炼——容量闸满了，新记忆会被 MEMORY_FULL 直接拒掉。

    腾容量只做可逆的一步（退役候选转 archive），合并与删除仍由人决定。
    """
    try:
        room = dream.make_room(logger)
        logger.info(f"提炼前腾容量：{room.get('result')}")
    except Exception as exc:  # noqa: BLE001 — 腾不动不拦提炼，让它自己撞闸并如实报错
        logger.warning(f'提炼前腾容量失败：{str(exc)[:160]}')
    return opencode_distill.run_once(logger)


def _run_memory_dream(logger):
    """夜间巩固：审计 → 合并/关联/归档 → 每 7 天反思，产物只写日志（不再落报告文件）。

    提炼班次刚写完的记忆文件正在被它读，所以先看有没有别的任务在跑：
    有就让路（10 分钟后再来），别在半路改它刚落的文件。
    """
    busy = _busy_jobs(exclude=('nightly',))
    if busy:
        return {'ok': False, 'retryIn': 600,
                'result': f"另有任务在跑（{'/'.join(busy[:3])}），本轮巩固顺延"}
    return dream.run_once(logger)


def _run_git_daily(logger):
    """每日推送：记忆精炼还在跑就不推（会把写了一半的记忆文件提进去）。"""
    busy = _busy_jobs(exclude=('nightly',))
    if busy:
        return {'ok': False, 'retryIn': 900,
                'result': f"另有任务在跑（{'/'.join(busy[:3])}），本轮不推送"}
    return git_daily.run_once(logger)


NIGHTLY_STEPS = (
    ('cleanup', '临时目录清理', _run_cleanup),
    ('serve_restart', '进程换新', lambda logger: _run_stack_restart(logger, include_guard=False)),
    ('frp88_checkin', '隧道签到', _run_frp88_checkin),
    ('memory_dream', '记忆巩固', _run_memory_dream),
    ('git_daily', '代码推送', _run_git_daily),
)


def _nightly_day():
    return datetime.date.today().isoformat()


def _nightly_done():
    """夜间链今天已经交差的步骤；只认今天的记录，昨天的一律不算。"""
    steps = _job_state('nightly').get('steps')
    if not isinstance(steps, dict) or steps.get('day') != _nightly_day():
        return set()
    done = steps.get('done')
    return set(done) if isinstance(done, list) else set()


def _nightly_mark(step_id):
    """记一步交差：失败重试只补没交差的步骤，不把已经换新/推送过的再跑一遍。"""
    done = _nightly_done()
    done.add(step_id)
    _update_state('nightly', {'steps': {'day': _nightly_day(), 'done': sorted(done)}})


def _run_guard_restart(logger):
    """夜间链的最后一步：交给 launchd 换新守护自己（先编译自检，有别的任务在跑就跳过）。"""
    ok, note = _guard_restart_deferred(logger)
    return {'ok': ok, 'result': note}


def _run_nightly(logger):
    """04:00 一条夜间链：清理 → 换新 → 隧道签到 → 记忆巩固 → 代码推送 →（全成后）守护换新。

    隧道巡检不在这条链里：2026-12-14 起与连接保活同班，每 1.5 小时一次。

    合并前是六班独立任务，共用"谁也不许腰斩别人"的互斥。合并后守三条：
    - 任何一步失败只记在这步，后面的步骤照跑（换新失败不该让当晚不推送）；
    - 重试只补没交差的步骤（步骤进度落状态文件，隔天自动作废）；
    - 守护自己换新放最后且要求前六步全过——它在几秒后杀掉本进程，放中间会腰斩整条链。
    """
    done = _nightly_done()
    parts, ok = [], True
    for step_id, label, fn in NIGHTLY_STEPS:
        if step_id in done:
            parts.append(f'{label}已交差')
            continue
        out = _normalize(f'nightly:{step_id}', fn)
        if out['ok']:
            _nightly_mark(step_id)
            parts.append(f"{label}：{out['result']}" if out.get('result') else f'{label}完成')
        else:
            ok = False
            parts.append(f"{label}失败：{out.get('result') or '见守护日志'}")
    if ok and 'guard_restart' not in done:
        out = _normalize('nightly:guard_restart', _run_guard_restart)
        if out['ok']:
            _nightly_mark('guard_restart')
            parts.append(f"守护换新：{out.get('result') or '已排上'}")
        else:
            ok = False
            parts.append(f"守护换新失败：{out.get('result') or '见守护日志'}")
    elif not ok and 'guard_restart' not in done:
        parts.append('守护换新：前序步骤未全成，本轮不换')
    return {'ok': ok, 'result': ' · '.join(parts)[:240], 'retryIn': None if ok else 900}


_register('sentiment', '板块情绪面样本', '行情',
          '抓全市场板块情绪面样本，供低吸决策使用。',
          lambda logger: _normalize('sentiment', _run_sentiment), config.SENTIMENT_TIME,
          weekdays=WORKDAYS, retry_in=900, max_retries=2, run_on_start=True)
_register('etf', 'ETF份额快照', '行情',
          '抓宽基 ETF 份额快照，供净申购估算使用。',
          lambda logger: _normalize('etf', _run_etf), config.ETF_TIME,
          weekdays=WORKDAYS, retry_in=900, max_retries=2, run_on_start=True)
_register('nightly', '夜间固定链', '运维',
          '依次清理临时文件、换新进程、签到、巩固记忆并推送代码；'
          '任何一步失败都不拦后面的步骤。',
          lambda logger: _normalize('nightly', _run_nightly), config.NIGHTLY_TIME,
          retry_in=900, max_retries=2)
_register('opencode_distill', '记忆精炼', '记忆',
          '把 OpenCode 会话提炼成长期记忆，核对后删除已提炼的会话。',
          lambda logger: _normalize('opencode_distill', _run_opencode_distill),
          config.OPENCODE_DISTILL_TIME, retry_in=600, max_retries=4, ai=True)
def _adb_key_vault(logger):
    """adb 身份密钥托管：本机密钥完好就同步备份到守护状态目录；
    密钥文件丢失或被清空时从备份恢复并重启 adb server（手机存的公钥没变，免重新配对）。
    只兜得住"文件没了"；文件在但内容悄悄损坏（本次故障的形态）检测不了，恢复不了。"""
    import shutil
    android = os.path.expanduser('~/.android')
    vault = str(config.STATE_DIR / 'adb-keys')
    modes = {'adbkey': 0o600, 'adbkey.pub': 0o644}
    healthy = all(os.path.getsize(os.path.join(android, n)) > 0
                  for n in modes if os.path.exists(os.path.join(android, n))) and \
        all(os.path.exists(os.path.join(android, n)) for n in modes)
    if healthy:
        os.makedirs(vault, exist_ok=True)
        for n in modes:
            src, dst = os.path.join(android, n), os.path.join(vault, n)
            # 只在密钥"改动过"时备份：mtime 或大小任一不同才拷贝，平时两条 stat 就返回
            if not os.path.exists(dst) or (
                    (os.stat(src).st_mtime_ns, os.stat(src).st_size) !=
                    (os.stat(dst).st_mtime_ns, os.stat(dst).st_size)):
                shutil.copyfile(src, dst)
                os.utime(dst, (os.stat(src).st_atime, os.stat(src).st_mtime))
                os.chmod(dst, modes[n])
        return None
    restored = []
    for n in modes:
        live, saved = os.path.join(android, n), os.path.join(vault, n)
        if (not os.path.exists(live) or os.path.getsize(live) == 0) and os.path.exists(saved):
            os.makedirs(android, exist_ok=True)
            shutil.copyfile(saved, live)
            os.chmod(live, modes[n])
            restored.append(n)
    if restored:
        tools = _lazy_tools()
        tools.run(config.ADB_BIN, ['kill-server'], os.getcwd(), {}, 10000)
        tools.run(config.ADB_BIN, ['start-server'], os.getcwd(), {}, 15000)
        logger.info('adb 密钥丢失，已从守护备份恢复并重连服务：%s' % ','.join(restored))
        return '密钥已从备份恢复'
    return 'adb 密钥缺失且无备份，需要重新配对'


def _lazy_tools():
    from . import tools
    return tools


KEEPALIVE_BACKOFF_BASE = 900       # 失败后第一次冷却 15 分钟
KEEPALIVE_BACKOFF_MAX = 7200       # 连续失败翻倍到 2 小时封顶
KEEPALIVE_SCAN_INTERVAL = 1800     # 同一台设备的全端口扫描 30 分钟内最多一次
_KEEPALIVE = {}                    # ip → {failStreak, nextRetryAt, lastScanAt}（进程内，重启即清）
_KEEPALIVE_LOCK = threading.Lock()


def _keepalive_state(ip):
    with _KEEPALIVE_LOCK:
        return dict(_KEEPALIVE.get(ip) or {})


def _keepalive_note(ip, **fields):
    with _KEEPALIVE_LOCK:
        rec = _KEEPALIVE.setdefault(ip, {})
        rec.update(fields)
        return dict(rec)


def _keepalive_backoff_seconds(streak):
    """连续失败第 N 次的冷却时长：15 分钟起、逐次翻倍、封顶 2 小时。"""
    return min(KEEPALIVE_BACKOFF_BASE * (2 ** max(0, streak - 1)), KEEPALIVE_BACKOFF_MAX)


def keepalive_gate():
    """自动信号闸门（mDNS 上线事件、设备 App 主动信号）要不要真的跑一轮保活。

    只读本地 adb 列表与内存冷却表，毫秒级，不跑任务本体、也不写运行记录——
    这是把"设备离线时每两分钟一条失败"压掉的闸门（2026-11-13 用户要求重新调整）。
    判定口径必须与任务本体一致：**列表里有传输还要做端口探活**。只看 adb 列表时，
    无线调试重新打开换了端口，旧传输还挂着 device，闸门就一直回"设备都在线"，
    上线信号被吞、设备永远等下一次定时巡检才回来（2026-11-13 平板实录）。
    返回 (是否需要跑, 不跑的原因)。用户手动点「立即运行」不走这道闸。"""
    try:
        tools = _lazy_tools()
        # 探活句柄来自自动重连客户端（与 _run_android_keepalive 同一个）；拿不到就退回"要跑"
        client = tools._wireless_autoconnect()
        probe = getattr(client, 'port_probe', None)
        alive_fn = getattr(client, 'transport_alive', None)
        listing = tools.run(config.ADB_BIN, ['devices'], os.getcwd(), {}, 8000)
        transports = tools._parse_adb_transports(listing['stdout']) if listing['ok'] else []
    except Exception:  # noqa: BLE001 — 读不到设备列表就按"需要跑"处理，宁可多跑一次
        return True, ''
    now = time.time()
    offline, cooling = [], []
    for label, _serial, ip in config.ANDROID_KEEPALIVE_DEVICES:
        if _wireless_online(transports, _serial, ip, probe, alive_fn):
            continue
        retry_at = _keepalive_state(ip).get('nextRetryAt', 0)
        if retry_at > now:
            cooling.append(f'{label}（{max(1, round((retry_at - now) / 60))} 分钟后再试）')
        else:
            offline.append(label)
    if offline:
        return True, ''
    if cooling:
        return False, '离线冷却中：' + '、'.join(cooling)
    return False, '设备都在线'


def _wireless_transport(transports, serial, ip):
    """该目标在 adb 列表里的传输名（无线是 ip:port，USB 含序列号）；不在列表返回 None。"""
    for t in transports:
        head = t.split(':')[0]
        if head == ip or serial in t:
            return t
    return None


def _transport_alive(transport, probe, alive_fn=None):
    """对无线传输做一次存活判定；USB 传输、探不了时按在线处理。

    只看 adb 列表不够（2026-11-13 实录）：平板换端口后旧传输还挂着 device，
    巡检一直报"全部在线"，直到下一次断网才暴露。探活把这种假在线当场识别出来。

    但探活不能只看 TCP（2026-12-03 实录）：扫描兜底期新开 TCP 大量超时，同时 adb 会话
    全通。alive_fn（客户端的三态判定，含会话复核）给了就优先用它，只有拒绝/会话确认
    不通才算掉线；没给退回旧的二态探活。"""
    host, _, port = (transport or '').partition(':')
    if not host or not port.isdigit():
        return True
    if alive_fn is not None:
        try:
            return bool(alive_fn(transport))
        except OSError:
            return True      # 句柄耗尽等探测异常不作为掉线结论，宁可漏报不误报
    if not probe:
        return True
    try:
        return bool(probe(host, int(port)))
    except OSError:
        return True      # 句柄耗尽等探测异常不作为掉线结论，宁可漏报不误报


def _wireless_online(transports, serial, ip, probe=None, alive_fn=None):
    """一台目标是否真的在线：adb 列表里有它，且（给了探活时）传输真的还活着。"""
    transport = _wireless_transport(transports, serial, ip)
    return bool(transport) and _transport_alive(transport, probe, alive_fn)


def _run_android_keepalive(logger):
    # 延迟导入：tools 模块体量大且依赖 http 栈，调度登记阶段不需要
    tools = _lazy_tools()
    key_note = _adb_key_vault(logger)
    client = tools._wireless_autoconnect()
    probe = getattr(client, 'port_probe', None)
    alive_fn = getattr(client, 'transport_alive', None)
    listing = tools.run(config.ADB_BIN, ['devices'], os.getcwd(), {}, 15000)
    transports = tools._parse_adb_transports(listing['stdout']) if listing['ok'] else []
    missing = []
    stale = []
    for label, serial, ip in config.ANDROID_KEEPALIVE_DEVICES:
        transport = _wireless_transport(transports, serial, ip)
        if not transport:
            missing.append((label, serial, ip))
        elif not _transport_alive(transport, probe, alive_fn):
            stale.append(transport)   # 列表里有、端口已死：假在线，退掉重连
            missing.append((label, serial, ip))
    if not missing:
        for _label, _serial, ip in config.ANDROID_KEEPALIVE_DEVICES:
            _keepalive_note(ip, failStreak=0, nextRetryAt=0)
        return {'ok': True,
                'result': f'{len(config.ANDROID_KEEPALIVE_DEVICES)} 台全部在线'
                          + (f'（{key_note}）' if key_note else '')}
    if stale:
        logger.info('无线端口已不通（adb 仍显示在线），先退掉旧连接：%s' % '、'.join(stale))
        for transport in stale:
            tools.run(config.ADB_BIN, ['disconnect', transport], os.getcwd(), {}, 10000)
    logger.info('无线设备掉线待重连：%s' % '、'.join(m[0] for m in missing))

    def snapshot():
        listing = tools.run(config.ADB_BIN, ['devices'], os.getcwd(), {}, 15000)
        return tools._parse_adb_transports(listing['stdout']) if listing['ok'] else []

    def still_missing():
        transports = snapshot()
        return [(label, serial, ip) for label, serial, ip in missing
                if not _wireless_online(transports, serial, ip, probe, alive_fn)]

    result = client.autoconnect(force=False)
    for item in result.get('results') or []:
        mismatch = item.get('mdnsMismatch')
        if mismatch:
            logger.warning('端口已按实际值同步：%s' % mismatch.get('note'))
    # mDNS 广告没了的设备（平板实录）按配置 IP 直连：先端口池，再限时扫描
    now = time.time()
    scan_allowed = {}
    for _label, _serial, ip in missing:
        scan_allowed[ip] = (now - _keepalive_state(ip).get('lastScanAt', 0)) >= KEEPALIVE_SCAN_INTERVAL
    pending = still_missing()
    direct = {}
    for label, serial, ip in pending:
        if ip:
            logger.info('mDNS 无广告，按 IP 直连 %s：%s' % (label, ip))
            direct[ip] = client.connect_host(ip, allow_scan=False) or {}
    pending = still_missing()
    # 端口开着、adb 连不上 = 设备在线但拒了本机证书（2026-11-26 平板实录：报"仍离线"误导，
    # 实际是平板把本机 key 从授权表里清掉了）。这类只能在那台设备上重新配对，扫描救不了，
    # 也不该再把"设备不在网"当结论写进任务结果。
    pairing = {ip for ip, r in direct.items() if r.get('needsPairing')}
    cooling = [m for m in pending if m[2] in pairing]
    if cooling:
        logger.warning('端口可达但 adb 拒绝本机证书（需在设备上重新配对）：%s'
                       % '、'.join(m[0] for m in cooling))
    skipped = [m for m in pending if m[2] and m[2] not in pairing
               and not scan_allowed.get(m[2], True)]
    if skipped:
        logger.info('扫描冷却中（%d 分钟内已扫过），本轮只走端口池：%s'
                    % (KEEPALIVE_SCAN_INTERVAL // 60, '、'.join(m[0] for m in skipped)))
    pending = [m for m in pending if m[2] and scan_allowed.get(m[2], True)
               and m[2] not in pairing]
    if pending:
        logger.info('端口池未命中，升级扫描兜底：%s' % '、'.join(m[0] for m in pending))
        for label, serial, ip in pending:
            if ip:
                client.connect_host(ip, allow_scan=True)
                _keepalive_note(ip, lastScanAt=time.time())
    still = still_missing()
    if not still:
        for _label, _serial, ip in missing:
            _keepalive_note(ip, failStreak=0, nextRetryAt=0)
        logger.info('无线设备掉线后已自动重连：%s' % '、'.join(m[0] for m in missing))
        return {'ok': True, 'result': f"掉线已重连（{'、'.join(m[0] for m in missing)}）"}
    if result.get('needsPairing') and not pairing:
        return {'ok': False,
                'result': '设备未配对/未授权，需要在那台设备上重新配对'
                          '（无线调试 → 使用配对码配对设备）'}
    # 失败退避：连续失败逐次翻倍冷却，自动信号在冷却期内不再触发（闸门看 nextRetryAt）
    detail_parts = []
    for label, _serial, ip in still:
        streak = int(_keepalive_state(ip).get('failStreak', 0)) + 1
        wait = _keepalive_backoff_seconds(streak)
        _keepalive_note(ip, failStreak=streak, nextRetryAt=time.time() + wait)
        if ip in pairing:
            detail_parts.append(f'{label} 需要重新配对（端口可达但 adb 拒绝本机证书；'
                                f'已连续 {streak} 次，{wait // 60} 分钟后再试）')
        else:
            detail_parts.append(f'{label} 离线（已连续 {streak} 次，{wait // 60} 分钟后再试）')
    # 2026-12-15 用户定：手机离线是正常情况（关机、带出门），重连已经尽力，不算任务失败；
    # 只有证书被拒这种必须在设备上人工处理的情况才标红。
    failed = any(ip in pairing for _label, _serial, ip in still)
    return {'ok': not failed, 'result': '；'.join(detail_parts)}


_register('android_keepalive', '连接保活', '运维',
          '检查平板和手机是否在线，掉线自动重连（证书被拒时提示重新配对）；'
          '同一班顺带探测隧道，节点失联就自动换到可用节点并重启 frpc。',
          lambda logger: _normalize('android_keepalive', _run_keepalive_tunnel),
          '00:05', every_seconds=config.ANDROID_KEEPALIVE_INTERVAL,
          max_retries=0)   # 2026-11-19 用户定：它是挂在定时任务里的运维脚本，回定时任务页展示
_register('morning_audio', '时政早听', '学习',
          '用本机扬声器播放「时政早听」音频（2026-12-07 起不再推小爱音箱）。'
          '只播到 12 月 12 日，那一班播完排班自毁。',
          lambda logger: _normalize('morning_audio', morning_audio.play_once),
          config.MORNING_AUDIO_TIME, max_retries=0,
          retires_on=config.MORNING_AUDIO_RETIRES_ON, late_minutes=30)
_register('bai_baseline', 'b.ai 余额快照', '额度',
          '记录 b.ai 余额基线，用来算 App 上的今日消耗。',
          lambda logger: _normalize('bai_baseline', bai_quota.snapshot), config.BAI_BASELINE_TIME,
          done=bai_quota.anchored_today, done_local=True,
          retry_in=600, max_retries=6, run_on_start=True)
# 漫剧追更不做后台定时（2026-12-06 用户定）：进页面/刷新时当场查一次就够，
# 上游是社区逆向接口，没必要在后台每 3 小时空打一遍。


# ---------------------------------------------------------------- 读：开关 / 点分 / 排班
def parse_time(text, fallback='03:00'):
    """'HH:MM' → (hour, minute)；非法值回退到 fallback（默认 03:00）。"""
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
    """开关真相：持久状态优先，没设过用任务默认值。"""
    entry = _job_state(job_id)
    if isinstance(entry.get('enabled'), bool):
        return entry['enabled']
    return _default_enabled(job_id)


def _default_enabled(job_id):
    return True


def is_removed(job_id):
    """删除标记：任务清单是代码登记的，删不掉定义本体，删的是"这台守护还认这条排班"。

    删掉之后：不再排班、不再启动补跑、手动运行和改配置一律拒绝；排班表里也不留它的行
    （只在状态文件的 deleted 清单里记一个 id，那是"删除"这件事本身的唯一凭据）。
    恢复只是把 id 从 deleted 摘掉：被删除时清掉的个性化（时刻/开关）不回滚，回到代码默认值。
    """
    return job_id in deleted_ids()


def is_scheduled(job_id):
    """是否参与排班：没被删除、开关开着、且还没过结束日。"""
    return is_enabled(job_id) and not is_removed(job_id) and in_window(job_id)


def in_window(job_id, day=None):
    """今天是否还没过 retires_on（含当天）；没设结束日的不限制。"""
    end = (JOBS.get(job_id) or {}).get('retiresOn')
    return not end or (day or datetime.date.today()) <= end


def schedule_time(job_id):
    """当前生效的触发时刻 'HH:MM'（持久值优先）。"""
    j = JOBS[job_id]
    entry = _job_state(job_id)
    return '%02d:%02d' % parse_time(entry.get('time') or j['timeDefault'], j['timeDefault'])


def schedule_label(job_id):
    j = JOBS[job_id]
    if j.get('everySeconds'):
        sec = int(j['everySeconds'])
        if sec % 1800 == 0:      # 整小时/半点按小数小时读：1 小时、1.5 小时、6 小时
            return f'每 {sec / 3600:g} 小时巡检'
        return f'每 {sec // 60} 分钟巡检'
    days = set(j['weekdays'])
    if days == set(ALL_DAYS):
        head = '每天'
    elif days == set(WORKDAYS):
        head = '工作日'
    else:
        head = '周' + '、周'.join(WEEKDAY_NAMES[d] for d in sorted(days))
    label = f'{head} {schedule_time(job_id)}'
    if j.get('startsOn'):
        label += f'（{j["startsOn"].month}月{j["startsOn"].day}日起）'
    if j.get('retiresOn'):
        label += f'（{j["retiresOn"].month}月{j["retiresOn"].day}日播完自毁）'
    return label


def next_run_at(job_id, now=None):
    """下一个计划时刻（本地）；任务停用、已删除或已过结束日返回 None。只看计划，不看"今天是否已经跑过"。"""
    j = JOBS.get(job_id)
    if not j or not is_scheduled(job_id):
        return None
    if j.get('everySeconds'):
        last = _job_state(job_id).get('lastRunAt')
        base = (now or datetime.datetime.now()) if not isinstance(last, (int, float)) \
            else datetime.datetime.fromtimestamp(last / 1000) + datetime.timedelta(seconds=j['everySeconds'])
        return max(base, now or datetime.datetime.now())
    now = now or datetime.datetime.now()
    hour, minute = parse_time(schedule_time(job_id), j['timeDefault'])
    days = set(j['weekdays'])
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    end = j.get('retiresOn')
    for _ in range(8):   # 8 天内必命中允许的工作日
        if end and candidate.date() > end:
            return None   # 过了结束日不再排下一班
        if candidate.weekday() in days and candidate > now:
            return candidate
        candidate = (candidate + datetime.timedelta(days=1)).replace(hour=hour, minute=minute)
    return None


def seconds_to_next(job_id, now=None):
    nxt = next_run_at(job_id, now)
    if nxt is None:
        return None
    return max(0.0, (nxt - (now or datetime.datetime.now())).total_seconds())


def _due_today(job_id, now=None):
    """今天的计划时刻已到（且今天排班）；跑没跑过不归这里管，由 is_done_today 判定。
    没有专用 done 判定的任务（清理、抓取）也要能补跑，所以这里不再要求配了 done。

    late_minutes：只许迟到这么多分钟内补跑。定点播报（早听）没赶上就作废——
    上午十点把「早上好」推给音箱没有意义；不配这个值就沿用"当天补跑"的老口径。
    """
    j = JOBS.get(job_id)
    if not j or not is_scheduled(job_id):
        return False
    now = now or datetime.datetime.now()
    if now.weekday() not in set(j['weekdays']):
        return False
    hour, minute = parse_time(schedule_time(job_id), j['timeDefault'])
    if (now.hour, now.minute) < (hour, minute):
        return False
    late = j.get('lateMinutes')
    if late is not None:
        return (now - now.replace(hour=hour, minute=minute, second=0, microsecond=0)) \
            <= datetime.timedelta(minutes=int(late))
    return True


def is_done_today(job_id):
    """当天这一班是否已交差。有专用判定（签到类读站点/本地状态）就用它；
    没有的任务按"今天跑过一次"算，否则 `_due_today` 会让它一整天反复重跑。"""
    j = JOBS.get(job_id)
    if not j:
        return False
    if j['done']:
        try:
            return bool(j['done']())
        except Exception:  # noqa: BLE001 — 判定失败按未完成，交给正常排班再跑一次
            return False
    last = _job_state(job_id).get('lastRunAt')
    if not isinstance(last, (int, float)):
        return False
    return datetime.datetime.fromtimestamp(last / 1000).date() == datetime.date.today()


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
        'ai': bool(j.get('ai')),
        'enabled': enabled,
        'time': schedule_time(job_id),
        'defaultTime': '%02d:%02d' % parse_time(j['timeDefault'], j['timeDefault']),
        'weekdays': list(j['weekdays']),
        'scheduleLabel': schedule_label(job_id),
        # 巡检类任务的周期（秒）；每日点分任务为 null，让客户端分得清「每天几点」和「每 N 小时」
        'everySeconds': int(j['everySeconds']) if j.get('everySeconds') else None,
        'nextRunAt': int(nxt.timestamp() * 1000) if nxt else None,
        'lastRunAt': entry.get('lastRunAt'),
        'lastOk': entry.get('lastOk'),
        'lastResult': entry.get('lastResult'),
        'lastTrigger': entry.get('lastTrigger'),
        'runOnStart': bool(j['runOnStart']),
        'timeEditable': bool(j['editable']) and not j.get('everySeconds'),
        # 自毁型排班（只播到某天）：最后一天跑完排班自己摘掉，App 里可恢复
        'retireDate': j['retiresOn'].isoformat() if j.get('retiresOn') else None,
        'removed': is_removed(job_id),
        # 常驻能力型（无线设备保活）不在定时任务清单展示，随行带标记让客户端也能自己过滤
        'hidden': bool(j.get('hidden')),
        'doneToday': is_done_today(job_id) if (j['done'] and j['doneLocal']) else None,
    }
    if j['detail']:
        try:
            out['detail'] = j['detail']()
        except Exception:  # noqa: BLE001 — 附加信息读不到不影响主状态
            out['detail'] = {}
    return out


def tasks():
    """排班表：只给还在排班里的任务，按登记顺序；纯本地读取，不打网络。

    已删除的不在这里出现——清单接口、守护 App 与状态文件三者口径一致（2026-09-27 用户要求
    "排班表要完全同步定时任务"）。要看某条已删除任务或恢复它，走详情/restore 路由按 id 点名。
    hidden 的任务同样不在这里：显式 hidden=True 才隐藏。
    """
    gone = set(deleted_ids())
    return [task(jid) for jid in _ORDER
            if jid not in gone and not JOBS[jid].get('hidden')]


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
    """删除任务：定义在代码里删不掉，删的是这条排班——整行从排班表里拿掉，
    个性化（时刻/开关）与运行记录一并抹掉，只在状态文件的 deleted 清单里留一个 id 作凭据。

    恢复后回到代码默认时刻与默认开关，等于"刚出厂"；删除动作本身是可逆的。
    """
    j = _require(job_id)
    with _STATE_LOCK:
        jobs, deleted = _load_doc()
        jobs.pop(job_id, None)
        if job_id not in deleted:
            deleted.append(job_id)
        _write_doc(jobs, deleted)
    j['startupPending'] = False   # 已删除的任务不再欠守护一次启动补跑
    _wake()
    return task(job_id)


def restore_task(job_id):
    """恢复被删除的任务：把 id 从 deleted 清单摘掉，按代码默认时刻与开关重新排班（个性化不回流）。"""
    j = _require(job_id)
    with _STATE_LOCK:
        jobs, deleted = _load_doc()
        if job_id in deleted:
            deleted.remove(job_id)
        _write_doc(jobs, deleted)   # 没删过也回写一次：顺手把老存根收敛掉，重复调用幂等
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
    """睡到下一个计划时刻，然后交回排班循环判断"这一班跑不跑"；返回 True=该停机了。

    中间绝不再重算"下一次"：到点醒来后再算一遍 next_run_at，`candidate > now` 已不成立，
    班次会被顺延到明天，今天这一班就此凭空消失
    （2026-09-27 隧道签到整日不自动跑、App 显示"未签到"就是这个坑）。
    """
    delay = seconds_to_next(job_id)
    if delay is None or delay <= 0:
        return False
    return _wait(delay)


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


def _retire_if_due(job_id, now=None):
    """结束日到了就摘掉排班（自毁）：这一班跑过了立刻摘；没跑过就等有用窗口关闭再摘。

    摘掉就是 remove_task：任务定义还在代码里，App 里能恢复，状态文件只留一个 deleted id。
    """
    j = JOBS.get(job_id) or {}
    end = j.get('retiresOn')
    if not end or is_removed(job_id):
        return False
    now = now or datetime.datetime.now()
    if now.date() < end:
        return False
    if not is_done_today(job_id):
        hour, minute = parse_time(schedule_time(job_id), j['timeDefault'])
        close = datetime.datetime.combine(end, datetime.time(hour, minute))
        late = j.get('lateMinutes')
        close = (close + datetime.timedelta(minutes=int(late))) if late is not None \
            else close + datetime.timedelta(days=1)   # 没设迟到窗口：当天整日都还能补跑
        if now < close:
            return False
    try:
        remove_task(job_id)
    except Exception:  # noqa: BLE001 — 自毁失败不该打断排班；下一轮还会再试
        return False
    log.get_logger().info(f'定时任务 {job_id} 到 {end} 结束日，已自毁排班')
    return True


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
            if _retire_if_due(job_id):
                if _wait(30):
                    return
                continue
            if not is_scheduled(job_id):
                # 停用、删除、还没到起始日都走这条：线程只待命。状态一变，_wake 立刻把它叫醒。
                if _wait(30):
                    return
                continue
            if j.get('everySeconds'):
                # 巡检类：跑一次、睡 N 秒，循环往复；停用/删除/停机由 _wait 与顶部判定即时接住
                with j['lock']:
                    _run_occurrence(j, 'schedule')
                if _wait(j['everySeconds']):
                    return
                continue
            if j['startupPending']:
                j['startupPending'] = False
                if not is_done_today(job_id):
                    with j['lock']:
                        _run_occurrence(j, 'startup')
                continue
            if is_done_today(job_id):
                if _sleep_to_next(job_id):
                    return
                continue
            # 过了今天的计划时刻但没交差，必须马上补跑；next_run_at() 会把它算到明天，
            # 这是签到反复出现"未签到"的根因：错过一次后整天没有机会再执行。
            if _due_today(job_id):
                with j['lock']:
                    out = _run_occurrence(j, 'schedule')
                # 跑完仍没交差（面板拒绝、重试次数用完）：先歇一分钟再判，
                # 否则 _due_today 会一直成立，循环贴着打上游。
                if not out.get('ok') and not is_done_today(job_id):
                    if _wait(j['retryIn'] or 60):
                        return
                continue
            delay = seconds_to_next(job_id)
            if delay is None:
                if _wait(30):
                    return
                continue
            if delay > 0:
                # 醒来后一律回到循环顶上重判：到点这一班由 _due_today 兜住，不在这里顺延
                if _sleep_to_next(job_id):
                    return
                continue
            with j['lock']:
                _run_occurrence(j, 'schedule')
        except Exception as exc:  # noqa: BLE001 — 单个任务排班出错只影响它自己
            logger.error(f'定时任务循环异常 {job_id}：{exc}')
            if _wait(60):
                return


def _migrate_state():
    """守护启动时把状态文件收敛成新格式：老格式里 `{'removed': true}` 的存根换成 deleted 清单条目；
    代码里已经摘掉的排班（合并成夜间链的旧 id 等）连行一起清掉。

    读侧本来就会归一化（`_load_doc`），这里落一次盘，避免线上一直挂着旧行、
    也让"排班表 = 还在排的任务"这条在文件里就成立。
    """
    with _STATE_LOCK:
        jobs, deleted = _load_doc()
        for job_id in [jid for jid in jobs if jid not in JOBS]:
            jobs.pop(job_id, None)   # 代码没登记的 id 不再留行；回滚重新登记时按默认值重来
        _write_doc(jobs, deleted)


def start():
    """为每个任务起一条排班线程（守护启动调用；任务数就是线程数）。"""
    _migrate_state()
    threads = []
    for job_id in _ORDER:
        t = threading.Thread(target=_job_loop, args=(job_id,), daemon=True,
                             name=f'guard-schedule-{job_id}')
        t.start()
        threads.append(t)
    return threads
