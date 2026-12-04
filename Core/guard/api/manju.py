"""漫剧追更域：追更清单、关注/取关、发现页、手动检查。

只做"追哪部、有没有新内容"；播放链路不在守护侧（知识库 112 行：不自研短剧播放）。
"""

import urllib.parse

from .. import manju


class ManjuApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_manju(self, parsed):
        if not parsed.path.startswith('/api/v1/manju/'):
            return False
        try:
            if parsed.path == '/api/v1/manju/follows':
                self.send_json(manju.follows())
                return True
            if parsed.path == '/api/v1/manju/discover':
                q = urllib.parse.parse_qs(parsed.query)
                limit = int((q.get('limit', ['18'])[0] or 18))
                status = (q.get('status', ['creation_status_1'])[0] or 'creation_status_1')
                self.send_json(manju.discover(limit=min(max(limit, 1), 30),
                                              cursor=(q.get('cursor', [''])[0] or ''),
                                              status=status))
                return True
            if parsed.path == '/api/v1/manju/ranking':
                self.send_json(manju.ranking())
                return True
            if parsed.path == '/api/v1/manju/releases':
                q = urllib.parse.parse_qs(parsed.query)
                self.send_json(manju.releases((q.get('date', [''])[0] or '').strip()))
                return True
            if parsed.path == '/api/v1/manju/search':
                q = urllib.parse.parse_qs(parsed.query)
                self.send_json(manju.search((q.get('q', [''])[0] or '').strip(),
                                            (q.get('cursor', [''])[0] or '').strip()))
                return True
        except manju.ManjuError as exc:
            self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                            **exc.extra}, exc.status)
            return True
        self.send_json({'ok': False, 'error': 'not-found'}, 404)
        return True

    def _post_manju(self, body):
        path = urllib.parse.urlparse(self.path).path.rstrip('/')
        if not path.startswith('/api/v1/manju/'):
            return False
        try:
            if path == '/api/v1/manju/follow':
                self.send_json(manju.follow(body))
                return True
            if path == '/api/v1/manju/unfollow':
                self.send_json(manju.unfollow(body))
                return True
            if path == '/api/v1/manju/ack':
                self.send_json(manju.ack(body))
                return True
            if path == '/api/v1/manju/ack-all':
                self.send_json(manju.ack_all())
                return True
            if path == '/api/v1/manju/covers':
                ids = body.get('ids') if isinstance(body.get('ids'), list) else []
                self.send_json(manju.covers(ids))
                return True
            if path == '/api/v1/manju/check':
                self.send_json(manju.check())
                return True
        except manju.ManjuError as exc:
            self.send_json({'ok': False, 'error': exc.code, 'message': exc.message,
                            **exc.extra}, exc.status)
            return True
        self.send_json({'ok': False, 'error': 'not-found'}, 404)
        return True
