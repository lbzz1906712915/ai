(function(){
  var section=$('recSection');
  if(!section) return;
  var PAGE_SIZE=24, offset=0, loading=false, ended=false;
  function dateKey(d){
    // 本地日期 YYYY-MM-DD，过了 0 点就是第二天
    var p=function(n){return n<10?'0'+n:n};
    return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate());
  }
  function isToday(iso){
    if(!iso) return false;
    var d=new Date(iso);
    if(isNaN(d.getTime())) return false;
    return dateKey(d)===dateKey(new Date());
  }
  function isYesterday(iso){
    if(!iso) return false;
    var d=new Date(iso);
    if(isNaN(d.getTime())) return false;
    var y=new Date();
    y.setDate(y.getDate()-1);
    return dateKey(d)===dateKey(y);
  }
  function displayTitle(title, subject){
    // 记录里只留考点名：末尾的组/套序号、AI 出题时间戳、学科前缀都不展示
    // '公共基础知识·时事政治·AI2026-09-04T08:14·1' → '时事政治'
    if(!title) return '自由练习';
    var parts=title.split('·').map(function(s){return s.trim();}).filter(Boolean);
    while(parts.length>1 && /^(第[0-9一二三四五六七八九十百千]+[组套]|[0-9]{1,3})$/.test(parts[parts.length-1])) parts.pop();
    parts=parts.filter(function(seg){ return !/^AI(出题)?\s*[0-9T:.\-\/ ]*$/.test(seg); });
    if(subject && parts.length>1 && parts[0]===subject) parts.shift();
    return parts.join('·')||subject||title;
  }
  function recordRow(row){
    var pct=safePct(row.correct_count,row.answered_count);
    var stamp='';
    if(isToday(row.submitted_at)) stamp='<span class="record-stamp" aria-label="今日作答">今</span>';
    else if(isYesterday(row.submitted_at)) stamp='<span class="record-stamp record-stamp-yesterday" aria-label="昨日作答">昨</span>';
    var title=displayTitle(row.question_set_title, row.subject_name);
    return '<div class="record-row card-row" data-id="'+escapeHtml(row.session_id)+'" tabindex="0" role="link" aria-label="打开答题记录：'+escapeHtml(title)+'">'+
      stamp+
      '<div class="record-head"><div class="record-title">'+escapeHtml(title)+'</div>'+ 
        '<div class="record-pct-row"><span class="record-pct '+gradeClass(pct)+'">'+pct+'%</span></div>'+ 
      '</div>'+ 
      '<div class="record-meta">'
        +'<div class="record-meta-subject">'+escapeHtml(row.subject_name||'未分类')+'</div>'
        +'<div class="record-meta-time">'+fmtMonthDayTime(new Date(row.submitted_at))+'</div>'
        +'</div>'+
      '</div>';
  }
  function setupList(records, replace){
    section.removeAttribute('aria-busy');
    if(replace){
      if(!records.length){ section.innerHTML='<div class="empty-state"><div class="empty-state-title">暂无练习记录</div><div class="empty-state-desc">完成一次练习后，记录会显示在这里</div><a class="btn btnp btn-sm" href="questionbank.html">去题库练习</a></div>'; return; }
      section.innerHTML='<div class="record-list" id="recordList"></div><div class="record-load" id="recordLoad"></div>';
    }
    var list=$('recordList');
    list.insertAdjacentHTML('beforeend',records.map(recordRow).join(''));
    var load=$('recordLoad');
    if(ended) load.textContent='已显示全部记录';
    else load.innerHTML='<span>向下滑动加载更多</span>';
  }
  async function loadMore(replace){
    if(loading || (!replace && ended)) return;
    loading=true;
    if(replace){ offset=0; ended=false; }
    var load=$('recordLoad'); if(load) load.textContent='加载中…';
    try{
      var data=await PracticeAPI.records(PAGE_SIZE,offset);
      var records=data.records||[];
      offset+=records.length;
      ended=records.length<PAGE_SIZE;
      setupList(records,replace);
    }catch(error){
      console.error(error);
      section.removeAttribute('aria-busy');
      if(replace) section.innerHTML='<div class="error-state">加载失败：'+escapeHtml(error.message)+' <button type="button" class="btn btno retry-records">重试</button></div>';
      else { load=$('recordLoad'); if(load) load.innerHTML='<button type="button" class="btn btno retry-records">加载失败，点此重试</button>'; }
    }finally{ loading=false; }
  }
  section.addEventListener('click',function(event){
    if(event.target.closest('.retry-records')){ loadMore(!document.getElementById('recordList')); return; }
    var row=event.target.closest('.record-row');
    if(row){
      window.location.href='quiz.html?record='+encodeURIComponent(row.dataset.id)+'&from=records';
    }
  });
  section.addEventListener('keydown',function(event){
    if((event.key==='Enter'||event.key===' ') && event.target.closest('.record-row')){
      event.preventDefault();
      var row=event.target.closest('.record-row');
      window.location.href='quiz.html?record='+encodeURIComponent(row.dataset.id)+'&from=records';
    }
  });
  window.addEventListener('scroll',function(){
    if(loading||ended||!$('recordList')) return;
    if(window.innerHeight+window.scrollY>=document.documentElement.scrollHeight-180) loadMore(false);
  },{passive:true});
  if(typeof PracticeUI!=='undefined' && PracticeUI.pullRefresh) PracticeUI.pullRefresh({onRefresh:function(){return loadMore(true);}});
  loadMore(true);
})();
