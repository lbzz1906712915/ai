"""管理面路由按功能域拆分：每域一个 mixin，control.Handler 多继承组合。

Windows 精简版（lite）打包时直接删掉语音识别、漫剧追更、安装包托管等模块文件，
这里按运行时形态给同名空壳，保证 Handler/分发循环在多继承时仍能找到方法名，
请求在入口白名单已经 404，不会走到这些空壳。
"""
from .. import edition

if edition.lite():
    class AsrApi:
        def _get_asr(self, parsed):
            return False

        def _post_asr(self, body):
            return False

    class ManjuApi:
        def _get_manju(self, parsed):
            return False

        def _post_manju(self, body):
            return False

    class DownloadApi:
        pass
else:
    from .asr import AsrApi
    from .manju import ManjuApi
    from .downloads import DownloadApi

from .system import SystemApi
from .media import MediaApi
from .files import FilesApi
from .logs import LogsApi
from .services import ServicesApi
from .bridge import BridgeApi
from .units import UnitsApi
from .rules import RulesApi
from .skills import SkillsApi

__all__ = [
    'AsrApi',
    'ManjuApi',
    'DownloadApi',
    'SystemApi',
    'MediaApi',
    'FilesApi',
    'LogsApi',
    'ServicesApi',
    'BridgeApi',
    'UnitsApi',
    'RulesApi',
    'SkillsApi',
]
