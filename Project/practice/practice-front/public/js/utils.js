/* ================================================================
   public JS — practice 公共工具函数（所有页面共用）
   ================================================================ */

/* ---- DOM 快捷引用 ---- */
var $ = function(id){ return document.getElementById(id); };

function escapeHtml(value){
  return String(value == null ? '' : value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\"/g, '&quot;').replace(/'/g, '&#39;');
}

/* ---- 合格标准常量 ---- */
var PASS = 30, GOOD = 60, EXCELLENT = 100, MASTER = 150;

function pad(n){return n<10?'0'+n:''+n}

/* ---- 安全百分比（避免除零） ---- */
function safePct(a,b){return b?Math.round(a/b*100):0}

/* ---- 日期格式化 ---- */
function fmtDateShort(d){return d.getFullYear()+'-'+(d.getMonth()+1)+'-'+d.getDate()}
function fmtDateDash(d){return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())}
function fmtDateTime(d){return d.getFullYear()+'.'+pad(d.getMonth()+1)+'.'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes())}

/* 用于界面展示：保留“类别_时间戳”，仅隐藏 .js 等扩展名。 */
function displayFileName(name){
  return String(name || '').replace(/\.[a-z0-9]+$/i, '');
}

/* 练习记录左侧时间：仅显示月日与时分。 */
function fmtMonthDayTime(d){
  return pad(d.getMonth()+1)+'.'+pad(d.getDate())+' '+pad(d.getHours())+':'+pad(d.getMinutes());
}

/* ---- 正确率颜色 / 等级 ---- */
function gradePctColor(p){return p>=80?'var(--ok)':(p>=60?'var(--gold)':'var(--err)')}
function gradeLabel(p){return p>=80?'优秀':(p>=60?'良好':'待加强')}
function gradeClass(p){return p>=80?'excellent':(p>=60?'good':'poor')}
function gradeLevel(d){
  return d>=MASTER?'精通':(d>=EXCELLENT?'优秀':(d>=GOOD?'良好':(d>=PASS?'合格':(d?'不足':'未练'))));
}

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

/* ================================================================
   全局加载遮罩（慢路径；列表页优先骨架，避免快请求闪屏）
   ================================================================ */
var _loadingEl = null;
var _loadingShowTimer = null;
var _loadingHideTimer = null;
var _loadingShownAt = 0;
var _loadingVisible = false;
var _loadingPendingMsg = '';
var LOADING_DELAY_MS = 180;
var LOADING_MIN_MS = 320;
var LOADING_FADE_MS = 200;

function _ensureLoadingEl(){
  if(_loadingEl) return _loadingEl;
  _loadingEl = document.createElement('div');
  _loadingEl.className = 'global-loading';
  _loadingEl.innerHTML = '<div class="gl-spinner"></div><p class="gl-msg"></p>';
  _loadingEl.classList.add('is-hidden');
  document.body.appendChild(_loadingEl);
  return _loadingEl;
}

function _revealLoading(msg){
  var el = _ensureLoadingEl();
  var p = el.querySelector('.gl-msg');
  if(p) p.textContent = msg || '加载中..';
  el.classList.remove('is-hidden');
  el.offsetHeight;
  el.classList.add('s');
  _loadingVisible = true;
  _loadingShownAt = Date.now();
}

function showLoading(msg){
  _loadingPendingMsg = msg || '加载中..';
  if(_loadingHideTimer){
    clearTimeout(_loadingHideTimer);
    _loadingHideTimer = null;
  }
  if(_loadingVisible){
    var p = _ensureLoadingEl().querySelector('.gl-msg');
    if(p) p.textContent = _loadingPendingMsg;
    return;
  }
  if(_loadingShowTimer) return;
  _loadingShowTimer = setTimeout(function(){
    _loadingShowTimer = null;
    _revealLoading(_loadingPendingMsg);
  }, LOADING_DELAY_MS);
}

function hideLoading(){
  if(_loadingShowTimer){
    clearTimeout(_loadingShowTimer);
    _loadingShowTimer = null;
  }
  if(!_loadingVisible){
    if(_loadingEl){
      _loadingEl.classList.remove('s');
      _loadingEl.classList.add('is-hidden');
    }
    return;
  }
  var remain = Math.max(0, LOADING_MIN_MS - (Date.now() - _loadingShownAt));
  if(_loadingHideTimer) clearTimeout(_loadingHideTimer);
  _loadingHideTimer = setTimeout(function(){
    _loadingHideTimer = null;
    if(!_loadingEl) return;
    _loadingEl.classList.remove('s');
    _loadingVisible = false;
    setTimeout(function(){
      if(_loadingEl && !_loadingVisible) _loadingEl.classList.add('is-hidden');
    }, LOADING_FADE_MS);
  }, remain);
}

/* ---- 页面骨架（慢请求时才显示，避免快接口闪屏） ---- */
var SKELETON_DELAY_MS = 160;

/* 兼容旧页面调用：不再为骨架额外等待。 */
function waitSkeletonMin(){ return Promise.resolve(); }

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
  if(kind === 'progress'){
    return section(foldRows(2)+'<div class="sk-topic-grid">'+
      card(['sk-w-24 sk-sm','sk-w-80','sk-bar','sk-w-48 sk-sm'])+
      card(['sk-w-24 sk-sm','sk-w-72','sk-bar','sk-w-40 sk-sm'])+
      card(['sk-w-24 sk-sm','sk-w-76','sk-bar','sk-w-44 sk-sm'])+
      card(['sk-w-24 sk-sm','sk-w-64','sk-bar','sk-w-36 sk-sm'])+
      '</div>')+
      section(foldRows(1)+'<div class="sk-topic-grid">'+
      card(['sk-w-24 sk-sm','sk-w-70','sk-bar','sk-w-40 sk-sm'])+
      card(['sk-w-24 sk-sm','sk-w-66','sk-bar','sk-w-36 sk-sm'])+
      '</div>');
  }
  if(kind === 'dashboard'){
    return '<div class="sk-dash" aria-hidden="true">'+
      '<div class="sk-dash-stats">'+
      card(['sk-num','sk-w-40 sk-sm','sk-w-56 sk-xs'])+
      card(['sk-num','sk-w-40 sk-sm','sk-w-56 sk-xs'])+
      card(['sk-num','sk-w-40 sk-sm','sk-w-56 sk-xs'])+
      card(['sk-num','sk-w-40 sk-sm','sk-w-56 sk-xs'])+
      '</div>'+
      '<div class="sk-chart-card sk-chart-full">'+bone('sk-w-40 sk-sm')+bone('sk-chart')+'</div>'+
      '</div>';
  }
  if(kind === 'materials'){
    return '<div class="sk-mat-list" aria-hidden="true">'+
      card(['sk-w-48','sk-w-72 sk-sm','sk-w-32 sk-xs'])+
      card(['sk-w-56','sk-w-64 sk-sm','sk-w-28 sk-xs'])+
      card(['sk-w-40','sk-w-80 sk-sm','sk-w-36 sk-xs'])+
      card(['sk-w-52','sk-w-60 sk-sm','sk-w-32 sk-xs'])+
      '</div>';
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
    if(!el) return;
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

/* 导航侧栏折叠切换 — 已移至 boot.js（需在按钮注入后绑定） */
