"""东方财富股吧：板块吧列表页（HTML，正则解析）。

为什么单独一份端口：股吧返回的是网页不是 JSON，解析只有一处（`ROW_RE`），
抓取和解析都不该混进业务层——情绪面服务只该看到 [{title, read, reply, date}]。

格式脆弱性写在明处：列表页改版会让正则匹配不到，那时 `board_posts` 返回空列表，
业务层按"这个板块缺讨论维度"处理（`guba-partial` 计数 +1），不会伪造 0。
"""
import re

from guard.ports import http

BASE = 'https://guba.eastmoney.com'
REFERER = 'https://guba.eastmoney.com/'

# 一行帖子：浏览数 / 评论数 / 标题链接 / 标题 / 更新时间（MM-DD HH:MM）
ROW_RE = re.compile(
    r'<div class="read">([^<]*)</div></td><td><div class="reply">([^<]*)</div></td>'
    r'<td><div class="title"><a[^>]*href="([^"]*)"[^>]*>([^<]*)</a>'
    r'.{0,200}?<div class="update">([\d\-]+) (\d\d:\d\d)</div>', re.S)


def _num(cell):
    """列表页的数字可能是 '1.2万' 这类缩写。解析不出来就抛 ValueError（调用方丢这一行）。"""
    cell = (cell or '').strip()
    if cell.endswith('万'):
        return int(float(cell[:-1]) * 10000)
    return int(float(cell or 0))


def board_posts(board_code):
    """板块吧第一页的帖子行 → [{title, read, reply, date}]；解析不到返回 []。

    这里不做节流（`min_interval=0`）：股吧是静态页不是行情接口，90 个板块吧
    按全局 1.2 秒排队要一百多秒，会顶穿接口 120 秒超时；并发度由调用方限制。
    数字解析不出来的行直接丢——宁可少一行，也不拿 0 冒充浏览量。
    """
    try:
        html = http.fetch(f'{BASE}/list,{board_code}.html', referer=REFERER, min_interval=0)
    except http.FetchError:
        return []
    rows = []
    for m in ROW_RE.finditer(html):
        try:
            read, reply = _num(m.group(1)), _num(m.group(2))
        except ValueError:
            continue
        rows.append({'title': m.group(4).strip(), 'read': read,
                     'reply': reply, 'date': m.group(5)})
    return rows

