// Accessibility helpers: skip-link focus, keyboard detection, announce region
(function(){
  // add role to main container
  document.addEventListener('DOMContentLoaded', ()=>{
    const main=document.getElementById('main-content'); if(main) main.setAttribute('role','main');

    // keyboard detection to show focus outlines
    let usingMouse=false;
    function handleFirstTab(e){ if(e.key==='Tab'){ document.body.classList.add('user-is-tabbing'); window.removeEventListener('keydown',handleFirstTab) }}
    window.addEventListener('keydown',handleFirstTab);

    // ensure skip link works for SPA-like flows
    const skip=document.querySelector('.skip-link'); if(skip){ skip.addEventListener('click', ()=>{const m=document.getElementById('main-content'); if(m){m.tabIndex=-1; m.focus(); m.removeAttribute('tabindex')}})}
  });
})();
