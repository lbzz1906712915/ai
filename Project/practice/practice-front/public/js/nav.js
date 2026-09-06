/* ================================================================
   nav.js — 侧边栏与底部导航注入
   紧跟 <nav id="navSidebar"> 加载，不等页面脚本：导航是纯静态结构，
   晚注入会让每次切页都先看到空栏位、再"长出"菜单。
   图标一律内联，不依赖后面才注入的 load-icons 雪碧图。
   用法：<script src="../public/js/nav.js" data-page="dashboard"></script>
   ================================================================ */
(function(){
  var NAV_ITEMS = [
    {id:'dashboard', label:'仪表盘', icon:'M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z'},
    {id:'records',   label:'练习记录', icon:'M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-5 14H7v-2h7v2zm3-4H7v-2h10v2zm0-4H7V7h10v2z'},
    {id:'progress',  label:'学习进度', icon:'M16 6l2.29 2.29-4.88 4.88-4-4L2 16.59 3.41 18l6-6 4 4 6.3-6.29L22 12V6z'},
    {id:'materials', label:'资料',     icon:'M4 6H2v14c0 1.1.9 2 2 2h14v-2H4V6zm16-4H8c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm-1 9h-4v4h-2v-4H9V9h4V5h2v4h4v2z'},
    {id:'questionbank', label:'题库', icon:'M4 14h4v-4H4v4zm0 5h4v-4H4v4zM4 9h4V5H4v4zm5 5h12v-4H9v4zm0 5h12v-4H9v4zM9 5v4h12V5H9z'}
  ];
  /* 与 load-icons 的 #menu 同一形状，内联一份，避免依赖注入顺序。 */
  var MENU_SVG = '<svg class="hdr-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true">'
    + '<line x1="4" y1="6.5" x2="20" y2="6.5"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="17.5" x2="20" y2="17.5"/></svg>';

  var page = (document.currentScript && document.currentScript.dataset.page) || '';

  var nav = document.getElementById('navSidebar');
  if(!nav) return;

  var h = '<div class="ns-inner">';
  NAV_ITEMS.forEach(function(item){
    var act = item.id === page ? ' act' : '';
    h += '<a href="'+item.id+'.html" class="ns-a'+act+'"><span class="ns-ic"><svg viewBox="0 0 24 24"><path fill="currentColor" d="'+item.icon+'"/></svg></span><span>'+item.label+'</span></a>';
  });
  h += '</div>';
  h += '<button type="button" class="ns-collapse" id="nsCollapse" title="收起/展开侧边栏" aria-label="收起/展开菜单">'+MENU_SVG+'</button>';
  nav.innerHTML = h;

  /* ---- 导航侧栏折叠切换（按钮注入后绑定） ---- */
  var key = 'ns';
  var collapseBtn = document.getElementById('nsCollapse');
  if(collapseBtn){
    function setIcon(collapsed){
      collapseBtn.classList.toggle('rot', collapsed);
    }
    function toggle(){
      nav.classList.toggle('cl');
      var now = nav.classList.contains('cl');
      localStorage.setItem(key, now ? '1' : '0');
      setIcon(now);
    }
    var collapsed = localStorage.getItem(key) === '1';
    /* 答题页默认收起全局侧边栏，避免干扰答题区域。 */
    if(window.location.pathname.indexOf('quiz') !== -1) collapsed = true;
    if(collapsed) nav.classList.add('cl');
    setIcon(collapsed);
    if(collapseBtn) collapseBtn.addEventListener('click', toggle);
  }

  /* ---- 手机底部导航：窄屏不再依赖被压缩的左侧栏 ---- */
  var mobileNav = document.createElement('nav');
  mobileNav.className = 'mobile-nav';
  var mobileHtml = '';
  NAV_ITEMS.forEach(function(item){
    var active = item.id === page ? ' act' : '';
    mobileHtml += '<a href="'+item.id+'.html" class="mobile-nav-a'+active+'" aria-label="'+item.label+'" title="'+item.label+'"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="'+item.icon+'"/></svg></a>';
  });
  mobileNav.innerHTML = mobileHtml;
  document.body.appendChild(mobileNav);
})();
