(function(){
  var root=$('recMd'), list=$('recList'), foot=$('recFoot'), detail=$('recDetail'), cnt=$('recCnt');
  if(!root||!list||!foot||!detail) return;

  var PAGE_SIZE=24;      // 每次往列表里追加的行数
  var FETCH_SIZE=500;    // 记录接口单次上限：首屏一次取回就能拿到真实总数
  var pool=[], fetched=0, shown=0, loading=false, ended=false;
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
    PracticeShell.head('练习记录', label);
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
    var next=pool.slice(shown, shown+PAGE_SIZE);
    if(next.length){
      list.insertAdjacentHTML('beforeend', next.map(rowHtml).join(''));
      shown+=next.length;
    }
    list.removeAttribute('aria-busy');
    setFoot((shown<pool.length||!ended)?'<button type="button" class="btn blk" id="recMore">加载更多</button>':'');
  }
  async function fetchChunk(){
    var data=await PracticeAPI.records(FETCH_SIZE, fetched);
    var rows=(data&&data.records)||[];
    pool=pool.concat(rows);
    fetched+=rows.length;
    ended=rows.length<FETCH_SIZE;
    totalText=ended? String(fetched) : fetched+'+';
    setCount();
  }
  async function loadMore(){
    if(loading) return;
    if(shown>=pool.length){
      if(ended) return;
      loading=true;
      setFoot('<div class="empty">正在读取记录</div>');
      try{ await fetchChunk(); }
      catch(error){ console.error(error); setFoot('<button type="button" class="btn blk" id="recRetry">重试</button>'); loading=false; return; }
      loading=false;
    }
    appendChunk();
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
      if(!pool.length){
        list.innerHTML='<div class="empty">暂无练习记录</div>';
        detail.innerHTML='';
        selId='';
      }else{
        appendChunk();
        select(pool[0].session_id,false);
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
    if(row.generation_model) meta+='<span>'+esc(row.generation_model)+'</span>';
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
        '<button type="button" class="btn sm ico" id="recPrint" title="打印" aria-label="打印">'+ico('printer')+'</button>'+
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
  function optionHtml(q, option, correct, mine){
    var key=String(option.key==null?'':option.key).trim();
    var cls='q-opt'+(key&&key===correct?' right':'')+(key&&key===mine?' mine':'');
    return '<div class="'+cls+'"><span class="k">'+esc(key)+'</span>'+
      '<span class="c">'+imgHtml(q.assets,'option',key)+
      PracticeRender.renderContent(option.content,option.content_format)+'</span></div>';
  }
  var COPY_SVG = PracticeShell.ico('clipboard');
  /* 复制用的是题面原文（含 $...$ 公式源码），不带正解、作答和解析 */
  function copyTextOf(q){
    var lines=[String(q.stem==null?'':q.stem).trim()];
    (Array.isArray(q.options)?q.options:[]).forEach(function(o){
      var k=String(o.key==null?'':o.key).trim();
      var c=String(o.content==null?'':o.content).trim();
      if(c) lines.push((k?k+'. ':'')+c);
    });
    return lines.filter(Boolean).join('\n');
  }
  function copyQuestion(btn,q){
    if(!q){ PracticeShell.toast('题目还没加载完'); return; }
    PracticeShell.copyText(copyTextOf(q)).then(function(ok){
      PracticeShell.toast(ok?'已复制题干和选项':'复制失败，长按题目文字手动复制');
      if(ok){ btn.classList.add('done'); setTimeout(function(){ btn.classList.remove('done'); },1200); }
    });
  }
  function panelHtml(q){
    var correct=String(q.correct_answer==null?'':q.correct_answer).trim();
    var mine=String(q.selected_answer==null?'':q.selected_answer).trim();
    var opts=Array.isArray(q.options)?q.options:[];
    var h='<button type="button" class="q-copy" data-copy aria-label="复制本题题干和选项" title="复制题干和选项">'+COPY_SVG+'</button>';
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
    var h='<div class="sect">原题与解析<span class="ln"></span></div>';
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
      pool=pool.filter(function(r){return String(r.session_id)!==id;});
      cache[id]=null; fetched=Math.max(0,fetched-1); shown=Math.max(0,shown-1);
      closeRecordMenu();
      if(!pool.length){ selId=''; list.innerHTML='<div class="empty">暂无练习记录</div>'; detail.innerHTML=''; setFoot(''); totalText='0'; setCount(); }
      else { list.innerHTML=''; shown=0; appendChunk(); select(String(pool[0].session_id),false); }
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
  /* 打印：全站唯一的用户可见打印入口（PracticeShell.printPaper + paperQuestionHtml）。
     作答页不再有打印键，只留 beforeprint 兜底走同一张纸；纸面始终只挂一张，
     屏幕那一层（含底部加载容器）整块不上纸。 */
  function printRecord(){
    var row=findRow(selId);
    var data=cache[selId];
    if(!row||!data||!data.qs||!data.qs.length){ PracticeShell.toast('这条记录没有可打印的题目'); return; }
    // 只看错题时先筛一遍，没错题就不该拉起打印。
    var list=wrongOnly?data.qs.filter(function(q){ return q.result==='wrong'; }):data.qs;
    if(!list.length){ PracticeShell.toast('这套题没有错题'); return; }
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
    function build(){
      var h='';
      for(var i=0;i<list.length;i++){ h+=PracticeRender.paperQuestionHtml(list[i],i); }
      return h;
    }
    if(PracticeShell.printPaper){ PracticeShell.printPaper(title,build); return; }
    PracticeShell.printPage(title,function(){},function(){});
  }

  function setWrongOnly(on){
    wrongOnly=!!on;
    var btn=document.getElementById('recWrong');
    if(btn) btn.setAttribute('aria-pressed', wrongOnly?'true':'false');
    paintQuestions(selId);
  }

  detail.addEventListener('click', function(event){
    if(event.target.closest('#recReview')){
      // 交卷记录的 session 就是回顾入口：答题页按 record 载入即进回顾模式
      if(selId) window.location.href='quiz.html?record='+encodeURIComponent(selId);
      return;
    }
    if(event.target.closest('#recPrint')){ printRecord(); return; }
    if(event.target.closest('#recWrong')){ setWrongOnly(!wrongOnly); return; }
    var copy=event.target.closest('[data-copy]');
    if(copy){
      var host=copy.closest('.q-exp');
      var trigger=host&&host.previousElementSibling;
      var data=cache[selId];
      var q=data&&data.qs?data.qs[Number(trigger&&trigger.dataset.i)]:null;
      copyQuestion(copy,q);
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
    try{
      pool=[]; fetched=0; shown=0; ended=false; totalText=''; cache={};
      await fetchChunk();
      if(!pool.length){
        selId=''; list.innerHTML='<div class="empty">暂无练习记录</div>';
        detail.innerHTML=''; setFoot('');
      }else{
        list.innerHTML='';
        appendChunk();
        select(keep && findRow(keep) ? keep : pool[0].session_id, false);
      }
    }catch(error){
      console.error(error);
      setFoot('<button type="button" class="btn blk" id="recRetry">重试</button>');
    }finally{ loading=false; }
  }

  if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
    PracticeUI.pullRefresh({onRefresh: refresh});
  }
  start();
})();
