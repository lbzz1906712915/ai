(function(){
  var list = document.getElementById('plotFunctionList');
  var graph = document.getElementById('functionGraph');
  var error = document.getElementById('plotError');
  var xMinInput = document.getElementById('plotXMin');
  var xMaxInput = document.getElementById('plotXMax');
  var logYInput = document.getElementById('plotLogY');
  var timer = null;

  function row(value){
    var item = document.createElement('div');
    item.className = 'plot-function-row';
    item.innerHTML = '<input class="plot-function-input" type="text" inputmode="text" autocomplete="off" spellcheck="false" aria-label="函数表达式" value="'+escapeHtml(value || '')+'" placeholder="例如：x^2 - 2*x + 1">'+
      '<button type="button" class="plot-remove-btn" aria-label="删除此函数">×</button>';
    item.querySelector('.plot-remove-btn').addEventListener('click', function(){
      if(list.children.length > 1){ item.remove(); schedule(); }
      else item.querySelector('input').value = '';
    });
    var input = item.querySelector('input');
    // 实时渲染：输入停顿即出图，回车立即出图。
    input.addEventListener('input', schedule);
    input.addEventListener('keydown', function(event){
      if(event.key === 'Enter'){ event.preventDefault(); draw(); }
    });
    return item;
  }

  function expressions(){
    return Array.prototype.slice.call(list.querySelectorAll('input')).map(function(input){ return input.value.trim(); }).filter(Boolean);
  }

  function draw(){
    if(typeof QuizFunctionPlot === 'undefined'){
      error.textContent = '函数绘图组件未加载。';
      return;
    }
    // 出图在后端（GET /plot/function）：表达式合法性、取值窗口、断点处理统一由服务端判定。
    QuizFunctionPlot.draw(graph, error, expressions(), {
      xMin: xMinInput ? xMinInput.value.trim() : '',
      xMax: xMaxInput ? xMaxInput.value.trim() : '',
      logY: !!(logYInput && logYInput.checked),
      heightMin: 320, heightMax: 480, heightWeight: 0.52,
      emptyMessage: '请输入一个函数，例如 x^2 - 2*x + 1。'
    });
  }

  function schedule(){
    if(timer) window.clearTimeout(timer);
    timer = window.setTimeout(function(){ timer = null; draw(); }, 400);
  }

  document.getElementById('addPlotFunction').addEventListener('click', function(){ list.appendChild(row('')); list.lastElementChild.querySelector('input').focus(); });
  document.getElementById('drawFunction').addEventListener('click', draw);
  document.getElementById('resetFunctionView').addEventListener('click', function(){
    if(xMinInput) xMinInput.value = '';
    if(xMaxInput) xMaxInput.value = '';
    if(logYInput) logYInput.checked = false;
    draw();
  });
  [xMinInput, xMaxInput].forEach(function(input){ if(input) input.addEventListener('input', schedule); });
  if(logYInput) logYInput.addEventListener('change', draw);
  window.addEventListener('resize', function(){ if(expressions().length) schedule(); });

  // 支持带参打开：?formula=e^x&formula=2x 或 ?formula=e^x;2x，可配 x_min/x_max/log_y。
  var params = new URLSearchParams(window.location.search);
  var preset = params.getAll('formula').join(';').split(';').map(function(value){ return value.trim(); }).filter(Boolean);
  preset.slice(0, 6).forEach(function(value){ list.appendChild(row(value)); });
  if(!preset.length) list.appendChild(row('x^2'));
  if(xMinInput && params.get('x_min')) xMinInput.value = params.get('x_min');
  if(xMaxInput && params.get('x_max')) xMaxInput.value = params.get('x_max');
  if(logYInput && /^(1|true)$/i.test(params.get('log_y') || '')) logYInput.checked = true;
  draw();
})();
