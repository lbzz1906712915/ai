"""把整篇搬运的旧记忆切成主张块（claims），供守卫侧主张层接管检索/查重/失效。

为什么先写脚本再动正文：72 篇的正文是唯一真相源，切块必须机械、可复核、可回滚。
本脚本默认 dry-run 只打印计划；`--write` 才落盘，落盘前把原文另存到
`knowledge/.claims-backup/<日期>/<file>`（归档目录，不进检索）。

切块规则（按优先级）：
1. 正文已有 `### ` 小节（决策日志、契约类）：每个小节＝一条主张，标题照抄小节名。
2. 其余：以空行为界切段，每段＝一条主张；紧跟在主张后、以 `**Why:**`/`**How to apply:**`
   开头的段落并入上一条（它们不是独立主张，是同一主张的论证与用法）。
3. frontmatter 不动，README 登记不动，`**Why:**`/`**How to apply:**` 文本一字不改。

机器头：`<!-- claim: id=… kind=… since=… links=… -->`，标题取段落里的粗体牵头语，
没有粗体就取第一个句读之前的部分（上限 40 字）。
"""
import argparse
import datetime
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from guard import claims, memory  # noqa: E402

ROOT = memory.ROOT
# 备份落在 .tmp（记忆根之外）：放根内会被 memory._index 当成记忆篇，索引与覆盖统计全被污染。
BACKUP = pathlib.Path(__file__).resolve().parent.parent.parent / '.tmp' / 'claims-backup'

# 切块规则只有一份，写在 guard/claims.py：写入路径与迁移脚本必须切成同一种东西。
split_units = claims.split_units
render = claims.render
kind_of = claims.kind_of
since_of = claims.since_of


def migrate(name, write=False):
    path = ROOT / name
    text = path.read_text(encoding='utf-8')
    if text.startswith('---'):
        parts = text.split('\n---', 1)
        front = parts[0] + '\n---\n'
        body = parts[1] if len(parts) > 1 else ''
    else:
        front, body = '', text
    meta, _ = memory._parse_frontmatter(text)
    fallback_since = meta.get('created') or datetime.date.today().isoformat()
    # 文件级 H1 是篇名，不是主张：留在所有 claim 头之前，避免第一条主张与它重复。
    h1 = ''
    found = re.match(r'\s*(#\s+[^\n]+\n)', body)
    if found:
        h1 = found.group(1).strip() + '\n\n'
        body = body[found.end():]
    if claims.MARK.search(body):
        return {'file': name, 'skipped': 'already-migrated'}
    units = split_units(body)
    if not units:
        return {'file': name, 'skipped': 'empty'}
    used = set()
    chunks = [render(t, txt, kind_of(txt), since_of(txt, fallback_since), level, used)
              for t, txt, level in units]
    new = front + '\n' + h1 + '\n'.join(chunks)
    # 内容守恒闸门：切块只该加机器头与标题，绝不该让正文变短。
    # （2026-11-20 踩过：首个标题前的导语被整段丢掉，12846→2188 字节，检索分数腰斩。）
    if len(new) < len(text):
        return {'file': name, 'skipped': f'content-lost {len(text)}→{len(new)}'}
    result = {'file': name, 'units': len(units),
              'kinds': {}, 'bytes': (len(text), len(new))}
    for _, txt, _level in units:
        k = kind_of(txt)
        result['kinds'][k] = result['kinds'].get(k, 0) + 1
    if write:
        BACKUP.mkdir(parents=True, exist_ok=True)
        (BACKUP / name).write_text(text, encoding='utf-8')
        path.write_text(new, encoding='utf-8')
    return result


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='*', help='记忆根内相对路径；缺省＝全部未迁移的篇')
    ap.add_argument('--write', action='store_true', help='真落盘（默认只打印计划）')
    args = ap.parse_args(argv)

    if args.files:
        names = args.files
    else:
        names = claims.coverage(ROOT)['unmigratedFiles']
    if not names:
        print('没有待迁移的文件')
        return 0
    total = 0
    for name in names:
        out = migrate(name, write=args.write)
        total += out.get('units', 0)
        if out.get('skipped'):
            print(f"  skip  {name}: {out['skipped']}")
            continue
        kinds = ' '.join(f'{k}={v}' for k, v in sorted(out['kinds'].items()))
        print(f"  {'write' if args.write else 'plan '} {name}: {out['units']} 条主张 ({kinds})"
              f"  {out['bytes'][0]}→{out['bytes'][1]} 字节")
    cov = claims.coverage(ROOT)
    print(f"\n合计 {total} 条主张；迁移后已切块 {cov['migratedFiles']}/{cov['files']} 篇，"
          f"段落覆盖 {cov['coveredParagraphs']}/{cov['paragraphs']}")
    if not args.write:
        print('（dry-run：加 --write 才落盘，原文另存 .claims-backup/）')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
