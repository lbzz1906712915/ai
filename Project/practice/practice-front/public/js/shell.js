/* ================================================================
   shell.js — 改版共享运行时（页头 / 提示 / 确认 / 长按菜单 / 左滑删除 / 主从详情）
   结构契约见 public/css/redesign.css 顶部注释与 practice-redesign-spec.md。
   依赖：utils.js 的 escapeHtml（可缺省）。
   ================================================================ */
var PracticeShell = (function(){
  function $(sel,root){return (root||document).querySelector(sel)}
  function $$(sel,root){return Array.prototype.slice.call((root||document).querySelectorAll(sel))}
  function esc(v){
    if(window.escapeHtml) return window.escapeHtml(v);
    return String(v==null?'':v).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]});
  }
  /* 图标：一律引用 load-icons.js 注入的精灵，页面不再手写 <svg> 片段，
     同一个动作全站同一张脸（打印、只看错题、答题回顾都从这里取）。 */
  function ico(name, cls){
    return '<svg class="'+(cls||'')+'" aria-hidden="true" focusable="false"><use href="#'+name+'"/></svg>';
  }
  /* 正确率取色规则：≥80% 正常，60%–80% 黄，<60% 红。入参是 0–100 的数（与 utils.js 的 safePct 同口径） */
  function tone(p){var a=Number(p)||0;return a>=80?'ok':a>=60?'warn':'bad'}
  /* 显示用百分比：0–1 的比例自动乘 100，最多一位小数 */
  function pct(v){var n=Number(v)||0;if(n<=1)n*=100;return (Math.round(n*10)/10)+'%'}
  function elapsed(sec){
    var s=Math.max(0,Math.round(Number(sec)||0));
    var m=Math.floor(s/60), r=s%60;
    return m? m+' 分 '+(r||'0')+' 秒' : r+' 秒';
  }
  function mdhm(ts){
    var d = ts instanceof Date ? ts : new Date(ts);
    function p(n){return (n<10?'0':'')+n}
    return p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());
  }

  /* ---------- 页头 ---------- */
  function head(title, sub, actions){
    var el = $('#pageHd');
    if(!el){
      el = document.createElement('header');
      el.id = 'pageHd'; el.className = 'page-hd';
      var mn = $('.mn') || document.body;
      mn.insertBefore(el, mn.firstChild);
    }
    el.innerHTML = '<h2>'+esc(title)+'</h2>'
      + (sub ? '<span class="hd-meta">'+esc(sub)+'</span>' : '')
      + '<div class="hd-right">'+(actions||'')+'</div>';
    // 手机壳的「工具」入口挂在页头右侧，重绘后请它自己回来
    if(window.__navToolMount) window.__navToolMount();
  }

  /* ---------- 轻提示（可带动作） ---------- */
  var _toast,_toastTimer;
  function toast(msg, opts){
    opts = opts || {};
    if(!_toast){
      _toast = document.createElement('div');
      _toast.className = 'toast';
      document.body.appendChild(_toast);
    }
    _toast.innerHTML = '<span>'+esc(msg)+'</span>';
    if(opts.actionLabel && typeof opts.onAction === 'function'){
      var b = document.createElement('button');
      b.textContent = opts.actionLabel;
      b.addEventListener('click', function(){ hide(); opts.onAction(); });
      _toast.appendChild(b);
    }
    _toast.classList.add('on');
    clearTimeout(_toastTimer);
    _toastTimer = setTimeout(hide, opts.ms || (opts.actionLabel ? 6000 : 2600));
    function hide(){ if(_toast) _toast.classList.remove('on'); }
    return hide;
  }

  /* ---------- 二次确认 ---------- */
  var _dlg;
  function confirmBox(title, text, opts){
    opts = opts || {};
    return new Promise(function(resolve){
      if(!_dlg){
        _dlg = document.createElement('div');
        _dlg.className = 'dlg';
        _dlg.innerHTML = '<div class="dlg-box"><h4></h4><p></p><div class="dlg-acts">'
          + '<button class="btn" data-x="0">取消</button><button class="btn" data-x="1">确认</button></div></div>';
        document.body.appendChild(_dlg);
      }
      var box = _dlg.querySelector('.dlg-box');
      box.querySelector('h4').textContent = title;
      box.querySelector('p').textContent = text || '';
      var ok = box.querySelector('[data-x="1"]');
      ok.textContent = opts.okText || '确认';
      ok.classList.toggle('danger', !!opts.danger);
      _dlg.classList.add('on');
      function done(v){
        _dlg.classList.remove('on');
        _dlg.removeEventListener('click', onAny);
        document.removeEventListener('keydown', onKey, true);
        resolve(v);
      }
      /* 取消/确认都走同一派发：只按 [data-x] 判定，避免漏绑某个按钮 */
      function onAny(e){
        if(e.target === _dlg){ done(false); return; }
        var btn = e.target.closest ? e.target.closest('[data-x]') : null;
        if(!btn || !_dlg.contains(btn)) return;
        e.stopPropagation();
        done(btn.getAttribute('data-x') === '1');
      }
      function onKey(e){
        if(e.key === 'Escape'){ e.preventDefault(); e.stopPropagation(); done(false); }
        else if(e.key === 'Enter'){ e.preventDefault(); done(true); }
      }
      _dlg.addEventListener('click', onAny);
      document.addEventListener('keydown', onKey, true);
    });
  }

  /* ---------- 详情弹窗：列表点一行看具体信息，内容可随轮询刷新 ---------- */
  var _info, _infoClose;
  function setInfo(title, html, foot){
    if(!_info) return;
    _info.querySelector('.info-hd h4').textContent = title || '';
    _info.querySelector('.info-bd').innerHTML = html || '';
    var f = _info.querySelector('.info-ft');
    f.innerHTML = foot || '';
    f.hidden = !foot;
  }
  function closeInfo(){
    if(!_info || !_info.classList.contains('on')) return;
    _info.classList.remove('on');
    document.removeEventListener('keydown', onInfoKey, true);
    document.body.classList.remove('dlg-open');
    var cb = _infoClose; _infoClose = null;
    if(cb) cb();
  }
  function onInfoKey(e){
    if(e.key === 'Escape'){ e.preventDefault(); e.stopPropagation(); closeInfo(); }
  }
  function infoBox(opts){
    opts = opts || {};
    if(!_info){
      _info = document.createElement('div');
      _info.className = 'dlg dlg-info';
      _info.innerHTML = '<div class="dlg-box info-box" role="dialog" aria-modal="true">'
        + '<div class="info-hd"><h4></h4><button type="button" class="info-x" aria-label="关闭">×</button></div>'
        + '<div class="info-bd"></div><div class="info-ft" hidden></div></div>';
      document.body.appendChild(_info);
      _info.addEventListener('click', function(e){
        if(e.target === _info || e.target.closest('.info-x')) closeInfo();
      });
    }
    _infoClose = opts.onClose || null;
    setInfo(opts.title, opts.html, opts.foot);
    _info.classList.add('on');
    document.body.classList.add('dlg-open');
    document.addEventListener('keydown', onInfoKey, true);
    _info.querySelector('.info-bd').scrollTop = 0;
    return { update: setInfo, close: closeInfo };
  }

  /* ---------- 长按 / ⋯ 菜单 ---------- */
  var _ctx;
  function menu(x, y, items){
    if(!_ctx){
      _ctx = document.createElement('div');
      _ctx.className = 'ctx';
      document.body.appendChild(_ctx);
      document.addEventListener('pointerdown', function(e){
        if(_ctx && !e.target.closest('.ctx')) _ctx.classList.remove('on');
      }, true);
    }
    _ctx.innerHTML = (items||[]).map(function(it,i){
      return '<button data-i="'+i+'"'+(it.danger?' class="danger"':'')+'>'+(it.icon||'')+esc(it.label)+'</button>';
    }).join('');
    _ctx.classList.add('on');
    var r = _ctx.getBoundingClientRect();
    _ctx.style.left = Math.max(8, Math.min(x, window.innerWidth - r.width - 8)) + 'px';
    _ctx.style.top = Math.max(8, Math.min(y, window.innerHeight - r.height - 8)) + 'px';
    _ctx.onclick = function(e){
      var b = e.target.closest('button[data-i]');
      if(!b) return;
      var it = items[+b.dataset.i];
      _ctx.classList.remove('on');
      if(it && it.onClick) it.onClick();
    };
  }

  /* ---------- 左滑删除：卡片始终盖住动作层，只有拖动才带出来 ----------
     用法：PracticeShell.swipe({actWidth:88, onDelete:function(wrap){...}, menu:function(wrap){return [...]}})
     全局委托一次，动态插入的 .swipe 无需重新绑定。 */
  var swipeCfg = {actWidth:88, onDelete:null, menu:null};
  var drag = null;
  function offset(el,px){el.style.transition='none';el.style.transform='translateX('+px+'px)'}
  function settle(el,px){el.style.transition='';el.style.transform='translateX('+px+'px)'}
  function isOpen(w){return w.classList.contains('open')}
  function closeAll(except){
    $$('.swipe.open').forEach(function(w){
      if(w === except) return;
      w.classList.remove('open');
      settle($('.swipe-card',w), 0);
    });
  }
  function actWidthOf(w){
    var a = $('.swipe-acts',w) || $('.act',w);
    return a ? Math.round(a.getBoundingClientRect().width) : swipeCfg.actWidth;
  }
  function initSwipe(){
    document.addEventListener('pointerdown', function(e){
      var w = e.target.closest('.swipe');
      if(!w || e.target.closest('.act')) return;
      if(e.pointerType === 'mouse' && e.button !== 0) return;
      var card = $('.swipe-card', w);
      if(!card) return;
      var aw = actWidthOf(w);
      drag = {wrap:w, card:card, id:e.pointerId, x0:e.clientX, y0:e.clientY,
              base:isOpen(w)?-aw:0, aw:aw, lock:'', moved:false};
      w.classList.remove('dragging');
      startLongPress(w, e);
    }, {passive:true});

    document.addEventListener('pointermove', function(e){
      if(!drag || e.pointerId !== drag.id) return;
      var dx = e.clientX - drag.x0, dy = e.clientY - drag.y0;
      moveLongPress(e);
      if(!drag.lock){
        if(Math.abs(dx) < 4 && Math.abs(dy) < 4) return;
        drag.lock = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
        if(drag.lock === 'x'){ drag.wrap.classList.add('dragging'); cancelLongPress(); }
      }
      if(drag.lock !== 'x') return;
      drag.moved = true;
      offset(drag.card, Math.max(-drag.aw, Math.min(0, drag.base + dx)));
      if(e.cancelable) e.preventDefault();
    }, {passive:false});

    function end(e){
      if(!drag || (e && e.pointerId !== drag.id)) return;
      var w = drag.wrap, c = drag.card;
      cancelLongPress();
      if(drag.lock === 'x' && drag.moved){
        var cur = parseFloat((c.style.transform.match(/-?[\d.]+/)||[0])[0]) || 0;
        var open = cur <= -drag.aw * .45;
        w.dataset.justDrag = '1';
        setTimeout(function(){ delete w.dataset.justDrag; }, 260);
        w.classList.toggle('open', open);
        settle(c, open ? -drag.aw : 0);
        if(open) closeAll(w);
      }
      w.classList.remove('dragging');
      drag = null;
    }
    document.addEventListener('pointerup', end, {passive:true});
    document.addEventListener('pointercancel', end, {passive:true});

    /* 动作层：只放删除 */
    document.addEventListener('click', function(e){
      var act = e.target.closest('.act');
      if(!act || !act.classList.contains('del')) return;
      var w = act.closest('.swipe');
      e.preventDefault(); e.stopPropagation();
      if(swipeCfg.onDelete) swipeCfg.onDelete(w, act);
    });

    /* 已展开时点卡片本身 = 收起；点其它地方 = 全部收起 */
    document.addEventListener('click', function(e){
      var w = e.target.closest('.swipe');
      if(!w){ closeAll(null); return; }
      if(w.dataset.justDrag) return;
      if(isOpen(w) && !e.target.closest('.act')){
        w.classList.remove('open'); settle($('.swipe-card',w), 0);
      }
    });
  }
  /* 长按 450ms：位移 >8px 或提前抬手即取消 */
  var lp = null, lx = 0, ly = 0;
  function startLongPress(w, e){
    cancelLongPress(); lx = e.clientX; ly = e.clientY;
    lp = {wrap:w, timer:setTimeout(function(){
      var t = lp && lp.wrap; lp = null;
      if(!t) return;
      t.dataset.justDrag = '1';
      setTimeout(function(){ delete t.dataset.justDrag; }, 300);
      var items = swipeCfg.menu ? swipeCfg.menu(t) : null;
      if(items && items.length) menu(lx, ly, items);
    }, 450)};
  }
  function moveLongPress(e){
    if(lp && Math.max(Math.abs(e.clientX-lx), Math.abs(e.clientY-ly)) > 8) cancelLongPress();
  }
  function cancelLongPress(){ if(lp){ clearTimeout(lp.timer); lp = null; } }

  /* ---------- 复制文本：WebView 里 clipboard API 可能不可用，降级到隐藏 textarea ----------
     只负责「怎么复制」，成功/失败的文案由调用方决定。 */
  function copyText(text){
    text = String(text == null ? '' : text);
    function legacy(){
      var ta = document.createElement('textarea');
      ta.value = text; ta.setAttribute('readonly','');
      ta.style.cssText = 'position:fixed;top:-2000px;left:0;opacity:0';
      document.body.appendChild(ta); ta.select();
      try{ ta.setSelectionRange(0, text.length); }catch(e){}
      var ok = false;
      try{ ok = document.execCommand('copy'); }catch(e){}
      document.body.removeChild(ta);
      return ok;
    }
    return new Promise(function(resolve){
      if(navigator.clipboard && navigator.clipboard.writeText){
        navigator.clipboard.writeText(text).then(function(){ resolve(true); }, function(){ resolve(legacy()); });
      } else {
        resolve(legacy());
      }
    });
  }

  /* ---------- 主从两栏：选中 + 窄屏推入 ---------- */
  var DETAIL_HISTORY_KEY = '__practiceDetailOverlay';
  function isStackedLayout(){ return !!(window.matchMedia && window.matchMedia('(max-width:860px)').matches); }
  function pick(root, id){
    $$('.pick', root).forEach(function(b){ b.classList.toggle('on', b.dataset.id === id); });
    var wasOpen = document.body.classList.contains('detail-open');
    document.body.classList.add('detail-open');
    /* 手机/平板竖屏的详情是盖在列表上的同页子页；压入一条仅用于关闭详情的历史记录，
       Android 系统返回、浏览器返回和页面内「返回」统一先退回列表，不离开当前 HTML 页面。 */
    if(isStackedLayout() && !wasOpen){
      var state = window.history.state && typeof window.history.state === 'object'
        ? Object.assign({}, window.history.state) : {};
      state[DETAIL_HISTORY_KEY] = true;
      window.history.pushState(state, '', window.location.href);
    }
  }
  function closeDetail(fromPopState){
    if(!document.body.classList.contains('detail-open')) return;
    var state = window.history.state;
    if(!fromPopState && isStackedLayout() && state && state[DETAIL_HISTORY_KEY]){
      document.body.classList.remove('detail-open');
      window.history.back();
      return;
    }
    document.body.classList.remove('detail-open');
  }
  function bindDetail(root){
    (root||document).addEventListener('click', function(e){
      if(e.target.closest('[data-back]')) closeDetail(false);
    });
  }
  window.addEventListener('popstate', function(e){
    if(document.body.classList.contains('detail-open')) closeDetail(true);
  });

  var swipeBound = false;
  function initOnce(){
    if(swipeBound) return;
    swipeBound = true;
    initSwipe();
    bindDetail(document);
  }
  document.addEventListener('DOMContentLoaded', initOnce);
  if(document.readyState !== 'loading') initOnce();

  /* ---------- 打印：先把版面切成纸样，再拉系统打印 ----------
     WebView 不一定吃 @media print，所以版面靠 body.print-doc 这个类驱动；
     原生桥（AndroidApp.printPage）只负责拉起打印，准备和还原仍然走这里。 */
  function printPage(title, prepare, cleanup){
    prepare = prepare || function(){};
    cleanup = cleanup || function(){};
    var root = document.documentElement;
    function on(){ root.classList.add('print-ready'); prepare(); }
    function off(){ root.classList.remove('print-ready'); cleanup(); }
    if(window.AndroidApp && typeof window.AndroidApp.printPage === 'function'){
      window.prepareNativePrintLayout = function(){ on(); void root.offsetHeight; };
      var mo = new MutationObserver(function(){
        if(!root.classList.contains('print-ready')){ mo.disconnect(); off(); }
      });
      mo.observe(root, {attributes:true, attributeFilter:['class']});
      window.AndroidApp.printPage(title || document.title || '打印');
      return;
    }
    on();
    var done = false;
    function finish(){ if(done) return; done = true; off(); }
    window.addEventListener('afterprint', finish, {once:true});
    setTimeout(finish, 60000);
    requestAnimationFrame(function(){ requestAnimationFrame(function(){
      setTimeout(function(){ try{ window.print(); }catch(e){ finish(); } }, 50);
    }); });
  }

  /* ---------- 纸面：全站唯一的一张「打印页」 ----------
     屏幕上那一层永远不上纸，任何打印路径（页内按钮、原生桥、系统菜单/快捷键）都只出这一张。
     html 由调用方给一个"现拼"函数：必须等公式库就绪后再拼，否则纸上印的是 $...$ 原文。 */
  var paperBusy = false;
  var paperPrevTheme = null;
  function sweepPaper(){
    var old = document.querySelectorAll('.print-paper');
    for(var i=0;i<old.length;i++){ if(old[i].parentNode) old[i].parentNode.removeChild(old[i]); }
  }
  function paperHtmlOf(build){
    var h = (typeof build === 'function') ? build() : String(build == null ? '' : build);
    return h || '';
  }
  /* 挂上唯一一张纸。已有纸时返回 false，绝不出现第二张。 */
  function paperMount(build){
    var root = document.documentElement;
    if(root.querySelector('.print-paper')) return false;
    var html = paperHtmlOf(build);
    if(!html) return false;
    paperPrevTheme = root.getAttribute('data-theme');
    root.classList.add('printing-paper');
    // 系统打印是黑白的，题卡样式吃主题变量，先切浅色。
    root.setAttribute('data-theme', 'light');
    var paper = document.createElement('div');
    paper.className = 'print-paper';
    paper.innerHTML = html;
    document.body.appendChild(paper);
    if(!window.katex && window.PracticeRender && PracticeRender.ensureKatex){
      // 公式库迟到（系统菜单直接打印时最常见）：到位后把这张纸现拼重建一次。
      PracticeRender.ensureKatex().then(function(){
        var p = document.querySelector('.print-paper');
        if(p) p.innerHTML = paperHtmlOf(build);
      }, function(){});
    }
    return true;
  }
  function paperUnmount(){
    var root = document.documentElement;
    sweepPaper();
    root.classList.remove('printing-paper');
    if(paperPrevTheme) root.setAttribute('data-theme', paperPrevTheme);
    else root.removeAttribute('data-theme');
    paperPrevTheme = null;
  }
  function printPaper(title, build){
    var html = paperHtmlOf(build);
    if(!html || paperBusy) return false;
    paperBusy = true;
    function go(){
      printPage(title, function(){ paperMount(build); }, function(){ paperBusy = false; paperUnmount(); });
    }
    // 公式要先渲染好，所以先等公式库到位再现拼纸面。
    if(window.PracticeRender && PracticeRender.ensureKatex) PracticeRender.ensureKatex().then(go, go);
    else go();
    return true;
  }

  return {
    head:head, toast:toast, confirm:confirmBox, menu:menu,
    printPaper:printPaper, paperMount:paperMount, paperUnmount:paperUnmount,
    infoBox:infoBox, closeInfo:closeInfo,
    swipe:function(cfg){ Object.keys(cfg||{}).forEach(function(k){ swipeCfg[k]=cfg[k]; }); },
    pick:pick, closeDetail:closeDetail,
    printPage:printPage,
    tone:tone, pct:pct, esc:esc, mdhm:mdhm, elapsed:elapsed, copyText:copyText, ico:ico
  };
})();
