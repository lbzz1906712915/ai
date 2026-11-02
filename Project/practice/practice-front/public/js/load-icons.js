/* ================================================================
   注入 SVG 图标精灵（内联方式，兼容 file:// 协议）
   图标定义在 SVG <symbol> 中，通过 <use href="#id"/> 引用
   stroke="currentColor" 自动跟随主题色
   ================================================================ */
(function(){
  var svg='<svg xmlns="http://www.w3.org/2000/svg" style="display:none">'+
    '<symbol id="clipboard" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16 4h2a2 2 0 012 2v14a2 2 0 01-2 2H6a2 2 0 01-2-2V6a2 2 0 012-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/><line x1="8" y1="11" x2="16" y2="11"/><line x1="8" y1="15" x2="14" y2="15"/><line x1="8" y1="19" x2="12" y2="19"/></symbol>'+
    '<symbol id="doubao" viewBox="0 0 24 24" fill="currentColor" stroke="none"><path fill-rule="evenodd" d="M12 2.7C8 2.7 5.7 5.4 5.7 9.1L5.7 14.8C5.7 15.4 6.2 15.9 6.8 15.9L17.2 15.9C17.8 15.9 18.3 15.4 18.3 14.8L18.3 9.1C18.3 5.4 16 2.7 12 2.7ZM8.6 9.9C8.6 9.3 9.1 8.8 9.7 8.8L14.3 8.8C14.9 8.8 15.4 9.3 15.4 9.9L15.4 12.4C15.4 14.5 13.9 16.4 12 16.4C10.1 16.4 8.6 14.5 8.6 12.4Z"/><path d="M4.8 21.9C4.8 18.7 8 17 12 17C16 17 19.2 18.7 19.2 21.9Z"/></symbol>'+
    '<symbol id="search" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></symbol>'+
    '<symbol id="pencil" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.83 2.83 0 014 4L7.5 20.5 2 22l1.5-5.5z"/><path d="M14.5 5.5l4 4"/></symbol>'+
    '<symbol id="printer" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 6 3 18 3 18 9"/><rect x="3" y="9" width="18" height="8" rx="2"/><rect x="6" y="14" width="12" height="7" rx="1"/><circle cx="17.5" cy="12.5" r="1" fill="currentColor" stroke="none"/></symbol>'+
    '<symbol id="funnel" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4h18l-7 8.5V21l-4-2.5v-6z"/></symbol>'+
    '<symbol id="chart" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></symbol>'+
    '<symbol id="play" viewBox="0 0 24 24" fill="currentColor" stroke="none"><path d="M8 5v14l11-7z"/></symbol>'+
    '<symbol id="trash" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 011-1h4a1 1 0 011 1v2"/></symbol>'+
    '<symbol id="pause" viewBox="0 0 24 24" fill="currentColor" stroke="none"><rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/></symbol>'+
    '<symbol id="book" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 4h7a3 3 0 013 3v13a2.5 2.5 0 00-2.5-2.5H2z"/><path d="M22 4h-7a3 3 0 00-3 3v13a2.5 2.5 0 012.5-2.5H22z"/></symbol>'+
  '</svg>';
  var d=document.createElement('div');
  d.style='position:absolute;width:0;height:0;overflow:hidden';
  d.innerHTML=svg;
  document.body.insertBefore(d,document.body.firstChild);
})();
