"""巨潮资讯网（证监会指定法定信息披露平台）：公司标识、公告清单、公告 PDF 正文。

三件事都只有一颗入口，别的脚本不自己拼 URL：

- `company(code)`：代码 → 公司标识与简称。公告接口要的是内部 `orgId`，不是股票代码；
- `announcements(...)`：某公司的公告列表（标题/时间/PDF 相对地址/分类）；
- `pdf_text(path)`：把下好的 PDF 抽出正文（缺 pypdf 时返回一句提示，不当成失败）。

巨潮的写接口是表单 POST，`http.fetch` 传 dict 就是这个语义；Referer 必须带，否则被风控挡。
"""
import json
import urllib.parse

from guard.ports import http

BASE = 'http://www.cninfo.com.cn'
REFERER = 'http://www.cninfo.com.cn/'
STATIC = 'http://static.cninfo.com.cn/'


class CompanyNotFound(LookupError):
    """搜不到这家公司。调用方原样告诉用户，不当成网络错误。"""


def _json(text, url):
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise http.FetchError('bad_payload', f'不是合法 JSON：{exc.msg}（前 80 字：{text[:80]!r}）', url)


def company(code):
    """按股票代码查公司标识。先精确匹配 `code` 字段，匹配不上退回第一条（旧口径）。"""
    url = f'{BASE}/new/information/topSearch/query'
    items = _json(http.fetch(url, data={'keyWord': code, 'maxNum': 10}, referer=REFERER,
                             timeout=20), url)
    if not isinstance(items, list) or not items:
        raise CompanyNotFound(f'未找到代码 {code} 对应的公司')
    for item in items:
        if item.get('code') == code:
            return item
    return items[0]


def announcements(code, org_id, count=20, since=None, today=None):
    """公告列表原始 JSON。

    请求体按旧实现逐字拼（`stock=代码,orgId` 里的逗号必须编码成 `%2C`、`seDate` 里的波浪号
    保持原样），不用 `urlencode` 重新编码，免得某个字符变了被服务端判成非法参数。
    `column` 区分沪市/深市：6/9 开头算沪市。
    """
    column = 'sse' if str(code).startswith(('6', '9')) else 'szse'
    se_date = f'{since}~{today}' if since else ''
    body = (f'pageNum=1&pageSize={count}&column={column}&tabName=fulltext&plate='
            f'&stock={code}%2C{org_id}&searchkey=&secid=&category=&trade='
            f'&seDate={urllib.parse.quote(se_date, safe="~")}&sortName=&sortType=&isHLtitle=true')
    url = f'{BASE}/new/hisAnnouncement/query'
    return _json(http.fetch(url, data=body, referer=REFERER, timeout=20), url)


def download(pdf_url, dest):
    """把公告 PDF 存到本地，返回路径。相对地址自动补 `static.cninfo.com.cn`。"""
    url = pdf_url if str(pdf_url).startswith('http') else f'{STATIC}{str(pdf_url).lstrip("/")}'
    raw = http.fetch_bytes(url, referer=REFERER, timeout=30)
    dest = str(dest)
    with open(dest, 'wb') as fh:
        fh.write(raw)
    return dest


def pdf_text(path):
    """抽出 PDF 全文。没装 pypdf 不算错误——文件已经下好了，告诉调用方怎么读。"""
    try:
        from pypdf import PdfReader
    except ImportError:
        return f'[需要 pypdf 才能提取正文，已下载 PDF 到 {path}]'
    reader = PdfReader(str(path))
    return '\n'.join((page.extract_text() or '') for page in reader.pages)
