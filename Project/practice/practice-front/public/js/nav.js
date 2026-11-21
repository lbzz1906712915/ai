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
