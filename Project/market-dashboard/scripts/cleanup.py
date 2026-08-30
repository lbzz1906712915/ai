#!/usr/bin/env python3
import json, os, pathlib, sys, time
ROOT=pathlib.Path(__file__).resolve().parents[1]; data=ROOT/'data'; runtime=ROOT/'runtime'; obj={}
if len(sys.argv)>1:
 p=pathlib.Path(sys.argv[1]).expanduser(); obj=json.loads(p.read_text(encoding='utf-8')); missing=[x for x in ['date','generatedAt','status','assets','indicators','judgement'] if x not in obj]
 if missing or not obj.get('assets'): raise SystemExit('报告不完整: '+','.join(missing or ['assets']))
 tmp=data/'current.json.tmp'; tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(tmp,data/'current.json')
for p in list(data.glob('*.tmp'))+list(data.glob('report-*'))+list(runtime.glob('*.tmp')):
 try:p.unlink()
 except FileNotFoundError:pass
(runtime/'report-status.json').write_text(json.dumps({'date':obj.get('date'),'status':'success','updatedAt':time.strftime('%Y-%m-%d %H:%M:%S')},ensure_ascii=False,indent=2),encoding='utf-8')
print('OK')
