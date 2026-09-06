// quiz 答题引擎
(function(){
/* ---- 统一状态管理 ---- */
var QuizState = {
  questions: [],          // 题目数组
  subject: '',            // 当前科目
  totalQuestions: 0,      // 总题数
  userAnswers: {},        // 用户作答: qid → 'A'
  currentQuestionIndex: 0,// 当前题号索引
  timerHandle: null,      // 计时器句柄
  isPaused: false,        // 暂停状态
  isHistoryMode: false,   // 是否历史回顾模式
  timeLimit: 0,           // 限时（秒）
  remainingSeconds: 0,    // 剩余秒数
  timerStarted: false,    // 计时器是否已启动
  archivedFile: '',       // 归档后的记录 ID
  sessionId: '',
  startedAt: 0,
  setId: '',
  savedElapsedSeconds: 0,
  resumeToUnanswered: false
};

/* 状态操作方法集 */
var SM = {
  reset: function(){
    QuizState.questions = [];
    QuizState.subject = '';
    QuizState.totalQuestions = 0;
    QuizState.userAnswers = {};
    QuizState.currentQuestionIndex = 0;
    QuizState.timerHandle = null;
    QuizState.isPaused = false;
    QuizState.isHistoryMode = false;
    QuizState.timeLimit = 0;
    QuizState.remainingSeconds = 0;
    QuizState.timerStarted = false;
    QuizState.archivedFile = '';
    QuizState.sessionId = '';
    QuizState.startedAt = 0;
    QuizState.setId = '';
    QuizState.savedElapsedSeconds = 0;
    QuizState.resumeToUnanswered = false;
  },
  load: function(data){
    QuizState.questions = data.questions || [];
    QuizState.subject = data.subject || '未命名';
    QuizState.sessionId = data.sessionId || '';
    QuizState.startedAt = data.startedAt || Date.now();
    QuizState.setId = data.setId || '';
    QuizState.totalQuestions = QuizState.questions.length;
    QuizState.userAnswers = {};
    QuizState.timeLimit = data.timeLimit || calculateTimeLimit(QuizState.subject, QuizState.questions);
    QuizState.savedElapsedSeconds = Math.max(0, Math.floor(data.elapsedSeconds || 0));
    QuizState.resumeToUnanswered = data.resumeToUnanswered === true;
    QuizState.remainingSeconds = Math.max(0, QuizState.timeLimit - QuizState.savedElapsedSeconds);
    var hasOk = QuizState.questions.some(function(q){ return q.ok === true || q.ok === false; });
    QuizState.isHistoryMode = hasOk;
    // Both active sessions and completed records may carry `my`.
    // The old condition restored it only in history mode, making successfully
    // persisted live answers look like they had vanished after reopening.
    QuizState.questions.forEach(function(q,i){ if(q.my) QuizState.userAnswers[i] = q.my; });
    QuizState.currentQuestionIndex = 0;
  },
  ans: function(i,v){ if(v) QuizState.userAnswers[i] = v; else delete QuizState.userAnswers[i]; },
  getAns: function(i){ return QuizState.userAnswers[i]||''; },
  setIdx: function(i){ QuizState.currentQuestionIndex = Math.max(0,Math.min(i,QuizState.totalQuestions-1)); },
  startTimer: function(){
    if(QuizState.timerStarted || QuizState.isHistoryMode) return;
    QuizState.timerStarted = true;
  },
  togglePause: function(){
    if(QuizState.isHistoryMode) return QuizState.isPaused;
    QuizState.isPaused = !QuizState.isPaused;
    return QuizState.isPaused;
  },
  resetTimer: function(){
    if(QuizState.timerHandle){ clearInterval(QuizState.timerHandle); QuizState.timerHandle = null; }
    QuizState.remainingSeconds = QuizState.timeLimit;
    QuizState.isPaused = false; QuizState.timerStarted = false;
  },
  tick: function(){
    if(QuizState.isPaused || !QuizState.questions.length) return false;
    QuizState.remainingSeconds--;
    if(QuizState.remainingSeconds < 0) QuizState.remainingSeconds = 0;
    return QuizState.remainingSeconds <= 0;
  },
  stopTimer: function(){
    if(QuizState.timerHandle){ clearInterval(QuizState.timerHandle); QuizState.timerHandle = null; }
    QuizState.isPaused = false;
  },
  answered: function(){ return Object.keys(QuizState.userAnswers).length; }
};

/* ---- DOM 引用 ---- */
var $quizArea, $qContainer;
var $sidePanel, $numGrid, $progressBar, $prFill, $prText;
var $submitBtn, $pauseBtn, $quizTimer, $timerWrap;
var $sheetSubmitBtn, $sheetPauseBtn, $sheetTimer, $sheetStatus;
var $resultOverlay, $resultIcon, $resultScore, $resultDetail, $resultStats, $resultActions;
var $cbox, $fileInput, $quizStatus;

function initQuizRefs(){
  $quizArea = $('quizArea');
  $qContainer = $('qContainer');
  $sidePanel = $('sidePanel');
  $numGrid = $('numGrid');
  $progressBar = $('progressBar');
  $prFill = $('prFill');
  $prText = $('prText');
  $submitBtn = $('submitBtn');
  $pauseBtn = $('pauseBtn');
  $quizTimer = $('quizTimer');
  $timerWrap = $('timerWrap');
  $resultOverlay = $('resultOverlay');
  $resultIcon = $('resultIcon');
  $resultScore = $('resultScore');
  $resultDetail = $('resultDetail');
  $resultStats = $('resultStats');
  $resultActions = $('resultActions');
  $cbox = $('cbox');
  $fileInput = $('fileInput');
  $quizStatus = $('quizStatus');
  $sheetSubmitBtn = $('quizNumSheetSubmitBtn');
  $sheetPauseBtn = $('quizNumSheetPauseBtn');
  $sheetTimer = $('quizNumSheetTimer');
  $sheetStatus = $('quizNumSheetStatus');
}

/* ---- 时长预算：按真卷节奏等比例换算，供整卷限时与单题建议用时共用 ---- */
function examQuestionCountFor(subject){
  // 数学1 120 分钟 / 60 题；公共科目 120 分钟 / 110 题。
  return /数学|高等数学|线性代数|概率/.test(String(subject||'')) ? 60 : 110;
}
function timeDifficultyFactor(){
  // 权重就是难度：1=基础、2=常规、3=提高；在同一套题里按 0.8 / 1 / 1.4 倍分配。
  return {1:0.8, 2:1, 3:1.4};
}
function timeBudget(subject, questions){
  var list = questions || [];
  var examQuestionCount = examQuestionCountFor(subject);
  // 整套总时长固定为相应真卷题量下的等比例时长。
  var targetSeconds = list.length * 7200 / examQuestionCount;
  var difficultyFactor = timeDifficultyFactor();
  var factorTotal = list.reduce(function(total, question){
    return total + (difficultyFactor[question.weight] || difficultyFactor[1]);
  }, 0);
  return { examQuestionCount: examQuestionCount, targetSeconds: targetSeconds, factorTotal: factorTotal };
}

function calculateTimeLimit(subject, questions){
  return Math.max(1, Math.round(timeBudget(subject, questions).targetSeconds));
}

function questionTimeSeconds(question){
  var budget = timeBudget(QuizState.subject, QuizState.questions);
  var difficultyFactor = timeDifficultyFactor();
  return Math.round(budget.targetSeconds * (difficultyFactor[question.weight] || difficultyFactor[1]) / Math.max(1, budget.factorTotal));
}

function elapsedSeconds(){
  return Math.max(0, QuizState.timeLimit - QuizState.remainingSeconds);
}

function persistPracticeState(status, keepalive){
  if(!QuizState.sessionId || QuizState.isHistoryMode || !window.PracticeAPI) return Promise.resolve();
  return PracticeAPI.savePracticeState(QuizState.sessionId, status, elapsedSeconds(), keepalive).catch(function(error){
    console.warn('保存答题进度失败', error);
  });
}

function setPausedUI(paused){
  document.body.classList.toggle('quiz-paused', paused);
  if($submitBtn) $submitBtn.disabled = paused;
  if($sheetSubmitBtn) $sheetSubmitBtn.disabled = paused;
  if($sheetPauseBtn){
    $sheetPauseBtn.setAttribute('aria-label', paused ? '继续' : '暂停');
    $sheetPauseBtn.title = paused ? '继续' : '暂停/继续';
  }
  if($sheetTimer) $sheetTimer.className = 'quiz-num-sheet-timer' + (paused ? ' paused' : '');
  document.querySelectorAll('#qContainer button, #qContainer input, #qContainer select, #qContainer textarea, #draftOverlay button').forEach(function(control){
    control.disabled = paused;
    control.setAttribute('aria-disabled', paused ? 'true' : 'false');
  });
}

/* ================================================================
   计时器（倒计时，仅作答模式使用）
   ================================================================ */
function renderTimerUI(){
  var m = Math.floor(QuizState.remainingSeconds / 60), s = QuizState.remainingSeconds % 60;
  var text = QuizState.timeLimit ? pad(m)+':'+pad(s) : '--:--';
  if($quizTimer) $quizTimer.textContent = text;
  if($sheetTimer) $sheetTimer.textContent = text;
  if($quizTimer) $quizTimer.className = 'tm' + (QuizState.remainingSeconds <= 0 ? ' danger' : '');
}

function startTimer(){
  SM.startTimer();
  renderTimerUI();
  $timerWrap.classList.toggle('is-hidden', QuizState.isHistoryMode);
  $pauseBtn.classList.remove('is-hidden');
  if(QuizState.timerHandle) clearInterval(QuizState.timerHandle);
  QuizState.timerHandle = setInterval(function(){
    var timeout = SM.tick();
    var m = Math.floor(QuizState.remainingSeconds/60), s = QuizState.remainingSeconds%60;
    $quizTimer.textContent = pad(m)+':'+pad(s);
    if($sheetTimer) $sheetTimer.textContent = $quizTimer.textContent;
    var warn = QuizState.timeLimit > 0 && QuizState.remainingSeconds < QuizState.timeLimit * 0.2;
    var danger = QuizState.remainingSeconds <= 0;
    $quizTimer.className = 'tm' + (danger?' danger':(warn?' warn':''));
    if(danger || timeout){
      $quizTimer.textContent = '00:00';
      autoSubmit();
    }
  }, 1000);
}

function setPauseIcon(paused){
  var use = document.getElementById('pauseIconUse');
  if(use){
    use.setAttribute('href', paused ? '#play' : '#pause');
  }else if($pauseBtn){
    $pauseBtn.textContent = paused ? '▶' : '⏸';
  }
  if($pauseBtn){
    $pauseBtn.setAttribute('aria-label', paused ? '继续' : '暂停');
    $pauseBtn.title = paused ? '继续' : '暂停/继续';
  }
  if($sheetPauseBtn){
    var sheetUse = document.getElementById('quizNumSheetPauseIconUse');
    if(sheetUse) sheetUse.setAttribute('href', paused ? '#play' : '#pause');
    $sheetPauseBtn.setAttribute('aria-label', paused ? '继续' : '暂停');
    $sheetPauseBtn.title = paused ? '继续' : '暂停/继续';
  }
}

function pauseTimer(){
  SM.togglePause();
  setPauseIcon(QuizState.isPaused);
  setPausedUI(QuizState.isPaused);
  persistPracticeState(QuizState.isPaused ? 'paused' : 'in_progress');
}

function resetTimer(){
  SM.resetTimer();
  var m = QuizState.timeLimit ? Math.floor(QuizState.timeLimit/60) : 0;
  var s = QuizState.timeLimit ? QuizState.timeLimit%60 : 0;
  $quizTimer.textContent = QuizState.timeLimit ? pad(m)+':'+pad(s) : '--:--';
  if($sheetTimer) $sheetTimer.textContent = $quizTimer.textContent;
  $quizTimer.className = 'tm';
  setPauseIcon(false);
  if(QuizState.isHistoryMode) $timerWrap.classList.add('is-hidden');
}

/* ---- 打印：统一桌面/手机/WebView 准备与触发 ---- */
function preparePrintLayout(){
  document.documentElement.classList.add('print-ready');
  // 纸面保留右侧作答空白。草稿按原比例缩到这块区域而非被题卡宽度强行压扁。
  document.querySelectorAll('.saved-draft-preview').forEach(function(canvas){
    var nativeWidth=canvas.width||1, nativeHeight=canvas.height||1;
    // 草稿等比缩放到打印页面宽度的 40%，最大不放大超过原始尺寸。
    var sideWidth=Math.round(window.innerWidth*0.40);
    var scale=Math.min(1, sideWidth/nativeWidth);
    canvas.style.setProperty('--print-draft-scale', String(scale));
    canvas.style.width=nativeWidth+'px'; canvas.style.height=nativeHeight+'px';
  });
  document.querySelectorAll('.quiz-img').forEach(function(img){
    try{
      if(typeof img.decode === 'function') img.decode().catch(function(){});
    }catch(_e){}
    img.classList.add('is-hidden');
    void img.offsetHeight;
    img.classList.remove('is-hidden');
  });
  document.querySelectorAll('.katex-display').forEach(function(node){
    node.style.overflow = 'visible';
  });
}
function cleanupPrintLayout(){
  document.documentElement.classList.remove('print-ready');
  document.querySelectorAll('.saved-draft-preview').forEach(function(canvas){canvas.style.removeProperty('--print-draft-scale');});
}
window.addEventListener('beforeprint', preparePrintLayout);
window.addEventListener('afterprint', cleanupPrintLayout);

/* ---- 自动交卷 ---- */
function autoSubmit(){
  SM.stopTimer();
  if(!document.querySelector('.ri')) submitQuiz();
}

/* ================================================================
   加载文件
   ================================================================ */
function loadQuizFile(data){
  SM.load(data);
  document.body.classList.add('quiz-ready');
  document.body.classList.toggle('quiz-history', !!QuizState.isHistoryMode);
  $quizStatus.textContent = QuizState.subject + (QuizState.isHistoryMode?'（回顾模式）':'');
  if($sheetStatus) $sheetStatus.textContent = $quizStatus.textContent;
  if(QuizState.isHistoryMode){
    $progressBar.classList.add('is-hidden');
  } else {
    $progressBar.classList.remove('is-hidden');
  }
  transitionToQuiz();
  startTimer();
}

function transitionToQuiz(){
  $quizArea.classList.add('show');
  var ml = document.getElementById('mainLayout');
  ml.classList.add('ready');
  ml.classList.add('has-sb');
  var needMath = window.PracticeRender && (QuizState.questions||[]).some(function(q){ return PracticeRender.needsMath(q); });
  var after = function(){
    renderAll();
    buildNumGrid();
    if(QuizState.resumeToUnanswered) resumeAtFirstUnanswered();
    updateProgress();
    if(QuizState.isHistoryMode){
      $submitBtn.classList.add('is-hidden');
      $pauseBtn.classList.add('is-hidden');
      $timerWrap.classList.add('is-hidden');
      if($sheetSubmitBtn) $sheetSubmitBtn.classList.add('is-hidden');
      if($sheetPauseBtn) $sheetPauseBtn.classList.add('is-hidden');
      if($sheetTimer) $sheetTimer.classList.add('is-hidden');
      var printBtn = $('printBtn');
      var sheetPrintBtn = $('quizNumSheetPrintBtn');
      if(printBtn) printBtn.classList.remove('is-hidden');
      if(sheetPrintBtn) sheetPrintBtn.classList.remove('is-hidden');
    }
  };
  if(needMath) PracticeRender.ensureKatex().then(after).catch(after);
  else after();
}

/* ---- 答案保存队列 ---- */
var answerSaveQueue = Promise.resolve();
var pendingAnswers = {};
var flushTimer = null;

function queueAnswerSave(sessionItemId, answer){
  if(!QuizState.sessionId) return;
  pendingAnswers[sessionItemId] = answer;
  // Directly call the API after every tap. The promise chain keeps rapid
  // multi-select changes ordered without making the learner wait for a timer.
  flushAnswerSaves();
}

function flushAnswerSaves(){
  if(flushTimer){ clearTimeout(flushTimer); flushTimer = null; }
  var entries = Object.keys(pendingAnswers).map(function(id){
    return {id:id, answer:pendingAnswers[id]};
  });
  pendingAnswers = {};
  if(!entries.length || !QuizState.sessionId) return answerSaveQueue;
  answerSaveQueue = answerSaveQueue.then(function(){
    var chain = Promise.resolve();
    entries.forEach(function(entry){
      chain = chain.then(function(){
        return PracticeAPI.saveAnswer(QuizState.sessionId, entry.id, entry.answer || null);
      });
    });
    return chain;
  }).catch(function(error){
    // 交卷必须知道答案是否真的落库；不能吞掉保存失败后继续交卷。
    console.error(error);
    throw error;
  });
  return answerSaveQueue;
}

var topicNameById = {};

function isInternalId(value){
  if(value == null) return true;
  var text = String(value).trim();
  if(!text) return true;
  if(/^(legacy-)?(topic|question|subject|set|option|session)[-_]/i.test(text)) return true;
  if(/^[0-9a-f]{16,}$/i.test(text)) return true;
  return false;
}

function displayTopicName(raw){
  if(raw == null) return '';
  var text = String(raw).trim();
  if(!text || isInternalId(text)) return topicNameById[text] || '';
  return text;
}

function cacheTopicNamesFromProgress(progress){
  var subjects = (progress && progress.subjects) || [];
  subjects.forEach(function(subject){
    (subject.topics || []).forEach(function(topic){
      if(topic.topic_id && topic.topic_name) topicNameById[topic.topic_id] = topic.topic_name;
    });
  });
}

/* ---- 选项统一规范化 ---- */
// 解析形如 "A. 内容" 的字符串选项。
function parseOptionString(str){
  var s = String(str == null ? '' : str);
  return { key: s.charAt(0), content: s.slice(3), contentFormat: 'plain' };
}
// 把任意上游选项格式（[‘A. 内容’] 或 [{key,content,content_format}]）统一为 [{key,content,contentFormat}]。
function normalizeOptions(rawOptions){
  var options = Array.isArray(rawOptions) ? rawOptions : [];
  return options.map(function(option){
    if(typeof option === 'string') return parseOptionString(option);
    return {
      key: option.key != null ? option.key : (option.content != null ? option.content.charAt(0) : ''),
      content: option.content != null ? option.content : '',
      contentFormat: option.content_format || 'plain'
    };
  });
}
// 由规范化选项生成 "A. 内容" 文本数组。
function optionsToText(models){
  return (models || []).map(function(opt){ return opt.key + '. ' + opt.content; });
}

function mapPracticeItem(item){
  var options = normalizeOptions(item.options);
  return {
    id: item.session_item_id,
    p: displayTopicName(item.topic_name || item.topic || item.topic_id),
    q: item.stem,
    stemFormat: item.stem_format || 'plain',
    type: item.question_type,
    weight: item.weight || 1,
    plotExpressions: Array.isArray(item.plot_expressions) ? item.plot_expressions : [],
    o: optionsToText(options),
    optionModels: options,
    assets: item.assets || [],
    my: item.selected_answer || null,
    draft: item.draft || null
  };
}

function mapRecordQuestion(question){
  var optionModels = normalizeOptions(Array.isArray(question.options) ? question.options : []);
  var topicLabel = displayTopicName(question.topic_name || question.topic);
  return {
    id: question.session_item_id || question.id,
    p: topicLabel,
    q: question.stem,
    stemFormat: question.stem_format || 'plain',
    type: question.question_type,
    weight: question.weight || 1,
    plotExpressions: Array.isArray(question.plot_expressions) ? question.plot_expressions : [],
    o: optionsToText(optionModels),
    optionModels: optionModels,
    assets: question.assets || [],
    a: question.correct_answer,
    e: question.explanation,
    explanationFormat: question.explanation_format || 'plain',
    my: question.selected_answer,
    ok: question.result === 'correct' ? true : question.result === 'wrong' ? false : null,
    draft: question.draft || null
  };
}

/* ---- URL 参数加载（回顾/入口） ---- */
function loadFromURL(){
  var params = new URLSearchParams(window.location.search);
  var setId = params.get('set');
  var recordId = params.get('record');
  var sessionIdParam = params.get('session');
  if(sessionIdParam){
    $quizStatus.textContent='加载中..';
    var sessionTimer = setTimeout(function(){ if($qContainer) $qContainer.innerHTML = skeletonHtml('quiz'); }, SKELETON_DELAY_MS);
    Promise.all([
      PracticeAPI.loadPractice(sessionIdParam),
      PracticeAPI.subjects().catch(function(){ return {subjects:[]}; })
    ]).then(function(results){
      clearTimeout(sessionTimer);
      var practice=results[0].practice;
      var questions=practice.items.map(mapPracticeItem);
      var subject=(results[1]&&results[1].subjects||[]).length ? '' : '自由练习';
      loadQuizFile({
        subject: subject || '自由练习',
        questions: questions,
        sessionId: practice.session_id || sessionIdParam,
        startedAt: Date.now(),
        setId: setId || '',
        elapsedSeconds: practice.elapsed_seconds || 0
      });
      if((practice.elapsed_seconds||0) > 0) persistPracticeState('in_progress');
    }).catch(function(error){ clearTimeout(sessionTimer); showLoadError(error); });
    return true;
  }
  if(setId){
    $quizStatus.textContent='加载中..';
    var setSkeletonTimer = setTimeout(function(){ if($qContainer) $qContainer.innerHTML = skeletonHtml('quiz'); }, SKELETON_DELAY_MS);
    // 题目本身才是进入答题页的必要条件；题集列表只是补充标题，不能阻塞答题。
    // 手机 WebView 偶发卡住列表请求时，原来的 Promise.all 会让页面永久停在“加载中”。
    var setInfoPromise = PracticeAPI.questionSets().catch(function(){ return {question_sets:[]}; });
    PracticeAPI.startPractice(setId).then(function(practiceResult){
      clearTimeout(setSkeletonTimer);
      var practice=practiceResult.practice;
      if(!practice || !Array.isArray(practice.items) || !practice.items.length){
        throw new Error('题集没有可加载的题目');
      }
      var questions=practice.items.map(mapPracticeItem);
      // 先显示题目，标题稍后用题集列表补齐；列表接口不再卡住答题页。
      loadQuizFile({subject:'未分类',questions:questions,sessionId:practice.session_id,startedAt:Date.now(),setId:setId,elapsedSeconds:practice.elapsed_seconds||0,resumeToUnanswered:params.get('resume') === 'unanswered'});
      if((practice.elapsed_seconds||0) > 0) persistPracticeState('in_progress');
      setInfoPromise.then(function(setInfo){
        var set=(setInfo.question_sets||[]).find(function(item){ return item.id===setId; })||{};
        if(set.subject_name||set.title){
          QuizState.subject=set.subject_name||set.title;
          if($quizStatus && !QuizState.isHistoryMode) $quizStatus.textContent=QuizState.subject;
        }
      });
    }).catch(function(error){ clearTimeout(setSkeletonTimer); showLoadError(error); });
    return true;
  }
  if(recordId){
    $quizStatus.textContent='加载中..';
    var recordSkeletonTimer = setTimeout(function(){ if($qContainer) $qContainer.innerHTML = skeletonHtml('quiz'); }, SKELETON_DELAY_MS);
    Promise.all([
      PracticeAPI.record(recordId),
      PracticeAPI.progress().catch(function(){ return {subjects:[]}; })
    ]).then(function(results){
      clearTimeout(recordSkeletonTimer);
      cacheTopicNamesFromProgress(results[1]);
      var record=results[0].record;
      var questions=record.questions.map(mapRecordQuestion);
      // 历史记录仍需保留原会话 ID：草稿和正常答题页共用同一保存接口。
      loadQuizFile({subject:record.summary.subject_name||'未分类',questions:questions,sessionId:record.summary.session_id||recordId});
    }).catch(function(error){ clearTimeout(recordSkeletonTimer); showLoadError(error); });
    return true;
  }
  if(params.has('submitted') && !setId && !recordId){
    window.location.replace('records.html');
    return true;
  }
  return false;
}

function showLoadError(error){
  var layout=document.getElementById('mainLayout');
  if(layout) layout.classList.add('ready');
  var msg = String(error && error.message || error || '加载失败');
  $quizStatus.textContent='加载失败: '+msg;
  var deadSet = /题集不存在|尚未就绪/.test(msg);
  if(deadSet){
    // 交卷后题集已删：勿停在死页，给明确出口
    if($qContainer) $qContainer.innerHTML=
      '<div class="error-state">'+escapeHtml(msg)+
      ' <button type="button" class="btn btno" data-action="leave-to-records">返回答题记录</button></div>';
    document.body.classList.add('quiz-history');
    QuizState.isHistoryMode = true;
    return;
  }
  if($qContainer) $qContainer.innerHTML='<div class="error-state">'+escapeHtml(msg)+'</div>';
}

/* ================================================================
   渲染题目
   ================================================================ */
function weightLabel(w){
  if(!w) return '';
  if(w === 1) return '<span class="qs qs-weight" title="权重 1 · 基础">基础</span>';
  if(w === 2) return '<span class="qs qs-weight" title="权重 2 · 常规">常规</span>';
  if(w === 3) return '<span class="qs qs-weight" title="权重 3 · 提高">提高</span>';
  return '<span class="qs qs-weight" title="权重 '+w+'">权重'+w+'</span>';
}

function verifyLatestQuestion(index, button){
  var q = QuizState.questions[index];
  if(!q) return;
  var number = index + 1;
  button.disabled = true;
  button.textContent = '核实中…';
  PracticeAPI.verifyLatestAnswer({question_number:number}).then(function(data){
    var v = data || {};
    var answer = v.database_answer || '未设置';
    var selected = v.selected_answer || '未作答';
    var message = '第 '+number+' 题核实完成\n题库答案：'+answer+'\n你的作答：'+selected;
    if(v.reviewed_answer) message += '\n复核答案：'+v.reviewed_answer;
    message += v.selection_matches_database ? '\n结论：当前判定一致。' : '\n结论：当前作答与题库答案不一致。';
    window.alert(message);
  }).catch(function(error){ window.alert('核实失败：'+(error.message||error));
  }).finally(function(){ button.disabled = false; button.textContent = '核实答案'; });
}

function historyStatusHtml(q, my){
  if(q.ok === true) return '<span class="myl s myl-ok">正确</span>';
  if(q.ok === false){
    var mine = my ? escapeHtml(my) : '未答';
    return '<span class="myl s myl-bad">你的答案 '+mine+' · 正确 '+escapeHtml(q.a||'—')+'</span>';
  }
  if(q.a) return '<span class="myl s myl-miss">未作答 · 正确 '+escapeHtml(q.a)+'</span>';
  return '';
}

function explanationBlockHtml(q, my, isCorrect, isWrong, HIST_MODE, render){
  if(!q.e) return '';
  return '<div class="ex'+(isWrong?' we':'')+(isCorrect?' okx':'')+(HIST_MODE?' s':'')+'"><div><div class="ex-body">'+render.renderContent(q.e, q.explanationFormat||'plain')+'</div></div></div>';
}

/* ---- 图片HTML渲染辅助 ---- */
function renderImgHTML(img){
  var arr = Array.isArray(img) ? img : [img];
  return arr.map(function(src){
    return '<img class="quiz-img" src="'+PracticeRender.escapeHtml(src)+'" data-lightbox-src="'+PracticeRender.escapeHtml(src)+'" />';
  }).join('');
}

function renderAll(options){
  options=options||{};
  var restoreScroll=options.restoreScroll ? window.scrollY : null;
  var h = '';
  var Q = QuizState.questions, ua = QuizState.userAnswers, HIST_MODE = QuizState.isHistoryMode;
  var render = window.PracticeRender || {renderContent:function(t){return escapeHtml(t);},renderAssets:function(){return '';},assetList:function(){return [];}};
  Q.forEach(function(q, i){
    var qn = i+1;
    var tags = [];
    if(q.type){
      var typeLabels = {single_choice:'单选题', multiple_choice:'多选题', true_false:'判断题'};
      tags.push('<span class="qs qs-type">'+(typeLabels[q.type]||escapeHtml(String(q.type)))+'</span>');
    }
    var topicName = displayTopicName(q.p);
    if(topicName) tags.push('<span class="qs qs-topic">'+escapeHtml(topicName)+'</span>');
    if(q.weight) tags.push(weightLabel(q.weight)+'<span class="qs qs-time" title="按本题难度换算的建议用时">约'+Math.max(1,Math.ceil(questionTimeSeconds(q)/10)*10)+'秒</span>');
    if(q.tags&&q.tags.length) q.tags.forEach(function(t){
      var label = displayTopicName(t);
      if(label) tags.push('<span class="qs qs-extra">'+escapeHtml(label)+'</span>');
    });
    var my = ua[i]||'';
    var isCorrect = HIST_MODE && q.ok===true;
    var isWrong = HIST_MODE && q.ok===false;
    var correctKeys = String(q.a||'').split(',').map(function(v){ return v.trim(); }).filter(Boolean);
    var hasPlot = Array.isArray(q.plotExpressions) && q.plotExpressions.some(function(value){ return typeof value === 'string' && value.trim(); });
    var draftTool='<button type="button" class="draft-stem-btn'+(q.draft&&q.draft.strokes&&q.draft.strokes.length?' has-draft':'')+'" data-action="open-draft" data-question-index="'+i+'" aria-label="本题草稿" title="本题草稿">✎</button>';
    var stemTools = draftTool+(hasPlot?'<button type="button" class="plot-stem-btn" data-action="open-function-plot" data-question-index="'+i+'" aria-label="预览函数图" title="函数图预览"><span class="plot-stem-symbol" aria-hidden="true">ƒ</span></button>':'')+
      (HIST_MODE?'<button type="button" class="copy-stem-btn" data-action="copy-stem" data-question-index="'+i+'" aria-label="复制题干" title="复制题干"><svg aria-hidden="true"><use href="#clipboard"/></svg></button>':'')+
      (HIST_MODE?'<button type="button" class="answer-verify-btn" data-action="verify-answer" data-question-index="'+i+'" aria-label="核实答案">核实答案</button>':'');
    h += '<div class="qc'+(isCorrect?' ct':'')+(isWrong?' wr':'')+'" data-i="'+i+'" style="--quiz-i:'+Math.min(i,7)+'">';
    h += '<div class="draft-write-area">';
    h += '<div class="qh"><span class="qt">'+qn+'</span>'+
      (HIST_MODE?'<span class="qa-print">'+escapeHtml(q.a||'')+'</span>':'')+
      tags.join('')+
      '<span class="question-tag-tools">'+stemTools+'</span>'+
      (HIST_MODE ? historyStatusHtml(q, my) : '')+'</div>';
    h += '<div class="question-stem-row"><div class="qst" dir="auto">'+render.renderContent(q.q||'', q.stemFormat||'plain')+'</div></div>';
    h += render.renderAssets(render.assetList(q.assets, 'stem'));
    if(q.img) h += '<div class="quiz-img-wrap">'+renderImgHTML(q.img)+'</div>';
    h += '<div class="opts" data-q="'+i+'">';
    var optionModels = q.optionModels || normalizeOptions(q.o);
    optionModels.forEach(function(option){
      var k=option.key, txt=option.content;
      var selectedKeys=my.split(',').map(function(value){ return value.trim(); }).filter(Boolean);
      var sel=selectedKeys.indexOf(k)>=0, oc='opt';
      var isKeyCorrect = correctKeys.indexOf(k)>=0;
      if(HIST_MODE){
        if(sel && isKeyCorrect) oc+=' sl oc ds';
        else if(sel && !isKeyCorrect) oc+=' ow ds';
        else if(!sel && isKeyCorrect) oc+=' oc ds';
        else oc+=' ds';
      } else if(sel) oc+=' sl';
      h += '<div class="'+oc+'" data-v="'+k+'"><span class="ok-c">'+k+'</span><span class="ot">'+render.renderContent(txt, option.contentFormat||'plain')+'</span></div>';
      h += render.renderAssets(render.assetList(q.assets, 'option', k));
    });
    if(q.oimgs){
      var imgHtml = '';
      Object.keys(q.oimgs).forEach(function(k){
        imgHtml += '<div class="quiz-opt-img-row"><span class="quiz-opt-img-label">'+k+'</span>'+renderImgHTML(q.oimgs[k])+'</div>';
      });
      if(imgHtml) h += '<div class="quiz-opt-imgs">'+imgHtml+'</div>';
    }
    h += '</div>';
    h += '</div>';
    h += explanationBlockHtml(q, my, isCorrect, isWrong, HIST_MODE, render);
    h += render.renderAssets(render.assetList(q.assets, 'explanation'));
    if(q.eimg) h += '<div class="quiz-img-wrap ex-img">'+renderImgHTML(q.eimg)+'</div>';
    h += '</div>';
  });
  $qContainer.innerHTML = h||'<div style="padding:30px;text-align:center;color:var(--faint)">无题目数据</div>';
  renderSavedDraftPreviews();
  var scroller = quizScroller();
  if(restoreScroll != null) scroller.scrollTo(0,restoreScroll);
  else scroller.scrollTo(0,0);
}

/* ---- 图片灯箱 ---- */
function openImgLightbox(src){
  var lb = document.getElementById('imgLightbox');
  if(!lb){
    lb = document.createElement('div');
    lb.id = 'imgLightbox';
    lb.className = 'img-lightbox';
    lb.innerHTML = '<img />';
    lb.addEventListener('click', function(){ lb.classList.remove('s'); document.body.style.overflow=''; });
    document.body.appendChild(lb);
  }
  lb.querySelector('img').src = src;
  lb.classList.add('s');
  document.body.style.overflow = 'hidden';
}
window.openImgLightbox = openImgLightbox;

/* ---- 选项选择 ---- */
$('quizArea')&&document.addEventListener('click',function(e){
  var opt=e.target.closest('.opt:not(.ds)');
  if(!opt || QuizState.isPaused) return;
  var qc=opt.closest('.qc'); if(!qc) return;
  var qi=parseInt(qc.dataset.i); if(isNaN(qi)) return;
  var kv=opt.dataset.v; if(!kv||QuizState.isHistoryMode) return;
  var multiple=QuizState.questions[qi].type==='multiple_choice';
  var values=(SM.getAns(qi)||'').split(',').map(function(value){ return value.trim(); }).filter(Boolean);
  if(multiple){
    var valueIndex=values.indexOf(kv);
    if(valueIndex>=0) values.splice(valueIndex,1); else values.push(kv);
    values.sort();
  } else {
    values=opt.classList.contains('sl')?[]:[kv];
    qc.querySelectorAll('.opt.sl').forEach(function(el){ el.classList.remove('sl'); });
  }
  opt.classList.toggle('sl',values.indexOf(kv)>=0);
  var selectedValue=values.join(',');
  SM.ans(qi,selectedValue);
  queueAnswerSave(QuizState.questions[qi].id, selectedValue||null);
  updateNumGrid();
  updateProgress();
});

/* ---- 题号网格 ---- */
function numButtonClass(i){
  var Q = QuizState.questions, ua = QuizState.userAnswers, HIST_MODE = QuizState.isHistoryMode;
  var cl = '';
  if(HIST_MODE) cl = Q[i].ok===true?'ct':(Q[i].ok===false?'wr':'');
  else if(ua[i]) cl = 'ct';
  return cl;
}

function fillNumButtons(container){
  if(!container) return;
  var h = '';
  for(var i=0;i<QuizState.questions.length;i++){
    h += '<button type="button" class="sbi '+numButtonClass(i)+'" data-i="'+i+'">'+(i+1)+'</button>';
  }
  container.innerHTML = h;
}

function syncNumButtons(container){
  if(!container) return;
  container.querySelectorAll('.sbi').forEach(function(b){
    var i = parseInt(b.dataset.i, 10);
    if(isNaN(i)) return;
    b.className = 'sbi '+numButtonClass(i);
  });
}

function buildNumGrid(){
  fillNumButtons($numGrid);
  fillNumButtons($('quizNumSheetGrid'));
  updateNumFab();
}

function updateNumGrid(){
  syncNumButtons($numGrid);
  syncNumButtons($('quizNumSheetGrid'));
  updateNumFab();
}

function updateNumFab(){
  var fabCount = $('quizNumFabCount');
  var sheetMeta = $('quizNumSheetMeta');
  var ans = SM.answered();
  var total = QuizState.totalQuestions || 0;
  var text = ans + '/' + total;
  if(fabCount) fabCount.textContent = text;
  if(sheetMeta) sheetMeta.textContent = text + (QuizState.isHistoryMode ? ' · 回顾' : ' · 作答');
}

function openNumSheet(){
  var sheet = $('quizNumSheet');
  if(!sheet) return;
  updateNumGrid();
  sheet.classList.add('open');
  sheet.setAttribute('aria-hidden', 'false');
  document.body.style.overflow = 'hidden';
}

function closeNumSheet(){
  var sheet = $('quizNumSheet');
  if(!sheet) return;
  sheet.classList.remove('open');
  sheet.setAttribute('aria-hidden', 'true');
  if(!$('resultOverlay') || !$('resultOverlay').classList.contains('s')){
    document.body.style.overflow = '';
  }
}

/* ---- 题号/侧栏 ---- */
document.addEventListener('click',function(e){
  var sbi=e.target.closest('.sbi');
  if(sbi){
    if(QuizState.isPaused) return;
    var i=parseInt(sbi.dataset.i);
    if(!isNaN(i)){
      var fromSheet = !!sbi.closest('#quizNumSheetGrid');
      if(fromSheet) closeNumSheet();
      // 先解除抽屉的滚动锁定，再定位到目标题目。
      if(fromSheet){
        window.requestAnimationFrame(function(){ scrollToQuestion(i); });
      }else{
        scrollToQuestion(i);
      }
    }
    return;
  }
  if(e.target.closest('#quizNumFab')){ openNumSheet(); return; }
  if(e.target.closest('#quizNumSheetClose') || e.target.closest('#quizNumSheetBg')){ closeNumSheet(); return; }
});

function quizStickyOffset(){
  // 答题页已取消顶栏，只需避开顶部进度条。
  var progress = 0;
  if($progressBar && !$progressBar.classList.contains('is-hidden') && getComputedStyle($progressBar).display !== 'none'){
    progress = $progressBar.getBoundingClientRect().height || 0;
  }
  return progress + 12;
}

function quizScroller(){
  // 移动端题面恢复为页面自然滚动；桌面端仍使用 .mn 独立滚动。
  if(window.matchMedia && window.matchMedia('(max-width: 760px)').matches) return window;
  return document.querySelector('body.quiz-page .mn') || window;
}

function scrollToQuestion(i, behavior){
  SM.setIdx(i);
  var qc=$qContainer.querySelector('.qc[data-i="'+QuizState.currentQuestionIndex+'"]');
  if(qc){
    var scroller=quizScroller();
    var rect=qc.getBoundingClientRect();
    var scrollerTop=scroller === window ? 0 : scroller.getBoundingClientRect().top;
    var currentTop=scroller === window ? window.pageYOffset : scroller.scrollTop;
    var offset=currentTop + rect.top - scrollerTop - quizStickyOffset();
    scroller.scrollTo({top:Math.max(0, offset),behavior:behavior || 'smooth'});
  }
  updateNumGrid();
  updateProgress();
}

function firstUnansweredIndex(){
  for(var i=0;i<QuizState.questions.length;i++){
    if(!QuizState.userAnswers[i]) return i;
  }
  return -1;
}

function resumeAtFirstUnanswered(){
  var index=firstUnansweredIndex();
  if(index < 0) return;
  // renderAll 已完成布局后再定位，避免题卡尚未插入导致定位失效。
  window.requestAnimationFrame(function(){
    window.requestAnimationFrame(function(){ scrollToQuestion(index, 'auto'); });
  });
}

/* ---- 单题手写草稿（仅显式保存写库） ---- */
var DraftState={index:-1,strokes:[],active:null,eraser:false,canvas:null,ctx:null,resizeObserver:null,coordWidth:0,coordHeight:0,saving:false,scrollFrame:0,pointers:[],multitouch:false};
var DRAFT_PEN_WIDTH=2, DRAFT_ERASER_WIDTH=18;
function draftOverlay(){ return $('draftOverlay'); }
function drawDraft(){
  var ctx=DraftState.ctx, canvas=DraftState.canvas; if(!ctx||!canvas) return;
  ctx.clearRect(0,0,canvas.width,canvas.height); ctx.lineCap='round'; ctx.lineJoin='round';
  // 笔迹按当前可书写区的实际尺寸绘制；预览与编辑共用同一坐标系，切换时不会跳动。
  var coordWidth=canvas.width, coordHeight=canvas.height;
  DraftState.strokes.forEach(function(s){
    var points=s.points||[]; if(points.length<2) return;
    ctx.globalCompositeOperation=s.eraser?'destination-out':'source-over';
    ctx.strokeStyle=s.eraser?'rgba(0,0,0,1)':'#1677ff'; ctx.lineWidth=s.eraser?DRAFT_ERASER_WIDTH:DRAFT_PEN_WIDTH;
    ctx.beginPath(); ctx.moveTo(points[0][0]*coordWidth,points[0][1]*coordHeight);
    for(var j=1;j<points.length;j++) ctx.lineTo(points[j][0]*coordWidth,points[j][1]*coordHeight);
    ctx.stroke();
  });
  ctx.globalCompositeOperation='source-over';
}
function draftWriteArea(card){ return card && card.querySelector('.draft-write-area'); }
function draftWritableHeight(card){
  var area=draftWriteArea(card);
  return Math.max(1,area ? area.clientHeight : card.clientHeight);
}
function draftPreviewHost(card){ return draftWriteArea(card)||card; }
function resizeDraftCanvas(){
  var c=DraftState.canvas;
  var card=$qContainer && $qContainer.querySelector('.qc[data-i="'+DraftState.index+'"]');
  if(!c||!card) return;
  var writeArea=draftWriteArea(card), area=(writeArea||card).getBoundingClientRect();
  // 草稿只覆盖题干和选项，解析区不参与高度计算，避免笔迹被纵向拉伸。
  var width=Math.max(1,(writeArea||card).clientWidth), height=draftWritableHeight(card);
  c.width=width; c.height=height;
  // 草稿层打开时已挂到实际滚动容器 .mn 内。画布坐标改为容器内容坐标，
  // 浏览器滚动时会原生带着它移动，无需逐帧重绘。
  var scroller=quizScroller();
  var scrollerRect=scroller === window ? null : scroller.getBoundingClientRect();
  var scrollLeft=scroller === window ? window.scrollX : scroller.scrollLeft;
  var scrollTop=scroller === window ? window.scrollY : scroller.scrollTop;
  c.style.left=(area.left-(scrollerRect ? scrollerRect.left : 0)+scrollLeft)+'px';
  c.style.top=(area.top-(scrollerRect ? scrollerRect.top : 0)+scrollTop)+'px';
  c.style.width=width+'px'; c.style.height=height+'px';
  var toolbar=$('draftToolbar');
  if(toolbar){
    toolbar.style.left=(area.right-10-(scrollerRect ? scrollerRect.left : 0)+scrollLeft)+'px';
    toolbar.style.top=(area.top+10-(scrollerRect ? scrollerRect.top : 0)+scrollTop)+'px';
  }
  DraftState.ctx=c.getContext('2d'); drawDraft();
}
function openDraft(i){
  if(i<0||!QuizState.questions[i]) return;
  setTimeout(function(){
    DraftState.index=i; DraftState.strokes=JSON.parse(JSON.stringify((QuizState.questions[i].draft||{}).strokes||[]));
    setDraftTool(false);
    var card=$qContainer.querySelector('.qc[data-i="'+i+'"]'); if(card) card.classList.add('drafting');
    // 历史记录与作答页共用同一套草稿编辑器；历史模式只锁定选项作答，不锁定草稿。
    var overlay=draftOverlay(); DraftState.canvas=$('draftCanvas'); overlay.classList.remove('readonly');
    // 草稿层必须和题卡位于同一滚动容器；否则 .mn 滚动只能靠 JS 逐帧搬动画布，必然掉帧。
    var scroller=quizScroller();
    if(scroller !== window && overlay.parentNode !== scroller) scroller.appendChild(overlay);
    overlay.classList.add('open'); overlay.setAttribute('aria-hidden','false');
    // 编辑画布与展示预览均以当前可书写区为坐标系，解析区不参与。
    var writeArea=draftWriteArea(card);
    DraftState.coordWidth=Math.max(1,writeArea ? writeArea.clientWidth : 1);
    DraftState.coordHeight=card ? draftWritableHeight(card) : 1;
    resizeDraftCanvas();
    // 菜单栏收缩会改变题卡宽度，但不会触发 window.resize。持续跟随题卡尺寸，
    // 让画布直接重绘为新尺寸而不是被 CSS 拉伸。
    if(DraftState.resizeObserver) DraftState.resizeObserver.disconnect();
    if(card && window.ResizeObserver){
      DraftState.resizeObserver=new ResizeObserver(function(){
        if(draftOverlay()&&draftOverlay().classList.contains('open')) resizeDraftCanvas();
      });
      DraftState.resizeObserver.observe(card);
    }
  }, 0);
}
function closeDraft(){
  var o=draftOverlay(); if(o){o.classList.remove('open');o.setAttribute('aria-hidden','true');}
  if($qContainer) $qContainer.querySelectorAll('.qc.drafting').forEach(function(card){card.classList.remove('drafting');});
  if(DraftState.resizeObserver){DraftState.resizeObserver.disconnect();DraftState.resizeObserver=null;}
  if(DraftState.scrollFrame){cancelAnimationFrame(DraftState.scrollFrame);DraftState.scrollFrame=0;}
  DraftState.coordWidth=0; DraftState.coordHeight=0;
  DraftState.active=null; DraftState.pointers=[]; DraftState.multitouch=false; DraftState.saving=false;
}
function setDraftTool(eraser){
  DraftState.eraser=!!eraser;
  var overlay=draftOverlay(); if(!overlay) return;
  document.querySelectorAll('#draftToolbar [data-action="draft-pen"],#draftToolbar [data-action="draft-eraser"]').forEach(function(button){
    button.classList.toggle('active', button.getAttribute('data-action') === (DraftState.eraser?'draft-eraser':'draft-pen'));
  });
}
function pointFromEvent(e){
  var r=DraftState.canvas.getBoundingClientRect(), p=e.touches?e.touches[0]:e;
  // 相对可书写区保存，展示和编辑都按同一比例还原。
  return [(p.clientX-r.left)/r.width,(p.clientY-r.top)/r.height];
}
function bindDraftCanvas(){
  var c=$('draftCanvas'); if(!c||c.dataset.bound) return; c.dataset.bound='1';
  function hasPointer(id){ return DraftState.pointers.indexOf(id)>=0; }
  function addPointer(id){ if(!hasPointer(id)) DraftState.pointers.push(id); }
  function removePointer(id){ var i=DraftState.pointers.indexOf(id); if(i>=0) DraftState.pointers.splice(i,1); }
  function cancelActiveStroke(){
    if(DraftState.active){
      var i=DraftState.strokes.indexOf(DraftState.active);
      if(i>=0) DraftState.strokes.splice(i,1);
    }
    DraftState.active=null;
    drawDraft();
  }
  function start(e){
    e.preventDefault();
    var id=e.pointerId;
    if(hasPointer(id)) return;
    if(DraftState.pointers.length>0){
      // 第二个触点意味着用户正在滑动/缩放或发生掌根误触：取消当前笔画，
      // 并保持禁写，直到所有触点离开，避免留下半截线。
      addPointer(id);
      DraftState.multitouch=true;
      cancelActiveStroke();
      return;
    }
    addPointer(id);
    DraftState.multitouch=false;
    DraftState.active={eraser:DraftState.eraser,points:[pointFromEvent(e)]};
    DraftState.strokes.push(DraftState.active);
  }
  function move(e){
    if(DraftState.multitouch || !DraftState.active || !hasPointer(e.pointerId)) return;
    e.preventDefault();
    DraftState.active.points.push(pointFromEvent(e));
    drawDraft();
  }
  function end(e){
    removePointer(e.pointerId);
    if(DraftState.pointers.length===0){
      DraftState.active=null;
      DraftState.multitouch=false;
    }
  }
  c.addEventListener('pointerdown',start); c.addEventListener('pointermove',move); c.addEventListener('pointerup',end); c.addEventListener('pointercancel',end);
  window.addEventListener('resize',function(){ if(draftOverlay()&&draftOverlay().classList.contains('open')) resizeDraftCanvas(); });
}
function drawDraftOnCanvas(canvas,draft){
  var ctx=canvas.getContext('2d'); ctx.clearRect(0,0,canvas.width,canvas.height);
  ctx.lineCap='round'; ctx.lineJoin='round';
  // 历史草稿也按当前可书写区重绘，保证和开启后的编辑画布完全一致。
  var coordWidth=canvas.width, coordHeight=canvas.height;
  ((draft&&draft.strokes)||[]).forEach(function(s){
    var points=s.points||[]; if(points.length<2) return;
    ctx.globalCompositeOperation=s.eraser?'destination-out':'source-over';
    ctx.strokeStyle=s.eraser?'rgba(0,0,0,1)':'#1677ff'; ctx.lineWidth=s.eraser?DRAFT_ERASER_WIDTH:DRAFT_PEN_WIDTH;
    ctx.beginPath(); ctx.moveTo(points[0][0]*coordWidth,points[0][1]*coordHeight);
    for(var j=1;j<points.length;j++) ctx.lineTo(points[j][0]*coordWidth,points[j][1]*coordHeight);
    ctx.stroke();
  });
  ctx.globalCompositeOperation='source-over';
}
function renderSavedDraftPreviews(){
  if(!$qContainer) return;
  QuizState.questions.forEach(function(question,index){
    var draft=question.draft;
    if(!draft||!Array.isArray(draft.strokes)||!draft.strokes.length) return;
    var card=$qContainer.querySelector('.qc[data-i="'+index+'"]'); if(!card) return;
    var canvas=document.createElement('canvas');
    // 展示预览与编辑画布都严格使用当前可书写区的尺寸，避免两者切换时笔迹跳动。
    var area=draftWriteArea(card);
    var width=Math.max(1,area ? area.clientWidth : card.clientWidth), height=draftWritableHeight(card);
    canvas.className='saved-draft-preview'; canvas.width=width; canvas.height=height;
    canvas.style.width=width+'px'; canvas.style.height=height+'px';
    draftPreviewHost(card).appendChild(canvas); drawDraftOnCanvas(canvas,draft);
  });
}
function refreshSavedDraftPreview(index){
  if(!$qContainer) return;
  var question=QuizState.questions[index];
  var card=$qContainer.querySelector('.qc[data-i="'+index+'"]'); if(!card||!question) return;
  card.querySelectorAll('.saved-draft-preview').forEach(function(canvas){canvas.remove();});
  var draft=question.draft;
  if(!draft||!Array.isArray(draft.strokes)||!draft.strokes.length) return;
  var area=draftWriteArea(card);
  var width=Math.max(1,area ? area.clientWidth : card.clientWidth), height=draftWritableHeight(card);
  var canvas=document.createElement('canvas');
  canvas.className='saved-draft-preview'; canvas.width=width; canvas.height=height;
  canvas.style.width=width+'px'; canvas.style.height=height+'px';
  draftPreviewHost(card).appendChild(canvas); drawDraftOnCanvas(canvas,draft);
}
function saveDraft(){
  var i=DraftState.index, q=QuizState.questions[i]; if(!q||DraftState.saving)return;
  DraftState.saving=true;
  var draft={version:3,coord_width:DraftState.coordWidth,coord_height:DraftState.coordHeight,strokes:DraftState.strokes};
  var scroller=quizScroller();
  var scrollTop=scroller === window ? window.scrollY : scroller.scrollTop;
  PracticeAPI.saveDraft(QuizState.sessionId,q.id,draft).then(function(){
    // 只更新当前题的草稿预览，不整页 renderAll，避免保存时页面闪动/跳回。
    q.draft=draft;
    closeDraft();
    refreshSavedDraftPreview(i);
    if(scroller === window) window.scrollTo({top:scrollTop,behavior:'instant'});
    else scroller.scrollTop=scrollTop;
  }).catch(function(err){
    DraftState.saving=false;
    alert('草稿保存失败：'+err.message);
  });
}
function followDraftWhileScrolling(){
  if(!draftOverlay()||!draftOverlay().classList.contains('open')||DraftState.saving) return;
  if(DraftState.scrollFrame) return;
  DraftState.scrollFrame=requestAnimationFrame(function(){
    DraftState.scrollFrame=0;
    var card=$qContainer && $qContainer.querySelector('.qc[data-i="'+DraftState.index+'"][class~="drafting"]');
    if(!card) return;
    // 草稿层和题卡均在 .mn 内，滚动由浏览器原生合成，不在滚动帧重绘画布。
    var rect=card.getBoundingClientRect();
    var scroller=quizScroller();
    var viewportTop=scroller === window ? 0 : scroller.getBoundingClientRect().top;
    var viewportBottom=scroller === window ? window.innerHeight : scroller.getBoundingClientRect().bottom;
    // 整题离开实际滚动区时，自动保存并退出草稿。
    if(rect.bottom<=viewportTop || rect.top>=viewportBottom){ saveDraft(); return; }
  });
}
window.addEventListener('scroll',followDraftWhileScrolling,{passive:true});
// 滚动只检查题目是否离开可视区；不再在滚动帧重绘画布。
var quizScrollContainer=document.querySelector('body.quiz-page .mn');
if(quizScrollContainer) quizScrollContainer.addEventListener('scroll',followDraftWhileScrolling,{passive:true});
window.addEventListener('resize',function(){if(draftOverlay()&&draftOverlay().classList.contains('open'))resizeDraftCanvas();});

function updateProgress(){
  var ans = SM.answered();
  $prText.innerHTML='<b>'+ans+'</b> / '+QuizState.totalQuestions+' · '+(QuizState.isHistoryMode?'回顾':'作答');
  $prFill.style.transform='scaleX('+(QuizState.totalQuestions?ans/QuizState.totalQuestions:0)+')';
  updateNumFab();
}

/* ================================================================
   交卷 / 评分（加权总分）
   ================================================================ */

function gotoWrong(){
  if(!QuizState.archivedFile) return;
  // 整页跳到回顾，replace 掉当前（含已删题集）历史项
  window.location.replace(
    'quiz.html?record='+encodeURIComponent(QuizState.archivedFile)+'&from=records'
  );
}

function stripSetFromHistory(){
  try{
    var u = new URL(window.location.href);
    if(!u.searchParams.has('set')) return;
    u.searchParams.delete('set');
    if(QuizState.sessionId) u.searchParams.set('submitted', QuizState.sessionId);
    history.replaceState({quizSubmitted:1}, '', u.pathname + u.search + u.hash);
  }catch(_e){}
}

/* 启用弹窗按钮（归档完成后调用） */
function enableResultButtons(){
  $resultActions.innerHTML =
    '<button type="button" class="btn btnp" data-action="goto-wrong">查看错题</button>'+
    '<a href="records.html" class="btn btno">返回答题记录</a>';
}
window.enableResultButtons = enableResultButtons;

function showSubmitResult(result){
  var total=result.answered_count;
  var percentage=safePct(result.correct_count,total);
  $resultIcon.className='ri '+(percentage>=60?'g':'b');
  $resultIcon.textContent=percentage>=60?'✓':'✗';
  $resultScore.innerHTML=percentage+'<span class="u">%</span>';
  $resultDetail.textContent=gradeLabel(percentage);
  $resultStats.innerHTML='<div>正确<b class="sg">'+result.correct_count+'</b></div><div>错误<b class="sr">'+result.wrong_count+'</b></div><div>未答<b style="color:var(--faint)">'+result.unanswered_count+'</b></div><div>共计<b>'+total+'</b></div>';
  $resultOverlay.classList.add('s');
  document.body.style.overflow='hidden';
}

function verifyArchivedRecord(sessionId){
  return PracticeAPI.record(sessionId).then(function(data){
    var record=data && data.record;
    var summary=record && record.summary;
    var questions=record && record.questions;
    if(!summary || summary.session_id!==sessionId){
      throw new Error('归档记录校验失败：会话不匹配');
    }
    if(!Array.isArray(questions) || questions.length===0){
      throw new Error('归档记录校验失败：题目快照为空');
    }
    return data;
  });
}

function submitQuiz(){
  if(QuizState.isPaused) return;
  SM.stopTimer();
  $submitBtn.classList.add('is-hidden'); $pauseBtn.classList.add('is-hidden');
  if($sheetSubmitBtn) $sheetSubmitBtn.classList.add('is-hidden');
  if($sheetPauseBtn) $sheetPauseBtn.classList.add('is-hidden');
  if(QuizState.sessionId){
    var sessionId=QuizState.sessionId;
    var setId=QuizState.setId;
    var elapsed=elapsedSeconds();
    $resultActions.innerHTML='<button class="btn btnp" disabled style="opacity:.5;cursor:default">提交中...</button>';
    // 只提交当前明确作答的题目；未作答题不发送 null，交给后端继续使用已落库草稿。
    var submittedAnswers=QuizState.questions.reduce(function(list,question,index){
      var answer=QuizState.userAnswers[index];
      if(answer) list.push({session_item_id:question.id,selected_answer:answer});
      return list;
    },[]);
    flushAnswerSaves().then(function(){
      return PracticeAPI.submitPractice(sessionId,elapsed,submittedAnswers);
    }).then(function(data){
      if(!data || !data.result) throw new Error('交卷响应缺少成绩');
      showSubmitResult(data.result);
      $resultActions.innerHTML='<button class="btn btnp" disabled style="opacity:.5;cursor:default">校验归档...</button>';
      return verifyArchivedRecord(sessionId).then(function(){
        return {result:data.result, verified:true};
      }, function(verifyError){
        var err=new Error('成绩已提交，但归档校验失败：'+(verifyError&&verifyError.message?verifyError.message:verifyError));
        err.submitted=true;
        err.result=data.result;
        throw err;
      });
    }).then(function(){
      QuizState.archivedFile=sessionId;
      stripSetFromHistory();
      if(!setId){
        enableResultButtons();
        return null;
      }
      $resultActions.innerHTML='<button class="btn btnp" disabled style="opacity:.5;cursor:default">清理题集...</button>';
      return PracticeAPI.deleteQuestionSet(setId).then(function(){
        QuizState.setId='';
        enableResultButtons();
      }).catch(function(error){
        enableResultButtons();
        alert('成绩已归档，但题集删除失败，可稍后在题库手动删除：'+error.message);
      });
    }).catch(function(error){
      if(error && error.submitted){
        QuizState.archivedFile=sessionId;
        enableResultButtons();
        alert(error.message+'\n题集未删除，请先到「答题记录」确认后再手动删题集。');
        return;
      }
      alert('交卷失败：'+(error&&error.message?error.message:error)+'\n题集未删除。');
      $submitBtn.classList.remove('is-hidden');
      $pauseBtn.classList.remove('is-hidden');
      if($sheetSubmitBtn) $sheetSubmitBtn.classList.remove('is-hidden');
      if($sheetPauseBtn) $sheetPauseBtn.classList.remove('is-hidden');
      $resultOverlay.classList.remove('s');
      document.body.style.overflow='';
    });
    return;
  }
  alert('当前练习未由后端创建，无法交卷');
  $submitBtn.classList.remove('is-hidden');
  $pauseBtn.classList.remove('is-hidden');
  if($sheetSubmitBtn) $sheetSubmitBtn.classList.remove('is-hidden');
  if($sheetPauseBtn) $sheetPauseBtn.classList.remove('is-hidden');
}

/* ---- 打印：先铺开全文布局，再调系统/浏览器打印（WebView 常不吃 @media print） ---- */
function printQuiz(){
  var title = document.title || '答题记录';
  if(window.AndroidApp && typeof AndroidApp.printPage === 'function'){
    AndroidApp.printPage(title);
    return;
  }
  preparePrintLayout();
  var finished = false;
  function done(){
    if(finished) return;
    finished = true;
    cleanupPrintLayout();
  }
  window.addEventListener('afterprint', done, {once:true});
  setTimeout(done, 60000);
  requestAnimationFrame(function(){
    requestAnimationFrame(function(){
      setTimeout(function(){
        try{ window.print(); }catch(_e){ done(); }
      }, 50);
    });
  });
}
function prepareNativePrintLayout(){
  preparePrintLayout();
  void document.documentElement.offsetHeight;
}
window.printQuiz = printQuiz;
window.prepareNativePrintLayout = prepareNativePrintLayout;
/* ---- 尾调用 ---- */

/* ================================================================
   初始化
   ================================================================ */
(function init(){
  initQuizRefs();
  if(!$quizArea) return;
  // Canvas lives in the static page shell, so bind it once at startup.
  // Previously this was never called: the overlay opened but never received pen/touch events.
  bindDraftCanvas();
  // 主题切换由 utils.js 的 applyTheme() 统一处理，此处不重复绑定
  if($submitBtn) $submitBtn.onclick = submitQuiz;
  if($pauseBtn) $pauseBtn.onclick = pauseTimer;
  if($sheetSubmitBtn) $sheetSubmitBtn.onclick = submitQuiz;
  if($sheetPauseBtn) $sheetPauseBtn.onclick = pauseTimer;
  var sheetPrintBtn = $('quizNumSheetPrintBtn');
  if(sheetPrintBtn) sheetPrintBtn.onclick = printQuiz;
  window.addEventListener('pagehide', function(){
    if(!QuizState.isPaused && !QuizState.isHistoryMode) persistPracticeState('paused');
  });
  if(!window.location.search){
    $('printBtn').classList.add('is-hidden');
    if($('quizNumSheetPrintBtn')) $('quizNumSheetPrintBtn').classList.add('is-hidden');
  }

  if(loadFromURL()) return;

  // 如果没有任何入口方式，仍可等待拖拽
})();

function copyQuestionStem(index, button){
  var question = QuizState.questions[index];
  if(!question) return;
  var text = String(question.q || '');
  var options = question.optionModels || normalizeOptions(question.o);
  if(options && options.length){
    text += '\n\n' + options.map(function(opt){
      return opt.key + '. ' + opt.content;
    }).join('\n');
  }
  if(!text) return;
  function copied(){
    button.classList.add('copied');
    var label = button.querySelector('span');
    if(label) label.textContent = '已复制';
    window.setTimeout(function(){
      button.classList.remove('copied');
      if(label) label.textContent = '复制';
    }, 1600);
  }
  if(navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(copied).catch(function(){ fallbackCopy(text, copied); });
  }else fallbackCopy(text, copied);
}

function fallbackCopy(text, done){
  var input = document.createElement('textarea');
  input.value = text;
  input.setAttribute('readonly', '');
  input.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
  document.body.appendChild(input);
  input.select();
  try { if(document.execCommand('copy')) done(); } finally { document.body.removeChild(input); }
}

/* ---- 题干函数图：仅规则提取，不使用 AI ---- */
var activePlotQuestionIndex = -1;

function normalizePlotExpression(raw){
  var value = String(raw || '')
    .replace(/<[^>]*>/g, ' ')
    .replace(/[＝﹦]/g, '=')
    .replace(/[×·]/g, '*').replace(/÷/g, '/')
    .replace(/[（]/g, '(').replace(/[）]/g, ')')
    .replace(/[，。；;、：:！？?]/g, ' ')
    .replace(/[−–—]/g, '-')
    .replace(/\$+/g, '')
    .replace(/\\left|\\right|\\displaystyle|\\text\s*\{[^}]*\}/g, '')
    .replace(/\\(sin|cos|tan|log|ln|exp)/gi, '$1')
    .replace(/\\pi/gi, 'pi')
    .replace(/√\s*\(?\s*([^\s)]+)\s*\)?/g, 'sqrt($1)')
    .replace(/\\sqrt\s*\{([^{}]+)\}/g, 'sqrt($1)')
    .replace(/\\d?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}/g, '(($1)/($2))')
    .replace(/\|\s*([^|]+?)\s*\|/g, 'abs($1)')
    .replace(/\\ne\b/g, '!=')
    .replace(/[²]/g, '^2').replace(/[³]/g, '^3')
    .replace(/\^\s*\{([^{}]+)\}/g, '^($1)')
    .replace(/[\s\u00a0]+/g, ' ').trim();
  // 等式后紧跟中文题干时，中文字符开始即为表达式边界。
  value = value.replace(/[\u4e00-\u9fff].*$/, '').replace(/[。；;，、：:！？?].*$/, '').trim();
  // 绘图库要求三角函数使用括号；兼容题干常见的 sin x、\\sin{x}、sin²x 写法。
  value = value
    .replace(/\b(asin|acos|atan|sinh|cosh|tanh|sin|cos|tan|sqrt|abs|log|ln|exp)\s*\{\s*([^{}]+?)\s*\}/gi, '$1($2)')
    .replace(/\b(sin|cos|tan)\s*\^\s*(\d+)\s*\(?\s*([xX])\s*\)?/gi, '($1($3)^$2)')
    .replace(/\b(asin|acos|atan|sinh|cosh|tanh|sin|cos|tan|sqrt|abs|log|ln|exp)\s+([xX])\b/gi, '$1($2)');
  // function-plot 使用 log，题干中的 ln 统一转为 log；补齐 2x、)x 等省略乘号。
  value = value.replace(/\bln\s*\(/gi, 'log(');
  return value.replace(/([0-9)])\s*([xX])\b/g, '$1*$2');
}

function isSafePlotExpression(expression){
  if(!expression || expression.length > 180) return false;
  if(!/[xX]/.test(expression)) return false;
  // 白名单只允许数学表达式字符与常用函数名，避免把题干自然语言误送进绘图库。
  if(!/^[0-9xX+\-*/^().,\s_a-zA-Z]+$/.test(expression)) return false;
  var words = expression.match(/[a-zA-Z_]+/g) || [];
  return words.every(function(word){
    return /^(x|sin|cos|tan|asin|acos|atan|sinh|cosh|tanh|sqrt|abs|log|ln|exp|floor|ceil|pi|e)$/i.test(word);
  });
}

function extractFunctionExpressions(stem){
  var text = String(stem || '')
    .replace(/<[^>]*>/g, ' ')
    .replace(/\$([^$]+)\$/g, '$1')
    .replace(/\\\(([^]+?)\\\)/g, '$1');
  // 只匹配明确的 y=、f(x)=、g(x)= 等写法；不会从描述文字推导函数。
  // 先按等号切段，再由规范化与白名单决定是否可绘制，避免 LaTex 分式被正则提前截断。
  var matcher = /\b(?:y|f|g|h)\s*(?:\(\s*x\s*\))?\s*[=＝﹦]\s*/gi;
  var found = [], match;
  while((match = matcher.exec(text))){
    var tail = text.slice(matcher.lastIndex);
    var next = tail.search(/(?:\s+(?:且|并且|其中|若|则|当|在|求|为|的|有|满足)\b|[。；;，、！？?]|[（(]\s*(?:\$?\s*x\s*\\ne|x\s*!=))/);
    var expression = normalizePlotExpression(next >= 0 ? tail.slice(0, next) : tail);
    if(isSafePlotExpression(expression) && found.indexOf(expression) < 0) found.push(expression);
  }
  return found.slice(0, 5);
}

function plotRow(value){
  var item = document.createElement('div');
  item.className = 'function-plot-row';
  item.innerHTML = '<input class="function-plot-input" type="text" inputmode="text" autocomplete="off" spellcheck="false" aria-label="函数表达式" placeholder="例如：x^2 - 2*x + 1">'+
    '<button type="button" class="function-plot-remove" aria-label="删除此函数">×</button>';
  var input = item.querySelector('input');
  input.value = value || '';
  // 实时渲染：输入停顿即出图；回车仍可立即强制绘制。
  input.addEventListener('input', scheduleQuizFunctionPlot);
  input.addEventListener('keydown', function(event){ if(event.key === 'Enter'){ event.preventDefault(); drawQuizFunctionPlot(); } });
  item.querySelector('button').addEventListener('click', function(){
    var list = $('quizFunctionList');
    if(list.children.length > 1) item.remove(); else input.value = '';
    scheduleQuizFunctionPlot();
  });
  return item;
}

function plotExpressions(){
  var list = $('quizFunctionList');
  if(!list) return [];
  return Array.prototype.slice.call(list.querySelectorAll('input')).map(function(input){ return normalizePlotExpression(input.value); }).filter(Boolean);
}

/* 弹窗里的区间控件：留空即用服务端默认 -5..5。 */
function plotDrawOptions(){
  var xMin = $('quizPlotXMin'), xMax = $('quizPlotXMax'), logY = $('quizPlotLogY');
  return {
    xMin: xMin ? xMin.value.trim() : '',
    xMax: xMax ? xMax.value.trim() : '',
    logY: !!(logY && logY.checked),
    heightMin: 280, heightMax: 460, heightWeight: 0.48
  };
}

function drawQuizFunctionPlot(){
  var graph = $('quizFunctionGraph'), error = $('quizFunctionError');
  if(!graph || !error) return;
  // 出图在后端（GET /plot/function），这里只负责把返回的图像放进弹窗。
  if(window.QuizFunctionPlot){
    QuizFunctionPlot.draw(graph, error, plotExpressions(), plotDrawOptions());
  } else {
    graph.innerHTML = '';
    error.textContent = '函数绘图组件未加载。';
  }
}

var quizPlotTimer = null;
function scheduleQuizFunctionPlot(){
  // 连续输入合并成一次请求，避免每个按键都打后端。
  if(quizPlotTimer) window.clearTimeout(quizPlotTimer);
  quizPlotTimer = window.setTimeout(function(){ quizPlotTimer = null; drawQuizFunctionPlot(); }, 400);
}

function resetQuizPlotRange(){
  ['quizPlotXMin', 'quizPlotXMax'].forEach(function(id){
    var el = $(id);
    if(el) el.value = '';
  });
  var logY = $('quizPlotLogY');
  if(logY) logY.checked = false;
  drawQuizFunctionPlot();
}

function openFunctionPlot(index){
  var modal = $('functionPlotModal'), list = $('quizFunctionList'), hint = $('functionPlotHint');
  var question = QuizState.questions[index];
  if(!modal || !list || !question) return;
  // 从题号面板内的入口进来时先收起面板，避免两层浮层叠加。
  if(typeof closeNumSheet === 'function') closeNumSheet();
  activePlotQuestionIndex = index;
  var storedExpressions = Array.isArray(question.plotExpressions) ? question.plotExpressions.filter(function(value){ return typeof value === 'string' && value.trim(); }) : [];
  var expressions = storedExpressions.length ? storedExpressions : extractFunctionExpressions(question.q || '');
  list.innerHTML = '';
  if(expressions.length){
    expressions.forEach(function(expression){ list.appendChild(plotRow(expression)); });
    hint.textContent = storedExpressions.length
      ? '已从题目专用字段导入函数；可修改后再绘制。'
      : '旧题未配置函数字段，已按明确的函数等式从题干提取；可修改后再绘制。';
  }else{
    list.appendChild(plotRow(''));
    hint.textContent = '该题未配置可绘制函数。请手动输入；不会从描述文字猜测。';
  }
  modal.classList.add('open'); modal.setAttribute('aria-hidden', 'false'); document.body.style.overflow = 'hidden';
  window.setTimeout(function(){
    var input = list.querySelector('input');
    if(expressions.length) drawQuizFunctionPlot();
    else if(input) input.focus();
  }, 0);
}

function closeFunctionPlot(){
  var modal = $('functionPlotModal');
  if(!modal) return;
  modal.classList.remove('open'); modal.setAttribute('aria-hidden', 'true');
  if(!$('resultOverlay') || !$('resultOverlay').classList.contains('s')) document.body.style.overflow = '';
}

function leaveQuizPage(){
  try{ flushAnswerSaves(); }catch(_e){}
  var params = new URLSearchParams(window.location.search);
  // 回顾/错题/已交卷：一律回答题记录，禁止 history.back 落到已删题集
  var isHist = QuizState.isHistoryMode
    || document.body.classList.contains('quiz-history')
    || params.has('record')
    || params.has('submitted')
    || !!QuizState.archivedFile;
  if(isHist){
    window.location.replace('records.html');
    return;
  }
  // 作答中：回上一页；无历史则回题库
  if(window.history.length > 1){
    window.history.back();
    return;
  }
  window.location.replace('questionbank.html');
}

window.submitQuiz = submitQuiz;
window.gotoWrong = gotoWrong;
window.leaveQuizPage = leaveQuizPage;
window.extractFunctionExpressions = extractFunctionExpressions;
window.addEventListener('keydown', function(event){ if(event.key === 'Escape') closeFunctionPlot(); });

window.addEventListener('pagehide', function(){ flushAnswerSaves(); });
window.addEventListener('beforeunload', function(){ flushAnswerSaves(); });

document.addEventListener('click', function(event){
  var img = event.target.closest('img[data-lightbox-src]');
  if(img){ openImgLightbox(img.getAttribute('data-lightbox-src')); return; }
  var toRec = event.target.closest('[data-action="leave-to-records"]');
  if(toRec){ window.location.replace('records.html'); return; }
  var copyStem = event.target.closest('[data-action="copy-stem"]');
  if(copyStem){ copyQuestionStem(Number(copyStem.dataset.questionIndex), copyStem); return; }
  var openPlot = event.target.closest('[data-action="open-function-plot"]');
  var openDraftBtn = event.target.closest('[data-action="open-draft"]');
  if(openDraftBtn){ event.preventDefault(); openDraft(parseInt(openDraftBtn.dataset.questionIndex,10)); return; }
  if(event.target.closest('[data-action="draft-close"]')){ closeDraft(); return; }
  if(event.target.closest('[data-action="draft-undo"]')){ DraftState.strokes.pop(); drawDraft(); return; }
  if(event.target.closest('[data-action="draft-clear"]')){ DraftState.strokes=[]; drawDraft(); return; }
  if(event.target.closest('[data-action="draft-pen"]')){ setDraftTool(false); return; }
  if(event.target.closest('[data-action="draft-eraser"]')){ setDraftTool(true); return; }
  if(event.target.closest('[data-action="draft-save"]')){ saveDraft(); return; }
  var verifyAnswer = event.target.closest('[data-action="verify-answer"]');
   if(verifyAnswer){ verifyLatestQuestion(Number(verifyAnswer.dataset.questionIndex), verifyAnswer); return; }
   if(openPlot){ openFunctionPlot(Number(openPlot.dataset.questionIndex)); return; }
  if(event.target.closest('[data-action="close-function-plot"]')){ event.preventDefault(); closeFunctionPlot(); return; }
  if(event.target.closest('[data-action="add-plot-function"]')){
    var plotList = $('quizFunctionList');
    if(plotList){ plotList.appendChild(plotRow('')); plotList.lastElementChild.querySelector('input').focus(); }
    return;
  }
  if(event.target.closest('[data-action="draw-plot-function"]')){ drawQuizFunctionPlot(); return; }
  if(event.target.closest('[data-action="reset-plot-view"]')){ resetQuizPlotRange(); return; }
  var plotEntry = event.target.closest('#plotEntryBtn') || event.target.closest('#quizNumSheetPlotBtn');
  if(plotEntry){ openFunctionPlot(QuizState.currentQuestionIndex); return; }
  var wrong = event.target.closest('[data-action="goto-wrong"]');
  if(wrong){ gotoWrong(); return; }
  var printBtn = event.target.closest('#printBtn');
  if(printBtn && typeof printQuiz === 'function'){ printQuiz(); return; }
  var backBtn = event.target.closest('#quizBackBtn');
  if(backBtn){ leaveQuizPage(); }
});

// 区间与对数轴控件：改动即实时重绘。
document.addEventListener('change', function(event){
  if(event.target.closest('#quizPlotXMin, #quizPlotXMax, #quizPlotLogY')) drawQuizFunctionPlot();
});

})();
