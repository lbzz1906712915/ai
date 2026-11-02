"""电池ETF（159755，跟踪中证电池主题指数）综合分析：国际趋势参照 + 短/中/长三档 + 综合结论。

调用方式（守护 App「股票」页 → /v1/market?kind=battery）：
  --window N  外部参照分位统计窗口交易日数（60-500，默认 250）

ETF 本身跟踪指数、无公司基本面，产业链位由国际趋势参照替代：
碳酸锂主连=锂电材料价格趋势（换月跳变已剔除），纳斯达克=全球成长股风险偏好。
口径为趋势动人口径（分位越高产业链越强），不是电池厂成本口径。
另给「抄底区间判定」段（不参与评分）：碳酸锂周期低位+止跌 × ETF 距年线/250日高折价 × 量能衰竭，
三条腿确定性合成 别接飞刀/接近抄底·等材料止跌/抄底区间·观察/抄底区间·卖压衰竭/未到抄底区间。
计算与评级口径全部在 stock_report_core.py，与恒力/牧原一致。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stock_report_core  # noqa: E402

CFG = {
    'symbol': 'sz159755',
    'name': '电池ETF',
    'external': ['lithium', 'nasdaq'],
    'chain_label': '国际趋势',
    'chain_indices': [
        ('lithium', '碳酸锂', '锂电材料价格趋势'),
        ('nasdaq', '纳斯达克', '全球成长股风险偏好'),
    ],
    'bottoming': {'material_key': 'lithium', 'material_label': '碳酸锂'},
}

if __name__ == '__main__':
    stock_report_core.run(CFG)
