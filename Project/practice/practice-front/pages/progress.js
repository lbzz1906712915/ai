(function(){
  var list = $('progList'), detail = $('progDetail'), count = $('progCount');
  if(!list) return;

  var esc = PracticeShell.esc;

  var TOPICS = {};
  var SUBJECTS = [];
  var wrongByTopic = {};
  var UNIFIED = {};          // {subject_id: {running, has_unified_topic, topic_count}}
  var sel = null;
  var selKind = null;         // 'topic' | 'unified'
  var genbar = null;
  var running = {};
  var pollTimer = null;
  var activeFilter = 'all';

  var skeleton = setUpSkeleton(list, 'list');

  function pctNum(t){
    var a = Number(t.accuracy) || 0;
    return a > 1 ? a : a * 100;
  }
  function masteryText(level){
    return ({ mastered:'已掌握', good:'良好', needs_review:'待加强', learning:'学习中' })[level] || '未开始';
  }

  /* 真题对照档案：e 记录近年题量/出现情况；d 是按大纲能力要求与本地题型描述作的复习难度参考。
     逐考点多年均值需完整试卷、逐题考点映射和分值；现有样本缺项且年份/计分口径不一致，故显示“样本不足”，不把缺失记为 0 分。 */
  var EXAM_FACTS = {
    '公共基础知识': {
      note: '官方大纲只规定100分、120分钟和客观题，不规定固定题量/分值。2023实考2023-02-19、2024招考实考2023-12-09、2025招考实考2024-12-28；公开回忆/机构总结口径有变化，逐考点年度映射不完整。',
      topics: {
        '马克思主义哲学': { d:2, e:'回忆/机构资料按马哲考点簇总结，缺完整逐题映射，不能计算单考点均值' },
        '马克思主义政治经济学': { d:2, e:'常与马哲合并总结，缺完整逐题映射；未单列不等于0分' },
        '科学社会主义与共产主义': { d:1, e:'缺连续完整年份的逐题考点统计；未单列不等于0分' },
        '毛泽东思想': { d:2, e:'回忆/机构资料多按理论大类总结，缺完整逐题映射' },
        '中国特色社会主义理论体系': { d:2, e:'回忆/机构资料多按理论大类总结，缺完整逐题映射' },
        '习近平新时代中国特色社会主义思想': { d:2, e:'回忆/机构资料多按理论大类总结，缺完整逐题映射' },
        '中国历史': { d:1, e:'考情资料多按人文历史大类总结，缺完整逐题映射' },
        '文化常识': { d:1, e:'2025招考回忆总结提及题量变化，仍缺连续完整年份的逐题映射' },
        '思想道德': { d:1, e:'缺连续完整年份的逐题考点统计；未单列不等于0分' },
        '法治知识': { d:2, e:'回忆/机构资料多按法律大类总结，缺完整逐题映射' },
        '科学技术': { d:1, e:'考情资料多与人文历史合并总结，缺完整逐题映射' },
        '国情国力': { d:1, e:'缺连续完整年份的逐题考点统计；未单列不等于0分' },
        '中国国防': { d:2, e:'回忆/机构资料多与军队考点合并总结，缺完整逐题映射' },
        '人民军队': { d:2, e:'回忆/机构资料多与国防考点合并总结，缺完整逐题映射' },
        '时事政治': { d:2, e:'回忆/机构总结有按大类题量估计，缺连续完整年份的逐题映射' }
      }
    },
    '言语理解与表达': {
      note: '公开回忆/机构资料能核对岗位能力模块结构，但缺连续完整年份的逐题考点映射和统一分值表。',
      topics: {
        '词语使用及辨析': { d:2, e:'属于言语模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '语法与语句运用': { d:2, e:'属于言语模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '材料阅读与理解': { d:2, e:'属于言语模块；缺连续完整年份的逐题映射，不能计算单考点均值' }
      }
    },
    '数量关系': {
      note: '公开回忆/机构资料能核对数量模块结构，但缺连续完整年份的逐题考点映射和统一分值表。',
      topics: {
        '数列': { d:2, e:'属于数量模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '集合与函数': { d:1, e:'属于数量模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '排列组合': { d:3, e:'属于数量模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '概率统计': { d:2, e:'属于数量模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '几何': { d:2, e:'属于数量模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '工程与行程': { d:2, e:'属于数量模块；缺连续完整年份的逐题映射，不能计算单考点均值' }
      }
    },
    '判断推理': {
      note: '公开回忆/机构资料能核对判断模块结构，但缺连续完整年份的逐题考点映射和统一分值表。',
      topics: {
        '图形推理': { d:2, e:'属于判断模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '定义判断': { d:2, e:'属于判断模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '类比推理': { d:1, e:'属于判断模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '逻辑判断': { d:3, e:'属于判断模块；缺连续完整年份的逐题映射，不能计算单考点均值' }
      }
    },
    '资料分析': {
      note: '公开回忆/机构资料能核对资料分析模块结构，但缺连续完整年份的逐题考点映射和统一分值表。',
      topics: {
        '文字材料分析': { d:2, e:'属于资料分析模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '数字与图表分析': { d:2, e:'属于资料分析模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '统计图与流程图': { d:2, e:'属于资料分析模块；缺连续完整年份的逐题映射，不能计算单考点均值' },
        '综合分析': { d:3, e:'属于资料分析模块；缺连续完整年份的逐题映射，不能计算单考点均值' }
      }
    },
    '高等数学': {
      note: '2024招考实考（2023-12-09）在线题面可核验65题，其中人工复核高数32题；页面无逐题分值，2025回忆版计分口径也有冲突，暂不折算逐考点均值。',
      topics: {
        '函数、极限和连续': { d:2, e:'2024题面可核对章节和题数，缺逐题分值；2025题量/分值来源口径冲突' },
        '一元函数微分学': { d:3, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '一元函数积分学': { d:3, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '向量代数与空间解析几何': { d:2, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '多元函数微分学': { d:2, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '多元函数积分学': { d:3, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '无穷级数': { d:2, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '常微分方程': { d:2, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' }
      }
    },
    '线性代数': {
      note: '2024招考实考（2023-12-09）在线题面可核验65题，其中人工复核线代18题；页面无逐题分值，2025回忆版计分口径也有冲突，暂不折算逐考点均值。',
      topics: {
        '行列式': { d:1, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '矩阵': { d:2, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '向量': { d:2, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '线性方程组': { d:2, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '矩阵的相似化简': { d:3, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' },
        '二次型': { d:2, e:'2024题面可核对考点，缺逐题分值；2025题量/分值来源口径冲突' }
      }
    },
    '概率论与数理统计': {
      note: '2024招考实考（2023-12-09）在线题面可核验65题，其中人工复核概率统计15题；页面无逐题分值，2025回忆版计分口径也有冲突，暂不折算逐考点均值。',
      topics: {
        '概率论的基本概念': { d:1, e:'2024题面可核对概率统计篇15题总数，但缺逐题分值和连续年度映射；2025来源口径冲突' },
        '随机变量及其分布': { d:2, e:'2024题面可核对概率统计篇15题总数，但缺逐题分值和连续年度映射；2025来源口径冲突' },
        '多维随机变量及其分布': { d:2, e:'2024题面可核对概率统计篇15题总数，但缺逐题分值和连续年度映射；2025来源口径冲突' },
        '随机变量的数字特征': { d:2, e:'2024题面可核对概率统计篇15题总数，但缺逐题分值和连续年度映射；2025来源口径冲突' },
        '大数定律及中心极限定理': { d:1, e:'2024题面可核对概率统计篇15题总数，但缺逐题分值和连续年度映射；2025来源口径冲突' },
        '样本及抽样分布': { d:2, e:'2024题面可核对概率统计篇15题总数，但缺逐题分值和连续年度映射；2025来源口径冲突' },
        '参数估计': { d:2, e:'2024题面可核对概率统计篇15题总数，但缺逐题分值和连续年度映射；2025来源口径冲突' },
        '假设检验': { d:2, e:'2024题面可核对概率统计篇15题总数，但缺逐题分值和连续年度映射；2025来源口径冲突' }
      }
    }
  };
  /* 每个考点在整科100分中的粗略占比，只作复习优先级参考；区间下限统一允许为0。 */
  var ESTIMATED_SCORE_RANGES = {
    '公共基础知识': {
      '马克思主义哲学':'0～4分', '马克思主义政治经济学':'0～2分', '科学社会主义与共产主义':'0～1分',
      '毛泽东思想':'0～2分', '中国特色社会主义理论体系':'0～2分', '习近平新时代中国特色社会主义思想':'0～4分',
      '中国历史':'0～2分', '文化常识':'0～4分', '思想道德':'0～1分', '法治知识':'0～5分',
      '科学技术':'0～2分', '国情国力':'0～1分', '中国国防':'0～3分', '人民军队':'0～2分', '时事政治':'0～5分'
    },
    '言语理解与表达': {
      '词语使用及辨析':'0～6分', '语法与语句运用':'0～5分', '材料阅读与理解':'0～9分'
    },
    '数量关系': {
      '数列':'0～2分', '集合与函数':'0～2分', '排列组合':'0～2分', '概率统计':'0～2分', '几何':'0～3分', '工程与行程':'0～4分'
    },
    '判断推理': {
      '图形推理':'0～3分', '定义判断':'0～4分', '类比推理':'0～3分', '逻辑判断':'0～5分'
    },
    '资料分析': {
      '文字材料分析':'0～2分', '数字与图表分析':'0～3分', '统计图与流程图':'0～2分', '综合分析':'0～3分'
    },
    '高等数学': {
      '函数、极限和连续':'0～7分', '一元函数微分学':'0～10分', '一元函数积分学':'0～10分',
      '向量代数与空间解析几何':'0～5分', '多元函数微分学':'0～6分', '多元函数积分学':'0～7分',
      '无穷级数':'0～6分', '常微分方程':'0～4分'
    },
    '线性代数': {
      '行列式':'0～4分', '矩阵':'0～6分', '向量':'0～4分', '线性方程组':'0～6分', '矩阵的相似化简':'0～5分', '二次型':'0～5分'
    },
    '概率论与数理统计': {
      '概率论的基本概念':'0～2分', '随机变量及其分布':'0～3分', '多维随机变量及其分布':'0～3分',
      '随机变量的数字特征':'0～3分', '大数定律及中心极限定理':'0～1分', '样本及抽样分布':'0～1分',
      '参数估计':'0～1分', '假设检验':'0～1分'
    }
  };
  function estimatedScore(subjectName, topicName){
    var group = ESTIMATED_SCORE_RANGES[subjectName];
    return (group && group[topicName]) || '暂无';
  }
  function stars(n){ return '★★★'.slice(0, n) + '☆☆☆'.slice(0, 3 - n); }
  function examFactsHtml(subjectName, topicName){
    var group = EXAM_FACTS[subjectName];
    var f = group && group.topics[topicName];
    if(!f) return '';
    return '<div class="exam-facts">'
      + '<div class="ef"><span class="lb">难度</span><span class="v" style="color:var(--gold)">' + stars(f.d) + '</span></div>'
      + '<div class="ef"><span class="lb">估分</span><span class="v" style="color:var(--accent)">' + esc(estimatedScore(subjectName, topicName)) + '</span></div>'
      + '</div>';
  }

  function renderList(){
    var topicTotal = 0, html = '';
    TOPICS = {};
    var unifiedGroups = [
      { id: 'public', title: '公共科目', subjects: SUBJECTS.filter(function(s){ return s.subject_name === '公共基础知识'; }) },
      { id: 'math', title: '数学1', subjects: SUBJECTS.filter(function(s){ return ['高等数学','线性代数','概率论与数理统计'].indexOf(s.subject_name) >= 0; }) }
    ];
    unifiedGroups.forEach(function(group){
      var groupTopics = [];
      group.subjects.forEach(function(s){ groupTopics = groupTopics.concat(s.topics || []); });
      if(!groupTopics.length) return;
      var uid = 'unified-' + group.id;
      UNIFIED[group.id] = UNIFIED[group.id] || { running: false };
      var unifiedRunning = UNIFIED[group.id].running;
      html += '<button type="button" class="pick pick-unified' + (sel === uid && selKind === 'unified' ? ' on' : '') + '" data-id="' + esc(uid) + '" data-kind="unified" data-group="' + esc(group.id) + '">'
        + '<div class="l1"><span class="nm">联合套题 · ' + esc(group.title) + '</span>'
        + '<span class="pct" style="color:var(--accent)">覆盖 ' + groupTopics.length + ' 个考点</span></div>'
        + '<div class="l2"><span style="color:var(--muted)">涵盖' + esc(group.title) + '全部考点</span>'
        + (unifiedRunning ? '<span class="pill info" style="height:18px">生成中</span>' : '')
        + '</div></button>';
    });
    SUBJECTS.forEach(function(sub){
      var topics = (sub.topics || []).filter(function(t){
        var answered = Number(t.answered_count) || 0;
        return activeFilter === 'zero' ? answered === 0
          : activeFilter === 'low' ? answered > 0 && answered < 60
          : activeFilter === 'mid' ? answered >= 60 && answered < 120
          : true;
      });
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
        html += '<button type="button" class="pick' + (t.topic_id === sel && selKind === 'topic' ? ' on' : '') + '" data-id="' + esc(t.topic_id) + '" data-topic="' + esc(t.topic_id) + '" data-kind="topic">'
          + '<div class="l1"><span class="nm">' + esc(t.topic_name) + '</span>' + right + '</div>'
          + '<div class="l2"><span class="bar" style="flex:1"><i class="' + tn + '" style="width:'
          + (answered ? Math.max(2, Math.min(100, n)).toFixed(0) : 0) + '%"></i></span>'
          + '<span>' + answered + ' 题</span>' + pills + '</div></button>';
      });
    });
    count.textContent = topicTotal + ' 个';
    PracticeShell.head('学习进度', topicTotal + ' 个考点');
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
    if(selKind === 'unified'){
      renderUnifiedDetail();
      return;
    }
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
      + examFactsHtml(t.subject_name, t.topic_name)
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

  function renderUnifiedDetail(){
    var groupId = (sel || '').replace(/^unified-/, '');
    var group = groupId === 'math'
      ? { title:'数学1', subjects: SUBJECTS.filter(function(s){ return ['高等数学','线性代数','概率论与数理统计'].indexOf(s.subject_name) >= 0; }) }
      : { title:'公共科目', subjects: SUBJECTS.filter(function(s){ return s.subject_name === '公共基础知识'; }) };
    var topicCount = group.subjects.reduce(function(n,s){ return n + (s.topics || []).length; }, 0);
    var subjectIds = group.subjects.map(function(s){ return s.subject_id; });
    if(!subjectIds.length){ detail.innerHTML = '<div class="empty">科目数据缺失</div>'; return; }
    var html =
      '<div class="dt-hd"><button type="button" class="md-back" data-back>← 返回</button>'
      + '<h3>联合套题 · ' + esc(group.title) + '</h3>'
      + '<div class="meta"><span class="pill">' + esc(group.title) + '</span>'
      + '<span>跨 ' + topicCount + ' 个考点</span>'
      + '<span style="color:var(--muted)">20 题仅覆盖部分考点；50/100 题覆盖全部</span>'
      + '</div></div>'
      + '<div class="dt-stats"><div class="dt-stat"><div class="lb">出题模式</div><div class="v" style="font-size:14px">跨考点合并</div></div>'
      + '<div class="dt-stat"><div class="lb">题数选项</div><div class="v" style="font-size:14px">20 / 50 / 100</div></div>'
      + '<div class="dt-stat"><div class="lb">预估用时</div><div class="v" style="font-size:14px;color:var(--accent)">约 1 分钟/题</div></div>'
      + '<div class="dt-stat"><div class="lb">题集标题</div><div class="v" style="font-size:14px">' + esc(group.title) + '·联合·第N套</div></div></div>'
            + '<div class="sect">联合出题</div><div id="genBar"></div>';
    detail.innerHTML = html;
    genbar = PracticeGenBar.create($('genBar'), {
      unified: true, subject: { subject_id: subjectIds[0], subject_ids: subjectIds, category: groupId, running: !!UNIFIED[groupId].running }
    });
    detail.scrollTop = 0;
  }

  function selectTopic(id, kind){
    sel = id;
    selKind = kind || 'topic';
    renderList();
    PracticeShell.pick(list, id);
    renderDetail();
  }

  list.addEventListener('click', function(e){
    var b = e.target.closest('button[data-kind]');
    if(!b) return;
    if(b.dataset.kind === 'unified'){
      selectTopic(b.dataset.id, 'unified');
    } else if(b.dataset.topic){
      selectTopic(b.dataset.topic, 'topic');
    }
  });

  var filterBar = document.querySelector('.progress-filters');
  if(filterBar) filterBar.addEventListener('click', function(e){
    var button = e.target.closest('[data-filter]');
    if(!button || button.dataset.filter === activeFilter) return;
    activeFilter = button.dataset.filter;
    filterBar.querySelectorAll('[data-filter]').forEach(function(item){
      item.classList.toggle('on', item === button);
    });
    if(sel && !SUBJECTS.some(function(sub){ return (sub.topics||[]).some(function(t){
      if(t.topic_id !== sel) return false;
      var answered=Number(t.answered_count)||0;
      return activeFilter==='zero' ? answered===0 : activeFilter==='low' ? answered>0 && answered<60 : activeFilter==='mid' ? answered>=60 && answered<120 : true;
    }); })) sel = null;
    renderList();
    if(sel){ PracticeShell.pick(list, sel); renderDetail(); }
    else detail.innerHTML = '<div class="empty">选择左侧考点</div>';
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
