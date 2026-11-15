"""聊天桥域：会话列表/详情、原生事件流、聊天域事件与快照。"""

import urllib.parse

from .. import bridge, snapshot


class BridgeApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_bridge(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path == '/api/v1/bridge/sessions':
            # Bridge 会话列表（守护 App 聊天页历史区）：经聊天桥只读会话，绝不写
            self._bridge_sessions(urllib.parse.parse_qs(parsed.query))
            return True
        elif parsed.path == '/api/v1/bridge/session':
            self._bridge_session(urllib.parse.parse_qs(parsed.query))
            return True
        elif parsed.path == '/api/v1/bridge/models':
            self._bridge_models()
            return True
        elif parsed.path == '/api/v1/bridge/model':
            from .. import bridge, tools as toolplane
            rid = self._bridge_rid()
            self.send_json(toolplane.envelope('GET /api/v1/bridge/model', rid,
                                              {'selection': bridge.get_model_selection()}))
            return True
        elif parsed.path == '/api/v1/bridge/events':
            # OpenCode 原生事件流（serve /event 原样转发）：端上状态与实时输出的唯一来源
            self._stream_bridge_events()
            return True
        elif parsed.path == '/api/v1/chat/events':
            # 聊天域事件流：守护侧把 serve 事件归类成端无关契约（带 seq，可续传）
            self._stream_chat_events(urllib.parse.parse_qs(parsed.query))
            return True
        elif parsed.path == '/api/v1/chat/snapshot':
            self._chat_snapshot()
            return True

        return False
