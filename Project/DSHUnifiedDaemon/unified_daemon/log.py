"""统一日志：轮转文件日志（~/.dsh/unified-daemon.log）。

守护进程由 launchd 管理，stdout 也会被重定向到同名文件；为不重复写，
本守护只经 RotatingFileHandler 写文件（不再 print 到 stdout），
轮转策略：5MB × 3 份，避免日志被单次运行撑爆。
"""
import logging
import logging.handlers

from . import config

LOG_FILE = config.STATE_DIR / 'unified-daemon.log'

_logger = None


def setup_logging():
    global _logger
    if _logger is not None:
        return _logger
    logger = logging.getLogger('unified-daemon')
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter('%(asctime)s %(levelname)s %(message)s')
    file_handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding='utf-8')
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)
    _logger = logger
    return logger


def get_logger():
    return setup_logging()
