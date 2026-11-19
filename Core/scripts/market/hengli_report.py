"""恒力石化（600346）综合分析：石化链价差 + 短/中/长三档（含威克夫分时）+ 综合结论。

调用方式（守护 App「股票」页 → /v1/market?kind=hengli）：
  --window N  链价差分位统计窗口交易日数（60-750，默认 250）

计算与评级口径全部在 stock_report_core.py，本文件只给恒力的链指标配置。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stock_report_core  # noqa: E402

CFG = {
    'symbol': '600346',
    'name': '恒力石化',
    'chain': 'polyester',
    'chain_label': '链价差',
    'chain_indices': [
        ('polyester_chain_spread', '聚酯链综合价差', '炼化加工利润空间'),
        ('pta_crude_ratio', 'PTA/原油比值', '原料相对成本'),
    ],
}

if __name__ == '__main__':
    stock_report_core.run(CFG)
