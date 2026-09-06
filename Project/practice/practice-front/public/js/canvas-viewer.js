/* ================================================================
   canvas-viewer.js — 思维导图渲染引擎（可编辑版）
   
   特性：
   - Reingold-Tilford 自动布局
   - 缩放/平移/点击选中
   - Enter 添加子节点 / Delete 删除节点
   - 双击模块编辑内容
   - 弹窗显示标题+备注，双击弹窗编辑备注
   - 编辑均为内存交互（当前资料保存 API 不支持按路径写文件）
   ================================================================ */
var CanvasViewer = (function(){

  var COLORS = {
    '1': { k:'1' }, '2': { k:'2' }, '3': { k:'3' },
    '4': { k:'4' }, '5': { k:'5' }, '6': { k:'6' }
  };

  // 备注颜色：白→红，8梯度
  function noteBadgeColor(count){
    if(!count || count < 1) return 'transparent';
    var s = Math.min(count, 8);
    var r = Math.round(255 - (255-230) * s / 8);
    var g = Math.round(255 - (255-50) * s / 8);
    var b = Math.round(255 - (255-50) * s / 8);
    var a = 0.35 + 0.55 * s / 8;
    return 'rgba('+r+','+g+','+b+','+a.toFixed(2)+')';
  }
  // 考点颜色：白→蓝，8梯度
  function pointBadgeColor(count){
    if(!count || count < 1) return 'transparent';
    var s = Math.min(count, 8);
    var r = Math.round(255 - (255-59) * s / 8);
    var g = Math.round(255 - (255-130) * s / 8);
    var b = Math.round(255 - (255-246) * s / 8);
    var a = 0.35 + 0.55 * s / 8;
    return 'rgba('+r+','+g+','+b+','+a.toFixed(2)+')';
  }
  // 左边框颜色：10级梯度（蓝→青→绿→黄→橙→红）
  var BORDER_GRADIENT = [
    '#5470c6', '#4f9dc4', '#4fc3a1', '#5fd17a', '#a8d955',
    '#e8c840', '#f0a028', '#ec7020', '#d8402c', '#b81f1f'
  ];
  function borderColor(count){
    if(!count || count < 1) return BORDER_GRADIENT[0];
    return BORDER_GRADIENT[Math.min(count - 1, 9)];
  }

  var LAYOUT = {
    hSpacing: 380, vGap: 30, rootGap: 50,
    padTop: 40, padLeft: 80, minNodeHeight: 50
  };

  /* ---- 自动布局 ---- */
  function autoLayout(nodes, edges){
    var H=LAYOUT.hSpacing, V=LAYOUT.vGap, PT=LAYOUT.padTop, PL=LAYOUT.padLeft;
    var children={}, parent={}, nodeMap={};
    nodes.forEach(function(n){ nodeMap[n.id]=n; children[n.id]=[]; parent[n.id]=null; });
    edges.forEach(function(e){ if(children[e.fromNode]){ children[e.fromNode].push(e.toNode); parent[e.toNode]=e.fromNode; } });
    var roots=[];
    nodes.forEach(function(n){ if(!parent[n.id]) roots.push(n.id); });
    if(roots.length===0) return;
    var depth={};
    (function bfs(q){ while(q.length){ var id=q.shift(); (children[id]||[]).forEach(function(c){ depth[c]=(depth[id]||0)+1; q.push(c); }); } })(roots.slice());
    roots.forEach(function(r){ depth[r]=0; });
    var subH={};
    function calcSH(nid){
      var ch=children[nid]||[];
      if(ch.length===0){ subH[nid]=Math.max(nodeMap[nid].height||80, LAYOUT.minNodeHeight); return; }
      ch.forEach(calcSH);
      var total=0; ch.forEach(function(c,i){ total+=subH[c]; if(i<ch.length-1) total+=V; });
      subH[nid]=Math.max(total, nodeMap[nid].height||80);
    }
    roots.forEach(calcSH);
    roots.sort(function(a,b){ return subH[b]-subH[a]; });
    var posY={};
    function assignY(nid, yStart){
      var ch=children[nid]||[], n=nodeMap[nid];
      if(ch.length===0){ posY[nid]=yStart; }
      else {
        posY[nid]=yStart+subH[nid]/2-(n.height||80)/2;
        var curY=yStart;
        ch.forEach(function(c){ assignY(c, curY); curY+=subH[c]+V; });
      }
    }
    var curY=PT;
    roots.forEach(function(r){ assignY(r, curY); curY+=subH[r]+LAYOUT.rootGap*3; });
    nodes.forEach(function(n){ n.x=PL+(depth[n.id]||0)*H; n.y=Math.round(posY[n.id]||PT); });
  }

  function md2plain(t){
    return t.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
      .replace(/^### (.+)$/gm,'<span class="cv-h3">$1</span>')
      .replace(/^## (.+)$/gm,'<span class="cv-h2">$1</span>')
      .replace(/^# (.+)$/gm,'<span class="cv-h1">$1</span>')
      .replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>')
      .replace(/\n/g,'<br>');
  }

  // 公式与 markdown 共存：先把 $...$ / $$...$$ 段摘出来交给 KaTeX（与答题页同一渲染器），
  // 其余文本走原来的轻量 markdown，最后把公式塞回原位。
  var MATH_SEG = /\$\$[\s\S]+?\$\$|\$[^$\n]+?\$/g;
  function md2html(t){
    if(!t) return '';
    var R = window.PracticeRender;
    if(!R || !R.containsMath || !R.containsMath(t)) return md2plain(String(t));
    var stash = [];
    var stripped = String(t).replace(MATH_SEG, function(seg){
      stash.push(R.renderContent(seg, 'plain'));
      return '\u0001' + (stash.length - 1) + '\u0001';
    });
    return md2plain(stripped).replace(/\u0001(\d+)\u0001/g, function(m, i){ return stash[+i]; });
  }

  function edgePoint(node, side){
    var cx=node.x+node.width/2, cy=node.y+node.height/2;
    switch(side){
      case 'left': return {x:node.x, y:cy};
      case 'right': return {x:node.x+node.width, y:cy};
      default: return {x:cx, y:cy};
    }
  }

  function calcBounds(nodes){
    var minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
    nodes.forEach(function(n){
      if(n.x<minX)minX=n.x; if(n.y<minY)minY=n.y;
      if(n.x+n.width>maxX)maxX=n.x+n.width;
      if(n.y+n.height>maxY)maxY=n.y+n.height;
    });
    return {minX:minX,minY:minY,maxX:maxX,maxY:maxY,w:maxX-minX,h:maxY-minY};
  }

  /* ---- 生成唯一 ID ---- */
  var idCounter = 0;
  function genId(){ idCounter++; return 'n'+Date.now().toString(36)+idCounter; }

  /* ================================================================
     主渲染函数
     container: DOM 容器
     data: { nodes, edges }
     ================================================================ */
  function render(container, data){
    container.style.position='relative';
    container.style.overflow='hidden';
    container.style.cursor='grab';
    container.innerHTML='';
    container.setAttribute('tabindex','0');

    // 深拷贝数据（可变）
    var nodes = data.nodes;
    var edges = data.edges;

    var selectedId = null;

    /* ---- 拖拽状态 ---- */
    var nodeDrag = null;  // {nodeId, startX, startY, started, ghost, dropTarget, suppressClick}

    // 判断 nodeId 是否是 ancestorId 的后代（含自身）
    function isDescendant(nodeId, ancestorId){
      if(nodeId === ancestorId) return true;
      var stack = [ancestorId];
      var visited = {};
      while(stack.length){
        var cur = stack.pop();
        if(visited[cur]) continue;
        visited[cur] = true;
        edges.forEach(function(e){
          if(e.fromNode === cur){
            if(e.toNode === nodeId) return true;
            stack.push(e.toNode);
          }
        });
      }
      // 二次检查
      var queue = [ancestorId];
      var seen = {};
      while(queue.length){
        var c = queue.shift();
        if(seen[c]) continue;
        seen[c] = true;
        for(var i=0;i<edges.length;i++){
          if(edges[i].fromNode === c){
            if(edges[i].toNode === nodeId) return true;
            queue.push(edges[i].toNode);
          }
        }
      }
      return false;
    }

    /* ---- 重新渲染（保留状态） ---- */
    function rerender(){
      render_internal();
    }

    function render_internal(){
      autoLayout(nodes, edges);
      var bounds = calcBounds(nodes);
      var pad = 60;
      var ox = pad - bounds.minX, oy = pad - bounds.minY;
      var canvasW = bounds.w + pad*2;
      var canvasH = bounds.h + pad*2;

      var wrapper = document.createElement('div');
      wrapper.className = 'cv-wrapper';
      wrapper.style.cssText = 'transform-origin:0 0;position:absolute;left:0;top:0;width:'+canvasW+'px;height:'+canvasH+'px;';

      /* ---- SVG 连线 ---- */
      var svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.setAttribute('width', canvasW);
      svg.setAttribute('height', canvasH);
      svg.style.cssText = 'position:absolute;left:0;top:0;pointer-events:none;z-index:5;';

      var nodeMap = {};
      nodes.forEach(function(n){ nodeMap[n.id]=n; });

      edges.forEach(function(e){
        var from=nodeMap[e.fromNode], to=nodeMap[e.toNode];
        if(!from||!to) return;
        var p1=edgePoint(from, e.fromSide||'right');
        var p2=edgePoint(to, e.toSide||'left');
        var dx=p2.x-p1.x, cpx=p1.x+dx*0.5;
        var path=document.createElementNS('http://www.w3.org/2000/svg','path');
        path.setAttribute('d','M'+(p1.x+ox)+','+(p1.y+oy)+' C'+(cpx+ox)+','+(p1.y+oy)+' '+(cpx+ox)+','+(p2.y+oy)+' '+(p2.x+ox)+','+(p2.y+oy));
        path.setAttribute('fill','none');
        path.setAttribute('stroke','var(--accent)');
        path.style.opacity = '0.35';
        path.setAttribute('stroke-width','2');
        path.setAttribute('stroke-linecap','round');
        svg.appendChild(path);
      });
      wrapper.appendChild(svg);

      /* ---- 节点 ---- */
      nodes.forEach(function(n){
        var el = document.createElement('div');
        el.className = 'cv-node';
        el.dataset.id = n.id;
        var ck = COLORS[n.color] ? COLORS[n.color].k : 'def';
        el.style.cssText = 'position:absolute;left:'+(n.x+ox)+'px;top:'+(n.y+oy)+'px;width:'+n.width+'px;min-height:'+Math.max(n.height,50)+'px;z-index:2;';
        el.style.background = 'var(--c'+ck+'-bg)';
        el.style.borderColor = 'var(--c'+ck+'-bd)';
        if(n.id === selectedId) el.classList.add('act');

        var inner = document.createElement('div');
        inner.className = 'cv-node-inner';
        inner.innerHTML = md2html(n.text);
        el.appendChild(inner);

        var noteCount = (n.note && n.note.length) || 0;
        var pointCount = (n.points && n.points.length) || 0;
        var totalItems = noteCount + pointCount;
        if(noteCount > 0){
          var nb = document.createElement('span');
          nb.className = 'cv-note-badge cv-badge-note';
          nb.style.background = noteBadgeColor(noteCount);
          el.appendChild(nb);
        }
        if(pointCount > 0){
          var pb = document.createElement('span');
          pb.className = 'cv-note-badge cv-badge-point';
          pb.style.background = pointBadgeColor(pointCount);
          el.appendChild(pb);
        }
        if(totalItems > 0){
          el.style.borderLeftColor = borderColor(totalItems);
        }

        /* 拖拽起点 */
        el.addEventListener('mousedown', function(ev){
          if(ev.button !== 0) return;
          if(inner.classList.contains('cv-editing')) return;
          // 根节点不可拖拽
          var hasParent = edges.some(function(e){ return e.toNode === n.id; });
          if(!hasParent) return;
          ev.stopPropagation();
          nodeDrag = {
            nodeId: n.id,
            startX: ev.clientX, startY: ev.clientY,
            started: false, ghost: null,
            dropTarget: null, suppressClick: false
          };
        });

        /* 点击选中 */
        el.addEventListener('click', function(ev){
          if(nodeDrag && nodeDrag.suppressClick){ nodeDrag.suppressClick = false; return; }
          ev.stopPropagation();
          selectedId = n.id;
          container.querySelectorAll('.cv-node.act').forEach(function(a){ a.classList.remove('act'); });
          el.classList.add('act');
          showTooltip(n);
        });

        /* 双击编辑内容 */
        el.addEventListener('dblclick', function(ev){
          ev.stopPropagation();
          startEditNode(n, el, inner);
        });

        wrapper.appendChild(el);
      });

      // 保留旧的 wrapper transform
      if(container._cvTransform){
        wrapper.style.transform = 'translate('+container._cvTransform.x+'px,'+container._cvTransform.y+'px) scale('+container._cvTransform.scale+')';
      }
      container.innerHTML = '';
      container.appendChild(wrapper);
    }

    /* ---- Tooltip：显示标题+备注 ---- */
    function buildListHtml(node, field, label){
      var arr = node[field];
      var html = '';
      if(arr && arr.length > 0){
        for(var i=0;i<arr.length;i++){
          var v = md2html(arr[i]||'');
          var sel = (selectedField === field && selectedListIdx === i) ? ' act' : '';
          html += '<div class="cv-tip-list-item'+sel+'" data-field="'+field+'" data-idx="'+i+'"><span class="cv-tip-list-bullet">•</span><span class="cv-tip-list-text">'+v+'</span></div>';
        }
      }
      html += '<div class="cv-tip-list-item cv-tip-list-placeholder" data-field="'+field+'" data-idx="-1"><span class="cv-tip-list-bullet" style="opacity:.4">+</span><span class="cv-tip-list-text" style="opacity:.4">点击添加'+label+'</span></div>';
      return html;
    }

    function showTooltip(node){
      var old = container.querySelector('.cv-tooltip');
      if(old) old.remove();
      var tip = document.createElement('div');
      tip.className = 'cv-tooltip';

      var titleText = node.text.split('\n')[0].replace(/#{1,3}\s/g,'').replace(/\*\*/g,'');
      var bodyText = node.text.split('\n').slice(1).join('\n').replace(/\*\*/g,'');

      var html = '<div class="cv-tip-title">'+md2html(titleText)+'</div>';
      if(bodyText) html += '<div class="cv-tip-body">'+md2html(bodyText)+'</div>';
      // 备注列表
      html += '<div class="cv-tip-list-section"><div class="cv-tip-list-hd">备注</div><div class="cv-tip-list" data-field="note">'+buildListHtml(node,'note','备注')+'</div></div>';
      // 考点列表
      html += '<div class="cv-tip-list-section"><div class="cv-tip-list-hd">考点</div><div class="cv-tip-list" data-field="points">'+buildListHtml(node,'points','考点')+'</div></div>';
      tip.innerHTML = html;
      tip.style.cssText = 'right:24px;top:24px;';

      var close = document.createElement('button');
      close.textContent = '×';
      close.style.cssText = 'position:absolute;right:10px;top:8px;border:none;background:none;font-size:20px;cursor:pointer;color:var(--faint);padding:0 4px;line-height:1;';
      close.addEventListener('click', function(ev){ ev.stopPropagation(); tip.remove(); });
      tip.insertBefore(close, tip.firstChild);

      setupListKeyboard(node, tip);

      container.appendChild(tip);
    }

    /* ---- 编辑节点内容 ---- */
    function startEditNode(node, el, inner){
      // 渲染后的是公式 HTML，编辑必须先还原成带 $ 标记的原始文本
      inner.textContent = node.text || '';
      inner.contentEditable = 'true';
      inner.classList.add('cv-editing');
      inner.focus();
      // 选中全部
      var range = document.createRange();
      range.selectNodeContents(inner);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);

      function finish(){
        inner.onblur = null;
        inner.contentEditable = 'false';
        inner.classList.remove('cv-editing');
        // innerText 直接给出用户输入的原始文本（<br> 还原为 \n），不再剥 HTML 标签
        var text = (inner.innerText || inner.textContent || '').replace(/\u00a0/g,' ');
        node.text = text;
        inner.innerHTML = md2html(text);
        // measure actual height
        el.style.minHeight = '0';
        inner.style.minHeight = '0';
        var actualHeight = Math.max(50, el.offsetHeight);
        el.style.minHeight = '';
        inner.style.minHeight = '';
        node.height = actualHeight;
        rerender();
        showTooltip(node);
      }

      inner.onblur = finish;
      inner.onkeydown = function(ev){
        if(ev.key === 'Escape'){ ev.preventDefault(); inner.blur(); }
        if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); inner.blur(); }
        ev.stopPropagation();
      };
    }

    /* ---- 通用列表编辑（备注 + 考点） ---- */
    var selectedField = null;   // 当前选中的列表字段 'note' / 'points'
    var selectedListIdx = null; // 选中的项索引

    function setupListKeyboard(node, tip){
      tip.setAttribute('tabindex','0');
      // 单击：选中 / 新增
      tip.addEventListener('click', function(ev){
        var item = ev.target.closest('.cv-tip-list-item');
        if(!item) return;
        ev.stopPropagation();
        var field = item.dataset.field;
        var idx = parseInt(item.dataset.idx, 10);
        if(idx === -1){
          // 新增
          if(!node[field]) node[field] = [];
          var newIdx = node[field].length;
          node[field].push('');
          renderListItems(node, tip, field);
          updateBadge(node);
          setTimeout(function(){
            var newItem = tip.querySelector('.cv-tip-list-item[data-field="'+field+'"][data-idx="'+newIdx+'"]');
            if(newItem) startEditListItem(node, field, newIdx, tip);
          }, 10);
        } else {
          // 选中
          selectedField = field;
          selectedListIdx = idx;
          tip.querySelectorAll('.cv-tip-list-item').forEach(function(it){ it.classList.remove('act'); });
          item.classList.add('act');
          tip.focus();
        }
      });
      // 双击编辑
      tip.addEventListener('dblclick', function(ev){
        var item = ev.target.closest('.cv-tip-list-item');
        if(!item) return;
        ev.stopPropagation();
        var field = item.dataset.field;
        var idx = parseInt(item.dataset.idx, 10);
        if(idx >= 0) startEditListItem(node, field, idx, tip);
      });
      // 键盘：Delete 删除选中项
      tip.addEventListener('keydown', function(ev){
        ev.stopPropagation();
        if(ev.target.contentEditable === 'true'){
          if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); ev.target.blur(); }
          if(ev.key === 'Escape'){ ev.preventDefault(); ev.target.blur(); }
          return;
        }
        if((ev.key === 'Delete' || ev.key === 'Backspace') && selectedField !== null && selectedListIdx !== null){
          var arr = node[selectedField];
          if(arr && arr.length > selectedListIdx){
            ev.preventDefault();
            arr.splice(selectedListIdx, 1);
            if(arr.length === 0) node[selectedField] = [];
            selectedField = null;
            selectedListIdx = null;
            renderListItems(node, tip, 'note');
            renderListItems(node, tip, 'points');
            updateBadge(node);
          }
        }
      });
    }

    function renderListItems(node, tip, field){
      var list = tip.querySelector('.cv-tip-list[data-field="'+field+'"]');
      if(!list) return;
      if(!Array.isArray(node[field])) node[field] = node[field] ? [node[field]] : [];
      var label = field === 'note' ? '备注' : '考点';
      var html = '';
      for(var i=0;i<node[field].length;i++){
        var v = md2html(node[field][i]||'');
        var sel = (selectedField === field && selectedListIdx === i) ? ' act' : '';
        html += '<div class="cv-tip-list-item'+sel+'" data-field="'+field+'" data-idx="'+i+'"><span class="cv-tip-list-bullet">•</span><span class="cv-tip-list-text">'+v+'</span></div>';
      }
      html += '<div class="cv-tip-list-item cv-tip-list-placeholder" data-field="'+field+'" data-idx="-1"><span class="cv-tip-list-bullet" style="opacity:.4">+</span><span class="cv-tip-list-text" style="opacity:.4">点击添加'+label+'</span></div>';
      list.innerHTML = html;
    }

    function updateBadge(node){
      var el = container.querySelector('.cv-node[data-id="'+node.id+'"]');
      if(!el) return;
      var noteCount = (node.note && node.note.length) || 0;
      var pointCount = (node.points && node.points.length) || 0;
      var total = noteCount + pointCount;
      // 备注徽章
      var oldNoteB = el.querySelector('.cv-badge-note');
      if(noteCount > 0){
        if(!oldNoteB){
          var nb = document.createElement('span');
          nb.className = 'cv-note-badge cv-badge-note';
          el.appendChild(nb);
          oldNoteB = nb;
        }
        oldNoteB.style.background = noteBadgeColor(noteCount);
      } else if(oldNoteB){ oldNoteB.remove(); }
      // 考点徽章
      var oldPointB = el.querySelector('.cv-badge-point');
      if(pointCount > 0){
        if(!oldPointB){
          var pb = document.createElement('span');
          pb.className = 'cv-note-badge cv-badge-point';
          el.appendChild(pb);
          oldPointB = pb;
        }
        oldPointB.style.background = pointBadgeColor(pointCount);
      } else if(oldPointB){ oldPointB.remove(); }
      // 左边框颜色
      if(total > 0){
        el.style.borderLeftColor = borderColor(total);
      } else {
        var ck = COLORS[node.color] ? COLORS[node.color].k : 'def';
        el.style.borderLeftColor = 'var(--c'+ck+'-bd)';
      }
    }

    function startEditListItem(node, field, idx, tip){
      var item = tip.querySelector('.cv-tip-list-item[data-field="'+field+'"][data-idx="'+idx+'"]');
      if(!item) return;
      var textEl = item.querySelector('.cv-tip-list-text');
      if(!textEl) return;
      textEl.textContent = node[field][idx] || '';
      textEl.contentEditable = 'true';
      textEl.classList.add('cv-editing');
      textEl.focus();
      var range = document.createRange();
      range.selectNodeContents(textEl);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);

      function finish(){
        textEl.onblur = null;
        textEl.contentEditable = 'false';
        textEl.classList.remove('cv-editing');
        var text = (textEl.innerText || textEl.textContent || '').replace(/\u00a0/g,' ').trim();
        if(!node[field]) node[field] = [];
        if(text){
          node[field][idx] = text;
        } else {
          node[field].splice(idx, 1);
        }
        if(node[field].length === 0) node[field] = [];
        renderListItems(node, tip, field);
        updateBadge(node);
      }

      textEl.onblur = finish;
      textEl.onkeydown = function(ev){
        if(ev.key === 'Escape'){ ev.preventDefault(); textEl.blur(); }
        if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); textEl.blur(); }
        ev.stopPropagation();
      };
    }
    /* ---- 键盘快捷键 ---- */
    container.addEventListener('keydown', function(ev){
      // 编辑中不拦截
      if(ev.target.contentEditable === 'true') return;

      if(ev.key === 'Enter' && selectedId){
        ev.preventDefault();
        // 添加子节点
        var newId = genId();
        var parentNode = nodes.find(function(n){ return n.id === selectedId; });
        if(!parentNode) return;
        nodes.push({
          id: newId, type:'text', width:280, height:68,
          text: '新节点', color: parentNode.color || ''
        });
        edges.push({
          id: 'e'+genId(), fromNode: selectedId, toNode: newId,
          fromSide:'right', toSide:'left', toEnd:'arrow'
        });
        selectedId = newId;
        rerender();
        // 自动选中并进入编辑
        setTimeout(function(){
          var newEl = container.querySelector('.cv-node[data-id="'+newId+'"]');
          if(newEl){
            var inner = newEl.querySelector('.cv-node-inner');
            if(inner) startEditNode(nodes.find(function(n){return n.id===newId;}), newEl, inner);
          }
        }, 50);
      }

      if((ev.key === 'Delete' || ev.key === 'Backspace') && selectedId){
        ev.preventDefault();
        // 不能删根节点（只有一个根时）
        var hasParent = edges.some(function(e){ return e.toNode === selectedId; });
        if(!hasParent) return; // 是根节点，不删
        // 删除节点
        data.nodes = data.nodes.filter(function(n){ return n.id !== selectedId; });
        nodes = data.nodes;
        // 删除相关边
        data.edges = data.edges.filter(function(e){ return e.fromNode !== selectedId && e.toNode !== selectedId; });
        edges = data.edges;
        selectedId = null;
        var tip = container.querySelector('.cv-tooltip');
        if(tip) tip.remove();
        rerender();
      }
    });

    /* ---- 点击空白取消选中 ---- */
    container.addEventListener('click', function(ev){
      if(ev.target.closest('.cv-node') || ev.target.closest('.cv-tooltip')) return;
      selectedId = null;
      container.querySelectorAll('.cv-node.act').forEach(function(a){ a.classList.remove('act'); });
      var tip = container.querySelector('.cv-tooltip');
      if(tip) tip.remove();
    });

    /* ---- 缩放/平移 ---- */
    var transform = {x:0, y:0, scale:1.0};

    function applyTransform(){
      var wrapper = container.querySelector('.cv-wrapper');
      if(wrapper){
        wrapper.style.transform = 'translate('+transform.x+'px,'+transform.y+'px) scale('+transform.scale+')';
      }
      container._cvTransform = transform;
    }

    container.addEventListener('wheel', function(ev){
      ev.preventDefault();
      var rect = container.getBoundingClientRect();
      var mx = ev.clientX - rect.left, my = ev.clientY - rect.top;
      var oldS = transform.scale;
      var delta = ev.deltaY > 0 ? 0.9 : 1.1;
      transform.scale = Math.max(0.15, Math.min(4, transform.scale * delta));
      var ratio = transform.scale / oldS;
      transform.x = mx - (mx - transform.x) * ratio;
      transform.y = my - (my - transform.y) * ratio;
      applyTransform();
    }, {passive:false});

    var dragging = false, dragStartX, dragStartY, startX, startY;
    container.addEventListener('mousedown', function(ev){
      if(ev.target.closest('.cv-node') || ev.target.closest('.cv-tooltip')) return;
      dragging = true;
      container.style.cursor = 'grabbing';
      dragStartX = ev.clientX; dragStartY = ev.clientY;
      startX = transform.x; startY = transform.y;
    });
    window.addEventListener('mousemove', function(ev){
      if(!dragging) return;
      transform.x = startX + (ev.clientX - dragStartX);
      transform.y = startY + (ev.clientY - dragStartY);
      applyTransform();
    });
    window.addEventListener('mouseup', function(){
      if(dragging){ dragging=false; container.style.cursor='grab'; }
    });

    /* ---- 双击空白适应 ---- */
    container.addEventListener('dblclick', function(ev){
      if(ev.target.closest('.cv-node') || ev.target.closest('.cv-tooltip')) return;
      transform.scale = 1.0;
      var wrapper = container.querySelector('.cv-wrapper');
      if(wrapper){
        var cr = container.getBoundingClientRect();
        transform.x = (cr.width - wrapper.offsetWidth * 1.0) / 2;
        transform.y = (cr.height - wrapper.offsetHeight * 1.5) / 2;
      }
      applyTransform();
    });

    /* ---- 触摸 ---- */
    var touchDist = 0;
    container.addEventListener('touchstart', function(ev){
      if(ev.touches.length === 2){
        touchDist = Math.hypot(ev.touches[0].clientX-ev.touches[1].clientX, ev.touches[0].clientY-ev.touches[1].clientY);
      }
    }, {passive:true});
    container.addEventListener('touchmove', function(ev){
      if(ev.touches.length === 2){
        ev.preventDefault();
        var nd = Math.hypot(ev.touches[0].clientX-ev.touches[1].clientX, ev.touches[0].clientY-ev.touches[1].clientY);
        var oldS = transform.scale;
        transform.scale = Math.max(0.15, Math.min(4, transform.scale * (nd/touchDist)));
        touchDist = nd;
        applyTransform();
      }
    }, {passive:false});

    /* ---- 拖拽移动/释放 ---- */
    window.addEventListener('mousemove', function(ev){
      if(!nodeDrag) return;
      if(!nodeDrag.started){
        var dx = ev.clientX - nodeDrag.startX;
        var dy = ev.clientY - nodeDrag.startY;
        if(Math.hypot(dx, dy) < 8) return;
        nodeDrag.started = true;
        nodeDrag.suppressClick = true;
        var dragEl = container.querySelector('.cv-node[data-id="'+nodeDrag.nodeId+'"]');
        if(dragEl) dragEl.classList.add('cv-dragging');
        // 创建幽灵
        if(dragEl){
          var ghost = dragEl.cloneNode(true);
          ghost.className = 'cv-drag-ghost';
          ghost.style.width = dragEl.offsetWidth + 'px';
          document.body.appendChild(ghost);
          nodeDrag.ghost = ghost;
        }
        container.style.cursor = 'grabbing';
      }
      // 移动幽灵
      if(nodeDrag.ghost){
        nodeDrag.ghost.style.left = (ev.clientX + 4) + 'px';
        nodeDrag.ghost.style.top = (ev.clientY + 4) + 'px';
      }
      // 查找放置目标
      var rect = container.getBoundingClientRect();
      var mx = (ev.clientX - rect.left - transform.x) / transform.scale;
      var my = (ev.clientY - rect.top - transform.y) / transform.scale;
      var bestTarget = null, bestDist = Infinity;
      nodes.forEach(function(n2){
        if(n2.id === nodeDrag.nodeId) return;
        if(isDescendant(n2.id, nodeDrag.nodeId)) return;
        var cx = n2.x + n2.width/2;
        var cy = n2.y + n2.height/2;
        var d = Math.hypot(mx - cx, my - cy);
        if(d < bestDist){ bestDist = d; bestTarget = n2; }
      });
      var newTargetId = bestTarget ? bestTarget.id : null;
      if(nodeDrag.dropTarget !== newTargetId){
        container.querySelectorAll('.cv-drop-target').forEach(function(e){ e.classList.remove('cv-drop-target'); });
        if(newTargetId){
          var tEl = container.querySelector('.cv-node[data-id="'+newTargetId+'"]');
          if(tEl) tEl.classList.add('cv-drop-target');
        }
        nodeDrag.dropTarget = newTargetId;
      }
    });

    window.addEventListener('mouseup', function(ev){
      if(!nodeDrag) return;
      if(nodeDrag.started && nodeDrag.dropTarget){
        // 重新设置父节点
        var nodeId = nodeDrag.nodeId;
        var targetId = nodeDrag.dropTarget;
        // 移除旧边
        data.edges = data.edges.filter(function(e){ return e.toNode !== nodeId; });
        edges = data.edges;
        // 添加新边
        edges.push({ id:'e'+genId(), fromNode:targetId, toNode:nodeId, fromSide:'right', toSide:'left', toEnd:'arrow' });
        data.edges = edges;
        selectedId = null;
        var tip = container.querySelector('.cv-tooltip');
        if(tip) tip.remove();
        rerender();
      }
      // 清理
      container.querySelectorAll('.cv-dragging').forEach(function(e){ e.classList.remove('cv-dragging'); });
      container.querySelectorAll('.cv-drop-target').forEach(function(e){ e.classList.remove('cv-drop-target'); });
      if(nodeDrag.ghost) nodeDrag.ghost.remove();
      container.style.cursor = 'grab';
      // 延迟清除 suppressClick
      var sc = nodeDrag.suppressClick;
      nodeDrag = null;
      if(sc) setTimeout(function(){}, 0);
    });

    /* ---- 首次渲染 ---- */
    render_internal();

    /* ---- 初始缩放 150% 居中 ---- */
    setTimeout(function(){
      var cr = container.getBoundingClientRect();
      var wrapper = container.querySelector('.cv-wrapper');
      if(wrapper && nodes.length > 0){
        transform.scale = 1.0;
        // 定位到根节点（没有入边的节点）
        var rootNodes = nodes.filter(function(n){
          return !edges.some(function(e){ return e.toNode === n.id; });
        });
        if(rootNodes.length > 0){
          var root = rootNodes[0];
          var rootEl = wrapper.querySelector('[data-id="'+root.id+'"]');
          if(rootEl){
            // 通过 DOM 计算根节点的实际渲染位置（已含 ox/oy 偏移）
            var m = rootEl.style.left.match(/([\d.]+)/);
            var rLeft = m ? parseFloat(m[1]) : 0;
            m = rootEl.style.top.match(/([\d.]+)/);
            var rTop = m ? parseFloat(m[1]) : 0;
            var rootCx = rLeft + (root.width||280)/2;
            var rootCy = rTop + (root.height||68)/2;
            // 偏移偏右：让副节点区域进入视野左侧
            transform.x = cr.width/2 - rootCx * transform.scale - cr.width * 0.25;
            transform.y = cr.height/2 - rootCy * transform.scale;
          } else {
            transform.x = (cr.width - wrapper.offsetWidth * 1.5) / 2;
            transform.y = (cr.height - wrapper.offsetHeight * 1.5) / 2;
          }
        } else {
          transform.x = (cr.width - wrapper.offsetWidth * 1.5) / 2;
          transform.y = (cr.height - wrapper.offsetHeight * 1.5) / 2;
        }
        applyTransform();
      }
    }, 0);
  }

  /* ---- 热更新：保留 transform 状态重新加载数据 ---- */
  function reloadData(container, newData, options){
    options = options || {};
    var savedTransform = container._cvTransform || null;
    var oldTip = container.querySelector('.cv-tooltip');
    if(oldTip) oldTip.remove();
    render(container, newData, options);
    if(savedTransform){
      container._cvTransform = savedTransform;
      var wrapper = container.querySelector('.cv-wrapper');
      if(wrapper){
        wrapper.style.transform = 'translate('+savedTransform.x+'px,'+savedTransform.y+'px) scale('+savedTransform.scale+')';
      }
    }
  }

  return { render: render, reloadData: reloadData };
})();
