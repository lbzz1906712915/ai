"""系统与状态域：自述、概况、模型库、修复、设备/进程与梦境报告。"""

import os
import urllib.parse

from .. import (bai_quota, config, dreams, h5_assets, health, model_catalog, proc, repair,
               schedule, snapshot, tool_manifest, util)


def _core_count(tool_id):
    """核心坞瓦片上的即时计数；返回 None 表示这条工具没有可数的东西（App 显示 --）。

    files  = ~/AI/.tmp 下待处理的条目数（含隐藏文件，就是目录里真实的项数）；
    schedule = 当前在排班（enabled）的任务数，删除掉的不在 tasks() 里。
    """
    if tool_id == 'files':
        try:
            with os.scandir(config.TMP_DIR) as entries:
                return sum(1 for _ in entries)
        except OSError:
            return None
    if tool_id == 'schedule':
        return sum(1 for t in schedule.tasks() if t.get('enabled'))
    return None


class SystemApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_system(self, parsed):
        """本域 GET 路由；返回 True 表示已处理（含错误响应）。"""
        if parsed.path == '/api/v1/tools':
            # 登记表是静态真相；core 条目额外带一次即时 count 供首页瓦片显示数量，
            # 不写回 TOOLS，免得把运行态数据混进登记表。
            tools = []
            for t in tool_manifest.tools():
                item = dict(t)
                if item.get('core'):
                    n = _core_count(item['id'])
                    if n is not None:
                        item['count'] = n
                tools.append(item)
            self.send_json({'ok': True, 'tools': tools})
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
                tunnel_base = f'http://{config.frp_server_host()}:{config.PRACTICE_TUNNEL_PORT}'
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
        if parsed.path == '/api/v1/dreams':
            # 「梦境」页：每晚巩固班次写给用户看的报告清单（按日期倒序，不带正文）
            limit = urllib.parse.parse_qs(parsed.query).get('limit', ['60'])[0]
            try:
                limit = int(str(limit).strip() or '60')
            except ValueError:
                self.send_json({'ok': False, 'error': 'bad-limit',
                                'message': 'limit 必须是 1..400 的整数'}, 400)
                return True
            self.send_json(dreams.list_reports(limit))
            return True
        if parsed.path.startswith('/api/v1/dreams/'):
            day = urllib.parse.unquote(parsed.path[len('/api/v1/dreams/'):])
            try:
                self.send_json(dreams.read(day))
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'bad-date', 'message': str(exc)}, 400)
            except FileNotFoundError as exc:
                self.send_json({'ok': False, 'error': 'not-found', 'message': str(exc)}, 404)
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
        elif parsed.path == '/api/v1/asset-graph':
            # 神经网络页（三维资产全景）的数据源：四域骨架 + 全部资产节点与真实关系边。
            # 延迟导入：asset_graph 反过来读 control 的分组实现，顶层导入会绕成环。
            from .. import asset_graph
            query = urllib.parse.parse_qs(parsed.query)
            force = (query.get('force', ['0'])[0] or '0').lower() in ('1', 'true', 'yes')
            try:
                self.send_json(asset_graph.graph(force=force))
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'graph-unavailable', 'message': str(exc)}, 500)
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
        elif parsed.path == '/api/v1/mac/volume':
            try:
                reading = snapshot.mac_volume()
            except Exception as exc:  # noqa: BLE001 —— 明确报缺失，不拿 0 冒充
                self.send_json({'ok': False, 'error': 'volume-unavailable', 'message': str(exc)}, 502)
                return True
            if reading is None:
                self.send_json({'ok': False, 'error': 'volume-unavailable',
                                'message': '本机读不到系统音量（当前平台没有等价能力）'}, 502)
                return True
            self.send_json({'ok': True, **reading})
            return True
        elif parsed.path in ('/help', '/api/v1/help'):
            # 与 GatewayHandler._help_union 同一取法：默认一级菜单，?module= 点名取一组，?full=1 全量
            from .. import control as _control  # 延迟导入：control 在模块顶层导入了本 mixin
            query = urllib.parse.parse_qs(parsed.query)
            module = (query.get('module', [''])[0] or '').strip()
            full = (query.get('full', [''])[0] or '').strip().lower() in ('1', 'true', 'yes', 'on')
            try:
                self.send_json(_control.help_document(module or None, full=full))
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'bad-module', 'message': str(exc)}, 400)
            return True

        return False

    def _post_system(self, body):
        """本域 POST 路由；返回 True 表示已处理（含错误响应）。"""
        if self.path.rstrip('/') == '/api/v1/repair/run':
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request', 'message': '请求体要是一段 JSON，可选 model'}, 400)
                return True
            model = body.get('model')
            if model is not None and not isinstance(model, str):
                self.send_json({'ok': False, 'error': 'bad-request', 'message': 'model 必须是字符串'}, 400)
                return True
            self.send_json(repair.run(model))
            return True
        # 模型管理（守护 App「模型」页 + 外部接口）：真相源是守护侧模型库，只改守护库，
        # 不投影到任何外部应用（Goose 已于 2026-10-28 删除）。
        model_action = {'/api/v1/models/toggle': 'toggle',
                        '/api/v1/models/upsert': 'upsert',
                        '/api/v1/models/remove': 'remove'}.get(self.path.rstrip('/'))
        if model_action:
            if not isinstance(body, dict):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体要是一段 JSON'}, 400)
                return True
            try:
                if model_action == 'toggle':
                    if not isinstance(body.get('provider'), str) or not isinstance(body.get('model'), str) \
                            or not isinstance(body.get('enabled'), bool):
                        raise ValueError('请求体需为 {"provider":"...","model":"...","enabled":true|false}')
                    payload = model_catalog.set_enabled(body['provider'], body['model'], body['enabled'])
                elif model_action == 'upsert':
                    if not isinstance(body.get('provider'), str) or not isinstance(body.get('model'), str):
                        raise ValueError('请求体需含 provider 与 model；可选 name/contextWindow/maxTokens/enabled')
                    payload = model_catalog.upsert_model(
                        body['provider'], body['model'], name=body.get('name'),
                        context_window=body.get('contextWindow'), max_tokens=body.get('maxTokens'),
                        enabled=body.get('enabled'))
                elif model_action == 'remove':
                    if not isinstance(body.get('provider'), str) or not isinstance(body.get('model'), str):
                        raise ValueError('请求体需为 {"provider":"...","model":"..."}')
                    payload = model_catalog.remove_model(body['provider'], body['model'])
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'conflict', 'message': str(exc)}, 409)
                return True
            except Exception as exc:
                self.send_json({'ok': False, 'error': 'models-unavailable', 'message': str(exc)}, 502)
                return True
            self.send_json(payload)
            return True
        if self.path.rstrip('/') in ('/api/v1/quota/baseline',):
            # App 读到余额顺手补锚：只在今天还没有基线时落笔（基线的定义是当天最早一次余额，
            # 晚到的值不许覆盖更早的），已经有就原样回它。credits 非法一律不落笔。
            credits = body.get('credits') if isinstance(body, dict) else None
            self.send_json(bai_quota.anchor_from_app(credits))
            return True
        if self.path == '/api/v1/mac/processes/close':
            if body is None or not isinstance(body.get('pid'), int):
                self.send_json({'ok': False, 'error': 'bad-request', 'message': 'pid 必须是整数'}, 400)
                return True
            ok, message = proc.stop_external_pid(body['pid'])
            self.send_json({'ok': ok, 'message': message, 'pid': body['pid']}, 200 if ok else 400)
            return True
        if self.path == '/api/v1/mac/volume':
            # 音量滑条只认一个数：volume 0-100（端上可再带 muted 一起设）。
            value = body.get('volume') if isinstance(body, dict) else None
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体需为 {"volume": 0-100}'}, 400)
                return True
            muted = body.get('muted')
            if muted is not None and not isinstance(muted, bool):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': 'muted 只能是 true/false'}, 400)
                return True
            try:
                reading = snapshot.set_mac_volume(value, muted=muted)
            except PermissionError as exc:
                self.send_json({'ok': False, 'error': 'unsupported-action', 'message': str(exc)}, 400)
                return True
            except Exception as exc:  # noqa: BLE001 —— 上游失败如实回，不假装成功
                self.send_json({'ok': False, 'error': 'volume-set-failed', 'message': str(exc)}, 502)
                return True
            self.send_json({'ok': True, **(reading or {})})
            return True
        return False
