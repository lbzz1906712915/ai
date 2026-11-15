"""ETF 份额快照抓取（排班与开关统一在 schedule.py，本模块只留"跑一次"的动作）。

工作日收盘后跑一次：在守护进程内直调 `guard.services.etf_flows.report`（do_store=True），
不起 Python 子进程，也不走 AI、不走 launchd；快照写进 data/etf.db（表结构与读写见
`guard/ports/series.py` 的 `EtfShares`），只存提炼字段。交易所份额为 T+1 披露口径，
收盘后取当日披露值入库；触发时刻默认 15:36（错开情绪面 15:30），可用 GUARD_ETF_TIME
改默认、或在守护 App 的定时任务页直接改。

2026-11-15（P3）：旧实现是 `subprocess.run([PYTHON_BIN, etf_flows.py, '--store'])`
再解析 stdout 最后一行；脚本只剩命令行外壳后，这里改为进程内直调，日志字段不变。
"""
import time

from . import log, util
from .services import etf_flows

FETCH_TIMEOUT = 180  # 12 只 × 3 接口 + 0.2s 节流，正常 15-30 秒，留 3 分钟余量


def snapshot_once(logger=None):
    """跑一次抓取入库，返回 ok 标志；结果字段落日志。"""
    logger = logger or log.get_logger()
    started = time.strftime('%Y-%m-%dT%H:%M:%S+08:00')
    try:
        payload = util.call_with_timeout('ETF 份额快照', etf_flows.report,
                                         days=5, do_store=True, seconds=FETCH_TIMEOUT)
    except util.CallTimeout:
        logger.error(f'ETF 份额快照超时（>{FETCH_TIMEOUT}s）started={started}')
        return False
    except Exception as exc:                # noqa: BLE001  排班任务只记失败，不抛出
        logger.error(f'ETF 份额快照异常 {type(exc).__name__}: {exc} started={started}')
        return False
    if payload.get('ok'):
        logger.info(f"ETF 份额快照完成 asOf={payload.get('asOf')} stored={payload.get('stored')} "
                    f"items={len(payload.get('items') or [])} warnings={payload.get('warnings')}")
        return True
    logger.error(f"ETF 份额快照上游失败 {payload.get('error')}: {payload.get('message')} started={started}")
    return False


if __name__ == '__main__':
    # 手动补跑入口（不走 AI，也不影响调度线程）
    snapshot_once()
