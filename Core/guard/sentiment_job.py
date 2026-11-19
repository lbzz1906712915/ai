"""板块情绪面样本抓取（排班与开关统一在 schedule.py，本模块只留"跑一次"的动作）。

工作日收盘后跑一次：在守护进程内直调 `guard.services.sentiment.report`
（guba=True, store=True），不起 Python 子进程，也不走 AI、不走 launchd；样本写进
data/sentiment.db（表结构见 `guard/ports/series.py` 的 `SentimentSamples`），只存提炼字段。
触发时刻默认 15:30（A 股收盘后，避免盘中快照被误存为交易日样本），可用 GUARD_SENTIMENT_TIME
改默认、或在守护 App 的定时任务页直接改。

2026-11-15（P3）：旧实现是 `subprocess.run([PYTHON_BIN, sentiment_fetch.py, '--guba',
'--store'])` 再解析 stdout 最后一行；脚本只剩命令行外壳后，这里改为进程内直调，
日志字段不变。
"""
import time

from . import log, util
from .services import sentiment

FETCH_TIMEOUT = 300  # 全量含股吧约 30-60 秒，留 5 分钟余量


def snapshot_once(logger=None):
    """跑一次抓取入库，返回 ok 标志；结果字段落日志。"""
    logger = logger or log.get_logger()
    started = time.strftime('%Y-%m-%dT%H:%M:%S+08:00')
    try:
        payload = util.call_with_timeout('情绪面抓取', sentiment.report,
                                         guba=True, store=True, seconds=FETCH_TIMEOUT)
    except util.CallTimeout:
        logger.error(f'情绪面抓取超时（>{FETCH_TIMEOUT}s）started={started}')
        return False
    except Exception as exc:                # noqa: BLE001  排班任务只记失败，不抛出
        logger.error(f'情绪面抓取异常 {type(exc).__name__}: {exc} started={started}')
        return False
    if payload.get('ok'):
        logger.info(f"情绪面抓取完成 tradeDate={payload.get('tradeDate')} "
                    f"stored={payload.get('stored')} guba={payload.get('gubaMeta')} "
                    f"warnings={payload.get('warnings')}")
        return True
    logger.error(f"情绪面抓取上游失败 {payload.get('errorCode')}: {payload.get('message')} started={started}")
    return False


if __name__ == '__main__':
    # 手动补跑入口（不走 AI，也不影响调度线程）
    snapshot_once()
