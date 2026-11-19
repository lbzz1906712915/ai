"""资产面：受管单元的清单、详情、动作、快照与运行记录。

这是方寸 App 与 CLI 共用的唯一入口；服务、任务、运行时不再各开一套路由。
"""

import re
import urllib.parse

from .. import units as registry

_unit_re = re.compile(r'^/api/v1/units/([^/]+)$')
_action_re = re.compile(r'^/api/v1/units/([^/]+)/actions/([a-z-]+)$')


class UnitsApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_units(self, parsed):
        if parsed.path == '/api/v1/settings':
            # 守护级开关（自动拉起）：首页保活开关的唯一入口，旧 /api/v1/services/auto-relaunch 已下线。
            from .. import runtime
            self.send_json({'ok': True, 'autoRelaunch': bool(runtime.AUTO_RELAUNCH)})
            return True
        if parsed.path == '/api/v1/units':
            query = urllib.parse.parse_qs(parsed.query)
            kind = (query.get('kind', [''])[0] or '').strip()
            owner = (query.get('owner', [''])[0] or '').strip()
            status = (query.get('status', [''])[0] or '').strip()
            items = registry.units()
            if kind:
                wanted = {k.strip() for k in kind.split(',') if k.strip()}
                items = [u for u in items if u['kind'] in wanted]
                # 常驻能力型任务（android-keepalive）随服务卡展示，不混进定时任务页；
                # 按 id 仍可查、可按 id 管。
                items = [u for u in items if not u.get('hidden')]
            if owner:
                items = [u for u in items if u.get('owner') == owner]
            if status:
                items = [u for u in items if str(u.get('status')) == status]
            self.send_json({'ok': True, 'units': items, 'count': len(items)})
            return True
        if parsed.path == '/api/v1/snapshot':
            self.send_json(registry.snapshot(android_id=self.headers.get('X-Android-ID', '')))
            return True
        if parsed.path == '/api/v1/records':
            query = urllib.parse.parse_qs(parsed.query)
            unit_id = (query.get('unit', [''])[0] or '').strip()
            limit = (query.get('limit', ['50'])[0] or '50')
            try:
                limit = int(limit)
            except ValueError:
                limit = 50
            self.send_json(registry.records(unit_id or None, limit))
            return True
        match = _unit_re.fullmatch(parsed.path.rstrip('/'))
        if match:
            unit_id = urllib.parse.unquote(match.group(1)).strip()
            item = registry.unit(unit_id)
            if item is None:
                self.send_json({'ok': False, 'error': 'unit-not-found', 'id': unit_id}, 404)
                return True
            self.send_json({'ok': True, 'unit': item})
            return True
        return False

    def _post_units(self, body):
        if self.path.rstrip('/') == '/api/v1/settings':
            from .. import proc, snapshot
            if not isinstance(body, dict) or not isinstance(body.get('autoRelaunch'), bool):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体需为 {"autoRelaunch": true|false}'}, 400)
                return True
            value = proc.set_auto_relaunch(body['autoRelaunch'])
            self.send_json({'ok': True, 'autoRelaunch': value,
                            'services': snapshot.snapshot()}, 200)
            return True
        match = _action_re.fullmatch(self.path.rstrip('/'))
        if not match:
            return False
        unit_id = urllib.parse.unquote(match.group(1)).strip()
        verb = match.group(2)
        try:
            result = registry.act(unit_id, verb, body)
        except KeyError:
            self.send_json({'ok': False, 'error': 'unit-not-found', 'id': unit_id}, 404)
            return True
        except registry.Conflict as exc:
            self.send_json({'ok': False, 'error': getattr(exc, 'code', 'conflict'),
                            'message': str(exc)}, 409)
            return True
        except PermissionError as exc:
            self.send_json({'ok': False, 'error': 'unsupported-action', 'message': str(exc)}, 400)
            return True
        except ValueError as exc:
            self.send_json({'ok': False, 'error': 'bad-request', 'message': str(exc)}, 400)
            return True
        self.send_json(result if isinstance(result, dict) else {'ok': bool(result), 'result': result})
        return True
