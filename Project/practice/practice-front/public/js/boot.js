/* ================================================================
   boot.js — 全局启动引导（Settings 引导）
   导航注入已前移到 public/js/nav.js：那部分不依赖任何脚本，
   留在最后会让侧栏和底部导航在页面渲染完成后才"长"出来。
   所有页面在底部引入：<script src="../public/js/boot.js"></script>
   ================================================================ */
(function(){
  if(typeof Settings !== 'undefined'){
    (async function(){
      try { await Settings.init(); } catch(e) { console.warn(e); }
      document.dispatchEvent(new Event('settings-ready'));
    })();
  }
})();
