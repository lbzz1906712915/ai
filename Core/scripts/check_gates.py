#!/usr/bin/env python3
"""验证 mcp_hub 读的是同一份 gates.json（与插件同源），覆盖热载与回落。

不改生产文件：热载部分写的是 /tmp 下的临时副本，测完即删。
"""
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, "/Users/mac/AI/Core")

import guard.mcp_hub as hub

SRC = "/Users/mac/AI/agents/opencode/gates.json"
expected = json.load(open(SRC, encoding="utf-8"))
dedup = expected["dedup"]
gate = expected["gate"]

checks = []


def check(name, got, want):
    ok = got == want
    checks.append((ok, name, got, want))


check("GATES_FILE 指向 agents/opencode/gates.json",
      str(hub.GATES_FILE), "/Users/mac/AI/agents/opencode/gates.json")
check("去重 TTL 来自规则文件", hub._dedupe_ttl(), dedup["mcpTtlSec"])
check("去重条数上限来自规则文件", hub._dedupe_keep(), dedup["mcpKeep"])
check("去重首段字符数来自规则文件", hub._dedupe_head(), dedup["mcpHeadChars"])
check("门槛开关来自规则文件",
      hub._GATE_CFG["requireSearchBeforeWrite"], gate["requireSearchBeforeWrite"])
check("解锁工具来自规则文件", hub._GATE_CFG["unlockTool"], gate["unlockTool"])
check("门槛提示语来自规则文件", hub._GATE_MSG["gated"], gate["message"]["gated"])

# 去重文案里的分钟数要跟着阈值走，不能写死 10 分钟
note = hub.Bridge._cache_result("x" * 10)["content"][0]["text"]
want_min = f"{dedup['mcpTtlSec'] // 60} 分钟"
check("去重文案按阈值显示分钟数", want_min in note, True)

# ---- 热加载：改成临时文件，模拟改完保存 ----
tmp = tempfile.mkdtemp(prefix="gates-hot-")
live = os.path.join(tmp, "gates.json")
shutil.copyfile(SRC, live)
orig_file = hub.GATES_FILE
hub.GATES_FILE = __import__("pathlib").Path(live)

spec = json.load(open(live, encoding="utf-8"))
spec["dedup"]["mcpTtlSec"] = 120
spec["gate"]["unlockTool"] = "search.probe"
with open(live, "w", encoding="utf-8") as fh:
    json.dump(spec, fh, ensure_ascii=False, indent=2)
future = time.time() + 10
os.utime(live, (future, future))

hub._refresh_gates()
check("热载后 TTL 立即跟随文件", hub._dedupe_ttl(), 120)
check("热载后解锁工具立即跟随文件", hub._GATE_CFG["unlockTool"], "search.probe")
check("热载后文案分钟数跟着变", "2 分钟" in hub.Bridge._cache_result("x" * 10)["content"][0]["text"], True)

# 改坏了：必须保留上一份可用规则，不静默回落默认
with open(live, "w", encoding="utf-8") as fh:
    fh.write('{"dedup": {')
future += 10
os.utime(live, (future, future))
hub._refresh_gates()
check("坏 JSON 时保留上一份 TTL（没回落 600）", hub._dedupe_ttl(), 120)
check("坏 JSON 时保留上一份解锁工具", hub._GATE_CFG["unlockTool"], "search.probe")

hub.GATES_FILE = orig_file
hub._refresh_gates()
shutil.rmtree(tmp, ignore_errors=True)

bad = [c for c in checks if not c[0]]
for ok, name, got, want in checks:
    print(f"{'OK  ' if ok else 'FAIL'} {name}: {got!r}（期望 {want!r}）")
print()
print("MCP-HUB RULES PASS" if not bad else f"FAILED: {[c[1] for c in bad]}")
sys.exit(1 if bad else 0)
