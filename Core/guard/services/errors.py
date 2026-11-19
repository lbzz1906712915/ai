"""服务层统一的"带错误码的失败"基类。

各服务的错误信封形状不一样（`kind=bottom` 用 `{"error": {...}}` 且退出码 1，
`kind=decision` 用平铺的 `{"ok": false, ...}` 且退出码 0），但"错误码 + 文案 +
HTTP 状态 + 可否重试"这四件套是同一件事，只写一次，子类只覆盖 `envelope()`。
"""


class ServiceError(Exception):
    """带错误码的失败。外壳负责把 `envelope()` 打出来并决定退出码。"""

    def __init__(self, code, message, status=400, retryable=False):
        super().__init__(f'{code}: {message}')
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable

    def envelope(self):
        return {'code': self.code, 'message': self.message,
                'status': self.status, 'retryable': self.retryable}
