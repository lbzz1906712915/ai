(function(){
  var chartSource = [];
  var chartInstances = [];
  var dashboardDto = null;
  var topicProgress = null;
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
          ? Math.round(topic.accuracy * 1000) / 10
          : safePct(correct, answered);
        rows.push({
          id: topic.topic_id || '',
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
      renderWeakTopics([], topicProgress);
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
    /* 练习量这根轴：默认 80 题起看，哪天超过 80 就把上限抬到刚好盖住最高柱（20 题一档取整），
       否则每天二十几题时柱子顶满 60 的刻度，看不出量级差别。 */
    var volPeak = Math.max.apply(null, days.map(function(d){ return d.v; }).concat([0]));
    var volMax = Math.max(80, Math.ceil(volPeak / 20) * 20);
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
        show: false,
        data: ['练习量', '正确率'], right: 0, top: 0,
        itemWidth: 10, itemHeight: 10, itemGap: 12,
        textStyle: { color: colors.faint, fontSize: 10 }
      },
      grid: { left: 42, right: 40, top: 14, bottom: 24 },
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
          type: 'value', min: 0, max: volMax, minInterval: 1,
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

    renderWeakTopics([], topicProgress);
  }

  function renderDailyTasks(data, records){
    var target=$('dashDailyTasks');
    if(!target) return;
    var active=data.active_session;
    var todayKey=fmtDateDash(new Date());
    var completed=Math.min(5,(records||[]).filter(function(row){
      return row.ts && fmtDateDash(new Date(row.ts))===todayKey;
    }).length);
    var todayRows=(records||[]).filter(function(row){
      return row.ts && fmtDateDash(new Date(row.ts))===todayKey;
    });
    // 数学完成套数用后端按全部已完成会话聚合的数据，避免受仪表盘最近 200 条记录截断影响。
    var mathCount=(data.overview||{}).today_math_session_count;
    if(typeof mathCount!=='number'){
      mathCount=todayRows.filter(function(row){
        return /数学1|高等数学|线性代数|概率论与数理统计/.test((row.f||'')+' '+(row.s||''));
      }).length;
    }
    var mathDone=Math.min(3,mathCount);
    var current=active && (active.answered_count||0)>0 ? active : null;
    var content;
    if(completed>=5 && mathCount>=3){
      content='<div class="daily-task-done"><span class="daily-task-check">✓</span>'
        +'<div><b>今日任务已完成</b></div></div>';
    } else if(current){
      var title=esc(current.question_set_title||'未命名题集');
      var done=current.answered_count||0, total=current.item_count||0;
      content='<div class="daily-task-current"><div class="daily-task-current-copy">'
        +'<span class="daily-task-eyebrow">待完成题集</span><b class="daily-task-title" title="'+title+'">'+title+'</b>'
        +'<small>已答 '+done+(total?' / '+total+' 题':' 题')+' · 完成后计入今日任务</small></div>'
        +'<a class="btn pri" href="quiz.html?set='+encodeURIComponent(current.question_set_id)+'&resume=unanswered&from=dashboard">继续练习</a></div>';
    } else {
      content='<div class="daily-task-empty"><div><b>今日任务进度</b><small>开始练习，完成 100 题（其中至少 60 题数学）。</small></div>'
        +'<a class="btn pri" href="questionbank.html">去练习</a></div>';
    }
    var allPct=Math.round(completed/5*100), mathPct=Math.round(mathDone/3*100);
    var allDoneQ=Math.min(100, completed*20), mathDoneQ=Math.min(60, mathDone*20);
    target.innerHTML='<div class="daily-task-metrics">'
      +'<div class="daily-task-metric"><div><b>'+allDoneQ+'<small> / 100 题</small></b><span>今日练习</span></div>'
      +'<i class="daily-task-track"><i style="width:'+allPct+'%"></i></i></div>'
      +'<div class="daily-task-metric math"><div><b>'+mathDoneQ+'<small> / 60 题</small></b><span>数学</span></div>'
      +'<i class="daily-task-track"><i style="width:'+mathPct+'%"></i></i></div></div>'
      +'<div class="daily-task-content">'+content+'</div>';
  }

  /* 今日摘要已并入每日任务卡片，不再单独渲染。 */
  function renderToday(data, records){
    var target=$('dashToday');
    if(!target) return;
    var overview=data.overview||{};
    var active=data.active_session;
    var latest=(records||[])[0];
    var todayTotal=overview.today_answered_count||0;
    var dayMap=buildDayMap(records);
    var todayCorrect=typeof overview.today_correct_count==='number'
      ? overview.today_correct_count
      : (dayMap[fmtDateDash(new Date())] ? dayMap[fmtDateDash(new Date())].c : 0);
    var streak=learningStreak(records);
    var lastLine=latest && latest.ts
      ? '上次练习：'+PracticeShell.mdhm(latest.ts)+' · '+esc(latest.f||'自由练习')
      : '还没有提交过练习';
    var acts='<div style="display:flex;gap:var(--s2);margin-top:var(--s4)">'
      + '<a class="btn pri" style="flex:1" href="questionbank.html">开始练习</a>'
      + '<a class="btn" href="progress.html">看进度</a></div>';
    /* 后端已过滤掉零作答的会话；这里再兜一层，避免缓存把空进度当成“继续练习”。 */
    if(active && (active.answered_count||0) > 0){
      var total=active.item_count||0, done=active.answered_count||0, remaining=Math.max(0,total-done);
      target.innerHTML='<div class="today-num"><span class="kpi-v">练习未提交</span></div>'
        +'<div class="today-note">'+esc(active.question_set_title||'')+'</div>'
        +'<div class="today-line"><span>答题进度</span><b class="mono">'+done+' / '+total+' 题</b></div>'
        +'<div class="today-line"><span>剩余</span><b>'+remaining+' 题</b></div>'
        +'<div style="display:flex;gap:var(--s2);margin-top:var(--s4)">'
          +'<a class="btn pri" style="flex:1" href="quiz.html?set='+encodeURIComponent(active.question_set_id)+'&resume=unanswered&from=dashboard">继续练习</a>'
          +'<a class="btn" href="progress.html">看进度</a></div>';
      return;
    }
    if(todayTotal){
      target.innerHTML='<div class="today-num"><span class="kpi-v">今天已练 '+todayTotal+' 题</span></div>'
        +'<div class="today-note">'+lastLine+'</div>'
        +'<div class="today-line"><span>今日正确</span><b class="mono">'+todayCorrect+' / '+todayTotal+' 题</b></div>'
        +'<div class="today-line"><span>连续学习</span><b>'+streak+' 天</b></div>'+acts;
      return;
    }
    target.innerHTML='<div class="today-num"><span class="kpi-v" style="color:var(--sub)">今天还没开始</span></div>'
      +'<div class="today-note">'+lastLine+'</div>'
      +'<div class="today-line"><span>今日正确率</span><b style="color:var(--faint)">—</b></div>'
      +'<div class="today-line"><span>连续学习</span><b>'+(streak?streak+' 天':'未开始')+'</b></div>'+acts;
  }

  function renderRecent(records){
    var target = $('dashRecent');
    if(!target) return;
    var rows = (records||[]).slice(0, 5);
    if(!rows.length){ target.innerHTML = '<div class="empty">还没有练习记录</div>'; return; }
    target.innerHTML = rows.map(function(r){
      var pct = safePct(r.c, r.t);
      return '<a class="row-line" href="records.html?id='+encodeURIComponent(r.fp||'')+'">'
        +'<div style="flex:1;min-width:0"><div class="rl-t">'+esc(r.f||'自由练习')+'</div>'
        +'<div class="rl-m">'+PracticeShell.mdhm(r.ts)+(r.dur!=null?' · 用时 '+elapsedText(r.dur):'')+'</div></div>'
        +'<span class="pill '+PracticeShell.tone(pct)+'">'+r.c+' / '+r.t+'</span></a>';
    }).join('');
  }

  // 用时文案全站一份实现，见 PracticeShell.elapsed
  var elapsedText = PracticeShell.elapsed;

  var esc = PracticeShell.esc;

  /* 优先复习 = 有作答的考点里，错题最多 / 正确率最低的前几条。 */
  function renderWeakTopics(items, progressData){
    var target = $('dashWeakTopics');
    if(!target) return;
    var rows = topicRows(progressData || {subjects:[]});
    rows.sort(function(a,b){
      var dw=(b.answered-b.correct)-(a.answered-a.correct);
      if(dw) return dw;
      return a.pct-b.pct;
    });
    rows = rows.slice(0, 5);
    if(!rows.length){ target.innerHTML='<div class="empty">还没有考点练习数据</div>'; return; }
    target.innerHTML = rows.map(function(row, i){
      var tone = PracticeShell.tone(row.pct);
      return '<a class="rank" href="progress.html?topic='+encodeURIComponent(row.id||'')+'">'
        +'<span class="idx">'+(i+1)+'</span>'
        +'<span class="nm">'+esc(row.name)+'</span>'
        +'<span class="bar" style="width:72px"><i class="'+tone+'" style="width:'+Math.max(2,Math.min(100,row.pct))+'%"></i></span>'
        +'<span class="meta">错 '+(row.answered-row.correct)+' · 正确率 '+row.pct.toFixed(1)+'%</span>'
        +'<span class="go">→</span></a>';
    }).join('');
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

  function renderEmpty(){
    clearCharts();
    $('dashCards').innerHTML =
      '<div class="card kpi"><div class="lb">总练习量</div><div class="kpi-v mono" style="color:var(--faint)">—</div><div class="sub2">还没有提交练习</div></div>'
      +'<div class="card kpi"><div class="lb">总正确率</div><div class="kpi-v mono" style="color:var(--faint)">—</div><div class="sub2">还没有提交练习</div></div>'
      +'<div class="card kpi"><div class="lb">今日练习量</div><div class="kpi-v mono" style="color:var(--faint)">—</div><div class="sub2">今天还没开始</div></div>'
      +'<div class="card kpi"><div class="lb">今日正确率</div><div class="kpi-v mono" style="color:var(--faint)">—</div><div class="sub2">完成练习后更新</div></div>';
    $('chartDaily').innerHTML='<div class="empty">暂无趋势数据</div>';
    renderWeakTopics([], topicProgress);
    renderRecent([]);
    renderDailyTasks({overview:{}}, []);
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
    var todayCorrect = typeof overview.today_correct_count==='number'
      ? overview.today_correct_count
      : (dayMap[todayKey] ? dayMap[todayKey].c : 0);
    var todayPct = safePct(todayCorrect, todayTotal);
    var practiceDays = Object.keys(dayMap).length;
    var sessions = overview.session_count || 0;

    if(!total && !src.length){
      renderEmpty();
      return;
    }

    var overallPct10 = typeof overview.accuracy === 'number'
      ? Math.round(overview.accuracy * 1000) / 10
      : safePct(correct, total);
    var streak = learningStreak(src);
    PracticeShell.head('仪表盘', src.length ? '学习概览 · 数据截至 '+PracticeShell.mdhm(src[0].ts) : '学习概览');
    $('dashCards').innerHTML =
      '<div class="card kpi"><div class="lb">总练习量</div>'
        +'<div class="kpi-v mono">'+total+'<span class="kpi-u"> 题</span></div>'
        +'<div class="sub2">'+sessions+' 套 · 正确 '+correct+'</div></div>'
      +'<div class="card kpi"><div class="lb">总正确率</div>'
        +'<div class="kpi-v mono" style="color:var(--'+PracticeShell.tone(overallPct10)+')">'+overallPct10.toFixed(1)+'%</div>'
        +'<div class="sub2">错 '+wrong+' 题</div></div>'
      +'<div class="card kpi"><div class="lb">今日练习量</div>'
        +'<div class="kpi-v mono">'+todayTotal+'<span class="kpi-u"> 题</span></div>'
        +'<div class="sub2">连续学习 '+streak+' 天</div></div>'
      +'<div class="card kpi"><div class="lb">今日正确率</div>'
        +(todayTotal
          ? '<div class="kpi-v mono" style="color:var(--'+PracticeShell.tone(todayPct)+')">'+todayPct.toFixed(1)+'%</div><div class="sub2">错 '+Math.max(0,todayTotal-todayCorrect)+' 题</div>'
          : '<div class="kpi-v mono" style="color:var(--faint)">—</div><div class="sub2">完成练习后更新</div>')+'</div>';

    renderRecent(src);
    renderDailyTasks(data, src);

    chartSource = src;
    dashboardDto = data;
    if(src.length){
      loadECharts().then(renderCharts).catch(function(error){
        setChartEmpty(['chartDaily'], error.message);
        renderWeakTopics([], topicProgress);
      });
    } else {
      setChartEmpty(['chartDaily'], '暂无趋势数据');
        renderWeakTopics([], topicProgress);
    }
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

  async function loadDashboard(){
    try{
      /* 三个接口互不依赖：串行 await 等于把多次网络往返加起来。 */
      var results = await Promise.all([
        PracticeAPI.dashboard(),
        PracticeAPI.progress().catch(function(){ return null; })
      ]);
      var data = results[0];
      topicProgress = results[1];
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
      showDashContent();
      renderDash(data, src);
    } catch(error){
      clearCharts();
      showDashContent();
      $('dashCards').innerHTML = '<div class="card kpi"><div class="lb">加载失败</div><div class="kpi-v mono" style="color:var(--err)">—</div><div class="sub2">'+escapeHtml(error.message)+' <button type="button" class="btn sm retry-dashboard">重试</button></div></div>';
      $('dashToday').innerHTML = '<div class="empty">加载失败</div>';
      $('chartDaily').innerHTML = '<div class="empty">加载失败</div>';
      $('dashWeakTopics').innerHTML = '<div class="empty">加载失败</div>';
      $('dashRecent').innerHTML = '<div class="empty">加载失败</div>';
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

  if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
    PracticeUI.pullRefresh({
      onRefresh: function(){
        return Promise.resolve(loadDashboard());
      }
    });
  }
  loadDashboard();
})();
