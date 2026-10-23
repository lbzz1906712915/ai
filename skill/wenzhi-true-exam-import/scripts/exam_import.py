# coding: utf-8
"""军队文职真题导入唯一执行链（渲染 → 视觉转录 → 解析取答案 → 闸门 → Practice 导入回读）。

视觉通道从正式配置（~/.dsh/config-vault.json 的 llm.providers）动态取得并用图片实测
选出真正能读图的模型；不写死任何模型名或密钥。可用 DSH_VISION_PROVIDER /
DSH_VISION_MODEL 显式指定（仍会做一次最小实测防配错）。

用法:
  exam_import.py probe [--force]                     实测并缓存视觉通道
  exam_import.py render <workdir> <原卷.pdf> <解析.pdf>   整卷渲染为 PNG
  exam_import.py transcribe <workdir> <subject>      视觉转录题面（跳过已有页）
  exam_import.py answers <workdir>                   转录解析页答案
  exam_import.py fill <workdir>                      缺答案题双页专项补字母
  exam_import.py build <workdir> <subject> <year>    合并+质量闸门 → payload_<year>.json
  exam_import.py import <workdir> [--validate-only] [--delete-exam <pdf>]
                                                     validate→import→detail 回读
  exam_import.py explain <workdir> <解析.pdf> --set-id <set-id>
                                                     给已入库题集补解析（只写解析字段，
                                                     逐题以文字层/视觉/题库正解三方校验）

workdir 为相对 ai/.tmp 的目录名或绝对路径；subject 取 topics.json 的键（math1/public）。
本脚本不写 Practice 数据库，唯一写入口是 Practice HTTP validate/import/questions PUT。
"""
import argparse
import base64
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.join(os.path.expanduser('~'),
                    'Library/Application Support/DeepSeekHarness/ai/.tmp')
SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
TOPICS_FILE = os.path.join(SKILL_DIR, 'topics.json')
SWIFT_SRC = os.path.join(SKILL_DIR, 'pdfpage.swift')
TOOLS = os.path.join(ROOT, 'pdfpage')
VAULT = os.path.expanduser('~/.dsh/config-vault.json')
CHANNEL_CACHE = os.path.join(ROOT, 'vision_channel.json')
PRACTICE = 'http://127.0.0.1:19531/api/v1/practice'

EXAM_PROMPT = (
    '这是军队文职《{label}》试卷第{n}页（扫描件，含公式）。逐题转录，公式一律写成 LaTeX 并用 $ 包裹；'
    '只有卷面明确标注“多项选择题/多选题”时才在 stem 开头写“（多选题）”，否则不要加。'
    '页眉、页脚、页码和章节标题（如“二、单项选择题。根据题目要求，在四个选项中选出一个最恰当的答案。”）都不要输出，'
    '章节标题若与题干同列，只保留题干。'
    '输出严格 JSON（无代码围栏）：{"meta":{"total_score":"","time":"","question_count":""},"items":'
    '[{"no":题号,"stem":"...","options":["A项","B项","C项","D项"],"topic":"从这些考点里选一个：{topics}（没有题就省略）}]}。'
    '本页开头若是上一题未完的续文（题干或选项延续），该项 no 写 0，能识别的续选项按顺序放 options。'
)
ANS_PROMPT = (
    '这是军队文职试卷答案解析第{n}页。输出严格 JSON（无代码围栏）：'
    '{"answers":[{"no":题号,"answer":"A","explanation":"简短解析（1-2句），公式写成 $LaTeX$"}]}。'
    '答案可能以“1．A”或列表出现；没有解析的题 explanation 给空字符串；页眉页脚不要输出。'
)
BATCH_EXAM_PROMPT = (
    '这是军队文职《{label}》试卷的连续{count}页（第{p1}页到第{p2}页，扫描件含公式），每张图前有页码标注。'
    '逐页逐题转录，公式一律写成 LaTeX 并用 $ 包裹；只有卷面明确标注“多项选择题/多选题”才在 stem 开头写'
    '“（多选题）”，否则不要加；页眉页脚页码和章节标题（如“二、单项选择题。……”）都不要输出。'
    '输出严格 JSON（无代码围栏）：{"pages":[{"page":页号,"meta":{"total_score":"","time":"","question_count":""},'
    '"items":[{"no":题号,"stem":"...","options":["A项","B项","C项","D项"],'
    '"topic":"从这些考点里选一个：{topics}（没有题就省略）"}]}]}。'
    'pages 数与图数一致且按页码升序；页首若是上一题续文该项 no 写 0。'
)
BATCH_ANS_PROMPT = (
    '这是军队文职试卷答案解析的连续{count}页（第{p1}页到第{p2}页），每张图前有页码标注。'
    '输出严格 JSON（无代码围栏）：{"pages":[{"page":页号,"answers":[{"no":题号,"answer":"A",'
    '"explanation":"简短解析（1-2句），公式写成 $LaTeX$"}]}]}。'
    'pages 数与图数一致且按页码升序；答案可能以“1．A”或列表出现，没有解析的 explanation 给空字符串，页眉页脚不输出。'
)
FILL_PROMPT = (
    '这是试卷答案解析的两页截图（第{p1}页和第{p2}页），第{no}题的解析可能跨页。'
    '找到第{no}题，【答案】后面的选项字母是哪个？只输出一个字母，如 A。'
)

WORKDIR = None  # 由 main 设置


def path(name, mkdir=True):
    if mkdir:
        os.makedirs(WORKDIR, exist_ok=True)
    return os.path.join(WORKDIR, name)


def subject_data(key):
    data = json.load(open(TOPICS_FILE, encoding='utf-8'))
    if key not in data:
        raise SystemExit(f'unknown subject {key!r}, choices: {sorted(data)}')
    return data[key]


# ---------- 视觉通道：正式配置动态解析 + 图片实测 ----------

def _providers():
    vault = json.load(open(VAULT, encoding='utf-8'))
    out = []
    for p in vault.get('llm', {}).get('providers', []):
        env = p.get('apiKeyEnv') or ''
        key = os.environ.get(env) or p.get('apiKey')
        models = [m.get('id') for m in p.get('models', [])
                  if m.get('id') and m.get('enabled', True)]
        if key and p.get('baseURL') and models:
            out.append({'env': env, 'baseURL': p['baseURL'], 'key': key, 'models': models})
    if not out:
        raise SystemExit(f'no usable providers in {VAULT} (need baseURL + apiKey + models)')
    return out


CHANNEL_CFG = os.path.join(SKILL_DIR, 'vision_channel.json')


def channel_cfg():
    if os.path.exists(CHANNEL_CFG):
        return json.load(open(CHANNEL_CFG, encoding='utf-8'))
    return {}


def _cfg_sig():
    provs = _providers()
    raw = json.dumps(channel_cfg(), sort_keys=True, ensure_ascii=False) +         '|'.join(f"{p['env']}@{p['baseURL']}" for p in provs)
    import hashlib
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _candidates():
    cfg = channel_cfg()
    provs = _providers()
    deny = set(cfg.get('deny_provider_env', []))
    pm = os.environ.get('DSH_VISION_MODEL')
    pp = os.environ.get('DSH_VISION_PROVIDER')
    if pm:  # 环境变量是最高优先级的操作员覆盖，绕过偏好与禁用
        sel = [p for p in provs if not pp or p['env'] == pp] or provs
        return [(p, pm, {}) for p in sel if pm in p['models']] or [(sel[0], pm, {})]
    out, seen = [], set()
    for it in cfg.get('prefer', []):  # 配置偏好的通道（可带请求 extra 载荷）
        for p in provs:
            if it.get('provider_env') and p['env'] != it['provider_env']:
                continue
            if p['env'] in deny:
                continue
            key = (p['env'], it['model'])
            if key not in seen:
                out.append((p, it['model'], dict(it.get('extra') or {})))
                seen.add(key)
    for p in provs:  # 其余通道作实测备选
        if p['env'] in deny:
            continue
        for m in p['models']:
            if (p['env'], m) not in seen:
                out.append((p, m, {}))
                seen.add((p['env'], m))
    return out


def _chat(chan, prompt, images, max_tokens=600, markers=None):
    content = [{'type': 'text', 'text': prompt}]
    for i, im in enumerate(images):
        if markers:
            content.append({'type': 'text', 'text': markers[i]})
        img = base64.b64encode(_upload_bytes(im)).decode()
        content.append({'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + img}})
    body = {'model': chan['model'], 'max_tokens': max_tokens,
            'messages': [{'role': 'user', 'content': content}]}
    body.update(chan.get('extra') or {})
    req = urllib.request.Request(chan['baseURL'].rstrip('/') + '/chat/completions',
                                 data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json',
                                          'Authorization': 'Bearer ' + chan['key']})
    r = json.load(urllib.request.urlopen(req, timeout=300))
    return r['choices'][0]['message']['content'].strip()


def _probe_image():
    """生成两张小测试图：读字 + LaTeX 转录倾向。"""
    from PIL import Image, ImageDraw, ImageFont
    d = os.path.join(ROOT, 'probe_assets')
    os.makedirs(d, exist_ok=True)
    try:
        font = ImageFont.truetype('/System/Library/Fonts/Supplemental/Courier New.ttf', 30)
    except Exception:  # noqa: BLE001
        font = ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc', 30)
    a = Image.new('RGB', (340, 80), 'white')
    ImageDraw.Draw(a).text((12, 20), 'RED42', fill='black', font=font)
    pa = os.path.join(d, 'probe_text.png')
    a.save(pa)
    b = Image.new('RGB', (560, 80), 'white')
    ImageDraw.Draw(b).text((10, 22), '\\int_0^1 x^2 dx = 1/3', fill='black', font=font)
    pb = os.path.join(d, 'probe_latex.png')
    b.save(pb)
    return pa, pb


def probe_channel(force=False):
    sig = _cfg_sig()
    if not force and os.path.exists(CHANNEL_CACHE):
        try:
            c = json.load(open(CHANNEL_CACHE, encoding='utf-8'))
            if time.time() - c.get('ts', 0) < 7 * 86400 and c.get('cfg_sig') == sig:
                for p in _providers():
                    if p['baseURL'] == c['baseURL']:
                        c['key'] = p['key']
                        return c
        except Exception:  # noqa: BLE001
            pass
    cfg = channel_cfg()
    caps = cfg.get('probe_max_tokens', {})
    mt_read, mt_latex = int(caps.get('read', 800)), int(caps.get('latex', 800))
    pa, pb = _probe_image()
    tried = []
    for p, model, extra in _candidates():
        chan = {'baseURL': p['baseURL'], 'key': p['key'], 'model': model,
                'env': p['env'], 'extra': dict(extra)}
        if extra:  # 先按配置载荷实测；上游拒绝则去掉 extra 复试该模型
            try:
                r1 = _chat(chan, '只原样输出图片里的词，不要解释。', [pa], max_tokens=mt_read)
            except urllib.error.HTTPError as e:
                if getattr(e, 'code', None) == 400:
                    chan['extra'] = {}
                    print('extra payload rejected by upstream, retrying without:', model, flush=True)
                else:
                    tried.append(f'{model}@{p["env"]}: {e}')
                    continue
            except Exception as e:  # noqa: BLE001
                tried.append(f'{model}@{p["env"]}: {e}')
                continue
        else:
            try:
                r1 = _chat(chan, '只原样输出图片里的词，不要解释。', [pa], max_tokens=mt_read)
            except Exception as e:  # noqa: BLE001
                tried.append(f'{model}@{p["env"]}: {e}')
                continue
        if 'red42' not in r1.lower():
            tried.append(f'{model}@{p["env"]}:read={r1[:20]!r}')
            continue
        try:
            r2 = _chat(chan, '把图中公式原样转成 LaTeX，只输出 LaTeX。', [pb], max_tokens=mt_latex)
        except Exception as e:  # noqa: BLE001
            tried.append(f'{model}@{p["env"]}: {e}')
            continue
        if '\\int' not in r2 and 'int_' not in r2:
            tried.append(f'{model}@{p["env"]}: latex={r2[:30]!r}')
            continue
        out = {'baseURL': p['baseURL'], 'env': p['env'], 'model': model,
               'extra': chan.get('extra') or {}, 'cfg_sig': sig,
               'ts': time.time(), 'passed': ['read', 'latex']}
        json.dump(out, open(CHANNEL_CACHE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('VISION CHANNEL PASS:', model, 'via', p['env'], '@', p['baseURL'],
              'extra=', out['extra'] or '(none)')
        return chan
    raise SystemExit('no vision-capable channel passed probe:\n  ' + '\n  '.join(tried) +
                     '\nfix config-vault providers or set DSH_VISION_PROVIDER/DSH_VISION_MODEL')


_CHANNEL = {'v': None}


def channel():
    if _CHANNEL['v'] is None:
        _CHANNEL['v'] = probe_channel()
    return _CHANNEL['v']


def channel_reset():
    if os.path.exists(CHANNEL_CACHE):
        os.remove(CHANNEL_CACHE)
    _CHANNEL['v'] = probe_channel(force=True)


def _upload_bytes(p):
    """统一先转 JPEG（q88）：整页 PNG 直传超限会被 API 以 400 read request body failed 拒掉。"""
    if p.lower().endswith(('.jpg', '.jpeg')):
        return open(p, 'rb').read()
    jp = p.rsplit('.', 1)[0] + '.jpg'
    if not os.path.exists(jp) or os.path.getmtime(jp) < os.path.getmtime(p):
        from PIL import Image
        Image.open(p).convert('RGB').save(jp, 'JPEG', quality=88, optimize=True)
        print('jpeg-converted', os.path.basename(jp), os.path.getsize(jp), flush=True)
    return open(jp, 'rb').read()


def vision(png, prompt, out_txt, max_tokens=6000, images=None):
    if os.path.exists(out_txt):
        return open(out_txt, encoding='utf-8').read()
    imgs = images or [png]
    last, reprob = None, False
    for attempt in range(6):
        if attempt == 3 and not reprob:  # 通道整体失败：换通道重测一次
            reprob = True
            channel_reset()
            print('vision channel re-probed', flush=True)
        try:
            txt = _chat(channel(), prompt, imgs, max_tokens=max_tokens)
            open(out_txt, 'w', encoding='utf-8').write(txt)
            print('vision ok', os.path.basename(out_txt), len(txt), flush=True)
            return txt
        except Exception as e:  # noqa: BLE001
            body_txt = e.read().decode()[:300] if hasattr(e, 'read') else ''
            last = f'{e} {body_txt}'
            print('vision retry', os.path.basename(out_txt), last, flush=True)
            time.sleep(5 * (attempt + 1))
    raise SystemExit(f'vision fail {out_txt}: {last}')


# ---------- 渲染 ----------

def render(pdf, prefix):
    if not os.path.exists(TOOLS):
        r = subprocess.run(['swiftc', '-O', SWIFT_SRC, '-o', TOOLS],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise SystemExit(f'pdfpage compile failed: {r.stderr[-500:]}')
        print('pdfpage compiled', flush=True)
    p = 1
    while p <= 80:
        png = path(f'{prefix}_p{p:02d}.png')
        if os.path.exists(png):
            p += 1
            continue
        r = subprocess.run([TOOLS, pdf, str(p), png], capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            break
        print('rendered', prefix, p, flush=True)
        p += 1
    return p - 1


def count_prefix(prefix):
    n = 0
    while os.path.exists(path(f'{prefix}_p{n + 1:02d}.png', mkdir=False)):
        n += 1
    return n


# ---------- 转录 JSON 解析（含 LaTeX 转义感知修复） ----------

def _fix_json_escapes(text):
    """修复模型输出 JSON 里被写成单反斜杠的 LaTeX：
    字符串内无效转义补成 \\X；合法首字母但后随字母（\\times/\\theta 等）按 LaTeX 双写；
    意图换行/制表的 \\n、\\t 后非字母时保持原样。"""
    out = []
    i, n, in_str = 0, len(text), False
    valid = set('"\\/bfnrtu')
    while i < n:
        c = text[i]
        if not in_str:
            out.append(c)
            if c == '"':
                in_str = True
            i += 1
            continue
        if c == '"':
            out.append(c); in_str = False; i += 1; continue
        if c == '\\':
            nxt = text[i + 1] if i + 1 < n else ''
            if nxt in ('\\', '"', '/'):
                out.append(c + nxt); i += 2; continue
            if nxt == 'u':
                hex4 = text[i + 2:i + 6]
                if len(hex4) == 4 and re.fullmatch(r'[0-9a-fA-F]{4}', hex4):
                    out.append(text[i:i + 6]); i += 6; continue
                out.append('\\\\'); i += 1; continue
            if nxt in ('b', 'f', 'n', 'r', 't'):
                after = text[i + 2] if i + 2 < n else ''
                if after.isalpha():
                    out.append('\\\\'); i += 1; continue  # LaTeX 命令，双写后按普通字符处理
                out.append(c + nxt); i += 2; continue       # 意图控制字符，保持
            if nxt in valid:
                out.append(c + nxt); i += 2; continue
            out.append('\\\\'); i += 1; continue         # 无效转义 -> 补一个反斜杠
        out.append(c); i += 1
    return ''.join(out)


def _decode(raw, name):
    raw = raw.strip()
    m = re.search(r'```(?:json)?\s*(.*?)```', raw, re.S)
    if m:
        raw = m.group(1).strip()
    try:
        d = json.loads(raw)
    except Exception as e:  # noqa: BLE001
        try:
            d = json.loads(_fix_json_escapes(raw))
            print('repaired escapes in', name, flush=True)
        except Exception as e2:  # noqa: BLE001
            return None, f'{name}: {e} (repair failed: {e2})'
    if not isinstance(d, dict):
        return None, f'{name}: not dict'
    return d, None


def load_items(p):
    if not os.path.exists(p):
        return None, f'{p} missing'
    return _decode(open(p, encoding='utf-8').read(), os.path.basename(p))


# ---------- 各阶段 ----------

def cmd_render(args):
    e = render(args.exam, 'exam')
    a = render(args.ans, 'ans')
    start = max(1, int(args.ans_start or 1))
    if start > a:
        raise SystemExit(f'--ans-start {start} > ans pages {a}')
    json.dump({'exam_pdf': os.path.abspath(args.exam), 'ans_pdf': os.path.abspath(args.ans),
               'ans_start': start}, open(path('source.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('DONE render exam', e, 'ans', a, 'ans_start', start)


def _topics_str(sdata):
    groups = ([s['topics'] for s in sdata.get('subjects', {}).values()]
              if 'subjects' in sdata else [sdata['topics']])
    return '/'.join(t for grp in groups for t in grp)


def _chunks(lst, n):
    return [lst[i:i + n] for i in range(0, len(lst), n)]


def _batch_size():
    try:
        return max(1, int(channel_cfg().get('batch', 2) or 1))
    except Exception:  # noqa: BLE001
        return 2


def _vision_chunk(chunk, prompt, kind, per_page_prompt):
    """chunk: [(page, png, out)]。先按批量请求一次，解码缺页时回退单页调用。"""
    todo = [e for e in chunk if not os.path.exists(e[2])]
    if not todo:
        return
    tag = ','.join(str(e[0]) for e in todo)
    try:
        txt = _chat(channel(), prompt, [e[1] for e in todo],
                    max_tokens=6000 + 5000 * len(todo),
                    markers=['【第%s页】' % e[0] for e in todo])
        d, err = _decode(txt, 'batch:' + tag)
        pages = {}
        if not err and isinstance(d.get('pages'), list):
            for pg in d['pages']:
                try:
                    pages[int(pg.get('page'))] = pg
                except Exception:  # noqa: BLE001
                    continue
        done = 0
        for pn, _img, out in todo:
            pg = pages.get(pn)
            if pg is None:
                continue
            payload = ({'meta': pg.get('meta', {}), 'items': pg.get('items', [])}
                       if kind == 'exam' else {'answers': pg.get('answers', [])})
            json.dump(payload, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            done += 1
        print('batch', kind, '[' + tag + ']', 'wrote', done, '/', len(todo), flush=True)
        if not done and err:
            print('batch decode failed, single-page fallback:', err, flush=True)
    except Exception as e:  # noqa: BLE001
        body_txt = e.read().decode()[:300] if hasattr(e, 'read') else ''
        print('batch request failed, single-page fallback:', e, body_txt, flush=True)
    for pn, img, out in todo:
        if not os.path.exists(out):
            vision(img, per_page_prompt(pn), out)


def _exam_run_ended():
    """试卷段在题号重开处结束（卷内自带解析页之前的页才转录）。"""
    last = 0
    for p in range(1, count_prefix('exam') + 1):
        f = path(f'exam_p{p:02d}.txt', mkdir=False)
        if not os.path.exists(f):
            return False
        d, err = load_items(f)
        if err or not d:
            return False
        for it in d.get('items', []):
            raw_no = it.get('no')
            try:
                _rn = int(str(raw_no).strip())
            except (TypeError, ValueError):
                _rn = 0
            if _rn in (0, None) or raw_no is None:
                continue
            no = int(raw_no)
            if no == 1 and last >= 50:
                return True
            if no > last:
                last = no
    return False


def _transcribe_stream(subject):
    sdata = subject_data(subject)
    topics = _topics_str(sdata)
    total = count_prefix('exam')
    if not total:
        raise SystemExit('no exam_p*.png found in workdir — run render first')
    missing = [(p, path(f'exam_p{p:02d}.png'), path(f'exam_p{p:02d}.txt'))
               for p in range(1, total + 1)
               if not os.path.exists(path(f'exam_p{p:02d}.txt', mkdir=False))]

    def per_page(n):
        return (EXAM_PROMPT.replace('{n}', str(n)).replace('{topics}', topics)
                .replace('{label}', sdata['label']))

    stopped = None
    for chk in _chunks(missing, _batch_size()):
        prompt = (BATCH_EXAM_PROMPT.replace('{label}', sdata['label'])
                  .replace('{topics}', topics).replace('{count}', str(len(chk)))
                  .replace('{p1}', str(chk[0][0])).replace('{p2}', str(chk[-1][0])))
        _vision_chunk(chk, prompt, 'exam', per_page)
        if _exam_run_ended():
            stopped = chk[-1][0]
            break
    done = sum(1 for p in range(1, total + 1)
               if os.path.exists(path(f'exam_p{p:02d}.txt', mkdir=False)))
    print('DONE transcribe:', done, 'pages' +
          (f'; question section ended by p{stopped}, rest skipped (卷内解析段不转录)' if stopped else ''),
          flush=True)
    return stopped is not None


def _answers_stream(pages=None):
    """转录解析页图；pages 给定时只转录这些页（省视觉消耗）。"""
    total = count_prefix('ans')
    if not total:
        raise SystemExit('no ans_p*.png found in workdir — run render first')
    start = 1
    sf = path('source.json', mkdir=False)
    if os.path.exists(sf):
        try:
            start = int(json.load(open(sf, encoding='utf-8')).get('ans_start') or 1)
        except Exception:  # noqa: BLE001
            start = 1
    missing = [(p, path(f'ans_p{p:02d}.png'), path(f'ans_p{p:02d}.txt'))
               for p in range(start, total + 1)
               if not os.path.exists(path(f'ans_p{p:02d}.txt', mkdir=False))]
    if pages:
        want = set(pages)
        missing = [m for m in missing if m[0] in want]

    def per_page(n):
        return ANS_PROMPT.replace('{n}', str(n))

    for chk in _chunks(missing, _batch_size()):
        prompt = (BATCH_ANS_PROMPT.replace('{count}', str(len(chk)))
                  .replace('{p1}', str(chk[0][0])).replace('{p2}', str(chk[-1][0])))
        _vision_chunk(chk, prompt, 'ans', per_page)
    done = sum(1 for p in range(start, total + 1)
               if os.path.exists(path(f'ans_p{p:02d}.txt', mkdir=False)))
    print('DONE answers:', done, 'pages (from p%02d)' % start, flush=True)


def cmd_transcribe(args):
    _transcribe_stream(args.subject)


def cmd_answers(args):
    _answers_stream()


def cmd_auto(args):
    """题面转录与答案转录双流并行，随后做缺答案并行专项抽取。"""
    channel()  # 先在主线程完成通道实测与缓存，线程内只复用
    with ThreadPoolExecutor(max_workers=2) as pool:
        fe = pool.submit(_transcribe_stream, args.subject)
        fa = pool.submit(_answers_stream)
        fe.result()
        fa.result()
    cmd_fill(args)


def collect():
    """返回 (questions有序dict, answers dict, parse_errors)。只取第一段连续题号。"""
    questions, answers, errs = {}, {}, []
    last_no, stop_page = 0, None
    for p in range(1, count_prefix('exam') + 1):
        d, err = load_items(path(f'exam_p{p:02d}.txt', mkdir=False))
        if err:
            errs.append(err)
            continue
        if stop_page:
            break
        pending = []  # 本页 no=0 续段，可能是漏读题号的完整题
        for it in d.get('items', []):
            raw_no = it.get('no')
            opts = [str(o).strip() for o in (it.get('options') or []) if str(o).strip()]
            stem = (it.get('stem') or '').strip()
            try:
                no = int(str(raw_no).strip())
            except (TypeError, ValueError):
                no = 0
            if no == 0:
                pending.append({'stem': stem, '_opts': opts,
                                'topic': (it.get('topic') or '').strip()})
                continue
            if no == 1 and last_no >= 50:
                stop_page = p  # 题号重开 -> 题目段结束（后面是卷内解析/副本）
                break
            if last_no and no == last_no:
                # 页边界重打的同一题：保留首份，欠选项时用新份升级
                old_q = questions.get(last_no)
                if old_q is not None:
                    if not old_q['stem'] and stem:
                        old_q['stem'] = stem
                    if len(old_q['_opts']) < 4 and len(opts) >= len(old_q['_opts']):
                        if stem:
                            old_q['stem'] = stem
                        old_q['_opts'] = opts
                        if (it.get('topic') or '').strip() and not old_q.get('topic'):
                            old_q['topic'] = (it.get('topic') or '').strip()
                    elif len(old_q['_opts']) < 4:
                        for o in opts:
                            if o not in old_q['_opts']:
                                old_q['_opts'].append(o)
                continue
            if last_no and no == last_no + 2 and pending:
                # 缺一个题号：若前面恰有一条带完整选项的 no=0 项，视为漏读的题号
                cand = pending[0]
                if cand['stem'] and len(cand['_opts']) >= 1:
                    missing_no = last_no + 1
                    questions[missing_no] = {'no': missing_no, **cand}
                    last_no = missing_no
                    pending = pending[1:]
            if last_no and no != last_no + 1:
                stop_page = p
                break
            if pending and last_no in questions:  # 未消费的 pending 是真续段
                tgt = questions[last_no]
                for seg in pending:
                    if seg['stem']:
                        tgt['stem'] = (tgt['stem'] + seg['stem']).strip()
                    if seg['_opts']:
                        tgt['_opts'] += seg['_opts'][: max(0, 5 - len(tgt['_opts']))]
            pending = []
            last_no = no
            questions[no] = {'no': no, 'stem': stem, '_opts': opts,
                             'topic': (it.get('topic') or '').strip()}
        if pending and not stop_page and last_no in questions:
            tgt = questions[last_no]
            for seg in pending:
                if seg['stem']:
                    tgt['stem'] = (tgt['stem'] + seg['stem']).strip()
                if seg['_opts']:
                    tgt['_opts'] += seg['_opts'][: max(0, 5 - len(tgt['_opts']))]
    ans_start = 1
    _sf = path('source.json', mkdir=False)
    if os.path.exists(_sf):
        try:
            ans_start = int(json.load(open(_sf, encoding='utf-8')).get('ans_start') or 1)
        except Exception:  # noqa: BLE001
            ans_start = 1
    for p in range(ans_start, count_prefix('ans') + 1):
        d, err = load_items(path(f'ans_p{p:02d}.txt', mkdir=False))
        if err:
            errs.append(err)
            continue
        for a in d.get('answers', []):
            try:
                no = int(a.get('no'))
            except Exception:  # noqa: BLE001
                continue
            ans = _norm_letters(a.get('answer'))  # 判断题“对/错”也归一，字母非法仅置空不丢条目
            exp = (a.get('explanation') or '').strip()
            cur = answers.get(no)
            if cur is None:
                answers[no] = {'answer': ans, 'explanation': exp}
            else:
                if not cur['answer'] and ans:
                    cur['answer'] = ans
                if not cur['explanation'] and exp:
                    cur['explanation'] = exp
    # 解析页补充转录（部分批次拆成 ans3_p*.txt），只填空不覆盖
    for f in sorted(glob.glob(path('ans3_p*.txt', mkdir=False))):
        d, err = load_items(f)
        if err:
            errs.append(err)
            continue
        for a in d.get('answers', []):
            try:
                no = int(a.get('no'))
            except Exception:  # noqa: BLE001
                continue
            ans = (a.get('answer') or '').strip().upper()
            if not re.fullmatch(r'[A-E]{1,5}', ans):
                continue
            if not answers.get(no, {}).get('answer'):
                answers.setdefault(no, {'answer': '', 'explanation': ''})
                answers[no]['answer'] = ans
                exp = (a.get('explanation') or '').strip()
                if exp and not answers[no]['explanation']:
                    answers[no]['explanation'] = exp
    # 单字母专项抽取文件：fill_NN.txt 及历史 ans4_/ans5_ 命名
    for f in sorted(glob.glob(path('fill_*.txt', mkdir=False))
                    + glob.glob(path('ans4_*.txt', mkdir=False))
                    + glob.glob(path('ans5_*.txt', mkdir=False))):
        m = re.search(r'(?:fill|ans[45])_(\d+)', f)
        v = open(f, encoding='utf-8').read().strip().upper()
        if m and re.fullmatch(r'[A-E]', v):
            no = int(m.group(1))
            if not answers.get(no, {}).get('answer'):
                answers.setdefault(no, {'answer': '', 'explanation': ''})
                answers[no]['answer'] = v

    # 收尾修复1：模型常把 “C. …/D. …” 选项行写进题干（含 no=0 续文并入的情况），
    # 按行拆回选项；选项内容自带 “A. ” 类前缀时按位校正并剥离
    def _repair_opts(qq):
        stem = qq.get('stem') or ''
        cur = list(qq.get('_opts') or [])
        keyed = {}
        for i, o in enumerate(cur):
            o = (o or '').strip()
            m = re.match(r'^([A-E])[.．、：:]\s*(.*)$', o)
            if m and m.group(2):
                keyed[m.group(1)] = m.group(2).strip()
            elif o:
                keyed.setdefault(chr(65 + i), o)
        # 题干内混入选项行（含 no=0 续文并入）：句末/换行后的“字母.”起切块
        m = re.search(r'([A-E])[.．、：:]\s*', stem)
        if m:
            block = stem[m.start():]
            entries = list(re.finditer(r'([A-E])[.．、：:]\s*', block))
            pulled = {}
            for k, em in enumerate(entries):
                end = entries[k + 1].start() if k + 1 < len(entries) else len(block)
                content = block[em.end():end].strip()
                if content:
                    pulled.setdefault(em.group(1), content)
            letters = list(pulled)
            missing = [c for c in letters if c not in keyed]
            if m.start() > 0 and (len(letters) >= 2 or (len(letters) == 1 and missing)):
                qq['stem'] = stem[:m.start()].rstrip()
                for k in letters:
                    keyed.setdefault(k, pulled[k])
        order = [k for k in sorted(keyed) if keyed[k]]
        seen, final = set(), []
        for k in order:
            norm = re.sub(r'\s+', '', keyed[k])
            if norm in seen:
                continue
            seen.add(norm)
            final.append(keyed[k])
        qq['_opts'] = final
        return qq

    for no in sorted(questions):
        _repair_opts(questions[no])
    return questions, answers, errs



def cmd_fill(args):
    """缺答案题做“解析起始页+下一页”双页专项抽取（只回一个字母），并行执行。"""
    questions, answers, _ = collect()
    missing = [n for n in sorted(questions) if not answers.get(n, {}).get('answer')]
    print('missing before fill:', missing)
    if not missing:
        print('DONE fill: nothing to do')
        return
    page_nos = {}
    for p in range(1, count_prefix('ans') + 1):
        d, err = load_items(path(f'ans_p{p:02d}.txt', mkdir=False))
        if err:
            continue
        page_nos[p] = sorted({int(a.get('no')) for a in d.get('answers', [])
                              if str(a.get('no', '')).isdigit()})

    def one(no):
        p1 = next((p for p, ns in page_nos.items() if no in ns), None)
        if p1 is None:
            cands = [p for p, ns in page_nos.items() if ns and ns[-1] >= no - 1]
            p1 = min(cands) if cands else 1
        p2 = min(p1 + 1, count_prefix('ans'))
        prompt = (FILL_PROMPT.replace('{p1}', str(p1))
                  .replace('{p2}', str(p2)).replace('{no}', str(no)))
        vision(path(f'ans_p{p1:02d}.png'), prompt, path(f'fill_{no:02d}.txt'),
               max_tokens=600, images=[path(f'ans_p{p1:02d}.png'), path(f'ans_p{p2:02d}.png')])

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(one, missing))
    _, answers2, _ = collect()
    still = [n for n in sorted(questions) if not answers2.get(n, {}).get('answer')]
    print('DONE fill; still missing:', still)


# ---------- 闸门与载荷 ----------

def normalize_topic(t, topics, aliases):
    t = (t or '').strip()
    if t in topics:
        return t
    if t in aliases:
        return aliases[t]
    cands = [k for k in topics if k == t or (len(t) >= 3 and t in k)]
    if len(cands) == 1:
        return cands[0]
    return None


def classify_keyword(no, stem, opts_text, sdata, year):
    segs = sdata['segments'].get(str(year)) or sdata['segments']['_default']
    sid = sdata['top_subject_id']
    for lo, hi, s in segs:
        if lo <= no <= hi:
            sid = s
            break
    sub = sdata['subjects'][sid]
    text = stem + ' ' + opts_text
    topic_id = sub['fallback']
    for name, words in sub['keywords'].items():
        if any(w in text for w in words):
            topic_id = sub['topics'].get(name, topic_id)
            break
    return sid, topic_id


def latex_ok(text):
    if text.count('$') % 2:
        return False, 'unbalanced $'
    for env in re.findall(r'\\begin\{(\w+\*?)\}', text):
        if text.count(f'\\begin{{{env}}}') != text.count(f'\\end{{{env}}}'):
            return False, f'env {env} mismatch'
    return True, ''


def cmd_build(args):
    sdata = subject_data(args.subject)
    year = str(args.year or '0000')
    questions, answers, errs = collect()
    gate = ['parse: ' + e for e in errs]
    if getattr(args, 'skip', ''):
        for _n in (int(x) for x in args.skip.split(',') if x.strip()):
            questions.pop(_n, None)
        answers = {k: v for k, v in answers.items() if k in questions}
    nums = sorted(questions)
    _skip = {int(x) for x in (getattr(args, 'skip', '') or '').split(',') if x.strip()}
    expect = set(range(1, (nums[-1] if nums else 0) + 1)) - _skip
    if not nums or set(nums) != expect:
        gate.append(f'questions not contiguous: {nums[:3]}..{nums[-3:] if nums else []} total={len(nums)}')
    if not (50 <= len(nums) <= 120):
        gate.append(f'count {len(nums)} out of 50-120 (按原卷实际题号核对)')
    if sdata['classification'] == 'vision':
        # 空考点按同卷相邻题继承（卷内分区连号，分区一致），只补空值不改已给考点
        last = ''
        for no in nums:
            t = (questions[no].get('topic') or '').strip()
            if t:
                last = t
            elif last:
                questions[no]['topic'] = last
        nxt = ''
        for no in reversed(nums):
            t = (questions[no].get('topic') or '').strip()
            if t:
                nxt = t
            elif nxt:
                questions[no]['topic'] = nxt
    for no in nums:
        q = questions[no]
        if len(q['_opts']) == 2:
            img_pair = all('<img' in o for o in q['_opts'])
            if not (img_pair or all(re.search(r'正确|错误', o) for o in q['_opts'])):
                gate.append(f'q{no}: 2 options but not 判断题: {q["_opts"]}')
        elif len(q['_opts']) < 4:
            gate.append(f'q{no}: only {len(q["_opts"])} options')
        if not q['stem']:
            gate.append(f'q{no}: empty stem')
        for label, text in [('stem', q['stem'])] + [(f'opt{i+1}', o) for i, o in enumerate(q['_opts'][:5])]:
            ok, why = latex_ok(text)
            if not ok:
                gate.append(f'q{no} {label}: latex {why}')
        if not re.fullmatch(r'[A-E]{1,5}', answers.get(no, {}).get('answer', '') or ''):
            gate.append(f'q{no}: answer missing/invalid: {answers.get(no, {}).get("answer")!r}')
        if sdata['classification'] == 'vision':
            nt = normalize_topic(q['topic'], sdata['topics'], sdata.get('topic_aliases', {}))
            if not nt:
                gate.append(f'q{no}: unknown topic {q["topic"]!r}')
            q['_subject'], q['_topic'] = sdata['topics'][nt] if nt else (None, None)
        else:
            q['_subject'], q['_topic'] = classify_keyword(
                no, q['stem'], ' '.join(q['_opts']), sdata, year)
    report = {'count': len(nums), 'answered': sum(1 for n in nums if answers.get(n, {}).get('answer')),
              'gate': gate}
    json.dump(report, open(path('gate_report.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    if gate:
        print('GATE FAIL', len(gate))
        for g in gate[:50]:
            print(' -', g)
        sys.exit(2)

    # 多选标签核对：解析答案若全为单字母，删幻觉标签并统一单选
    multi_answers = any(len(answers[n]['answer']) > 1 for n in nums)
    strip_label = not multi_answers
    def _strip_section_header(stem):
        m = re.match(r'^([一二三四五六七八九十]、[^\n]{0,90}选择题[^\n]{0,90}。)\s*\n', stem or '')
        return stem[m.end():] if m else stem

    items = []
    for no in nums:
        q, a = questions[no], answers[no]
        stem = _strip_section_header(q['stem'])
        labeled = stem.startswith('（多选题）') or stem.startswith('（多项选择题）')
        if labeled and strip_label:
            stem = re.sub(r'^（(?:多项)?选择题）', '', stem)
        multi = (labeled and not strip_label) or len(a['answer']) > 1
        items.append({
            'id': None,
            'stem': stem,
            'stem_format': 'markdown_math' if '$' in stem else 'plain',
            'question_type': 'multiple_choice' if multi else 'single_choice',
            'weight': 1,
            'answer': a['answer'],
            'options': [{'key': k, 'content': o,
                         'content_format': 'markdown_math' if '$' in o else 'plain'}
                        for k, o in zip(['A', 'B', 'C', 'D', 'E'],
                                        q['_opts'][:5] if multi else q['_opts'][:4])],
            'explanation': a['explanation'] or '原卷解析见配套解析PDF。',
            'explanation_format': 'markdown_math' if '$' in (a['explanation'] or '') else 'plain',
            'error_tags': [],
            'assets': [],
            'subject_id': q['_subject'],
            'topic_id': q['_topic'],
        })
    payload = {
        'subject_id': sdata['top_subject_id'],
        'topic_id': sdata['top_topic_id'],
        'title': (args.title or sdata['title_format'].replace('{year}', str(year))),
        'source': 'true_exam_import',
        'questions': items,
        'allow_overwrite': False,
        'duplicate_policy': 'warning',
    }
    json.dump(payload, open(path(f'payload_{year}.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('GATE PASS', sdata['label'], year, len(items), 'questions; stripped_label=', strip_label)


# ---------- Practice 校验 / 导入 / 回读 ----------

def _post(api_path, body):
    req = urllib.request.Request(PRACTICE + api_path, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    try:
        return json.load(urllib.request.urlopen(req, timeout=120)), None
    except urllib.error.HTTPError as e:
        return None, e.read().decode()[:1500]


def _get(api_path):
    return json.load(urllib.request.urlopen(PRACTICE + api_path, timeout=60))


def cmd_import(args):
    files = sorted(glob.glob(path('payload_*.json', mkdir=False)))
    if not files:
        raise SystemExit('no payload_*.json in workdir; run build first')
    if len(files) > 1 and not args.payload:
        raise SystemExit('multiple payloads, pass --payload <file>')
    pf = args.payload or files[0]
    if not os.path.isabs(pf):
        pf = path(pf, mkdir=False)
    payload = json.load(open(pf, encoding='utf-8'))

    r, err = _post('/ai/question-sets/validate', payload)
    if err:
        if 'OVERWRITE_REQUIRED' in err:
            print('VALIDATE REFUSED: 同名题集已在 Practice 中（本卷已导入过）。'
                  ' 不允许用 allow_overwrite 覆盖已导入/已作答题集；如需重导先人工核对差异。')
            sys.exit(3)
        print('VALIDATE FAIL', err)
        sys.exit(2)
    print('validate ok=', r.get('ok'), 'valid=', r.get('valid'), 'warn=', len(r.get('warnings', [])))
    if args.validate_only:
        return

    r, err = _post('/ai/question-sets/import', payload)
    if err:
        print('IMPORT FAIL', err)
        sys.exit(2)
    set_id = r.get('set_id')
    print('import ok=', r.get('ok'), 'set_id=', set_id, 'count=', r.get('question_count'),
          'verified=', r.get('verified'))
    if not (r.get('ok') and r.get('verified')):
        sys.exit(2)

    d = _get(f'/ai/question-sets/{set_id}/detail')['question_set']
    qs = d['questions']
    checks = {
        'status_ready': d['status'] == 'ready',
        'count_match': len(qs) == len(payload['questions']),
        'options_sane': all(len(q['options']) in (2, 4, 5) for q in qs),
        'answers_valid': all(q['correct_answer'] and set(q['correct_answer'].replace(',', ''))
                             <= set('ABCDE') for q in qs),
        'answer_in_options': all(set(q['correct_answer'].replace(',', ''))
                                 <= {o['key'] for o in q['options']} for q in qs),
        'stems_mm': all(('$' not in q['stem']) or q['stem_format'] == 'markdown_math' for q in qs),
        'opts_mm': all(('$' not in o['content']) or o['content_format'] == 'markdown_math'
                       for q in qs for o in q['options']),
    }
    print('readback:', d['title'], d['status'], len(qs), 'stem_mm',
          sum(1 for q in qs if q['stem_format'] == 'markdown_math'),
          'opt_mm', sum(1 for q in qs for o in q['options'] if o['content_format'] == 'markdown_math'))
    print('checks:', checks)
    if not all(checks.values()):
        sys.exit(3)

    if args.delete_exam:
        if os.path.exists(args.delete_exam):
            os.remove(args.delete_exam)
            print('deleted exam pdf:', args.delete_exam)
        else:
            print('exam pdf already gone:', args.delete_exam)
    print('DONE', d['title'], set_id)



def cmd_fixpages(args):
    """闸门内容类问题（题干/选项/公式）-> 定位承载页并删其转录文本，交由 transcribe 重取。"""
    rp = path('gate_report.json', mkdir=False)
    if not os.path.exists(rp):
        print('fixpages: no gate report')
        return
    gate = json.load(open(rp, encoding='utf-8')).get('gate') or []
    bad = set()
    for g in gate:
        m = re.match(r'q(\d+)(?:\s+(?:stem|opt\d+))?:\s*(empty stem|only \d+ options|'
                     r'2 options but not 判断题|latex unbalanced)', g)
        if m:
            bad.add(int(m.group(1)))
    ans_bad = set()
    for g in gate:
        m = re.match(r'q(\d+): answer missing', g)
        if m:
            ans_bad.add(int(m.group(1)))
    if ans_bad and os.path.exists(path('source.json', mkdir=False)):
        src = json.load(open(path('source.json', mkdir=False), encoding='utf-8'))
        start = int(src.get('ans_start') or 1)
        n, hit = start, set()
        while os.path.exists(path(f'ans_p{n:02d}.txt', mkdir=False)):
            d, e = load_items(path(f'ans_p{n:02d}.txt', mkdir=False))
            nos = []
            for x in (d or {}).get('answers', []):
                try:
                    nos.append(int(x.get('no')))
                except (TypeError, ValueError):
                    pass
            if nos and any(min(ans_bad) - 6 <= x <= max(ans_bad) + 6 for x in nos):
                hit.add(n)
            n += 1
        for pg in sorted(hit):
            fp = path(f'ans_p{pg:02d}.txt', mkdir=False)
            if os.path.exists(fp):
                os.remove(fp)
        if hit:
            print('fixpages: ans q' + ','.join(map(str, sorted(ans_bad))) +
                  ' -> rm ans pages ' + ','.join(map(str, sorted(hit))))
    if not bad:
        print('fixpages: nothing to fix' if not ans_bad else 'fixpages: ans-only fix')
        return
    pages, n = set(), 1
    while os.path.exists(path(f'exam_p{n:02d}.txt', mkdir=False)):
        d, e = load_items(path(f'exam_p{n:02d}.txt', mkdir=False))
        if d:
            for it in d.get('items', []):
                if it.get('no') in bad:
                    pages.add(n)
                    break
        n += 1
    for pg in sorted(pages):
        fp = path(f'exam_p{pg:02d}.txt', mkdir=False)
        if os.path.exists(fp):
            os.remove(fp)  # 只删转录文本，保留 PNG 保证页号连续
    print('fixpages: q' + ','.join(map(str, sorted(bad))) +
          ' -> rm pages ' + ','.join(map(str, sorted(pages))))


# ---------- 已入库题集解析回填（explain） ----------
INSPECT8888 = 'http://127.0.0.1:8888/v1/practice/exam/inspect'


def _put(api_path, body):
    req = urllib.request.Request(PRACTICE + api_path, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'}, method='PUT')
    try:
        return json.load(urllib.request.urlopen(req, timeout=120)), None
    except urllib.error.HTTPError as e:
        return None, e.read().decode()[:1500]


def _inspect_pages(pdf):
    """8888 inspect 读文字层页；失败返回 []（随后走视觉路径）。"""
    body = json.dumps({'path': pdf, 'includePages': True, 'maxPageChars': 20000}).encode()
    req = urllib.request.Request(INSPECT8888, data=body,
                                 headers={'Content-Type': 'application/json'}, method='POST')
    d = json.load(urllib.request.urlopen(req, timeout=300))
    r = d.get('result') if isinstance(d.get('result'), dict) else (d.get('data') or d)
    return (r or {}).get('pages') or []


def _norm_letters(s):
    t = (s or '').strip()
    if t in ('对', '正确', '√', '✓'):   # 判断题文字答案按 A=正确 / B=错误 归一（选项核对仍走闸门）
        return 'A'
    if t in ('错', '错误', '×', '✗'):
        return 'B'
    return ''.join(sorted(set(c for c in t.upper() if c in 'ABCDE')))


def _flat_body(s):
    return re.sub(r' {2,}', ' ', re.sub(r'\s*\n\s*', '', s or '')).strip()


def _text_answers(pages):
    """文字层解析（模板通用：'N 解析' 行、'N  内容…' 行都认，按题号 1..N 顺序选段）
    → ({no: 正文}, {no: 字母}, 总字符数)。免费。段证据：题号 1、段首“本题考查”
    或上一非空行以“故正确答案为X”收尾，防止正文折行处的行首数字被误当题号。"""
    text = '\n'.join(p.get('text') or '' for p in pages)
    lines = text.splitlines()
    heads = []  # (no, header_line, body_line, same_line, rest)
    for i, ln in enumerate(lines):
        m = re.match(r'^[ \t]*(\d{1,3})([ \t]*)(.*)$', ln)
        if not m:
            continue
        no, gap, rest = int(m.group(1)), m.group(2), m.group(3).strip()
        if rest == '解析':
            heads.append((no, i, i + 1, False, rest))
        elif re.match(r'^[、．.]?\s*(单选题|多选题|选择题)', rest):  # 题库卷“N 、 单选题”模板
            heads.append((no, i, i + 1, False, rest))
        elif rest:
            heads.append((no, i, i, True, rest))
        elif gap != '' or m.group(1) == ln.strip():
            heads.append((no, i, i + 1, False, rest))  # 独行题号，正文从下一行起
    selected, want = [], 1
    for no, h, b, same, rest in heads:
        if no != want:
            continue
        if (want == 1 or rest == '解析'
                or re.match(r'本题考查', rest)
                or re.match(r'^[、．.]?\s*(单选题|多选题|选择题)', rest)):  # 无歧义段头无需旁证
            selected.append((no, b, same))
            want += 1
            continue
        prev_lines = []
        for j in range(h - 1, -1, -1):
            t = lines[j].strip()
            if not t or re.match(r'^\d{1,3}/\d{1,3}$', t):  # 空行与页码行不算证据
                continue
            prev_lines.append(t)
            if len(prev_lines) >= 3:
                break
        if any(re.search(r'(正确答案为|答案是|故选)[ \t]*[A-E]|本题为选非题', p) or '【文段出处】' in p
               for p in prev_lines):
            selected.append((no, b, same))
            want += 1
    ents = {}
    letters = {}
    for k, (no, b, same) in enumerate(selected):
        end = selected[k + 1][1] if k + 1 < len(selected) else len(lines)
        seg = lines[b:end]
        while seg and (not seg[0].strip() or re.match(r'^\s*\d{1,3}/\d{1,3}\s*$', seg[0])):
            seg.pop(0)
        raw = '\n'.join(seg)
        if same:
            raw = re.sub(r'^[ \t]*\d{1,3}[ \t]+', '', raw, count=1)
        flat = re.sub(r'\s+', '', raw)
        lm = re.findall(r'正确答案(?:为|是|:|：)?([A-E](?:[、,，]?[A-E]){0,4}|正确|错误|对|错)', flat)
        if lm:
            letters[no] = _norm_letters(lm[-1])
        # 题库卷模板：正文含“正确答案：X … 解析：”，只存“解析：”之后的正文
        am = re.search(r'正确答案[：:]', raw)
        if am:
            em = re.search(r'解析[：:]', raw[am.end():])
            if em:
                raw = raw[am.end() + em.end():]
        ents[no] = raw.strip()
    return ents, letters, len(text)


def _collect_vision_answers():
    answers = {}
    for p in range(1, count_prefix('ans') + 1):
        d, err = load_items(path(f'ans_p{p:02d}.txt', mkdir=False))
        if err:
            continue
        for a in d.get('answers', []):
            try:
                no = int(a.get('no'))
            except Exception:  # noqa: BLE001
                continue
            ans = _norm_letters(a.get('answer'))  # 判断题“对/错”也归一，字母非法仅置空不丢条目
            exp = (a.get('explanation') or '').strip()
            cur = answers.setdefault(no, {'answer': '', 'explanation': ''})
            if not cur['answer'] and ans:
                cur['answer'] = ans
            if not cur['explanation'] and exp:
                cur['explanation'] = exp
    return answers


# 解析字段的垃圾形态：文字层把「下一题题号头 / 选项行 / 答案行」当正文写进来的串题残留
JUNK_EXPL_RE = re.compile(r'\d{1,3}\s*[、.．]\s*(?:单选题|多选题|判断题|选择题)'
                          r'|(?m)^\s*正确答案\s*[：:]|(?m)^\s*解析\s*[：:]|(?m)^\s*[A-D]\s*[：:]')
# 只指路没有讲解的短占位（“解析在第X页/题干延续下一页/解析空白”），够短才算缺
POINTER_EXPL_RE = re.compile(r'解析(?:在|位于|见)[^。；\n]{0,14}页|题干延续至|解析空白|解析为空|解析缺失')
# 够短且只是“本题考查…/只给答案/题干在前页”这类空壳，同样按缺解析处理（有实质讲解的短句不受影响）
THIN_EXPL_RE = re.compile(r'^本题考查|^考查|^故正确答案为|^本页仅|^题目延续|^题目内容在前一页'
                          r'|^根据前文选项设置|解析未完整|见p\d+')


def _is_gap_expl(e):
    e = (e or '').strip()
    if (not e) or ('解析见配套' in e) or ('未做改写' in e) or ('原卷解析见' in e):
        return True
    if JUNK_EXPL_RE.search(e):  # 串题残留同样视为待补，允许被真实解析覆盖
        return True
    if len(e) < 40 and POINTER_EXPL_RE.search(e):
        return True
    return bool(len(e) < 20 and THIN_EXPL_RE.search(e))


def cmd_explain(args):
    """给已入库题集补解析：只写解析字段，不动答案/选项/作答；题号=集内序号，
    以“文字层字母 + 视觉字母 + 题库正解”逐题交叉校验，失配率 >10% 整集不出手。"""
    src = os.path.abspath(args.src)
    if not os.path.exists(src):
        raise SystemExit(f'src not found: {src}')
    det = _get(f'/ai/question-sets/{args.set_id}/detail')
    qs = (det.get('question_set') or {}).get('questions') or []
    if not qs:
        raise SystemExit('set not found or has no questions')
    title = (det.get('question_set') or {}).get('title')
    targets = [i for i, q in enumerate(qs) if _is_gap_expl(q.get('explanation'))]
    print(f'explain set={title} questions={len(qs)} gaps={len(targets)} style={args.style}', flush=True)
    if not targets:
        print('EXPLAIN DONE: no gaps', flush=True)
        return
    # 文字层（免费闸门 + full 风格正文）
    try:
        pages = _inspect_pages(src)
    except Exception as e:  # noqa: BLE001
        print('inspect failed:', str(e)[:120], flush=True)
        pages = []
    text_ents, text_letters, tchars = _text_answers(pages) if pages else ({}, {}, 0)
    print(f'text layer chars={tchars} parsed_nos={len(text_ents)}', flush=True)
    if args.style == 'full' and tchars < 3000:
        raise SystemExit('src 无可用文字层，full 模式不可用；改用 --style short（视觉蒸馏）')
    # 题集缺题（导入时漏转录）→ 用 --drops 声明卷上缺失题号，按“集内序号→卷上题号”重映射
    drops = sorted(int(x) for x in (getattr(args, 'drops', '') or '').split(',') if x.strip())
    pno_of = None
    if drops:
        raw = '\n'.join(p.get('text') or '' for p in (pages or []))
        nos = [int(m.group(1)) for m in re.finditer(
            r'(?m)^\s*(\d{1,3})\s*[、.．]\s*(?:单选题|多选题|判断题|选择题)\s*$', raw)]
        keep = [n for n in range(1, (max(nos) if nos else len(text_ents)) + 1) if n not in drops]
        pno_of = lambda i: keep[i] if i < len(keep) else None  # noqa: E731
        print(f'drops={drops} 卷题号={max(nos) if nos else "?"} 集题={len(qs)}', flush=True)
    else:
        pno_of = lambda i: i + 1  # noqa: E731
    # 只转录目标题所在页（省视觉消耗）
    want_pages = None
    if getattr(args, 'pages', ''):
        want_pages = set()
        for part in args.pages.split(','):
            part = part.strip()
            if not part:
                continue
            if '-' in part:
                a, b = part.split('-', 1)
                want_pages.update(range(int(a), int(b) + 1))
            else:
                want_pages.add(int(part))
        print('仅转录页:', sorted(want_pages), flush=True)
    # 正文来源：short=视觉蒸馏（与既有题集同风格），full=文字层全文（零 token）
    vis = {}
    if args.style == 'short':
        render(src, 'ans')
        sf = path('source.json', mkdir=False)
        if not os.path.exists(sf):
            json.dump({'ans_pdf': src, 'ans_start': 1}, open(sf, 'w', encoding='utf-8'))
        _answers_stream(want_pages)
        vis = _collect_vision_answers()
        print('vision answers:', len(vis), flush=True)
    # 逐题校验并组装：文字层/视觉至少一方字母与题库正解一致才可用；
    # 视觉与文字层冲突且文字层==题库时（视觉误读）以文字层为准
    plan, mism, unver = [], [], []
    for i in targets:
        no = pno_of(i)
        bank = _norm_letters(qs[i].get('correct_answer'))
        if no is None:
            unver.append((i + 1, bank, '', ''))
            continue
        v = _norm_letters(vis.get(no, {}).get('answer'))
        t = text_letters.get(no, '')
        if not (v or t):
            unver.append((no, bank, v, t))
            continue
        ok_t, ok_v = (t == bank), (v == bank)
        if not (ok_t or ok_v):
            mism.append((no, bank, v, t))
            continue
        text_body = _flat_body(text_ents.get(no, ''))
        if args.style == 'full':
            if not (ok_t and text_body):
                unver.append((no, bank, v, t))
                continue
            expl = text_body
        elif ok_t and not ok_v:
            if not text_body:
                unver.append((no, bank, v, t))
                continue
            expl = text_body
        else:
            expl = vis.get(no, {}).get('explanation') or text_body
            if not expl:
                unver.append((no, bank, v, t))
                continue
        if (JUNK_EXPL_RE.search(expl) or (len(expl) < 40 and POINTER_EXPL_RE.search(expl))
                or (len(expl) < 20 and THIN_EXPL_RE.search(expl))):
            # 文字层串题残留/只指路/空壳短句不落库，宁可留给视觉补
            unver.append((no, bank, v, t))
            continue
        plan.append((no, qs[i]['question_id'], expl))
    bad = len(mism)
    print(f'plan={len(plan)} mismatch={len(mism)} unverifiable={len(unver)}', flush=True)
    if mism:
        print('mismatch(题号,bank,vision,text):', mism[:15], flush=True)
    if unver:
        print('unverifiable:', unver[:15], flush=True)
    # 只有“字母与题库冲突”才像题号映射/源卷可疑；无字母/无正文的缺失只是源缺料，跳过即可
    if bad > max(2, len(targets) // 10):
        raise SystemExit(f'ABORT: 字母冲突 {bad}/{len(targets)} 超过阈值，题号映射或源卷可疑，整集不写')
    if args.dry_run:
        print(f'EXPLAIN DRY-RUN: would write {len(plan)}', flush=True)
        return
    # PUT：写前逐题复查仍为占位（防并发覆盖真实内容），只带 explanation 字段
    def one(row):
        no, qid, expl = row
        cur = _get(f'/questions/{qid}').get('question') or {}
        if not _is_gap_expl(cur.get('explanation')):
            return ('raced', no)
        body = {'explanation': expl,
                'explanation_format': 'markdown_math' if '$' in expl else 'plain'}
        r, err = _put(f'/questions/{qid}', body)
        if not r or not r.get('written'):
            return ('fail', no, (err or '')[:160])
        return ('ok', no)
    from collections import Counter
    res, fails = Counter(), []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for out in pool.map(one, plan):
            res[out[0]] += 1
            if out[0] == 'fail':
                fails.append(out[1:])
    # 回读核对
    det2 = _get(f'/ai/question-sets/{args.set_id}/detail')
    qs2 = (det2.get('question_set') or {}).get('questions') or []
    after = (sum(1 for i in targets if _is_gap_expl(qs2[i].get('explanation')))
             if len(qs2) == len(qs) else -1)
    print(f"EXPLAIN DONE: written={res['ok']} raced={res['raced']} failed={res['fail']} "
          f"mismatch={len(mism)} unverifiable={len(unver)} gaps_after={after}", flush=True)
    if fails:
        print('fails:', fails, flush=True)
    if after not in (0, -1):
        raise SystemExit(f'gaps remain after write: {after}')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)

    sp = sub.add_parser('probe'); sp.add_argument('--force', action='store_true')
    sp = sub.add_parser('render')
    sp.add_argument('workdir'); sp.add_argument('exam'); sp.add_argument('ans')
    sp.add_argument('--ans-start', type=int, default=1,
                    help='答案卷解析段起始页（合并卷=题目页数+1；独立解析卷=1）')
    sp = sub.add_parser('transcribe'); sp.add_argument('workdir'); sp.add_argument('subject')
    sp = sub.add_parser('answers'); sp.add_argument('workdir')
    sp = sub.add_parser('auto'); sp.add_argument('workdir'); sp.add_argument('subject')
    sp = sub.add_parser('fill'); sp.add_argument('workdir')
    sp = sub.add_parser('fixpages'); sp.add_argument('workdir')
    sp = sub.add_parser('build')
    sp.add_argument('workdir'); sp.add_argument('subject'); sp.add_argument('year', nargs='?')
    sp.add_argument('--title')
    sp.add_argument('--skip', default='', help='跳过题号（源文件缺损，逗号分隔）')
    sp = sub.add_parser('import')
    sp.add_argument('workdir'); sp.add_argument('--validate-only', action='store_true')
    sp.add_argument('--delete-exam'); sp.add_argument('--payload')
    sp = sub.add_parser('explain', help='给已入库题集补解析（只写解析，三方校验正解）')
    sp.add_argument('workdir'); sp.add_argument('src', help='配套解析 PDF 路径')
    sp.add_argument('--set-id', required=True, dest='set_id')
    sp.add_argument('--style', choices=['short', 'full'], default='short',
                    help='short=视觉蒸馏1-2句与既有题集同风格（默认）；full=文字层全文零token')
    sp.add_argument('--drops', default='',
                    help='题集相对解析卷缺的题号（导入时漏转录），逗号分隔；给出后按集内序号重映射到卷上题号')
    sp.add_argument('--pages', default='',
                    help='只转录这些解析页（如 1-3,29-32），省视觉消耗；缺省转录全部')
    sp.add_argument('--dry-run', action='store_true', help='只校验与试算，不写入')

    args = ap.parse_args()
    if args.cmd != 'probe':
        wd = args.workdir
        WORKDIR = wd if os.path.isabs(wd) else os.path.join(ROOT, wd)
        globals()['WORKDIR'] = WORKDIR
        os.makedirs(WORKDIR, exist_ok=True)
    {'probe': lambda a: probe_channel(force=a.force),
     'render': cmd_render, 'transcribe': cmd_transcribe, 'answers': cmd_answers,
     'auto': cmd_auto, 'fill': cmd_fill, 'fixpages': cmd_fixpages, 'build': cmd_build,
     'import': cmd_import, 'explain': cmd_explain}[args.cmd](args)


if __name__ == '__main__':
    main()
