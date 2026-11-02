"""PI 会话自动提炼：到点开一个专用会话，让 Pi 把历史会话提炼成长期记忆并清掉原文。

分工（2026-10-30 落地）：
- 提炼是判断题（这段对话有没有长期价值），只有模型做得了，守护写不了；
- 守护只做机械那部分：到点开一个**专用新会话**、把技能指向它、等它跑完、把成败记成流水；
- 专用会话不能注入用户的工作会话（冷恢复、删除冲突）；处理中不删自己（会掐断回包），
  收工后删不删都行——成败以台账为准。

失败一律保留原会话，等下一班重试：正文不可读、记忆没核对过、删除报错，都不动原文。

成败以台账为准（2026-10-30 定）：专用会话若把自己删了导致回包断流、报错，
只要本班在台账里记了条目，就算提炼成功。
"""
import threading
import time

from . import archive, log, pi_chat

SKILL_NAME = 'pi-session-distill'
TURN_TIMEOUT = 2 * 3600      # 专用会话最长等 2 小时；超了当失败，等下一班重试

PROMPT = f"""你是「PI 会话自动提炼」专用会话。这一班的任务：按技能 {SKILL_NAME} 的流程，
把本机 PI 的历史会话提炼成长期记忆，并清理已提炼的会话原文。

技能正文是准的（自己 read 技能文件），这里只强调最容易做错的地方：
1. 动手前先调一次 guard_memory_search 检索记忆（写入闸门要求）。
2. 处理范围是 GET http://127.0.0.1:8888/api/v1/pi/sessions 列出的全部会话；
   跳过 working=true 的会话（那是你自己或正在进行的对话），处理过程中绝不删除自己——
   那会掐断回包；收工后把自己这条也删掉没关系，成败以台账为准。
3. 记忆写入并 verify 通过、记了台账，才允许删对应会话；任何一步不确定就保留原文，等下一班重试。
4. 收口时回读一次会话清单，报告处理了几条、写了哪些记忆文件、保留了几条及原因。
"""


def _logger():
    return log.get_logger()


def _ledger_hits(since_utc):
    """本班开始之后记进台账的条目数——提炼是否真有产出的唯一实证。读不到台账返回 None。"""
    try:
        entries = archive.ledger_get()['entries']
    except OSError as exc:
        _logger().warning(f'提炼台账读取失败，无法佐证本班产出：{exc}')
        return None
    return sum(1 for e in entries.values() if str(e.get('at', '')) >= since_utc)


def run_once(logger=None):
    """跑一班：开专用会话 → 发提示 → 等它跑完。返回 {ok,result,retryIn}。"""
    logger = logger or _logger()
    try:
        busy = pi_chat.working_sessions()
    except Exception as exc:  # noqa: BLE001 — 状态查不到就当有在跑，宁可跳过不抢会话
        logger.warning(f'PI 会话状态读取失败，本班跳过：{exc}')
        busy = {'unknown': 'unknown'}
    if busy:
        return {'ok': False, 'result': f'pi 有 {len(busy)} 个会话在跑，本班不抢会话',
                'retryIn': 900}

    started = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    result = {'ok': False}
    finished = threading.Event()

    def _worker():
        tail = ''
        try:
            for event, data in pi_chat.prompt('', PROMPT):
                if event == 'session':
                    result['sessionId'] = data.get('sessionId')
                elif event == 'delta':
                    tail = (tail + (data.get('text') or ''))[-400:]
                elif event == 'done':
                    result['ok'] = True
                    result['stopReason'] = data.get('stopReason')
                    result['tail'] = tail
                elif event == 'error':
                    result['error'] = data.get('message') or '模型调用失败'
        except Exception as exc:  # noqa: BLE001 — 线程边界，异常经 result 回传
            result['error'] = str(exc)
        finally:
            finished.set()

    thread = threading.Thread(target=_worker, daemon=True, name='pi-distill-turn')
    thread.start()
    if not finished.wait(timeout=TURN_TIMEOUT):
        return {'ok': False, 'result': '专用会话超时未收尾，等下一班重试', 'retryIn': 1800}

    sid = result.get('sessionId') or ''
    hits = _ledger_hits(started)
    if not result.get('ok'):
        # 专用会话把自己删了会掐断回包，报错不等于没提炼：台账记了本班条目就算成功。
        # 展示上也要说成成功（2026-10-30 用户定："这种情况是允许的，算是任务成功"），
        # 别让"删自己＝报错"在 App 上显示成失败。
        if hits:
            return {'ok': True,
                    'result': f'提炼完成（专用会话删掉了自己、回包中断属正常），台账已记本班 {hits} 条'}
        return {'ok': False, 'result': f'专用会话未完成：{result.get("error") or "未知原因"}',
                'retryIn': 1800}
    summary = (result.get('tail') or '').strip().splitlines()
    tail_line = summary[-1][:120] if summary else ''
    ledger_note = f'，台账记 {hits} 条' if hits else ''
    return {'ok': True,
            'result': f'专用会话 {sid[:8]} 已完成{ledger_note}'
                      + (f'：{tail_line}' if tail_line else '')}
