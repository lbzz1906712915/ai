"""工具登记表：守护 App 工具宫格的唯一数据源（GET /api/v1/tools）。

一条数据 = 一个工具，宫格"清单有多少展示多少"的前提是这里就是全部入口：
- 服务端工具：id、name、description、执行端点 endpoint{method,path}、参数声明 params[]
  （每项 key/label/type select|slider|text|textarea、options 或 min/max/step、
  default、required）；App 按声明自动生成表单，提交即调端点，不做任何硬编码卡片。
- App 页面入口：带 client 路由 id（页面本体在 App 里，这里只登记入口数据）。
新增服务端工具只在这里加一条数据，App 零改动。参数默认值/枚举/区间直接从
实现模块取，登记表与校验逻辑不各写一份，杜绝漂移。
（音色试听 voice_preview 曾登记于此，2026-10-29 用户要求从宫格移除；
 /api/v1/voice/generate 接口与本模块保留，供其他链路使用。）
"""

# 顺序即宫格顺序。
TOOLS = [
    {'id': 'voice_stop', 'name': '停止播放', 'description': '停掉音箱与本机播放',
     'icon': 'stop',
     'endpoint': {'method': 'POST', 'path': '/api/v1/voice/stop'}, 'params': []},
    {'id': 'script_audio', 'name': 'TTS', 'description': '逐句合成 · 文案联动播放',
     'icon': 'voice', 'client': 'script_audio'},
    {'id': 'hengli', 'name': '恒力石化', 'description': '行情 · 链价差 · 综合结论',
     'icon': 'stock', 'client': 'hengli'},
    {'id': 'quota', 'name': '额度', 'description': '供应商余额 · 隧道流量',
     'icon': 'wallet', 'client': 'quota'},
    {'id': 'api_docs', 'name': '接口文档', 'description': '功能模块 · 接口 · 热度',
     'icon': 'docs', 'client': 'api_docs'},
    {'id': 'schedule', 'name': '定时任务', 'description': '排班 · 开关 · 执行记录',
     'icon': 'schedule', 'client': 'schedule'},
    {'id': 'finger', 'name': '手指跟踪', 'description': '相机推流 · 指尖标记',
     'icon': 'finger', 'client': 'finger'},
    {'id': 'files', 'name': '文件', 'description': '浏览 · 编辑 · 隐藏文件',
     'icon': 'folder', 'client': 'files'},
]


def tools():
    """工具清单（只读返回登记表本体；改清单只改 TOOLS 数据）。"""
    return TOOLS
