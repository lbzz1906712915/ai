"""科创创业ETF（159781，跟踪中证科创创业指数）综合分析：国际趋势参照 + 短/中/长三档 + 综合结论。

调用方式（守护 App「股票」页 → /v1/market?kind=shuangchuang）：
  --window N  外部参照分位统计窗口交易日数（60-500，默认 250）

ETF 本身跟踪指数、无公司基本面，产业链位由国际趋势参照替代：
纳斯达克=全球科技风险偏好，费城半导体=全球半导体周期（双创成分以半导体/新能源/创新药等
硬科技为主，对标 SOX 而非互联网平台为主的恒生科技；均为趋势动人口径，分位越高越利好）。
计算与评级口径全部在 stock_report_core.py，与恒力/牧原一致。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stock_report_core  # noqa: E402

CFG = {
    'symbol': 'sz159781',
    'name': '双创ETF',
    'external': ['nasdaq', 'sox'],
    'chain_label': '国际趋势',
    'chain_indices': [
        ('nasdaq', '纳斯达克', '全球科技风险偏好'),
        ('sox', '费城半导体', '全球半导体周期'),
    ],
}

if __name__ == '__main__':
    stock_report_core.run(CFG)
