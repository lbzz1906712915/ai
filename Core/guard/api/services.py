"""服务与排班域：隧道额度、定时任务清单与执行记录、单服务启停。"""

import re
import time
import urllib.parse

from .. import bai_quota, config, frp88, log, proc, runtime, schedule, snapshot, tunnel

# 单个定时任务的执行情况：GET /api/v1/schedule/tasks/{id}。只匹配到尾段为止，
# 带 enabled/time/run/remove/restore 后缀的写路由由 _post_services 自己 fullmatch，不共用自己的清单。
_sched_detail_re = re.compile(r'^/api/v1/schedule/tasks/([^/]+)$')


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
        elif parsed.path == '/api/v1/schedule/tasks':
            # 定时任务清单（守护 App「定时任务」页）：只读排班与持久运行记录，绝不打上游
            self.send_json(schedule.tasks_payload())
            return True
        elif _sched_detail_re.fullmatch(parsed.path):
            # 单个任务的执行情况：排班状态 + 最近运行流水（守护 App 点进任务卡看的那一屏）
            job_id = _sched_detail_re.fullmatch(parsed.path).group(1)
            detail = schedule.task_detail(job_id)
            if detail is None:
                self.send_json({'ok': False, 'error': 'unknown-task',
                                'message': f'没有这个定时任务：{job_id}，可选 id 见 GET /api/v1/schedule/tasks'}, 404)
            else:
                self.send_json(detail)
            return True

        return False

    def _post_services(self, body):
        """本域 POST 路由；返回 True 表示已处理（含错误响应）。"""
        # 定时任务管理（守护 App「定时任务」页）：清单/开关/点分/立即运行/删除/恢复。
        # 任务本体是代码登记的，删不掉定义只能删排班，所以只认这五个动作；未知 id 一律 404。
        sched = re.fullmatch(r'/api/v1/schedule/tasks/([^/]+)/(enabled|time|run|remove|restore)',
                             self.path.rstrip('/'))
        if sched:
            job_id = urllib.parse.unquote(sched.group(1)).strip().lower()
            action = sched.group(2)
            if job_id not in schedule.JOBS:
                shown = job_id or '（空）'
                self.send_json({'ok': False, 'error': 'unknown-task',
                                'message': f'没有这个定时任务：{shown}，'
                                           '可选 id 见 GET /api/v1/schedule/tasks'}, 404)
                return True
            if action == 'enabled':
                if not isinstance(body, dict) or not isinstance(body.get('enabled'), bool):
                    self.send_json({'ok': False, 'error': 'bad-request',
                                    'message': '请求体需为 {"enabled": true|false}'}, 400)
                    return True
                try:
                    self.send_json({'ok': True, 'task': schedule.set_enabled(job_id, body['enabled'])})
                except ValueError as exc:
                    self.send_json({'ok': False, 'error': 'conflict', 'message': str(exc)}, 409)
                return True
            if action == 'time':
                if not isinstance(body, dict) or not isinstance(body.get('time'), str):
                    self.send_json({'ok': False, 'error': 'bad-request',
                                    'message': '请求体需为 {"time": "HH:MM"}，24 小时制'}, 400)
                    return True
                try:
                    self.send_json({'ok': True, 'task': schedule.set_time(job_id, body['time'])})
                except ValueError as exc:
                    self.send_json({'ok': False, 'error': 'conflict' if schedule.is_removed(job_id)
                                    else 'bad-request', 'message': str(exc)},
                                   409 if schedule.is_removed(job_id) else 400)
                return True
            if action == 'remove':
                self.send_json({'ok': True, 'task': schedule.remove_task(job_id)})
                return True
            if action == 'restore':
                self.send_json({'ok': True, 'task': schedule.restore_task(job_id)})
                return True
            # 自动信号（设备 App 的上线提示，body 带 auto=true）先过闸门：设备都在线
            # 或离线设备还在退避冷却时直接跳过，不跑任务、不写运行记录（2026-11-13）。
            # 用户手点「立即运行」不带 auto，永远真跑。
            if job_id == 'android_keepalive' and isinstance(body, dict) and body.get('auto'):
                need, why = schedule.keepalive_gate()
                if not need:
                    self.send_json({'ok': True, 'ran': None, 'skipped': why,
                                    'task': schedule.task(job_id)})
                    return True
            # 手动运行：与定时那一班共用任务锁，跑完回最新状态（runNow 的 HTTP 200
            # 只代表"跑完了"，成功与否看 task.lastOk——抓取失败也是有效结果，不是接口错）。
            try:
                out = schedule.run_now(job_id)
            except ValueError as exc:
                self.send_json({'ok': False, 'error': 'conflict', 'message': str(exc)}, 409)
                return True
            self.send_json({'ok': True, 'ran': job_id, 'seconds': out.get('seconds'),
                            'task': schedule.task(job_id)})
            return True
        if self.path.rstrip('/') in ('/api/v1/tunnel/checkin',):
            self.send_json(frp88.tunnel_checkin())
            return True
        # 自动拉起总开关：/api/v1/services/{id}/{operation} 之前先按整路径精确匹配，
        # 单段 auto-relaunch 不会被当成服务 id。开关真相落守护（持久化），App 只渲染。
        if self.path.rstrip('/') == '/api/v1/services/auto-relaunch':
            if not isinstance(body, dict) or not isinstance(body.get('enabled'), bool):
                self.send_json({'ok': False, 'error': 'bad-request',
                                'message': '请求体需为 {"enabled": true|false}'}, 400)
                return True
            value = proc.set_auto_relaunch(body['enabled'])
            self.send_json({'ok': True, 'autoRelaunch': value, 'services': snapshot.snapshot()}, 200)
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
        # 所有常用服务都走同一套真实进程控制，避免把 lsof 生成的运行时 ID
        # 当成 services 配置 ID，导致管理界面点击按钮返回 404。
        prefixes = ('/api/v1/discovered/', '/api/v1/services/')
        item_id, operation = None, None
        for prefix in prefixes:
            if self.path.startswith(prefix):
                rest = self.path[len(prefix):].strip('/').split('/')
                if len(rest) == 2:
                    item_id, operation = urllib.parse.unquote(rest[0]), rest[1]
                break
        if item_id is not None and item_id in config.CONTROL_IDS:
            target = config.CONTROL_IDS[item_id]
            self._target_port = config.FIXED_SERVICES[target]['port']
            if operation not in ('start', 'stop', 'restart'):
                self.send_json({'ok': False, 'error': 'unsupported-operation', 'operation': operation}, 400)
                return True
            if target in config.BUILTIN_SERVICES:
                # 内置服务（工具面）：与守护同进程，无独立生命周期，做内置化应答。
                ok, message = proc.builtin_control(operation)
                self.send_json({'ok': ok, 'id': item_id, 'target': target, 'operation': operation,
                                'managedBy': 'builtin', 'message': message, 'services': snapshot.snapshot()})
                return True
            if operation == 'stop' and runtime.AUTO_RELAUNCH:
                # 保活开启时"停住"没有意义（退出即回），直接拒绝，避免用户以为停了。
                self.send_json({'ok': False, 'error': 'auto-relaunch-enabled',
                                'message': '自动拉起开启中，服务异常断开后会在 5 秒后重试拉起一次；请先关闭首页「自动拉起」再手动停止',
                                'services': snapshot.snapshot()}, 409)
                return True
            if operation in ('stop', 'restart'):
                proc.stop_proc(target)
            if operation == 'restart':
                time.sleep(1)
            if operation in ('start', 'restart'):
                if operation == 'start':
                    # 幂等 start（App/前端的失败钩子打到这里）：进程活着就原样返回，绝不重复拉起。
                    with proc.START_LOCK:
                        current = runtime.PROCS.get(target)
                        if current is not None and current.poll() is None:
                            state = snapshot.snapshot()
                            self.send_json({'ok': True, 'id': item_id, 'target': target, 'operation': operation,
                                            'message': '进程存活，无需启动', 'services': state})
                            return True
                        proc.spawn(target)
                else:
                    proc.spawn(target)
            state = snapshot.snapshot()
            target_state = state.get('services', {}).get(target, {})
            desired = operation == 'stop' and not target_state.get('running', False)
            if operation in ('start', 'restart'):
                desired = bool(target_state.get('running', False))
            self.send_json({'ok': desired, 'id': item_id, 'target': target, 'operation': operation,
                            'services': state})
            return True
        if item_id is not None:
            self.send_json({'ok': False, 'error': 'service-not-found', 'id': item_id}, 404)
            return True
        return False
