var PracticeUI = (function(){
  /* 指示器收起时的位移，与 base.css 中 .ptr-indicator 默认 transform 保持一致 */
  var PTR_HIDDEN = -48;

  function ensurePullEl(){
    var el = document.getElementById('ptrIndicator');
    if(el) return el;
    el = document.createElement('div');
    el.id = 'ptrIndicator';
    el.className = 'ptr-indicator';
    el.setAttribute('aria-hidden', 'true');
    /* 三段文案叠在同一格、只用 opacity 切换：改 textContent 会让胶囊重新排版，下拉时每次换状态都掉一帧。 */
    el.innerHTML = '<div class="ptr-inner"><span class="ptr-spinner"></span><span class="ptr-labels">'
      + '<span class="ptr-label" data-ptr-state="pull">下拉刷新</span>'
      + '<span class="ptr-label" data-ptr-state="ready">松开刷新</span>'
      + '<span class="ptr-label" data-ptr-state="loading">刷新中…</span>'
      + '</span></div>';
    document.body.appendChild(el);
    return el;
  }

  /* 菜单首页下拉刷新：顶部下拉后重新请求接口 */
  function pullRefresh(options){
    options = options || {};
    var onRefresh = options.onRefresh;
    if(typeof onRefresh !== 'function') return null;
    var threshold = options.threshold || 64;
    var maxPull = options.maxPull || 96;
    var el = ensurePullEl();
    var labels = el.querySelectorAll('.ptr-label');
    var startY = 0;
    var startX = 0;
    var pulling = false;
    var armed = false;
    var busy = false;
    var pull = -1;
    var lastState = null;
    var holdTimer = null;
    var HOLD_MS = 250;
    /* 滚动位置由 passive scroll 监听缓存。touchmove 里直接读 scrollTop 会强制同步回流，
       和同一帧的样式写在一起就是掉帧主因。 */
    var cachedScrollY = 0;

    function syncScroll(){ cachedScrollY = window.pageYOffset || 0; }
    function onScroll(){ cachedScrollY = window.pageYOffset || 0; }

    function isScroller(n){
      var st = window.getComputedStyle ? window.getComputedStyle(n) : null;
      if(!st) return false;
      /* 必须真有余量：内容不足一屏的容器 scrollTop 恒为 0，不算滚动源。 */
      return (st.overflowY === 'auto' || st.overflowY === 'scroll') && n.scrollHeight - n.clientHeight > 2;
    }
    /* 到顶判定：窗口在顶，且触点所在的每一级滚动容器也在顶。
       改版后练习记录/学习进度/资料这些页面在 .list-pane 内部滚动、页面高度锁死一屏，
       window.pageYOffset 永远是 0；只量窗口的话，列表滚到一半往下拽也会当成到顶触发刷新。 */
    function atTop(target){
      if((window.pageYOffset || document.documentElement.scrollTop || 0) > 2) return false;
      var n = target;
      while(n && n.nodeType === 1 && n !== document.documentElement){
        if(n.scrollTop > 2 && isScroller(n)) return false;
        n = n.parentNode;
      }
      return true;
    }

    function canStart(target){
      if(busy) return false;
      if(target && target.closest){
        if(target.closest('input, textarea, select, [contenteditable="true"]')) return false;
        /* 弹窗、右键菜单、底部工具面板展开时不刷整页 */
        if(target.closest('.overlay.s, .img-lightbox, .dlg, .ctx, .tool-sheet, .sheet-mask')) return false;
      }
      if(!atTop(target)) return false;
      if(typeof options.canStart === 'function' && !options.canStart(target)) return false;
      return true;
    }

    function setPull(px, state){
      var next = Math.max(0, Math.min(maxPull, px));
      var st = state || 'pull';
      if(next === pull && st === lastState) return;
      var samePull = next === pull;
      var sameState = st === lastState;
      pull = next;
      lastState = st;
      el.classList.toggle('ptr-dragging', pulling && !busy);
      el.classList.toggle('ptr-show', pull > 4 || st === 'loading');
      /* 直接写 transform：CSS 自定义属性参与 calc() 时，浏览器无法把这层交给合成线程。 */
      if(!samePull) el.style.transform = 'translate3d(0,' + (pull + PTR_HIDDEN) + 'px,0)';
      if(sameState) return;
      el.classList.toggle('ptr-ready', st === 'ready');
      el.classList.toggle('ptr-loading', st === 'loading');
      for(var i = 0; i < labels.length; i++){
        labels[i].classList.toggle('on', labels[i].getAttribute('data-ptr-state') === st);
      }
    }

    function finish(){
      busy = false;
      pulling = false;
      armed = false;
      if(holdTimer){ clearTimeout(holdTimer); holdTimer = null; }
      el.classList.remove('ptr-dragging', 'ptr-ready', 'ptr-loading');
      setPull(0, 'pull');
      el.classList.remove('ptr-show');
    }

    /* 刷新完成后停留 250ms 再收起：接口常常几十毫秒就回来，立刻消失看着像闪一下。 */
    function settle(){
      if(holdTimer) return;
      holdTimer = setTimeout(function(){
        holdTimer = null;
        finish();
      }, HOLD_MS);
    }

    function runRefresh(){
      busy = true;
      if(holdTimer){ clearTimeout(holdTimer); holdTimer = null; }
      el.classList.remove('ptr-dragging');
      setPull(Math.min(threshold, 52), 'loading');
      var done = false;
      function end(){
        if(done) return;
        done = true;
        settle();
      }
      try{
        var ret = onRefresh();
        if(ret && typeof ret.then === 'function'){
          ret.then(end, end);
        } else {
          setTimeout(end, 400);
        }
      }catch(_e){
        end();
      }
    }

    function onStart(ev){
      if(busy) return;
      var t = ev.touches && ev.touches[0];
      if(!t) return;
      syncScroll();
      if(!canStart(ev.target)) return;
      startY = t.clientY;
      startX = t.clientX;
      pulling = true;
      armed = false;
      pull = 0;
    }

    function onMove(ev){
      if(!pulling || busy) return;
      var t = ev.touches && ev.touches[0];
      if(!t) return;
      var dy = t.clientY - startY;
      var dx = t.clientX - startX;
      if(!armed){
        if(Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > 8){
          pulling = false;
          return;
        }
        if(dy < 6) return;
        if(cachedScrollY > 2){ pulling = false; return; }
        armed = true;
      }
      if(dy <= 0){
        setPull(0, 'pull');
        return;
      }
      // 阻尼
      var damped = Math.min(maxPull, dy * 0.45);
      setPull(damped, damped >= threshold ? 'ready' : 'pull');
    }

    function onEnd(){
      if(!pulling) return;
      var should = armed && pull >= threshold && !busy;
      pulling = false;
      armed = false;
      if(should) runRefresh();
      else { el.classList.remove('ptr-dragging'); setPull(0, 'pull'); }
    }

    syncScroll();
    /* touchmove 全部 passive：非 passive 会让整页滚动退回主线程逐帧等 JS，
       橡皮筋由 base.css 的 overscroll-behavior-y:none 关掉，不再需要 preventDefault。 */
    document.addEventListener('touchstart', onStart, {passive:true, capture:false});
    document.addEventListener('touchmove', onMove, {passive:true, capture:false});
    document.addEventListener('touchend', onEnd, {passive:true, capture:false});
    document.addEventListener('touchcancel', onEnd, {passive:true, capture:false});
    window.addEventListener('scroll', onScroll, {passive:true, capture:false});

    return { refresh: runRefresh, destroy: function(){ finish(); } };
  }

  return {
    pullRefresh: pullRefresh
  };
})();
