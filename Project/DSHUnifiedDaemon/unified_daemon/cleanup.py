"""兜底临时目录定期清理（每天 0 点一次，启动时先跑一遍）。"""
import shutil
import time

from . import config, log, runtime, util


def cleanup_tmp_once():
    # 只清理兜底临时目录 practice/.tmp（删除超过 7 天的条目）；
    # 项目内其他 tmp/ 由各任务按约定自行清理，守护程序不碰。
    logger = log.get_logger()
    if not config.TMP_DIR.is_dir():
        return
    cutoff = time.time() - config.TMP_MAX_AGE_DAYS * 86400
    removed = []
    for entry in config.TMP_DIR.iterdir():
        try:
            if entry.stat().st_mtime < cutoff:
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
                removed.append(entry.name)
        except OSError:
            pass
    if removed:
        preview = ', '.join(removed[:5]) + ('…' if len(removed) > 5 else '')
        logger.info(f"临时目录清理：删除 {len(removed)} 项（>{config.TMP_MAX_AGE_DAYS} 天）：{preview}")


def cleanup_loop():
    logger = log.get_logger()
    while not runtime.STOPPING:
        try:
            cleanup_tmp_once()
        except Exception as exc:
            logger.error(f"临时目录清理异常：{exc}")
        time.sleep(util.seconds_until_midnight() + 60)
