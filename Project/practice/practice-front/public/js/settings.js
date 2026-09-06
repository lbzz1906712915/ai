var Settings = (function(){
  function init(){
    if(!window.PracticeAPI) return Promise.reject(new Error('Practice API 未加载'));
    return PracticeAPI.health();
  }

  function isBackendReady(){
    return !!window.PracticeAPI;
  }

  return {
    init:init,
    isBackendReady:isBackendReady
  };
})();
