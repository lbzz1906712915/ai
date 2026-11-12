(function(){
  var section = $('qbSection');
  if(!section) return;

  var allSets = [];
  var subjectList = [];
  var activeTopic = 'all'; // 'all' | 考点标签（只列题集里真的出现的考点）
  var genPollTimer = null;
  /* 三个板块：公共科目 / 数学 / 时政。折叠状态记在本地，重进题库保持上次的样子。 */
  var BOARDS = [
    {key: 'public', name: '公共科目'},
    {key: 'math', name: '数学'},
    {key: 'shizheng', name: '时政'}
  ];
  var MATH_SUBJECTS = /^(高等数学|线性代数|概率论与数理统计)$/;
  var collapsed = {};
  try{
    var saved = JSON.parse(localStorage.getItem('qb-board-collapsed') || '{}');
    if(saved && typeof saved === 'object') collapsed = saved;
  }catch(_e){ collapsed = {}; }
  function saveCollapsed(){
    try{ localStorage.setItem('qb-board-collapsed', JSON.stringify(collapsed)); }catch(_e){}
  }
  // 骨架只在慢请求（>160ms）时出现：接口快就直接出真实列表
  var skeleton = setUpSkeleton(section, 'list');

  var DEL_SVG = PracticeShell.ico('trash');
  var STUDY_SVG = PracticeShell.ico('book');

  PracticeShell.head('题库', '', '<a class="btn sm" href="generation.html">AI 出题</a>');

  PracticeShell.swipe({
    actWidth: 88,
    onDelete: askDelete,
    menu: function(w){
      var items = [];
      
      items.push({label:'复制ID', onClick:function(){ copySetId(w); }});
       if(!w.dataset.generating) items.push({label:'重置作答', danger:true, onClick:function(){ askReset(w); }});
      items.push({label:'删除', danger:true, onClick:function(){ askDelete(w); }});
      return items;
    }
  });

  // 题集 ID 是接口里认套题的号，复制走统一降级；复制不成也把号显示出来，肉眼还能读。
  function copySetId(w){
    var id = w.dataset.id || '';
    if(!id){ PracticeShell.toast('这一条没有 ID'); return; }
    PracticeShell.copyText(id).then(function(ok){ PracticeShell.toast(ok ? 'ID 已复制：'+id : id); });
  }

  function subjectById(id){
    for(var i=0;i<subjectList.length;i++){ if(subjectList[i].id === id) return subjectList[i]; }
    return null;
  }

  function modelName(set){
    var gm = set.generation_model;
    return (gm && gm.model) ? String(gm.model) : '';
  }

  function goPractice(w){
    window.location.href = 'quiz.html?set=' + encodeURIComponent(w.dataset.id) + '&from=questionbank';
  }

  function askReset(w){
    var name = w.dataset.name || '该题集';
    PracticeShell.confirm('重置《'+name+'》','将清空这套题的进行中作答、草稿和历史练习记录，但保留题目。此操作不可恢复。',{okText:'重置',danger:true}).then(function(yes){
      if(!yes) return;
      PracticeAPI.resetQuestionSet(w.dataset.id).then(function(){
        PracticeShell.toast('已重置作答');
        return load();
      }).catch(function(error){
        PracticeShell.toast('重置失败：'+(error.message||'未知错误'));
      });
    });
  }

  function askDelete(w){
    var name = w.dataset.name || '该题集';
    PracticeShell.confirm('删除《'+name+'》','删除后不可恢复，题目本身保留在题库中。',{okText:'删除',danger:true}).then(function(yes){
      if(!yes) return;
      PracticeAPI.deleteQuestionSet(w.dataset.id).then(function(){
        PracticeShell.toast('已删除');
        return load();
      }).catch(function(error){
        PracticeShell.toast('删除失败：'+(error.message||'未知错误'));
      });
    });
  }

  function genTime(set){
    // 生成时间 = 题集入库时间，格式与练习记录、AI 出题列表一致
    var d = set.created_at ? new Date(set.created_at) : null;
    return (d && !isNaN(d.getTime())) ? fmtMonthDayTime(d) : '';
  }

  /* ---------- 学习入口（时政题卡片右侧「学习」）----------
     不做弹窗：直接跳答题页的学习模式 quiz.html?set=<id>&study=1，
     只读看题（题干 + 标绿正解 + 解析），选项顺序打乱，全程不进草稿层。 */
  function goStudy(setId){
    window.location.href = 'quiz.html?set=' + encodeURIComponent(setId) + '&study=1';
  }

  function setCard(set){
    var generating = set.status === 'generating';
    var name = set.title || '未命名题集';
    var model = modelName(set);
    var isMath = /^(高等数学|线性代数|概率论与数理统计)$/.test(subjectNameOf(set));
    // 有进行中会话（未交卷）就显示进度：包括已答够交卷门槛但没交卷的情况，
    // 否则答够后进度条消失，用户会以为作答丢了或整套题"不见了"；
    // 交卷后没有进行中会话，恢复成普通卡片。
    var answered = set.answered_count || 0;
    var total = set.question_count || 0;
    var ing = !generating && !!set.has_active_session && answered > 0 && total > 0;
    var pct = total ? Math.min(100, Math.round(answered * 100 / total)) : 0;
    var foot;
    if(generating){
      foot = '<span class="m"><span class="spin" aria-hidden="true"></span>生成中</span>';
    } else {
      // 题数不占单独一行了（考点标签上已有汇总）；进行中的比例排最前，长尾被省略也先看到。
      var meta = [];
      if(ing){
        meta.push('已答 '+answered+'/'+total+' · '+pct+'%');
        // 答够 10 题就能交卷，不必等整份题集答完（与答题页交卷门槛一致）。
        if(answered >= 10 || answered >= total) meta.push('待交卷');
      }
      meta.push(genTime(set) || (total+' 题'));
      var difficulty = {low:'低', medium:'中', high:'高'}[set.difficulty];
      if(difficulty) meta.push('难度 '+difficulty);
      foot = '<span class="m">'+escapeHtml(meta.join(' · '))+'</span>';
    }
    // 卡片左滑动作区「学习」（删除左侧）：跳答题页学习模式（只读看题，不进答题）。
    // 时政板块与导入的原卷题集（真题整卷/时政月度）都给学习入口；AI 生成套题仍以答题为主。
    var isImported = set.source === 'true_exam_import' || set.source === 'current_affairs_import' || set.source === 'ai_special_import';
    var studyAct = (!generating && (boardOf(set) === 'shizheng' || isImported))
      ? '<button type="button" class="act study" tabindex="-1">'+STUDY_SVG+'学习</button>' : '';
    var showModel = model;
    return '<div class="swipe" data-id="'+escapeHtml(set.id)+'" data-name="'+escapeHtml(name)+'"'
      + (generating ? ' data-generating="1"' : '') + '>'
      + '<div class="swipe-acts">'+studyAct+'<button type="button" class="act del" tabindex="-1">'+DEL_SVG+'删除</button></div>'
      + '<div class="swipe-card qb-set-card'+(isMath ? ' is-math' : '')+(ing ? ' qb-ing' : '')+(generating ? ' busy' : '')+'">'
      +   (showModel ? '<span class="qb-model" title="'+escapeHtml(model)+'">'+escapeHtml(model)+'</span>' : '')
      +   '<div class="t">'+escapeHtml(name)+'</div>'
      +   (ing ? '<span class="bar qb-bar" role="img" aria-label="已答 '+answered+' 题，共 '+total+' 题"><i style="width:'+pct+'%"></i></span>' : '')
      +   '<div class="f">'+foot+'</div>'
      + '</div></div>';
  }

  /* 标签 = 题集里真实存在的考点，一个都没有就不出现。
     题集标题规范是「科目类别·考点·第N套」（AI 出题按这个格式生成），取末尾「第N套」前一段就是考点；
     不符合规范的旧题集退回科目名，宁可粗一点也不编造标签。 */
  function topicOf(set){
    var segs = String(set.title || '').split('·').map(function(x){ return x.trim(); }).filter(Boolean);
    var last = segs.length ? segs[segs.length-1] : '';
    if(segs.length >= 3 && /^第.+套$/.test(last)) return segs[segs.length-2];
    return subjectNameOf(set) || '未归类';
  }
  function topicBuckets(){
    var out = [], index = {};
    allSets.forEach(function(set){
      var key = topicOf(set);
      if(!Object.prototype.hasOwnProperty.call(index,key)){ index[key] = out.length; out.push({name:key, sets:0, questions:0}); }
      var bucket = out[index[key]];
      bucket.sets++;
      bucket.questions += set.question_count || 0;
    });
    return out;
  }

  function visibleSets(){
    return activeTopic === 'all' ? allSets
      : allSets.filter(function(s){ return topicOf(s) === activeTopic; });
  }

  function subjectNameOf(set){
    var sub = subjectById(set.subject_id);
    return sub ? sub.name : '';
  }

  function questionTotal(sets){
    return sets.reduce(function(sum,s){ return sum + (s.question_count||0); }, 0);
  }

  /* 题集归属哪个板块：看科目名，数学三科归数学，时政归时政，其余（公共基础/言语/数量/判断/资料）归公共科目 */
  function boardOf(set){
    var name = subjectNameOf(set);
    if(name === '时政') return 'shizheng';
    if(MATH_SUBJECTS.test(name)) return 'math';
    return 'public';
  }

  /* 板块内仍按科目分组；板内只有一个科目时不再套一层表头，避免「时政 / 时政」重复。 */
  function groupsFor(sets){
    var groups = [];
    var bucket = {};
    subjectList.forEach(function(sub){
      var g = {name:sub.name, items:[]};
      bucket[sub.id] = g;
      groups.push(g);
    });
    var none = {name:'未分类', items:[]};
    sets.forEach(function(set){
      var g = bucket[set.subject_id] || none;
      g.items.push(set);
    });
    return groups.filter(function(g){ return g.items.length; }).concat(none.items.length ? [none] : []);
  }

  function boardsOf(sets){
    return BOARDS.map(function(b){
      var items = sets.filter(function(s){ return boardOf(s) === b.key; });
      return {key:b.key, name:b.name, items:items};
    }).filter(function(b){ return b.items.length; });
  }

  /* 角标是题数：标签存在与否、数字大小都只由题集里真实的题目决定，一题都没有就不出现 */
  function chipHtml(){
    var buckets = topicBuckets();
    var total = buckets.reduce(function(sum,b){ return sum + b.questions; }, 0);
    function chip(key, text, questions){
      return '<button type="button" class="chip'+(activeTopic===key?' on':'')+'" data-topic="'+escapeHtml(key)+'">'
        + escapeHtml(text) + (questions ? '<span class="cnt">'+questions+'</span>' : '') + '</button>';
    }
    return chip('all','全部',total) + buckets.map(function(b){
      return chip(b.name,b.name,b.questions);
    }).join('');
  }

  var CARET_SVG = '<svg class="qb-caret" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>';

  function render(){
    var chips = $('qbChips');
    if(chips) chips.innerHTML = chipHtml();
    PracticeShell.head('题库', allSets.length+' 套 · '+questionTotal(allSets)+' 题',
      '<a class="btn sm" href="generation.html">AI 出题</a>');
    var sets = visibleSets();
    var boards = boardsOf(sets);
    var html = '';
    if(!boards.length){
      html += '<div class="empty">'+(activeTopic==='all' ? '没有题集' : '该考点没有题集')+'</div>';
    } else {
      boards.forEach(function(b){
        var isClosed = !!collapsed[b.key];
        var groups = groupsFor(b.items);
        var single = groups.length === 1;
        html += '<section class="qb-board'+(isClosed?' is-closed':'')+'">'
          + '<button type="button" class="qb-board-hd" data-board="'+escapeHtml(b.key)+'"'
          +   ' aria-expanded="'+(!isClosed)+'">'
          +   CARET_SVG
          +   '<h3>'+escapeHtml(b.name)+'</h3>'
          +   '<span class="cnt">'+b.items.length+' 套 · '+questionTotal(b.items)+' 题</span>'
          +   '<span class="ln"></span></button>'
          + '<div class="qb-board-body">';
        groups.forEach(function(g){
          if(!single){
            html += '<div class="grp-hd"><h4>'+escapeHtml(g.name)+'</h4><span class="cnt">'
              + g.items.length+' 套 · '+questionTotal(g.items)+' 题</span><span class="ln"></span></div>';
          }
          html += '<div class="set-grid">'+g.items.map(setCard).join('')+'</div>';
        });
        html += '</div></section>';
      });
    }
    section.innerHTML = html;
  }

  function scheduleGeneratingPoll(){
    if(genPollTimer){ clearInterval(genPollTimer); genPollTimer = null; }
    var hasGenerating = allSets.some(function(set){ return set.status === 'generating'; });
    if(!hasGenerating) return;
    genPollTimer = setInterval(function(){
      PracticeAPI.questionSets().then(function(r){
        allSets = r.question_sets || [];
        var done = allSets.every(function(set){ return set.status !== 'generating'; });
        render();
        if(done) clearInterval(genPollTimer);
      }).catch(function(error){ console.warn(error); });
    }, 4000);
  }

  function load(){
    return Promise.all([PracticeAPI.questionSets(), PracticeAPI.subjects()]).then(function(results){
      allSets = results[0].question_sets || [];
      subjectList = results[1].subjects || [];
      if(activeTopic !== 'all' && !topicBuckets().some(function(b){ return b.name === activeTopic; })) activeTopic = 'all';
      render();
      scheduleGeneratingPoll();
    }).catch(function(error){
      console.error(error);
      section.innerHTML = '<div class="error-state">加载失败：'+escapeHtml(error.message||'未知错误')
        + '<br><button type="button" class="btn btno retry-questionbank">重试</button></div>';
    }).finally(function(){
      skeleton.ready();
      section.removeAttribute('aria-busy');
    });
  }

  var toolbar = document.querySelector('.qb-toolbar');
  if(toolbar) toolbar.addEventListener('click', function(event){
    var chip = event.target.closest('.chip[data-topic]');
    if(chip && chip.dataset.topic !== activeTopic){ activeTopic = chip.dataset.topic; render(); }
  });
  /* ---- 答题结算模式开关（顶栏原搜索框的位置）----
     开：翻过一道题就当场判分并落库；关：老口径，交卷时统一结算。
     选择走后端设置接口，跨端一致，不放浏览器本地存储。 */
  var modeSwitch = $('qbModeSwitch');
  var modeValue = $('qbModeValue');
  var modeHint = $('qbModeHint');
  function renderMode(){
    var immediate = PracticeSettings.settleMode === 'immediate';
    if(modeSwitch){
      modeSwitch.setAttribute('aria-checked', immediate ? 'true' : 'false');
      modeSwitch.classList.toggle('on', immediate);
    }
    if(modeValue) modeValue.textContent = immediate ? '即时结算' : '交卷结算';
    if(modeHint) modeHint.textContent = immediate ? '翻过即判分落库' : '交卷时统一判分';
  }
  renderMode();
  PracticeSettings.load().then(renderMode);
  if(modeSwitch) modeSwitch.addEventListener('click', function(){
    var next = PracticeSettings.settleMode === 'immediate' ? 'deferred' : 'immediate';
    PracticeSettings.setSettleMode(next).then(function(){
      renderMode();
      PracticeShell.toast(next === 'immediate'
        ? '已切到即时结算：翻过一道题就判分并落库'
        : '已切到交卷结算：交卷时统一判分');
    }).catch(function(error){
      renderMode();
      PracticeShell.toast('切换失败：'+(error&&error.message?error.message:'未知错误'));
    });
  });

  section.addEventListener('click', function(event){
    if(event.target.closest('.retry-questionbank')){ load(); return; }
    var boardHd = event.target.closest('.qb-board-hd');
    if(boardHd && boardHd.dataset.board){
      var key = boardHd.dataset.board;
      collapsed[key] = !collapsed[key];
      saveCollapsed();
      render();
      return;
    }
    // 左滑动作区「学习」：跳答题页学习模式（只读看题），不进答题、不弹窗
    var studyA = event.target.closest('.act.study');
    if(studyA){
      var sw = studyA.closest('.swipe');
      if(sw) goStudy(sw.dataset.id);
      return;
    }
    var card = event.target.closest('.swipe-card');
    if(!card) return;
    var wrap = card.closest('.swipe');
    if(!wrap || wrap.dataset.justDrag || wrap.classList.contains('open')) return; // 滑开状态由共享层收起
    if(wrap.dataset.generating) return; // AI 生成中不可进入
    goPractice(wrap);
  });

  if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
    PracticeUI.pullRefresh({
      onRefresh: function(){ return load(); }
    });
  }
  load();
})();
