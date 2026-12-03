#!/usr/bin/env python3
"""全部路由的 golden 快照：录一次，之后逐条比对形状。

为什么只比形状不比取值：守护的响应里大量字段是活数据（余额、行情、会话数、进程 pid），
逐值比对第一次刷新就红，没人会认真看。形状（字段集合、嵌套结构、类型）才是重构时被
打坏的东西——把 `/status` 的 `services[]` 写成 `service[]`，或者把 `ok` 从 bool 变成
"true"，形状立刻就崩。真正需要逐值锁定的口径（决策档位、配额、错误码）在各自的单测里。

用法：
    python3 scripts/golden.py record          # 对着本机 8888 录一份
    python3 scripts/golden.py check           # 对着本机 8888 比对
    python3 scripts/golden.py check --base http://127.0.0.1:8888

路由清单不手写：管理面读 `openapi.yaml`、工具面读 `toolplane/openapi.yaml`，取 GET 且
路径无占位符、无必填查询参数的那些。新增路由忘了录会在 check 时报 `未录`，路由消失报
`多余`——两边都得对齐。
"""
import argparse
import json
import pathlib
import sys
import urllib.error
import urllib.request

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPECS = {'mgmt': ROOT / 'openapi.yaml', 'tools': ROOT / 'toolplane/openapi.yaml'}
GOLDEN = ROOT / 'tests' / 'golden' / 'routes.json'

# 这些键每次刷新都在变，且变的是采样时刻或计数器，不是契约；比对前连同其子树一起摘掉。
VOLATILE = {
    'fetchedAt', 'requestId', 'at', 'ts', 'timestamp', 'now', 'pid', 'ppid',
    'uptime', 'uptimeSec', 'startedAt', 'updatedAt', 'createdAt', 'lastSeen',
    'checkedAt', 'mtime', 'elapsedMs', 'durationMs', 'bytes', 'size', 'score',
    # 上游探测失败的临时说明：有它没它取决于本次网络，不是契约形状
    'engineError',
}

# 字典超过这么多键就当「映射」处理，不逐键录（见 shape()）。
MAP_KEYS = 40
# 键名本身是活数据的字段（临时进程表的键是「名字-pid」）：一律按映射录，
# 否则同一条 /status 每录一次键名都不一样，比对照样是掷骰子。
MAP_FIELDS = {'temporary_services', 'entries'}

# 录时就会卡住或吐二进制的接口：流式日志永远不结束，文件下载是二进制。
SKIP_SUFFIX = ('/stream', '/events')
SKIP_PATHS = {
    '/api/v1/files/raw', '/api/v1/files/content', '/api/v1/files/zip-entry',
    # SVG 预览回的是 PNG 位图，没有可比的 JSON 形状
    '/api/v1/files/preview',
    # 自述类接口的形状就是 openapi.yaml 本身，录一份等于把契约抄两遍，
    # 每加一条路由都要重录，噪音大而防线没变厚。这两条的契约由 validate-contract.py 守。
    '/api/v1/api-docs', '/api/v1/api-docs/md',
}


def routes():
    """按契约枚举可录的 GET 路由。"""
    out = []
    for face, spec in SPECS.items():
        doc = yaml.safe_load(spec.read_text(encoding='utf-8')) or {}
        for path, ops in (doc.get('paths') or {}).items():
            op = ops.get('get')
            if not op or '{' in path:
                continue
            required = [p['name'] for p in (op.get('parameters') or [])
                        if p.get('in') == 'query' and p.get('required')]
            if required or path.endswith(SKIP_SUFFIX) or path in SKIP_PATHS:
                continue
            out.append({'face': face, 'path': path})
    return out


def fetch(base, path, timeout=15):
    url = base.rstrip('/') + path
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            ctype = resp.headers.get('Content-Type', '')
            status = resp.status
    except urllib.error.HTTPError as e:
        raw, ctype, status = e.read(), e.headers.get('Content-Type', ''), e.code
    except Exception as e:  # 连不上、超时：交给调用方决定是跳过还是判红，不伪造一份 golden
        raise OSError(str(e)) from e

    if 'event-stream' in ctype:
        raise OSError(f'流式响应（{ctype}），不适合录快照')
    if 'json' in ctype:
        try:
            return {'status': status, 'kind': 'json', 'body': json.loads(raw)}
        except json.JSONDecodeError:
            return {'status': status, 'kind': 'text', 'body': raw[:200].decode('utf-8', 'replace')}
    return {'status': status, 'kind': 'text', 'body': raw[:200].decode('utf-8', 'replace')}


def strip(node):
    """摘掉易变键，并把本机绝对路径换成占位符（换机器比对时不至于全红）。"""
    if isinstance(node, dict):
        return {k: strip(v) for k, v in node.items() if k not in VOLATILE}
    if isinstance(node, list):
        return [strip(v) for v in node]
    if isinstance(node, str):
        return node.replace(str(pathlib.Path.home()), '~')
    return node


def shape(node, key=None):
    """结构指纹：字典保留键名，列表只留首元素形状（元素个数属活数据），标量只留类型。

    字典键也是数据的地方（会话台账按 session id 当键，本机就有 671 条）不能逐键录，
    否则一份快照十几万字符，且每多一个会话就整行重排。这类字典按「映射」录：
    键名让位给一个 `*`，只锁值的形状。判断依据是键太多（MAP_KEYS）或键名本身在变
    （MAP_FIELDS，如临时进程表按「名字-pid」当键）。
    """
    if isinstance(node, dict):
        if key in MAP_FIELDS or len(node) > MAP_KEYS:
            first = next(iter(node.values())) if node else None
            return {'*': shape(first)}
        return {k: shape(v, k) for k, v in sorted(node.items())}
    if isinstance(node, list):
        return [shape(node[0])] if node else []
    if isinstance(node, bool):
        return 'bool'
    if isinstance(node, (int, float)):
        return 'number'
    if node is None:
        return 'null'
    return 'string'


def diff(want, got, where=''):
    """逐层找形状差异，只报第一层不同的路径，避免刷屏。

    叶子是类型名（bool/number/string/null），所以叶子上逐值比较就等于「类型变了没有」。
    """
    out = []
    if type(want) is not type(got):
        return [(where or '/', f'{type(want).__name__} → {type(got).__name__}')]
    if isinstance(want, dict):
        for k in sorted(set(want) - set(got)):
            out.append((f'{where}/{k}', '字段消失'))
        for k in sorted(set(got) - set(want)):
            out.append((f'{where}/{k}', '新增字段'))
        for k in sorted(set(want) & set(got)):
            out.extend(diff(want[k], got[k], f'{where}/{k}'))
    elif isinstance(want, list):
        if want and got:
            out.extend(diff(want[0], got[0], where + '[0]'))
    elif want != got:
        out.append((where or '/', f'{want} → {got}'))
    return out


def record(base):
    data = {}
    for r in routes():
        key = f"{r['face']} {r['path']}"
        try:
            got = fetch(base, r['path'])
        except OSError as e:
            data[key] = {'status': None, 'skipped': str(e)}
            print(f'跳过 {key}：{e}')
            continue
        data[key] = {
            'status': got['status'],
            'kind': got['kind'],
            # intent=error 表示这条没带参数/没带令牌，录到的是统一错误信封的形状。
            # 成功响应的形状另有单测守；这里保证「错误信封不许悄悄换字段」。
            'intent': 'success' if got['status'] == 200 else 'error',
            'shape': shape(strip(got['body'])),
        }
        print(f"录 {key} → {got['status']}")
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    recorded = sum(1 for v in data.values() if v.get('status') is not None)
    strict = sum(1 for v in data.values() if v.get('intent') == 'success')
    print(f'\n已录 {recorded} 条（其中成功形状 {strict} 条、错误信封 {recorded - strict} 条，'
          f'跳过 {len(data) - recorded} 条）→ {GOLDEN.relative_to(ROOT)}')


def check(base):
    if not GOLDEN.exists():
        raise SystemExit(f'没有 golden：先跑 python3 scripts/golden.py record')
    want = json.loads(GOLDEN.read_text(encoding='utf-8'))
    problems, seen = [], set()
    for r in routes():
        key = f"{r['face']} {r['path']}"
        seen.add(key)
        if key not in want:
            problems.append((key, '未录：新路由没进 golden'))
            continue
        got = fetch(base, r['path'])
        if got['status'] != want[key]['status']:
            problems.append((key, f"状态码 {want[key]['status']} → {got['status']}"))
        for where, why in diff(want[key]['shape'], shape(strip(got['body']))):
            problems.append((key, f'{where} {why}'))
    for key in sorted(set(want) - seen):
        problems.append((key, '多余：契约里已没有这条'))

    for key, why in problems:
        print(f'✗ {key}：{why}')
    if problems:
        print(f'\n{len(problems)} 处与 golden 不一致')
        return 1
    strict = sum(1 for v in want.values() if v.get('intent') == 'success')
    print(f'golden 比对通过：{len(seen)} 条路由形状一致'
          f'（成功形状 {strict} 条、错误信封 {len(seen) - strict} 条）')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description='全部路由 golden 快照')
    ap.add_argument('action', choices=['record', 'check'])
    ap.add_argument('--base', default='http://127.0.0.1:8888')
    args = ap.parse_args(argv)
    return record(args.base) if args.action == 'record' else check(args.base)


if __name__ == '__main__':
    sys.exit(main() or 0)
