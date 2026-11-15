"""板块情绪面样本抓取（排班与开关统一在 schedule.py，本模块只留"跑一次"的动作）。

工作日收盘后跑一次：直接在守护进程里起 sentiment_fetch.py 子进程（--guba --store），
不走 AI、不走 launchd；样本写进 data/sentiment.db（表结构见 `guard/ports/series.py` 的
`SentimentSamples`，旧名 `scripts/market/sentiment_store.py` 只剩转发），
只存提炼字段。触发时刻默认 15:30（A 股收盘后，避免盘中快照被误存为交易日样本），
可用 GUARD_SENTIMENT_TIME 改默认、或在守护 App 的定时任务页直接改。
"""
import json
import subprocess
import time

from . import config, log

FETCH_SCRIPT = str(config.PROJECT_ROOT / 'scripts' / 'market' / 'sentiment_fetch.py')
FETCH_TIMEOUT = 300  # 全量含股吧约 30-60 秒，留 5 分钟余量


def snapshot_once(logger=None):
    """跑一次抓取入库，返回 ok 标志；stdout 一行 JSON 落日志。"""
    logger = logger or log.get_logger()
    started = time.strftime('%Y-%m-%dT%H:%M:%S+08:00')
    try:
        # 统一使用配置中的 Python 真身，避免守护子进程绕过 TCC 授权。
        p = subprocess.run([config.PYTHON_BIN, FETCH_SCRIPT, '--guba', '--store'],
                           capture_output=True, text=True, timeout=FETCH_TIMEOUT,
                           cwd=str(config.PROJECT_ROOT))
    except subprocess.TimeoutExpired:
        logger.error(f'情绪面抓取超时（>{FETCH_TIMEOUT}s）started={started}')
        return False
    if p.returncode != 0:
        logger.error(f'情绪面抓取失败 rc={p.returncode} started={started} err={p.stderr[-300:]}')
        return False
    line = (p.stdout or '').strip().splitlines()
    try:
        payload = json.loads(line[-1]) if line else {}
    except ValueError:
        logger.error(f'情绪面抓取输出非 JSON started={started} out={p.stdout[-200:]}')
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
