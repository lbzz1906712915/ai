"""管理面路由按功能域拆分：每域一个 mixin，control.Handler 多继承组合。

拆分只做搬家：各域方法体与单文件时代一字不差，路由顺序按域内原顺序保留，
域间路径互不重叠，因此响应形状零变化（golden 42 条形状快照兜底）。
"""

from .asr import AsrApi
from .manju import ManjuApi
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
