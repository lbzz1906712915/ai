(function(){
  var list = $('progList');
  if(!list) return;
  var overlay = $('tpOverlay');
  var title = $('tpDetailTitle');
  var body = $('tpDetailBody');
  var topicData = {};
  var weakItems = [];
  var progressSubjectsCache = [];
  var genActive = {}; // topic_id -> true：该考点有出题任务进行中
  var genTasks = [];
  var genSetSel = null; // 弹窗里的出题套数下拉（每次 showTopic 重建）
  var RECENT_Q = 80;
  var pageScrollY = 0;
  var activeCategory = 'all';
  list.innerHTML = skeletonHtml('progress');

  function weakForTopic(topicId){
    return weakItems.filter(function(item){ return item.topic_id === topicId; }).sort(function(a,b){
      return (b.wrong_count||0)-(a.wrong_count||0) || String(b.last_wrong_at||'').localeCompare(String(a.last_wrong_at||'')) || (a.correct_streak||0)-(b.correct_streak||0);
    });
  }
  function weakPreview(topicId){
    var items=weakForTopic(topicId);
    if(!items.length) return '';
    var shown=items.slice(0,3).map(function(item){ return '<span>'+escapeHtml(item.tag)+' · 错'+item.wrong_count+'</span>'; }).join('');
    var more=items.length>3?'<span>另有 '+(items.length-3)+' 个</span>':'';
    return '<div class="tc-weak-preview">'+shown+more+'</div>';
  }
  function relativeTime(value){
    if(!value) return '';
    var days=Math.floor((Date.now()-new Date(value).getTime())/86400000);
    if(days<=0) return '今天错过';
    if(days===1) return '昨天错过';
    return days+' 天前错过';
  }
  function renderProgress(subjects){
    list.removeAttribute('aria-busy');
    topicData={};
    if(!subjects.length){
      list.innerHTML='<div class="empty-state"><div class="empty-state-title">暂无进度数据</div><div class="empty-state-desc">完成练习后，会按科目与考点展示掌握情况</div><a class="btn btnp btn-sm" href="questionbank.html">去题库练习</a></div>';
      return;
    }
    var html='<div class="progress-filter" role="tablist" aria-label="进度分类">'+
      '<button type="button" class="progress-filter-btn is-active" data-progress-filter="all" role="tab" aria-selected="true">全部</button>'+ 
      '<button type="button" class="progress-filter-btn" data-progress-filter="公共" role="tab" aria-selected="false">公共</button>'+ 
      '<button type="button" class="progress-filter-btn" data-progress-filter="数学" role="tab" aria-selected="false">数学</button>'+ 
      '</div>';
    function subjectCards(subject){
      var cards=(subject.topics||[]).map(function(topic){
        topicData[topic.topic_id]=topic;
        var recentCount=topic.recent_answered_count||0;
        var totalCount=topic.answered_count||0;
        var percentage=Math.round(topic.recent_accuracy*100);
        var passed=topic.mastery_level==='mastered';
        var needsReview=topic.mastery_level==='needs_review';
        var tone=passed?'excellent':(needsReview?'poor':recentCount?'good':'faint');
        var status=passed?'已掌握':(needsReview?'待加强':(recentCount?'学习中':'未开始'));
        // 进度条：累计题数 / 80，超 80 满格；文字：分子显示实际累计题数(可超80)；正确率：最近80道
        var barRatio=Math.min(totalCount/RECENT_Q,1);
        var shownCount=totalCount;
        return '<button type="button" class="topic-card row-card card card-item tone-'+tone+'" data-topic-id="'+escapeHtml(topic.topic_id)+'" title="'+escapeHtml(topic.topic_name)+'">'+
          '<div class="tc-status">'+status+'</div><div class="tc-name">'+escapeHtml(topic.topic_name)+'</div>'+weakPreview(topic.topic_id)+
          '<div class="tc-bar-wrap" aria-hidden="true"><div class="tc-bar" style="transform:scaleX('+barRatio+')"></div></div>'+
          '<div class="tc-foot"><span class="tc-count">近 '+shownCount+'/'+RECENT_Q+' 题</span><span class="tc-pct">'+percentage+'%</span></div></button>';
      }).join('');
      return cards;
    }
    PracticeTaxonomy.progressGroups(subjects).forEach(function(group){
      var answered=0, topicCount=0;
      group.sections.forEach(function(subject){ answered+=subject.answered_count||0; topicCount+=(subject.topics||[]).length; });
      var cards=group.sections.map(subjectCards).filter(function(value){ return value; }).join('');
      html+='<section class="section-block progress-category" data-progress-category="'+escapeHtml(group.name)+'"><div class="section-block-hd"><div class="section-block-title">'+PracticeTaxonomy.categoryIcon(group)+'<span>'+escapeHtml(group.name)+'</span></div><div class="section-block-meta">'+group.sections.length+' 科 · '+topicCount+' 考点 · '+answered+' 题</div></div><div class="section-block-body"><div class="topic-grid">'+(cards||'<div class="topic-grid-empty">暂无考点</div>')+'</div></div></section>';
    });
    list.innerHTML=html;
    mountLlmCard();
    applyCategoryFilter();
    syncTopicButtons(); // 重渲染后恢复「AI生成中」角标
  }
  function showTopic(topicId){
    var data=topicData[topicId]; if(!data) return;
    var items=weakForTopic(topicId);
    title.textContent=data.topic_name;
    var weakHtml;
    if(!items.length){ weakHtml='<div class="tp-empty">当前没有待加强的细点。</div>'; }
    else {
      weakHtml='<div class="tp-detail-section"><span class="tp-detail-sectitle">待加强细点</span></div><ul class="tp-weak-list">'+items.map(function(item){
        var remaining=3-(item.correct_streak||0);
        var recovery=item.correct_streak ? '再连续答对 '+remaining+' 次即可移除' : '尚未开始纠正';
        return '<li class="tp-weak-item"><div><span class="tp-weak-tag">'+escapeHtml(item.tag)+'</span><span class="tp-weak-meta">'+recovery+'</span></div><span class="tp-weak-cnt">错 '+item.wrong_count+' 次</span></li>';
      }).join('')+'</ul>';
    }
    var genRunning=!!genActive[topicId];
    var countOpts=[1,2,3,4,5].map(function(n){
      return '<option value="'+n+'"'+(n===1?' selected':'')+'>出 '+n+' 套</option>';
    }).join('');
    body.innerHTML=weakHtml+
      '<div class="tp-detail-divider"></div>'+
      '<div class="tp-gen-row">'+
        '<select class="llm-select tp-gen-count" id="genSetCount" aria-label="出题套数"'+(genRunning?' disabled':'')+'>'+countOpts+'</select>'+
        '<button type="button" class="btn btnp btn-sm" id="genOpenBtn" data-topic-id="'+escapeHtml(topicId)+'"'+(genRunning?' disabled':'')+'>'+(genRunning?'出题中…':'AI 出题')+'</button>'+
      '</div>'+
      '<div class="tp-detail-know" id="genModelLine"></div>';
    genSetSel=$('genSetCount');
    var genOpenBtn=$('genOpenBtn');
    if(genOpenBtn) genOpenBtn.onclick=function(){ startGeneration(topicId); };
    var modelLine=$('genModelLine');
    if(modelLine && PracticeAPI.llmConfig){
      PracticeAPI.llmConfig().then(function(cfg){
        var cur=cfg&&cfg.current; if(!cur || modelLine.isConnected===false) return;
        var providerName=cur.provider;
        (cfg.providers||[]).forEach(function(p){ if(p.id===cur.provider) providerName=p.name||p.id; });
        modelLine.textContent='出题模型：'+providerName+' · '+cur.model;
      }).catch(function(){ if(modelLine.isConnected) modelLine.hidden=true; });
    }
    pageScrollY=window.scrollY||window.pageYOffset||0;
    document.body.style.top='-'+pageScrollY+'px';
    overlay.classList.remove('is-hidden');
    document.body.classList.add('tp-modal-open');
  }
  function closeTopic(){
    overlay.classList.add('is-hidden');
    document.body.classList.remove('tp-modal-open');
    document.body.style.top='';
    window.scrollTo(0,pageScrollY);
  }
  $('tpClose').onclick=closeTopic;
  overlay.querySelector('.ovl-bg').onclick=closeTopic;
  overlay.querySelector('.ovl-bg').addEventListener('touchmove',function(event){ event.preventDefault(); },{passive:false});
  document.addEventListener('keydown',function(event){ if(event.key==='Escape' && !overlay.classList.contains('is-hidden')) closeTopic(); });
  function applyCategoryFilter(){
    list.querySelectorAll('[data-progress-category]').forEach(function(item){
      item.hidden=activeCategory!=='all' && item.dataset.progressCategory!==activeCategory;
    });
    list.querySelectorAll('[data-progress-filter]').forEach(function(button){
      var selected=button.dataset.progressFilter===activeCategory;
      button.classList.toggle('is-active',selected);
      button.setAttribute('aria-selected',selected?'true':'false');
    });
  }
  list.addEventListener('click',function(event){
    var filter=event.target.closest('[data-progress-filter]');
    if(filter){ activeCategory=filter.dataset.progressFilter; applyCategoryFilter(); return; }
    var card=event.target.closest('.topic-card'); if(card) showTopic(card.dataset.topicId);
  });
  // 出题模型选择：Tab 栏外侧同一排最右（不进胶囊内部）；每次重渲染后重新对齐
  function mountLlmCard(){
    var card=document.getElementById('llmModelCard');
    var filter=list.querySelector('.progress-filter');
    if(!card||!filter) return;
    var row=card.parentElement;
    if(!row.classList.contains('progress-topbar')){
      row=document.createElement('div');
      row.className='progress-topbar';
      list.parentNode.insertBefore(row, list);
      row.appendChild(card);
    }
    var stale=row.querySelector('.progress-filter');
    if(stale) stale.remove();
    row.insertBefore(filter, card);
  }
  var llmState={ providers:[], current:null, loaded:false };
  function renderLlmOptions(){
    var providerSel=$('llmProviderSel'), modelSel=$('llmModelSel');
    if(!providerSel||!modelSel) return;
    providerSel.innerHTML='';
    llmState.providers.forEach(function(p){
      var opt=document.createElement('option');
      opt.value=p.id; opt.textContent=p.name||p.id;
      providerSel.appendChild(opt);
    });
    if(llmState.current&&llmState.current.provider) providerSel.value=llmState.current.provider;
    renderLlmModels();
  }
  function renderLlmModels(){
    var providerSel=$('llmProviderSel'), modelSel=$('llmModelSel');
    if(!providerSel||!modelSel) return;
    var pid=providerSel.value;
    var provider=llmState.providers.find(function(p){ return p.id===pid; });
    modelSel.innerHTML='';
    (provider?provider.models:[]).forEach(function(mid){
      var opt=document.createElement('option');
      opt.value=mid; opt.textContent=mid;
      modelSel.appendChild(opt);
    });
    var currentModel=(llmState.current&&llmState.current.provider===pid)?llmState.current.model:'';
    if(currentModel) modelSel.value=currentModel;
  }
  async function saveLlmSelection(){
    var providerSel=$('llmProviderSel'), modelSel=$('llmModelSel'), hint=$('llmSaveHint');
    if(!providerSel||!modelSel||!providerSel.value||!modelSel.value) return;
    providerSel.disabled=true; modelSel.disabled=true;
    if(hint) hint.textContent='保存中…';
    try{
      await PracticeAPI.llmSelect(providerSel.value, modelSel.value);
      llmState.current={ provider:providerSel.value, model:modelSel.value };
      if(hint) hint.textContent='已保存';
      toastMessage('出题模型已切换：'+modelSel.value);
    }catch(err){
      if(hint) hint.textContent=err.message||'保存失败';
    }finally{
      providerSel.disabled=false; modelSel.disabled=false;
      setTimeout(function(){ if(hint) hint.textContent=''; },2500);
    }
  }
  async function initLlmCard(){
    var card=document.getElementById('llmModelCard');
    if(!card||!PracticeAPI.llmConfig) return;
    if(!llmState.loaded){
      try{
        var data=await PracticeAPI.llmConfig();
        llmState.providers=data.providers||[];
        llmState.current=data.current||null;
        llmState.loaded=true;
      }catch(err){ card.style.display='none'; return; }
    }
    if(!llmState.providers.length){ card.style.display='none'; return; }
    renderLlmOptions();
    var providerSel=$('llmProviderSel'), modelSel=$('llmModelSel');
    providerSel.onchange=renderLlmModels;
    modelSel.onchange=saveLlmSelection;
  }
  function loadProgress(){
    return Promise.all([PracticeAPI.progress(),PracticeAPI.weakPoints().catch(function(){ return {items:[]}; })]).then(function(parts){
      weakItems=(parts[1]&&parts[1].items)||[];
      progressSubjectsCache=(parts[0]&&parts[0].subjects)||[];
      renderProgress(progressSubjectsCache);
    }).catch(function(error){ console.error(error); list.removeAttribute('aria-busy'); list.innerHTML='<div class="error-state">加载失败：'+escapeHtml(error.message)+' <button type="button" class="btn btno retry-progress">重试</button></div>'; });
  }
  list.addEventListener('click',function(event){ if(event.target.closest('.retry-progress')) loadProgress(); });

  /* ---------- AI 出题（直接启动；进度看题库占位题集，全局轮询解锁按钮） ---------- */
  var globalTimer=null;

  function startGeneration(topicId){
    if(genActive[topicId]) return;
    var data=topicData[topicId]; if(!data) return;
    var subj=(progressSubjectsCache||[]).find(function(s){ return (s.topics||[]).some(function(t){ return t.topic_id===topicId; }); });
    if(!subj) return;
    // 本地先锁按钮（毫秒级生效），后端任务台账做权威判重
    genActive[topicId]=true;
    var btn=$('genOpenBtn');
    if(btn){ btn.disabled=true; btn.textContent='提交中…'; }
    if(genSetSel){ genSetSel.disabled=true; }
    var setCount=genSetSel?Math.max(1,Math.min(5,parseInt(genSetSel.value,10)||1)):1;
    PracticeAPI.generationStart({
      subject_id:subj.subject_id, topic_id:topicId,
      set_count:setCount
    }).then(function(res){
      startGlobalPolling();
      if(btn){ btn.textContent='出题中…'; }
      toastMessage(setCount>1?('已开始批量出题 '+setCount+' 套（串行生成，题库里会出现「AI生成中」占位题集）'):('已开始出题：题库里会出现「AI生成中」占位题集'));
    }).catch(function(err){
      genActive[topicId]=false;
      if(btn){ btn.disabled=false; btn.textContent='AI 出题'; }
      if(genSetSel){ genSetSel.disabled=false; }
      toastMessage('出题启动失败：'+err.message);
    });
  }
  function toastMessage(message){
    var t=document.createElement('div');
    t.className='gen-toast';
    t.textContent=message;
    document.body.appendChild(t);
    setTimeout(function(){ t.classList.add('is-show'); },10);
    setTimeout(function(){ t.classList.remove('is-show'); setTimeout(function(){ t.remove(); },300); },3200);
  }
  function renderGenerationTasks(tasks){
    var box=document.getElementById('generationTasks');
    if(!box) return;
    var visible=(tasks||[]).filter(function(t){ return t.status==='failed'||t.status==='cancelled'; }).slice(0,8);
    if(!visible.length){ box.innerHTML=''; return; }
    box.innerHTML='<div class="gen-task-list">'+visible.map(function(t){
      var result=t.result||{}, sets=result.sets||[];
      var done=sets.length, total=t.set_count||0;
      var retry=' <button type="button" class="btn btnp btn-sm gen-retry" data-task-id="'+escapeHtml(t.task_id)+'">重试</button>';
      var topic=(topicData[t.topic_id]&&topicData[t.topic_id].topic_name)||'出题任务';
      return '<div class="gen-task-card is-failed"><div><strong>出题任务失败</strong><span class="gen-task-title">'+escapeHtml(topic)+' · '+done+'/'+total+' 套已完成</span></div><div class="gen-task-error">'+escapeHtml(t.error||'任务失败')+'</div>'+retry+'</div>';
    }).join('')+'</div>';
  }
  list.addEventListener('click',function(event){
    var retry=event.target.closest('.gen-retry');
    if(!retry) return;
    retry.disabled=true; retry.textContent='重试中…';
    PracticeAPI.generationRetry(retry.dataset.taskId).then(function(){ toastMessage('已重新开始未完成的出题任务'); startGlobalPolling(); }).catch(function(err){ retry.disabled=false; retry.textContent='重试'; toastMessage('重试失败：'+(err.message||'未知错误')); });
  });
  function activeTasksByTopic(){
    return PracticeAPI.generationTasks().then(function(res){
      var tasks=(res||{}).tasks||[];
      genTasks=tasks;
      renderGenerationTasks(tasks);
      genActive={};
      tasks.forEach(function(t){
        if(t.status==='pending'||t.status==='running'||t.status==='cancel_requested'){
          genActive[t.topic_id]=true;
        }
      });
      return genActive;
    }).catch(function(){ return genActive; });
  }
  // 全局轮询任务台账：有活跃任务→每4秒；全空闲→15秒慢查兜底（跨页面返回/后端重启恢复）
  function startGlobalPolling(){
    if(globalTimer) return;
    pollGlobal();
  }
  function pollGlobal(){
    globalTimer=null;
    activeTasksByTopic().then(function(){
      syncTopicButtons();
      if(overlay && !overlay.classList.contains('is-hidden')){
        // 弹窗开着时同步其按钮文案（完成后自动从「出题中…」恢复为「AI 出题」）
        var btn=$('genOpenBtn');
        var tid=btn && btn.dataset.topicId;
        genSetSel=$('genSetCount');
        if(btn && tid){
          var running=!!genActive[tid];
          if(running && !btn.disabled){ btn.disabled=true; btn.textContent='出题中…'; }
          else if(!running && btn.disabled){ btn.disabled=false; btn.textContent='AI 出题'; }
          if(genSetSel) genSetSel.disabled=running;
        }
      }
      globalTimer=setTimeout(pollGlobal, Object.keys(genActive).length>0 ? 4000 : 15000);
    });
  }
  // 进度页考点卡片上的轻量角标：该考点出题中
  function syncTopicButtons(){
    list.querySelectorAll('.topic-card[data-topic-id]').forEach(function(card){
      var tid=card.dataset.topicId;
      var badge=card.querySelector('.tc-gen-badge');
      if(genActive[tid] && !badge){
        badge=document.createElement('span');
        badge.className='tc-gen-badge';
        badge.textContent='AI生成中';
        card.appendChild(badge);
      }else if(!genActive[tid] && badge){
        badge.remove();
      }
    });
  }

  if(typeof PracticeUI!=='undefined'&&PracticeUI.pullRefresh){ PracticeUI.pullRefresh({onRefresh:function(){ return Promise.resolve(loadProgress()); }}); }
  initLlmCard();
  loadProgress();
  // 页面加载即恢复：若有进行中的任务，锁住对应按钮并开始轮询
  activeTasksByTopic().then(function(){
    startGlobalPolling();
    syncTopicButtons();
  });
})();
