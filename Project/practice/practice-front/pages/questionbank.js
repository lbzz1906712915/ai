(function(){
  var section = $('qbSection');
  if(!section) return;

  var allSets = [];
  var subjectList = [];
  var activeTopic = 'all'; // 'all' | 考点标签（只列题集里真的出现的考点）
  var keyword = '';
  var genPollTimer = null;
  // 骨架只在慢请求（>160ms）时出现：接口快就直接出真实列表
  var skeleton = setUpSkeleton(section, 'list');

  var DEL_SVG = PracticeShell.ico('trash');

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

  function setCard(set){
    var generating = set.status === 'generating';
    var name = set.title || '未命名题集';
    var model = modelName(set);
    var isMath = /^(高等数学|线性代数|概率论与数理统计)$/.test(subjectNameOf(set));
    // 作答了部分（0<已答<总题）= 正在进行中：卡片粉底 + 比例显示（已答/总题、百分比、进度条）
    var answered = set.answered_count || 0;
    var total = set.question_count || 0;
    var ing = !generating && answered > 0 && total > 0 && answered < total;
    var pct = total ? Math.min(100, Math.round(answered * 100 / total)) : 0;
    var foot;
    if(generating){
      foot = '<span class="m"><span class="spin" aria-hidden="true"></span>生成中</span>';
    } else {
      // 题数不占单独一行了（考点标签上已有汇总）；进行中的比例排最前，长尾被省略也先看到。
      var meta = [];
      if(ing) meta.push('已答 '+answered+'/'+total+' · '+pct+'%');
      meta.push(genTime(set) || (total+' 题'));
      var difficulty = {low:'低', medium:'中', high:'高'}[set.difficulty];
      if(difficulty) meta.push('难度 '+difficulty);
      foot = '<span class="m">'+escapeHtml(meta.join(' · '))+'</span>';
    }
    return '<div class="swipe" data-id="'+escapeHtml(set.id)+'" data-name="'+escapeHtml(name)+'"'
      + (generating ? ' data-generating="1"' : '') + '>'
      + '<div class="swipe-acts"><button type="button" class="act del" tabindex="-1">'+DEL_SVG+'删除</button></div>'
      + '<div class="swipe-card qb-set-card'+(isMath ? ' is-math' : '')+(ing ? ' qb-ing' : '')+(generating ? ' busy' : '')+'">'
      +   (model ? '<span class="qb-model" title="'+escapeHtml(model)+'">'+escapeHtml(model)+'</span>' : '')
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
    var sets = activeTopic === 'all' ? allSets
      : allSets.filter(function(s){ return topicOf(s) === activeTopic; });
    var kw = keyword.trim().toLowerCase();
    if(!kw) return sets;
    return sets.filter(function(s){
      return (s.title + ' ' + (s.topic_name || '') + ' ' + subjectNameOf(s)).toLowerCase().indexOf(kw) >= 0;
    });
  }

  function subjectNameOf(set){
    var sub = subjectById(set.subject_id);
    return sub ? sub.name : '';
  }

  function questionTotal(sets){
    return sets.reduce(function(sum,s){ return sum + (s.question_count||0); }, 0);
  }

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

  function render(){
    var chips = $('qbChips');
    if(chips) chips.innerHTML = chipHtml();
    PracticeShell.head('题库', allSets.length+' 套 · '+questionTotal(allSets)+' 题',
      '<a class="btn sm" href="generation.html">AI 出题</a>');
    var sets = visibleSets();
    var groups = groupsFor(sets);
    var html = '';
    if(!groups.length){
      html += '<div class="empty">'+(keyword.trim() ? '没有匹配的题集'
        : (activeTopic==='all' ? '没有题集' : '该考点没有题集'))+'</div>';
    } else {
      groups.forEach(function(g){
        html += '<div class="grp-hd"><h4>'+escapeHtml(g.name)+'</h4><span class="cnt">'
          + g.items.length+' 套 · '+questionTotal(g.items)+' 题</span><span class="ln"></span></div>'
          + '<div class="set-grid">'+g.items.map(setCard).join('')+'</div>';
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
  var searchInput = $('qbSearch');
  if(searchInput) searchInput.addEventListener('input', function(){
    keyword = searchInput.value;
    render();
  });

  section.addEventListener('click', function(event){
    if(event.target.closest('.retry-questionbank')){ load(); return; }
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
