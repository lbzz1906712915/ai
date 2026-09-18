"""Runtime paths / address configuration.

Kept in one place so the entry script (practice_backend.py) and the internal
mixins agree on where the database lives and how to resolve static-root paths.
Behavior is identical to the historical single-file backend.
"""
import os
import pathlib

# runtime/ is the parent of this pycore/ package.
RUNTIME_DIR = pathlib.Path(__file__).resolve().parent.parent
# practice/ = runtime's parent's parent.
PRACTICE_ROOT = RUNTIME_DIR.parents[1]

DB = RUNTIME_DIR / "data" / "exam.sqlite3"

# 临时/备份文件统一放 DSH 兜底临时目录 ai/.tmp（守护进程每天清理超过 2 天的条目，见
# DSHUnifiedDaemon/unified_daemon/cleanup.py），不在项目里散落 .tmp。
# 路径从项目位置反推（practice 的上上级就是 ai 根），不写死绝对路径：上一版默认值指向
# 迁走的旧 ai 根 ~/Documents/ai/.tmp，守护清理不到，导入备份在那儿堆了 1.3GB。
TMP_DIR = pathlib.Path(
    os.environ.get("PRACTICE_TMP_DIR", str(PRACTICE_ROOT.parents[1] / ".tmp"))
).expanduser().resolve()

FRONT_ROOT = pathlib.Path(
    os.environ.get("PRACTICE_FRONT_ROOT", str(PRACTICE_ROOT / "practice-front"))
).expanduser().resolve()

# 默认端口必须与统一守护注入的 PRACTICE_BACKEND_ADDRESS 一致（见 README 公网入口一节）：
# 不一致时，手工启动会起在另一个端口，出现两份后端互不知晓。
HOST, PORT = "127.0.0.1", 19531
_addr = os.environ.get("PRACTICE_BACKEND_ADDRESS", "").strip()
if _addr:
    _h, _, _p = _addr.partition(":")
    if _h:
        HOST = _h
    if _p.isdigit():
        PORT = int(_p)

# 接口调用日志目录：统一守护侧的约定位置，可用环境变量覆盖，不在源码里写死绝对路径。
API_LOG_DIR = pathlib.Path(
    os.environ.get("PRACTICE_API_LOG_DIR", str(pathlib.Path.home() / ".dsh" / "api-logs"))
).expanduser()

# 公网访问设备白名单：Android 壳通过 X-Android-ID 发送 Settings.Secure.ANDROID_ID。
# 未配置时保持本机开发兼容；配置后所有业务 API（含 health）都必须来自白名单设备。
PUBLIC_DEVICE_IDS = frozenset(
    value.strip().lower()
    for value in os.environ.get("PRACTICE_PUBLIC_DEVICE_IDS", "").split(",")
    if value.strip()
)
REQUIRE_DEVICE_AUTH = os.environ.get("PRACTICE_REQUIRE_DEVICE_AUTH", "0").strip().lower() in {"1", "true", "yes"}
