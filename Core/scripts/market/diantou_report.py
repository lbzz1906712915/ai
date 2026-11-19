"""电投能源（002128，内蒙古电投能源股份有限公司）综合分析：煤电铝链 + 短/中/长三档 + 业绩 + 综合结论。

调用方式（守护 App「股票」页 → /v1/market?kind=diantou）：
  --window N  链分位统计窗口交易日数（60-750，默认 250）

煤电铝一体化资源股（煤炭主业+电解铝新增长点），产业链位由产品价格趋势替代：
动力煤=煤炭主业产品价格（高位=盈利弹性强），沪铝主连=电解铝新增长点产品价格。
口径为趋势动人口径（分位越高产业链越强），不是成本口径。
注意：郑煤（ZC）期货 2022 年底后无新挂牌合约，动力煤腿退回新浪郑煤主连序列，
数据停更于 2022-12-30（输出 lastDate 如实标注），煤腿分位反映的是历史周期位置而非现价。
与 ETF 不同，电投能源是上市公司，external 链腿之外同时接业绩腿
（fundamental.py 最新财报净利方向定腿+营收同比辅助），链与业绩两腿并进评分。
另给「抄底区间判定」段（不参与评分）：动力煤周期低位+止跌 × 距年线/250日高折价 × 量能衰竭。
计算与评级口径全部在 stock_report_core.py，与恒力/牧原一致。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stock_report_core  # noqa: E402

CFG = {
    'symbol': 'sz002128',
    'name': '电投能源',
    'external': ['coal', 'aluminum'],
    'fundamental': True,
    'chain_label': '煤电铝链',
    'chain_indices': [
        ('coal', '动力煤', '煤炭主业产品价格，高位=盈利弹性强'),
        ('aluminum', '沪铝主连', '电解铝新增长点产品价格'),
    ],
    'bottoming': {'material_key': 'coal', 'material_label': '动力煤'},
}

if __name__ == '__main__':
    stock_report_core.run(CFG)
