"""安装包静态托管域（仅 full 版）：/dl/<文件名> → config.DL_ROOT。

Windows 精简版不打这个模块（见 scripts/build_dist.py 的 WIN_EXCLUDE）：
那边不托管安装包，公网只有一个入口且只服务自己。
"""
import json
import pathlib

from .. import config, snapshot


class DownloadApi:
    """本域路由 mixin：只放 /dl 两个处理入口。"""

    def _send_dl(self, path):
        """安装包静态托管：/dl/<文件名> → config.DL_ROOT 下对应文件。

        同样免设备鉴权（目录里只有构建产物，没有业务数据）；目录穿越一律拒绝。
        按附件下发，手机浏览器点链接就进下载而不是在页面里打开。
        """
        if path == '/dl/versions.json':
            # 清单里现读一次当前隧道入口：不连守护的 App（聆）在家取到清单时顺手记下，
            # 之后换节点在外也能更新。只加一个字段，不另开公开发现接口。
            self._send_versions_with_tunnel(path)
            return
        self._send_static(path, '/dl/', config.DL_ROOT, attachment=True)

    def _send_versions_with_tunnel(self, path):
        target = (pathlib.Path(config.DL_ROOT) / 'versions.json')
        if not target.is_file():
            self.send_json({'ok': False, 'error': 'not-found'}, 404)
            return
        try:
            payload = json.loads(target.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.send_json({'ok': False, 'error': 'manifest-unreadable'}, 500)
            return
        # 地址表随清单下发（2026-12-15 定）：不连守护的 App 也能拿到局域网 + 隧道两条路由，
        # 换路由器或换 frp 节点后自动跟上，App 里不再写死任何 IP。
        # tunnel 单值继续保留：老版本 App 只认它。
        tunnel_url = (f'http://{config.frp_server_host()}:'
                      f'{config.daemon_remote_port() or snapshot.DAEMON_FRP_REMOTE_PORT}/')
        payload['tunnel'] = tunnel_url.rstrip('/')
        routes = []
        lan_ip = snapshot.lan_address()
        if lan_ip:
            routes.append({'name': 'lan',
                           'baseUrl': f'http://{lan_ip}:{config.CONTROL_PORT}/',
                           'transport': 'lan', 'priority': 10})
        routes.append({'name': 'frp', 'baseUrl': tunnel_url,
                       'transport': 'frp', 'priority': 20})
        payload['routes'] = routes
        self.send_json(payload)
