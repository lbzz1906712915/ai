#!/usr/bin/env python3
import json, os, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
data = ROOT / 'data'
runtime = ROOT / 'runtime'

if len(sys.argv) != 2:
    raise SystemExit('用法: cleanup.py REPORT.json')

source = pathlib.Path(sys.argv[1]).expanduser()
try:
    obj = json.loads(source.read_text(encoding='utf-8'))
except (OSError, json.JSONDecodeError) as exc:
    raise SystemExit(f'报告读取失败: {exc}')

required = ['date', 'generatedAt', 'status', 'summary', 'assets', 'indicators', 'announcements', 'judgement', 'sources']
missing = [key for key in required if key not in obj]
if missing or not obj['assets']:
    raise SystemExit('报告不完整: ' + ','.join(missing or ['assets']))

# Replace only after the complete UI contract has been validated.
tmp = data / 'current.json.tmp'
tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
os.replace(tmp, data / 'current.json')

for path in list(data.glob('*.tmp')) + list(data.glob('report-*')) + list(runtime.glob('*.tmp')):
    try:
        path.unlink()
    except FileNotFoundError:
        pass
(runtime / 'report-status.json').write_text(
    json.dumps({'date': obj['date'], 'status': 'success', 'updatedAt': time.strftime('%Y-%m-%d %H:%M:%S')}, ensure_ascii=False, indent=2),
    encoding='utf-8',
)
print('OK')
