"""每日自动提交推送：把没提交的改动按顶层目录分几条提交，再推一次。

注释机械生成（目录 + 文件数 + 文件清单 + 改动统计），不调模型——AI 写注释的收益抵不上
每天一次 diff 审阅的成本，文件名本身已经说明改了什么。安全闸门全在
scripts/git/asset-sync.py：origin 归属、新增文件密钥特征、100MB 单文件上限、备份件排除。
"""
from __future__ import annotations

import json

from . import config


def run_once(logger=None):
    """跑一次 --daily；返回 {ok, result}，失败原因照抄脚本判定，不猜。"""
    from . import tools  # 延迟导入：tools 依赖面大，避免与 schedule 循环引用

    script = config.GIT_SYNC_SCRIPT
    if not script.exists():
        return {'ok': False, 'result': f'同步脚本缺失: {script}'}
    result = tools.run(config.PYTHON_BIN, [str(script), '--repos', 'ai', '--daily'],
                       config.PROJECT_ROOT, {}, 240000)
    if result.get('timedOut'):
        return {'ok': False, 'result': 'Git 每日推送超时（4 分钟）'}
    if not (result.get('stdout') or '').strip():
        return {'ok': False, 'result': (result.get('stderr') or 'Git 无输出')[:200]}
    try:
        payload = json.loads(result['stdout'])
    except ValueError:
        return {'ok': False, 'result': 'Git 返回格式无效'}
    items = payload.get('repos') or []
    item = items[0] if items else {}
    status = item.get('status')
    if status == 'pushed':
        commits = item.get('commits') or []
        files = item.get('count') or sum(c.get('files', 0) for c in commits)
        groups = '、'.join(c.get('group', '') for c in commits) or '未分组'
        return {'ok': True, 'result': f'提交 {len(commits)} 条、{files} 个文件（{groups}）并已推送'}
    if status == 'clean':
        return {'ok': True, 'result': item.get('reason') or '无改动'}
    return {'ok': False,
            'result': f'{status or "failed"}：{item.get("reason") or "未知原因"}'[:200]}
