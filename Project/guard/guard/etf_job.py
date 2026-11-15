"""ETF 份额快照抓取（排班与开关统一在 schedule.py，本模块只留"跑一次"的动作）。

工作日收盘后跑一次：直接在守护进程里起 etf_flows.py --store 子进程，不走 AI、不走 launchd；
快照写进 data/etf.db（表结构与读写见 `guard/ports/series.py` 的 `EtfShares`），只存提炼字段。
交易所份额为 T+1 披露口径，收盘后取当日披露值入库；触发时刻默认 15:36（错开情绪面 15:30），
可用 GUARD_ETF_TIME 改默认、或在守护 App 的定时任务页直接改。
"""
import json
import subprocess
import time

from . import config, log

FETCH_SCRIPT = str(config.PROJECT_ROOT / 'scripts' / 'market' / 'etf_flows.py')
FETCH_TIMEOUT = 180  # 12 只 × 3 接口 + 0.2s 节流，正常 15-30 秒，留 3 分钟余量


def snapshot_once(logger=None):
    """跑一次抓取入库，返回 ok 标志；stdout 一行 JSON 落日志。"""
    logger = logger or log.get_logger()
    started = time.strftime('%Y-%m-%dT%H:%M:%S+08:00')
    try:
        # 统一使用配置中的 Python 真身，避免守护子进程绕过 TCC 授权。
        p = subprocess.run([config.PYTHON_BIN, FETCH_SCRIPT, '--store', '--days', '5'],
                           capture_output=True, text=True, timeout=FETCH_TIMEOUT,
                           cwd=str(config.PROJECT_ROOT))
    except subprocess.TimeoutExpired:
        logger.error(f'ETF 份额快照超时（>{FETCH_TIMEOUT}s）started={started}')
        return False
    if p.returncode != 0:
        logger.error(f'ETF 份额快照失败 rc={p.returncode} started={started} err={p.stderr[-300:]}')
        return False
    line = (p.stdout or '').strip().splitlines()
    try:
        payload = json.loads(line[-1]) if line else {}
    except ValueError:
        logger.error(f'ETF 份额快照输出非 JSON started={started} out={p.stdout[-200:]}')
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
