"""A股公告：按代码列清单，按序号或标题挑一篇读 PDF 正文。

数据源是巨潮资讯网（证监会指定披露平台，一手 PDF 原文），渠道细节在 `guard/ports/cninfo.py`。
这里只管三件事：什么时候算"没找到"、清单里每条放哪些字段、以及 `--read` 的选择规则。

对外口径与旧脚本一致：清单 `{code, name, total, announcements[]}`，单篇
`{code, title, time, pdf, content}`；找不到就抛错，由外壳转成 `{"error": ...}`。
"""
import datetime
import pathlib
import tempfile
import time

from guard.ports import cninfo


class AnnouncementNotFound(LookupError):
    """清单为空、或 `--read` 的选择器匹配不上。"""


def list_announcements(code, count=20, since=None, today=None):
    """公告清单。`since` 给了就只取该日之后（含当天，区间右端是今天）。"""
    item = cninfo.company(code)
    org_id, name = item.get('orgId'), item.get('zwjc')
    if not org_id:
        raise cninfo.CompanyNotFound(f'未找到代码 {code} 对应的公司')
    day = today or datetime.date.today().strftime('%Y-%m-%d')
    payload = cninfo.announcements(code, org_id, count=count, since=since, today=day)
    rows = []
    for a in payload.get('announcements') or []:
        rows.append({
            'title': a.get('announcementTitle'),
            'time': time.strftime('%Y-%m-%d %H:%M',
                                  time.localtime(a.get('announcementTime', 0) / 1000)),
            'adjunctUrl': a.get('adjunctUrl'),
            'adjunctSize': a.get('adjunctSize'),
            'type': a.get('announcementTypeName'),
        })
    return {'code': code, 'name': name,
            'total': payload.get('totalAnnouncement'), 'announcements': rows}


def pick(rows, selector):
    """按选择器取一条：纯数字是 1 起序号，其余按标题或 PDF 地址模糊匹配。"""
    text = str(selector)
    if text.isdigit():
        n = int(text)
        if 1 <= n <= len(rows):
            return rows[n - 1]
        raise AnnouncementNotFound(f'未找到匹配的公告: {selector}（清单只有 {len(rows)} 条）')
    for row in rows:
        if text in (row.get('title') or '') or text in str(row.get('adjunctUrl') or ''):
            return row
    raise AnnouncementNotFound(f'未找到匹配的公告: {selector}')


def read_announcement(code, selector, count=20, since=None, out_dir=None):
    """下载并抽出指定公告的正文。

    先拉清单再选（旧实现就是这样，选择器依赖清单里的标题），PDF 存到 `out_dir`，
    不传就落到临时目录——它是中间产物，正文已经抽出来返回了。
    """
    listing = list_announcements(code, count=count, since=since)
    target = pick(listing['announcements'], selector)
    folder = pathlib.Path(out_dir) if out_dir else pathlib.Path(tempfile.mkdtemp(prefix='guard-ann-'))
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f'ann_{code}_{int(time.time())}.pdf'
    path = cninfo.download(target['adjunctUrl'], dest)
    return {'code': code, 'title': target['title'], 'time': target['time'],
            'pdf': path, 'content': cninfo.pdf_text(path)}
