"""函数绘图接口：GET /plot/function → 服务端渲染的函数图（PNG，base64 data URL）。

前端（答题页弹窗、函数图工具页）只负责把 dataUrl 塞进 <img>，不再自带绘图库。
渲染与表达式白名单见 pycore.plot。
"""
from ..plot import PlotError, render
from ..util import fail


class PlotMixin:
    """绘图端点。只读、无副作用；失败走全服务统一的 fail() 响应形状。"""

    def _plot_function(self, query):
        try:
            payload, warnings = render(query)
        except PlotError as exc:
            return fail(exc.status, exc.message, error_code=exc.code)
        if warnings:
            payload["warnings"] = warnings
        return payload
