"""统一守护程序包（内部实现）。

本包是 unified-daemon 守护进程的内部实现，不对项目外部暴露任何调用入口；
与外界沟通的唯一途径是 HTTP 的两个监听面（同一进程、同一身份 dsh-gateway）：
管理面（默认 8888，局域网，粗粒度运维）与工具面（默认 127.0.0.1:18883，仅回环，AI 工具 API）；
两边自述各见 GET /help，端口可经 DSH_CONTROL_PORT / DSH_TOOL_SERVICE_PORT 覆盖。
外部禁止直接 import 本包内的函数；如需操作服务请走接口。
"""

__version__ = '1.1.0'
