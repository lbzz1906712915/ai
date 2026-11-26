/* ================================================================
   nav.js — 左侧栏 / 手机底部标签
   样式真相源：public/css/redesign.css（侧栏 .ns / 页头 .page-hd / 底栏 .mobile-nav）。
   ai/.tmp/practice-redesign 下的平板/手机草稿只是历史原型，类名已改（.rail→.ns，.tabs→.mobile-nav），不再对照。
   要点：
   · 折叠开关放在左栏「最底部一行」（折叠菜单，图标+文字）；折叠态只留图标，文字不显示。
   · 竖屏与小窗（<1120px）默认 72px 窄栏，展开态 232px 在横竖屏都成立。
   · <600px 交给手机壳：底部 5 标签，左栏整体隐藏。
   · 图标全部内联，不依赖后面的 load-icons 雪碧图。
   用法：<script src="../public/js/nav.js" data-page="dashboard"></script>
   ================================================================ */
(function(){
  var ICON = {
    dashboard:'M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z',
    questionbank:'M4 14h4v-4H4v4zm0 5h4v-4H4v4zM4 9h4V5H4v4zm5 5h12v-4H9v4zm0 5h12v-4H9v4zM9 5v4h12V5H9z',
    records:'M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-5 14H7v-2h7v2zm3-4H7v-2h10v2zm0-4H7V7h10v2z',
    progress:'M16 6l2.29 2.29-4.88 4.88-4-4L2 16.59 3.41 18l6-6 4 4 6.3-6.29L22 12V6z',
    materials:'M4 6H2v14c0 1.1.9 2 2 2h14v-2H4V6zm16-4H8c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-1 9h-4v4h-2v-4H9V9h4V5h2v4h4v2z'
  };
  var MAIN = [
    {id:'dashboard',    label:'仪表盘'},
    {id:'questionbank', label:'题库'},
    {id:'records',      label:'练习记录'},
    {id:'progress',     label:'学习进度'},
    {id:'materials',    label:'资料'}
  ];
  function ico(id, cls){
    var svg = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="'+ICON[id]+'"/></svg>';
    return '<span class="'+(cls||'ns-ic')+'">'+svg+'</span>';
  }
  /* 草稿折叠图标：chevron + 左竖线（stroke 1.8 / round），折叠后旋转 180° */
  var CL_SVG = '<svg class="hdr-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">'
    + '<path d="M14 7l-5 5 5 5"/><path d="M3 5v14"/></svg>';

  var page = (document.currentScript && document.currentScript.dataset.page) || '';
  var isQuiz = page === 'quiz';
  var nav = document.getElementById('navSidebar');

  /* ---------- 左侧栏 ---------- */
  if(nav && !isQuiz){
    // 侧栏不放品牌位：左上角只留菜单本身
    var h = '<div class="ns-inner">';
    MAIN.forEach(function(it){
      h += '<a href="'+it.id+'.html" class="ns-a'+(it.id===page?' act':'')+'"'+(it.id===page?' aria-current="page"':'')+'>'
        + ico(it.id) + '<span>'+it.label+'</span></a>';
    });
    h += '</div><div class="ns-foot">';
    h += '<button type="button" class="ns-collapse" id="nsCollapse" aria-expanded="true" aria-label="展开或折叠菜单">'
      + CL_SVG + '<span>折叠菜单</span></button></div>';
    nav.innerHTML = h;

    var KEY = 'ns';
    var btn = document.getElementById('nsCollapse');
    /* <1120px 默认窄栏；用户手动切换过就以 localStorage 为准 */
    var stored = localStorage.getItem(KEY);
    var collapsed = stored === null ? window.innerWidth < 1120 : stored === '1';
    function apply(){
      nav.classList.toggle('cl', collapsed);
      nav.classList.toggle('op', !collapsed);   // 展开态用 op：ex 是答题页解析面板的类名，撞上去会被套上金色左边框
      if(btn) btn.setAttribute('aria-expanded', String(!collapsed));
    }
    apply();
    if(btn) btn.addEventListener('click', function(){
      collapsed = !collapsed;
      localStorage.setItem(KEY, collapsed ? '1' : '0');
      apply();
    });
    if(stored === null){
      window.addEventListener('resize', function(){
        collapsed = window.innerWidth < 1120; apply();
      }, {passive:true});
    }

    /* ---------- 侧栏滑动开合（与 App 同一口径，2026-11-26 用户定） ----------
       往右划展开左栏、往左划收起；只有一边栏，反方向就是收。
       判据与组件库 FathomSwipe 同档：起判 20px、走过 64px 或甩速 600px/s 触发。
       全部 passive：只观察、不拦，纵向滚动与卡片左滑删除都不受影响。
       真要开合的那一下，顺带把这一下末尾的 click 掐掉，免得滑完又跳了一页。
       <600px 左栏本来就不显示（走底部标签），不接这个手势。 */
    var swipe = null;
    var awn = 0;
    function sideways(){ return window.innerWidth >= 600; }
    /* 手指落点上游有没有可横滚的块（宽表、公式、筛选条）：那种横划是滚它自己，不是划侧栏 */
    function scrollableUp(el){
      while(el && el !== document.body && el !== document.documentElement){
        var ox = getComputedStyle(el).overflowX;
        if((ox === 'auto' || ox === 'scroll') && el.scrollWidth > el.clientWidth + 2) return true;
        el = el.parentElement;
      }
      return false;
    }
    document.addEventListener('pointerdown', function(e){
      swipe = null;
      if(e.pointerType === 'mouse' && e.button !== 0) return;
      if(!sideways() || e.target.closest('.swipe,.ctx,input,textarea,select,[data-no-sw]')) return;
      if(scrollableUp(e.target)) return;
      swipe = {id:e.pointerId, x:e.clientX, y:e.clientY, t:Date.now(), claimed:false, dead:false};
    }, {passive:true});
    document.addEventListener('pointermove', function(e){
      if(!swipe || swipe.dead || e.pointerId !== swipe.id) return;
      var dx = e.clientX - swipe.x, dy = e.clientY - swipe.y;
      if(!swipe.claimed){
        if(Math.abs(dx) < 20) return;
        // 纵向为主说明是在滚页面，不是划侧栏
        if(Math.abs(dx) <= Math.abs(dy) * 1.5){ swipe.dead = true; return; }
        swipe.claimed = true;
      }
      swipe.dx = dx;
      swipe.vx = dx * 1000 / Math.max(1, Date.now() - swipe.t);   // px/s，与组件库 600dp/s 同档
    }, {passive:true});
    function endSwipe(e){
      if(!swipe || e.pointerId !== swipe.id) return;
      var s = swipe; swipe = null;
      if(!s.claimed || s.dx == null) return;
      // 划过了就算：距离不够、甩得够快也算；两者都不够就当普通点击
      var fired = Math.abs(s.dx) >= 64 || Math.abs(s.vx || 0) >= 600;
      if(!fired) return;
      awn = Date.now();
      var want = s.dx > 0 ? false : true;   // 右划＝展开，左划＝收起
      if(want === collapsed){
        collapsed = want;
        localStorage.setItem(KEY, collapsed ? '1' : '0');
        apply();
      }
    }
    document.addEventListener('pointerup', endSwipe, {passive:true});
    document.addEventListener('pointercancel', endSwipe, {passive:true});
    /* 刚开合过就吃掉紧随其后的那次 click（手指从链接上滑开不该顺带跳页） */
    document.addEventListener('click', function(e){
      if(Date.now() - awn < 400){ e.preventDefault(); e.stopPropagation(); }
    }, true);
  }

  /* ---------- 手机壳：底部标签 ---------- */
  if(isQuiz) return;
  var tabs = document.createElement('nav');
  tabs.className = 'mobile-nav';
  tabs.setAttribute('aria-label', '主导航');
  tabs.innerHTML = MAIN.map(function(it){
    return '<a href="'+it.id+'.html" class="mobile-nav-a'+(it.id===page?' act':'')+'">'
      + '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="'+ICON[it.id]+'"/></svg>'
      + '<b class="mobile-nav-label">'+it.label+'</b></a>';
  }).join('');
  document.body.appendChild(tabs);
})();
