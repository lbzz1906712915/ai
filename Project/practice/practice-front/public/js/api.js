(function(){
  var API = {};
  var REQUEST_TIMEOUT = 15000;
  async function request(path, options){
    var requestOptions = options || {};
    var timeout = requestOptions.timeout || REQUEST_TIMEOUT;
    var controller = requestOptions.signal ? null : new AbortController();
    var signal = requestOptions.signal || controller.signal;
    var timer = controller ? setTimeout(function(){ controller.abort(); }, timeout) : null;
    try {
      var headers = Object.assign({}, requestOptions.headers || {});
      // 公网设备白名单：Android 壳提供真实 Android ID；普通浏览器不伪造此头。
      var androidId = '';
      if(window.AndroidApp && typeof window.AndroidApp.getAndroidId === 'function'){
        androidId = window.AndroidApp.getAndroidId() || '';
        if(androidId) headers['X-Android-ID'] = androidId;
      }
      // 同时使用查询参数兼容部分 Android WebView 丢弃自定义请求头的情况。
      var suffix = androidId ? (path.indexOf('?') >= 0 ? '&' : '?') + 'android_id=' + encodeURIComponent(androidId) : '';
      var response = await fetch('/api/v1/practice' + path + suffix, Object.assign({}, requestOptions, {headers:headers, signal:signal}));
      var text = await response.text();
      var data = text ? JSON.parse(text) : null;
      if(response.status === 204) return {ok:true};
      if(!data || typeof data !== 'object') throw new Error('后端响应格式错误');
      if(!response.ok || data.ok === false) throw new Error(data.error || ('HTTP ' + response.status));
      return data;
    } catch(error){
      if(error.name === 'AbortError') throw new Error('请求超时或已取消');
      if(error instanceof SyntaxError) throw new Error('后端响应格式错误');
      // 失败钩子（仅网络级失败时触发）：让 Android 壳请求守护程序拉起后端。
      // 页面自身不轮询、不重试，失败提示与重试按钮行为不变。
      if(error instanceof TypeError && window.AndroidApp && typeof window.AndroidApp.ensureBackend === 'function'){
        try { window.AndroidApp.ensureBackend(); } catch(ignored) {}
      }
      throw error;
    } finally {
      if(timer) clearTimeout(timer);
    }
  }

  function jsonOptions(method, body){
    return {
      method:method,
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(body||{})
    };
  }

  API.health = function(){ return request('/health'); };
  // 用户设置（跨端持久化的偏好）
  API.settings = function(){ return request('/settings'); };
  API.saveSettings = function(body){ return request('/settings',jsonOptions('PUT',body||{})); };
  API.dashboard = function(){ return request('/dashboard'); };
  API.subjects = function(){ return request('/subjects'); };
  API.materials = function(){ return request('/materials'); };
  API.getMaterial = function(id){ return request('/materials/'+encodeURIComponent(id)); };
  API.deleteMindmap = function(id, expectedRevision){
    var options = {method:'DELETE'};
    if(expectedRevision != null) options = jsonOptions('DELETE',{expected_revision:expectedRevision});
    return request('/ai/mindmaps/'+encodeURIComponent(id),options);
  };
  API.questionSets = function(){ return request('/question-sets'); };
  // 题集详情（题干/选项/正解/解析）：题库「学习」视图用
  API.questionSetDetail = function(id){ return request('/ai/question-sets/'+encodeURIComponent(id)+'/detail'); };
  API.deleteQuestionSet = function(id){ return request('/question-sets/'+encodeURIComponent(id),{method:'DELETE'}); };
  API.resetQuestionSet = function(id){ return request('/question-sets/'+encodeURIComponent(id)+'/reset',jsonOptions('POST',{})); };
  API.startPractice = function(questionSetId, settleMode){
    return request('/practice-sessions',jsonOptions('POST',{question_set_id:questionSetId,settle_mode:settleMode||'deferred'}));
  };
  API.loadPractice = function(id){ return request('/practice-sessions/'+encodeURIComponent(id)); };
  // 即时结算：把这道题当场判分并落库（翻过这道题时调用）
  API.settlePracticeItem = function(sessionId, itemId, answer){
    return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/settle',jsonOptions('POST',{session_item_id:itemId,selected_answer:answer||null}));
  };
  API.saveAnswer = function(sessionId,itemId,answer){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/answers/'+encodeURIComponent(itemId),jsonOptions('PUT',{selected_answer:answer||null})); };
  API.saveDraft = function(sessionId,itemId,draft){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/drafts/'+encodeURIComponent(itemId),jsonOptions('PUT',{draft:draft})); };
  API.savePracticeState = function(sessionId, status, elapsedSeconds){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/state',jsonOptions('PUT',{status:status,elapsed_seconds:Math.max(0,Math.floor(elapsedSeconds||0))})); };
  API.submitPractice = function(sessionId,elapsedSeconds,answers){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/submit',jsonOptions('POST',{elapsed_seconds:elapsedSeconds,answers:answers||[]})); };
  API.records = function(limit, offset){ return request('/records?limit='+(limit||15)+'&offset='+(offset||0)); };
  API.record = function(id){ return request('/records/'+encodeURIComponent(id)); };
  API.markRecordPrinted = function(id){ return request('/records/'+encodeURIComponent(id)+'/printed',jsonOptions('POST',{})); };
  API.deleteRecord = function(id){ return request('/records/'+encodeURIComponent(id),{method:'DELETE'}); };
  API.progress = function(){ return request('/progress'); };
  // AI 出题：启动用长超时（start 本身很快返回，超时兜底防网关挂起）；轮询/取消用普通请求。
  API.generationStart = function(body){
    var opts = jsonOptions('POST', body||{});
    opts.timeout = 30000;
    return request('/ai/generation/start', opts);
  };
  API.generationTasks = function(){ return request('/ai/generation/tasks'); };
  API.generationCancel = function(taskId){ return request('/ai/generation/cancel/'+encodeURIComponent(taskId),{method:'POST'}); };
  API.generationRetry = function(taskId){ return request('/ai/generation/tasks/'+encodeURIComponent(taskId)+'/retry',jsonOptions('POST',{})); };
  API.generationDelete = function(taskId){ return request('/ai/generation/tasks/'+encodeURIComponent(taskId),{method:'DELETE'}); };
  API.llmConfig = function(){ return request('/ai/llm/config'); };
  API.llmSelect = function(provider, model){ return request('/ai/llm/config', jsonOptions('POST', {provider:provider, model:model})); };
  API.wrongAnswers = function(limit){ return request('/ai/wrong-answers/latest?limit=' + (limit || 40)); };
  // 错题本：答题记录页上方的「错题回忆 / 错题练习」两个模块共用这组接口。
  API.wrongBook = function(limit){ return request('/wrong-book?limit=' + (limit || 200)); };
  API.startWrongBookPractice = function(settleMode){ return request('/wrong-book/practice', jsonOptions('POST', {settle_mode:settleMode||'deferred'})); };
  // 错题回忆状态：当前位置和已读列表。
  API.wrongRecallState = function(){ return request('/wrong-book/recall/state'); };
  // extra：透传给 fetch 的附加选项（如 keepalive——退出时页面立即卸载，
  // 普通 fetch 会被掐掉，标记送达不了，下次进来落回旧位置）。
  API.updateWrongRecallState = function(data, extra){ return request('/wrong-book/recall/state', Object.assign(jsonOptions('PUT', data||{}), extra||{})); };
  // 删除错题本里的单道题：同时从错题本和进行中的错题练习会话删除
  API.deleteWrongBookItem = function(questionId){ return request('/wrong-book/'+encodeURIComponent(questionId), {method:'DELETE'}); };
  API.plotFunction = function(params){
    var body = params || {};
    var query = new URLSearchParams();
    var formulas = Array.isArray(body.formula) ? body.formula : [body.formula];
    formulas.filter(Boolean).forEach(function(fn){ query.append('formula', fn); });
    ['x_min','x_max','width','height','samples','grid','log_y','theme','title'].forEach(function(key){
      if(body[key] != null && body[key] !== '') query.set(key, body[key]);
    });
    return request('/plot/function?'+query.toString());
  };
  window.PracticeAPI=API;
})();
