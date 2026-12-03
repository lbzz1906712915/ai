"""规则域：AGENTS.md 的条目清单与定点改写（App「规则」页）。

只读清单 + 两条写路由；解析与写回校验都在 rules 模块里，这里只做参数与转发。
写操作与文件域同一道设备白名单，非本机来源必须带清单内的 X-Android-ID。
"""

import urllib.parse

from .. import rules


class RulesApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_rules(self, parsed):
        if parsed.path == '/api/v1/rules':
            self.send_json(rules.listing())
            return True
        return False

    def _post_rules(self, body):
        path = urllib.parse.urlparse(self.path).path.rstrip('/')
        if path not in ('/api/v1/rules/edit', '/api/v1/rules/delete'):
            return False
        if not isinstance(body, dict):
            # 空体/坏 JSON 走到 body.get 会变 500；这里按参数缺失如实回 400。
            self.send_json({'ok': False, 'error': 'bad-request',
                            'message': '请求体要是一段 JSON，带上 file / line / hash'}, 400)
            return True
        if not str(body.get('hash') or '').strip():
            # 没有哈希就没有过期校验：宁可拒绝，也不在文件可能已被外部改过时盲写。
            self.send_json({'ok': False, 'error': 'bad-request',
                            'message': '缺少 hash：请刷新规则列表后再改'}, 400)
            return True
        if path == '/api/v1/rules/edit':
            payload = rules.edit(body.get('file', ''), body.get('line'), body.get('hash', ''),
                                 body.get('text', ''))
        else:
            payload = rules.remove(body.get('file', ''), body.get('line'), body.get('hash', ''))
        self.send_json(payload, 200 if payload.get('ok') else 400)
        return True
