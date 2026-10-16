import sys, json, time, urllib.request
sys.path.insert(0,'.')
from unified_daemon import archive
SCRATCH='session-eaaa9933-86de-41a9-b3e4-95ace58d4384'
def count(p):
    with urllib.request.urlopen('http://127.0.0.1:8888'+p, timeout=30) as r:
        return json.loads(r.read().decode())
last = None
for i in range(40):  # ~20 分钟，每 30 秒
    try:
        d = archive.digest(SCRATCH, 60)
        n = d.get('messageCount')
        tail = ''
        msgs = d.get('messages') or []
        if msgs:
            tail = (msgs[-1].get('role') or '?') + ': ' + str(msgs[-1].get('text') or '')[:220].replace('\n',' ')
        try:
            lg = count('/v1/archive/ledger'); lgc = (lg.get('data') or {}).get('count')
        except Exception as e:
            lgc = 'ERR ' + str(e)[:40]
        try:
            s = count('/v1/archive/sessions'); sc = s.get('count')
        except Exception as e:
            sc = 'ERR ' + str(e)[:40]
        line = f'[{time.strftime("%H:%M:%S")}] msgs={n} ledger={lgc} archived={sc} | {tail}'
        if line != last:
            print(line, flush=True)
            last = line
    except Exception as e:
        print(f'[{time.strftime("%H:%M:%S")}] poll EXC {type(e).__name__} {str(e)[:120]}', flush=True)
    time.sleep(30)
print('monitor done', flush=True)
