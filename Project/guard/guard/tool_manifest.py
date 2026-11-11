"""工具登记表：守护 App 工具宫格的唯一数据源（GET /api/v1/tools）。

一条数据 = 一个工具，宫格"清单有多少展示多少"的前提是这里就是全部入口：
- 服务端工具：id、name、description、执行端点 endpoint{method,path}、参数声明 params[]
  （每项 key/label/type select|slider|text|textarea、options 或 min/max/step、
  default、required）；App 按声明自动生成表单，提交即调端点，不做任何硬编码卡片。
- App 页面入口：带 client 路由 id（页面本体在 App 里，这里只登记入口数据）。
- 分组入口：带 group 的条目不进宫格，由对应分组页（如 client=stocks 的「股票」页）渲染；
  新增个股算法工具只需加一条带 group 的数据，宫格与分组页 App 零改动。
- 首页长条入口：带 homeStrip 的条目不进宫格，由 App 固定渲染在 Mac 指标下方
  （当前只有模型入口：显示已选模型与分组，点整条进「模型」页）。
- 首页独立卡片：带 homeCard 的条目不进宫格也不进核心坞，由 App 渲染在核心坞下方的
  独立卡片里；box 字段说明卡片内容形态（当前只有 'quotes'=股票行情卡，
  数据源 GET /api/v1/stocks/quotes，默认只展示前 3 只自选股）。
新增服务端工具只在这里加一条数据，App 零改动。参数默认值/枚举/区间直接从
实现模块取，登记表与校验逻辑不各写一份，杜绝漂移。
（音色试听 voice_preview 曾登记于此，2026-10-29 用户要求从宫格移除；
 /api/v1/voice/generate 接口与本模块保留，供其他链路使用。）
"""

# 顺序即宫格顺序。
# 前五条是常驻功能（App 原生页，client 路由）：「模型」走 homeStrip 长条，
# 其余「核心功能」都进首页顶部核心坞。后面是扩展功能（h5 入口：
# 守护在 /h5/<h5>/index.html 托管插件页面，App 用通用 WebView 容器打开，
# 页面 JS 直调现有接口；相机等设备能力通过容器注入的 GuardNative 桥取用）。
# 新增扩展功能：在 h5/ 目录放一个插件文件夹 + 这里加一条 h5 数据，App 零改动。
# 2026-11-04 用户定方案A：核心功能标 core=true，
# App 把它们从常用工具宫格提到首页顶部的「核心功能坞」渲染（App 零硬编码，按本字段分流）；
# 余额入口（2026-11-05 曾拆成坞里一格）2026-11-06 退役：首页由原生余额卡承担（形态随正在使用分组），
# 从「余额」页仍可看全部供应商——没有清单条目时 App 零兜底，页面入口只走首页那张卡。
# 没有 core 字段的条目照旧进宫格（扩展工具区）。
TOOLS = [
    {'id': 'files', 'name': '文件', 'description': '浏览 · 编辑 · 隐藏文件',
     'icon': 'folder', 'client': 'files', 'core': True},
    {'id': 'quota', 'name': '模型', 'description': '模型分组 · 点选切换',
     # 2026-11-09 用户定：模型从核心坞拿出来，与「余额」一组（上模型、下余额）；homeStrip 只当宫格排除位
     'icon': 'model', 'client': 'quota', 'homeStrip': True},
    {'id': 'api_docs', 'name': '接口文档', 'description': '热度概况 · 全部接口',
     # 2026-11-09 用户定：接口文档从核心坞挪出来，做成独立工具卡（homeCard + box='api_top'）；
     # 定形：进首页底部工具宫格占一列（平板最多三列，占整行的卡判不合格），
     # 卡面紧凑三行＝近 7 天调用 Top3，总量数字放右上角状态位，点整卡进「接口文档」页。
     'icon': 'docs', 'client': 'api_docs', 'homeCard': True, 'box': 'api_top'},
    {'id': 'schedule', 'name': '定时任务', 'description': '排班 · 开关 · 执行记录',
     'icon': 'schedule', 'client': 'schedule', 'core': True},
    {'id': 'tts', 'name': 'TTS', 'description': '逐句合成 · 文案联动播放',
     # 2026-11-09 用户定：TTS 与股票从扩展工具（h5 插件）拎出来，算法在守护侧跑，
     # 手机端不需要下载算法资源，直接用 App 原生页，core=true 进核心坞。
     # 同日接口文档独立、模型退坞后，坞里只剩这一排：文件/定时任务/TTS，dockRow 不再单独分排。
     'icon': 'voice', 'client': 'script_audio', 'core': True},
    {'id': 'stocks', 'name': '股票', 'description': '个股算法工具 · 综合结论',
     # 2026-11-09 用户改口：股票不进功能坞，单独用一张卡片放在功能坞下方。
     # homeCard=卡片位（首页坞下方），box='quotes' 说明卡片内容是行情卡（数据源 /api/v1/stocks/quotes）。
     'icon': 'stock', 'client': 'stocks', 'homeCard': True, 'box': 'quotes'},
    {'id': 'hengli', 'name': '恒力石化', 'description': '行情 · 链价差 · 综合结论',
     'icon': 'logo_hengli', 'group': 'stocks', 'reportKind': 'hengli', 'symbol': '600346'},
    {'id': 'muyuan', 'name': '牧原股份', 'description': '行情 · 生猪链 · 综合结论',
     'icon': 'logo_muyuan', 'group': 'stocks', 'reportKind': 'muyuan', 'symbol': '002714'},
    {'id': 'diantou', 'name': '电投能源', 'description': '行情 · 煤电铝链 · 综合结论',
     'icon': 'stock', 'group': 'stocks', 'reportKind': 'diantou', 'symbol': '002128'},
    {'id': 'finger', 'name': '手指跟踪', 'description': '手机本地识别 · 指尖标记',
     'icon': 'finger', 'h5': 'finger'},
    {'id': 'gaze', 'name': '视线焦点', 'description': '手机本地识别 · 焦点光标',
     'icon': 'eye', 'h5': 'gaze'},
    {'id': 'gomoku', 'name': '五子棋', 'description': '人机对弈 · 本地 AI',
     'icon': 'gomoku', 'h5': 'gomoku'},
    {'id': 'chess', 'name': '象棋', 'description': '人机对弈 · 本地 AI',
     'icon': 'chess', 'h5': 'chess'},
    {'id': 'zombie', 'name': '尸潮墨影', 'description': '割草守关 · 水墨版',
     'icon': 'zombie', 'h5': 'zombie'},
]


def tools():
    """工具清单（只读返回登记表本体；改清单只改 TOOLS 数据）。"""
    return TOOLS
