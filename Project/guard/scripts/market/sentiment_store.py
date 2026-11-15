#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""旧名字转发（过渡期）：实现在 `guard/ports/series.py` 的 `SentimentSamples`。

`sentiment_fetch.py` 目前还按裸模块名 `import sentiment_store`，等它按分层重写完
（A 类第 9 份），这个文件连同这些转发一起删。别在这里加新逻辑。

库位置：data/sentiment.db（`GUARD_SENTIMENT_DB` 可改），WAL 模式，表结构见端口模块。
"""
import pathlib
import sys

GUARD_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(GUARD_ROOT) not in sys.path:
    sys.path.insert(0, str(GUARD_ROOT))

from guard.ports.series import SentimentSamples  # noqa: E402


def connect():
    return SentimentSamples().connect()


def init(conn):
    return SentimentSamples().init(conn)


def save_snapshot(trade_date, market, boards, guba_meta):
    return SentimentSamples().save_snapshot(trade_date, market, boards, guba_meta)


def load_history(exclude_date=None):
    return SentimentSamples().load_history(exclude_date=exclude_date)


def upsert_fund_flow_history(rows):
    return SentimentSamples().upsert_fund_flow_history(rows)


def upsert_snapshot_day(trade_date, limit_up=None, limit_down=None):
    return SentimentSamples().upsert_snapshot_day(trade_date, limit_up=limit_up,
                                                  limit_down=limit_down)


def count_days(exclude_date=None):
    return SentimentSamples().count_days(exclude_date=exclude_date)
