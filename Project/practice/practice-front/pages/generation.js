(function(){
  var box = $('taskList');
  if(!box) return;

  var TOPICS = {};      // topic_id -> topic（含 subject_id / topic_name）
  var tasks = [];
  var timer = null;
  var newBar = null;

  PracticeAPI.progress().then(function(res){
    ((res && res.subjects) || []).forEach(function(sub){
      (sub.topics || []).forEach(function(t){
        t.subject_id = t.subject_id || sub.subject_id;
        t.subject_name = t.subject_name || sub.subject_name;
        TOPICS[t.topic_id] = t;
      });
    });
    maybeNewTask();
    // 考点表比任务列表晚到一步时，首帧会拿占位题集名兜底；到齐后重渲染一次，标题才是考点名
    if(tasks.length) render();
  }).catch(function(){});

  PracticeGenBar.modelOnly($('modelChips'), {
    onChange: function(){ if(newBar) newBar.reload(); }
  });

  var DEL_SVG = PracticeShell.ico('trash');

  PracticeShell.swipe({
    actWidth: 88,
    onDelete: function(w){ askDelete(w); },
    menu: function(w){
      var t = byId(w.dataset.id);
      var items = [];
      if(t && (t.status === 'failed' || t.status === 'cancelled')){
        items.push({ label: '重试', onClick: function(){ doRetry(w); } });
      }
      items.push({ label: '复制 ID', onClick: function(){ copyTaskId(w); } });
      items.push({ label: '删除', danger: true, onClick: function(){ askDelete(w); } });
      return items;
    }
  });

  function copyTaskId(w){
    var id = w.dataset.id || '';
    var done = function(){ PracticeShell.toast('已复制 ID：' + id); };
    var fail = function(err){ PracticeShell.toast('复制失败：' + ((err && err.message) || '请长按 ID 文本手动复制')); };
    if(navigator.clipboard && navigator.clipboard.writeText){
      navigator.clipboard.writeText(id).then(done, function(){
        legacyCopy(id) ? done() : fail(new Error('剪贴板不可用'));
      });
    } else if(legacyCopy(id)){ done(); }
    else { fail(new Error('当前浏览器不支持剪贴板 API')); }
  }
  /* 旧浏览器 / 非安全上下文下 navigator.clipboard 不可用；回退到隐藏 textarea + execCommand */
  function legacyCopy(text){
    try{
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch(e){ return false; }
  }

  function byId(id){
    for(var i = 0; i < tasks.length; i++){ if(tasks[i].task_id === id) return tasks[i]; }
    return null;
  }
  function askDelete(w){
    PracticeShell.confirm('删除出题任务', '删除后这条任务记录不再显示。', { okText: '删除', danger: true })
      .then(function(yes){
        if(!yes) return;
        PracticeAPI.generationDelete(w.dataset.id).then(function(){
          PracticeShell.toast('已删除'); load();
        }).catch(function(err){ PracticeShell.toast('删除失败：' + ((err && err.message) || '未知错误')); });
      });
  }
  function doRetry(taskId){
    markBtn(taskId, '.act-retry', true, '重试中…');
    PracticeAPI.generationRetry(taskId).then(function(){
      PracticeShell.toast('该任务已重新排队，从第一个流程继续补未完成的套数'); load();
    }).catch(function(err){
      markBtn(taskId, '.act-retry', false, '重试');
      PracticeShell.toast('重试失败：' + ((err && err.message) || '未知错误'));
    });
  }
  function doCancel(taskId){
    markBtn(taskId, '.act-cancel', true, '取消中…');
    PracticeAPI.generationCancel(taskId).then(function(){
      PracticeShell.toast('正在取消'); load();
    }).catch(function(err){
      markBtn(taskId, '.act-cancel', false, '取消');
      PracticeShell.toast('取消失败：' + ((err && err.message) || '未知错误'));
    });
  }
  /* 行内和弹窗里可能同时有同一个任务的按钮：按 data-id 一起置灰，避免只锁一处 */
  function markBtn(taskId, sel, disable, text){
    var list = document.querySelectorAll('[data-task="' + String(taskId).replace(/"/g, '') + '"]' + sel);
    for(var i = 0; i < list.length; i++){
      list[i].disabled = !!disable;
      if(text) list[i].textContent = text;
    }
  }

  function statusText(st){
    if(st === 'completed' || st === 'succeeded') return '已完成';
    if(st === 'failed') return '失败';
    if(st === 'cancelled') return '已取消';
    if(st === 'cancel_requested') return '取消中';
    if(st === 'running') return '生成中';
    return '排队中';
  }
  function statusPill(st){
    var cls = (st === 'completed' || st === 'succeeded') ? 'ok'
      : st === 'failed' ? 'bad'
      : st === 'cancelled' ? ''
      : st === 'cancel_requested' ? 'warn' : 'info';
    return '<span class="pill ' + cls + '">' + statusText(st) + '</span>';
  }
  function isActive(t){
    return t.status === 'pending' || t.status === 'running' || t.status === 'cancel_requested';
  }
  function modelName(t){
    // 当前选中模型（picker 切过之后）优先；没切过就回退任务自带的 result.model 快照。
    var cur = currentSelection;
    if(cur && cur.provider && cur.model){
      var providers = window.__genProviders || [];
      var hit = false;
      for(var i=0;i<providers.length;i++){
        var p = providers[i];
        if(p.id === cur.provider && (p.models || []).indexOf(cur.model) >= 0){
          hit = true;
          return (p.name || p.id) + ' · ' + cur.model;
        }
      }
      if(hit) return cur.provider + ' · ' + cur.model;
    }
    var m = t.model || {};
    if(!m.model) return '';
    var name = m.model;
    ((window.__genProviders || [])).forEach(function(p){
      if(p.id === m.provider && (p.models || []).indexOf(m.model) >= 0) name = (p.name || p.id) + ' · ' + m.model;
    });
    return name;
  }
  function topicName(t){
    var tp = TOPICS[t.topic_id];
    if(tp) return tp.topic_name;
    // 考点不在叶子表里（从科目节点直接出题）时退回任务自带的名字；占位题集名要去掉后缀，
    // 否则和行尾的「AI 生成中」重复。再退回已导入题集标题里的考点段。
    var ph = ((t.result || {}).placeholder || {}).title || '';
    if(ph) return ph.replace(/·AI生成中$/, '');
    var bits = ((((t.result || {}).sets || [])[0] || {}).title || '').split('·');
    return bits.length >= 2 ? bits[bits.length - 2] : '出题任务';
  }
  function minutesBetween(a, b){ return Math.max(0, Math.round((b.getTime() - a.getTime()) / 60000)); }
  function spanText(mins){
    return mins >= 60 ? Math.floor(mins / 60) + ' 时 ' + (mins % 60) + ' 分' : mins + ' 分';
  }
  function usedText(t){
    var created = t.created_at ? new Date(t.created_at) : null;
    if(!created || isNaN(created.getTime())) return '';
    var end = t.finished_at ? new Date(t.finished_at) : null;
    if(end && !isNaN(end.getTime())) return '用时 ' + spanText(minutesBetween(created, end));
    if(isActive(t)) return '已跑 ' + spanText(minutesBetween(created, new Date()));
    return '';
  }
  function timeTag(t){
    // 列表行只留"哪一条 + 什么时候"，格式与练习记录列表一致（月.日 时:分，本地时区）
    var created = t.created_at ? new Date(t.created_at) : null;
    if(!created || isNaN(created.getTime())) return '';
    var out = fmtMonthDayTime(created) + ' 发起';
    var used = usedText(t);
    if(used) out += ' · ' + used;
    return out;
  }

  /* 列表行第二行：只放时间；过程细节（批次/复核/校验/模型）都在点开后的弹窗里 */
  function subLine(t){ return timeTag(t); }

  function taskRow(t){
    var acts = '';
    if(isActive(t)) acts += '<button type="button" class="btn sm act-cancel" data-task="' + esc(t.task_id) + '">取消</button>';
    else if(t.status === 'failed' || t.status === 'cancelled') acts += '<button type="button" class="btn sm act-retry" data-task="' + esc(t.task_id) + '">重试</button>';
    else acts += '<a class="btn sm" href="questionbank.html">查看</a>';
    // 整行可点开看详情，行内只留考点、时间、状态，撑不高列表
    return '<div class="swipe" data-id="' + esc(t.task_id) + '">'
      + '<div class="swipe-acts"><button type="button" class="act del" tabindex="-1">' + DEL_SVG + '删除</button></div>'
      + '<div class="swipe-card" tabindex="0" role="button" aria-label="' + esc(topicName(t) + ' 出题详情') + '"><div class="task">'
      + '<div class="bd"><div class="t">' + esc(topicName(t)) + '</div><div class="s">' + esc(subLine(t)) + '</div></div>'
      + statusPill(t.status) + acts
      + '</div></div></div>';
  }

  /* ---------- 详情弹窗：批次、事实复核、校验、日志都在这里，列表只留一行时间 ---------- */
  var openTaskId = null, infoHandle = null;
  var KIND_CN = { pass:'通过', premise:'前提不成立', no_answer:'没有正解', multi:'多个正解',
                  answer:'与标注不符', unsure:'存疑', unchecked:'未复核到' };

  function hms(ts){
    var d = ts ? new Date(ts) : null;
    return (d && !isNaN(d)) ? pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds()) : '';
  }
  function sec(title, body){ return body ? '<div class="info-sec"><h5>' + esc(title) + '</h5>' + body + '</div>' : ''; }
  function kvList(list){
    return '<dl class="info-dl">' + list.map(function(x){
      // value 字段若是字符串且不含 '<' 直接当文本；含 '<' 视为受信任的 HTML 片段（点行内链接/自定义 span）。
      // 行内 HTML：用 data-k 标识语义键，便于后续局部替换（模型切换后只更新那一行）。
      var val = x[1];
      var html = (typeof val === 'string' && val.indexOf('<') >= 0) ? val : esc(val);
      return '<dt>' + esc(x[0]) + '</dt><dd data-k="' + esc(x[0]) + '">' + html + '</dd>';
    }).join('') + '</dl>';
  }
  function setLines(sets){
    if(!sets.length) return '';
    return '<ul class="info-list">' + sets.map(function(s){
      var w = s.warnings || [];
      var head = esc(s.title) + ' · ' + (s.question_count || 0) + ' 题 · '
        + (s.imported ? '已导入' : (s.dry_run ? '仅校验未入库' : '未导入'));
      var sub = w.length
        ? '校验 ' + w.length + ' 项：' + w.slice(0, 4).map(function(x){
            return '第' + ((x.question_index || 0) + 1) + '题 ' + (x.message || x.code || '');
          }).join('；') + (w.length > 4 ? ' 等' : '')
        : '校验无异常';
      return '<li>' + head + '<div class="info-sub">' + esc(sub) + '</div></li>';
    }).join('') + '</ul>';
  }
  function batchTable(batches){
    if(!batches.length) return '';
    var rows = batches.map(function(b){
      var tk = b.tokens || {};
      return '<tr><td>' + (b.set_index != null ? (b.set_index + 1) + '-' + b.batch : b.batch) + '</td>'
        + '<td>' + (b.requested || 0) + '</td><td>' + (b.generated || 0) + '</td><td>' + (b.kept || 0) + '</td>'
        + '<td>' + ((b.gate_dropped || 0) + (b.dup_dropped || 0)) + '</td>'
        + '<td>' + (b.failed ? '失败' : Math.round((b.duration_ms || 0) / 1000) + 's') + '</td>'
        + '<td>' + (b.attempt || 1) + '</td>'
        + '<td>' + ((tk.prompt || 0) + (tk.completion || 0)) + '</td></tr>';
    }).join('');
    return '<table class="info-tb"><thead><tr><th>批次</th><th>请求</th><th>生成</th><th>收录</th>'
      + '<th>剔除</th><th>耗时</th><th>尝试</th><th>token</th></tr></thead><tbody>' + rows + '</tbody></table>';
  }
  function reviewBlock(fr){
    if(!fr) return '';
    var kinds = Object.keys(fr.by_kind || {}).map(function(k){
      return (KIND_CN[k] || k) + '×' + fr.by_kind[k];
    }).join('、');
    var bits = [fr.chunks + ' 条会话查 ' + (fr.checked || 0) + ' 题', '剔除 ' + (fr.dropped || 0),
                '存疑 ' + (fr.unsure || 0), '未复核到 ' + (fr.errors || 0)];
    var out = '<div class="info-sum">' + esc(bits.join(' · ')) + (kinds ? '　' + esc(kinds) : '') + '</div>';
    var bad = (fr.items || []).filter(function(x){ return x.verdict && x.verdict !== 'pass'; });
    if(bad.length){
      out += '<ul class="info-list">' + bad.map(function(x){
        return '<li>第' + x.no + '题 ' + esc(KIND_CN[x.verdict] || x.verdict)
          + (x.choice ? '（复核选 ' + esc(x.choice) + '）' : '') + '：' + esc(x.reason || '')
          + '<div class="info-sub">' + esc(x.stem || '') + '</div></li>';
      }).join('') + '</ul>';
    }
    return out;
  }
  function logLines(logs){
    if(!logs.length) return '';
    return '<div class="info-log">' + logs.slice().reverse().map(function(l){
      return '<div class="' + esc(l.level || 'info') + '"><i>' + hms(l.ts) + '</i><span>' + esc(l.message) + '</span></div>';
    }).join('') + '</div>';
  }
  function detailHtml(t){
    var r = t.result || {}, sets = r.sets || [], batches = r.batches || [];
    var tp = TOPICS[t.topic_id] || {};
    var imported = sets.filter(function(s){ return s.imported; });
    var qcount = sets.reduce(function(s, x){ return s + (x.question_count || 0); }, 0);
    var tk = r.tokens || {};
    var rows = [['状态', statusText(t.status)],
                ['科目·考点', ((tp.subject_name || '') + (tp.subject_name ? ' · ' : '')) + topicName(t)],
                ['发起', t.created_at ? fmtDateTime(new Date(t.created_at)) : '—'],
                [isActive(t) ? '已跑' : '结束', isActive(t) ? usedText(t).replace('已跑 ', '')
                  : (t.finished_at ? fmtDateTime(new Date(t.finished_at)) : '—')],
                ['难度', ({low:'低', medium:'中', high:'高'}[t.difficulty] || '中')],
                 ['套数', imported.length + ' / ' + (t.set_count || 1) + ' 套' + (t.dry_run ? '（仅校验不入库）' : '')],
                ['题数', qcount + ' 题']];
    var model = modelName(t);
    if(model){
      // 「模型」那一行整行可点：点击后弹 picker 切模型；切完刷新详情，再点重试就用新模型跑。
      rows.push(['模型', '<a class="kv-link" data-act="switch-model" data-task="' + esc(t.task_id) + '" href="javascript:void(0)">' + esc(model) + '</a><span class="kv-hint"> · 点此切换</span>']);
    }
    if(tk.prompt || tk.completion) rows.push(['token', 'prompt ' + (tk.prompt || 0) + ' · completion ' + (tk.completion || 0)]);
    if((r.retry || {}).count) rows.push(['重跑', r.retry.count + ' 次']);
    if(t.error) rows.push(['错误', String(t.error).replace(/\s+/g, ' ')]);
    rows.push(['任务号', t.task_id]);
    return sec('基本信息', kvList(rows))
      + sec('批次（套-批）', batchTable(batches))
      + sec('事实复核', reviewBlock(r.fact_review))
      + sec('题集', setLines(sets))
      + sec('过程日志', logLines(r.logs || []));
  }
  function detailFoot(t){
    var btns = [];
    if(isActive(t)) btns.push('<button type="button" class="btn sm act-cancel" data-task="' + esc(t.task_id) + '">取消</button>');
    else if(t.status === 'failed' || t.status === 'cancelled') btns.push('<button type="button" class="btn sm act-retry" data-task="' + esc(t.task_id) + '">重试</button>');
    if(t.status === 'completed' && ((t.result || {}).sets || []).length) btns.push('<a class="btn sm" href="questionbank.html">查看题集</a>');
    btns.push('<button type="button" class="btn sm pri" data-info-close>关闭</button>');
    return btns.join('');
  }
  function openDetail(t){
    openTaskId = t.task_id;
    infoHandle = PracticeShell.infoBox({
      title: topicName(t) + ' · ' + statusText(t.status),
      html: detailHtml(t), foot: detailFoot(t),
      onClose: function(){ openTaskId = null; infoHandle = null; }
    });
    // 缓存当前选中模型：详情弹窗的「模型」行需要它显示；picker 用它标"当前"项。
    // 没拉过才拉；切完模型后 currentSelection 已被 picker 路径覆盖，这里拉不拉都无所谓。
    if(!currentSelection){
      PracticeAPI.llmConfig().then(function(cfg){
        currentSelection = (cfg && cfg.current) || null;
        updateModelRowInDetail();
      }).catch(function(){});
    }
  }
  function refreshDetail(){
    if(!openTaskId || !infoHandle) return;
    var t = byId(openTaskId);
    if(!t){ PracticeShell.closeInfo(); return; }
    // 轮询会整块换掉正文，读过的滚动位置要按回去，否则每 4 秒跳回顶部
    var bd = document.querySelector('.dlg-info .info-bd'), top = bd ? bd.scrollTop : 0;
    infoHandle.update(topicName(t) + ' · ' + statusText(t.status), detailHtml(t), detailFoot(t));
    bd = document.querySelector('.dlg-info .info-bd');
    if(bd) bd.scrollTop = top;
  }

  box.addEventListener('keydown', function(e){
    if(e.key !== 'Enter' && e.key !== ' ') return;
    var card = e.target.closest ? e.target.closest('.swipe-card') : null;
    if(!card) return;
    e.preventDefault();
    var w = card.closest('.swipe'), t = w && byId(w.dataset.id);
    if(t) openDetail(t);
  });

  function render(){
    var active = tasks.filter(isActive).length;
    PracticeShell.head('AI 出题', tasks.length + ' 个任务 · ' + active + ' 个进行中');
    box.innerHTML = tasks.length
      ? tasks.map(taskRow).join('')
      : '<div class="empty">还没有出题任务</div>';
    refreshDetail();   // 弹窗开着的时候，轮询到的新进度要跟着刷
  }

  function load(){
    return PracticeAPI.generationTasks().then(function(res){
      tasks = (res && res.tasks) || [];
      tasks.sort(function(a, b){ return String(b.updated_at || '').localeCompare(String(a.updated_at || '')); });
      render();
      schedule();
    }).catch(function(err){
      box.innerHTML = '<div class="empty">加载失败：' + esc((err && err.message) || '未知错误') + '</div>';
      schedule();
    });
  }

  function schedule(){
    clearTimeout(timer);
    var active = tasks.filter(isActive).length;
    timer = setTimeout(load, active ? 4000 : 20000);
  }

  box.addEventListener('click', function(e){
    var btn = e.target.closest('.act-cancel,.act-retry');
    if(btn){
      var owner = btn.closest('.swipe');
      var id = btn.dataset.task || (owner && owner.dataset.id);
      if(!id) return;
      if(e.target.closest('.act-cancel')) doCancel(id); else doRetry(id);
      return;
    }
    if(e.target.closest('a,button,.act')) return;         // 按钮和左滑动作不冒泡成"点开详情"
    var w = e.target.closest('.swipe');
    if(!w || w.dataset.justDrag || w.classList.contains('open')) return;
    var t = byId(w.dataset.id);
    if(t) openDetail(t);
  });

  /* 弹窗底部的取消/重试：与列表行同一套逻辑，按 data-task 找回那条任务 */
  document.addEventListener('click', function(e){
    if(!e.target.closest || !e.target.closest('.dlg-info')) return;
    if(e.target.closest('[data-info-close]')){ PracticeShell.closeInfo(); return; }
    var btn = e.target.closest('.act-cancel,.act-retry');
    if(!btn || !btn.dataset.task) return;
    if(e.target.closest('.act-cancel')) doCancel(btn.dataset.task); else doRetry(btn.dataset.task);
    return;
  });
  /* 「模型」行点击切换：弹一个独立的浮层 picker（不复用 infoBox——infoBox 是单例，会顶掉详情弹窗）。
   * 切换写入 ai_llm.json；选完后只关 picker，不动详情；详情里的「模型」行读 currentSelection 缓存，
   * 切完模型立即局部更新那一行。后续重试任务会用新模型（_gen_worker 启动时 llm.load_provider() 读最新选择）。
   */
  document.addEventListener('click', function(e){
    var a = e.target.closest && e.target.closest('[data-act="switch-model"]');
    if(!a) return;
    e.preventDefault();
    e.stopPropagation();
    openModelSwitcher();
  });

  // 当前选中的模型（写一次读多次：详情弹窗用它显示 model 行，picker 用它标当前项）。
  var currentSelection = null;   // {provider, model}

  function openModelSwitcher(){
    PracticeAPI.llmConfig().then(function(cfg){
      var providers = (cfg && cfg.providers) || [];
      currentSelection = (cfg && cfg.current) || null;
      if(!providers.length){
        PracticeShell.toast('没有可用的模型配置');
        return;
      }
      showPicker(providers, currentSelection);
    }).catch(function(err){
      PracticeShell.toast('加载模型列表失败：' + ((err && err.message) || '未知错误'));
    });
  }

  // 独立浮层：与详情弹窗并存，不互相影响。点遮罩或 × 才关闭；选项点击在事件代理里拦掉冒泡。
  var _picker;
  function showPicker(providers, current){
    if(!_picker){
      _picker = document.createElement('div');
      _picker.className = 'dlg dlg-picker';
      _picker.innerHTML = '<div class="dlg-box picker-box" role="dialog" aria-modal="true">'
        + '<div class="picker-hd"><h4>切换出题模型</h4><button type="button" class="picker-x" aria-label="关闭">×</button></div>'
        + '<div class="picker-bd"></div></div>';
      document.body.appendChild(_picker);
      // 遮罩 / × 关闭；选项点击单独走 picker-bd 上的代理
      _picker.addEventListener('click', function(ev){
        if(ev.target === _picker || ev.target.closest('.picker-x')) closePicker();
      });
    }
    var bd = _picker.querySelector('.picker-bd');
    bd.innerHTML = renderModelPicker(providers, current);
    _picker.classList.add('on');
    document.body.classList.add('dlg-open');
    bindPickerClicks();
  }
  function closePicker(){
    if(!_picker) return;
    _picker.classList.remove('on');
    // infoBox 详情弹窗已挂在 body.dlg-open 上时不要摘；只在 picker 自己是唯一遮罩时才摘
    if(!document.querySelector('.dlg-info.on')) document.body.classList.remove('dlg-open');
  }

  // 选项点击走 picker-bd 代理，避开外层遮罩关闭逻辑
  function bindPickerClicks(){
    if(!_picker) return;
    var bd = _picker.querySelector('.picker-bd');
    if(bd._bound) return;
    bd._bound = true;
    bd.addEventListener('click', function(ev){
      var it = ev.target.closest('[data-pick-prov][data-pick-mod]');
      if(!it) return;
      ev.preventDefault();
      ev.stopPropagation();
      var prov = it.dataset.pickProv, mod = it.dataset.pickMod;
      PracticeAPI.llmSelect(prov, mod).then(function(){
        currentSelection = { provider: prov, model: mod };
        PracticeShell.toast('已切换到 ' + prov + ' / ' + mod + '；下次重试生效');
        closePicker();
        updateModelRowInDetail();
      }).catch(function(err){
        PracticeShell.toast('切换失败：' + ((err && err.message) || '未知错误'));
      });
    });
  }

  // 详情弹窗开着时，把模型那一行原地替换成新模型；不开着则下次 openDetail 自动用 currentSelection。
  function updateModelRowInDetail(){
    var dd = document.querySelector('.dlg-info .info-dl dd[data-k="model"]');
    if(!dd || !currentSelection) return;
    dd.innerHTML = '<a class="kv-link" data-act="switch-model" href="javascript:void(0)">'
      + esc(modelLabel(currentSelection)) + '</a>'
      + '<span class="kv-hint"> · 点此切换</span>';
  }

  // 把 {provider, model} 渲染成可读字符串："分组名 · model"（分组名查 window.__genProviders）
  function modelLabel(sel){
    if(!sel) return '';
    var name = sel.model;
    var providers = window.__genProviders || [];
    for(var i=0;i<providers.length;i++){
      var p = providers[i];
      if(p.id === sel.provider && (p.models || []).indexOf(sel.model) >= 0){
        return (p.name || p.id) + ' · ' + sel.model;
      }
    }
    return sel.provider + ' · ' + sel.model;
  }

  function renderModelPicker(providers, current){
    var groups = providers.map(function(p){
      var models = (p.models || []).map(function(m){
        var active = current && (p.id === current.provider && m === current.model);
        return '<li><a href="javascript:void(0)" class="picker-item' + (active ? ' active' : '')
          + '" data-pick-prov="' + esc(p.id) + '" data-pick-mod="' + esc(m) + '">'
          + esc(m) + (active ? '（当前）' : '') + '</a></li>';
      }).join('');
      return '<div class="picker-group"><h5>' + esc(p.name || p.id) + '</h5><ul>' + models + '</ul></div>';
    }).join('');
    return '<div class="picker-list">' + groups
      + '<p class="picker-hint">点击任一选项即切换；切完点本页的「重试」会用新模型继续跑。</p></div>';
  }

  /* ?topic=<id>：从进度页带考点进来，展开出题条 */
  function maybeNewTask(){
    var tid = new URLSearchParams(location.search).get('topic');
    if(!tid || !TOPICS[tid]) return;
    var t = TOPICS[tid];
    $('newTaskCard').hidden = false;
    $('newTaskTopic').textContent = (t.subject_name || '') + ' · ' + t.topic_name;
    newBar = PracticeGenBar.create($('newTaskBar'), {
      topic: { subject_id: t.subject_id, topic_id: t.topic_id },
      onStarted: function(){ setTimeout(function(){ location.href = 'generation.html'; }, 900); }
    });
  }
  var esc = PracticeShell.esc;

  if(location.hash === '#settings'){
    var card = $('modelChips').closest('.card');
    card.scrollIntoView({ block: 'center' });
    card.classList.add('flash');
    setTimeout(function(){ card.classList.remove('flash'); }, 1400);
  }
  if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
    PracticeUI.pullRefresh({onRefresh: load});
  }
  load();
})();
