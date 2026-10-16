/* 出题条（学习进度详情 / AI 出题页共用）：模型两级下拉 + 套数/难度 seg + 开始生成
   模型一律取自 GET /ai/llm/config，绝不写死。
   下拉自己画：系统 select 在平板上会露出原生样式，两个下拉的宽度还会互相牵动。 */
window.PracticeGenBar = (function(){
  var SET_COUNTS = [1,2,3];
  var DIFFICULTIES = [
    { key: 'low', label: '低', hint: '基础记忆' },
    { key: 'medium', label: '中', hint: '理解应用' },
    { key: 'high', label: '高', hint: '综合易错' }
  ];
  var CHEV = '<svg class="gb-sel-c" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';

  function esc(s){ return PracticeShell ? PracticeShell.esc(s) : String(s == null ? '' : s); }

  /* .card 默认 overflow:hidden，向下展开的菜单会被剪在卡片里，看起来像被下面那块挡住。
     哪个卡片里开着下拉，就给那个卡片挂 menu-open，让它临时不裁剪。 */
  function syncCards(){
    var marked = document.querySelectorAll('.card.menu-open');
    for(var i=0;i<marked.length;i++) marked[i].classList.remove('menu-open');
    var open = document.querySelectorAll('.gb-sel.open');
    for(var j=0;j<open.length;j++){
      var card = open[j].closest('.card');
      if(card) card.classList.add('menu-open');
    }
  }
  function drop(sel){
    sel.classList.remove('open');
    var menu = sel.querySelector('.gb-sel-menu');
    var btn = sel.querySelector('.gb-sel-btn');
    if(menu) menu.hidden = true;
    if(btn) btn.setAttribute('aria-expanded', 'false');
    syncCards();
  }
  function raise(sel){
    closeOthers(sel);
    sel.classList.add('open');
    sel.querySelector('.gb-sel-menu').hidden = false;
    sel.querySelector('.gb-sel-btn').setAttribute('aria-expanded', 'true');
    syncCards();
  }
  function closeOthers(except){
    var open = document.querySelectorAll('.gb-sel.open');
    for(var i=0;i<open.length;i++){ if(open[i] !== except) drop(open[i]); }
  }
  /* 全局只挂一次：点下拉外面或按 Esc 都收起 */
  document.addEventListener('click', function(e){
    if(!e.target.closest || !e.target.closest('.gb-sel')) closeOthers(null);
  });
  document.addEventListener('keydown', function(e){
    if(e.key === 'Escape') closeOthers(null);
  });

  function selHtml(kind, key){
    return '<div class="gb-sel" data-sel="'+kind+'">'
      + '<button type="button" class="gb-sel-btn" aria-haspopup="listbox" aria-expanded="false">'
      + '<span class="gb-sel-k">'+key+'</span><span class="gb-sel-v">读取中…</span>'+CHEV
      + '</button><div class="gb-sel-menu" role="listbox" hidden></div></div>';
  }

  function optionHtml(value, attr, text, on){
    return '<button type="button" role="option" '+attr+'="'+esc(value)+'"'
      + ' aria-selected="'+(on?'true':'false')+'"'+(on?' class="on"':'')+'>'+esc(text)+'</button>';
  }

  /* 两个联动的下拉：先选分组，再在该分组的模型里选一个；任一项选定即写回全局出题配置 */
  function modelPickers(mount, opts){
    opts = opts || {};
    var state = { providers: [], current: null, busy: false, failed: false };
    var shownProvider = null; // 模型下拉当前展示的是哪个分组下的模型
    mount.classList.add('gb-models');
    mount.classList.remove('gb-grp');
    mount.innerHTML = selHtml('prov', '分组') + selHtml('model', '模型');
    var sels = { prov: mount.querySelector('[data-sel="prov"]'), model: mount.querySelector('[data-sel="model"]') };

    function providerOf(id){
      for(var i=0;i<state.providers.length;i++){
        if(state.providers[i].id === id) return state.providers[i];
      }
      return null;
    }
    function modelsOf(p){ return (p && p.models) || []; }

    function paint(){
      var p = providerOf(state.current && state.current.provider);
      var models = modelsOf(p);
      shownProvider = p ? p.id : null;
      var provVal = sels.prov.querySelector('.gb-sel-v');
      var mdlVal = sels.model.querySelector('.gb-sel-v');
      if(state.failed){ provVal.textContent = '读取失败'; mdlVal.textContent = '—'; }
      else if(!state.providers.length){ provVal.textContent = '没有可用分组'; mdlVal.textContent = '—'; }
      else {
        provVal.textContent = p ? (p.name || p.id) : '未选择';
        mdlVal.textContent = (state.current && state.current.model) || '—';
      }
      sels.prov.querySelector('.gb-sel-menu').innerHTML = state.providers.map(function(x){
        return optionHtml(x.id, 'data-prov', x.name || x.id, !!p && x.id === p.id);
      }).join('');
      sels.model.querySelector('.gb-sel-menu').innerHTML = models.map(function(m){
        return optionHtml(m, 'data-model', m, !!(state.current && state.current.model === m));
      }).join('');
      sels.prov.querySelector('.gb-sel-btn').disabled = state.busy || !state.providers.length;
      sels.model.querySelector('.gb-sel-btn').disabled = state.busy || !models.length;
      if(!sels.prov.querySelector('.gb-sel-menu').innerHTML) drop(sels.prov);
      if(!sels.model.querySelector('.gb-sel-menu').innerHTML) drop(sels.model);
    }

    function apply(prov, model){
      PracticeAPI.llmSelect(prov, model).then(function(){
        state.current = { provider: prov, model: model };
        paint();
        PracticeShell.toast('出题模型已切换');
        if(opts.onChange) opts.onChange(state.current);
      }).catch(function(err){
        PracticeShell.toast('切换失败：' + ((err && err.message) || '未知错误'));
        load();
      });
    }

    function chooseProvider(id){
      var p = providerOf(id);
      if(!p) return;
      var keep = modelsOf(p).indexOf(state.current && state.current.model) >= 0
        ? state.current.model : modelsOf(p)[0];
      if(!keep){ PracticeShell.toast('该分组没有可用模型'); return; }
      apply(id, keep);
    }

    mount.addEventListener('click', function(e){
      var sel = e.target.closest('.gb-sel');
      if(!sel) return;
      var trigger = e.target.closest('.gb-sel-btn');
      if(trigger){
        if(trigger.disabled) return;
        if(sel.classList.contains('open')) drop(sel); else raise(sel);
        return;
      }
      var item = e.target.closest('.gb-sel-menu button');
      if(!item || state.busy) return;
      drop(sel);
      if(item.dataset.prov != null) chooseProvider(item.dataset.prov);
      else if(item.dataset.model != null && shownProvider) apply(shownProvider, item.dataset.model);
    });

    function load(){
      return PracticeAPI.llmConfig().then(function(cfg){
        state.failed = false;
        state.providers = (cfg && cfg.providers) || [];
        state.current = (cfg && cfg.current) || null;
        window.__genProviders = state.providers; // 任务卡用它把 provider id 显示成分组名
        paint();
      }).catch(function(){
        state.failed = true;
        state.providers = [];
        state.current = null;
        paint();
      });
    }

    function setBusy(v){
      state.busy = !!v;
      drop(sels.prov); drop(sels.model);
      paint();
    }

    load();
    return { reload: load, setBusy: setBusy, state: state };
  }

  function create(mount, opts){
    opts = opts || {};
    var isUnified = !!opts.unified;
    var QUESTION_COUNTS = isUnified ? [20, 50, 100] : SET_COUNTS;
    var state = { sets: isUnified ? 20 : 1, difficulty: 'medium', busy: false, unified: isUnified, questionCount: isUnified ? 20 : null };

    mount.className = 'gen-bar';
    mount.innerHTML =
      '<div class="gb-models-slot"></div>' +
      '<div class="gb-sep"></div>' +
      '<div class="gb-choice gb-difficulty"><span class="gb-label">难度</span>' +
        '<div class="gb-grp seg" data-grp="difficulty" aria-label="题目难度选择">' +
          DIFFICULTIES.map(function(d){ return '<button type="button"'+(d.key==='medium'?' class="on"':'')+' data-difficulty="'+d.key+'" title="'+d.hint+'">'+d.label+'</button>'; }).join('') +
        '</div></div>' +
      (isUnified
        ? '<div class="gb-choice"><span class="gb-label">题数</span>' +
            '<div class="gb-grp seg" data-grp="qcount" aria-label="联合套题题数选择">' +
              QUESTION_COUNTS.map(function(n){ return '<button type="button"'+(n===state.questionCount?' class="on"':'')+' data-qcount="'+n+'" title="约 '+n+' 分钟">'+n+' 题</button>'; }).join('') +
            '</div>' +
            '<span class="gb-eta" id="gbEta">约 ' + state.questionCount + ' 分钟</span>' +
          '</div>'
        : '<div class="gb-choice"><span class="gb-label">套数</span>' +
            '<div class="gb-grp seg" data-grp="sets">' +
              QUESTION_COUNTS.map(function(n){ return '<button type="button"'+(n===1?' class="on"':'')+' data-sets="'+n+'">'+n+' 套</button>'; }).join('') +
            '</div></div>'
      ) +
      '<button type="button" class="btn pri gb-go">开始生成</button>';

    var pickers = modelPickers(mount.querySelector('.gb-models-slot'), { onChange: opts.onModelChange });
    var grpSets = mount.querySelector('[data-grp="sets"]');
    var grpQcount = mount.querySelector('[data-grp="qcount"]');
    var grpDifficulty = mount.querySelector('[data-grp="difficulty"]');
    var goBtn = mount.querySelector('.gb-go');
    var etaEl = mount.querySelector('#gbEta');

    function refreshEta(){
      if(!etaEl) return;
      var qc = state.questionCount || 20;
      etaEl.textContent = '约 ' + Math.max(5, Math.round(qc * 1.4)) + ' 分钟';
    }

    function setBusy(v){
      state.busy = !!v;
      goBtn.disabled = !!v;
      goBtn.textContent = v ? '生成中…' : '开始生成';
      if(grpSets) grpSets.querySelectorAll('button').forEach(function(c){ c.disabled = !!v; });
      if(grpQcount) grpQcount.querySelectorAll('button').forEach(function(c){ c.disabled = !!v; });
      grpDifficulty.querySelectorAll('button').forEach(function(c){ c.disabled = !!v; });
      pickers.setBusy(v);
    }

    if(grpSets){
      grpSets.addEventListener('click', function(e){
        var b = e.target.closest('button[data-sets]'); if(!b || state.busy) return;
        state.sets = parseInt(b.dataset.sets, 10) || 1;
        grpSets.querySelectorAll('button').forEach(function(c){ c.classList.toggle('on', c === b); });
      });
    }
    if(grpQcount){
      grpQcount.addEventListener('click', function(e){
        var b = e.target.closest('button[data-qcount]'); if(!b || state.busy) return;
        state.questionCount = parseInt(b.dataset.qcount, 10) || 20;
        grpQcount.querySelectorAll('button').forEach(function(c){ c.classList.toggle('on', c === b); });
        refreshEta();
      });
    }
    grpDifficulty.addEventListener('click', function(e){
      var b = e.target.closest('button[data-difficulty]'); if(!b || state.busy) return;
      state.difficulty = b.dataset.difficulty || 'medium';
      grpDifficulty.querySelectorAll('button').forEach(function(c){ c.classList.toggle('on', c === b); });
    });

    goBtn.addEventListener('click', function(){
      if(state.busy) return;
      if(isUnified){
        if(!opts.subject) return;
        var subj = opts.subject;
        setBusy(true);
        PracticeAPI.generationStart({
          subject_id: subj.subject_id,
          subject_ids: subj.subject_ids || [subj.subject_id],
          mode: 'unified',
          question_count: state.questionCount,
          difficulty: state.difficulty
        }).then(function(res){
          var eta = (res && res.estimated_minutes) || Math.max(5, Math.round(state.questionCount * 1.4));
          PracticeShell.toast('已开始生成联合套题 · ' + state.questionCount + ' 题 · 约 ' + eta + ' 分钟', {
            actionLabel: '看任务',
            onAction: function(){ location.href = 'generation.html'; }
          });
          if(opts.onStarted) opts.onStarted();
          else setBusy(false);
        }).catch(function(err){
          setBusy(false);
          PracticeShell.toast('启动失败：' + ((err && err.message) || '未知错误'));
        });
        return;
      }
      if(!opts.topic) return;
      var topic = opts.topic;
      setBusy(true);
      PracticeAPI.generationStart({
        subject_id: topic.subject_id,
        topic_id: topic.topic_id,
        set_count: state.sets,
        difficulty: state.difficulty
      }).then(function(){
        PracticeShell.toast('已开始生成 ' + state.sets + ' 套 · 难度' + ({low:'低', medium:'中', high:'高'}[state.difficulty] || '中'), {
          actionLabel: '看任务',
          onAction: function(){ location.href = 'generation.html'; }
        });
        if(opts.onStarted) opts.onStarted();
        else setBusy(false);
      }).catch(function(err){
        setBusy(false);
        PracticeShell.toast('启动失败：' + ((err && err.message) || '未知错误'));
      });
    });

    if(isUnified && opts.subject && opts.subject.running) setBusy(true);
    if(!isUnified && opts.topic && opts.topic.running) setBusy(true);
    return { reload: pickers.reload, setBusy: setBusy, state: state };
  }

  /* 只要模型下拉（AI 出题页的「出题模型」卡片），选定即切换全局出题模型 */
  function modelOnly(mount, opts){
    opts = opts || {};
    return modelPickers(mount, { onChange: opts.onChange });
  }

  return { create: create, modelOnly: modelOnly };
})();
