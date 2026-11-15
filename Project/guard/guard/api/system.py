"""系统与状态域：自述、概况、模型库、修复与设备/进程。"""

import urllib.parse

from .. import (bai_quota, config, h5_assets, health, model_catalog, repair, snapshot, tool_manifest, util)


class SystemApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_system(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path == '/api/v1/tools':
            self.send_json({'ok': True, 'tools': tool_manifest.tools()})
            return True
        if parsed.path == '/api/v1/h5/tools':
            m = h5_assets.manifest()
            self.send_json({'ok': True, 'items': m['items'], 'shared': m['shared']})
            return True
        if parsed.path in (config.WELL_KNOWN_PATH, *config.WELL_KNOWN_COMPAT_PATHS, '/api/v1/discovery'):
            service = urllib.parse.parse_qs(parsed.query).get('service', ['gateway'])[0].lower()
            if service == 'harness':
                service = 'gateway'   # 旧别名：harness 指的就是守护网关自身
            if service not in ('gateway', 'practice'):
                self.send_json({'ok': False, 'error': 'unsupported-service', 'service': service}, 400)
                return
            if service == 'practice':
                host = snapshot.lan_address()
                port = config.PRACTICE_PORT
                routes = []
                if host:
                    routes.append({'name': 'lan', 'baseUrl': f'http://{host}:{port}', 'transport': 'lan', 'priority': 10, 'healthy': False})
                # 公网入口实际由 frpc 的 13981 → 19531 提供；健康状态不能复用本机健康结果。
                tunnel_base = f'http://{config.FRP_SERVER_HOST}:{config.PRACTICE_TUNNEL_PORT}'
                routes.append({'name': 'frp', 'baseUrl': tunnel_base, 'transport': 'frp', 'priority': 20, 'healthy': False})
                # 两条路由并发探测：公网路由挂时要吃满 1.5s 超时，串行会把 /discovery 拖慢一倍。
                probed = health.probe_all([
                    ('practice', (lambda: health.healthy(f'http://127.0.0.1:{port}/api/v1/health')) if host else None),
                    ('frp', lambda: health.healthy(f'{tunnel_base}/api/v1/health')),
                ])
                for route in routes:
                    if route['name'] == 'lan':
                        route['healthy'] = probed.get('practice') is True
                    else:
                        route['healthy'] = probed.get('frp') is True
                self.send_json({'schema': 'guard.discovery.v1', 'service': 'practice', 'routes': routes, 'port': port})
            else:
                self.send_json(snapshot.daemon_discovery())
            return True
        if parsed.path == '/api/v1/overview':
            # 首页收起态摘要：只报服务/设备存活计数，不跑健康探测、不读进程清单
            self.send_json(snapshot.overview())
            return True
        elif parsed.path == '/api/v1/providers/credentials':
            # 额度页密钥仓库：App 首次进页面取一次，之后各家供应商接口由手机自己直连（守护不再代跑、不再缓存）
            self.send_json(snapshot.provider_credentials())
            return True
        elif parsed.path == '/api/v1/quota/baseline':
            # b.ai 今日消耗的差值基准（当天 0 点那一班记的余额）；今天还没有基线时 date/credits 为 null
            self.send_json(bai_quota.baseline())
            return True
        elif parsed.path == '/api/v1/repair/models':
            try:
                self.send_json(repair.models())
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'repair-models-unavailable', 'message': str(exc)}, 502)
            return True
        elif parsed.path == '/api/v1/models':
            try:
                self.send_json(model_catalog.list_models())
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'models-unavailable', 'message': str(exc)}, 502)
            return True
        elif parsed.path == '/api/v1/mac/processes':
            self.send_json({'ok': True, 'processes': snapshot.mac_processes(), 'apps': snapshot.mac_apps(), 'updatedAt': util.now_iso_utc()})
            return True
        elif parsed.path in ('/help', '/api/v1/help'):
            self.send_json(control_help())
            return True
        elif parsed.path in ('/', '/status', '/api/status'):
            # '/health' 别名已摘除：经 8888 网关时 /health 一律是工具面心跳（GatewayHandler
            # 先截），管理面再保留同名分支只会造成"同一路径两种语义"的死码（2026-09-14 审计）。
            # 设备卡数据随请求头走：X-Android-ID 命中已知令牌的设备标 self（本机），
            # 并把收到的令牌原样回显（androidId），App 侧可核对实际在用的身份。
            self.send_json(snapshot.snapshot(android_id=self.headers.get('X-Android-ID', '')))
            return True

        return False
