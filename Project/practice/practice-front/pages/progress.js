(function(){
  var list = $('progList'), detail = $('progDetail'), count = $('progCount');
  if(!list) return;

  var esc = PracticeShell.esc;

  var TOPICS = {};
  var SUBJECTS = [];
  var wrongByTopic = {};
  var sel = null;
  var genbar = null;
  var running = {};
  var pollTimer = null;

  var skeleton = setUpSkeleton(list, 'list');

  function pctNum(t){
    var a = Number(t.accuracy) || 0;
    return a > 1 ? a : a * 100;
  }
  function masteryText(level){
    return ({ mastered:'已掌握', good:'良好', needs_review:'待加强', learning:'学习中' })[level] || '未开始';
  }

  function renderList(){
    var topicTotal = 0, html = '';
    SUBJECTS.forEach(function(sub){
      var topics = sub.topics || [];
      if(!topics.length) return;
      topicTotal += topics.length;
      html += '<div class="list-grp">' + esc(sub.subject_name) + '</div>';
      topics.forEach(function(t){
        TOPICS[t.topic_id] = t;
        var n = pctNum(t), answered = t.answered_count || 0, tn = PracticeShell.tone(n);
        var right = answered ? '<span class="pct" style="color:var(--' + tn + ')">' + PracticeShell.pct(n) + '</span>'
                             : '<span class="pct" style="color:var(--faint)">未练</span>';
        var pills = '';
        if(t.weak_count) pills += '<span class="pill bad" style="height:18px">' + t.weak_count + ' 弱</span>';
        if(running[t.topic_id]) pills += '<span class="pill info" style="height:18px">生成中</span>';
        html += '<button type="button" class="pick' + (t.topic_id === sel ? ' on' : '') + '" data-id="' + esc(t.topic_id) + '" data-topic="' + esc(t.topic_id) + '">'
          + '<div class="l1"><span class="nm">' + esc(t.topic_name) + '</span>' + right + '</div>'
          + '<div class="l2"><span class="bar" style="flex:1"><i class="' + tn + '" style="width:'
          + (answered ? Math.max(2, Math.min(100, n)).toFixed(0) : 0) + '%"></i></span>'
          + '<span>' + answered + ' 题</span>' + pills + '</div></button>';
      });
    });
    count.textContent = SUBJECTS.length + ' 科 · ' + topicTotal + ' 考点';
    PracticeShell.head('学习进度', SUBJECTS.length + ' 科 · ' + topicTotal + ' 考点');
    skeleton.ready();
    list.innerHTML = html || '<div class="empty">暂无进度数据</div>';
  }

  function wrongRows(topicId){
    var items = wrongByTopic[topicId] || [];
    if(!items.length) return '<div class="empty">该考点还没有错题</div>';
    return items.slice(0, 12).map(function(item){
      var tags = (item.error_tags || []).join(' · ');
      return '<div class="q-row w">'
        + '<div class="q-no">' + (item.question_number || '·') + '</div>'
        + '<div class="q-bd"><div class="stem">' + esc(item.stem || '') + '</div>'
        + '<div class="ans"><span>选中 <b>' + esc(item.selected_answer || '—') + '</b></span>'
        + '<span>正确 <b>' + esc(item.correct_answer || '—') + '</b></span>'
        + (tags ? '<span>' + esc(tags) + '</span>' : '')
        + '<span>' + esc(PracticeShell.mdhm(item.submitted_at)) + '</span></div></div></div>';
    }).join('');
  }

  function renderDetail(){
    var t = TOPICS[sel];
    if(!t){ detail.innerHTML = '<div class="empty">选择左侧考点</div>'; return; }
    var n = pctNum(t), tn = PracticeShell.tone(n), answered = t.answered_count || 0;
    detail.innerHTML =
      '<div class="dt-hd"><button type="button" class="md-back" data-back>← 返回</button>'
      + '<h3>' + esc(t.topic_name) + '</h3>'
      + '<div class="meta"><span class="pill">' + esc(t.subject_name || '') + '</span>'
      + '<span>掌握度 ' + masteryText(t.mastery_level) + '</span>'
      + (t.recent_answered_count ? '<span>最近 ' + t.recent_answered_count + ' 题 ' + PracticeShell.pct(t.recent_accuracy) + '</span>' : '')
      + '</div>'
      + '<div class="dt-stats">'
      + '<div class="dt-stat"><div class="lb">累计正确率</div><div class="v" style="color:var(--' + (answered ? tn : 'ink') + ')">' + (answered ? PracticeShell.pct(n) : '—') + '</div></div>'
      + '<div class="dt-stat"><div class="lb">已答</div><div class="v">' + answered + '</div></div>'
      + '<div class="dt-stat"><div class="lb">答错</div><div class="v">' + (t.wrong_count || 0) + '</div></div>'
      + '<div class="dt-stat"><div class="lb">待加强细点</div><div class="v">' + (t.weak_count || 0) + '</div></div>'
      + '</div>'
      + '</div>'
      + '<div class="sect">就该考点出题</div>'
      + '<div id="genBar"></div>'
      + '<div class="sect">最近错题</div>'
      + wrongRows(t.topic_id);
    genbar = PracticeGenBar.create($('genBar'), {
      topic: { subject_id: t.subject_id, topic_id: t.topic_id, running: !!running[t.topic_id] }
    });
    detail.scrollTop = 0;
  }

  function selectTopic(id){
    sel = id;
    renderList();
    PracticeShell.pick(list, id);
    renderDetail();
  }

  list.addEventListener('click', function(e){
    var b = e.target.closest('[data-topic]');
    if(b) selectTopic(b.dataset.topic);
  });

  function loadWrong(){
    return PracticeAPI.wrongAnswers(200).then(function(res){
      wrongByTopic = {};
      ((res && res.items) || []).forEach(function(item){
        if(!item.topic_id) return;
        (wrongByTopic[item.topic_id] = wrongByTopic[item.topic_id] || []).push(item);
      });
    }).catch(function(){ wrongByTopic = {}; });
  }

  function readRunning(tasks){
    var next = {};
    (tasks || []).forEach(function(t){
      if(t.status === 'pending' || t.status === 'running' || t.status === 'cancel_requested') next[t.topic_id] = true;
    });
    return next;
  }

  function pollRunning(){
    clearTimeout(pollTimer);
    PracticeAPI.generationTasks().then(function(res){
      var next = readRunning((res && res.tasks) || []);
      var changed = JSON.stringify(next) !== JSON.stringify(running);
      running = next;
      if(changed && sel){ renderList(); PracticeShell.pick(list, sel); renderDetail(); }
    }).catch(function(){});
    pollTimer = setTimeout(pollRunning, Object.keys(running).length ? 4000 : 15000);
  }

  function loadAll(){
    return Promise.all([PracticeAPI.progress(), loadWrong(), PracticeAPI.generationTasks()]).then(function(results){
      SUBJECTS = (results[0] && results[0].subjects) || [];
      SUBJECTS.forEach(function(s){
        (s.topics || []).forEach(function(t){ t.subject_name = t.subject_name || s.subject_name; t.subject_id = t.subject_id || s.subject_id; });
      });
      running = readRunning((results[2] && results[2].tasks) || []);
      list.removeAttribute('aria-busy');
      renderList();
      /* 下拉刷新保住当前选中考点；只有首次（或该考点已不在）才回到默认落点：
         ≤860px 时列表和详情是两个页面（资料页同一约定），进页面停在列表，
         不默认把第一个考点推进来挡住入口。宽屏两栏并排，右侧才要有内容。 */
      if(sel && !TOPICS[sel]) sel = null;
      if(!sel){
        var first = list.querySelector('[data-topic]');
        sel = first && window.matchMedia('(min-width:861px)').matches ? first.dataset.topic : null;
      }
      if(sel){ PracticeShell.pick(list, sel); renderDetail(); }
      else detail.innerHTML = '<div class="empty">完成练习后这里会出现考点明细</div>';
      pollRunning();
    }).catch(function(error){
      skeleton.ready();
      list.innerHTML = '<div class="empty">加载失败：' + esc((error && error.message) || '未知错误') + '</div>';
    });
  }

  if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
    PracticeUI.pullRefresh({ onRefresh: loadAll });
  }
  loadAll();
})();
