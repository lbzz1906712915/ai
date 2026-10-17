(function(){
  var katexLoading = null;

  function ensureKatex(){
    if(window.katex) return Promise.resolve();
    if(katexLoading) return katexLoading;
    katexLoading = new Promise(function(resolve, reject){
      if(!document.querySelector('link[data-katex]')){
        var link = document.createElement('link');
        link.rel = 'stylesheet';
        link.href = '../public/vendor/katex/katex.min.css';
        link.setAttribute('data-katex', '1');
        document.head.appendChild(link);
      }
      var script = document.createElement('script');
      script.src = '../public/vendor/katex/katex.min.js';
      script.onload = function(){ resolve(); };
      script.onerror = function(){ reject(new Error('公式组件加载失败')); };
      document.body.appendChild(script);
    });
    return katexLoading;
  }

  // 复用 utils.js 提供的全局 escapeHtml，消除重复实现（utils 在本页最先加载，必存在）。
  var escapeHtml = window.escapeHtml;

  function renderPlain(text){
    // 轻量 markdown 处理：保留原有转义，额外支持 **加粗** 与 --- 分隔线清理。
    var html = escapeHtml(text);
    // 允许题库用 <u>文字</u> 标出原卷下划线；先整体转义，再只还原这组安全标签。
    html = html.replace(/&lt;u&gt;([\s\S]*?)&lt;\/u&gt;/gi, '<u>$1</u>');
    // 基础 markdown 加粗：**文字** → <strong>文字</strong>
    html = html.replace(/\*\*([^*]+?)\*\*/g, '<strong>$1</strong>');
    // 移除独立的 --- 分隔线行（题库导入时常在解析末尾附加 markdown 分隔线）
    html = html.replace(/(?:^|\n)[ \t]*---+[ \t]*(?=\n|$)/g, function(m){ return m.charAt(0) === '\n' ? '\n' : ''; });
    // 压缩连续空行
    html = html.replace(/\n{3,}/g, '\n\n');
    // 去掉末尾多余换行
    html = html.replace(/\n+$/g, '');
    return html.replace(/\n/g, '<br>');
  }

  function rawMathHtml(source, displayMode){
    // 公式组件没到位或解析失败时，原样保留 $ 标记：宁可看见未渲染的公式，
    // 也不能把定界符吞掉、退化成读不懂的裸 LaTeX。
    var fence = displayMode ? '$$' : '$';
    return escapeHtml(fence + source + fence);
  }

  function renderMathSegment(source, displayMode){
    if(!window.katex) return rawMathHtml(source, displayMode);
    try {
      return window.katex.renderToString(source, {
        throwOnError: false,
        displayMode: !!displayMode,
        strict: 'ignore'
      });
    } catch (error) {
      return rawMathHtml(source, displayMode);
    }
  }

  function renderMarkdownMath(text){
    var source = String(text == null ? '' : text);
    var pattern = /\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$/g;
    var html = '';
    var last = 0;
    var match;
    while((match = pattern.exec(source))){
      html += renderPlain(source.slice(last, match.index));
      if(match[1] != null) html += renderMathSegment(match[1], true);
      else html += renderMathSegment(match[2], false);
      last = match.index + match[0].length;
    }
    html += renderPlain(source.slice(last));
    return html;
  }

  function containsMath(text){
    return /\$\$[\s\S]+?\$\$|\$[^$\n]+\$/.test(String(text == null ? '' : text));
  }

  function renderContent(text, format){
    // 内容驱动：只要文本含公式标记就渲染，不再依赖易错的 format 字段。
    if(format === 'markdown_math' || containsMath(text)) return renderMarkdownMath(text);
    return renderPlain(text);
  }

  function assetList(assets, role, optionKey){
    return (assets || []).filter(function(asset){
      if(asset.role !== role) return false;
      if(role === 'option') return asset.option_key === optionKey;
      return true;
    }).sort(function(a, b){ return (a.sort_order || 0) - (b.sort_order || 0); });
  }

  function renderAssets(assets){
    if(!assets || !assets.length) return '';
    return '<div class="quiz-img-wrap">' + assets.map(function(asset){
      return '<img class="quiz-img" src="'+escapeHtml(asset.path)+'" alt="'+escapeHtml(asset.alt || '')+'" data-lightbox-src="'+escapeHtml(asset.path)+'" />';
    }).join('') + '</div>';
  }

  function needsMath(model){
    if(!model) return false;
    // 内容驱动：题干/解析/任一选项内容含公式即需要加载 KaTeX，
    // 不依赖 format 字段（格式标错或历史快照旧格式都能正确触发）。
    if(containsMath(model.q || model.stem) || containsMath(model.e || model.explanation)) return true;
    return (model.optionModels || model.options || []).some(function(option){
      return containsMath(typeof option === 'string' ? option : option.content);
    });
  }

  /* 打印纸面题卡：类名与结构刻意和答题页一致（qc/qh/qt/qa-print/qst/opts/opt/ok-c/ot/myl），
     这样 base.css 的 html.print-ready 纸面规则和 print-compact.css 的省纸排版能直接套上，
     练习记录打印出来就是原来那张答题纸的版式。屏幕上由 .print-paper{display:none} 收着。 */
  function paperQuestionHtml(q, index){
    q = q || {};
    var correct = String(q.correct_answer == null ? '' : q.correct_answer).trim();
    var mine = String(q.selected_answer == null ? '' : q.selected_answer).trim();
    var result = String(q.result || '').toLowerCase();
    function keys(v){
      return v.split(',').map(function(x){ return x.trim(); }).filter(Boolean);
    }
    var mineKeys = keys(mine), correctKeys = keys(correct);
    var status = '';
    if(result === 'correct') status = '<span class="myl s myl-ok">正确</span>';
    else if(result === 'wrong')
      status = '<span class="myl s myl-bad">你的答案 ' + (mine ? escapeHtml(mine) : '未答') +
               ' · 正确 ' + escapeHtml(correct || '—') + '</span>';
    else if(correct) status = '<span class="myl s myl-miss">未作答 · 正确 ' + escapeHtml(correct) + '</span>';
    var h = '<div class="qc' + (result === 'correct' ? ' ct' : result === 'wrong' ? ' wr' : '') + '">';
    if(q.printSide === 'A') status = '';
    h += '<div class="qh"><span class="qt">' + (Number(index) + 1) + '</span>' +
         (correct ? '<span class="qa-print">' + escapeHtml(correct) + '</span>' : '') + status + '</div>';
    h += '<div class="question-stem-row"><div class="qst" dir="auto">' +
         renderContent(q.stem, q.stem_format) + '</div></div>';
    h += renderAssets(assetList(q.assets, 'stem'));
    if(q.printSide === 'B'){
      h += '<div class="explanation" dir="auto">' + renderContent(q.explanation, q.explanation_format) + '</div>';
      return h + '</div>';
    }
    var opts = Array.isArray(q.options) ? q.options : [];
    if(opts.length){
      h += '<div class="opts">';
      opts.forEach(function(option){
        var key = String(option.key == null ? '' : option.key).trim();
        var sel = !!key && mineKeys.indexOf(key) >= 0;
        var right = !!key && correctKeys.indexOf(key) >= 0;
        var cls = 'opt ds' + (sel && right ? ' sl oc' : sel ? ' ow' : right ? ' oc' : '');
        h += '<div class="' + cls + '" data-v="' + escapeHtml(key) + '">' +
             '<span class="ok-c">' + escapeHtml(key) + '</span>' +
             '<span class="ot">' + renderContent(option.content, option.content_format) + '</span></div>';
        h += renderAssets(assetList(q.assets, 'option', key));
      });
      h += '</div>';
    }
    return h + '</div>';
  }

  window.PracticeRender = {
    ensureKatex: ensureKatex,
    containsMath: containsMath,
    renderContent: renderContent,
    renderAssets: renderAssets,
    assetList: assetList,
    needsMath: needsMath,
    paperQuestionHtml: paperQuestionHtml,
    escapeHtml: escapeHtml
  };
})();
