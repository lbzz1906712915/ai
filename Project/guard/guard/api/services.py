"""服务与排班域：隧道额度、定时任务清单与执行记录。"""

import re
import urllib.parse

from .. import frp88, schedule, tunnel

# 单个定时任务的执行情况：GET /api/v1/schedule/tasks/{id}。只匹配到尾段为止，
# 带 enabled/time/run/remove/restore 后缀的写路由由 do_POST 自己 fullmatch，不共用自己的清单。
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
