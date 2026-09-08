(function(){
  var section = $('qbSection');
  if(!section) return;

  var DELETE_WIDTH = 84;
  var swipeEnabled = false;
  // 骨架只在慢请求（>160ms）时出现：接口快就直接出真实列表，
  // 不再有「骨架(假分组撑高)→真实列表」的先展开后折叠跳动
  var skeletonTimer = setTimeout(function(){ section.innerHTML = skeletonHtml('list'); }, SKELETON_DELAY_MS);
  var swipe = {
    wrap: null,
    card: null,
    startX: 0,
    startY: 0,
    baseX: 0,
    dx: 0,
    axis: '',
    moved: false,
    ignoreClick: false
  };

  function canSwipe(){
    try {
      return window.matchMedia('(max-width: 760px), (hover: none) and (pointer: coarse)').matches;
    } catch(error) {
      return window.innerWidth <= 760;
    }
  }

  function syncSwipeMode(){
    swipeEnabled = canSwipe();
    document.body.classList.toggle('qb-swipe-mode', swipeEnabled);
    if(!swipeEnabled) closeAllSwipes();
  }

  function renderQB(sets){
    clearTimeout(skeletonTimer);
    section.removeAttribute('aria-busy');

    function displayTitle(title){
      var parts = String(title || '未命名题库').split('·');
      // 题库卡片只显示考点：去掉科目大类和末尾套序号。
      if(parts.length > 1) parts.shift();
      var result = parts.join('·').replace(/(?:·)?[（(]?第[一二三四五六七八九十百千万0-9]+套[）)]?$/, '').trim();
      return result || '未命名题库';
    }

    function setNumber(title){
      var match = String(title || '').match(/第([一二三四五六七八九十百千万0-9]+)套/);
      return match ? '第'+match[1]+'套' : '';
    }

    function createdTime(value){
      // 只展示 月-日 时:分，不带"创建时间"前缀和年份。
      if(!value) return '时间未知';
      var date = new Date(value);
      if(isNaN(date.getTime())) return String(value).replace('T',' ').replace(/Z$/,'');
      return String(date.getMonth()+1).padStart(2,'0')+'-'+String(date.getDate()).padStart(2,'0')+' '+String(date.getHours()).padStart(2,'0')+':'+String(date.getMinutes()).padStart(2,'0');
    }
    var bySubject = {};
    sets.forEach(function(set){
      var subject = set.subject_name || '未分类';
      if(!bySubject[subject]) bySubject[subject] = {files:[], total:0};
      bySubject[subject].files.push(set);
      bySubject[subject].total += set.question_count;
    });
    var html = '';
    PracticeTaxonomy.subjectGroups(bySubject).forEach(function(group){
      var setCount = 0;
      var qCount = 0;
      group.items.forEach(function(item){
        setCount += item.data.files.length;
        qCount += item.data.total;
      });
      html += '<section class="section-block">'+
        '<div class="section-block-hd">'+
          '<div class="section-block-title">'+PracticeTaxonomy.categoryIcon(group)+'<span>'+escapeHtml(group.name)+'</span></div>'+
          '<div class="section-block-meta">'+group.items.length+' 科 · '+setCount+' 套 · '+qCount+' 题</div>'+
        '</div>'+
        '<div class="section-block-body">';
      group.items.forEach(function(item){
        var pack = item.data;
        var files = pack.files.map(function(set){
          // AI 出题占位卡：生成中不可点入练习，完成后自动替换
          if(set.status === 'generating'){
            return '<div class="qb-file-wrap is-generating" data-id="'+escapeHtml(set.id)+'" data-name="'+escapeHtml(displayTitle(set.title))+'">'+
              '<div class="qb-file row-card item-card card card-item is-disabled" aria-disabled="true">'+
              '<div class="ic-title">'+escapeHtml(displayTitle(set.title))+'</div>'+
              '<div class="ic-set-number">'+escapeHtml(setNumber(set.title))+'</div>'+
             '<div class="ic-foot">'+
              '<span class="ic-meta ic-gen-meta"><span class="spinner spinner-sm" aria-hidden="true"></span>生成中</span>'+
              '</div></div></div>';
          }
          var answered = set.answered_count || 0;
          var total = set.question_count || 0;
          // 已作答的题在编号位置显示进度条，未作答的显示编号。
          var progressLine = '';
          if(answered > 0 && total > 0){
            var pct = Math.min(100, Math.round(answered/total*100));
            progressLine = '<div class="qb-progress">'+
              '<div class="qb-progress-track"><div class="qb-progress-fill" style="width:'+pct+'%"></div></div>'+
              '<span class="qb-progress-text">'+answered+'/'+total+'</span>'+
              '</div>';
          }else{
            progressLine = '<div class="ic-set-number ic-set-id">'+escapeHtml(String(set.id||'').replace(/^set-/,''))+'</div>';
          }
          return '<div class="qb-file-wrap" data-id="'+escapeHtml(set.id)+'" data-name="'+escapeHtml(displayTitle(set.title))+'">'+
            '<button type="button" class="qb-delete-action" aria-label="删除题库" tabindex="-1">'+
            '<svg class="qb-delete-ic" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 011-1h4a1 1 0 011 1v2"/></svg>'+
            '<span class="qb-delete-label">删除</span></button>'+
            '<div class="qb-file row-card item-card card card-item">'+
            '<div class="ic-title">'+escapeHtml(displayTitle(set.title))+'</div>'+
            progressLine+
            '<div class="ic-foot">'+
            '<span class="ic-meta">'+escapeHtml(createdTime(set.created_at))+'</span>'+
            '<button type="button" class="qb-del-btn" title="删除题集" aria-label="删除题集">'+
            '<svg class="qb-del-ic" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 011-1h4a1 1 0 011 1v2"/></svg>'+
            '</button>'+
            '<span class="ic-action">去练习</span>'+
            '</div></div></div>';
        }).join('');
        html += '<section class="qb-subject">'+
          '<div class="section-subhead">'+
          '<span class="section-subhead-title">'+escapeHtml(item.name)+'</span>'+ 
          '<span class="section-subhead-meta">'+pack.files.length+' 套 · '+pack.total+' 题</span>'+ 
          '</div><div class="rec-list">'+files+'</div></section>';
      });
      html += '</div></section>';
    });
    section.innerHTML = html || (
      '<div class="empty-state">'+
        '<div class="empty-state-title">暂无题库</div>'+
        '<div class="empty-state-desc">导入题集后，可在这里按科目开始练习</div>'+
      '</div>'
    );
    syncSwipeMode();
  }

  async function loadQuestionSets(){
    try {
      var data = await PracticeAPI.questionSets();
      renderQB(data.question_sets || []);
      scheduleGeneratingPoll(data.question_sets || []);
    } catch(error) {
      clearTimeout(skeletonTimer);
      console.error(error);
      section.removeAttribute('aria-busy');
      section.innerHTML='<div class="error-state">加载失败：'+escapeHtml(error.message)+' <button type="button" class="btn btno retry-questionbank">重试</button></div>';
    }
  }

  var genPollTimer = null;
  // 有「生成中」占位集时每 4 秒刷新，完成后该卡自动变成可练习的真实题集
  function scheduleGeneratingPoll(sets){
    var generating = (sets||[]).some(function(set){ return set.status === 'generating'; });
    if(generating){
      if(!genPollTimer){
        genPollTimer = setTimeout(function(){
          genPollTimer = null;
          loadQuestionSets();
        }, 4000);
      }
    }else if(genPollTimer){
      clearTimeout(genPollTimer);
      genPollTimer = null;
    }
  }

  function closeAllSwipes(except){
    section.querySelectorAll('.qb-file-wrap.is-swiped, .qb-file-wrap.is-dragging').forEach(function(node){
      if(except && node === except) return;
      node.classList.remove('is-swiped', 'is-dragging');
      var file = node.querySelector('.qb-file');
      if(file) file.style.transform = '';
    });
  }

  function setCardOffset(card, offset, animate){
    if(!card) return;
    card.style.transition = animate ? '' : 'none';
    card.style.transform = offset ? 'translateX('+offset+'px)' : '';
    if(animate){
      requestAnimationFrame(function(){ card.style.transition = ''; });
    }
  }

  function finishSwipe(wrap, card, open){
    if(!wrap || !card) return;
    wrap.classList.remove('is-dragging');
    card.style.transition = '';
    card.style.transform = '';
    if(open){
      closeAllSwipes(wrap);
      wrap.classList.add('is-swiped');
    }else{
      wrap.classList.remove('is-swiped');
    }
  }

  function deleteQuestionSet(wrap, trigger){
    if(!wrap) return;
    var title = wrap.dataset.name || '该题库';
    if(!window.confirm('确定删除「'+title+'」？删除后不可恢复。')){
      finishSwipe(wrap, wrap.querySelector('.qb-file'), false);
      return;
    }
    if(trigger){
      trigger.disabled = true;
      trigger.classList.add('is-busy');
    }
    PracticeAPI.deleteQuestionSet(wrap.dataset.id).then(loadQuestionSets).catch(function(error){
      if(trigger){
        trigger.disabled = false;
        trigger.classList.remove('is-busy');
      }
      alert('删除失败：'+error.message);
    });
  }

  section.addEventListener('touchstart', function(event){
    if(!swipeEnabled) return;
    if(event.target.closest('.qb-delete-action') || event.target.closest('.qb-del-btn')) return;
    var card = event.target.closest('.qb-file');
    if(!card) return;
    var wrap = card.closest('.qb-file-wrap');
    if(!wrap || wrap.classList.contains('is-generating')) return;
    var touch = event.changedTouches[0];
    swipe.wrap = wrap;
    swipe.card = card;
    swipe.startX = touch.clientX;
    swipe.startY = touch.clientY;
    swipe.baseX = wrap.classList.contains('is-swiped') ? -DELETE_WIDTH : 0;
    swipe.dx = 0;
    swipe.axis = '';
    swipe.moved = false;
  }, {passive: true});

  section.addEventListener('touchmove', function(event){
    if(!swipeEnabled || !swipe.card || !swipe.wrap) return;
    var touch = event.changedTouches[0];
    var dx = touch.clientX - swipe.startX;
    var dy = touch.clientY - swipe.startY;
    if(!swipe.axis){
      if(Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
      swipe.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
      if(swipe.axis === 'x'){
        swipe.wrap.classList.add('is-dragging');
        document.body.classList.add('qb-swiping');
        closeAllSwipes(swipe.wrap);
      }
    }
    if(swipe.axis !== 'x') return;
    event.preventDefault();
    swipe.moved = true;
    var next = Math.max(-DELETE_WIDTH, Math.min(0, swipe.baseX + dx));
    swipe.dx = next;
    setCardOffset(swipe.card, next, false);
  }, {passive: false});

  section.addEventListener('touchend', function(event){
    if(!swipeEnabled || !swipe.card || !swipe.wrap) return;
    if(swipe.axis === 'x' && swipe.moved){
      event.preventDefault();
      var open = swipe.dx <= -DELETE_WIDTH * 0.45;
      finishSwipe(swipe.wrap, swipe.card, open);
      swipe.ignoreClick = true;
      setTimeout(function(){ swipe.ignoreClick = false; }, 280);
    }else if(swipe.wrap.classList.contains('is-dragging')){
      finishSwipe(swipe.wrap, swipe.card, swipe.wrap.classList.contains('is-swiped'));
    }
    document.body.classList.remove('qb-swiping');
    swipe.wrap = null;
    swipe.card = null;
    swipe.axis = '';
    swipe.moved = false;
  }, {passive: false});

  section.addEventListener('touchcancel', function(){
    if(swipe.card && swipe.wrap){
      finishSwipe(swipe.wrap, swipe.card, swipe.wrap.classList.contains('is-swiped'));
    }
    document.body.classList.remove('qb-swiping');
    swipe.wrap = null;
    swipe.card = null;
    swipe.axis = '';
    swipe.moved = false;
  }, {passive: true});

  section.addEventListener('click', function(event){
    if(swipe.ignoreClick){
      event.preventDefault();
      event.stopPropagation();
      swipe.ignoreClick = false;
      return;
    }
    if(event.target.closest('.retry-questionbank')){ loadQuestionSets(); return; }

    var inlineDelete = event.target.closest('.qb-del-btn');
    if(inlineDelete){
      event.preventDefault();
      event.stopPropagation();
      var inlineWrap = inlineDelete.closest('.qb-file-wrap');
      deleteQuestionSet(inlineWrap, inlineDelete);
      return;
    }

    var deleteButton = event.target.closest('.qb-delete-action');
    if(deleteButton){
      event.preventDefault();
      event.stopPropagation();
      var deleteWrap = deleteButton.closest('.qb-file-wrap');
      deleteQuestionSet(deleteWrap, deleteButton);
      return;
    }

    var openWrap = event.target.closest('.qb-file-wrap.is-swiped');
    if(openWrap && !event.target.closest('.qb-delete-action')){
      finishSwipe(openWrap, openWrap.querySelector('.qb-file'), false);
      return;
    }
    if(!event.target.closest('.qb-file-wrap') && section.querySelector('.qb-file-wrap.is-swiped')){
      closeAllSwipes();
    }

    var card = event.target.closest('.qb-file');
    if(card){
      var wrap = card.closest('.qb-file-wrap');
      if(wrap && wrap.classList.contains('is-generating')) return; // AI 生成中不可进入
      if(wrap && wrap.classList.contains('is-swiped')){
        finishSwipe(wrap, card, false);
        return;
      }
      if(wrap) window.location.href = 'quiz.html?set=' + encodeURIComponent(wrap.dataset.id) + '&from=questionbank';
    }
  });

  window.addEventListener('resize', function(){
    syncSwipeMode();
  });

  if(typeof PracticeUI !== 'undefined') PracticeUI.accordion(section);
  syncSwipeMode();

  if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
    PracticeUI.pullRefresh({
      onRefresh: function(){
        return Promise.resolve(loadQuestionSets());
      }
    });
  }
  loadQuestionSets();
})();
