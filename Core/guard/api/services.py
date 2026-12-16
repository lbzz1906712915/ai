"""服务域：隧道额度与守护托管服务的整组重启。

单服务启停、定时任务管理、自动拉起开关都已收进资产面（/api/v1/units、/api/v1/settings），
这里只留隧道与「全部重启」两件事；旧 /api/v1/services/*、/api/v1/schedule/tasks* 已删除。
"""

import urllib.parse

from .. import config, frp88, log, proc, snapshot, tunnel_access


class ServicesApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_services(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path in ('/api/v1/tunnel/quota',):
            self.send_json(frp88.tunnel_quota())
            return True
        elif parsed.path in ('/api/v1/tunnel/overview',):
            force = urllib.parse.parse_qs(parsed.query).get('refresh', ['0'])[0] in ('1', 'true', 'yes')
            self.send_json(frp88.tunnel_overview(force=force))
            return True

        return False

    def _post_services(self, body):
        """本域 POST 路由；返回 True 表示已处理（含错误响应）。"""
        if self.path.rstrip('/') in ('/api/v1/tunnel/checkin',):
            self.send_json(frp88.tunnel_checkin())
            return True
        if self.path.rstrip('/') in ('/api/v1/tunnel/route',):
            method = str((body or {}).get('method') or '').strip().upper()
            path = str((body or {}).get('path') or '').strip()
            flag = (body or {}).get('allowed')
            if not method or not path or not isinstance(flag, bool):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '要 {method, path, allowed:true|false}'}, 400)
                return True
            try:
                state = tunnel_access.set_route(method, path, flag)
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'bad-request', 'message': str(exc)}, 400)
                return True
            self.send_json({'ok': True, 'key': f'{method} {path}', **state})
            return True
        if self.path in ('/restart', '/api/restart'):
            # 这里只重启守护自己拥有的业务服务。
            # 停/起名单必须同为 MANAGED_SERVICES：旧写法硬编码三个名字，某服务停了不会
            # 被这里重新拉起（HELP 却承诺"重启全部服务"，2026-09-14 审计）。
            proc.stop_all()
            for n in config.MANAGED_SERVICES:
                try:
                    proc.spawn(n)
                except Exception as exc:
                    # 单服务起不来不能把整个重启请求炸成 500；监督线程会退避重试。
                    log.get_logger().error(f'{n} 重启拉起失败: {exc}')
            self.send_json(snapshot.snapshot())
            return True
        return False
