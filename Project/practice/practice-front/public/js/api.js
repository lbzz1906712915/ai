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
  API.dashboard = function(){ return request('/dashboard'); };
  API.subjects = function(){ return request('/subjects'); };
  API.createSubject = function(name, sortOrder){ return request('/subjects',jsonOptions('POST',{name:name,sort_order:sortOrder||0})); };
  API.updateSubject = function(id, name, sortOrder){ return request('/subjects/'+encodeURIComponent(id),jsonOptions('PUT',{name:name,sort_order:sortOrder||0})); };
  API.deleteSubject = function(id){ return request('/subjects/'+encodeURIComponent(id),{method:'DELETE'}); };
  API.topics = function(subjectId){ return request('/subjects/'+encodeURIComponent(subjectId)+'/topics'); };
  API.createTopic = function(subjectId, name, sortOrder){ return request('/subjects/'+encodeURIComponent(subjectId)+'/topics',jsonOptions('POST',{name:name,sort_order:sortOrder||0})); };
  API.updateTopic = function(subjectId, id, name, sortOrder){ return request('/subjects/'+encodeURIComponent(subjectId)+'/topics/'+encodeURIComponent(id),jsonOptions('PUT',{name:name,sort_order:sortOrder||0})); };
  API.deleteTopic = function(subjectId, id){ return request('/subjects/'+encodeURIComponent(subjectId)+'/topics/'+encodeURIComponent(id),{method:'DELETE'}); };
  API.questions = function(subjectId, topicId){ var path='/subjects/'+encodeURIComponent(subjectId)+'/questions'; if(topicId) path+='?topic_id='+encodeURIComponent(topicId); return request(path); };
  API.question = function(id){ return request('/questions/'+encodeURIComponent(id)); };
  API.saveQuestion = function(body){ return request('/questions',jsonOptions('POST',body)); };
  API.updateQuestion = function(id, body){ return request('/questions/'+encodeURIComponent(id),jsonOptions('PUT',body)); };
  API.archiveQuestion = function(id){ return request('/questions/'+encodeURIComponent(id),{method:'DELETE'}); };
  API.materials = function(){ return request('/materials'); };
  API.getMaterial = function(id){ return request('/materials/'+encodeURIComponent(id)); };
  API.saveMaterial = function(id, body){ return request('/materials/'+encodeURIComponent(id),jsonOptions('PUT',body)); };
  API.mindmaps = function(){ return request('/ai/mindmaps'); };
  API.mindmap = function(id){ return request('/ai/mindmaps/'+encodeURIComponent(id)); };
  API.createMindmap = function(body){ return request('/ai/mindmaps',jsonOptions('POST',body)); };
  API.updateMindmap = function(id, body){ return request('/ai/mindmaps/'+encodeURIComponent(id),jsonOptions('PUT',body)); };
  API.deleteMindmap = function(id, expectedRevision){
    var options = {method:'DELETE'};
    if(expectedRevision != null) options = jsonOptions('DELETE',{expected_revision:expectedRevision});
    return request('/ai/mindmaps/'+encodeURIComponent(id),options);
  };
  API.questionSets = function(){ return request('/question-sets'); };
  API.deleteQuestionSet = function(id){ return request('/question-sets/'+encodeURIComponent(id),{method:'DELETE'}); };
  API.startPractice = function(questionSetId){ return request('/practice-sessions',jsonOptions('POST',{question_set_id:questionSetId})); };
  API.loadPractice = function(id){ return request('/practice-sessions/'+encodeURIComponent(id)); };
  API.saveAnswer = function(sessionId,itemId,answer){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/answers/'+encodeURIComponent(itemId),jsonOptions('PUT',{selected_answer:answer||null})); };
  API.saveDraft = function(sessionId,itemId,draft){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/drafts/'+encodeURIComponent(itemId),jsonOptions('PUT',{draft:draft})); };
  API.savePracticeState = function(sessionId, status, elapsedSeconds){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/state',jsonOptions('PUT',{status:status,elapsed_seconds:Math.max(0,Math.floor(elapsedSeconds||0))})); };
  API.submitPractice = function(sessionId,elapsedSeconds,answers){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/submit',jsonOptions('POST',{elapsed_seconds:elapsedSeconds,answers:answers||[]})); };
  API.restoreUnanswered = function(sessionId){ return request('/practice-sessions/'+encodeURIComponent(sessionId)+'/restore-unanswered',jsonOptions('POST',{})); };
  API.records = function(limit, offset){ return request('/records?limit='+(limit||15)+'&offset='+(offset||0)); };
  API.record = function(id){ return request('/records/'+encodeURIComponent(id)); };
  API.progress = function(){ return request('/progress'); };
  // AI 出题：启动用长超时（start 本身很快返回，超时兜底防网关挂起）；轮询/取消用普通请求。
  API.generationStart = function(body){
    var opts = jsonOptions('POST', body||{});
    opts.timeout = 30000;
    return request('/ai/generation/start', opts);
  };
  API.generationStatus = function(taskId){ return request('/ai/generation/tasks/'+encodeURIComponent(taskId)); };
  API.generationTasks = function(){ return request('/ai/generation/tasks'); };
  API.generationCancel = function(taskId){ return request('/ai/generation/cancel/'+encodeURIComponent(taskId),{method:'POST'}); };
  API.generationRetry = function(taskId){ return request('/ai/generation/tasks/'+encodeURIComponent(taskId)+'/retry',jsonOptions('POST',{})); };
  API.topicQuestionSummary = function(topicId){ return request('/ai/topics/'+encodeURIComponent(topicId)+'/question-summary'); };
  API.answerEditTarget = function(questionNumber){ return request('/answer-edits/latest?question_number='+encodeURIComponent(questionNumber)); };
  API.verifyLatestAnswer = function(body){ return request('/answer-edits/latest/verify',jsonOptions('POST',body)); };
  API.fixLatestAnswer = function(body){ return request('/answer-edits/latest/fix',jsonOptions('POST',body)); };
  API.llmConfig = function(){ return request('/ai/llm/config'); };
  API.llmSelect = function(provider, model){ return request('/ai/llm/config', jsonOptions('POST', {provider:provider, model:model})); };
  API.wrongAnswers = function(limit){ return request('/ai/wrong-answers/latest?limit=' + (limit || 40)); };
  API.weakPoints = function(subjectId){
    var path='/weak-points';
    if(subjectId) path+='?subject_id='+encodeURIComponent(subjectId);
    return request(path);
  };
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
