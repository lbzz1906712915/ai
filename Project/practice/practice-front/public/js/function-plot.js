/* ================================================================
   function-plot.js — 函数绘图公共模块（供 quiz 答题页与 function-plotter 工具页共用）

   渲染改由后端完成：GET /plot/function 返回 PNG（base64 dataUrl），这里只把图塞进
   <img>。浏览器端不再自带 function-plot（D3）——表达式白名单、取值窗口、跨间断点、
   配色全部服务端一处生效，网页与接口拿到的图完全一致。

   实时渲染：调用方在输入变化时直接再调一次 draw 即可，本模块会丢弃过期响应
   （只保留最后一次请求的结果），所以连续输入不会串图。
   ================================================================ */
var QuizFunctionPlot = (function(){

  var pending = 0;

  function theme(){
    return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
  }

  function canvasSize(graph, opts){
    var heightMin = opts.heightMin != null ? opts.heightMin : 280;
    var heightMax = opts.heightMax != null ? opts.heightMax : 480;
    var heightWeight = opts.heightWeight != null ? opts.heightWeight : 0.48;
    return {
      width: Math.max(280, Math.round(graph.clientWidth || 640)),
      height: Math.max(heightMin, Math.min(heightMax, Math.round(window.innerHeight * heightWeight)))
    };
  }

  /* ----
     统一绘图调用。
     graph      : 容器元素（内部会放一个 <img>）
     errorEl    : 错误提示元素
     expressions: 函数表达式数组（多条画在同一张图上）
     opts       :
        xMin / xMax   — 横轴区间（省略则用服务端默认 -5..5）
        logY          — 纵轴取对数（画 e^x 这类指数函数很有用）
        heightMin/heightMax/heightWeight — 画布尺寸随视口缩放
        emptyMessage  — 表达式为空时的提示文案
     返回 Promise，resolve 服务端元信息（yRange 等）或 null。
  ---- */
  function draw(graph, errorEl, expressions, opts){
    opts = opts || {};
    if(!graph || !errorEl) return Promise.resolve(null);
    var fns = (expressions || []).filter(function(value){ return value && value.trim(); });
    errorEl.textContent = '';
    var seq = ++pending;
    if(!fns.length){
      graph.innerHTML = '';
      errorEl.textContent = opts.emptyMessage != null
        ? opts.emptyMessage : '请输入函数，例如 x^2 - 2*x + 1。';
      return Promise.resolve(null);
    }
    if(!window.PracticeAPI || typeof window.PracticeAPI.plotFunction !== 'function'){
      graph.innerHTML = '';
      errorEl.textContent = '后端绘图接口不可用。';
      return Promise.resolve(null);
    }
    var params = canvasSize(graph, opts);
    params.theme = theme();
    params.formula = fns;
    if(opts.xMin != null && opts.xMin !== '') params.x_min = opts.xMin;
    if(opts.xMax != null && opts.xMax !== '') params.x_max = opts.xMax;
    if(opts.logY) params.log_y = true;

    graph.innerHTML = '<div class="function-plot-loading">绘制中..</div>';
    return window.PracticeAPI.plotFunction(params).then(function(data){
      if(seq !== pending) return null;   // 已有更新的请求，丢弃这次结果
      graph.innerHTML = '';
      var image = document.createElement('img');
      image.className = 'function-plot-image';
      image.alt = fns.map(function(fn){ return 'y = ' + fn; }).join('，');
      image.src = data.image.dataUrl;
      graph.appendChild(image);
      return data;
    }).catch(function(error){
      if(seq !== pending) return null;
      graph.innerHTML = '';
      errorEl.textContent = (error && error.message) || '绘制失败，请稍后重试。';
      return null;
    });
  }

  return { draw: draw };
})();
