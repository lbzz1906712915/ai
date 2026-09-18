"""板块情绪面样本定时积累（工具服务进程内线程，工作日 15:30 收盘后跑一次）。

直接在守护进程里跑 sentiment_fetch.py 子进程（--guba --store），不走 AI、不走 launchd；
样本写进 data/sentiment.db（见 scripts/market/sentiment_store.py），只存提炼字段。
"""
import datetime
import json
import subprocess
import time

from . import config, log, runtime

# launchd Weekday 1=日 2=一 ... 6=五 7=六；Python weekday() 0=一 ... 5=六 6=日
WEEKDAYS = {0, 1, 2, 3, 4}
# A 股收盘后运行，避免盘中快照被误存为交易日样本。
RUN_AT = (15, 30)
MARKET_CLOSE_GUARD = (15, 5)
FETCH_SCRIPT = str(config.PROJECT_ROOT / 'scripts' / 'market' / 'sentiment_fetch.py')
FETCH_TIMEOUT = 300  # 全量含股吧约 30-60 秒，留 5 分钟余量


def _next_run_seconds(now):
    """距下一个工作日 15:30（RUN_AT）的秒数。"""
    candidate = now.replace(hour=RUN_AT[0], minute=RUN_AT[1], second=0, microsecond=0)
    if candidate <= now or candidate.weekday() not in WEEKDAYS:
        for _ in range(8):
            candidate += datetime.timedelta(days=1)
            if candidate.weekday() in WEEKDAYS:
                break
        # 循环保证 8 天内必遇到工作日
    return (candidate - now).total_seconds()


def snapshot_once(logger):
    """跑一次抓取入库，返回 ok 标志；stdout 一行 JSON 落日志。"""
    started = time.strftime('%Y-%m-%dT%H:%M:%S+08:00')
    try:
        # 统一使用配置中的 Python 真身，避免守护子进程绕过 TCC 授权。
        p = subprocess.run([config.PYTHON_BIN, FETCH_SCRIPT, '--guba', '--store'],
                           capture_output=True, text=True, timeout=FETCH_TIMEOUT,
                           cwd=str(config.PROJECT_ROOT))
    except subprocess.TimeoutExpired:
        logger.error(f'情绪面定时抓取超时（>{FETCH_TIMEOUT}s）started={started}')
        return False
    if p.returncode != 0:
        logger.error(f'情绪面定时抓取失败 rc={p.returncode} started={started} err={p.stderr[-300:]}')
        return False
    line = (p.stdout or '').strip().splitlines()
    try:
        payload = json.loads(line[-1]) if line else {}
    except ValueError:
        logger.error(f'情绪面定时抓取输出非 JSON started={started} out={p.stdout[-200:]}')
        return False
    if payload.get('ok'):
        logger.info(f"情绪面定时抓取完成 tradeDate={payload.get('tradeDate')} "
                    f"stored={payload.get('stored')} guba={payload.get('gubaMeta')} "
                    f"warnings={payload.get('warnings')}")
        return True
    logger.error(f"情绪面定时抓取上游失败 {payload.get('errorCode')}: {payload.get('message')} started={started}")
    return False


def snapshot_loop():
    logger = log.get_logger()
    # 启动先补一次今日快照（同日覆盖、幂等）；进程重启不会漏当天的样本
    try:
        snapshot_once(logger)
    except Exception as exc:
        logger.error(f'情绪面启动补抓异常：{exc}')
    while not runtime.STOPPING:
        try:
            delay = _next_run_seconds(datetime.datetime.now())
            logger.info(f'情绪面定时抓取：{_delay_desc(delay)}后运行')
            if _sleep_with_stop(delay):
                return
            if datetime.datetime.now().weekday() in WEEKDAYS:
                try:
                    snapshot_once(logger)
                except Exception as exc:
                    logger.error(f'情绪面定时抓取异常：{exc}')
        except Exception as exc:
            logger.error(f'情绪面定时循环异常：{exc}')
            time.sleep(60)


def _delay_desc(delay):
    if delay < 90:
        return f'{int(delay)} 秒'
    return f'{delay / 3600:.1f} 小时'


def _sleep_with_stop(delay):
    """分段 sleep 以便尽快响应 STOPPING；返回 True 表示已要求退出。"""
    end = time.monotonic() + delay
    while not runtime.STOPPING:
        remain = end - time.monotonic()
        if remain <= 0:
            return False
        time.sleep(min(remain, 60))
    return True


if __name__ == '__main__':
    # 手动补跑入口（不走 AI，也不影响定时线程）
    snapshot_once(log.get_logger())
