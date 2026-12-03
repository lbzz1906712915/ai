"""技能域：OpenCode 自带技能与资产技能库的清单与正文（App「技能」页）。

清单一条路由、正文一条路由；分组与取数在 skills 模块里，这里只做参数与转发。
正文按技能名单取：清单里只放名字与描述，点开某个技能才走 `/api/v1/skills/{name}`。
"""

import urllib.parse

from .. import skills


class SkillsApi:
    """本域路由 mixin：只放本域方法，组合由 control.Handler 完成。"""

    def _get_skills(self, parsed):
        if parsed.path == '/api/v1/skills':
            self.send_json(skills.listing())
            return True
        prefix = '/api/v1/skills/'
        if parsed.path.startswith(prefix):
            name = urllib.parse.unquote(parsed.path[len(prefix):]).strip('/')
            try:
                self.send_json(skills.content(name))
            except FileNotFoundError:
                self.send_json({'ok': False, 'error': 'not-found',
                                'message': f'技能不存在：{name}'}, 404)
            return True
        return False
