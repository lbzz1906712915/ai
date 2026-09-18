/* 资料页全部状态封在一个闭包里：45 个顶层符号不再泄漏到 window，
   避免与 vendor（markmap/d3）或后续脚本撞名。 */
(function(){
'use strict';

var $matList = document.getElementById('matList');
var $matPane = document.getElementById('matPane');
var $matDetail = document.getElementById('matDetail');
var $matCount = document.getElementById('matCount');
var $matSearch = document.getElementById('matSearch');
var loadedCache = {};
var MATERIALS = [];
var TYPE = {normal:['tag-doc','资料'], mindmap:['tag-map','导图']};
var FILTER = 'all', KEYWORD = '', selId = '', $matBody = null;

// 转义只有一份实现，见 PracticeShell.esc
var escHtml = PracticeShell.esc;
function typeOf(material){ return TYPE[material.material_type] || TYPE.normal; }
function stampOf(iso){
  /* 统一 MM-DD HH:mm：与草稿一致，用 PracticeShell.mdhm，本地时区。 */
  var d = iso ? new Date(iso) : null;
  return d && !isNaN(d.getTime()) ? PracticeShell.mdhm(d) : '';
}
/* 行第二行 / 详情 meta 的点分片段：空值不占位，避免留下光秃秃的「·」。 */
function dotted(parts){
  var kept = parts.filter(function(p){ return p && String(p).trim() !== ''; });
  return kept.map(function(p){ return '<span>' + escHtml(p) + '</span>'; }).join('<span>·</span>');
}
// 复制降级实现只有一份，见 PracticeShell.copyText；失败时直接把链接显示出来。
function copyFallback(text){
  PracticeShell.copyText(text).then(function(ok){ PracticeShell.toast(ok ? '链接已复制' : text); });
}
$matList.className = 'pick-list';
$matList.setAttribute('aria-busy','true');
$matDetail.innerHTML = skeletonHtml('detail');

function countsOf(list){
  var c = {all:list.length, doc:0, map:0};
  list.forEach(function(m){
    var t = m.material_type;
    if(t === 'mindmap') c.map++;
    else c.doc++;
  });
  return c;
}
function filterKey(type){
  if(type === 'mindmap') return 'map';
  return 'doc';
}
function visibleMats(){
  var kw = KEYWORD.toLowerCase();
  return MATERIALS.filter(function(m){
    if(FILTER !== 'all' && filterKey(m.material_type) !== FILTER) return false;
    if(!kw) return true;
    return (String(m.title||'') + ' ' + String(m.remark||'') + ' ' + String(m.category||'')).toLowerCase().indexOf(kw) >= 0;
  });
}
function renderMatList(){
  var rows = visibleMats();
  var html = rows.map(function(m){
    var t = typeOf(m);
    return '<button type="button" class="pick' + (m.id === selId ? ' on' : '') + '" data-id="' + escHtml(m.id) + '">'
      + '<div class="l1"><span class="nm">' + escHtml(m.title) + '</span><span class="' + t[0] + '">' + t[1] + '</span></div>'
      + '<div class="l2">' + dotted([m.category || '其他', '修订 ' + (m.revision == null ? 1 : m.revision),
                                    stampOf(m.updated_at || m.created_at)]) + '</div>'
      + '</button>';
  }).join('');
  if(!MATERIALS.length) html = '<div class="empty">还没有资料</div>';
  else if(!rows.length) html = '<div class="empty mat-filter-empty">没有符合条件的资料'
    + ' <button type="button" class="btn sm" id="matClear">清除筛选</button></div>';
  $matList.innerHTML = html;
  $matList.removeAttribute('aria-busy');
  syncChrome();
}
function syncChrome(){
  var c = countsOf(MATERIALS);
  var shown = visibleMats().length;
  Array.prototype.forEach.call(document.querySelectorAll('.pane-hd .chip'), function(chip){
    chip.classList.toggle('on', (chip.dataset.filter || 'all') === FILTER);
    chip.setAttribute('aria-pressed', chip.classList.contains('on') ? 'true' : 'false');
  });
  $matCount.textContent = shown === c.all ? c.all + ' 份' : shown + ' / ' + c.all + ' 份';
  PracticeShell.head('资料', c.all + ' 份 · ' + c.map + ' 导图');
}
function showError(error){
  var material = MATERIALS.find(function(item){ return item.id === selId; });
  var hd = '<div class="dt-hd"><button type="button" class="md-back" data-back>← 返回</button><h3>'
    + escHtml(material ? (material.title || '未命名资料') : '未命名资料') + '</h3></div>';
  $matDetail.innerHTML = hd
    + '<div class="dt-body dt-err">正文读取失败：' + escHtml(error.message || error)
    + ' <button type="button" class="btn sm" id="matRetry">重试</button></div>';
  $matBody = null;
}
function openMaterial(id){
  var material = MATERIALS.find(function(item){ return item.id === id; });
  if(!material) return;
  selId = id;
  PracticeShell.pick($matList, id);
  if(loadedCache[id]){ showMaterial(loadedCache[id]); return; }
  enterMaterialDetail(material);
  $matDetail.innerHTML = '<div class="dt-hd"><button type="button" class="md-back" data-back>← 返回</button><h3>'
    + escHtml(material.title) + '</h3></div>' + skeletonHtml('detail');
  PracticeAPI.getMaterial(id).then(function(response){
    loadedCache[id] = response.material;
    if(selId === id) showMaterial(response.material);
  }).catch(function(error){
    if(selId === id) showError(error);
  });
}
function showMaterial(material){
  enterMaterialDetail(material);
  if(material.material_type === 'mindmap'){
    showMarkdownDetail(material);
  } else if(material.material_type === 'normal'){
    showNormalDetail(material);
  } else {
    showNormalDetail(material);   // 资料只有「资料 / 导图」两类，其余按纯文资料读
  }
}
function enterMaterialDetail(material){
  var t = typeOf(material);
  var acts = '<button type="button" class="btn sm" id="matLink">复制链接</button>';
  /* 删除只对思维导图开放：后端仅 DELETE /ai/mindmaps/{id} 一条真实路由。 */
  if(material.material_type === 'mindmap'){
    acts += '<button type="button" class="btn sm" id="matDel">删除</button>';
  }
  $matDetail.innerHTML = '<div class="dt-hd">'
    + '<button type="button" class="md-back" data-back>← 返回</button>'
    + '<h3>' + escHtml(material.title) + '</h3>'
    + '<div class="dt-acts">' + acts + '</div>'
    + '<div class="meta"><span class="' + t[0] + '">' + t[1] + '</span>'
      + dotted([material.category,
                '修订 ' + (material.revision == null ? 1 : material.revision),
                material.updated_at ? '更新 ' + stampOf(material.updated_at) : ''])
    + '</div></div><div class="dt-body" id="matBody"></div>';
  $matBody = document.getElementById('matBody');
}

function showNormalDetail(material){
  var data = material.content;
  try {
    if(typeof data === 'string') data = JSON.parse(data || '{}');
  } catch(error) {
    showError(new Error('普通资料 JSON 格式错误'));
    return;
  }
  if(matNeedsMath(data) && window.PracticeRender){
    var drawNormal = function(){ renderNormalDetail(data); };
    PracticeRender.ensureKatex().then(drawNormal).catch(drawNormal);
    return;
  }
  renderNormalDetail(data);
}

function renderNormalDetail(data){
  var html = '<div class="mat-sections">';
  (data.sections || []).forEach(function(section){
    html += '<section class="mat-sec"><div class="mat-sec-hd"><span class="mat-badge">' + escapeHtml(section.number) + '</span><div><div class="mat-sec-tt">' + matRichHtml(section.title) + '</div><div class="mat-sec-dc">' + matRichHtml(section.description) + '</div></div></div>';
    if(section.blocks){
      section.blocks.forEach(function(block){ html += renderNormalBlock(block); });
    } else {
      html += renderNormalFields(section);
    }
    html += '</section>';
  });
  html += '</div>';
  $matBody.className = 'dt-body dt-body--doc';
  $matBody.innerHTML = html;
  $matDetail.scrollTop = 0;
}

function renderNormalFields(section){
  var html = '';
  if(section.timeline) html += renderNormalBlock({type:'timeline',items:section.timeline});
  if(section.tips) section.tips.forEach(function(text){ html += renderNormalBlock({type:'callout',kind:'tip',title:'核心要点',text:text}); });
  if(section.formulas) section.formulas.forEach(function(text){ html += renderNormalBlock({type:'callout',kind:'formula',title:'高频考点',text:text}); });
  if(section.summary) html += renderNormalBlock({type:'summary',items:section.summary});
  if(section.tables) section.tables.forEach(function(table){ html += renderNormalBlock(Object.assign({type:'table'},table)); });
  return html;
}

function renderNormalBlock(block){
  if(block.type === 'table'){
    var html = '<table class="mat-tb"><thead><tr>';
    (block.columns || []).forEach(function(column){ html += '<th>' + matRichHtml(column) + '</th>'; });
    html += '</tr></thead><tbody>';
    (block.rows || []).forEach(function(row){ html += '<tr>'; row.forEach(function(cell){ html += '<td>' + matRichHtml(cell) + '</td>'; }); html += '</tr>'; });
    return '<div class="mat-tb-wrap" tabindex="0" aria-label="表格可左右滑动">' + html + '</tbody></table></div>';
  }
  if(block.type === 'callout'){
    return '<div class="' + (block.kind === 'tip' ? 'mat-tip' : 'mat-formula') + '"><b>' + escapeHtml(block.title) + '</b> ' + matRichHtml(block.text) + '</div>';
  }
  if(block.type === 'summary'){
    return '<div class="mat-summary">' + (block.items || []).map(function(item){ return '<div class="mat-summary-row"><span class="from">' + matRichHtml(item.from) + '</span><span class="arr">→</span><span class="to">' + matRichHtml(item.to) + '</span></div>'; }).join('') + '</div>';
  }
  if(block.type === 'timeline'){
    return '<div class="mat-timeline">' + (block.items || []).map(function(item){ return '<div class="mat-tl-item"><div class="mat-tl-time">' + escapeHtml(item.time) + '</div><div class="mat-tl-event">' + matRichHtml(item.event) + '</div>' + (item.points || []).map(function(point){ return '<div class="mat-tl-pt">' + matRichHtml(point) + '</div>'; }).join('') + '</div>'; }).join('') + '</div>';
  }
  return '<div class="mat-tip">' + matRichHtml(block.text || '') + '</div>';
}

var mindmapNodeMeta = {};
var MM_POINT_MAX_DEPTH = 3;

/* 公式渲染：内容驱动，与答题页同一套 PracticeRender。资料正文和导图节点都没有
   格式字段，也不该有——文本里真的出现 $...$ / $$...$$ 才按 LaTeX 渲染，否则保持纯文本。 */
var MAT_MATH_PATTERN = /\$\$[\s\S]+?\$\$|\$[^$\n]+?\$/;

function matRichHtml(text){
  var source = String(text == null ? '' : text);
  var render = window.PracticeRender;
  if(render && typeof render.renderContent === 'function') return render.renderContent(source, 'plain');
  return escapeHtml(source).replace(/\n/g, '<br>');
}

function matNeedsMath(data){
  try {
    return MAT_MATH_PATTERN.test(JSON.stringify(data || {}));
  } catch(error) {
    return false;
  }
}

function normalizeMetaList(value){
  if(!value) return [];
  if(Array.isArray(value)) return value.filter(function(item){ return item != null && String(item).trim() !== ''; }).map(function(item){ return String(item); });
  if(typeof value === 'string' && value.trim()) return [value.trim()];
  return [];
}

function normalizePointItem(raw, depth){
  if(depth > MM_POINT_MAX_DEPTH) return null;
  if(raw == null) return null;
  if(typeof raw === 'string'){
    var s = raw.trim();
    if(!s) return null;
    return { title: s, summary: '', detail: '', children: [] };
  }
  if(typeof raw !== 'object') return null;
  var title = String(raw.title != null ? raw.title : (raw.text != null ? raw.text : '')).trim();
  if(!title) return null;
  var children = [];
  if(depth < MM_POINT_MAX_DEPTH && Array.isArray(raw.children)){
    raw.children.forEach(function(child){
      var item = normalizePointItem(child, depth + 1);
      if(item) children.push(item);
    });
  }
  return {
    title: title,
    summary: String(raw.summary != null ? raw.summary : (raw.brief != null ? raw.brief : '')).trim(),
    detail: String(raw.detail != null ? raw.detail : (raw.explain != null ? raw.explain : (raw.body != null ? raw.body : ''))).trim(),
    children: children
  };
}

function normalizeNodeMeta(node){
  var text = (node && node.text) || '未命名节点';
  var overview = '';
  if(node){
    if(node.overview != null && String(node.overview).trim()) overview = String(node.overview).trim();
    else if(node.intro != null && String(node.intro).trim()) overview = String(node.intro).trim();
    else if(node.guide != null && String(node.guide).trim()) overview = String(node.guide).trim();
  }
  var points = [];
  var rawPoints = (node && node.points) || [];
  if(!Array.isArray(rawPoints)) rawPoints = [];
  rawPoints.forEach(function(raw){
    var item = normalizePointItem(raw, 1);
    if(item) points.push(item);
  });
  var legacyNotes = normalizeMetaList(node && (node.notes != null ? node.notes : node.note));
  if(!overview && legacyNotes.length){
    var allPlain = points.every(function(p){ return !p.detail && !p.summary && !(p.children && p.children.length); });
    if(allPlain) overview = legacyNotes.join('\n');
    else {
      legacyNotes.forEach(function(note){
        points.push({ title: note, summary: '', detail: '', children: [] });
      });
    }
  } else if(legacyNotes.length && !points.length){
    legacyNotes.forEach(function(note){
      points.push({ title: note, summary: '', detail: '', children: [] });
    });
  }
  var hasMeta = !!(overview || points.length);
  return { text: text, overview: overview, points: points, hasMeta: hasMeta };
}

function showMarkdownDetail(material){
  var data = material.content;
  try {
    if(typeof data === 'string') data = JSON.parse(data || '{}');
  } catch(error) {
    showError(new Error('思维导图 JSON 格式错误'));
    return;
  }
  $matBody.className = 'dt-body dt-body--fill';
  $matBody.innerHTML =
    '<div class="mm-stage" id="mmStage">' +
      '<div class="markmap" id="markmapView"></div>' +
      '<aside class="mm-drawer" id="mmDrawer" aria-hidden="true">' +
        '<div class="mm-drawer-hd">' +
          '<div class="mm-drawer-title" id="mmDrawerTitle"></div>' +
          '<button type="button" class="mm-drawer-close" id="mmDrawerClose" aria-label="关闭">×</button>' +
        '</div>' +
        '<div class="mm-drawer-body" id="mmDrawerBody"></div>' +
      '</aside>' +
    '</div>';
  var view = document.getElementById('markmapView');
  var drawer = document.getElementById('mmDrawer');
  function draw(){
    // 节点 HTML 必须在公式组件就位后再构建：提前渲染会把 $ 定界符吞掉、留下裸 LaTeX。
    renderMarkmap(view, mindmapToMarkmap(data), drawer);
    $matDetail.scrollTop = 0;
  }
  // 含公式时先等公式组件就位再渲染：markmap 按渲染后的尺寸测量节点，抢跑会错位。
  if(matNeedsMath(data) && window.PracticeRender){
    PracticeRender.ensureKatex().then(draw).catch(draw);
  } else {
    draw();
  }
}

function mindmapToMarkmap(data){
  mindmapNodeMeta = {};
  var nodes = {};
  (data.nodes || []).forEach(function(node){ nodes[node.id] = node; });
  var children = {};
  Object.keys(nodes).forEach(function(id){ children[id] = []; });
  Object.keys(nodes).forEach(function(id){
    var parent = nodes[id].parent_id;
    if(parent && children[parent]) children[parent].push(id);
  });
  var roots = data.roots || Object.keys(nodes).filter(function(id){ return !nodes[id].parent_id; });
  function convert(id){
    var node = nodes[id];
    var meta = normalizeNodeMeta(node);
    mindmapNodeMeta[id] = meta;
    var badges = meta.hasMeta
      ? '<span class="mm-badges" aria-hidden="true"><span class="mm-badge mm-badge-point" title="考点"></span></span>'
      : '';
    return {
      content: '<span class="mm-node' + (meta.hasMeta ? ' mm-node--meta' : '') + '" data-node-id="' + escapeHtml(String(id)) + '"><span class="mm-node-text">' + matRichHtml(meta.text) + '</span>' + badges + '</span>',
      children: (children[id] || []).map(convert)
    };
  }
  if(!roots.length) throw new Error('思维导图没有根节点');
  if(roots.length === 1) return convert(roots[0]);
  return {content:'<strong>思维导图</strong>',children:roots.map(convert)};
}

function mmPointExpandable(item){
  return !!(item && ((item.detail && item.detail.length) || (item.children && item.children.length)));
}

function mmRenderPointTree(items, depth){
  if(!items || !items.length){
    if(depth === 1) return '<div class="mm-tip-empty">暂无考点</div>';
    return '';
  }
  return items.map(function(item, index){
    var expandable = mmPointExpandable(item);
    var openClass = '';
    var chevron = expandable ? '<span class="mm-pt-chevron" aria-hidden="true"></span>' : '<span class="mm-pt-dot" aria-hidden="true"></span>';
    var summary = item.summary
      ? '<div class="mm-pt-summary">' + matRichHtml(item.summary) + '</div>'
      : '';
    var detail = item.detail
      ? '<div class="mm-pt-detail">' + matRichHtml(item.detail) + '</div>'
      : '';
    var kids = (item.children && item.children.length)
      ? '<div class="mm-pt-children">' + mmRenderPointTree(item.children, depth + 1) + '</div>'
      : '';
    var body = (detail || kids)
      ? '<div class="mm-pt-body">' + detail + kids + '</div>'
      : '';
    return (
      '<div class="mm-pt depth-' + depth + (expandable ? ' is-expandable' : '') + openClass + '" data-depth="' + depth + '">' +
        '<button type="button" class="mm-pt-row"' + (expandable ? '' : ' disabled') + ' data-pt-toggle="' + depth + '-' + index + '">' +
          chevron +
          '<span class="mm-pt-main">' +
            '<span class="mm-pt-title">' + matRichHtml(item.title) + '</span>' +
            summary +
          '</span>' +
        '</button>' +
        body +
      '</div>'
    );
  }).join('');
}

function mmDrawerHtml(meta){
  var parts = [];
  if(meta.overview){
    parts.push(
      '<section class="mm-sec mm-sec-overview">' +
        '<div class="mm-sec-hd">导读</div>' +
        '<div class="mm-overview">' + matRichHtml(meta.overview) + '</div>' +
      '</section>'
    );
  }
  if(meta.points && meta.points.length){
    parts.push(
      '<section class="mm-sec mm-sec-points">' +
        '<div class="mm-sec-hd">考点</div>' +
        '<div class="mm-pt-tree">' + mmRenderPointTree(meta.points, 1) + '</div>' +
      '</section>'
    );
  } else if(!meta.overview){
    parts.push('<div class="mm-tip-empty">暂无内容</div>');
  }
  return parts.join('');
}

function findMarkmapMetaNode(target){
  if(!target || !target.closest) return null;
  var hit = target.closest('rect.mm-hit');
  if(hit){
    var group = hit.closest('g.markmap-node');
    if(group) return group.querySelector('.mm-node--meta');
  }
  var nodeEl = target.closest('.mm-node--meta');
  if(nodeEl) return nodeEl;
  var groupEl = target.closest('g.markmap-node');
  if(groupEl) return groupEl.querySelector('.mm-node--meta');
  return null;
}

function enableMarkmapMetaHits(element){
  element.querySelectorAll('rect.mm-hit').forEach(function(node){ node.remove(); });
  element.querySelectorAll('foreignObject').forEach(function(fo){
    fo.classList.remove('mm-fo-active');
    fo.style.pointerEvents = 'none';
    fo.style.overflow = 'visible';
    var outer = fo.firstElementChild;
    if(outer){
      outer.style.pointerEvents = 'none';
      var inner = outer.firstElementChild;
      if(inner) inner.style.pointerEvents = 'none';
    }
  });
  element.querySelectorAll('.mm-node--meta').forEach(function(nodeEl){
    var fo = nodeEl.closest('foreignObject');
    var group = nodeEl.closest('g.markmap-node');
    if(!fo || !group) return;
    fo.classList.add('mm-fo-active');
    fo.style.pointerEvents = 'auto';
    nodeEl.style.pointerEvents = 'auto';
    var id = nodeEl.getAttribute('data-node-id');
    if(!id) return;
    var foX = parseFloat(fo.getAttribute('x'));
    var foY = parseFloat(fo.getAttribute('y'));
    if(isNaN(foX) || isNaN(foY)) return;
    var w = nodeEl.offsetWidth;
    var h = nodeEl.offsetHeight;
    if(!(w > 0) || !(h > 0)) return;
    var left = foX + (nodeEl.offsetLeft || 0);
    var top = foY + (nodeEl.offsetTop || 0);
    var padX = 6;
    var padY = 4;
    var rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    rect.setAttribute('class', 'mm-hit');
    rect.setAttribute('data-node-id', id);
    rect.setAttribute('fill', 'transparent');
    rect.setAttribute('pointer-events', 'all');
    rect.setAttribute('x', String(left - padX));
    rect.setAttribute('y', String(top - padY));
    rect.setAttribute('width', String(w + padX * 2));
    rect.setAttribute('height', String(h + padY * 2));
    group.appendChild(rect);
  });
}

function bindMarkmapDrawer(mapEl, drawer){
  var activeId = null;
  var $title = drawer.querySelector('#mmDrawerTitle');
  var $body = drawer.querySelector('#mmDrawerBody');
  var $close = drawer.querySelector('#mmDrawerClose');

  function setActiveNode(id){
    mapEl.querySelectorAll('.mm-node.is-active').forEach(function(node){ node.classList.remove('is-active'); });
    if(!id) return;
    var el = mapEl.querySelector('.mm-node--meta[data-node-id="' + id + '"]');
    if(el) el.classList.add('is-active');
  }

  function closeDrawer(){
    activeId = null;
    drawer.classList.remove('is-open');
    drawer.setAttribute('aria-hidden', 'true');
    setActiveNode(null);
  }

  function openDrawer(id, meta){
    activeId = id;
    $title.innerHTML = matRichHtml(meta.text || '');
    $body.innerHTML = mmDrawerHtml(meta);
    drawer.classList.add('is-open');
    drawer.setAttribute('aria-hidden', 'false');
    setActiveNode(id);
  }

  if($close){
    $close.addEventListener('click', function(e){
      e.stopPropagation();
      closeDrawer();
    });
  }

  $body.addEventListener('click', function(ev){
    var btn = ev.target.closest && ev.target.closest('.mm-pt-row');
    if(!btn || btn.disabled) return;
    ev.stopPropagation();
    var row = btn.closest('.mm-pt');
    if(!row || !row.classList.contains('is-expandable')) return;
    row.classList.toggle('is-open');
  });

  mapEl.addEventListener('click', function(ev){
    if(ev.target.closest && ev.target.closest('.mm-drawer')) return;
    if(ev.target.tagName === 'circle' || (ev.target.closest && ev.target.closest('circle'))) return;
    var nodeEl = findMarkmapMetaNode(ev.target);
    if(!nodeEl){
      closeDrawer();
      return;
    }
    var id = nodeEl.getAttribute('data-node-id');
    var meta = mindmapNodeMeta[id];
    if(!meta || !meta.hasMeta){
      closeDrawer();
      return;
    }
    ev.stopPropagation();
    if(activeId === id){
      closeDrawer();
      return;
    }
    openDrawer(id, meta);
  });
}

function renderMarkmap(element, root, drawer){
  if(!window.markmap || !window.markmap.Markmap){
    element.innerHTML = '<div style="padding:40px;text-align:center;color:var(--err)">Markmap 加载失败</div>';
    return;
  }
  try {
    element.innerHTML = '';
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    element.appendChild(svg);
    var map = window.markmap.Markmap.create(svg, {embedGlobalCSS:true,autoFit:true,fitRatio:0.95,spacingVertical:5,color:function(){ return getComputedStyle(element).getPropertyValue('--accent').trim() || '#3b82f6';},lineWidth:function(){ return 2; }});
    if(drawer) bindMarkmapDrawer(element, drawer);
    function afterRender(){
      requestAnimationFrame(function(){
        enableMarkmapMetaHits(element);
        setTimeout(function(){ enableMarkmapMetaHits(element); }, 220);
      });
    }
    svg.addEventListener('click', function(ev){
      if(ev.target && ev.target.tagName === 'circle'){
        setTimeout(function(){ enableMarkmapMetaHits(element); }, 280);
      }
    }, true);
    map.setData(root).then(function(){
      return map.fit();
    }).then(afterRender).catch(afterRender);
  } catch(error) {
    element.innerHTML = '<div style="padding:40px;text-align:center;color:var(--err)">' + escapeHtml(error.message || error) + '</div>';
  }
}

function loadMaterials(){
  return PracticeAPI.materials().then(function(response){
    MATERIALS = response.materials || [];
    if(selId && !MATERIALS.some(function(m){ return m.id === selId; })) selId = '';
    renderMatList();
    var want = new URLSearchParams(location.search).get('id');
    if(want && MATERIALS.some(function(m){ return m.id === want; })){
      openMaterial(want);
    } else if(selId){
      openMaterial(selId);
    } else if(MATERIALS.length && visibleMats().length && window.matchMedia('(min-width:861px)').matches){
      openMaterial(visibleMats()[0].id);
    } else {
      $matDetail.innerHTML = '<div class="empty">' + (MATERIALS.length ? '未选择资料' : '还没有资料') + '</div>';
    }
  }).catch(function(error){
    $matList.removeAttribute('aria-busy');
    $matList.innerHTML = '<div class="empty">读取失败：' + escHtml(error.message || error)
      + ' <button type="button" class="btn sm" data-retry>重试</button></div>';
    syncChrome();
  });
}

$matList.addEventListener('click', function(event){
  if(event.target.closest('[data-retry]')){ loadMaterials(); return; }
  if(event.target.closest('#matClear')){
    FILTER = 'all';
    KEYWORD = '';
    $matSearch.value = '';
    renderMatList();
    return;
  }
  var row = event.target.closest('.pick');
  if(row) openMaterial(row.dataset.id);
});
document.querySelector('.pane-hd').addEventListener('click', function(event){
  var chip = event.target.closest('.chip');
  if(!chip) return;
  FILTER = chip.dataset.filter || 'all';
  renderMatList();
});
$matSearch.addEventListener('input', function(){
  KEYWORD = this.value.trim();
  renderMatList();
});
$matDetail.addEventListener('click', function(event){
  if(event.target.closest('#matRetry')){
    if(selId){ delete loadedCache[selId]; openMaterial(selId); }
    return;
  }
  if(event.target.closest('#matDel')){
    var item = MATERIALS.find(function(m){ return m.id === selId; });
    if(!item) return;
    PracticeShell.confirm('删除导图', '「' + (item.title || '未命名资料') + '」将被删除，无法恢复。', {okText:'删除', danger:true})
      .then(function(yes){
        if(!yes) return;
        PracticeAPI.deleteMindmap(item.id, item.revision == null ? null : item.revision).then(function(){
          delete loadedCache[item.id];
          selId = '';
          PracticeShell.closeDetail();
          PracticeShell.toast('已删除');
          loadMaterials();
        }).catch(function(error){
          PracticeShell.toast('删除失败：' + (error.message || error));
        });
      });
    return;
  }
  var link = event.target.closest('#matLink');
  if(link){
    var url = location.origin + location.pathname + '?id=' + encodeURIComponent(selId);
    if(navigator.clipboard && navigator.clipboard.writeText){
      navigator.clipboard.writeText(url).then(function(){ PracticeShell.toast('链接已复制'); },
        function(){ copyFallback(url); });
    } else { copyFallback(url); }
    return;
  }
});
if(typeof PracticeUI !== 'undefined' && PracticeUI.pullRefresh){
  /* 到顶判定已收进 PracticeUI.pullRefresh（逐级查触点所在滚动容器），
     原先这里另写一份只认左栏 #matPane，右栏详情里下拉反而刷不了。 */
  PracticeUI.pullRefresh({
    onRefresh: function(){
      return Promise.resolve(loadMaterials());
    }
  });
}
loadMaterials();
})();
