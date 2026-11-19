"""牧原股份（002714）综合分析：生猪链（猪粮比/猪料比）+ 短/中/长三档 + 猪周期观察 + 综合结论。
猪周期观察（pig_cycle.py，事实段不进评分）：期货期限结构 + 生猪现货价（日更）+ 月度销售简报（含能繁母猪存栏）。

调用方式（守护 App「股票」页 → /v1/market?kind=muyuan）：
  --window N  链价差分位统计窗口交易日数（60-750，默认 250）

计算与评级口径全部在 stock_report_core.py，与恒力石化完全一致；
本文件只给牧原的链指标配置（生猪链两指标均为「分位越高越利好」方向）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stock_report_core  # noqa: E402

CFG = {
    'symbol': '002714',
    'name': '牧原股份',
    'chain': 'pig',
    'chain_label': '生猪链',
    'chain_indices': [
        ('hog_grain_ratio', '猪粮比', '养殖利润空间'),
        ('hog_feed_ratio', '猪料比', '扣除饲料成本后的相对利润'),
    ],
    'pig_cycle': True,
}

if __name__ == '__main__':
    stock_report_core.run(CFG)
