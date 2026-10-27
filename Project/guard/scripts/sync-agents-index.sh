#!/bin/zsh
# 把 ~/AI/memory/MEMORY.md 的指针索引同步进 ~/AI/AGENTS.md 的标记块。
# AGENTS.md 每会话被 Trae 自动注入，索引随之到达；索引只是标题级，
# 口径/决策类任务仍需按硬规则主动 Read 原文或用 guard_memory_search 兜底。
# 只重写标记块内的内容，标记块外的人工编辑不受影响。
set -euo pipefail
SRC="$HOME/AI/memory/MEMORY.md"
DST="$HOME/AI/AGENTS.md"
TMP="$HOME/AI/.tmp/agents-index.$$.tmp"
BEGIN='<!-- MEMORY-INDEX:BEGIN -->'
END='<!-- MEMORY-INDEX:END -->'
mkdir -p "$HOME/AI/.tmp"
[[ -f "$SRC" && -f "$DST" ]] || { echo "缺文件：$SRC 或 $DST" >&2; exit 1; }

# 索引正文：跳过 "# MEMORY.md" 标题和 "> " 引言，保留分组标题与条目
BLOCK=$(grep -E '^(## |- )' "$SRC")

{
  print -r -- "$BEGIN"
  print -r -- "## 记忆索引（脚本自动同步，勿手改本块）"
  print -r -- "来源 \`~/AI/memory/MEMORY.md\`；条目里路径相对 \`~/AI/memory/\`。索引只是标题级：口径/决策类任务动手前必须 Read 相关原文，拿不准用 guard_memory_search 兜底。"
  print -r -- "$BLOCK"
  print -r -- "$END"
} > "$TMP"

python3 - "$DST" "$TMP" "$BEGIN" "$END" <<'PY'
import sys
dst, blockfile, begin, end = sys.argv[1:5]
text = open(dst).read()
block = open(blockfile).read().rstrip("\n")
if begin in text and end in text:
    pre = text.split(begin)[0]
    post = text.split(end, 1)[1]
    new = pre + block + post
elif "\n## 长期记忆" in text:
    # 首次安装：标记块追加到"长期记忆"小节末尾（下一个 "## " 之前）
    import re
    m = re.search(r"\n## 长期记忆(.*?)(?=\n## |\Z)", text, re.S)
    seg = m.group(0)
    new = text.replace(seg, seg.rstrip("\n") + "\n\n" + block + "\n", 1)
else:
    new = text.rstrip("\n") + "\n\n" + block + "\n"
open(dst, "w").write(new)
PY
rm -f "$TMP"
echo "已同步 $(printf '%s\n' "$BLOCK" | grep -c '^- ') 条索引进 $DST"
