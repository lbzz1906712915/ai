"""兜底临时目录清理（排班与开关统一在 schedule.py，本模块只留"跑一次"的动作）。"""
import shutil
import time

from . import config, log


def cutoff_ts(now=None):
    """过期分界：保留 TMP_MAX_AGE_DAYS 个**自然日**，更早的算过期。

    按零点切而不是"往前推 24 小时"：清理每天只跑一次，若用滚动 24 小时，
    上午 10 点建的中间产物要到第三天的凌晨才被清掉，用户看到的就是"两天才清一次"。
    N=1 → 今天零点之前的全部清掉（隔夜即清）；N=2 → 保留昨天和今天。
    """
    secs = time.time() if now is None else now
    lt = time.localtime(secs)
    today_midnight = secs - (lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec)
    days = max(1, int(config.TMP_MAX_AGE_DAYS))
    return today_midnight - (days - 1) * 86400


def cleanup_tmp_once():
    """清一次 ai/.tmp；返回 {'removed': 删除项数}，供调度侧落运行结果。

    只清理兜底临时目录 ai/.tmp（删除保留期外的条目，见 cutoff_ts）；
    项目内其他 tmp/ 由各任务按约定自行清理，守护程序不碰。
    """
    logger = log.get_logger()
    if not config.TMP_DIR.is_dir():
        return {'removed': 0}
    deadline = cutoff_ts()
    removed = []
    for entry in config.TMP_DIR.iterdir():
        try:
            if entry.stat().st_mtime < deadline:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
                removed.append(entry.name)
        except OSError:
            pass
    if removed:
        preview = ', '.join(removed[:5]) + ('…' if len(removed) > 5 else '')
        logger.info(f"临时目录清理：删除 {len(removed)} 项（早于 {time.strftime('%m-%d %H:%M', time.localtime(deadline))}）：{preview}")
    return {'removed': len(removed)}
