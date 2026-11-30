(() => {
  const choice=document.getElementById('appearanceChoice');
  if (!choice) return;
  const current=()=>document.documentElement.dataset.appearance==='classic'?'classic':'cozy';
  choice.value=current();
  choice.addEventListener('change',()=>{
    const next=choice.value==='classic'?'classic':'cozy';
    document.documentElement.dataset.appearance=next;
    try { localStorage.setItem('fanfan.appearance',next); } catch { /* Keep this tab usable. */ }
  });
})();
