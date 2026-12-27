// UI interactions: FAQ, testimonials carousel placeholder, sticky behaviors
document.addEventListener('DOMContentLoaded', ()=>{
  // FAQ: allow only one open at a time
  document.querySelectorAll('.faq-item').forEach(d=>{
    d.addEventListener('toggle', (e)=>{
      if(!d.open) return; document.querySelectorAll('.faq-item').forEach(o=>{ if(o!==d) o.removeAttribute('open') });
    })
  });

  // Simple testimonial auto-rotate
  const tlist=document.querySelectorAll('.testimonial'); let tIndex=0;
  setInterval(()=>{
    if(tlist.length===0) return; tlist.forEach((t,i)=>t.style.transform=`translateX(${(i-tIndex)*110}%)`);
    tIndex=(tIndex+1)%tlist.length;
  },6000);

  // Show loading overlay on internal nav clicks for demo
  document.querySelectorAll('a').forEach(a=>{
    a.addEventListener('click', (e)=>{
      const href=a.getAttribute('href'); if(!href || href.startsWith('#') || href.startsWith('http')) return; const ov=document.getElementById('loadingOverlay'); if(ov){ov.style.display='flex'; setTimeout(()=>ov.style.display='none',600)}
    })
  });
});
