#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
plan_check.py — 出题前"考点+答案+权重"计划表校验

出题慢的一个根因是"写完才摆答案字母/权重, 发现失衡再返工"。
本脚本把布局前置: 先在同一张表里定好 20 题的【考点, 答案字母, 权重】,
在写正文之前就用程序卡死三个硬约束, 保证正文不会被分布问题打断返工。

三种用法:
  1) 直接从命令行给 20 个三元组 (推荐, 免建临时文件):
       python3 plan_check.py --plan B:1 A:1 C:1 D:1 ...   # 20 个 "字母:权重"
    约束: 答案 A-D 各 5、权重 12/6/2。
  2) 从 JSON 数组读计划(字段 {n,key,weight} 或 {n,key,weight,point}):
       python3 plan_check.py --json plan.json
  3) 只检查排布, 顺带打印按权重分组的题号 → 方便对照写正文。

示例(20个):
  A:1 B:1 C:1 D:1 A:1 B:1 C:1 D:1 A:1 B:1 C:1 D:1 A:1 B:1 C:1 D:1
  A:2 B:2 C:2 D:2 A:3 B:3      → 上面16个w1 + 4个w2 + 2个w3?  不, 自行保证。
"""
import argparse
import json
import sys
from collections import Counter


def check_letters_weights(n, letters, weights):
    errs = []
    acount = Counter(letters)
    if any(acount[k] != 5 for k in "ABCD"):
        errs.append(f"答案字母 {dict(acount)} ≠ 各5")
    wcount = Counter(weights)
    if (wcount[1], wcount[2], wcount[3]) != (12, 6, 2):
        errs.append(f"权重 {dict(wcount)} ≠ 12/6/2")
    return errs


def print_plan(letters, weights, points=None):
    g1 = [i + 1 for i, w in enumerate(weights) if w == 1]
    g2 = [i + 1 for i, w in enumerate(weights) if w == 2]
    g3 = [i + 1 for i, w in enumerate(weights) if w == 3]
    print(f"w1({len(g1)}): {g1}")
    print(f"w2({len(g2)}): {g2}")
    print(f"w3({len(g3)}): {g3}")
    for k in "ABCD":
        idx = [i + 1 for i, l in enumerate(letters) if l == k]
        print(f"答案{k}({len(idx)}): {idx}")
    if points:
        for i, (l, w, p) in enumerate(zip(letters, weights, points), 1):
            print(f"  Q{i} · {l} · w{w} · {p}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", nargs="*", default=None, help='20 个 "字母:权重"')
    ap.add_argument("--json", default=None, help="从 JSON 数组读计划")
    args = ap.parse_args()

    letters, weights, points = [], [], []
    if args.json:
        data = json.load(open(args.json, encoding="utf-8"))
        for it in data:
            letters.append(it["key"] if "key" in it else it["letter"])
            weights.append(int(it["weight"]))
            points.append(it.get("point", ""))
    elif args.plan:
        if len(args.plan) != 20:
            sys.exit(f"需要 20 个 '字母:权重', 收到 {len(args.plan)}")
        for tok in args.plan:
            l, w = tok.split(":")
            letters.append(l.upper())
            weights.append(int(w))
            points.append("")
    else:
        sys.exit("需 --plan 或 --json")

    print_plan(letters, weights, points)
    if len(letters) != 20:
        sys.exit(f"题数 {len(letters)} ≠ 20")
    errs = check_letters_weights(len(letters), letters, weights)
    if errs:
        for e in errs:
            print("✗", e)
        sys.exit(1)
    print("PLAN OK: 20题 · 权重12/6/2 · 答案A-D各5")


if __name__ == "__main__":
    main()
