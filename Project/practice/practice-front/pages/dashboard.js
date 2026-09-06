(function(){
  var chartSource = [];
  var chartInstances = [];
  var dashboardDto = null;
  var topicProgress = null;
  var wrongAnswers = [];
  var echartsLoading = null;
  var resizeTimer = null;

  function loadECharts(){
    if(typeof echarts !== 'undefined') return Promise.resolve();
    if(echartsLoading) return echartsLoading;
    echartsLoading = new Promise(function(resolve, reject){
      var script = document.createElement('script');
      script.src = '../public/vendor/echarts.min.js';
      script.onload = resolve;
      script.onerror = function(){ reject(new Error('图表组件加载失败')); };
      document.body.appendChild(script);
    });
    return echartsLoading;
  }

  function clearCharts(){
    chartInstances.forEach(function(chart){ chart.dispose(); });
    chartInstances = [];
  }

  function setChartEmpty(ids, message){
    (ids || []).forEach(function(id){
      var el = $(id);
      if(el) el.innerHTML = '<div class="chart-placeholder chart-empty">' + escapeHtml(message || '暂无数据') + '</div>';
    });
  }

  function chartColors(){
    var styles = getComputedStyle(document.documentElement);
    return {
      faint: styles.getPropertyValue('--faint').trim() || '#8b949e',
      ink: styles.getPropertyValue('--ink').trim() || '#e6edf3',
      ok: styles.getPropertyValue('--ok').trim() || '#3fb950',
      accent: styles.getPropertyValue('--accent').trim() || '#3b82f6',
      gold: styles.getPropertyValue('--gold').trim() || '#d4a72c',
      err: styles.getPropertyValue('--err').trim() || '#f85149',
      split: 'rgba(127,127,127,.12)'
    };
  }

  // 按考点统计正确率：展平各科目下的考点，只保留有做题量的。
  function topicRows(progressData){
    var rows = [];
    (progressData && progressData.subjects || []).forEach(function(subject){
      var subjectName = subject.subject_name || '未分类';
      (subject.topics || []).forEach(function(topic){
        var answered = topic.answered_count || 0;
        var correct = topic.correct_count || 0;
        if(!answered) return;
        var pct = typeof topic.accuracy === 'number'
          ? Math.round(topic.accuracy * 100)
          : safePct(correct, answered);
        rows.push({
          name: topic.topic_name || '未命名考点',
          subject: subjectName,
          answered: answered,
          correct: correct,
          pct: pct
        });
      });
    });
    return rows;
  }

  /* 练习量和正确率本来就是同一批日期的两个侧面：拆成两张图，
     读者要自己把两条横轴对齐，还看不出"练得多不等于对得多"。合成一张双轴图。 */
  function renderCharts(){
    if(typeof echarts === 'undefined' || !dashboardDto) return;
    clearCharts();
    var colors = chartColors();
    var dayMap = buildDayMap(chartSource);
    var dates = Object.keys(dayMap).sort().slice(-10);

    if(!dates.length || !$('chartDaily')){
      setChartEmpty(['chartDaily'], '暂无趋势数据');
      renderWeakTopics(wrongAnswers, topicProgress);
      return;
    }

    var volumes = {};
    chartSource.forEach(function(record){
      var date = fmtDateDash(new Date(record.ts));
      volumes[date] = (volumes[date] || 0) + record.t;
    });
    var days = dates.map(function(date){
      return {
        date: date,
        pct: safePct(dayMap[date].c, dayMap[date].t),
        c: dayMap[date].c,
        t: dayMap[date].t,
        v: volumes[date] || 0
      };
    });

    var chart = echarts.init($('chartDaily'));
    chart.setOption({
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: function(points){
          var d = days[points[0].dataIndex];
          return d.date.slice(5) + '<br>练习 <b>' + d.v + '</b> 题<br>正确率 <b>' + d.pct + '%</b>（' + d.c + ' / ' + d.t + '）';
        }
      },
      legend: {
        data: ['练习量', '正确率'], right: 0, top: 0,
        itemWidth: 10, itemHeight: 10, itemGap: 12,
        textStyle: { color: colors.faint, fontSize: 10 }
      },
      grid: { left: 42, right: 40, top: 26, bottom: 24 },
      xAxis: {
        type: 'category',
        data: dates.map(function(date){ return date.slice(5); }),
        axisLabel: { color: colors.faint, fontSize: 10 },
        axisLine: { lineStyle: { color: colors.split } },
        axisTick: { show: false }
      },
      /* 两根轴量纲不同，各自带单位、各自用本系列的颜色，避免柱子被读成百分比。 */
      yAxis: [
        {
          type: 'value', min: 0, max: 100,
          axisLabel: { color: colors.accent, fontSize: 9, formatter: '{value}%' },
          axisLine: { show: false }, axisTick: { show: false },
          splitLine: { lineStyle: { color: colors.split } }
        },
        {
          type: 'value', min: 0, minInterval: 1,
          axisLabel: { color: colors.ok, fontSize: 9, formatter: '{value}题' },
          axisLine: { show: false }, axisTick: { show: false },
          splitLine: { show: false }
        }
      ],
      series: [
        {
          name: '练习量', type: 'bar', yAxisIndex: 1,
          data: days.map(function(d){ return d.v; }),
          barWidth: '42%',
          itemStyle: { color: 'rgba(63,185,80,.45)', borderRadius: [3, 3, 0, 0] },
          emphasis: { itemStyle: { color: 'rgba(63,185,80,.7)' } }
        },
        {
          name: '正确率', type: 'line', yAxisIndex: 0, z: 3,
          data: days.map(function(d){ return d.pct; }),
          smooth: true,
          symbol: 'circle',
          symbolSize: 6,
          lineStyle: { width: 2.5, color: colors.accent },
          itemStyle: { color: colors.accent }
        }
      ]
    });
    chartInstances.push(chart);

    renderWeakTopics(wrongAnswers, topicProgress);
  }

  function reviewHint(row){
    var wrong = row.answered-row.correct;
    if(row.pct < 60) return '建议优先补这一块';
    if(wrong >= 12) return '错题较多，适合集中突破';
    return '复习后再做一组巩固';
  }

  function learningStreak(records){
    var days={};
    (records||[]).forEach(function(row){
      if(row.ts) days[fmtDateDash(new Date(row.ts))]=true;
    });
    var cursor=new Date();
    var streak=0;
    while(days[fmtDateDash(cursor)]){
      streak++;
      cursor.setDate(cursor.getDate()-1);
    }
    return streak;
  }

  function renderToday(data, records){
    var target=$('dashToday');
    if(!target) return;
    var overview=data.overview||{};
    var active=data.active_session;
    var latest=(records||[])[0];
    // 后端已过滤掉零作答的会话；这里再兜一层，避免旧接口或缓存把空进度当成“继续练习”。
    if(active && (active.answered_count || 0) > 0){
      var total=active.item_count||0, done=active.answered_count||0, remaining=Math.max(0,total-done);
      var pct=total ? Math.round(done*100/total) : 0;
      target.innerHTML='<div class="today-eyebrow">今天的情况</div><div class="today-title">有一组练习在等你继续</div><div class="today-set">'+escapeHtml(active.question_set_title)+'</div><div class="today-progress"><span style="width:'+pct+'%"></span></div><div class="today-progress-meta"><span>已完成 '+done+' / '+total+' 题</span><span>还剩 '+remaining+' 题</span></div><div class="today-footer"><div class="today-meta">答题进度已保存</div><a class="today-action" href="quiz.html?set='+encodeURIComponent(active.question_set_id)+'&resume=unanswered&from=dashboard">继续练习 <span aria-hidden="true">→</span></a></div>';
      return;
    }
    var streak=learningStreak(records);
    if(streak){
      var latestName=latest ? latest.f : '最近一次练习';
      target.innerHTML='<div class="today-eyebrow">今天的情况</div><div class="today-title">已连续学习 '+streak+' 天</div><div class="today-set">最近完成：'+escapeHtml(latestName)+'</div><div class="today-meta">节奏保持得不错。接下来优先看看下面的薄弱考点，做针对性复习。</div><a class="btn btno today-action" href="progress.html">查看学习进度</a>';
      return;
    }
    var lastDate=latest && latest.ts ? fmtDateDash(new Date(latest.ts)).slice(5).replace('-','月')+'日' : '最近';
    target.innerHTML='<div class="today-eyebrow">今天的情况</div><div class="today-title">今天还没有开始练习</div><div class="today-set">上次练习：'+lastDate+'</div><div class="today-meta">从一组题开始，把学习节奏接回来。</div><a class="today-action" href="questionbank.html">开始练习 <span aria-hidden="true">→</span></a>';
  }

  function timeAgo(ts){
    var diff = Date.now() - ts;
    var min = Math.floor(diff / 60000);
    if(min < 1) return '刚刚';
    if(min < 60) return min + ' 分钟前';
    var hr = Math.floor(min / 60);
    if(hr < 24) return hr + ' 小时前';
    var day = Math.floor(hr / 24);
    if(day < 7) return day + ' 天前';
    var d = new Date(ts);
    return (d.getMonth() + 1) + '/' + d.getDate();
  }

  // 薄弱考点 = 最近练习里做错的题，按"具体错因标签"聚合；主标题=具体薄弱点，类型=所属考点，科目不显示。
  // 例如：主标题"关键在党"，类型标签"时事政治"，科目"公共基础知识"隐藏。
  function renderWeakTopics(items, progressData){
    var target = $('dashWeakTopics');
    if(!target) return;
    items = items || [];
    if(!items.length){ setChartEmpty(['dashWeakTopics'], '最近练习没有错题，继续保持'); return; }

    // topic_id -> {topic:考点名, subject:科目名} 映射，只取考点名作类型标签。
    var topicMeta = {};
    (progressData && progressData.subjects || []).forEach(function(subject){
      var sname = subject.subject_name || '未分类';
      (subject.topics || []).forEach(function(topic){
        if(topic.topic_id) topicMeta[topic.topic_id] = {topic: topic.topic_name || '未命名考点', subject: sname};
      });
    });

    // 按「具体错因标签 + 所属考点」聚合：保留最近一次做错时间、错题数。
    var groups = {};
    items.forEach(function(it){
      var tid = it.topic_id || '';
      var when = new Date(it.submitted_at).getTime();
      var meta = topicMeta[tid] || {topic:'—'};
      var tags = (it.error_tags && it.error_tags.length) ? it.error_tags : [meta.topic];
      tags.forEach(function(tag){
        var key = tid + '|' + tag;
        var g = groups[key] || (groups[key] = {name:tag, topic:meta.topic, latest:0, count:0});
        if(when > g.latest) g.latest = when;
        g.count++;
      });
    });

    var rows = Object.keys(groups).map(function(key){ return groups[key]; });
    rows.sort(function(a,b){ return b.latest - a.latest; });
    rows = rows.slice(0, 6);
    if(!rows.length){ setChartEmpty(['dashWeakTopics'], '最近练习没有错题，继续保持'); return; }

    target.innerHTML = rows.map(function(row, index){
      return '<a class="review-priority-item attention" href="progress.html" aria-label="复习 '+escapeHtml(row.topic)+' '+escapeHtml(row.name)+'">'+
        '<span class="review-priority-num">'+(index+1)+'</span>'+
        '<span class="review-priority-main"><span class="review-priority-name">'+escapeHtml(row.name)+'</span><span class="review-priority-meta">最近错 '+row.count+' 题</span></span>'+
        '<span class="review-priority-side"><span class="review-priority-time">'+timeAgo(row.latest)+'</span><span class="review-priority-type">'+escapeHtml(row.topic)+'</span></span>'+
      '</a>';
    }).join('');
  }

  function rankPosClass(index){
    if(index === 0) return 'gold';
    if(index === 1) return 'silver';
    if(index === 2) return 'bronze';
    return '';
  }

  function renderEmpty(){
    clearCharts();
    $('dashCards').innerHTML =
      '<div class="empty-state dash-empty">' +
        '<div class="empty-state-title">还没有练习数据</div>' +
        '<div class="empty-state-desc">完成一次练习后，这里会显示正确率、趋势和考点排名</div>' +
        '<a class="btn btnp btn-sm" href="questionbank.html">去题库练习</a>' +
      '</div>';
    setChartEmpty(['chartDaily'], '暂无数据');
    setChartEmpty(['dashWeakTopics'], '暂无考点数据');
    renderToday({overview:{}}, []);
  }

  function renderDash(data, src){
    var overview = data.overview || {};
    var total = overview.answered_count || 0;
    var correct = overview.correct_count || 0;
    var wrong = overview.wrong_count != null ? overview.wrong_count : Math.max(0, total - correct);
    var overallPct = typeof overview.accuracy === 'number'
      ? Math.round(overview.accuracy * 100)
      : safePct(correct, total);
    var todayTotal = overview.today_answered_count || 0;
    var dayMap = buildDayMap(src);
    var todayKey = fmtDateDash(new Date());
    var todayCorrect = dayMap[todayKey] ? dayMap[todayKey].c : 0;
    var todayPct = safePct(todayCorrect, todayTotal);
    var practiceDays = Object.keys(dayMap).length;
    var sessions = overview.session_count || 0;

    if(!total && !src.length){
      renderEmpty();
      return;
    }

    $('dashCards').innerHTML =
      '<div class="d-card card">' +
        '<div class="num">' + total + '<span class="u">题</span></div>' +
        '<div class="lb">总练习量</div>' +
        '<div class="lb2">' + sessions + ' 次练习 · ' + practiceDays + ' 个练习日</div>' +
      '</div>' +
      '<div class="d-card card">' +
        '<div class="num ' + (total ? gradeClass(overallPct) : 'text-faint') + '">' + (total ? overallPct + '<span class="u">%</span>' : '—') + '</div>' +
        '<div class="lb">总正确率</div>' +
        '<div class="lb2">正确 ' + correct + ' · 错误 ' + wrong + '</div>' +
      '</div>' +
      '<div class="d-card card">' +
        '<div class="num">' + todayTotal + '<span class="u">题</span></div>' +
        '<div class="lb">今日练习量</div>' +
        '<div class="lb2">' + (todayTotal ? ('正确 ' + todayCorrect + ' · 错误 ' + Math.max(0, todayTotal - todayCorrect)) : '今天暂未练习') + '</div>' +
      '</div>' +
      '<div class="d-card card">' +
        '<div class="num ' + (todayTotal ? gradeClass(todayPct) : 'text-faint') + '">' + (todayTotal ? todayPct + '<span class="u">%</span>' : '—') + '</div>' +
        '<div class="lb">今日正确率</div>' +
        '<div class="lb2">' + (todayTotal ? ('正确 ' + todayCorrect + ' / ' + todayTotal) : '完成练习后更新') + '</div>' +
      '</div>';

    renderToday(data, src);

    chartSource = src;
    dashboardDto = data;
    if(src.length){
      loadECharts().then(renderCharts).catch(function(error){
        setChartEmpty(['chartDaily', 'dashWeakTopics'], error.message);
      });
    } else {
      setChartEmpty(['chartDaily', 'dashWeakTopics'], '暂无数据');
    }
  }

  function showDashSkeleton(){
    /* 页面框架和标题始终可见；首次进入的静态占位只覆盖数据区。 */
    return {ready:function(){ return Promise.resolve(); }};
  }

  function showDashContent(){
    var sk = $('dashSkeleton');
    var content = $('dashContent');
    if(sk){ sk.classList.add('is-hidden'); sk.innerHTML = ''; }
    if(content) content.classList.remove('is-hidden');
    ['dashCards','dashToday','dashWeakTopics'].forEach(function(id){
      var target=$(id); if(target) target.removeAttribute('aria-busy');
    });
  }

  function toastMsg(text){
    var toast = document.createElement('div');
    toast.className = 'gen-toast';
    toast.textContent = text;
    document.body.appendChild(toast);
    requestAnimationFrame(function(){ toast.classList.add('is-show'); });
    setTimeout(function(){
      toast.classList.remove('is-show');
      setTimeout(function(){ toast.remove(); }, 300);
    }, 2200);
  }

  var llmState = { providers: [], current: null, loaded: false };

  function renderLlmOptions(){
    var providerSel = document.getElementById('llmProviderSel');
    var modelSel = document.getElementById('llmModelSel');
    if(!providerSel || !modelSel) return;
    providerSel.innerHTML = '';
    llmState.providers.forEach(function(p){
      var opt = document.createElement('option');
      opt.value = p.id;
      opt.textContent = p.name || p.id;
      providerSel.appendChild(opt);
    });
    var currentProvider = llmState.current ? llmState.current.provider : '';
    if(currentProvider) providerSel.value = currentProvider;
    renderLlmModels();
  }

  function renderLlmModels(){
    var providerSel = document.getElementById('llmProviderSel');
    var modelSel = document.getElementById('llmModelSel');
    if(!providerSel || !modelSel) return;
    var pid = providerSel.value;
    var provider = llmState.providers.find(function(p){ return p.id === pid; });
    modelSel.innerHTML = '';
    (provider ? provider.models : []).forEach(function(mid){
      var opt = document.createElement('option');
      opt.value = mid;
      opt.textContent = mid;
      modelSel.appendChild(opt);
    });
    var currentModel = (llmState.current && llmState.current.provider === pid) ? llmState.current.model : '';
    if(currentModel) modelSel.value = currentModel;
  }

  async function saveLlmSelection(){
    var providerSel = document.getElementById('llmProviderSel');
    var modelSel = document.getElementById('llmModelSel');
    var hint = document.getElementById('llmSaveHint');
    if(!providerSel || !modelSel || !providerSel.value || !modelSel.value) return;
    providerSel.disabled = true;
    modelSel.disabled = true;
    if(hint){ hint.textContent = '保存中…'; }
    try{
      await PracticeAPI.llmSelect(providerSel.value, modelSel.value);
      llmState.current = { provider: providerSel.value, model: modelSel.value };
      if(hint){ hint.textContent = '已保存'; }
      toastMsg('出题模型已切换：' + modelSel.value);
    }catch(err){
      if(hint){ hint.textContent = err.message || '保存失败'; }
    }finally{
      providerSel.disabled = false;
      modelSel.disabled = false;
      setTimeout(function(){ if(hint){ hint.textContent = ''; } }, 2500);
    }
  }

  async function initLlmCard(){
    var card = document.getElementById('llmModelCard');
    if(!card || !PracticeAPI.llmConfig || llmState.loaded) return;
    try{
      var data = await PracticeAPI.llmConfig();
      llmState.providers = data.providers || [];
      llmState.current = data.current || null;
      llmState.loaded = true;
      if(!llmState.providers.length){
        card.style.display = 'none';
        return;
      }
      renderLlmOptions();
      var providerSel = document.getElementById('llmProviderSel');
      var modelSel = document.getElementById('llmModelSel');
      providerSel.addEventListener('change', renderLlmModels);
      modelSel.addEventListener('change', saveLlmSelection);
    }catch(err){
      card.style.display = 'none';
    }
  }

  async function loadDashboard(){
    var sk = showDashSkeleton();
    try{
      /* 三个接口互不依赖：串行 await 等于把多次网络往返加起来。 */
      var results = await Promise.all([
        PracticeAPI.dashboard(),
        PracticeAPI.progress().catch(function(){ return null; }),
        PracticeAPI.wrongAnswers(40).catch(function(){ return {items:[]}; })
      ]);
      var data = results[0];
      topicProgress = results[1];
      wrongAnswers = (results[2] && results[2].items) || [];
      window.dashboardDto = data;
      dashboardDto = data;
      var src = (data.records || []).map(function(record){
        return {
          f: record.question_set_title || '自由练习',
          s: record.subject_name || '未分类',
          t: record.answered_count,
          c: record.correct_count,
          w: record.wrong_count,
          ts: new Date(record.submitted_at).getTime(),
          fp: record.session_id
        };
      });
      await sk.ready();
      showDashContent();
      renderDash(data, src);
    } catch(error){
      clearCharts();
      await sk.ready();
      showDashContent();
      $('dashCards').innerHTML = '<div class="error-state">加载失败：' + escapeHtml(error.message) + ' <button type="button" class="btn btno retry-dashboard">重试</button></div>';
      $('dashToday').innerHTML = '<div class="error-state">今日状态加载失败</div>';
      setChartEmpty(['chartDaily'], '加载失败');
      setChartEmpty(['dashWeakTopics'], '加载失败');
    }
  }

  document.addEventListener('click', function(event){
    if(event.target.closest('.retry-dashboard')) loadDashboard();
  });
  window.addEventListener('resize', function(){
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function(){
      chartInstances.forEach(function(chart){ chart.resize(); });
    }, 120);
  });
  document.addEventListener('settings-ready', function(){
    if(dashboardDto) renderCharts();
  });

  if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
    PracticeUI.pullRefresh({
      onRefresh: function(){
        return Promise.resolve(loadDashboard());
      }
    });
  }
  loadDashboard();
  initLlmCard();
})();
