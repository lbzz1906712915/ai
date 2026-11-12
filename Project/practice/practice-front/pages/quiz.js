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
  isSubmitting: false,    // 交卷请求已发出，按钮区不再重排
  sessionId: '',
  startedAt: 0,
  setId: '',
  savedElapsedSeconds: 0,
  resumeToUnanswered: false,
  isWrongRecall: false,
  isStudy: false,         // 学习模式（题库「学习」入口）：只读看题，不建会话不写进度
  sessionKind: '',        // 会话来源：'wrong_book' 为错题练习（提前交卷规则不同）
  settleMode: 'deferred', // 结算模式：'immediate' 翻题即结算落库；'deferred' 交卷统一结算
  settled: {},            // 题号 → 已结算的对错（'correct'/'wrong'），即时结算模式用
  revealed: {}            // 题号 → 已揭示正解与解析（判错后定案，不再让用户改选）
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
    QuizState.isWrongRecall = false;
    QuizState.isStudy = false;
    QuizState.sessionKind = '';
    QuizState.settleMode = 'deferred';
    QuizState.settled = {};
    QuizState.revealed = {};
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
    QuizState.isStudy = data.study === true;
    QuizState.sessionKind = data.sessionKind || '';
    QuizState.settleMode = data.settleMode === 'immediate' ? 'immediate' : 'deferred';
    QuizState.settled = {};
    QuizState.revealed = {};
    QuizState.questions.forEach(function(q,i){
      if(q.settled){
        QuizState.settled[i] = q.settled;
        // 恢复的会话要把「这份作答已结算」一并记下来：否则重选同一份答案时
        // 结算函数会认为无事可做直接返回，正解与解析就不会重新画上题卡。
        if(q.my) settledAnswers[i] = q.my;
      }
      // 已结算并揭示过的题（不论对错）：正解、解析照旧带出来，刷新后不再让用户改选。
      // 注意别碰 q.ok：q.ok 一旦有值，下面的 hasOk 会把整页判成回顾态
      // （按钮变成「已是最后一道错题」）。作答态用 revealed 单独记。
      if(q.settled) QuizState.revealed[i] = true;
    });
    QuizState.remainingSeconds = Math.max(0, QuizState.timeLimit - QuizState.savedElapsedSeconds);
    var hasOk = QuizState.questions.some(function(q){ return q.ok === true || q.ok === false; });
    // 学习模式借回顾态排版：正解标绿、解析直出、选项锁死、不计时不交卷。
    QuizState.isHistoryMode = hasOk || QuizState.isStudy;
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
var $numGrid, $prFill, $quizTitle, $plotEntryBtn;
// 顶栏工具胶囊：默认就在草稿编辑态，整组直接被草稿条（#draftTools）顶掉，只在初始化前保留函数图/复制/打印作为兜底。
// 复制、打印两组各一颗（同一时刻只有一组可见），草稿态才不会被整组换掉而消失。
var $barTools, $copyBarBtns, $printBarBtns, $draftTools, $draftSubLabel;
var $submitBtn, $pauseBtn, $quizTimer;
var $prevBtn, $nextBtn;
var $recPanel, $recScrim, $recBtn, $recLabel, $recClose, $recBadge, $recSum, $recStrip, $recFilters, $recRows, $panelMeta;
var $resultOverlay, $resultIcon, $resultScore, $resultDetail, $resultStats, $resultActions;
/* 一屏一题的翻页状态：已作答题目的先后顺序只在本页内存活（库里没有分题时间戳）。 */
var advanceTimer = null;
var answerOrder = [];
var REC_FILTER = { state:'all', topic:'' };

function initQuizRefs(){
  $quizArea = $('quizArea');
  $qContainer = $('qContainer');
  $numGrid = $('numGrid');
  $prFill = $('prFill');
  $quizTitle = $('quizTitle');
  $plotEntryBtn = $('plotEntryBtn');
  $barTools = $('barTools');
  $copyBarBtns = [$('copyBarBtn'), $('copyDraftBtn')].filter(Boolean);
  $printBarBtns = [$('printBarBtn'), $('printDraftBtn')].filter(Boolean);
  $draftTools = $('draftTools');
  $draftSubLabel = $('draftSubLabel');
  $submitBtn = $('submitBtn');
  $pauseBtn = $('pauseBtn');
  $quizTimer = $('quizTimer');
  $prevBtn = $('prevBtn');
  $nextBtn = $('nextBtn');
  $recPanel = $('recPanel');
  $recScrim = $('recScrim');
  $recBtn = $('recBtn');
  $recLabel = $('recLabel');
  $recClose = $('recClose');
  $recBadge = $('recBadge');
  $recSum = $('recSum');
  $recStrip = $('recStrip');
  $recFilters = $('recFilters');
  $recRows = $('recRows');
  $panelMeta = $('panelMeta');
  $resultOverlay = $('resultOverlay');
  $resultIcon = $('resultIcon');
  $resultScore = $('resultScore');
  $resultDetail = $('resultDetail');
  $resultStats = $('resultStats');
  $resultActions = $('resultActions');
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
  if($pauseBtn){
    $pauseBtn.setAttribute('aria-label', paused ? '继续' : '暂停');
    $pauseBtn.title = paused ? '继续' : '暂停/继续';
  }
  document.querySelectorAll('#qContainer button, #qContainer input, #qContainer select, #qContainer textarea, #draftOverlay button, #draftTools button').forEach(function(control){
    control.disabled = paused;
    control.setAttribute('aria-disabled', paused ? 'true' : 'false');
  });
}

/* ================================================================
   计时器（倒计时，仅作答模式使用）
   ================================================================ */
function timerText(){
  var m = Math.floor(QuizState.remainingSeconds / 60), s = QuizState.remainingSeconds % 60;
  return QuizState.timeLimit ? pad(m)+':'+pad(s) : '不限时';
}

function renderTimerUI(){
  if(!$quizTimer) return;
  $quizTimer.textContent = timerText();
  $quizTimer.className = 'tm' + (QuizState.remainingSeconds <= 0 ? ' danger' : '');
}

function startTimer(){
  SM.startTimer();
  renderTimerUI();
  if($pauseBtn) $pauseBtn.classList.toggle('is-hidden', QuizState.isHistoryMode);
  if(QuizState.timerHandle) clearInterval(QuizState.timerHandle);
  // 回顾态没有倒计时：以前这里也起表，倒计时归零会对着已归档会话触发 autoSubmit。
  if(QuizState.isHistoryMode){ QuizState.timerHandle = null; return; }
  QuizState.timerHandle = setInterval(function(){
    var timeout = SM.tick();
    var warn = QuizState.timeLimit > 0 && QuizState.remainingSeconds < QuizState.timeLimit * 0.2;
    var danger = QuizState.remainingSeconds <= 0;
    $quizTimer.textContent = danger ? '00:00' : timerText();
    $quizTimer.className = 'tm' + (danger?' danger':(warn?' warn':''));
    if(danger || timeout) autoSubmit();
  }, 1000);
}

function setPauseIcon(paused){
  if($pauseBtn) $pauseBtn.classList.toggle('paused', paused);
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
}

function pauseTimer(){
  SM.togglePause();
  setPauseIcon(QuizState.isPaused);
  setPausedUI(QuizState.isPaused);
  persistPracticeState(QuizState.isPaused ? 'paused' : 'in_progress');
}

function resetTimer(){
  SM.resetTimer();
  renderTimerUI();
  $quizTimer.className = 'tm';
  setPauseIcon(false);
}

/* ---- 打印：作答页不再有第二套纸面，系统菜单/原生打印也走外面那一张纸。
   beforeprint 只负责在没人挂过纸时补挂同一张；页内按钮走的仍是 PracticeShell.printPaper。 ---- */
window.addEventListener('beforeprint', function(){
  if(PracticeShellReady() && PracticeShell.paperMount) PracticeShell.paperMount(paperHtml);
});
window.addEventListener('afterprint', function(){
  if(PracticeShellReady() && PracticeShell.paperUnmount && !document.documentElement.classList.contains('print-ready')){
    PracticeShell.paperUnmount();
  }
});
function PracticeShellReady(){ return !!(window.PracticeShell && PracticeShell.paperMount); }

/* ---- 自动交卷 ---- */
function autoSubmit(){
  SM.stopTimer();
  if(!document.querySelector('.ri')) submitQuiz();
}

/* ================================================================
   加载文件
   ================================================================ */
/* ---- 错题回忆进度存取（后端接口） ---- */
function wrSaveState(state){
  // keepalive：退出路径（leaveQuizPage/beforeunload）紧跟页面卸载，普通 fetch
  // 会被掐掉导致标记丢失、下次落回旧位置；体积远小于 keepalive 的 64KB 上限。
  PracticeAPI.updateWrongRecallState({mark_read:state.read||[]},{keepalive:true}).catch(function(){});
}
function wrMarkRead(qid){
  if(qid&&window.__wrReviewedIds) window.__wrReviewedIds.add(qid);
}
function loadQuizFile(data){
  SM.load(data);
  // 每次进入一套练习都从完整题目开始，避免上一套练习留下“已答/未答/考点”筛选。
  REC_FILTER.state='all'; REC_FILTER.topic='';
  answerOrder = [];
  QuizState.questions.forEach(function(q,i){ if(QuizState.userAnswers[i]) answerOrder.push(i); });
  document.body.classList.add('quiz-ready');
  document.body.classList.toggle('quiz-history', !!QuizState.isHistoryMode);
  // 学习模式专用类：草稿工具与画布即使被误开也整组不出现（见 quiz.css）。
  document.body.classList.toggle('quiz-study', !!QuizState.isStudy);
  // 顶栏只展示当前题号和题型，不再显示套题类别或难度。
  // 错题回忆时 startIndex 由"第一条未标记"逻辑决定，直接用它初始化 currentQuestionIndex。
  var barIdx = (data.startIndex !== undefined) ? data.startIndex : (QuizState.isHistoryMode ? 0 : firstUnansweredIndex());
  QuizState.currentQuestionIndex = barIdx;
  updateQuizBarQuestion(barIdx);
  transitionToQuiz();
  startTimer();
}

function firstUnansweredIndex(){
  for(var i=0;i<QuizState.questions.length;i++){
    if(!QuizState.userAnswers[i]) return i;
  }
  return 0;
}
function transitionToQuiz(){
  $quizArea.classList.add('show');
  var ml = document.getElementById('mainLayout');
  ml.classList.add('ready');
  var needMath = window.PracticeRender && (QuizState.questions||[]).some(function(q){ return PracticeRender.needsMath(q); });
  var after = function(){
    buildNumGrid();
    buildRecFilters();
    // 题号导航里的题目列表在这里就要铺好：宽屏是常驻左栏，不走 openRecPanel()，
    // 以前只有抽屉打开时才建行，所以默认「全部」选着、下面的题却是空的。
    buildRecRows();
    renderQuestion(QuizState.currentQuestionIndex);
    // 初始题可能是中间的未答题，渲染题卡后再把题号导航同步到当前题。
    updateNumGrid();
    updateNavButtons();
    updateProgress();
    if(QuizState.resumeToUnanswered) resumeAtFirstUnanswered();
    // 默认就在草稿编辑态：手机画布仍为只读预览（pointer-events:none 不拦截滚动），
    // 桌面/平板才有完整书写能力，所以不做布局分支，整页统一进草稿层。
    ensureDraftForCurrent();
    if(QuizState.isHistoryMode){
      $submitBtn.classList.add('is-hidden');
      $pauseBtn.classList.add('is-hidden');
    }
    // 错题回忆模式：显示删除按钮。整颗胶囊（#wrongBookTools）一起显隐——
    // 它不进 #barTools/#draftTools，草稿态把那两组整组藏掉也不会连累它。
    var $wrongBookTools = $('wrongBookTools');
    if($wrongBookTools) $wrongBookTools.classList.toggle('is-hidden', !QuizState.isWrongRecall);
  };
  if(needMath) PracticeRender.ensureKatex().then(after).catch(after);
  else after();
}

/* ---- 答案保存队列 ---- */
var answerSaveQueue = Promise.resolve();
var pendingAnswers = {};
var unsavedItems = {};   // 没落库成功的题：交卷前必须重答，不能带着丢答案往下走
var flushTimer = null;

function queueAnswerSave(sessionItemId, answer){
  if(!QuizState.sessionId) return Promise.resolve();
  pendingAnswers[sessionItemId] = answer;
  // Directly call the API after every tap. The promise chain keeps rapid
  // multi-select changes ordered without making the learner wait for a timer.
  // 返回值就是这次点选的落库结果：翻页要等它 resolve。
  return flushAnswerSaves();
}

function flushAnswerSaves(){
  if(flushTimer){ clearTimeout(flushTimer); flushTimer = null; }
  var entries = Object.keys(pendingAnswers).map(function(id){
    return {id:id, answer:pendingAnswers[id]};
  });
  pendingAnswers = {};
  if(!entries.length || !QuizState.sessionId){
    // 没有新答案时也要如实回答"上一批存上了没有"。
    return Object.keys(unsavedItems).length
      ? Promise.reject(new Error('有答案未成功保存，请重新作答该题'))
      : answerSaveQueue;
  }
  var attempt = answerSaveQueue.then(function(){
    var chain = Promise.resolve();
    entries.forEach(function(entry){
      chain = chain.then(function(){
        return PracticeAPI.saveAnswer(QuizState.sessionId, entry.id, entry.answer || null);
      }).then(function(result){
        delete unsavedItems[entry.id];
        return result;
      }, function(error){
        unsavedItems[entry.id] = true;
        throw error;
      });
    });
    return chain;
  });
  // 队列自身始终恢复到 resolve：一次失败不能让后面的答案再也存不进去。
  // 调用方（翻页 / 交卷）拿到的仍是真实结果，可以据此决定要不要继续。
  answerSaveQueue = attempt.catch(function(){});
  return attempt;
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

/* ---- 错题练习选项乱序：只换屏上的顺序与字母 ----
   落库、判分、草稿、历史记录一律仍用题库原字母（data-v 保持 option.key），
   屏上另按 dispKey 标 A/B/C/D。顺序按 session_item_id 定种：同一会话刷新后
   不变（草稿、已选高亮都对得上），换一套新的错题练习就换一种顺序。 */
function hashStr(s){
  var h = 2166136261 >>> 0;
  for(var i = 0; i < s.length; i++){ h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return h >>> 0;
}
function mulberry32(a){
  return function(){
    a |= 0; a = a + 0x6D2B79F5 | 0;
    var t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}
function shuffleWrongBookOptions(q){
  var models = q.optionModels;
  if(!models || models.length < 2) return;
  var rnd = mulberry32(hashStr(String(q.id || q.q || '')));
  for(var i = models.length - 1; i > 0; i--){
    var j = Math.floor(rnd() * (i + 1));
    var t = models[i]; models[i] = models[j]; models[j] = t;
  }
  // dispKey 是屏上字母，key 仍是题库原字母；origToDisp 供列表/复制等处换算。
  // q.o 兜底的是 data-v 口径（原字母），保持不动。
  q.origToDisp = {};
  models.forEach(function(m, idx){
    m.dispKey = String.fromCharCode(65 + idx);
    q.origToDisp[m.key] = m.dispKey;
  });
}
// 把落库的原字母答案换算成屏上字母（未乱序的题原样返回）。
function displayLetters(q, value){
  if(!q || !q.origToDisp || !value) return value;
  return String(value).split(',').map(function(v){ return q.origToDisp[v.trim()] || v.trim(); })
    .filter(Boolean).sort().join(',');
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
    multiSelectCount: item.question_type === 'multiple_choice' ? Math.max(2, parseInt(item.multi_select_count || 0, 10) || 2) : 0,
    o: optionsToText(options),
    optionModels: options,
    assets: item.assets || [],
    my: item.selected_answer || null,
    settled: item.settled_result || null,
    // 已结算的题揭示正解与解析：接口对已结算的题不论对错都给这两个字段。
    a: item.correct_answer || null,
    e: item.explanation || '',
    explanationFormat: item.explanation_format || 'plain',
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
    multiSelectCount: question.question_type === 'multiple_choice' ? Math.max(2, parseInt(question.multi_select_count || 0, 10) || 2) : 0,
    o: optionsToText(optionModels),
    optionModels: optionModels,
    assets: question.assets || [],
    a: question.correct_answer,
    e: question.explanation,
    explanationFormat: question.explanation_format || 'plain',
    my: question.selected_answer,
    ok: question.result === 'correct' ? true : question.result === 'wrong' ? false : null,
    recordResult: question.result || '',
    draft: question.draft || null
  };
}

/* ---- 学习模式：题集详情原字段 → 答题页题目模型（只读，无会话无草稿无对错） ---- */
function mapStudyQuestion(question){
  var optionModels = normalizeOptions(Array.isArray(question.options) ? question.options : []);
  return {
    id: question.question_id || question.id,
    p: displayTopicName(question.topic_name || question.topic || ''),
    q: question.stem,
    stemFormat: question.stem_format || 'plain',
    type: question.question_type,
    weight: question.weight || 1,
    plotExpressions: Array.isArray(question.plot_expressions) ? question.plot_expressions : [],
    multiSelectCount: question.question_type === 'multiple_choice' ? Math.max(2, parseInt(question.multi_select_count || 0, 10) || 2) : 0,
    o: optionsToText(optionModels),
    optionModels: optionModels,
    assets: question.assets || [],
    a: question.correct_answer,
    e: question.explanation,
    explanationFormat: question.explanation_format || 'plain',
    my: null,
    ok: null,
    draft: null
  };
}
/* 屏上重编字母后，解析里引用原字母的句子（选项 C / 答案为 C / C 项 / A、B、D 组合）
   换成屏上字母——只改显示文本，题库原题的解释一个字不动。
   没乱序（无 origToDisp）时原样返回，记录回顾/错题回忆不受影响。 */
function displayExplanation(q, text){
  var map = q && q.origToDisp;
  if(!map || text == null) return text;
  function swap(letter){ return map[letter] || letter; }
  return String(text)
    .replace(/选项\s*([A-E])/g, function(m, L){ return m.replace(L, swap(L)); })
    .replace(/答案\s*(?:为|是|选)?\s*([A-E])/g, function(m, L){ return m.replace(L, swap(L)); })
    .replace(/([A-E])\s*项/g, function(m, L){ return m.replace(L, swap(L)); })
    .replace(/选\s*([A-E])/g, function(m, L){ return m.replace(L, swap(L)); })
    .replace(/([A-E])(?:\s*[、,，]\s*[A-E])+/g, function(m){ return m.replace(/[A-E]/g, swap); });
}

/* ---- URL 参数加载（回顾/入口） ---- */
function loadFromURL(){
  var params = new URLSearchParams(window.location.search);
  var setId = params.get('set');
  var recordId = params.get('record');
  var sessionIdParam = params.get('session');
  /* 错题回忆模式：直接从错题本 API 取全部错题，导航 1-N。 */
  if(params.has('wrong-recall')){
    $quizTitle.textContent='加载中..';
    var recallSkeleton=setUpSkeleton($qContainer,'quiz');
    Promise.all([
      PracticeAPI.wrongBook(),
      PracticeAPI.wrongRecallState()
    ]).then(function(results){
      recallSkeleton.ready();
      var wb=(results[0]&&results[0].wrong_book)||{};
      var state=results[1]||{};
      var items=Array.isArray(wb.items)?wb.items:[];
      var reviewedIds=new Set(state.reviewed_ids||[]);
      // 构建题目时同步收集已读 ID（从 recall_reviewed_at 字段补充）
      var questions=items.map(function(item){
        var optionModels=normalizeOptions(Array.isArray(item.options)?item.options:[]);
        var qid=item.question_id||item.session_item_id;
        if(item.recall_reviewed_at) reviewedIds.add(qid);
        return{
          id:qid,
          // 原题身份：翻页保存草稿写回原始会话的原始条目（错题本是原题的映射，不建副本）。
          origSessionId:item.session_id||'',
          origItemId:item.session_item_id||'',
          p:item.topic_name||'',
          q:item.stem,
          stemFormat:item.stem_format||'plain',
          type:item.question_type,
          weight:item.weight||1,
          plotExpressions:Array.isArray(item.plot_expressions)?item.plot_expressions:[],
          multiSelectCount:item.question_type==='multiple_choice'?Math.max(2,parseInt(item.multi_select_count||0,10)||2):0,
          o:optionsToText(optionModels),
          optionModels:optionModels,
          assets:item.assets||[],
          a:item.correct_answer,
          e:item.explanation,
          explanationFormat:item.explanation_format||'plain',
          my:item.selected_answer,
          ok:item.result==='correct'?true:(item.result==='wrong'?false:null),
          draft:item.draft||null
        };
      });
      // 进入时跳到第一条未读题；全部已读则从第 1 题开始。
      var startIndex=0;
      for(var si=0;si<questions.length;si++){
        if(!reviewedIds.has(questions[si].id)){ startIndex=si; break; }
      }
      // 到达即标记：落点这道当场算已读并落库。
      // 只在翻页时标记会漏掉"停留过但没翻走"的题——上次退出时停的那道
      // 仍是未标，重进又落回它，看起来就是"跳到最后看过的那道"而不是
      // "没看过的第一题"。
      var arriveQ=questions[startIndex];
      if(arriveQ&&arriveQ.id&&!reviewedIds.has(arriveQ.id)){
        reviewedIds.add(arriveQ.id);
        wrSaveState({read:Array.from(reviewedIds)});
      }
      window.__wrReviewedIds=reviewedIds;
      document.body.classList.add('quiz-history');
      document.body.classList.add('wrong-recall');
      QuizState.isHistoryMode=true;
      QuizState.isWrongRecall=true;
      loadQuizFile({subject:'错题回忆',questions:questions,sessionId:'wrong-recall',elapsedSeconds:0,startIndex:startIndex});
    }).catch(function(error){recallSkeleton.ready();showLoadError(error);});
    return true;
  }
  /* 学习模式（题库卡片「学习」按钮）：quiz.html?set=<id>&study=1。
     只读题集详情，不建练习会话、不写进度；进页按回顾态排版——
     只展示正确选项（标绿、无 ABCD 字母）、解析直出，全程不进草稿层。 */
  if(setId && params.has('study')){
    $quizTitle.textContent='加载中..';
    var studySkeleton = setUpSkeleton($qContainer,'quiz');
    PracticeAPI.questionSetDetail(setId).then(function(result){
      studySkeleton.ready();
      var setInfo = result.question_set || {};
      var raws = Array.isArray(setInfo.questions) ? setInfo.questions : [];
      if(!raws.length) throw new Error('题集没有可加载的题目');
      var questions = raws.map(mapStudyQuestion);
      loadQuizFile({
        subject: setInfo.subject_name || setInfo.title || '',
        questions: questions,
        sessionId: '',
        setId: setId,
        elapsedSeconds: 0,
        study: true
      });
    }).catch(function(error){ studySkeleton.ready(); showLoadError(error); });
    return true;
  }
  if(sessionIdParam){
    $quizTitle.textContent='加载中..';
    var sessionSkeleton = setUpSkeleton($qContainer, 'quiz');
    Promise.all([
      PracticeAPI.loadPractice(sessionIdParam),
      PracticeAPI.subjects().catch(function(){ return {subjects:[]}; })
    ]).then(function(results){
      sessionSkeleton.ready();
      var practice=results[0].practice;
      var questions=practice.items.map(mapPracticeItem);
      // 错题练习：选项顺序打乱（只换屏上顺序与字母，落库/判分仍用题库原字母）。
      // 历史记录、错题回忆、普通练习都不乱序。
      if(practice.kind === 'wrong_book'){
        questions.forEach(shuffleWrongBookOptions);
      }
      var subject=(results[1]&&results[1].subjects||[]).length ? '' : '自由练习';
      loadQuizFile({
        subject: subject || '自由练习',
        questions: questions,
        sessionId: practice.session_id || sessionIdParam,
        startedAt: Date.now(),
        setId: setId || '',
        elapsedSeconds: practice.elapsed_seconds || 0,
        settleMode: practice.settle_mode || 'deferred',
        sessionKind: practice.kind || '',
        resumeToUnanswered: true
      });
      if((practice.elapsed_seconds||0) > 0) persistPracticeState('in_progress');
    }).catch(function(error){ sessionSkeleton.ready(); showLoadError(error); });
    return true;
  }
  if(setId){
    $quizTitle.textContent='加载中..';
    var setSkeleton = setUpSkeleton($qContainer, 'quiz');
    // 题目本身才是进入答题页的必要条件；题集列表只是补充标题，不能阻塞答题。
    // 手机 WebView 偶发卡住列表请求时，原来的 Promise.all 会让页面永久停在“加载中”。
    var setInfoPromise = PracticeAPI.questionSets().catch(function(){ return {question_sets:[]}; });
    // 结算模式是用户设置（后端接口），建会话前先取回来：一套练习从头到尾一个口径。
    PracticeSettings.load().then(function(){
      return PracticeAPI.startPractice(setId, PracticeSettings.settleMode);
    }).then(function(practiceResult){
      setSkeleton.ready();
      var practice=practiceResult.practice;
      if(!practice || !Array.isArray(practice.items) || !practice.items.length){
        throw new Error('题集没有可加载的题目');
      }
      var questions=practice.items.map(mapPracticeItem);
      // 先显示题目，标题稍后用题集列表补齐；列表接口不再卡住答题页。
      loadQuizFile({subject:'未分类',questions:questions,sessionId:practice.session_id,startedAt:Date.now(),setId:setId,elapsedSeconds:practice.elapsed_seconds||0,settleMode:practice.settle_mode||'deferred',resumeToUnanswered:true});
      if((practice.elapsed_seconds||0) > 0) persistPracticeState('in_progress');
      setInfoPromise.then(function(setInfo){
        var set=(setInfo.question_sets||[]).find(function(item){ return item.id===setId; })||{};
        if(set.subject_name||set.title){
          QuizState.subject=set.subject_name||set.title;
          // 顶栏不显示套题类别，当前题渲染时会写入题号和题型。
        }
      });
    }).catch(function(error){ setSkeleton.ready(); showLoadError(error); });
    return true;
  }
  if(recordId){
    // 记录回顾的身份在接口返回前就已由 URL 确定，提前标记，避免加载期间系统返回误走答题二次拦截。
    document.body.classList.add('quiz-history');
    $quizTitle.textContent='加载中..';
    var recordSkeleton = setUpSkeleton($qContainer, 'quiz');
    Promise.all([
      PracticeAPI.record(recordId),
      PracticeAPI.progress().catch(function(){ return {subjects:[]}; })
    ]).then(function(results){
      recordSkeleton.ready();
      cacheTopicNamesFromProgress(results[1]);
      var record=results[0].record;
      var questions=record.questions.map(mapRecordQuestion);
      // 历史记录仍需保留原会话 ID：草稿和正常答题页共用同一保存接口。
      loadQuizFile({subject:record.summary.subject_name||'未分类',questions:questions,sessionId:record.summary.session_id||recordId,elapsedSeconds:record.summary.elapsed_seconds||0});
    }).catch(function(error){ recordSkeleton.ready(); showLoadError(error); });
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
  $quizTitle.textContent='加载失败: '+msg;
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
function questionTypeLabel(type){
  return {single_choice:'单选', multiple_choice:'多选', true_false:'判断'}[type] || '';
}

function updateQuizBarQuestion(i){
  if(!$quizTitle) return;
  var q = QuizState.questions[i];
  if(!q){ $quizTitle.textContent = '答题'; return; }
  var type = questionTypeLabel(q.type);
  var typeClass = q.type === 'multiple_choice' ? ' quiz-bar-multi' : '';
  $quizTitle.innerHTML = '<span class="quiz-bar-no">#'+(i+1)+'</span>'+
    (type ? '<span class="quiz-bar-type'+typeClass+'">'+type+'</span>' : '');
}

function historyStatusHtml(q, my){
  /* 学习模式没有作答对错：只报正解，不出现「未作答」的红字。 */
  if(QuizState.isStudy) return ''; // 学习模式只展示正确选项本身，不再出现「正解 A」这类字母行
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
  /* 解析是一张独立信息卡：小标题 + 左侧状态色条（金/绿/红跟本题结果）+ 正文。
     状态条用 ::before 的色块画：这页是「无边框」口径，全局把 border/box-shadow 都清了，
     只有背景色块不受影响。 */
  var hd = HIST_MODE ? '<div class="ex-hd"><span class="ex-tag">解析</span></div>' : '';
  // 解析正文必须保留接口原文；答题记录页也是按这份快照渲染，不能因选项重排改写解析文字。
  var body = q.e;
  return '<div class="ex'+(isWrong?' we':'')+(isCorrect?' okx':'')+(HIST_MODE?' s':'')+'"><div>'+hd+'<div class="ex-body">'+render.renderContent(body, q.explanationFormat||'plain')+'</div></div></div>';
}

/* ---- 图片HTML渲染辅助 ---- */
function renderImgHTML(img){
  var arr = Array.isArray(img) ? img : [img];
  return arr.map(function(src){
    return '<img class="quiz-img" src="'+PracticeRender.escapeHtml(src)+'" data-lightbox-src="'+PracticeRender.escapeHtml(src)+'" />';
  }).join('');
}

/* 单张题卡：卡内结构与此前整卷渲染完全一致，草稿/函数图/复制/选项委托照旧工作。 */
function questionCardHtml(q, i){
  var ua = QuizState.userAnswers, HIST_MODE = QuizState.isHistoryMode;
  var render = window.PracticeRender || {renderContent:function(t){return escapeHtml(t);},renderAssets:function(){return '';},assetList:function(){return [];}};
  // 题号和题型统一放在左上角顶栏，题干上方不再重复显示。
  var tags = [];
  var my = ua[i]||'';
  // 即时结算定案后（不论对错）：这道题锁死，正解与解析直接标出来，不再让用户改选。
  var REVEAL = !HIST_MODE && !!QuizState.revealed[i];
  var showAnswer = HIST_MODE || REVEAL;
  var isCorrect = (HIST_MODE && q.ok===true) || (REVEAL && QuizState.settled[i]==='correct');
  var isWrong = (REVEAL && QuizState.settled[i]==='wrong') || (HIST_MODE && q.ok===false);
  var correctKeys = String(q.a||'').split(',').map(function(v){ return v.trim(); }).filter(Boolean);
  // 多选题的「需选几项」从题库来：正解有几项就勾几项；后端传 0 时按 2 兜底。
  var multiNeed = q.type === 'multiple_choice' ? Math.max(2, parseInt(q.multiSelectCount || 0, 10) || 2) : 0;
  var h = '';
  h += '<div class="qc'+(isCorrect?' ct':'')+(isWrong?' wr':'')+((q.draft&&Array.isArray(q.draft.strokes)&&q.draft.strokes.length)?' has-draft':'')+(q.type==='multiple_choice'?' multi':'')+'" data-i="'+i+'" data-need="'+(multiNeed||0)+'" style="--quiz-i:0">';
  h += '<div class="draft-write-area">';
  // 顶栏正解只在回顾态给；作答态的揭示态按「答题记录回顾」的排法，
  // 揭示态沿用答题记录的解析位置：解析只放在选项之后，答案信息不在这里重复拼接。
  h += '<div class="qh">'+(HIST_MODE && !QuizState.isStudy?'<span class="qa-print">'+escapeHtml(q.a||'')+'</span>':'')+
    tags.join('')+(HIST_MODE ? historyStatusHtml(q, my) : '')+'</div>';
  h += '<div class="question-stem-row"><div class="qst" dir="auto">'+render.renderContent(q.q||'', q.stemFormat||'plain')+'</div></div>';
  h += render.renderAssets(render.assetList(q.assets, 'stem'));
  if(q.img) h += '<div class="quiz-img-wrap">'+renderImgHTML(q.img)+'</div>';
  h += '<div class="opts" data-q="'+i+'">';
  var optionModels = q.optionModels || normalizeOptions(q.o);
  optionModels.forEach(function(option){
    var k=option.key, txt=option.content;
    var isKeyCorrect = correctKeys.indexOf(k)>=0;
    // 学习模式只展示正确选项，且不出现 ABCD 字母；错误选项整项不渲染。
    if(QuizState.isStudy && !isKeyCorrect) return;
    var selectedKeys=my.split(',').map(function(value){ return value.trim(); }).filter(Boolean);
    var sel=selectedKeys.indexOf(k)>=0, oc='opt';
    if(showAnswer){
      if(sel && isKeyCorrect) oc+=' sl oc ds';
      else if(sel && !isKeyCorrect) oc+=' ow ds';
      // 多选题的「需选几项」从题库来：正解没选到是"漏选"，标黄（om/金）而不是绿——绿只留给选中的正解。
      // 学习模式没人作答，多选正解也不能算"漏选"：一律标绿直出。
      else if(!sel && isKeyCorrect) oc+= (multiNeed && !QuizState.isStudy ? ' om' : ' oc') + ' ds';
      else oc+=' ds';
    } else if(sel) oc+=' sl';
    var letterHtml = QuizState.isStudy ? '' : '<span class="ok-c">'+(option.dispKey || k)+'</span>';
    h += '<div class="'+oc+'" data-v="'+k+'">'+letterHtml+'<span class="ot">'+render.renderContent(txt, option.contentFormat||'plain')+'</span></div>';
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
  if(REVEAL){
    // 揭示态也放在题卡正文流内：答案行和解析紧跟选项，不能作为题卡外的底部区域。
    h += revealAnswerHtml(q, my, render);
  } else {
    h += explanationBlockHtml(q, my, isCorrect, isWrong, showAnswer, render);
    h += render.renderAssets(render.assetList(q.assets, 'explanation'));
  }
  if(q.eimg) h += '<div class="quiz-img-wrap ex-img">'+renderImgHTML(q.eimg)+'</div>';
  h += '</div>';
  return h;
}

/* 揭示态的答案信息与解析统一放在选项之后，和记录详情保持同一阅读顺序。 */
function revealAnswerHtml(q, my, render){
  var mine=displayLetters(q, String(my||'').trim());
  var right=displayLetters(q, String(q.a||'').trim());
  var h='<div class="q-ans reveal-ans"><span>你 <b>'+escapeHtml(mine||'未答')+'</b></span>'+
    '<span>正解 <b>'+escapeHtml(right||'—')+'</b></span></div>';
  if(q.e){
    // 仅替换解析中引用的选项字母；解析卡的 DOM、样式和位置与记录页保持一致。
    var body=displayExplanation(q, q.e);
    h+='<div class="q-expl">'+
      render.renderAssets(render.assetList(q.assets, 'explanation'))+
      render.renderContent(body, q.explanationFormat||'plain')+'</div>';
  }
  return h;
}

/* 一屏一题：只渲染当前题，滚动位置归零。 */
/* 错题回忆：把题卡撑到答题列下沿（与作答页写入区同一 draftAreaBottom 口径——
   手机整页滚动时 .ly/.mn 是 auto 高，CSS 百分比链撑不满，只能走 JS）。
   两条纪律都在这一个函数里：
   1) 幂等：每次先摘掉已设的 min-height 按内容自然高度判断。拿"已撑高的高度"比目标
      会得出"已满足→清掉→又不够→再撑上"，ResizeObserver 每轮对倒一次，文字上下抖。
   2) 目标按未变换的布局位置算（扣除入场动画的 transform 位移）：动画期间解析底边
      随卡片平滑滑到位，结束时无需二次修正，不会出现"先沉一段再跳回来"。 */
function fillWrongRecallCard(card){
  if(!card) return false;
  var ty=0;
  try{
    var tf=window.getComputedStyle(card).transform;
    if(tf&&tf!=='none'){
      var m3=tf.match(/matrix3d\(([^)]+)\)/);
      if(m3){ ty=parseFloat(m3[1].split(',')[13])||0; }
      else{
        var m2=tf.match(/matrix\(([^)]+)\)/);
        if(m2){ ty=parseFloat(m2[1].split(',')[5])||0; }
      }
    }
  }catch(_e){}
  card.style.minHeight='';
  var rect=card.getBoundingClientRect();
  // 撑到答题列下沿后与底栏留一段呼吸间距，解析不贴死底栏。
  var target=Math.round(draftAreaBottom()-(rect.top-ty)-14);
  var filled=target>rect.height+1;
  card.style.minHeight=filled?(target+'px'):'';
  var wrap=card.closest?card.closest('.quiz-area'):null;
  if(wrap) wrap.classList.toggle('qz-filled',filled);
  return filled;
}
function renderQuestion(i){
  var q = QuizState.questions[i];
  if(!$qContainer) return;
  if(!q){
    $qContainer.innerHTML = '<div style="padding:30px;text-align:center;color:var(--faint)">无题目数据</div>';
    return;
  }
  QuizState.currentQuestionIndex = i;
  SM.setIdx(i);
  updateQuizBarQuestion(i);
  $qContainer.innerHTML = questionCardHtml(q, i);
  refreshSavedDraftPreview(i);
  var scroller = quizScroller();
  if(scroller === window) window.scrollTo(0,0);
  else scroller.scrollTop = 0;
  // 错题回忆：插卡、归零滚动后在同一个同步块里立刻撑高题卡。
  // 撑高如果拖到 openDraft 的 setTimeout 才做，进页第一帧解析先贴着选项渲染，
  // 下一帧才被推到屏幕下方——用户看到的就是"解析向下跳一段"。
  if(QuizState.isWrongRecall) fillWrongRecallCard($qContainer.querySelector('.qc'));
}

/* ---- 图片灯箱 ---- */
function openImgLightbox(src){
  var lb = document.getElementById('imgLightbox');
  if(!lb){
    lb = document.createElement('div');
    lb.id = 'imgLightbox';
    lb.className = 'img-lightbox';
    lb.innerHTML = '<img />';
    lb.addEventListener('click', function(event){
      if(Date.now()<DraftState.suppressLightboxCloseUntil){ event.stopPropagation(); return; }
      lb.classList.remove('s'); document.body.style.overflow='';
    });
    document.body.appendChild(lb);
  }
  lb.querySelector('img').src = src;
  lb.classList.add('s');
  document.body.style.overflow = 'hidden';
}
window.openImgLightbox = openImgLightbox;

/* ---- 选项选择：交卷结算下单选/判断选完自动翻下一题、多选勾满指定数量（默认 2）后翻下一题；
       即时结算下选完就地判分定案、不自动翻页 ---- */
$('quizArea')&&document.addEventListener('click',function(e){
  var opt=e.target.closest('.opt:not(.ds)');
  if(!opt || QuizState.isPaused) return;
  var qc=opt.closest('.qc'); if(!qc) return;
  var qi=parseInt(qc.dataset.i); if(isNaN(qi)) return;
  var kv=opt.dataset.v; if(!kv||QuizState.isHistoryMode) return;
  var multiple=QuizState.questions[qi].type==='multiple_choice';
  var values=(SM.getAns(qi)||'').split(',').map(function(value){ return value.trim(); }).filter(Boolean);
  var previous=values.join(',');
  // 多选题的「需选几项」从题卡拿，缺省 2；到上限后再点选就给提示，不覆盖已选项。
  var multiNeed = multiple ? Math.max(2, parseInt(qc.dataset.need||'2', 10) || 2) : 0;
  if(multiple){
    var valueIndex=values.indexOf(kv);
    if(valueIndex>=0) values.splice(valueIndex,1);
    else if(values.length < multiNeed) values.push(kv);
    else {
      // 已达上限：晃一下提示用户；不强行覆盖，避免悄悄丢掉已选答案。
      if(window.PracticeShell && typeof PracticeShell.toast==='function'){
        PracticeShell.toast('本题最多选 '+multiNeed+' 项');
      }
      opt.classList.remove('shake');
      // 触发一帧后再加 class，确保重放动画
      window.requestAnimationFrame(function(){ opt.classList.add('shake'); });
      return;
    }
    values.sort();
  } else {
    values=opt.classList.contains('sl')?[]:[kv];
    qc.querySelectorAll('.opt.sl').forEach(function(el){ el.classList.remove('sl'); });
  }
  opt.classList.toggle('sl',values.indexOf(kv)>=0);
  var selectedValue=values.join(',');
  SM.ans(qi,selectedValue);
  var saved=queueAnswerSave(QuizState.questions[qi].id, selectedValue||null);
  // 没落库要当场说出来：否则本地看着选上了，实际只在页面上，一关就没了。
  if(saved && typeof saved.catch==='function'){
    saved.catch(function(error){
      console.error('答案未保存：', error);
      if(window.PracticeShell && typeof PracticeShell.toast==='function'){
        PracticeShell.toast('答案没存上，请重新点选：'+((error&&error.message)||'网络错误'));
      }
    });
  }
  if(selectedValue && previous!==selectedValue && answerOrder.indexOf(qi)<0) answerOrder.push(qi);
  updateNumGrid();
  // 列表里每行的作答状态跟着这次点选一起更新。
  buildRecRows();
  updateProgress();
  // 答够交卷门槛就当场露出交卷键，不必等翻到下一题才出现。
  updateSubmitVisibility();
  // 交卷结算下：单选/判断选中就翻页；多选勾满需选数量才翻页（取消勾选到不满不翻）。
  var complete = multiple ? values.length === multiNeed : !!selectedValue;
  if(QuizState.settleMode === 'immediate'){
    // 即时结算：当场判分，不论对错都把正解和解析亮出来、就地定案；
    // 答对自动翻下一题（解析留在那道题上，点题号回看就能看到），答错停在本题。
    if(complete){
      var judged = settleQuestionNow(qi, selectedValue);
      scheduleAdvance(qi, saved, judged);
    } else {
      // 多选还没勾满（或取消了作答）：不算一次作答，清掉旧判定，不揭示正解。
      settleQuestionNow(qi, '');
    }
    return;
  }
  if(complete) scheduleAdvance(qi, saved);
});

/* 选完就地翻页：等这道题的作答接口确认落库（拿到回调），再留一点时间让选中态被看到。
   接口没确认就不翻页——宁可停在本题，也不带着没存上的答案往下走。
   judged：即时结算模式下的判定结果；判错就留在本题（正解与解析已当场给出），答对才翻页。 */
function scheduleAdvance(qi, saved, judged){
  if(QuizState.isPaused || QuizState.isHistoryMode) return;
  if(qi>=QuizState.questions.length-1) return;
  if(advanceTimer){ clearTimeout(advanceTimer); advanceTimer=null; }
  var started=Date.now();
  var go=function(){
    advanceTimer=null;
    if(QuizState.isPaused || QuizState.isHistoryMode) return;
    // 等接口这段时间用户可能自己翻走了：只在还停在这道题时才替他翻页。
    if(QuizState.currentQuestionIndex!==qi) return;
    gotoQuestion(qi+1);
  };
  var afterSaved=function(){
    var wait=280-(Date.now()-started);
    if(wait<0) wait=0;
    if(advanceTimer) clearTimeout(advanceTimer);
    advanceTimer=setTimeout(go, wait);
  };
  if(judged && typeof judged.then==='function'){
    // 即时结算：判定为错就留在本题（正解与解析已当场给出），答对才往下走。
    var decide=function(result){
      if(result && result!=='correct'){
        if(window.PracticeShell && typeof PracticeShell.toast==='function'){
          PracticeShell.toast('本题答错了，正确答案和解析已给出');
        }
        return;
      }
      afterSaved();
    };
    if(saved && typeof saved.then==='function'){
      // 保存失败 → 链条直接断，不翻页（错误提示已在点选处给过）。
      saved.then(function(){ return judged; }).then(decide, function(){});
    } else {
      judged.then(decide, function(){});
    }
    return;
  }
  if(saved && typeof saved.then==='function'){
    // 失败分支在点选处已经提示过；这里只负责"没落库就不翻页"。
    saved.then(afterSaved, function(){});
  } else {
    afterSaved();
  }
}
/* ---- 题号格子（在记录栏内） ---- */
function numButtonClass(i){
  var Q = QuizState.questions, ua = QuizState.userAnswers, HIST_MODE = QuizState.isHistoryMode;
  var cl = '';
  if(HIST_MODE) cl = Q[i].ok===true?'ct':(Q[i].ok===false?'wr':'');
  else if(QuizState.settled[i]==='wrong') cl='wr';   // 即时结算：这道题判错过
  else if(ua[i]) cl = 'ct';
  /* 错题回忆模式：已读题加 .read 样式区分（从 API 加载的 reviewed_ids）。 */
  if(QuizState.isWrongRecall&&Q[i]&&Q[i].id&&window.__wrReviewedIds&&window.__wrReviewedIds.has(Q[i].id)) cl+=(cl?' ':'')+'read';
  if(i===QuizState.currentQuestionIndex) cl = cl ? cl+' sl' : 'sl';
  return cl;
}

function fillNumButtons(container){
  if(!container) return;
  var h = '';
  for(var i=0;i<QuizState.questions.length;i++){
    h += '<button type="button" class="sbi '+numButtonClass(i)+'" data-i="'+i+'" aria-label="第'+(i+1)+'题">'+(i+1)+'</button>';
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

function scrollNumGridToCurrent(){
  if(!$numGrid) return;
  var current = $numGrid.querySelector('.sbi[data-i="'+QuizState.currentQuestionIndex+'"]');
  if(!current) return;
  // 当前题下方固定留出两排题号预览，方便继续作答；靠近末尾时由滚动边界自然收紧。
  var style = window.getComputedStyle ? window.getComputedStyle($numGrid) : null;
  var rowGap = style ? (parseFloat(style.rowGap || style.gap) || 0) : 0;
  var previewRows = 2;
  var previewHeight = previewRows * current.offsetHeight + (previewRows - 1) * rowGap;
  var visibleBottom = $numGrid.clientHeight - previewHeight;
  var currentBottom = current.offsetTop + current.offsetHeight;
  if(currentBottom > $numGrid.scrollTop + visibleBottom){
    $numGrid.scrollTop = Math.min(
      $numGrid.scrollHeight - $numGrid.clientHeight,
      Math.max(0, currentBottom - visibleBottom)
    );
  } else if(current.offsetTop < $numGrid.scrollTop){
    $numGrid.scrollTop = current.offsetTop;
  }
}

function buildNumGrid(){
  fillNumButtons($numGrid);
  // 首次进入或恢复到未答题时，当前题也要立即定位到可见范围。
  scrollNumGridToCurrent();
}

function updateNumGrid(){
  syncNumButtons($numGrid);
  // 题号很多时，始终把当前题保持在导航滚动区可见，避免继续作答时找不到题号。
  scrollNumGridToCurrent();
  highlightRecRow();
}

/* ---- 即时结算：把这道题当场判分并落库 ----
   结算口径与交卷时一致（同库里的标准答案、同一条判分函数），只是时机提前：
   翻走时写一次，作答改动时改写一次（后端按条目 upsert）。
   结算失败不打断答题：作答本身已存成草稿，交卷时照样判分。 */
var settledAnswers = {};   // 题号 → 已成功结算的作答
var settleInFlight = {};   // 题号 → 正在结算中的作答
var settlePromise = {};    // 题号 → 这次结算的 Promise（同一作答重复触发时复用）
var settleQueue = Promise.resolve();  // 结算请求按发出顺序串行，避免新旧判定倒序落库

/* 结算第 index 题，返回 Promise：resolve 出判定结果（'correct'/'wrong'），null 表示没结算。 */
function settleQuestionNow(index, answerOverride){
  if(QuizState.settleMode !== 'immediate') return Promise.resolve(null);
  if(QuizState.isHistoryMode || QuizState.isStudy) return Promise.resolve(null);
  if(!QuizState.sessionId) return Promise.resolve(null);
  var q = QuizState.questions[index];
  if(!q || !q.id) return Promise.resolve(null);
  var answer = answerOverride !== undefined ? answerOverride : SM.getAns(index);
  var wasSettled = settledAnswers[index] !== undefined || QuizState.settled[index] !== undefined;
  // 没答过也不结算过：无事可做，不发请求。
  if(!answer && !wasSettled) return Promise.resolve(null);
  // 同一份作答已经结算过：不重复写库。
  if(settledAnswers[index] === answer) return Promise.resolve(QuizState.settled[index] || null);
  // 同一份作答正在结算：等它，不重复发。
  if(settleInFlight[index] === answer && settlePromise[index]) return settlePromise[index];
  settleInFlight[index] = answer;
  settlePromise[index] = settleQueue = settleQueue.then(function(){
    return PracticeAPI.settlePracticeItem(QuizState.sessionId, q.id, answer);
  }).then(function(data){
    delete settleInFlight[index];
    var result = data && data.settlement ? data.settlement.result : '';
    settledAnswers[index] = answer;
    if(!result || result === 'unanswered'){
      // 这道题已经取消作答：之前的判定作废，题号格回到未判状态。
      delete QuizState.settled[index];
      updateNumGrid();
      buildRecRows();
      return null;
    }
    QuizState.settled[index] = result;
    if(result === 'wrong' || result === 'correct'){
      // 判完就定案：不论对错都把正解与解析当场给出来，这道题不再让用户改选。
      var target = QuizState.questions[index];
      if(target){
        // 不写 q.ok：q.ok 有值会被当成回顾态（按钮变成「已是最后一道错题」）。
        if(data.settlement.correct_answer) target.a = data.settlement.correct_answer;
        if(data.settlement.explanation){
          target.e = data.settlement.explanation;
          target.explanationFormat = data.settlement.explanation_format || 'plain';
        }
        var firstReveal = !QuizState.revealed[index];
        QuizState.revealed[index] = true;
        // 就在当前题上时重画题卡：标出正确选项、出解析、锁死选项。
        if(firstReveal && QuizState.currentQuestionIndex === index) renderQuestion(index);
      }
    }
    updateNumGrid();
    buildRecRows();
    return result;
  }).catch(function(error){
    delete settleInFlight[index];
    console.warn('即时结算失败', error);
    return null;
  });
  return settlePromise[index];
}

/* 即时结算：这套答案算不算一次完整作答。
   多选要勾满「需选几项」才算数；没勾满的半截答案不判分、不揭示正解。 */
function isCompleteAnswer(index){
  var q = QuizState.questions[index];
  if(!q) return false;
  var value = SM.getAns(index);
  if(!value) return false;
  if(q.type === 'multiple_choice'){
    var need = Math.max(2, parseInt(q.multiSelectCount || 0, 10) || 2);
    return value.split(',').filter(function(v){ return v.trim(); }).length >= need;
  }
  return true;
}

/* 翻题前把这道题的判定落库（即时结算模式）：
   完整作答才判分；半截多选或没作答不动已有的判定。 */
function settleCurrentQuestion(){
  if(QuizState.settleMode !== 'immediate') return;
  var index = QuizState.currentQuestionIndex;
  if(isCompleteAnswer(index)) settleQuestionNow(index);
}


/* 一屏一题翻页 */
function quizScroller(){
  // 手机端 CSS 使用页面自然滚动；桌面端题面才由 .mn 独立滚动。
  if(window.matchMedia && window.matchMedia('(max-width: 760px)').matches) return window;
  return document.querySelector('body.quiz-page .mn') || window;
}

function gotoQuestion(i){
  var n = QuizState.questions.length;
  if(!n) return;
  i = Math.max(0, Math.min(i, n-1));
  if(advanceTimer){ clearTimeout(advanceTimer); advanceTimer = null; }
  /* 错题回忆模式：标记当前正在看的题（离开的那道），把草稿保存回原题，再翻到目标题。 */
  if(QuizState.isWrongRecall){
    var curQ=QuizState.questions[QuizState.currentQuestionIndex];
    if(curQ&&curQ.id) wrMarkRead(curQ.id);
    wrSaveState({read:Array.from(window.__wrReviewedIds||[])});
    // 保存成功/失败都继续翻题。必须先收旧草稿层：in-draft 还挂着时
    // ensureDraftForCurrent 直接返回，新题会拿着旧画布和旧笔迹停在屏幕上方。
    var wrProceed=function(){
      closeDraft();
      renderQuestion(i);
      updateNavButtons();
      updateProgress();
      updateNumGrid();
      ensureDraftForCurrent();
    };
    var wrOverlay=draftOverlay();
    var wrSave=(wrOverlay&&wrOverlay.classList.contains('open'))?saveDraft():null;
    if(wrSave&&typeof wrSave.then==='function'){ wrSave.then(wrProceed).catch(wrProceed); }
    else wrProceed();
    return;
  }
  // 翻题前先把当前题草稿落库；保存完成后立即切到下一题并继续显示草稿层。
  if(draftOverlay() && draftOverlay().classList.contains('open')){
    var draftSaved=saveDraft();
    if(draftSaved && typeof draftSaved.then==='function'){
      draftSaved.then(function(){ closeDraft(); gotoQuestion(i); });
      return;
    }
  }
  // 翻走之前把这道题结算掉（即时结算模式）：作答已落库，判定跟着落库。
  if(i !== QuizState.currentQuestionIndex) settleCurrentQuestion();
  renderQuestion(i);
  updateNavButtons();
  updateProgress();
  updateNumGrid();
  // 默认就在草稿编辑态，整页统一进草稿层：手机画布只读预览，不拦截滚动。
  ensureDraftForCurrent();
}

function stepQuestion(delta){
  // 已定案的题（正解与解析都已亮出）不挡路：用户自己决定什么时候往下走。
  // 即时结算 + 多选没勾满就点「下一题」：按当前已选就地结算；
  // 判错就停在本题揭示正解与解析，再点一次「下一题」才翻页。
  if(delta>0 && QuizState.settleMode==='immediate' && !QuizState.isHistoryMode && !QuizState.isStudy){
    var index=QuizState.currentQuestionIndex;
    var value=SM.getAns(index);
    if(value && !isCompleteAnswer(index) && settledAnswers[index]!==value){
      settleQuestionNow(index).then(function(result){
        if(result==='wrong'){
          if(window.PracticeShell && typeof PracticeShell.toast==='function'){
            PracticeShell.toast('本题答错了，正确答案和解析已给出');
          }
          return;
        }
        gotoQuestion(QuizState.currentQuestionIndex+1);
      });
      return;
    }
  }
  gotoQuestion(QuizState.currentQuestionIndex + delta);
}

function nextWrongIndex(from){
  for(var i=Math.max(-1, from)+1;i<QuizState.questions.length;i++){
    if(QuizState.questions[i] && QuizState.questions[i].ok===false) return i;
  }
  return -1;
}

/* 交卷门槛：答够 10 题就能交卷，不必等整份题集答完。
   提前交卷只结算已作答的题：已答的题从题集移出（整套答完才删题集），
   没答的题留在题集里，下次打开接着做；错题练习同门槛，没答的留在错题本。 */
var EARLY_SUBMIT_MIN = 10;
function submitReady(){
  if(QuizState.isHistoryMode) return false;
  var total=QuizState.totalQuestions||0;
  if(total<=0) return false;
  var answered=SM.answered();
  return answered>=EARLY_SUBMIT_MIN || answered>=total;
}
function updateSubmitVisibility(){
  if(!$submitBtn) return;
  // 交卷请求已发出（或成绩已归档）就不再改这条，避免过程中按钮又冒出来。
  if(QuizState.archivedFile || QuizState.isSubmitting) return;
  var ready=submitReady();
  $submitBtn.classList.toggle('is-hidden', !ready);
  // 底栏右半只有一个坑：答完且已在末题，「下一题」收起，交卷独占；没答完则反过来。
  if($nextBtn) $nextBtn.classList.toggle('is-hidden', ready && QuizState.currentQuestionIndex>=QuizState.questions.length-1);
}

function updateNavButtons(){
  var i = QuizState.currentQuestionIndex, n = QuizState.questions.length;
  var last = i >= n-1;
  if($prevBtn){
    $prevBtn.disabled = i <= 0;
    $prevBtn.setAttribute('aria-label', '上一题');
  }
  if($nextBtn){
    // 回顾记录按错题跳；学习模式没有对错，按整套题顺序翻页（同作答态）。
    var historyNext = QuizState.isHistoryMode && !QuizState.isStudy;
    var nextWrong = historyNext ? nextWrongIndex(i) : -1;
    var hasNextWrong = nextWrong >= 0;
    // 回顾记录只在还有下一道错题时可继续跳转；作答态仍按整套题顺序翻页。
    $nextBtn.classList.toggle('is-hidden', !historyNext && last && submitReady());
    $nextBtn.disabled = historyNext ? !hasNextWrong : last;
    $nextBtn.textContent = historyNext ? (hasNextWrong ? '下一错题' : '已是最后一道错题') : (last ? '已是最后一题' : '下一题');
    $nextBtn.setAttribute('aria-label', historyNext ? '下一错题' : '下一题');
  }
}

function firstUnansweredIndex(){
  for(var i=0;i<QuizState.questions.length;i++){
    if(!QuizState.userAnswers[i]) return i;
  }
  return -1;
}

function resumeAtFirstUnanswered(){
  var index=firstUnansweredIndex();
  if(index < 0 || index === 0) return;
  window.requestAnimationFrame(function(){ gotoQuestion(index); });
}

/* ---- 答题记录栏：手机底部抽屉，宽屏常驻左栏 ---- */
var REC_TYPE_LABEL = { single_choice:'单选', multiple_choice:'多选', true_false:'判断' };

function recPanelIsDock(){
  // 与 CSS 的平板规则一致：触屏粗指针设备在大视口桌面模式下仍是抽屉/底栏布局。
  var mm=window.matchMedia;
  var wide=mm && mm('(min-width: 1000px)').matches;
  var tabletTouch=mm && mm('(hover: none) and (any-pointer: coarse) and (min-width: 761px)').matches;
  return !wide || tabletTouch;
}

function recPanelOpen(){
  return !!$recPanel && $recPanel.classList.contains('open');
}

function openRecPanel(){
  if(!$recPanel) return;
  // 答题页里的记录栏只是侧栏/抽屉，不是离开答题进入历史记录；同步给原生返回处理器。
  document.body.classList.add('quiz-records-open');
  refreshRecPanel();
  $recPanel.classList.add('open');
  $recPanel.setAttribute('aria-hidden','false');
  if(!recPanelIsDock()) return;
  if($recScrim) $recScrim.classList.add('on');
  document.body.style.overflow = 'hidden';
}

function closeRecPanel(){
  if(!$recPanel) return;
  document.body.classList.remove('quiz-records-open');
  $recPanel.classList.remove('open');
  $recPanel.setAttribute('aria-hidden','true');
  if($recScrim) $recScrim.classList.remove('on');
  var overlayOpen = ($('resultOverlay') && $('resultOverlay').classList.contains('s'))
    || ($('functionPlotModal') && $('functionPlotModal').classList.contains('open'));
  if(!overlayOpen) document.body.style.overflow = '';
}

function plainStemText(raw){
  return String(raw||'').replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim();
}

function shellElapsed(sec){
  if(window.PracticeShell && typeof PracticeShell.elapsed === 'function') return PracticeShell.elapsed(sec);
  var s=Math.max(0,Math.floor(sec||0));
  return Math.floor(s/60)+' 分 '+pad(s%60)+' 秒';
}

function recCounts(){
  var correct=0, wrong=0;
  if(QuizState.isHistoryMode){
    QuizState.questions.forEach(function(q){
      if(q.ok===true) correct++;
      else if(q.ok===false) wrong++;
    });
  }
  var answered=SM.answered();
  return {
    total: QuizState.totalQuestions||0,
    answered: answered,
    unanswered: Math.max(0,(QuizState.totalQuestions||0)-answered),
    correct: correct,
    wrong: wrong
  };
}

/* 错题回忆里"已标记"才有进度意义：__wrReviewedIds 可能混有历史测试写入的
   僵尸 id，必须和本题单的题 id 求交集，不能直接数集合大小。 */
function wrongRecallMarkedCount(){
  var ids=window.__wrReviewedIds, n=0;
  if(!ids) return 0;
  QuizState.questions.forEach(function(q){ if(q&&q.id&&ids.has(q.id)) n++; });
  return n;
}
function updatePanelSummary(){
  var c = recCounts();
  /* 学习模式没有对错与作答：概览只报题量与当前位置，不画作答分布条。 */
  if(QuizState.isStudy){
    var pos = QuizState.currentQuestionIndex + 1;
    if($recSum){
      $recSum.classList.add('cols-2');
      $recSum.innerHTML =
        '<div class="dt-stat"><span class="lb">题数</span><span class="v">'+c.total+'</span></div>'+
        '<div class="dt-stat"><span class="lb">当前位置</span><span class="v">'+pos+'/'+c.total+'</span></div>';
    }
    if($recStrip) $recStrip.style.display = 'none';
    if($panelMeta) $panelMeta.textContent = '学习 · '+pos+'/'+c.total;
    if($recLabel){
      var studyMobile = window.matchMedia && window.matchMedia('(max-width:760px)').matches;
      $recLabel.textContent = studyMobile ? (pos+'/'+c.total) : '记录';
    }
    if($recBadge){ $recBadge.textContent = '0'; $recBadge.classList.add('is-hidden'); }
    return;
  }
  if($recStrip) $recStrip.style.display = '';
  // 错题回忆不走"已答 142/142"的作答进度口径：左边的数字改为实际已标记题数。
  var shownAnswered = QuizState.isWrongRecall ? wrongRecallMarkedCount() : c.answered;
  var cells = QuizState.isHistoryMode
    ? [['对',c.correct],['错',c.wrong],['正确率', c.total?Math.round(c.correct/c.total*100)+'%':'—']]
    : [['已答',c.answered],['未答',c.unanswered]];
  if($recSum){
    // 作答态用时已经由顶栏那颗计时药丸负责，概览不再重复一格，格子跟着数量收。
    $recSum.classList.toggle('cols-2', cells.length===2);
    $recSum.innerHTML = cells.map(function(cell){
      return '<div class="dt-stat"><span class="lb">'+cell[0]+'</span><span class="v">'+cell[1]+'</span></div>';
    }).join('');
  }
  if($recStrip){
    var segs = QuizState.isHistoryMode
      ? [['s-ok',c.correct],['s-bad',c.wrong],['s-miss',Math.max(0,c.total-c.correct-c.wrong)]]
      : [['s-ans',c.answered],['s-miss',c.unanswered]];
    $recStrip.innerHTML = segs.map(function(seg){
      return '<i class="'+seg[0]+'" style="width:'+(c.total?seg[1]/c.total*100:0)+'%"></i>';
    }).join('');
  }
  if($panelMeta){
    $panelMeta.textContent = (QuizState.isHistoryMode?'回顾':'作答')+' · '+shownAnswered+'/'+c.total;
  }
  if($recLabel){
    var mobile = window.matchMedia && window.matchMedia('(max-width:760px)').matches;
    $recLabel.textContent = mobile ? (shownAnswered+'/'+c.total) : '记录';
  }
  if($recBadge){
    // 错题回忆的角标也跟已标记走：错题数恒等于总数（142），没有信息量。
    var badge = QuizState.isWrongRecall ? shownAnswered : (QuizState.isHistoryMode ? c.wrong : c.answered);
    $recBadge.textContent = badge;
    $recBadge.classList.toggle('is-hidden', !badge || (window.matchMedia && window.matchMedia('(max-width:760px)').matches));
  }
}

function recRowMatches(i){
  var my = QuizState.userAnswers[i]||'';
  if(REC_FILTER.topic){
    var topic = displayTopicName(QuizState.questions[i].p)||'';
    if(topic !== REC_FILTER.topic) return false;
  }
  if(REC_FILTER.state==='all') return true;
  if(REC_FILTER.state==='answered') return !!my;
  if(REC_FILTER.state==='unanswered') return !my;
  if(REC_FILTER.state==='correct') return QuizState.questions[i].ok===true;
  if(REC_FILTER.state==='wrong') return QuizState.questions[i].ok===false;
  return true;
}

function recRowHtml(i){
  var q = QuizState.questions[i], my = QuizState.userAnswers[i]||'', HIST = QuizState.isHistoryMode;
  var state = '';
  if(HIST) state = q.ok===true ? ' r' : (q.ok===false ? ' w' : '');
  var ans;
  if(QuizState.isStudy){
    // 学习模式没有"我的作答"，行里只报正解（乱序后换算成屏上字母）。
    ans = '<span>正解 <b>'+escapeHtml(displayLetters(q, String(q.a||'').trim()))+'</b></span>';
  } else if(HIST){
    ans = '<span>'+(my?('你 <b>'+escapeHtml(my)+'</b>'):'未答')+'</span><span>正解 <b>'+escapeHtml(String(q.a||'').trim())+'</b></span>';
  } else {
    // 作答态：错题练习乱序后，列表里的已选字母换算成屏上字母，跟题面一致。
    var shown = displayLetters(q, my);
    if(q.type === 'multiple_choice'){
      ans = '<span>'+(shown?('已作答 <b>'+escapeHtml(shown)+'</b>'):'未作答')+'</span>';
    } else {
      ans = '<span>'+(shown?('已选 <b>'+escapeHtml(shown)+'</b>'):'未作答')+'</span>';
    }
    // 即时结算模式：这道题已经判过分，行里直接报对错。
    var settled = QuizState.settled[i];
    if(settled){
      state = settled==='correct' ? ' r' : ' w';
      ans += '<span class="settle-tag">'+(settled==='correct'?'已结算 · 对':'已结算 · 错')+'</span>';
    }
  }
  var topic = displayTopicName(q.p);
  var metaBits = [];
  if(topic) metaBits.push(topic);
  if(REC_TYPE_LABEL[q.type]) metaBits.push(REC_TYPE_LABEL[q.type]);
  if(q.weight) metaBits.push(q.weight+'分');
  var ord = answerOrder.indexOf(i);
  return '<button type="button" class="q-row'+state+(i===QuizState.currentQuestionIndex?' cur':'')+'" data-i="'+i+'">'+
    '<span class="q-no">'+(i+1)+'</span>'+
    '<span class="q-bd"><span class="stem">'+escapeHtml(plainStemText(q.q))+'</span>'+
    '<span class="ans">'+ans+'<span>'+escapeHtml(metaBits.join(' · '))+'</span></span></span>'+
    (ord>=0?'<span class="ord">#'+(ord+1)+'</span>':'')+
    '</button>';
}

function buildRecRows(){
  if(!$recRows) return;
  var h='';
  QuizState.questions.forEach(function(q,i){
    if(recRowMatches(i)) h += recRowHtml(i);
  });
  $recRows.innerHTML = h || '<div class="empty">没有符合筛选条件的题目</div>';
}

function buildRecFilters(){
  if(!$recFilters) return;
  var HIST = QuizState.isHistoryMode;
  var chips = [['all','全部']];
  if(QuizState.isStudy){
    // 学习模式没有对错/作答状态，筛选只留「全部」（考点筛选照常）。
  } else if(HIST){
    chips.push(['correct','对'],['wrong','错'],['unanswered','未答']);
  } else {
    chips.push(['answered','已答'],['unanswered','未答']);
  }
  var h = chips.map(function(chip){
    return '<button type="button" class="f'+(REC_FILTER.state===chip[0]?' on':'')+'" data-state="'+chip[0]+'">'+chip[1]+'</button>';
  }).join('');
  var topics = [];
  QuizState.questions.forEach(function(q){
    var t = displayTopicName(q.p);
    if(t && topics.indexOf(t)<0) topics.push(t);
  });
  if(topics.length>1){
    topics.sort();
    h += '<select class="f f-topic" id="recTopicSel" aria-label="按考点筛选">'+
      '<option value="">考点 全部</option>'+
      topics.map(function(t){
        return '<option value="'+escapeHtml(t)+'"'+(REC_FILTER.topic===t?' selected':'')+'>'+escapeHtml(t)+'</option>';
      }).join('')+'</select>';
  }
  $recFilters.innerHTML = h;
}

function refreshRecPanel(){
  updatePanelSummary();
  buildRecRows();
}

function highlightRecRow(){
  if(!$recRows) return;
  var current = -1;
  $recRows.querySelectorAll('.q-row').forEach(function(row){
    var i = parseInt(row.dataset.i,10);
    var on = i===QuizState.currentQuestionIndex;
    row.classList.toggle('cur', on);
    if(on) current = i;
  });
  // 抽屉打开时把当前题滚进视野，长题集里不必手动找。
  if(recPanelOpen() && current>=0){
    var row = $recRows.querySelector('.q-row[data-i="'+current+'"]');
    if(row && row.scrollIntoView) row.scrollIntoView({block:'nearest'});
  }
}

/* ---- 格子 / 流水行 / 筛选的事件 ---- */
document.addEventListener('click',function(e){
  var cell = e.target.closest('.qz-grid .sbi');
  var row = cell ? null : e.target.closest('.qz-rows .q-row');
  if(cell || row){
    if(QuizState.isPaused) return;
    var i = parseInt((cell||row).dataset.i,10);
    if(isNaN(i)) return;
    gotoQuestion(i);
    if(recPanelIsDock()) closeRecPanel();
    return;
  }
  var chip = e.target.closest('.qz-filters .f:not(.f-topic)');
  if(chip){
    REC_FILTER.state = chip.dataset.state||'all';
    buildRecFilters();
    buildRecRows();
    return;
  }
  if(e.target.closest('#recBtn')){ recPanelOpen()?closeRecPanel():openRecPanel(); return; }
  if(e.target.closest('#recClose') || e.target.closest('#recScrim')){ closeRecPanel(); return; }
});

document.addEventListener('change',function(e){
  var sel = e.target.closest('#recTopicSel');
  if(sel){ REC_FILTER.topic = sel.value; buildRecRows(); }
});

/* ---- 单题手写草稿（仅显式保存写库） ---- */
var DraftState={index:-1,strokes:[],active:null,eraser:false,canvas:null,ctx:null,resizeObserver:null,coordWidth:0,coordHeight:0,saving:false,scrollFrame:0,pointers:[],multitouch:false,suppressLightboxCloseUntil:0,touchImageTarget:null,touchImageX:0,touchImageY:0,suppressImageClickUntil:0,touchScrollY:0,touchScrollX:0,touchScrolling:false,touchTapTarget:null,touchTapPointerId:null,touchTapX:0,touchTapY:0};
var DRAFT_PEN_MIN_WIDTH=0.8, DRAFT_PEN_MAX_WIDTH=4, DRAFT_ERASER_WIDTH=18;
/* 低压区用小于 1 的曲线指数展开：轻轻落笔也能看出粗细变化，重压区仍平顺收至 4px。 */
var DRAFT_PRESSURE_CURVE=0.65, DRAFT_PRESSURE_NEUTRAL=Math.pow(3/8,1/DRAFT_PRESSURE_CURVE);
function draftOverlay(){ return $('draftOverlay'); }
/* ---- 线条粗细按落笔轻重走 ----
   每个点带一个 0–1 的原始落笔压力：0 对应 0.8px，1 对应 4px；曲线后中性压力约 0.375 对应 2px。
   低压区被展开，高压区保持平顺；只认压感笔上报的 pressure，不按速度推算。
   没有压感上报的设备、以及旧笔迹的 [x,y] 点，按中性粗细画。 */
function draftPressureOf(point){
  var f=point&&point[2];
  if(!(typeof f==='number'&&isFinite(f))) f=DRAFT_PRESSURE_NEUTRAL;
  f=Math.max(0,Math.min(1,f));
  return Math.pow(f,DRAFT_PRESSURE_CURVE);
}
function draftWidthOf(point){
  return DRAFT_PEN_MIN_WIDTH+(DRAFT_PEN_MAX_WIDTH-DRAFT_PEN_MIN_WIDTH)*draftPressureOf(point);
}
/* 预览与编辑共用同一套画法：笔迹按当前可书写区的实际尺寸绘制，切换时不会跳动。 */
function paintDraftStrokes(ctx,strokes,coordWidth,coordHeight){
  ctx.lineCap='round'; ctx.lineJoin='round';
  (strokes||[]).forEach(function(s){
    var points=s.points||[]; if(points.length<2) return;
    ctx.globalCompositeOperation=s.eraser?'destination-out':'source-over';
    if(s.eraser){
      ctx.strokeStyle='rgba(0,0,0,1)'; ctx.lineWidth=DRAFT_ERASER_WIDTH;
      ctx.beginPath(); ctx.moveTo(points[0][0]*coordWidth,points[0][1]*coordHeight);
      for(var j=1;j<points.length;j++) ctx.lineTo(points[j][0]*coordWidth,points[j][1]*coordHeight);
      ctx.stroke();
      return;
    }
    ctx.fillStyle='#1677ff';
    paintDraftStroke(ctx,points,coordWidth,coordHeight);
  });
  ctx.globalCompositeOperation='source-over';
}
/* 粗细不一的笔迹：按每点压力换算线宽，朝法线两侧各撑半个线宽，围成一条闭合带子一次填满，两端补圆头。
   不按线段逐段 stroke——那种画法每帧的绘制调用会随点数翻几十倍，平板上写字会掉帧。 */
function paintDraftStroke(ctx,points,coordWidth,coordHeight){
  var n=points.length, i, pts=[];
  for(i=0;i<n;i++) pts.push([points[i][0]*coordWidth,points[i][1]*coordHeight,Math.max(0.25,draftWidthOf(points[i])/2)]);
  var left=[], right=[];
  for(i=0;i<n;i++){
    // 顶点处取前后两点的连线方向作法线，转角也是圆滑过渡。
    var prev=pts[i>0?i-1:i], next=pts[i<n-1?i+1:i];
    var dx=next[0]-prev[0], dy=next[1]-prev[1], len=Math.sqrt(dx*dx+dy*dy)||1;
    var nx=-dy/len, ny=dx/len, half=pts[i][2];
    left.push([pts[i][0]+nx*half,pts[i][1]+ny*half]);
    right.push([pts[i][0]-nx*half,pts[i][1]-ny*half]);
  }
  ctx.beginPath();
  ctx.moveTo(left[0][0],left[0][1]);
  for(i=1;i<n;i++) ctx.lineTo(left[i][0],left[i][1]);
  for(i=n-1;i>=0;i--) ctx.lineTo(right[i][0],right[i][1]);
  ctx.closePath(); ctx.fill();
  ctx.beginPath(); ctx.arc(pts[0][0],pts[0][1],pts[0][2],0,Math.PI*2); ctx.fill();
  ctx.beginPath(); ctx.arc(pts[n-1][0],pts[n-1][1],pts[n-1][2],0,Math.PI*2); ctx.fill();
}
function drawDraft(){
  var ctx=DraftState.ctx, canvas=DraftState.canvas; if(!ctx||!canvas) return;
  var width=canvas._draftLogicalWidth||canvas.width, height=canvas._draftLogicalHeight||canvas.height;
  ctx.clearRect(0,0,width,height);
  paintDraftStrokes(ctx,DraftState.strokes,width,height);
}
function ensureDraftForCurrent(){
  // 学习模式全程不进草稿层：草稿工具条、画布整组不出现（见 quiz.css 的 quiz-study 兜底）。
  if(QuizState.isStudy) return;
  // 所有布局默认就处于草稿编辑态：书写只认手写笔/鼠标，手指只负责点选项，
  // 所以常驻画布不会挡住作答，无需先退出草稿。
  if(document.body.classList.contains('in-draft')) return;
  openDraft(QuizState.currentQuestionIndex);
}
function draftWriteArea(card){ return card && card.querySelector('.draft-write-area'); }
function draftWritableHeight(card){
  var area=draftWriteArea(card);
  return Math.max(1,area ? area.clientHeight : card.clientHeight);
}
function draftPreviewHost(card){ return draftWriteArea(card)||card; }
/* 答题区下沿：草稿画布必须贴到答题列下沿，不能再人为留 6px 空白。
   底栏到底吃掉答题列多少高度由 CSS 的 --qz-dock-inset 说了算（满宽底栏是整条；
   平板上底栏只占侧栏那一列时它是 0，此时底栏浮在画布之上，画布一路铺到屏幕底）。 */
function draftAreaBottom(){
  var scroller=quizScroller();
  var bottom=scroller===window?window.innerHeight:scroller.getBoundingClientRect().bottom;
  var dock=document.querySelector('.qz-dock');
  if(dock){
    var inset=parseFloat(getComputedStyle(document.body).getPropertyValue('--qz-dock-inset'))||0;
    if(inset>0.5) bottom=Math.min(bottom,dock.getBoundingClientRect().top);
  }
  return bottom;
}
/* 只有真要摆笔迹时，才按保存下来的画布尺寸留位。
   后端给每道题都存了一份空草稿（strokes 为 0，但带 coord_width/height，实测 852×692）；
   回顾态按它撑出 692px 空白书写区，下面的解析就被顶到首屏之外，看着就是"看不到解析了"。 */
function draftHasStrokes(draft){
  return !!(draft && Array.isArray(draft.strokes) && draft.strokes.length);
}
/* 可写区撑满答题区只在这一次计算：编辑画布和已存笔迹预览都读同一个 min-height，
   所以开草稿、存草稿、翻题、改窗口大小后笔迹都落回原位。回顾态下面还挂着解析，
   不主动铺屏，只按保存时记下的画布高度留位，避免笔迹被压扁。 */
function expandDraftArea(card,draft){
  var area=draftWriteArea(card); if(!area) return;
  area.style.minHeight='';
  // 历史回顾中的草稿画布是透明覆盖层，不参与题卡排版；解析紧接题面显示，
  // 旧草稿高度只决定覆盖画布尺寸，不给写入区撑高，否则解析会被推到首屏外。
  if(QuizState.isHistoryMode){
    if(QuizState.isWrongRecall){
      // 撑高幂等逻辑统一在 fillWrongRecallCard；这里只在开草稿/尺寸变化时复用它。
      fillWrongRecallCard(card);
    }
    // 错题回忆：题卡有 200ms 入场位移动画，动画途中量到的坐标会差 8px；
    // 落定后按最终位置重量一次画布，让笔迹与题面/解析逐像素对齐。
    if(QuizState.isWrongRecall && card.getAnimations && card.getAnimations().some(function(a){ return a.playState==='running'; })){
      card.addEventListener('animationend',function(){
        var ov=draftOverlay();
        if(ov&&ov.classList.contains('open')) resizeDraftCanvas();
      },{once:true});
    }
    return;
  }
  var box=area.getBoundingClientRect();
  var bottom=draftAreaBottom();
  // 每次都按当前视口重量：顶部草稿条开合会把题卡挪动几十像素，宁可让笔迹跟着缩放一点，
  // 也不能把画布留成固定高度——那样开草稿时画布底边会压到固定底栏上，挡住交卷/下一题。
  // （历史回顾态在上面已经返回，这里只走作答页把写入区撑到答题列下沿的分支。）
  var target=Math.max(box.height,Math.round(bottom-box.top));
  var stretched=target>box.height+1, finalH=stretched?Math.round(target):box.height;
  if(stretched) area.style.minHeight=finalH+'px';
  // 题卡被撑到答题列下沿（或底栏上沿）时，答题区自己的底部内边距就整段落在可视区之外：
  // 它只会让滚动容器多出一截空白——拖得动，滚下去什么都没有。撑满时把它归零；
  // 内容真的超出一屏时（stretched=false）保留，作为滚到底的余量。
  var wrap=area.closest?area.closest('.quiz-area'):null;
  if(wrap) wrap.classList.toggle('qz-filled',stretched&&box.top+finalH>=bottom-0.5);
  // 题卡入场动画（quiz-card-enter）会把整卡先下移 8px，动画途中量到的高度就少 8px，
  // 编辑画布和已存笔迹预览会差这一截。动画一结束按最终位置重量一次。
  if(card.getAnimations && card.getAnimations().some(function(a){ return a.playState==='running'; })){
    card.addEventListener('animationend',function(){
      var overlay=draftOverlay();
      if(overlay&&overlay.classList.contains('open')) resizeDraftCanvas();
      else refreshSavedDraftPreview(Number(card.getAttribute('data-i')));
    },{once:true});
  }
}
function resizeDraftCanvas(){
  var c=DraftState.canvas;
  var card=$qContainer && $qContainer.querySelector('.qc[data-i="'+DraftState.index+'"]');
  if(!c||!card) return;
  expandDraftArea(card,(QuizState.questions[DraftState.index]||{}).draft);
  var writeArea=draftWriteArea(card), area=(writeArea||card).getBoundingClientRect();
  // 可写区已由 expandDraftArea 撑到答题区下沿，画布与预览取同一片区域。
  var savedDraft=QuizState.questions[DraftState.index]&&QuizState.questions[DraftState.index].draft;
  // 有历史笔迹时沿用其保存尺寸；空草稿用当前题面尺寸，避免空画布凭旧尺寸遮住整块解析。
  var reuseSize=QuizState.isHistoryMode && draftHasStrokes(savedDraft);
  var width=reuseSize && Number(savedDraft.coord_width)
    ? Number(savedDraft.coord_width) : Math.max(1,(writeArea||card).clientWidth);
  var height=reuseSize && Number(savedDraft.coord_height)
    ? Number(savedDraft.coord_height) : draftWritableHeight(card);
  // 错题回忆：画布从写入区顶边一路盖到题卡底边（含解析区），解析上层也能落笔；
  // 有历史笔迹时与保存尺寸取大，既不裁旧笔迹也不留写不到的死角。
  if(QuizState.isWrongRecall){
    var need=Math.max(1,Math.round(card.getBoundingClientRect().bottom-area.top));
    if(height<need) height=need;
    // 保存坐标系跟画布实际尺寸对齐：解析区落笔的点也在坐标系内，
    // 写回原题后记录页按 coord_width/height 渲染预览才不会裁掉解析上的笔迹。
    DraftState.coordWidth=width;
    DraftState.coordHeight=height;
  }
  // 逻辑尺寸仍按 CSS 像素保存，内部按屏幕像素密度放大，细线边缘不再被低分辨率画布锯掉。
  var dpr=Math.min(3,Math.max(1,window.devicePixelRatio||1));
  c._draftLogicalWidth=width; c._draftLogicalHeight=height; c._draftDpr=dpr;
  c.width=Math.round(width*dpr); c.height=Math.round(height*dpr);
  c.getContext('2d').setTransform(dpr,0,0,dpr,0,0);
  // 草稿层打开时已挂到实际滚动容器 .mn 内。画布坐标改为容器内容坐标，
  // 浏览器滚动时会原生带着它移动，无需逐帧重绘。
  var scroller=quizScroller();
  var scrollerRect=scroller === window ? null : scroller.getBoundingClientRect();
  var scrollLeft=scroller === window ? window.scrollX : scroller.scrollLeft;
  var scrollTop=scroller === window ? window.scrollY : scroller.scrollTop;
  c.style.left=(area.left-(scrollerRect ? scrollerRect.left : 0)+scrollLeft)+'px';
  c.style.top=(area.top-(scrollerRect ? scrollerRect.top : 0)+scrollTop)+'px';
  c.style.width=width+'px'; c.style.height=height+'px';
  DraftState.ctx=c.getContext('2d'); drawDraft();
}
function openDraft(i){
  if(i<0||!QuizState.questions[i]) return;
  setTimeout(function(){
    DraftState.index=i; DraftState.strokes=JSON.parse(JSON.stringify((QuizState.questions[i].draft||{}).strokes||[]));
    setDraftTool(false);
    var card=$qContainer.querySelector('.qc[data-i="'+i+'"]'); if(card) card.classList.add('drafting');
    // 历史记录与作答页共用同一套草稿编辑器；历史模式只锁定选项作答，不锁定草稿。
    var overlay=draftOverlay(); DraftState.canvas=$('draftCanvas'); setDraftReadonly(overlay, false);
    // 画布只接收草稿笔划，手指仍由答题列负责滚动。
    if(DraftState.canvas) DraftState.canvas.style.touchAction='none';
    document.body.classList.add('in-draft');
    if($draftSubLabel) $draftSubLabel.textContent = '草稿 · Q' + (i + 1);
    // 草稿层必须和题卡位于同一滚动容器；否则 .mn 滚动只能靠 JS 逐帧搬动画布，必然掉帧。
    var scroller=quizScroller();
    if(scroller !== window && overlay.parentNode !== scroller) scroller.appendChild(overlay);
    overlay.classList.add('open'); overlay.setAttribute('aria-hidden','false');
    // 先把可写区撑到答题区下沿，再量坐标系，保证与关闭后的预览完全一致。
    expandDraftArea(card,(QuizState.questions[i]||{}).draft);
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
function setDraftReadonly(overlay, flag){
  if(!overlay) return;
  overlay.classList.toggle('readonly', !!flag);
  if($draftTools) $draftTools.classList.toggle('readonly', !!flag);
}
function closeDraft(){
  document.body.classList.remove('in-draft');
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
  document.querySelectorAll('#draftTools [data-action="draft-pen"],#draftTools [data-action="draft-eraser"]').forEach(function(button){
    button.classList.toggle('active', button.getAttribute('data-action') === (DraftState.eraser?'draft-eraser':'draft-pen'));
  });
}
function pointFromEvent(e,rect){
  var r=rect||DraftState.canvas.getBoundingClientRect(), p=e.touches?e.touches[0]:e;
  // 相对可书写区保存，展示和编辑都按同一比例还原。
  return [(p.clientX-r.left)/r.width,(p.clientY-r.top)/r.height];
}
/* 落笔压力采样：只取压感笔上报的 pointer pressure（0–1），直接映射到 0.5–4px。
   没有压感上报（鼠标、或只报固定值的笔）按中性压力画，不按速度推算；中间没有档位，压力变化多少，线宽就跟着变化多少。
   只做轻微平滑（新压力占 70%），减少硬件采样抖动但不制造明显滞后。 */
function sampleDraftPressure(e,stroke){
  var pressure=(e.pointerType==='pen'||e.pointerType==='stylus')?Number(e.pressure):NaN;
  var raw=(!isFinite(pressure)||pressure<0)?DRAFT_PRESSURE_NEUTRAL:Math.max(0,Math.min(1,pressure));
  stroke.pressure=stroke.pressure==null?raw:stroke.pressure*0.3+raw*0.7;
  return Math.round(stroke.pressure*1000)/1000;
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
  function isWritingPointer(e){
    // 小米 Pad 的手写笔通过 Pointer Events 上报为 pen；掌根/手指是 touch。
    // 允许 mouse 只为桌面调试；手指不书写，任何布局下都把点击交给下面的选项。
    return e.pointerType==='pen' || e.pointerType==='stylus' || e.pointerType==='mouse' || !e.pointerType;
  }
  function start(e){
    // 触屏需要把手势交给答题列滚动；手写笔一旦落在画布上则锁定为草稿手势，
    // 不允许浏览器把笔迹拖动解释成页面滚动。
    if(e.pointerType==='pen' || e.pointerType==='stylus' || e.pointerType==='mouse' || !e.pointerType){
      // 笔划由画布独占，不能让父级 .mn 启动滚动手势。
      c.style.touchAction='none';
    }else if(e.pointerType==='touch'){
      // 画布禁止原生手势是为了隔离手写笔；手指由这里接管并滚动真正的 .mn 容器。
      c.style.touchAction='none';
      DraftState.touchScrollY=e.clientY; DraftState.touchScrollX=e.clientX; DraftState.touchScrolling=true;
      var oldPointerEvents=c.style.pointerEvents;
      c.style.pointerEvents='none';
      var underneath=document.elementFromPoint(e.clientX,e.clientY);
      c.style.pointerEvents=oldPointerEvents;
      if(underneath){
        var lightboxTarget=underneath.closest && underneath.closest('img[data-lightbox-src]');
        if(lightboxTarget){
          // 延迟到抬指再打开，避开 WebView 在 pointerdown 后补发的 click，短按和长按都一致。
          DraftState.touchImageTarget=lightboxTarget;
          DraftState.touchImageX=e.clientX; DraftState.touchImageY=e.clientY;
        }else{
          /* 按在选项上不等于点了选项：这里只记下目标，等抬手时再看手指有没有移动。
             画布铺满整张题卡，答题列的上下滑动也从画布起手——按下即派发 click 的话，
             滑动时划过的选项会被顺带选中。按下/滑动/抬起都不选，只有原地轻点才选。 */
          if(!DraftState.touchTapTarget){
            DraftState.touchTapTarget=underneath;
            DraftState.touchTapPointerId=e.pointerId;
            DraftState.touchTapX=e.clientX; DraftState.touchTapY=e.clientY;
          }
        }
      }
      return;
    }
    if(!isWritingPointer(e)) return;
    // 触屏手指用于滚动答题列；只有手写笔/鼠标进入书写链路。
    if(e.pointerType==='touch') return;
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
    if(c.setPointerCapture && e.pointerId!=null){
      try{ c.setPointerCapture(e.pointerId); }catch(_e){}
    }
    DraftState.active={eraser:DraftState.eraser,points:[],pressure:null};
    var rect=DraftState.canvas.getBoundingClientRect();
    var point=pointFromEvent(e,rect);
    point.push(sampleDraftPressure(e,DraftState.active));
    DraftState.active.points.push(point);
    DraftState.strokes.push(DraftState.active);
  }
  function move(e){
    if(e.pointerType==='touch' && DraftState.touchScrolling){
      var host=quizScroller();
      if(host && host!==window){ host.scrollTop += DraftState.touchScrollY-e.clientY; host.scrollLeft += DraftState.touchScrollX-e.clientX; }
      else window.scrollBy(DraftState.touchScrollX-e.clientX,DraftState.touchScrollY-e.clientY);
      DraftState.touchScrollY=e.clientY; DraftState.touchScrollX=e.clientX;
      DraftState.touchImageTarget=null;
      return;
    }
    if(DraftState.multitouch || !DraftState.active || !hasPointer(e.pointerId)) return;
    e.preventDefault();
    var rect=DraftState.canvas.getBoundingClientRect();
    var point=pointFromEvent(e,rect);
    point.push(sampleDraftPressure(e,DraftState.active));
    DraftState.active.points.push(point);
    drawDraft();
  }
  function end(e){
    if(e.pointerType==='touch') DraftState.touchScrolling=false;
    if(e.pointerType==='touch' && DraftState.touchImageTarget){
      var target=DraftState.touchImageTarget;
      var dx=e.clientX-DraftState.touchImageX, dy=e.clientY-DraftState.touchImageY;
      DraftState.touchImageTarget=null;
      if(dx*dx+dy*dy<18*18 && target.isConnected){
        DraftState.suppressImageClickUntil=Date.now()+700;
        openImgLightbox(target.getAttribute('data-lightbox-src'));
      }
    }
    /* 手指轻点选项：抬手时位移在阈值内才把 click 补发给按下时记下的目标；
       移动过就是滑动，不选。位移阈值 18px 与图片灯箱同一口径。
       pointercancel 是手势被系统打断，不当成点击。 */
    if(e.pointerType==='touch' && DraftState.touchTapTarget){
      var tapTarget=DraftState.touchTapTarget;
      var tapDx=e.clientX-DraftState.touchTapX, tapDy=e.clientY-DraftState.touchTapY;
      DraftState.touchTapTarget=null; DraftState.touchTapPointerId=null;
      if(e.type==='pointerup' && tapDx*tapDx+tapDy*tapDy<18*18 && tapTarget.isConnected){
        tapTarget.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:e.clientX,clientY:e.clientY,view:window}));
      }
    }
    if(c.releasePointerCapture && e.pointerId!=null){
      try{ if(c.hasPointerCapture(e.pointerId)) c.releasePointerCapture(e.pointerId); }catch(_e){}
    }
    removePointer(e.pointerId);
    if(DraftState.pointers.length===0){
      c.style.touchAction='none';
      DraftState.active=null;
      DraftState.multitouch=false;
    }
  }
  c.addEventListener('pointerdown',start); c.addEventListener('pointermove',move); c.addEventListener('pointerup',end); c.addEventListener('pointercancel',end);
  window.addEventListener('resize',function(){
    if(draftOverlay()&&draftOverlay().classList.contains('open')) resizeDraftCanvas();
    else refreshSavedDraftPreview(QuizState.currentQuestionIndex);
  });
}
function drawDraftOnCanvas(canvas,draft){
  var ctx=canvas.getContext('2d');
  var width=canvas._draftLogicalWidth||canvas.width, height=canvas._draftLogicalHeight||canvas.height;
  ctx.clearRect(0,0,width,height);
  // 历史草稿也按当前可书写区重绘，保证和开启后的编辑画布完全一致。
  paintDraftStrokes(ctx,(draft&&draft.strokes)||[],width,height);
}
/* 一屏一题：已存草稿只画在当前卡上，作答页不再有整卷铺开的打印态。 */
function refreshSavedDraftPreview(index){
  if(!$qContainer) return;
  var question=QuizState.questions[index];
  var card=$qContainer.querySelector('.qc[data-i="'+index+'"]'); if(!card||!question) return;
  card.querySelectorAll('.saved-draft-preview').forEach(function(canvas){canvas.remove();});
  var draft=question.draft;
  // 先撑可写区再量尺寸：没有笔迹时也要撑开，翻到这一题直接落笔就是同一片区域。
  expandDraftArea(card,draft);
  if(!draft||!Array.isArray(draft.strokes)||!draft.strokes.length) return;
  var area=draftWriteArea(card);
  var width=QuizState.isHistoryMode && Number(draft.coord_width)
    ? Number(draft.coord_width) : Math.max(1,area ? area.clientWidth : card.clientWidth);
  var height=QuizState.isHistoryMode && Number(draft.coord_height)
    ? Number(draft.coord_height) : draftWritableHeight(card);
  var canvas=document.createElement('canvas');
  canvas.className='saved-draft-preview';
  var dpr=Math.min(3,Math.max(1,window.devicePixelRatio||1));
  canvas._draftLogicalWidth=width; canvas._draftLogicalHeight=height; canvas._draftDpr=dpr;
  canvas.width=Math.round(width*dpr); canvas.height=Math.round(height*dpr);
  canvas.style.width=width+'px'; canvas.style.height=height+'px';
  canvas.getContext('2d').setTransform(dpr,0,0,dpr,0,0);
  draftPreviewHost(card).appendChild(canvas); drawDraftOnCanvas(canvas,draft);
}
function saveDraft(){
  var i=DraftState.index, q=QuizState.questions[i];
  if(!q) return Promise.resolve();
  if(DraftState.saving) return DraftState.savePromise || Promise.resolve();
  // 错题回忆：草稿写回原会话的原始条目（错题本是原题的映射，不写假会话）；身份缺失时静默跳过，不打断翻题。
  var sid=QuizState.sessionId, iid=q.id;
  if(QuizState.isWrongRecall){
    sid=q.origSessionId||''; iid=q.origItemId||'';
    if(!sid||!iid) return Promise.resolve();
  }
  DraftState.saving=true;
  // version 4：笔画点从 [x,y] 变成 [x,y,落笔压力]（0–1，见 sampleDraftPressure）；旧草稿的 [x,y] 仍按中性 2px 渲染。
  var draft={version:4,coord_width:DraftState.coordWidth,coord_height:DraftState.coordHeight,strokes:DraftState.strokes};
  var scroller=quizScroller();
  var scrollTop=scroller === window ? window.scrollY : scroller.scrollTop;
  DraftState.savePromise=PracticeAPI.saveDraft(sid,iid,draft).then(function(){
    // 只更新当前题的草稿数据，不关闭常驻草稿层；翻题/离开时由调用方决定是否收尾。
    q.draft=draft;
    DraftState.saving=false;
    refreshSavedDraftPreview(i);
    if(scroller === window) window.scrollTo({top:scrollTop,behavior:'instant'});
    else scroller.scrollTop=scrollTop;
    return draft;
  }).catch(function(err){
    DraftState.saving=false;
    alert('草稿保存失败：'+err.message);
    throw err;
  });
  return DraftState.savePromise;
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
window.addEventListener('resize',function(){
  var open=!!(draftOverlay()&&draftOverlay().classList.contains('open'));
  // 横竖屏切换会改变手机/平板布局判定，工具胶囊要跟着回到该在的那一行。
  if(open) resizeDraftCanvas();
});

function updateBarTools(){
  var i = QuizState.currentQuestionIndex, q = QuizState.questions[i];
  var has = !!q;
  $copyBarBtns.forEach(function(btn){
    btn.setAttribute('data-question-index', i);
    btn.classList.toggle('is-hidden', !has);
    btn.classList.remove('copied');
  });
  // 打印键只给已成记录的套题（回顾态）：未作答交卷的套题不出现，也不占位。
  // 学习模式不是记录，不给打印键（打出的纸会带"未作答"字样，语义不对）。
  $printBarBtns.forEach(function(btn){ btn.classList.toggle('is-hidden', !has || !QuizState.isHistoryMode || QuizState.isStudy); });
}
function updateProgress(){
  var i = QuizState.currentQuestionIndex, total = QuizState.totalQuestions||0;
  updateSubmitVisibility();
  if($prFill) $prFill.style.transform = 'scaleX('+(total?(i+1)/total:0)+')';
  updatePanelSummary();
  if($plotEntryBtn){
    var q = QuizState.questions[i];
    var hasPlot = !!(q && Array.isArray(q.plotExpressions) && q.plotExpressions.some(function(v){ return typeof v==='string' && v.trim(); }));
    $plotEntryBtn.classList.toggle('is-hidden', !hasPlot);
  }
  updateBarTools();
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
  $resultActions.innerHTML = '<a href="records.html" class="btn btnp">答题记录</a>';
}
window.enableResultButtons = enableResultButtons;

function showSubmitResult(result, setInfo){
  var total=result.answered_count;
  var percentage=safePct(result.correct_count,total);
  $resultIcon.className='ri '+(percentage>=60?'g':'b');
  $resultIcon.textContent=percentage>=60?'✓':'✗';
  $resultScore.innerHTML=percentage+'<span class="u">%</span>';
  var detail=gradeLabel(percentage);
  // 提前交卷：题集里没做的题还在，告诉用户剩下几题、下次接着做。
  var left=setInfo && typeof setInfo.remaining==='number' ? setInfo.remaining : 0;
  if(left>0) detail+=' · 题集还剩 '+left+' 题';
  $resultDetail.textContent=detail;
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

/* 交卷是单向门：先给一次带数据摘要的确认，避免误触。 */
function requestSubmit(){
  if(QuizState.isPaused) return;
  var c = recCounts();
  var msg = '已答 '+c.answered+'/'+c.total+' 题'+(c.unanswered?('，未答 '+c.unanswered+' 题'):'')+
    '，用时 '+shellElapsed(elapsedSeconds())+'。';
  if(c.unanswered){
    msg += QuizState.sessionKind==='wrong_book'
      ? '只结算已答的题，未答的 '+c.unanswered+' 题留在错题本。'
      : '只结算已答的题，已答的题从题集移出，未答的 '+c.unanswered+' 题留在题集可以继续做。';
  }else{
    msg += QuizState.sessionKind==='wrong_book'
      ? '交卷后生成答题记录。'
      : '整套都答完了，交卷后这份题集会被移除。';
  }
  if(c.unanswered===0){ submitQuiz(); return; }
  if(!(window.PracticeShell && typeof PracticeShell.confirm === 'function')){
    if(window.confirm(msg)) submitQuiz();
    return;
  }
  PracticeShell.confirm('确认交卷？', msg, {okText:'交卷'}).then(function(ok){
    if(ok) submitQuiz();
  });
}

function submitQuiz(){
  if(QuizState.isPaused) return;
  QuizState.isSubmitting = true;
  SM.stopTimer();
  $submitBtn.classList.add('is-hidden'); $pauseBtn.classList.add('is-hidden');
  if(QuizState.sessionId){
    var sessionId=QuizState.sessionId;
    var elapsed=elapsedSeconds();
    $resultActions.innerHTML='<button class="btn btnp" disabled style="opacity:.5;cursor:default">提交中...</button>';
    // 只提交当前明确作答的题目；未作答题不发送 null，交给后端继续使用已落库草稿。
    var submittedAnswers=QuizState.questions.reduce(function(list,question,index){
      var answer=QuizState.userAnswers[index];
      if(answer) list.push({session_item_id:question.id,selected_answer:answer});
      return list;
    },[]);
    var draftSave = (draftOverlay() && draftOverlay().classList.contains('open'))
      ? saveDraft() : Promise.resolve();
    draftSave.then(function(){
      return flushAnswerSaves();
    }).then(function(){
      return PracticeAPI.submitPractice(sessionId,elapsed,submittedAnswers);
    }).then(function(data){
      if(!data || !data.result) throw new Error('交卷响应缺少成绩');
      showSubmitResult(data.result, data.question_set);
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
      // 题集由后端在交卷事务里处理：已答的题移出，没答的题留在题库；整套做完才删题集。
      QuizState.setId='';
      enableResultButtons();
    }).catch(function(error){
      if(error && error.submitted){
        QuizState.archivedFile=sessionId;
        enableResultButtons();
        alert(error.message+'\n请先到「答题记录」确认成绩。');
        return;
      }
      alert('交卷失败：'+(error&&error.message?error.message:error)+'\n题集未改动。');
      QuizState.isSubmitting = false;
      updateSubmitVisibility();
      $pauseBtn.classList.remove('is-hidden');
      $resultOverlay.classList.remove('s');
      document.body.style.overflow='';
    });
    return;
  }
  alert('当前练习未由后端创建，无法交卷');
  QuizState.isSubmitting = false;
  updateSubmitVisibility();
  $pauseBtn.classList.remove('is-hidden');
}

/* ---- 纸面：整卷从「答题记录」回顾态的打印键出，未成记录的套题不给这个键。
   屏上的这一层永远不上纸，出的仍是全站共享的那一张（PracticeRender.paperQuestionHtml）。 ---- */
function printPaperModel(q){
  // 答题页内部的题目对象字段很短，共享版式吃的是接口原字段，这里只做一次换算。
  return {
    stem:q.q, stem_format:q.stemFormat,
    options:Array.isArray(q.optionModels)?q.optionModels:[],
    assets:Array.isArray(q.assets)?q.assets:[],
    correct_answer:q.a, selected_answer:q.my,
    result:q.ok===true?'correct':q.ok===false?'wrong':''
  };
}

function paperHtml(){
  var h='', rows=[];
  // 纸面只出已作答的题（提前交卷口径），题号保留记录里的原位置：见 PracticeRender.paperSettledItems。
  var items=PracticeRender.paperSettledItems(QuizState.questions||[]);
  for(var i=0;i<items.length;i++){
    var model=printPaperModel(items[i].q);
    h+=PracticeRender.paperQuestionHtml(model,items[i].no-1);
    rows.push({q:model,no:items[i].no});
  }
  h+=PracticeRender.paperAnswerKeyHtml(PracticeRender.paperAnswerKeyRows(rows));
  return h;
}

/* ---- 回顾态顶栏的打印键：纸面仍走全站那一张（PracticeShell.printPaper + paperQuestionHtml），
   不在这里另起版式；作答中的套题压根没有这颗键，见 updateBarTools。 ---- */
function printQuizRecord(){
  var qs = QuizState.questions || [];
  if(!qs.length){ PracticeShell.toast('这套题还没有可打印的题目'); return; }
  var title = (QuizState.subject ? QuizState.subject + ' · ' : '') + '练习记录';
  if(PracticeShell.printPaper && PracticeShell.printPaper(title, paperHtml)) return;
  PracticeShell.printPage(title, function(){}, function(){});
}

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
  if($submitBtn) $submitBtn.onclick = requestSubmit;
  if($pauseBtn) $pauseBtn.onclick = pauseTimer;
  if($prevBtn) $prevBtn.onclick = function(){ stepQuestion(-1); };
  if($nextBtn) $nextBtn.onclick = function(){
    if(QuizState.isHistoryMode && !QuizState.isStudy){
      var next = nextWrongIndex(QuizState.currentQuestionIndex);
      if(next >= 0) gotoQuestion(next);
      return;
    }
    stepQuestion(1);
  };
  window.addEventListener('keydown', function(event){
    if(event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
    var t=event.target;
    if(t && (t.tagName==='INPUT'||t.tagName==='TEXTAREA'||t.tagName==='SELECT'||t.isContentEditable)) return;
    if(event.key==='ArrowLeft') stepQuestion(-1);
    else if(event.key==='ArrowRight'||event.key===' '){ event.preventDefault(); stepQuestion(1); }
  });
  window.addEventListener('pagehide', function(){
    if(!QuizState.isPaused && !QuizState.isHistoryMode) persistPracticeState('paused');
  });

  if(loadFromURL()) return;
  // 没有 set / record 参数时停在空题区，等后端数据到达（保持原行为）
})();

function copyQuestionStem(index, button){
  var question = QuizState.questions[index];
  if(!question) return;
  var text = String(question.q || '');
  var options = question.optionModels || normalizeOptions(question.o);
  if(options && options.length){
    text += '\n\n' + options.map(function(opt){
      // 错题练习乱序后，复制出去的字母跟屏上一致（dispKey），问豆包看到的题面才对得上。
      return (opt.dispKey || opt.key) + '. ' + opt.content;
    }).join('\n');
  }
  // 回顾态（错题回忆/记录回看/学习模式）补上我的选择和正解，题面和记录页问豆包一致；
  // 乱序题（有 origToDisp）换算成屏上字母，未乱序时原样返回。
  if(QuizState.isHistoryMode){
    var mine = displayLetters(question, String(question.my || '').trim());
    var right = displayLetters(question, String(question.a || '').trim());
    if(mine) text += '\n\n我的选择：' + mine;
    if(right) text += '\n正确答案：' + right;
  }
  if(!text) return;
  /* 复制走共享的 PracticeShell.copyText：答题页在 App 里是 http 非安全上下文，
     navigator.clipboard 不存在；本页原先自带的降级 textarea 没有 setSelectionRange，
     execCommand('copy') 直接返回 false，成功回调永远不触发——所以点了毫无反应。 */
  PracticeShell.copyText(text).then(function(ok){
    // 失败必须有反馈；成功只用图标变色。
    if(!ok){ PracticeShell.toast('复制失败，请长按题干手动复制'); return; }
    button.classList.add('copied');
    window.setTimeout(function(){ button.classList.remove('copied'); }, 1600);
    // 把题面递给豆包直接分析（真机原生桥进豆包 App，浏览器开 doubao.com 粘贴发送），
    // 静默执行不弹提示；text 在点击瞬间取自当前渲染题，不会带上一题。
    if(window.PracticeShell && typeof PracticeShell.askDoubao === 'function') PracticeShell.askDoubao(text, {quiet:true});
  });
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
  // 记录栏可能盖在题面上，先收起再开浮层，避免两层叠加。
  closeRecPanel();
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

// 删除错题本里的当前题
function handleDeleteWrongBookItem(){
  var q = QuizState.questions[QuizState.currentQuestionIndex];
  if(!q || !q.id){
    alert('无法获取当前题目信息');
    return;
  }
  /* 二次确认走共享对话框（贴主题），不再用原生 confirm；壳缺失时才降级原生。 */
  var proceed = function(){
    if(window.PracticeShell && typeof PracticeShell.confirm === 'function'){
      PracticeShell.confirm('删除这道错题？','删除后将同时从错题练习中移除此题。',{okText:'删除',danger:true})
        .then(function(ok){ if(ok) performDelete(); });
    }else{
      if(!confirm('确定要从错题本删除这道题吗？\n删除后将同时从错题练习中移除此题。')) return;
      performDelete();
    }
  };

  function performDelete(){
    var qid = q.id;
    PracticeAPI.deleteWrongBookItem(qid).then(function(result){
      if(result && result.ok){
        var idx = QuizState.currentQuestionIndex;
        QuizState.questions.splice(idx, 1);
        QuizState.totalQuestions = QuizState.questions.length;

        // 删完没有题了：留在错题回忆里给空态，不弹提醒、不跳记录页。
        if(QuizState.questions.length === 0){
          QuizState.currentQuestionIndex = 0;
          closeDraft();
          buildNumGrid();
          if($qContainer) $qContainer.innerHTML = '<div class="empty">错题本已清空</div>';
          updateNumGrid();
          updateNavButtons();
          updateProgress();
          refreshRecPanel();
          return;
        }

        // 少了一道题，后面题目的下标整体前移：作答、作答顺序、已读标记跟着搬，
        // 否则渲染下一道时会读到错位的答案。
        var answers = {};
        Object.keys(QuizState.userAnswers).forEach(function(key){
          var i = parseInt(key, 10);
          if(isNaN(i) || i === idx) return;
          answers[i > idx ? i - 1 : i] = QuizState.userAnswers[key];
        });
        QuizState.userAnswers = answers;
        answerOrder = answerOrder.filter(function(i){ return i !== idx; })
          .map(function(i){ return i > idx ? i - 1 : i; });
        if(window.__wrReviewedIds) window.__wrReviewedIds.delete(qid);

        // 删除位置上的新题就是原来的下一题；删的是最后一题时回落到新的末题。
        if(idx >= QuizState.questions.length){
          QuizState.currentQuestionIndex = QuizState.questions.length - 1;
        }

        // 与翻题同一套重渲染链：先收草稿层（画布还挂在被删的旧题卡上），
        // 题号导航按新题数重建，再刷新底栏/进度/记录栏，最后重新开草稿。
        // 删完不弹任何提醒、不退出错题回忆：直接落在被删题的下一题上。
        closeDraft();
        buildNumGrid();
        renderQuestion(QuizState.currentQuestionIndex);
        updateNumGrid();
        updateNavButtons();
        updateProgress();
        refreshRecPanel();
        ensureDraftForCurrent();
      } else {
        alert('删除失败：' + (result.error || '未知错误'));
      }
    }).catch(function(error){
      console.error('删除错题失败', error);
      alert('删除失败，请稍后重试');
    });
  }

  proceed();
}

function leaveQuizPage(){
  try{ flushAnswerSaves(); }catch(_e){}
  /* 错题回忆模式：离开前把停留的这道也标上（看过=标记），连同已读列表、草稿一起落库。 */
  if(QuizState.isWrongRecall){
    var wrLeaveQ=QuizState.questions[QuizState.currentQuestionIndex];
    if(wrLeaveQ&&wrLeaveQ.id) wrMarkRead(wrLeaveQ.id);
    wrSaveState({read:Array.from(window.__wrReviewedIds||[])});
    var wrLeaveOverlay=draftOverlay();
    var wrLeaveSave=(wrLeaveOverlay&&wrLeaveOverlay.classList.contains('open'))?saveDraft():null;
    if(wrLeaveSave&&typeof wrLeaveSave.then==='function'){
      wrLeaveSave.then(function(){ leaveQuizPageAfterDraftSave(); }).catch(function(){ leaveQuizPageAfterDraftSave(); });
    } else leaveQuizPageAfterDraftSave();
    return;
  }
  // 离开答题页前保存当前题草稿；草稿是常驻能力（所有布局默认开着），返回键不把它当开关。
  if(draftOverlay() && draftOverlay().classList.contains('open')){
    saveDraft().then(function(){ leaveQuizPageAfterDraftSave(); }).catch(function(){});
    return;
  }
  leaveQuizPageAfterDraftSave();
}
function leaveQuizPageAfterDraftSave(){
  var params = new URLSearchParams(window.location.search);
  /* 学习模式不是答题记录：原路返回（来路是题库），不能被"回顾态→答题记录"的规则劫走。 */
  if(QuizState.isStudy || params.has('study')){
    if(window.history.length > 1){
      window.history.back();
      return;
    }
    window.location.replace('questionbank.html');
    return;
  }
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

// 安卓壳的返回键通过 window.leaveQuizPage 交还给页面处理，删掉会让物理返回失效。
window.leaveQuizPage = leaveQuizPage;
window.addEventListener('keydown', function(event){ if(event.key === 'Escape') closeFunctionPlot(); });

window.addEventListener('pagehide', function(){ flushAnswerSaves(); });
window.addEventListener('beforeunload', function(){
  flushAnswerSaves();
  if(QuizState.isWrongRecall){
    var wrQuitQ=QuizState.questions[QuizState.currentQuestionIndex];
    if(wrQuitQ&&wrQuitQ.id) wrMarkRead(wrQuitQ.id);
    wrSaveState({read:Array.from(window.__wrReviewedIds||[])});
  }
});

/* 从后台/历史恢复的错题回忆页（bfcache 或壳没销毁的旧页）不会重跑 loadFromURL，
   会停在离开时的位置。恢复时拉最新已读集合，重新落位到第一条未标记的题，
   让"任何方式进入"都等于"没看过的第一题"。 */
window.addEventListener('pageshow', function(ev){
  if(!ev.persisted || !QuizState.isWrongRecall || !QuizState.questions.length) return;
  PracticeAPI.wrongRecallState().then(function(res){
    var ids=new Set((res&&res.reviewed_ids)||[]);
    var idx=0;
    for(var k=0;k<QuizState.questions.length;k++){
      var q=QuizState.questions[k];
      if(!(q&&q.id&&ids.has(q.id))){ idx=k; break; }
    }
    window.__wrReviewedIds=ids;
    var needMove=idx!==QuizState.currentQuestionIndex;
    var settle=function(){
      if(needMove){ closeDraft(); renderQuestion(idx); ensureDraftForCurrent(); }
      updateNavButtons(); updateProgress(); updateNumGrid();
    };
    // 换位前先把恢复页上可能新写的草稿存回原题，避免 closeDraft 丢笔迹。
    var ov=draftOverlay();
    var pending=(needMove&&ov&&ov.classList.contains('open'))?saveDraft():null;
    if(pending&&typeof pending.then==='function') pending.then(settle).catch(settle);
    else settle();
  }).catch(function(){});
});

document.addEventListener('click', function(event){
  if(Date.now()<DraftState.suppressImageClickUntil && event.target.closest('.img-lightbox')){
    event.stopPropagation();
    return;
  }
  var img = event.target.closest('img[data-lightbox-src]');
  if(img){ openImgLightbox(img.getAttribute('data-lightbox-src')); return; }
  var toRec = event.target.closest('[data-action="leave-to-records"]');
  if(toRec){ window.location.replace('records.html'); return; }
  var copyStem = event.target.closest('[data-action="copy-stem"]');
  // 点击时实时取当前题号：data-question-index 是 DOM 上的缓存，翻页窗口里可能滞后成上一题，
  // 有概率把上一题复制进剪贴板；currentQuestionIndex 与渲染永远同步。
  if(copyStem){ copyQuestionStem(QuizState.currentQuestionIndex, copyStem); return; }
  var printRec = event.target.closest('[data-action="print-record"]');
  if(printRec){ printQuizRecord(); return; }
  var openPlot = event.target.closest('[data-action="open-function-plot"]');
  if(openPlot){ openFunctionPlot(Number(openPlot.dataset.questionIndex)); return; }
  if(event.target.closest('[data-action="draft-undo"]')){ DraftState.strokes.pop(); drawDraft(); return; }
  if(event.target.closest('[data-action="draft-clear"]')){ DraftState.strokes=[]; drawDraft(); return; }
  if(event.target.closest('[data-action="draft-pen"]')){ setDraftTool(false); return; }
  if(event.target.closest('[data-action="draft-eraser"]')){ setDraftTool(true); return; }
  if(event.target.closest('[data-action="close-function-plot"]')){ event.preventDefault(); closeFunctionPlot(); return; }
  if(event.target.closest('[data-action="add-plot-function"]')){
    var plotList = $('quizFunctionList');
    if(plotList){ plotList.appendChild(plotRow('')); plotList.lastElementChild.querySelector('input').focus(); }
    return;
  }
  if(event.target.closest('[data-action="draw-plot-function"]')){ drawQuizFunctionPlot(); return; }
  if(event.target.closest('[data-action="reset-plot-view"]')){ resetQuizPlotRange(); return; }
  var plotEntry = event.target.closest('#plotEntryBtn');
  if(plotEntry){ openFunctionPlot(QuizState.currentQuestionIndex); return; }
  var wrong = event.target.closest('[data-action="goto-wrong"]');
  if(wrong){ gotoWrong(); return; }
  var backBtn = event.target.closest('#quizBackBtn');
  if(backBtn){ leaveQuizPage(); }
  var deleteWrongBookBtn = event.target.closest('#deleteWrongBookBtn');
  if(deleteWrongBookBtn){ handleDeleteWrongBookItem(); return; }
});

// 区间与对数轴控件：改动即实时重绘。
document.addEventListener('change', function(event){
  if(event.target.closest('#quizPlotXMin, #quizPlotXMax, #quizPlotLogY')) drawQuizFunctionPlot();
});

})();
