/* ================================================================
   public JS — practice 公共工具函数（所有页面共用）
   ================================================================ */

/* ---- DOM 快捷引用 ---- */
var $ = function(id){ return document.getElementById(id); };

function escapeHtml(value){
  return String(value == null ? '' : value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\"/g, '&quot;').replace(/'/g, '&#39;');
}

function pad(n){return n<10?'0'+n:''+n}

/* ---- 安全百分比（避免除零） ---- */
function safePct(a,b){return b?Math.round(a/b*100):0}

/* ---- 日期格式化 ---- */
function fmtDateDash(d){return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())}
function fmtDateTime(d){return d.getFullYear()+'.'+pad(d.getMonth()+1)+'.'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes())}

/* 练习记录左侧时间：仅显示月日与时分。 */
function fmtMonthDayTime(d){
  return pad(d.getMonth()+1)+'.'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes());
}

/* ---- 正确率颜色 / 等级 ---- */
function gradeLabel(p){return p>=80?'优秀':(p>=60?'良好':'待加强')}

/* ---- 按日期聚合记录（正确数/总数/天数字典） ---- */
function buildDayMap(rows){
  var m={};
  rows.forEach(function(r){
    var d=new Date(r.ts), ds=fmtDateDash(d);
    if(!m[ds]) m[ds]={c:0,t:0};
    m[ds].c+=r.c; m[ds].t+=r.t;
  });
  return m;
}

/* ---- 页面骨架（慢请求时才显示，避免快接口闪屏） ---- */
var SKELETON_DELAY_MS = 160;

// 可达 kind 只有 list / quiz / detail（按实调用点）；页面专用分支一律不留：
// 对应骨架样式已随死代码删除，多一条分支就是多一条渲染无样式骨架的暗坑。
function skeletonHtml(kind){
  function bone(cls){ return '<div class="sk-bone '+(cls||'')+'"></div>'; }
  function card(lines){
    return '<div class="sk-card">'+lines.map(function(c){ return bone(c); }).join('')+'</div>';
  }
  function foldRows(n){
    var html = '';
    for(var i=0;i<n;i++){
      html += '<div class="sk-fold">'+bone('sk-w-40')+bone('sk-w-24 sk-sm')+bone('sk-w-16 sk-sm')+'</div>';
    }
    return html;
  }
  function section(body){
    return '<section class="section-block sk-block" aria-hidden="true">'+
      '<div class="section-block-hd"><div class="section-block-title">'+bone('sk-w-28 sk-title')+'</div>'+
      bone('sk-w-32 sk-meta')+'</div>'+
      '<div class="section-block-body">'+body+'</div></section>';
  }
  if(kind === 'list'){
    return section(foldRows(3)+'<div class="sk-grid">'+card(['sk-w-72','sk-w-40 sk-sm'])+card(['sk-w-64','sk-w-36 sk-sm'])+card(['sk-w-80','sk-w-44 sk-sm'])+card(['sk-w-56','sk-w-32 sk-sm'])+'</div>')+
      section(foldRows(2)+'<div class="sk-grid">'+card(['sk-w-68','sk-w-40 sk-sm'])+card(['sk-w-60','sk-w-36 sk-sm'])+'</div>');
  }
  if(kind === 'detail'){
    // 主从详情面板：四行「一条信息 + 一条说明」的占位。
    var row = '<div class="sk-row">'+bone()+bone()+'</div>';
    return '<div class="dt-skel" aria-hidden="true">'+row+row+row+row+'</div>';
  }
  if(kind === 'quiz'){
    return '<div class="sk-quiz" aria-hidden="true">'+
      bone('sk-w-24 sk-sm')+bone('sk-w-90')+bone('sk-w-80')+bone('sk-w-70')+
      '<div class="sk-opts">'+bone('sk-opt')+bone('sk-opt')+bone('sk-opt')+bone('sk-opt')+'</div></div>';
  }
  return '<div class="sk-block" aria-hidden="true">'+bone('sk-w-48')+bone('sk-w-72 sk-sm')+'</div>';
}

/*
   页面骨架加载样板：仅在请求超过短延迟后显示，快接口直接渲染真实内容。
   ready() 会取消尚未触发的骨架，不再人为延长加载时间。
*/
function setUpSkeleton(el, kind){
  var shown = false;
  var timer = setTimeout(function(){
    // 请求已经回来、内容已经画上时，迟到的骨架必须闭嘴。
    if(!el || el.children.length) return;
    shown = true;
    el.innerHTML = skeletonHtml(kind || 'list');
  }, SKELETON_DELAY_MS);
  return {
    ready: function(){
      clearTimeout(timer);
      return Promise.resolve(shown);
    }
  };
}

/* ================================================================
   答题结算模式（用户设置，走后端接口持久化，不放浏览器本地存储）
   - immediate：翻过一道题就当场判分并落库
   - deferred：老口径，交卷时统一结算
   ================================================================ */
window.PracticeSettings = {
  settleMode: 'deferred',
  load: function(){
    if(!window.PracticeAPI || typeof PracticeAPI.settings !== 'function'){
      return Promise.resolve({settle_mode: this.settleMode});
    }
    return PracticeAPI.settings().then(function(data){
      var s = (data && data.settings) || {};
      PracticeSettings.settleMode = s.settle_mode === 'immediate' ? 'immediate' : 'deferred';
      return {settle_mode: PracticeSettings.settleMode};
    }).catch(function(error){
      console.warn('读取答题设置失败', error);
      return {settle_mode: PracticeSettings.settleMode};
    });
  },
  setSettleMode: function(mode){
    var value = mode === 'immediate' ? 'immediate' : 'deferred';
    if(!window.PracticeAPI || typeof PracticeAPI.saveSettings !== 'function'){
      return Promise.resolve({settle_mode: value});
    }
    return PracticeAPI.saveSettings({settle_mode: value}).then(function(data){
      PracticeSettings.settleMode = value;
      return {settle_mode: value};
    });
  },
  label: function(mode){
    return (mode || this.settleMode) === 'immediate' ? '即时结算' : '交卷结算';
  }
};

/* ================================================================
   主题（固定纯黑）
   ================================================================ */
function applyTheme(t){
  document.documentElement.setAttribute('data-theme', t || 'dark');
  localStorage.setItem('quizTheme', t || 'dark');
  if(window.AndroidApp && window.AndroidApp.setStatusBarTheme){
    try{ window.AndroidApp.setStatusBarTheme(t || 'dark'); }catch(e){}
  }
}
(function(){
  applyTheme('dark');
})();

/* 导航侧栏折叠切换在 nav.js：那里才拿得到注入后的菜单按钮 */
