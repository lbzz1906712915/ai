"""配置解析测试：端口与目录只由环境变量决定，源码里的默认值必须与守护注入一致。"""
import importlib
import os
import contextlib
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "runtime"))

from pycore import config  # noqa: E402


@contextlib.contextmanager
def declared(**env):
    """按给定环境变量重载配置模块，退出时还原（None 表示删除该变量）。"""
    keys = ["PRACTICE_BACKEND_ADDRESS", "PRACTICE_API_LOG_DIR",
            "PRACTICE_PUBLIC_DEVICE_IDS", "PRACTICE_REQUIRE_DEVICE_AUTH"]
    saved = {k: os.environ.get(k) for k in keys}
    try:
        for k in keys:
            os.environ.pop(k, None)
        os.environ.update({k: v for k, v in env.items() if v is not None})
        yield importlib.reload(config)
    finally:
        for k in keys:
            os.environ.pop(k, None)
            if saved[k] is not None:
                os.environ[k] = saved[k]
        importlib.reload(config)


class AddressTest(unittest.TestCase):
    def test_default_matches_daemon_injection(self):
        # 默认值断言必须先清掉外部注入，否则本机环境变量会污染结论。
        with declared() as mod:
            self.assertEqual((mod.HOST, mod.PORT), ("127.0.0.1", 19531))

    def test_full_address(self):
        with declared(PRACTICE_BACKEND_ADDRESS="0.0.0.0:19999") as mod:
            self.assertEqual((mod.HOST, mod.PORT), ("0.0.0.0", 19999))

    def test_port_only_keeps_host(self):
        with declared(PRACTICE_BACKEND_ADDRESS=":19999") as mod:
            self.assertEqual((mod.HOST, mod.PORT), ("127.0.0.1", 19999))

    def test_garbage_port_falls_back_to_default(self):
        with declared(PRACTICE_BACKEND_ADDRESS="127.0.0.1:abc") as mod:
            self.assertEqual(mod.PORT, 19531)

    def test_empty_address_uses_defaults(self):
        with declared(PRACTICE_BACKEND_ADDRESS="") as mod:
            self.assertEqual((mod.HOST, mod.PORT), ("127.0.0.1", 19531))


class ApiLogDirTest(unittest.TestCase):
    def test_default_lives_outside_the_repo(self):
        with declared() as mod:
            self.assertTrue(mod.API_LOG_DIR.is_absolute())
            self.assertEqual(mod.API_LOG_DIR, pathlib.Path.home() / ".dsh" / "api-logs")
            self.assertNotIn("practice-back", str(mod.API_LOG_DIR))

    def test_env_override_and_tilde(self):
        with declared(PRACTICE_API_LOG_DIR="~/logs-api") as mod:
            self.assertEqual(mod.API_LOG_DIR, pathlib.Path.home() / "logs-api")


class DeviceAuthTest(unittest.TestCase):
    def test_off_by_default(self):
        with declared() as mod:
            self.assertIs(mod.REQUIRE_DEVICE_AUTH, False)
            self.assertEqual(mod.PUBLIC_DEVICE_IDS, frozenset())

    def test_ids_are_lowercased_and_blanks_dropped(self):
        with declared(PRACTICE_PUBLIC_DEVICE_IDS="ABC-1, , def2") as mod:
            self.assertEqual(mod.PUBLIC_DEVICE_IDS, frozenset({"abc-1", "def2"}))

    def test_truthy_spellings(self):
        for value, want in (("1", True), ("true", True), ("YES", True), ("True", True),
                            ("0", False), ("", False), ("maybe", False)):
            with self.subTest(value=value):
                with declared(PRACTICE_REQUIRE_DEVICE_AUTH=value) as mod:
                    self.assertIs(mod.REQUIRE_DEVICE_AUTH, want)


class PathTest(unittest.TestCase):
    def test_database_stays_inside_runtime(self):
        self.assertEqual(config.DB.name, "exam.sqlite3")
        self.assertEqual(config.DB.parent, config.RUNTIME_DIR / "data")

    def test_runtime_dir_points_at_this_checkout(self):
        self.assertEqual(config.RUNTIME_DIR, pathlib.Path(__file__).resolve().parents[1] / "runtime")


if __name__ == "__main__":
    unittest.main()
