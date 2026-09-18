/* ================================================================
   nav.js — 左侧栏 / 手机底部标签 / 工具浮层注入
   样式真相源：public/css/redesign.css（侧栏 .ns / 页头 .page-hd / 底栏 .mobile-nav / 工具浮层 .tool-sheet）。
   ai/.tmp/practice-redesign 下的平板/手机草稿只是历史原型，类名已改（.rail→.ns，.tabs→.mobile-nav），不再对照。
   要点：
   · 折叠开关放在左栏「最底部一行」（折叠菜单，图标+文字）；折叠态只留图标，文字不显示。
   · 竖屏与小窗（<1120px）默认 72px 窄栏，展开态 232px 在横竖屏都成立。
   · <600px 交给手机壳：底部 5 标签 + 页头右上角「工具」按钮（入口在页头，不悬浮），左栏整体隐藏。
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
  /* AI 出题用描边的双火花，不用实心五角星：实心星缩到 19px 就和记录、资料那几团黑块分不出来了，
     而一长一短两颗四角火花斜着排，才读得出"生成"。 */
  var STROKE = {
    generation:'M9.5 3.7l1.9 3.9 3.9 1.9-3.9 1.9-1.9 3.9-1.9-3.9L3.7 9.5l3.9-1.9z'
      + 'M17 13.2l1.1 2.3 2.3 1.1-2.3 1.1-1.1 2.3-1.1-2.3-2.3-1.1 2.3-1.1z'
  };
  var MAIN = [
    {id:'dashboard',    label:'仪表盘'},
    {id:'questionbank', label:'题库'},
    {id:'records',      label:'练习记录'},
    {id:'progress',     label:'学习进度'},
    {id:'materials',    label:'资料'}
  ];
  var FOOT = [{id:'generation', label:'AI 出题'}];
  function ico(id, cls){
    var d=STROKE[id]||ICON[id];
    var svg=STROKE[id]
      ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true"><path d="'+d+'"/></svg>'
      : '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="'+d+'"/></svg>';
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
    FOOT.forEach(function(it){
      h += '<a href="'+it.id+'.html" class="ns-a'+(it.id===page?' act':'')+'">'+ico(it.id)+'<span>'+it.label+'</span></a>';
    });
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

  /* ---------- 手机壳：底部标签 + 工具浮层 ---------- */
  if(isQuiz) return;
  var tabs = document.createElement('nav');
  tabs.className = 'mobile-nav';
  tabs.setAttribute('aria-label', '主导航');
  tabs.innerHTML = MAIN.map(function(it){
    return '<a href="'+it.id+'.html" class="mobile-nav-a'+(it.id===page?' act':'')+'">'
      + '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="'+ICON[it.id]+'"/></svg>'
      + '<b>'+it.label+'</b></a>';
  }).join('');
  document.body.appendChild(tabs);

  /* 「工具」只有学习进度一处入口：手机页头右上角一个按钮，其余页面不摆，
     悬浮那颗会压住列表最后一行右侧的数字，已经整个去掉。 */
  if(page !== 'progress') return;
  var mask = document.createElement('div');
  mask.className = 'sheet-mask';
  var sheet = document.createElement('div');
  sheet.className = 'tool-sheet';
  sheet.setAttribute('role', 'dialog');
  sheet.setAttribute('aria-label', '工具');
  /* 工具浮层只留 AI 出题：出题模型设置指向的是同一个页面，重复一行没有意义 */
  sheet.innerHTML = '<div class="sheet-hd"><h3>工具</h3></div>'
    + '<button class="srow" data-go="generation.html">'+ico('generation','sic')
    +   '<span class="stx"><span class="st">AI 出题</span></span><span class="arr">›</span></button>';
  var tool = document.createElement('button');
  tool.type = 'button';
  tool.className = 'btn sm hd-tool';
  tool.setAttribute('aria-label', '工具');
  tool.setAttribute('aria-expanded', 'false');
  tool.innerHTML = ico('generation','ti') + '<span>工具</span>';
  document.body.appendChild(mask);
  document.body.appendChild(sheet);

  /* 页头由 PracticeShell.head() 渲染，每次重绘都会换掉整段 innerHTML，
     所以挂载点暴露给它，重绘后原样补回来。 */
  function mountTool(){
    var hd = document.querySelector('.page-hd .hd-right');
    if(!hd || hd.firstElementChild === tool) return;
    hd.insertBefore(tool, hd.firstChild);
  }
  window.__navToolMount = mountTool;
  mountTool();

  function setSheet(on){
    document.body.classList.toggle('sheet-open', on);
    mask.style.display = on ? 'block' : '';
    tool.setAttribute('aria-expanded', String(on));
  }
  tool.addEventListener('click', function(){ setSheet(!document.body.classList.contains('sheet-open')); });
  mask.addEventListener('click', function(){ setSheet(false); });
  sheet.addEventListener('click', function(e){
    var row = e.target.closest('[data-go]');
    if(!row) return;
    setSheet(false);
    location.href = row.dataset.go;
  });

})();
