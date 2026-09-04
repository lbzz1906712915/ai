(function () {
  if (window.__dshShellHook) return;
  window.__dshShellHook = true;

  function say(m) { try { window.HarnessHost.report(m); } catch (e) {} }

  /* ---- 1) 点文件不再让电脑开编辑器：截下打开请求，交给守护程序 App ----
     网页端两条路都会出现：老接口 host.openPath（payload.path）、
     产物面板/文件链的新接口 session.openWorkspacePath（payload.args.request.path）。 */
  function hookPaths(msg) {
    if (!msg || !msg.payload) return [];
    var ps = [];
    var p0 = msg.payload;
    if (typeof p0.path === 'string') ps.push(p0.path);
    if (p0.args && p0.args.request && typeof p0.args.request.path === 'string') ps.push(p0.args.request.path);
    if (p0.request && typeof p0.request.path === 'string') ps.push(p0.request.path);
    return ps.filter(function (p) { return p && p.length > 1 && p !== '.'; });
  }
  function wrapFetch() {
    var f = window.fetch;
    if (!f || f.__dshOpenHook || !window.HarnessHost) return;
    var w = function (input, init) {
      try {
        var url = (typeof input === 'string') ? input : (input && (input.url || input.href)) || '';
        if (init && typeof init.body === 'string' &&
            (url.indexOf('host.openPath') !== -1 || url.indexOf('openWorkspacePath') !== -1)) {
          var msg = JSON.parse(init.body);
          var ps = hookPaths(msg);
          if (msg && ps.length) {
            say('intercepted ' + ps[0]);
            window.HarnessHost.openPath(ps[0]);
            return Promise.resolve(new Response(JSON.stringify({ type: 'server-response', rpcId: msg.rpcId, result: { ok: true, value: { opened: true } } }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
          }
        }
      } catch (e) { say('fetch hook error ' + e); }
      try {
        if (url.indexOf('/api/session.prompt') !== -1 && init && typeof init.body === 'string') {
          var pm = JSON.parse(init.body);
          var ps = pm && pm.payload;
          if (ps && ps.sessionId) {
            var asked = textOf(ps.content);
            if (asked && !injected(asked) && !isSub(ps.sessionId)) { lastAsk[ps.sessionId] = asked; saveStore(); say('asked ' + asked); }
          }
        }
      } catch (e) {}
      var out = f.apply(this, arguments);
      try {
        if (url.indexOf('/api/events.') !== -1 && out && out.then) {
          return out.then(function (res) { return tapStream(res, url); });
        }
      } catch (e) { say('tap install failed ' + e); }
      return out;
    };
    w.__dshOpenHook = true;
    window.fetch = w;
  }

  /* ---- 2) 任务完成提醒：盯服务端推送里 running 的翻转 ---- */
  var busy = {};
  /* 报过完成但还压着保活的会话：服务端一轮结束不等于任务结束——
     压缩、排队消息会在几分钟内把会话重新拉起，这时真完成的帧要是手机已睡死就永远丢了。 */
  var held = {};
  var GRACE = 240000;
  var titles = {};
  var lastAsk = {};
  var subs = {};
  /* 上次退出时每个会话的状态：'r'=还在跑（熄屏睡死期间漏掉的完成靠它补发），
     'n'=已报过完成（再补就重复，除非它又跑起来变回 'r'）。 */
  var pending = {};

  /* 页面一重载内存就没了，所以「最后那句话」、标题和会话状态都落到 localStorage。 */
  var STORE = 'dsh.shell.names.v1';
  function loadStore() {
    try {
      var o = JSON.parse(localStorage.getItem(STORE) || '{}');
      for (var k in o.a || {}) { lastAsk[k] = o.a[k]; }
      for (var k2 in o.t || {}) { titles[k2] = o.t[k2]; }
      for (var k3 in o.b || {}) { pending[k3] = o.b[k3] === 'n' ? 'n' : 'r'; }
    } catch (e) {}
  }
  function saveStore() {
    try {
      var trim = function (src) {
        var keys = Object.keys(src), out = {}, from = Math.max(0, keys.length - 60);
        for (var i = from; i < keys.length; i++) out[keys[i]] = src[keys[i]];
        return out;
      };
      localStorage.setItem(STORE, JSON.stringify({ a: trim(lastAsk), t: trim(titles), b: trim(pending) }));
    } catch (e) {}
  }
  loadStore();

  function oneLine(s) { return String(s || '').replace(/\s+/g, ' ').trim().slice(0, 60); }

  /* 一条消息里可能有多段，取所有文字段拼成一行。 */
  function textOf(parts) {
    var out = '';
    if (parts && parts.length) {
      for (var i = 0; i < parts.length; i++) {
        if (parts[i] && parts[i].type === 'text' && parts[i].text) out += (out ? ' ' : '') + parts[i].text;
      }
    }
    return oneLine(out);
  }

  function short(id) { id = String(id || ''); return (id.replace(/^(session|sess)-/, '') || '会话').slice(0, 8); }

  /* 系统自己塞进会话的说明（改过的规则、技能目录、运行时快照）不是你说的话，别拿它当标题。 */
  function injected(t) {
    t = String(t || '');
    return /^<(system-reminder|compacted-summary)/.test(t) || /^Current runtime context/.test(t);
  }

  /* 子代理的会话号没有 sess 前缀，列表里还带 subagent 投影；它跑完不算你的任务完成。 */
  function isSub(id) { return !!subs[id] || !/^sess/.test(String(id || '')); }

  /* 优先用你最后发出去的那句话，其次会话标题，最后才是编号。 */
  function titleOf(id) { return lastAsk[id] || titles[id] || short(id); }

  /* 在跑的会话数交给原生：>0 挂前台服务保活，回到 0 就撤掉；刚报过完成的宽限期也算。 */
  function syncAlive() {
    var n = 0;
    for (var k in busy) { if (Object.prototype.hasOwnProperty.call(busy, k)) n++; }
    for (var k2 in held) { if (Object.prototype.hasOwnProperty.call(held, k2)) n++; }
    try { window.HarnessHost.keepAlive(n); } catch (e) {}
    saveStore();
    return n;
  }

  function tell(kind, title, body, sessionId) {
    try {
      window.HarnessHost.notifyDone(kind, title, body, sessionId || '');
      say('notify ' + kind + ' ' + body);
    } catch (e) { say('notify failed: ' + e); }
  }

  function scan(text) {
    if (!text || text.charCodeAt(0) !== 123) return;
    if (text.indexOf('session-status') < 0 && text.indexOf('/requested') < 0 && text.indexOf('"user/message"') < 0) return;
    var msg;
    try { msg = JSON.parse(text); } catch (e) { return; }
    var p = msg && msg.payload;
    if (!p || typeof p.type !== 'string') return;
    if (p.type === 'session/event' && p.event && p.event.type === 'user/message') {
      var asked2 = textOf(p.event.data && p.event.data.content);
      if (asked2 && p.sessionId && !isSub(p.sessionId) && !injected(asked2)) { lastAsk[p.sessionId] = asked2; saveStore(); }
      return;
    }
    if (p.type === 'host/session-status') {
      var id = p.sessionId || '';
      if (isSub(id)) { if (busy[id]) { delete busy[id]; syncAlive(); } return; }
      if (p.running) {
        busy[id] = 1;
        pending[id] = 'r';
        /* 会话又跑起来了：上一声「已完成」多半是轮次边界（压缩、排队消息）误报，撤掉它。 */
        if (held[id]) { clearTimeout(held[id]); delete held[id]; try { window.HarnessHost.resumed(id); } catch (e) {} }
        syncAlive();
        return;
      }
      if (!busy[id]) return;
      delete busy[id];
      pending[id] = 'n';
      remind('done', '任务已完成', id);
      /* 报完完成再压几分钟保活：服务端常会自动续跑一轮，真完成的帧不能因为手机睡死而丢掉。 */
      held[id] = setTimeout(function () { delete held[id]; syncAlive(); }, GRACE);
      syncAlive();
      return;
    }
    if (p.type === 'approval/requested') { if (!isSub(p.sessionId)) remind('ask', '等你确认', p.sessionId); return; }
    if (p.type === 'question/requested') { if (!isSub(p.sessionId)) remind('ask', '等你回答', p.sessionId); return; }
  }

  /* 推送走 SSE（fetch 流式响应），复制一份流出来盯状态帧。 */
  function tapStream(res, url) {
    try {
      if (!res || !res.body || !res.body.tee) return res;
      var branches = res.body.tee();
      readTap(branches[1], url);
      Object.defineProperty(res, 'body', { value: branches[0], configurable: true });
      say('tapped ' + url);
    } catch (e) { say('tap failed ' + e); }
    return res;
  }

  async function readTap(stream, url) {
    var reader = stream.getReader();
    var dec = new TextDecoder();
    var buf = '';
    var seen = 0;
    while (true) {
      var r = await reader.read();
      if (r.done) break;
      buf += dec.decode(r.value, { stream: true });
      var i;
      while ((i = buf.indexOf('\n\n')) !== -1) {
        var chunk = buf.slice(0, i);
        buf = buf.slice(i + 2);
        var lines = chunk.split('\n'), data = '';
        for (var j = 0; j < lines.length; j++) {
          if (lines[j].indexOf('data: ') === 0) data += lines[j].slice(6);
        }
        if (!data) continue;
        if (seen++ === 0) say('first frame on ' + url);
        scan(data);
      }
    }
    say('tap ended ' + url);
  }

  /* 拉一遍会话列表：标题在 projections.values.title 里，顺带补上「正在跑」的。 */
  function listSessions(trackBusy, done) {
    var f = window.fetch;
    var finish = function () { try { if (done) done(); } catch (e) {} };
    if (!f || !window.HarnessHost) { finish(); return; }
    try {
      f.call(window, '/api/session.list', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ type: 'client-request', rpcId: 'shell-list', method: 'session.list', payload: {} })
      }).then(function (r) { return r.json(); }).then(function (res) {
        var items = (res && res.result && res.result.value && res.result.value.items) || [];
        var seen = {};
        for (var i = 0; i < items.length; i++) {
          var it = items[i];
          if (!it || !it.sessionId) continue;
          var vals = it.projections && it.projections.values;
          if (vals && vals.subagent) { subs[it.sessionId] = 1; delete busy[it.sessionId]; continue; }
          var name = vals && vals.title;
          if (name) titles[it.sessionId] = String(name).slice(0, 60);
          seen[it.sessionId] = it.running ? 1 : 0;
          if (trackBusy && it.running) { busy[it.sessionId] = 1; pending[it.sessionId] = 'r'; }
        }
        if (trackBusy) {
          /* 退出时还在跑、这次列表里已经停了：说明它是在熄屏或进程被杀期间跑完的，补一条提醒；
             退出前已经报过完成的（'n'）不再补，免得重复。 */
          var missed = 0;
          for (var id in pending) {
            if (!Object.prototype.hasOwnProperty.call(pending, id)) continue;
            if (pending[id] === 'r' && seen[id] === 0) { remind('done', '任务已完成', id); pending[id] = 'n'; missed++; }
          }
          if (missed) say('catchup ' + missed);
          say('seeded alive=' + syncAlive());
        }
        saveStore();
        finish();
      }).catch(function (e) { say('list failed ' + e); finish(); });
    } catch (e) { say('list threw ' + e); finish(); }
  }

  /* 提醒正文要显示会话标题；标题没见过就现查一次，最多等 1.5 秒，不能把提醒弄丢。 */
  function remind(kind, label, id) {
    var fired = false;
    var fire = function () { if (fired) return; fired = true; if (isSub(id)) return; tell(kind, label, titleOf(id), id); };
    if (!lastAsk[id] && !titles[id]) listSessions(false, fire);
    setTimeout(fire, 1500);
  }

  /* 页面刚打开时服务端不会再推一次状态，主动查一遍补上「正在跑」的和标题。 */
  function seed() { listSessions(true, null); }

  function wrapSocket() {
    var WS = window.WebSocket;
    if (!WS || WS.__dshWatch || !window.HarnessHost) return;
    var Hook = function (url, protocols) {
      var s = (protocols === undefined || protocols === null) ? new WS(url) : new WS(url, protocols);
      try {
        s.addEventListener('message', function (ev) { if (typeof ev.data === 'string') scan(ev.data); });
      } catch (e) { say('socket watch failed: ' + e); }
      return s;
    };
    Hook.prototype = WS.prototype;
    Hook.CONNECTING = WS.CONNECTING;
    Hook.OPEN = WS.OPEN;
    Hook.CLOSING = WS.CLOSING;
    Hook.CLOSED = WS.CLOSED;
    Hook.__dshWatch = true;
    window.WebSocket = Hook;
    say('websocket watched');
  }

  function install() { wrapFetch(); wrapSocket(); }

  install();
  syncAlive();
  seed();
  say('ready fetch=' + !!(window.fetch && window.fetch.__dshOpenHook) + ' ws=' + !!(window.WebSocket && window.WebSocket.__dshWatch));
  setTimeout(function () { install(); say('retry600 ws=' + !!(window.WebSocket && window.WebSocket.__dshWatch)); }, 600);
  setTimeout(function () { install(); say('retry2000 ws=' + !!(window.WebSocket && window.WebSocket.__dshWatch)); }, 2000);
  setTimeout(seed, 3000);
})();
