"""统一守护程序包（内部实现）。

本包是 unified-daemon 守护进程的内部实现，不对项目外部暴露任何调用入口；
与外界沟通的唯一途径是同一 HTTP 监听（同一进程、同一身份 dsh-gateway，默认 8888）：
管理路由（/status /api/*，局域网粗粒度运维）对局域网开放；工具路由（/v1/*，AI 工具 API）
仅本机回环来源可调；自述见 GET /help，端口可经 DSH_CONTROL_PORT / DSH_TOOL_SERVICE_PORT 覆盖。
外部禁止直接 import 本包内的函数；如需操作服务请走接口。
"""

__version__ = '1.1.0'
