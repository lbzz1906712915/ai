(function(){
  var root=$('recMd'), list=$('recList'), foot=$('recFoot'), detail=$('recDetail'), cnt=$('recCnt');
  if(!root||!list||!foot||!detail) return;

  var PAGE_SIZE=24;      // 每次往列表里追加的行数
  var FETCH_SIZE=500;    // 记录接口单次上限：首屏一次取回就能拿到真实总数
  var pool=[], wrongPool=[], fetched=0, loading=false, ended=false;
  var tab='normal';               // 当前 Tab：normal=习题（非错题练习的记录），wrong=错题练习
  var shown={normal:0, wrong:0};  // 两个 Tab 各自记已渲染的行数
  var totalText='';      // 页头与列表头显示的真实总数（取不全是「N+」这样的下限）
  var selId='';
  var wrongOnly=false;   // 只看错题：只作用于当前详情的题目列表
  var cache={};          // session_id -> {qs:[], err:''}

  var esc = PracticeShell.esc;
  function ico(name){ return PracticeShell.ico(name); }
  function num(v){ var n=Number(v); return isFinite(n)?n:0; }
  function displayTitle(title, subject){
    // 记录里只留考点名：末尾的组/套序号、AI 出题时间戳、学科前缀都不展示
    if(!title) return '自由练习';
    var parts=title.split('·').map(function(s){return s.trim();}).filter(Boolean);
    while(parts.length>1 && /^(第[0-9一二三四五六七八九十百千]+[组套]|[0-9]{1,3})$/.test(parts[parts.length-1])) parts.pop();
    parts=parts.filter(function(seg){ return !/^AI(出题)?\s*[0-9T:.\-\/ ]*$/.test(seg); });
    if(subject && parts.length>1 && parts[0]===subject) parts.shift();
    return parts.join('·')||subject||title;
  }
  function fmtStamp(iso){
    if(!iso) return '';
    var d=new Date(iso);
    if(isNaN(d.getTime())) return '';
    return fmtMonthDayTime(d);
  }
  // 用时文案全站一份实现，见 PracticeShell.elapsed
  var dur = PracticeShell.elapsed;
  function brief(text){
    // 列表里的题干摘要只占一行：公式定界符和换行先去掉，截断交给样式
    return String(text==null?'':text)
      .replace(/\$\$?/g,'')
      .replace(/^[#>*\-\s]+/,'')
      .replace(/\s+/g,' ')
      .trim();
  }

  function setCount(){
    var label=totalText? totalText+' 条已提交会话' : '';
    if(cnt) cnt.textContent=label;
    setTabCounts();
    PracticeShell.head('练习记录', label);
  }
  function curPool(){ return tab==='wrong'? wrongPool : pool; }
  function inPool(p,id){
    for(var i=0;i<p.length;i++){ if(String(p[i].session_id)===String(id)) return true; }
    return false;
  }
  function setTabCounts(){
    var n=$('recTabNormalCnt'), w=$('recTabWrongCnt');
    if(n) n.textContent=pool.length? String(pool.length) : '';
    if(w) w.textContent=wrongPool.length? String(wrongPool.length) : '';
  }
  function setFoot(html){ foot.innerHTML=html; }

  function rowHtml(row){
    var ans=num(row.answered_count), cor=num(row.correct_count);
    var p=safePct(cor,ans), tone=PracticeShell.tone(p);
    var id=row.session_id==null?'':String(row.session_id);
    var difficulty={low:'低',medium:'中',high:'高'}[row.difficulty];
    return '<button type="button" class="pick'+(id&&id===selId?' on':'')+'" data-id="'+esc(id)+'"'+
      (id===selId?' aria-current="true"':'')+'>'+
      '<div class="l1"><span class="nm">'+esc(displayTitle(row.question_set_title,row.subject_name))+'</span>'+(!row.printed_at?'<span class="print-status">未打印</span>':'')+
        '<span class="pill '+tone+'">'+cor+'/'+ans+'</span></div>'+
      '<div class="l2"><span>完成 '+esc(fmtStamp(row.submitted_at))+'</span></div>'+
      '<div class="l2"><span>作答用时 '+esc(dur(row.elapsed_seconds))+'</span>'+
        (difficulty?'<span>·</span><span>难度 '+difficulty+'</span>':'')+
        '<span class="bar"><i class="'+tone+'" style="width:'+p+'%"></i></span></div>'+
      '</button>';
  }
  function appendChunk(){
    var p=curPool();
    var next=p.slice(shown[tab], shown[tab]+PAGE_SIZE);
    if(next.length){
      list.insertAdjacentHTML('beforeend', next.map(rowHtml).join(''));
      shown[tab]+=next.length;
    }
    list.removeAttribute('aria-busy');
    setFoot((shown[tab]<p.length||!ended)?'<button type="button" class="btn blk" id="recMore">加载更多</button>':'');
  }
  async function fetchChunk(){
    var data=await PracticeAPI.records(FETCH_SIZE, fetched);
    var rows=(data&&data.records)||[];
    // 按来源分池：错题练习的记录进「错题」Tab，其余记录全部进「习题」Tab。
    pool=pool.concat(rows.filter(function(r){ return r.kind!=='wrong_book'; }));
    wrongPool=wrongPool.concat(rows.filter(function(r){ return r.kind==='wrong_book'; }));
    fetched+=rows.length;
    ended=rows.length<FETCH_SIZE;
    totalText=ended? String(fetched) : fetched+'+';
    setCount();
  }
  async function loadMore(){
    if(loading) return;
    if(shown[tab]>=curPool().length){
      if(ended) return;
      loading=true;
      setFoot('<div class="empty">正在读取记录</div>');
      try{ await fetchChunk(); }
      catch(error){ console.error(error); setFoot('<button type="button" class="btn blk" id="recRetry">重试</button>'); loading=false; return; }
      loading=false;
    }
    appendChunk();
  }
  /* Tab 切换：重画当前池的分页列表；选中的记录若不在新 Tab 里就落到第一条。 */
  function switchTab(next){
    if(next!=='normal' && next!=='wrong') return;
    tab=next;
    var tabs=document.querySelectorAll('.rec-tab');
    for(var i=0;i<tabs.length;i++){
      var on=tabs[i].dataset.tab===tab;
      tabs[i].classList.toggle('on',on);
      tabs[i].setAttribute('aria-selected',on?'true':'false');
    }
    list.innerHTML='';
    setFoot('');
    if(!curPool().length){
      if(!ended){ loadMore(); return; }
      selId='';
      list.innerHTML='<div class="empty">'+(tab==='wrong'?'暂无错题练习记录':'暂无练习记录')+'</div>';
      detail.innerHTML='';
      return;
    }
    appendChunk();
    if(selId && inPool(curPool(),selId)){
      var picks=list.querySelectorAll('.pick');
      for(i=0;i<picks.length;i++) picks[i].classList.toggle('on', picks[i].dataset.id===String(selId));
    }else{
      select(curPool()[0].session_id,false);
    }
  }
  async function start(){
    if(loading) return;
    loading=true;
    setCount();
    list.setAttribute('aria-busy','true');
    list.innerHTML='<div class="empty">正在读取记录</div>';
    setFoot('');
    try{
      await fetchChunk();
      list.innerHTML='';
      if(!pool.length && !wrongPool.length){
        list.innerHTML='<div class="empty">暂无练习记录</div>';
        detail.innerHTML='';
        selId='';
      }else{
        if(!curPool().length){ switchTab(tab==='normal'?'wrong':'normal'); }
        else { appendChunk(); select(curPool()[0].session_id,false); }
      }
    }catch(error){
      console.error(error);
      list.removeAttribute('aria-busy');
      list.innerHTML='<div class="empty">加载失败</div>';
      setFoot('<button type="button" class="btn blk" id="recRetry">重试</button>');
    }finally{ loading=false; }
  }

  function stat(lb, value, tone){
    return '<div class="dt-stat"><div class="lb">'+esc(lb)+'</div><div class="v'+(tone?' '+tone:'')+'">'+esc(value)+'</div></div>';
  }

  function renderDetail(row){
    var ans=num(row.answered_count), cor=num(row.correct_count), wrg=num(row.wrong_count);
    var p=safePct(cor,ans), tone=PracticeShell.tone(p);
    var meta='<span class="pill">'+esc(row.subject_name||'未分类')+'</span>'+
      '<span>'+esc(fmtStamp(row.submitted_at))+' 提交</span>';
    if(row.started_at) meta+='<span>'+esc(fmtStamp(row.started_at))+' 开始</span>';
    var difficultyLabel={low:'低',medium:'中',high:'高'}[row.difficulty];
    var statCols=difficultyLabel ? 3 : 2;
    var detailData=cache[row.session_id];
    var h='<div class="dt-hd">'+
      '<button type="button" class="md-back" data-back>← 返回</button>'+
      '<h3>'+esc(displayTitle(row.question_set_title,row.subject_name))+'</h3>'+
      '<div class="meta">'+meta+'</div>'+
      '<div class="dt-stats" style="--dt-cols:'+statCols+'">'+
        stat('正确率',PracticeShell.pct(p),tone)+stat('作答时间',dur(row.elapsed_seconds))+
        (difficultyLabel ? stat('难度',difficultyLabel) : '')+
      '</div>'+
      '<div class="dt-acts" role="group" aria-label="这条记录的操作">'+
        '<button type="button" class="btn sm ico" id="recReview" title="答题回顾" aria-label="答题回顾">'+ico('pencil')+'</button>'+
        '<button type="button" class="btn sm" id="recPrintOdd" title="打印奇数页（正序）" aria-label="打印奇数页，正序">'+ico('printer')+'奇</button>'+
        '<button type="button" class="btn sm" id="recPrintEven" title="打印偶数页（倒序）" aria-label="打印偶数页，倒序">'+ico('printer')+'偶</button>'+
        '<button type="button" class="btn sm ico" id="recWrong" aria-pressed="'+(wrongOnly?'true':'false')+'"'+
          ' title="只看错题'+(wrg?'（'+wrg+'）':'')+'" aria-label="只看错题'+(wrg?'，'+wrg+' 题':'')+'">'+ico('funnel')+'</button>'+
      '</div></div>'+
      '<div id="recQs"><div class="empty">正在读取明细</div></div>';
    detail.innerHTML=h;
    detail.scrollTop=0;
  }

  function imgHtml(assets, role, optionKey){
    var items=(window.PracticeRender&&PracticeRender.assetList)?PracticeRender.assetList(assets,role,optionKey):[];
    if(!items.length) return '';
    return '<div class="q-imgs">'+items.map(function(asset){
      return '<img src="'+esc(asset.path)+'" alt="'+esc(asset.alt||'')+'" loading="lazy">';
    }).join('')+'</div>';
  }
  function answerKeySet(value){
    var set={};
    String(value==null?'':value).split(/[,，、\s]+/).forEach(function(k){
      k=k.trim(); if(k) set[k]=true;
    });
    return set;
  }
  function optionHtml(q, option, correct, mine){
    var key=String(option.key==null?'':option.key).trim();
    /* 多选题的正解和作答是「A,C,E」这种串，直接整串比永远比不中，得拆成字母集合。 */
    var correctSet=answerKeySet(correct), mineSet=answerKeySet(mine);
    var isMulti=q.question_type==='multiple_choice';
    var inCorrect=!!(key&&correctSet[key]), inMine=!!(key&&mineSet[key]);
    var cls='q-opt';
    /* 多选：正解没选到标黄（漏选），我选中但不是正解标红（多选错项），选对的正解标绿。 */
    if(inCorrect) cls+= (isMulti && !inMine) ? ' missed' : ' right';
    else if(inMine) cls+= isMulti ? ' wrong' : ' mine';
    return '<div class="'+cls+'"><span class="k">'+esc(key)+'</span>'+
      '<span class="c">'+imgHtml(q.assets,'option',key)+
      PracticeRender.renderContent(option.content,option.content_format)+'</span></div>';
  }
  /* 展开面板右上角只有一个动作：把这道题从这条记录里删掉（统计同步回扣，见后端接口）。 */
  function panelHtml(q){
    var correct=String(q.correct_answer==null?'':q.correct_answer).trim();
    var mine=String(q.selected_answer==null?'':q.selected_answer).trim();
    var opts=Array.isArray(q.options)?q.options:[];
    var h='<button type="button" class="q-del" data-del aria-label="删除这道题" title="删除这道题">'+PracticeShell.ico('trash')+'</button>';
    h+='<div class="stem">'+imgHtml(q.assets,'stem')+
      PracticeRender.renderContent(q.stem,q.stem_format)+'</div>';
    if(opts.length) h+='<div class="q-opts">'+opts.map(function(o){return optionHtml(q,o,correct,mine);}).join('')+'</div>';
    h+='<div class="q-ans"><span>你 <b>'+esc(mine||'未答')+'</b></span><span>正解 <b>'+esc(correct||'—')+'</b></span>'+
      (q.topic_name?'<span>'+esc(q.topic_name)+'</span>':'')+'</div>';
    if(q.explanation) h+='<div class="q-expl">'+imgHtml(q.assets,'explanation')+
      PracticeRender.renderContent(q.explanation,q.explanation_format)+'</div>';
    return h;
  }
  function qRowHtml(q,i){
    var state=q.result==='correct'?' ok':(q.result==='wrong'?' bad':'');
    return '<button type="button" class="q-row" data-i="'+i+'" aria-expanded="false">'+
      '<span class="no'+state+'">'+(i+1)+'</span>'+
      '<span class="stem">'+esc(brief(q.stem))+'</span></button>'+
      '<div class="q-exp" hidden></div>';
  }
  /* 考点统计：把这条记录的题目按考点归类，给出各类对错与正确率。
     只有一个考点时不铺表（单行没有比较意义），「只看错题」也不影响这里的全卷口径。 */
  function topicStatsHtml(qs){
    var buckets={};
    for(var i=0;i<qs.length;i++){
      var q=qs[i];
      var name=(q && (q.topic_name || q.topic)) || '未归类';
      var b=buckets[name];
      if(!b){ b=buckets[name]={name:name,total:0,answered:0,correct:0,wrong:0}; }
      b.total++;
      var r=q && q.result;
      if(r==='correct'||r==='wrong'){
        b.answered++;
        if(r==='correct') b.correct++; else b.wrong++;
      }
    }
    var rows=Object.keys(buckets).map(function(k){ return buckets[k]; })
      .sort(function(a,b){ return (b.wrong-a.wrong) || (b.answered-a.answered) || (b.total-a.total); });
    if(rows.length<2) return '';
    var h='<div class="sect">考点统计<span class="ln"></span></div><div class="q-topics">';
    for(var j=0;j<rows.length;j++){
      var b2=rows[j];
      var pct=b2.answered ? Math.round(b2.correct*100/b2.answered) : -1;
      var tone=pct<0 ? 'na' : (pct>=60 ? 'ok' : 'bad');
      var extra=b2.total>b2.answered ? ' · 未答 '+(b2.total-b2.answered) : '';
      h+='<div class="tp-card '+tone+'">'
        + '<span class="n">'+esc(b2.name)+'</span>'
        + '<span class="p">'+(pct<0?'—':pct+'%')+'</span>'
        + '<span class="v">对 '+b2.correct+' · 错 '+b2.wrong+extra+'</span>'
        + '</div>';
    }
    return h+'</div>';
  }

  function paintQuestions(id){
    if(selId!==id) return;
    var box=$('recQs');
    var data=cache[id];
    if(!box||!data) return;
    if(data.err||!data.qs.length){ box.innerHTML='<div class="empty">这条记录没有逐题明细</div>'; return; }
    var rows=[];
    for(var i=0;i<data.qs.length;i++){
      if(wrongOnly&&data.qs[i].result!=='wrong') continue;
      rows.push(qRowHtml(data.qs[i],i));   // 序号仍按整卷原题号，方便回查
    }
    var h=topicStatsHtml(data.qs);
    h+='<div class="sect">原题与解析<span class="ln"></span></div>';
    h+=rows.length? '<div class="q-list">'+rows.join('')+'</div>'
                  : '<div class="empty">这套题没有错题，全对</div>';
    box.innerHTML=h;
  }
  async function loadDetail(row){
    var id=row.session_id;
    if(cache[id]){ paintQuestions(id); return; }
    try{
      var data=await PracticeAPI.record(id);
      var rec=(data&&data.record)||{};
      cache[id]={qs:Array.isArray(rec.questions)?rec.questions:[], err:''};
    }catch(error){
      console.error(error);
      cache[id]={qs:[], err:String(error&&error.message||error)};
    }
    if(selId===id) renderDetail(row);
    paintQuestions(id);
  }
  function findRow(id){
    for(var i=0;i<pool.length;i++){ if(String(pool[i].session_id)===String(id)) return pool[i]; }
    for(i=0;i<wrongPool.length;i++){ if(String(wrongPool[i].session_id)===String(id)) return wrongPool[i]; }
    return null;
  }
  function select(id, byUser){
    var row=findRow(id);
    if(!row) return;
    selId=String(id);
    if(byUser){
      PracticeShell.pick(root, selId);
    }else{
      // 默认选中第一条只标状态，不把详情推到列表上面挡住入口
      var picks=list.querySelectorAll('.pick');
      for(var i=0;i<picks.length;i++) picks[i].classList.toggle('on', picks[i].dataset.id===selId);
    }
    renderDetail(row);
    loadDetail(row);
  }

  var pressTimer=null, pressTarget=null, longPressed=false;
  function closeRecordMenu(){
    var menu=document.getElementById('recordContextMenu');
    if(menu) menu.remove();
  }
  function openRecordMenu(button){
    closeRecordMenu();
    var id=button.dataset.id;
    var menu=document.createElement('div');
    menu.id='recordContextMenu'; menu.className='record-context-menu'; menu.setAttribute('role','menu');
    menu.innerHTML='<button type="button" role="menuitem" data-record-action="copy">复制 ID</button>'+
      '<button type="button" role="menuitem" data-record-action="delete" class="danger">删除</button>';
    document.body.appendChild(menu);
    var rect=button.getBoundingClientRect();
    menu.style.left=Math.max(8,Math.min(rect.left,window.innerWidth-menu.offsetWidth-8))+'px';
    menu.style.top=Math.max(8,Math.min(rect.top,window.innerHeight-menu.offsetHeight-8))+'px';
    menu.dataset.id=id;
  }
  list.addEventListener('pointerdown',function(event){
    var button=event.target.closest('.pick');
    if(!button||event.button!==0) return;
    clearTimeout(pressTimer); pressTarget=button; longPressed=false;
    pressTimer=setTimeout(function(){ longPressed=true; openRecordMenu(button); },520);
  });
  ['pointerup','pointercancel','pointerleave'].forEach(function(type){
    list.addEventListener(type,function(){ clearTimeout(pressTimer); });
  });
  list.addEventListener('contextmenu',function(event){
    var button=event.target.closest('.pick');
    if(!button) return;
    event.preventDefault(); longPressed=true; openRecordMenu(button);
  });
  var tabsEl=document.querySelector('.rec-tabs');
  if(tabsEl) tabsEl.addEventListener('click',function(event){
    var btn=event.target.closest('.rec-tab');
    if(btn&&btn.dataset.tab) switchTab(btn.dataset.tab);
  });
  list.addEventListener('click', function(event){
    var pick=event.target.closest('.pick');
    if(pick&&pick.dataset.id){
      if(longPressed){ event.preventDefault(); longPressed=false; return; }
      select(pick.dataset.id,true);
    }
  });
  document.addEventListener('click',function(event){
    var item=event.target.closest('#recordContextMenu [data-record-action]');
    if(!item){ if(!event.target.closest('#recordContextMenu')) closeRecordMenu(); return; }
    var menu=item.closest('#recordContextMenu'), id=menu.dataset.id;
    var action=item.dataset.recordAction; closeRecordMenu();
    if(action==='copy'){
      PracticeShell.copyText(id).then(function(ok){PracticeShell.toast(ok?'已复制 ID':'复制失败');});
      return;
    }
    var row=findRow(id);
    if(!row||!window.confirm('确定删除这条练习记录？此操作不可恢复。')) return;
    PracticeAPI.deleteRecord(id).then(function(){
      var wasWrong=wrongPool.some(function(r){ return String(r.session_id)===id; });
      pool=pool.filter(function(r){return String(r.session_id)!==id;});
      wrongPool=wrongPool.filter(function(r){return String(r.session_id)!==id;});
      cache[id]=null; fetched=Math.max(0,fetched-1);
      if(wasWrong===(tab==='wrong')) shown[tab]=Math.max(0,shown[tab]-1);
      closeRecordMenu();
      if(!pool.length && !wrongPool.length){ selId=''; list.innerHTML='<div class="empty">暂无练习记录</div>'; detail.innerHTML=''; setFoot(''); totalText='0'; setCount(); }
      else if(!curPool().length){ setTabCounts(); switchTab(wasWrong?'normal':'wrong'); }
      else { list.innerHTML=''; setFoot(''); setTabCounts(); appendChunk(); select(String(curPool()[0].session_id),false); }
      PracticeShell.toast('记录已删除');
    }).catch(function(error){PracticeShell.toast('删除失败：'+String(error.message||error));});
  });
  foot.addEventListener('click', function(event){
    if(event.target.closest('#recMore')) loadMore();
    else if(event.target.closest('#recRetry')) start();
  });
  function expandRow(row){
    var panel=row.nextElementSibling;
    if(!panel||!panel.classList.contains('q-exp')) return;
    if(row.getAttribute('aria-expanded')==='true'){
      row.setAttribute('aria-expanded','false');
      panel.hidden=true;
      return;
    }
    // 逐题详情采用手风琴：打开当前题前，先折叠同一记录中其他已展开题。
    var expanded=document.querySelectorAll('#recQs .q-row[aria-expanded="true"]');
    for(var i=0;i<expanded.length;i++){
      if(expanded[i]===row) continue;
      expanded[i].setAttribute('aria-expanded','false');
      var other=expanded[i].nextElementSibling;
      if(other) other.hidden=true;
    }
    row.setAttribute('aria-expanded','true');
    panel.hidden=false;
    if(panel.dataset.done) return;
    var data=cache[selId];
    var q=data&&data.qs?data.qs[Number(row.dataset.i)]:null;
    if(!q) return;
    panel.dataset.done='1';
    if(PracticeRender.needsMath(q)){
      PracticeRender.ensureKatex().then(function(){ panel.innerHTML=panelHtml(q); },
        function(){ panel.innerHTML=panelHtml(q); });
    }else{
      panel.innerHTML=panelHtml(q);
    }
  }
  /* 打印：全站唯一的用户可见打印入口（PracticeShell.printPaper + paperQuestionHtml），
     分「奇（正序）」「偶（倒序）」两个键，没有整篇键：由 Shell 按盒子切页后只交对应页。
      作答页不再有打印键，只留 beforeprint 兜底走同一张纸；纸面始终只挂一张，
      屏幕那一层（含底部加载容器）整块不上纸。 */
  function printRecord(mode){
    mode = mode === 'even' ? 'even' : 'odd';
    var row=findRow(selId);
    var data=cache[selId];
    if(!row||!data||!data.qs||!data.qs.length){ PracticeShell.toast('这条记录没有可打印的题目'); return; }
    // 只看错题时先筛一遍，没错题就不该拉起打印。
    // 纸面题号一律用原卷题号：只打错题也不能把题号重排成 1..n，否则和纸尾答案表对不上。
    // 纸面只出已作答的题（提前交卷口径），题号保留记录里的原位置：见 PracticeRender.paperSettledItems。
    var items = PracticeRender.paperSettledItems(data.qs);
    if(!items.length && !wrongOnly){ PracticeShell.toast('这条记录没有可打印的题目'); return; }
    if(wrongOnly) items = items.filter(function(it){ return it.q.result === 'wrong'; });
    if(!items.length){ PracticeShell.toast('这套题没有错题'); return; }
    var title=displayTitle(row.question_set_title,row.subject_name);
    // 用户触发打印即视为已打印状态（不等待浏览器打印对话框是否完成）。
    if(!row.printed_at){
      var wasPrintedAt=row.printed_at;
      // Update the current view immediately; the backend remains authoritative.
      row.printed_at='triggered';
      var visibleRows=document.querySelectorAll('#recList .pick');
      for(var j=0;j<visibleRows.length;j++){
        if(visibleRows[j].dataset.id===String(selId)){ visibleRows[j].outerHTML=rowHtml(row); break; }
      }
      PracticeAPI.markRecordPrinted(selId).then(function(result){
        var updated=result&&result.record;
        if(updated){
          Object.keys(updated).forEach(function(key){row[key]=updated[key];});
          var buttons=document.querySelectorAll('#recList .pick');
          for(var i=0;i<buttons.length;i++){
            if(buttons[i].dataset.id===String(selId)){ buttons[i].outerHTML=rowHtml(row); break; }
          }
        }
      }).catch(function(error){
        console.error('记录打印状态失败',error);
        row.printed_at=wasPrintedAt;
        var rows=document.querySelectorAll('#recList .pick');
        for(var k=0;k<rows.length;k++) if(rows[k].dataset.id===String(selId)){ rows[k].outerHTML=rowHtml(row); break; }
      });
      row.printed=true;
      row.printed_at='pending';
    }
    // 纸面现拼：等公式库就绪后由 PracticeShell 调用，纸上才是排版好的式子而不是 $...$ 原文。
    // 题面不给正解，末尾统一附「参考答案」表（答错与未答的题号＋正确答案）。
    function build(){
      var h='<h1 class="paper-title">'+esc(title)+'</h1>';
      for(var i=0;i<items.length;i++){ h+=PracticeRender.paperQuestionHtml(items[i].q, items[i].no-1); }
      h+=PracticeRender.paperAnswerKeyHtml(PracticeRender.paperAnswerKeyRows(items));
      return h;
    }
    // 作业名带上奇/偶，打印机队列里能分清是哪一趟。
    var jobTitle = title + (mode === 'even' ? ' · 偶数页' : ' · 奇数页');
    if(PracticeShell.printPaper){ PracticeShell.printPaper(jobTitle, build, mode); return; }
    PracticeShell.printPage(jobTitle, function(){}, function(){}, mode);
  }

  function setWrongOnly(on){
    wrongOnly=!!on;
    var btn=document.getElementById('recWrong');
    if(btn) btn.setAttribute('aria-pressed', wrongOnly?'true':'false');
    paintQuestions(selId);
  }

  /* 删掉记录里的第 N 题（N 就是面板上显示的题号）：后端会同步回扣统计、
     重排剩余题的题号并重算错题本，所以前端只按返回结果把这条记录重画一遍。 */
  function deleteQuestion(btn,q,index){
    if(!q) return;
    // 记下 belongsTo：确认框开着时用户可能已经切到别的记录，不能把 A 的题删到 B 上。
    var belongsTo=selId;
    var row=findRow(belongsTo);
    if(!row) return;
    var data0=cache[belongsTo];
    if(!data0||!data0.qs) return;
    var left=data0.qs.length;
    var warn = left<=1
      ? '这是这条记录的最后一道题，删掉后整条记录都会消失，统计同步回扣。'
      : '删除后这道题不再出现在记录与打印里，科目/每日/考点统计与错题本按剩余题目重算。';
    PracticeShell.confirm('删除第 '+(index+1)+' 题', warn+'此操作不可恢复。', {okText:'删除', danger:true})
      .then(function(yes){
        if(!yes) return;
        btn.disabled=true;
        return PracticeAPI.removeRecordQuestion(belongsTo, index+1).then(function(res){
          var data=cache[belongsTo];
          if(!data) return;
          if(res && res.remaining){
            data.qs.splice(index,1);
            // 记录行的对/错/已答数以后端返回的汇总为准，避免本地算错。
            if(res.summary) Object.keys(res.summary).forEach(function(k){ row[k]=res.summary[k]; });
            var visible=list.querySelectorAll('.pick');
            for(var i=0;i<visible.length;i++){
              if(visible[i].dataset.id===String(belongsTo)){ visible[i].outerHTML=rowHtml(row); break; }
            }
            paintQuestions(belongsTo);
            setTabCounts();
            PracticeShell.toast('已删除第 '+(index+1)+' 题');
            return;
          }
          // 最后一题：记录整条没了，和长按删除同一套收尾。
          var wasWrong=wrongPool.some(function(r){ return String(r.session_id)===belongsTo; });
          pool=pool.filter(function(r){return String(r.session_id)!==belongsTo;});
          wrongPool=wrongPool.filter(function(r){return String(r.session_id)!==belongsTo;});
          cache[belongsTo]=null; fetched=Math.max(0,fetched-1);
          if(wasWrong===(tab==='wrong')) shown[tab]=Math.max(0,shown[tab]-1);
          if(!pool.length && !wrongPool.length){ selId=''; list.innerHTML='<div class="empty">暂无练习记录</div>'; detail.innerHTML=''; setFoot(''); totalText='0'; setCount(); }
          else if(!curPool().length){ setTabCounts(); switchTab(wasWrong?'normal':'wrong'); }
          else { list.innerHTML=''; setFoot(''); setTabCounts(); appendChunk(); select(String(curPool()[0].session_id),false); }
          PracticeShell.toast('记录已删除');
        });
      })
      .catch(function(error){ btn.disabled=false; PracticeShell.toast('删除失败：'+String(error&&error.message||error)); });
  }

  detail.addEventListener('click', function(event){
    if(event.target.closest('#recReview')){
      // 交卷记录的 session 就是回顾入口：答题页按 record 载入即进回顾模式
      if(selId) window.location.href='quiz.html?record='+encodeURIComponent(selId);
      return;
    }
    if(event.target.closest('#recPrintOdd')){ printRecord('odd'); return; }
    if(event.target.closest('#recPrintEven')){ printRecord('even'); return; }
    if(event.target.closest('#recWrong')){ setWrongOnly(!wrongOnly); return; }
    var del=event.target.closest('[data-del]');
    if(del){
      var host=del.closest('.q-exp');
      var trigger=host&&host.previousElementSibling;
      var data=cache[selId];
      var idx=trigger?Number(trigger.dataset.i):-1;
      var q=data&&data.qs&&idx>=0?data.qs[idx]:null;
      deleteQuestion(del,q,idx);
      return;
    }
    var row=event.target.closest('.q-row');
    if(row) expandRow(row);
  });

  /* 下拉刷新：重拉第一页并保住当前选中的那条记录。
     逐题明细缓存整体作废（交卷后答案可能被修正，旧缓存会把错答案一直挂着）。 */
  async function refresh(){
    if(loading) return;
    var keep=selId;
    loading=true;
    loadWrongBook();   // 下拉刷新同时刷新错题本两模块（交卷划掉后计数要跟上）
    try{
      pool=[]; wrongPool=[]; shown={normal:0,wrong:0}; fetched=0; ended=false; totalText=''; cache={};
      await fetchChunk();
      list.innerHTML='';
      if(!curPool().length){
        selId=''; list.innerHTML='<div class="empty">'+(curPool()===wrongPool?'暂无错题练习记录':'暂无练习记录')+'</div>';
        detail.innerHTML=''; setFoot('');
      }else{
        appendChunk();
        select(keep && inPool(curPool(),keep) ? keep : curPool()[0].session_id, false);
      }
    }catch(error){
      console.error(error);
      setFoot('<button type="button" class="btn blk" id="recRetry">重试</button>');
    }finally{ loading=false; }
  }

  /* ================================================================
     错题本：答题记录上方的一个容器，两行分别是「错题回忆」「错题练习」。
     题数只在容器标题报一次（wbRecallCnt），两行各显示自己的进度：
       · 错题回忆 —— 已回顾 x / n 题（全部标记完显示"已全部回顾"）；
       · 错题练习 —— 已答 x / n 题（答满或答够 10 题显示"可交卷"）。
     两个动作共用同一个错题本：回忆按标记逐题过，练习重做并答对划掉。
     数据都来自 /wrong-book；错题本为空或读取失败时整块隐藏，页面回到纯练习记录。
     ================================================================ */
  var wbItems=[], wbCount=0, wbOpen=null, wbRecallProg=null;
  var wbMods=$('wbMods'), wbCnt=$('wbRecallCnt'),
      wbRecallStat=$('wbRecallStat'), wbPracticeStat=$('wbPracticeStat'),
      wbRecallGo=$('wbRecallGo'), wbGo=$('wbGo');

  function renderWbRecall(){
    if(!wbRecallStat) return;
    var prog=wbRecallProg||{total:wbCount,marked:0,completed:false};
    var total=prog.total||wbCount, marked=prog.marked||0;
    // 按钮只写「回忆」两字，进度写在按钮下方：按钮短、状态不挤。
    wbRecallStat.textContent = prog.completed
      ? ('全部 '+total+' 题已回顾')
      : ('已回顾 '+marked+' / '+total+' 题');
  }

  /* 错题回忆：跳到答题页，直接从错题本 API 加载全部错题，题号导航 1-N。 */
  function startWbRecall(btn){
    if(!btn||btn.disabled) return;
    window.location.href='quiz.html?wrong-recall=1';
  }
  function renderWbPractice(){
    if(!wbPracticeStat) return;
    /* 分母与回忆行同源：用错题本实时总数（wbCount），不用会话快照的 item_count——
       进行中会话是入本时的快照，新错题入本后它会落后，两行题数就对不上了。
       已答数由后端按「会话 ∩ 错题本」联查，点「练习」时后端再把会话补齐到同数。 */
    var n=wbCount;
    var a=wbOpen?(wbOpen.answered_count||0):0;
    var done=!!wbOpen&&n>0&&a>=n;
    // 交卷门槛与答题页一致：答够 10 题就能交卷，没答的留在错题本。
    var canSubmit=!!wbOpen&&a>=10;
    // 按钮固定「练习」两字；答完的状态说明放在按钮下方。
    wbPracticeStat.textContent = wbOpen
      ? (done?('已答满 '+n+' 题 · 去交卷'):(canSubmit?('已答 '+a+' / '+n+' 题 · 可交卷'):('已答 '+a+' / '+n+' 题')))
      : (wbCount+' 道错题待练');
  }
  function startWbPractice(btn){
    if(!btn||btn.disabled) return;
    btn.disabled=true;
    PracticeSettings.load().then(function(){
      return PracticeAPI.startWrongBookPractice(PracticeSettings.settleMode);
    }).then(function(res){
      var sid=res&&res.practice&&res.practice.session_id;
      if(!sid) throw new Error('未返回练习会话');
      window.location.href='quiz.html?session='+encodeURIComponent(sid);
    }).catch(function(error){
      btn.disabled=false;
      PracticeShell.toast('无法进入错题练习：'+String(error&&error.message||error));
    });
  }
  async function loadWrongBook(){
    if(!wbMods) return;
    var wb;
    try{
      var res=await PracticeAPI.wrongBook();
      wb=(res&&res.wrong_book)||{};
    }catch(error){
      console.error('错题本加载失败',error);
      wbMods.hidden=true;
      return;
    }
    wbItems=Array.isArray(wb.items)?wb.items:[];
    wbCount=Number(wb.count)||0;
    wbOpen=wb.open_session||null;
    wbRecallProg=wb.recall||null;
    if(!wbCount){ wbMods.hidden=true; return; }
    wbMods.hidden=false;
    if(wbCnt) wbCnt.textContent=wbCount+' 题';
    renderWbRecall();
    renderWbPractice();
  }
  if(wbMods) wbMods.addEventListener('click',function(e){
    var recallBtn=e.target.closest('#wbRecallGo');
    if(recallBtn){ startWbRecall(recallBtn); return; }
    var go=e.target.closest('#wbGo');
    if(go) startWbPractice(go);
  });

  if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
    PracticeUI.pullRefresh({onRefresh: refresh});
  }
  start();
  loadWrongBook();
})();
