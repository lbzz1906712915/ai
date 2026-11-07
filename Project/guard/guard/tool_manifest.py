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
     'icon': 'model', 'client': 'quota', 'homeStrip': True, 'core': True},
    {'id': 'api_docs', 'name': '接口文档', 'description': '功能模块 · 接口 · 热度',
     'icon': 'docs', 'client': 'api_docs', 'core': True},
    {'id': 'schedule', 'name': '定时任务', 'description': '排班 · 开关 · 执行记录',
     'icon': 'schedule', 'client': 'schedule', 'core': True},
    {'id': 'tts', 'name': 'TTS', 'description': '逐句合成 · 文案联动播放',
     'icon': 'voice', 'h5': 'tts'},
    {'id': 'stocks', 'name': '股票', 'description': '个股算法工具 · 综合结论',
     'icon': 'stock', 'h5': 'stocks'},
    {'id': 'hengli', 'name': '恒力石化', 'description': '行情 · 链价差 · 综合结论',
     'icon': 'logo_hengli', 'group': 'stocks', 'reportKind': 'hengli'},
    {'id': 'muyuan', 'name': '牧原股份', 'description': '行情 · 生猪链 · 综合结论',
     'icon': 'logo_muyuan', 'group': 'stocks', 'reportKind': 'muyuan'},
    {'id': 'diantou', 'name': '电投能源', 'description': '行情 · 煤电铝链 · 综合结论',
     'icon': 'stock', 'group': 'stocks', 'reportKind': 'diantou'},
    {'id': 'finger', 'name': '手指跟踪', 'description': '手机本地识别 · 指尖标记',
     'icon': 'finger', 'h5': 'finger'},
    {'id': 'gaze', 'name': '视线焦点', 'description': '手机本地识别 · 焦点光标',
     'icon': 'eye', 'h5': 'gaze'},
]


def tools():
    """工具清单（只读返回登记表本体；改清单只改 TOOLS 数据）。"""
    return TOOLS
