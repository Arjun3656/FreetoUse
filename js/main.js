// Core interactions for Examify AI - lightweight and dependency-free
document.addEventListener('DOMContentLoaded', () => {
  const legacyPage = window.location.pathname.split('/').pop();
  const legacySections = {
    'exam-details.html': 'exams',
    'scholarships.html': 'exams',
    'reminders.html': 'reminders',
    'ai-assistant.html': 'assistant',
    'news.html': 'overview',
    'profile.html': 'data',
    'login.html': 'dashboard',
    'register.html': 'dashboard'
  };
  if (legacySections[legacyPage]) {
    window.location.replace(`../index.html#${legacySections[legacyPage]}`);
    return;
  }
  // simple floating particle effect (canvas placeholder)
  try { initParticles(); } catch (e) { }

  // hero floating icons tilt (guard in case VanillaTilt isn't loaded)
  try {
    if (window.VanillaTilt) {
      document.querySelectorAll('.floating-circle').forEach(el => { VanillaTilt.init(el, { max: 8, speed: 350, glare: true, 'max-glare': 0.12 }) });
    }
  } catch (e) { console.warn('VanillaTilt init failed', e) }

  // settings toggle
  const settingsToggle = document.getElementById('settingsToggle');
  const settingsPanel = document.getElementById('settingsPanel');
  if (settingsToggle && settingsPanel) {
    settingsToggle.addEventListener('click', () => settingsPanel.classList.toggle('open'))
  }

  // PWA install prompt handler (deferred)
  let deferredPrompt;
  window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); deferredPrompt = e });
  const installBtn = document.getElementById('pwaInstallBtn');
  if (installBtn) installBtn.addEventListener('click', async () => { if (deferredPrompt) { deferredPrompt.prompt(); deferredPrompt = null } });
});

function initParticles() {
  const div = document.getElementById('particles');
  const canvas = document.createElement('canvas');
  canvas.style.position = 'absolute'; canvas.style.inset = '0'; div.appendChild(canvas);
  const ctx = canvas.getContext('2d');
  function resize() { canvas.width = div.clientWidth; canvas.height = div.clientHeight }
  resize(); window.addEventListener('resize', resize);
  const particles = []; const colors = ['#00c6ff', '#8b5cf6', '#3dd9ff'];
  for (let i = 0; i < 28; i++) { particles.push({ x: Math.random() * canvas.width, y: Math.random() * canvas.height, r: Math.random() * 2 + 0.6, c: colors[i % colors.length], dx: (Math.random() - 0.5) * 0.4, dy: (Math.random() - 0.5) * 0.4 }) }
  function frame() { ctx.clearRect(0, 0, canvas.width, canvas.height); particles.forEach(p => { p.x += p.dx; p.y += p.dy; if (p.x < 0) p.x = canvas.width; if (p.x > canvas.width) p.x = 0; if (p.y < 0) p.y = canvas.height; if (p.y > canvas.height) p.y = 0; ctx.beginPath(); ctx.fillStyle = p.c; ctx.globalAlpha = 0.16; ctx.shadowColor = p.c; ctx.shadowBlur = 18; ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2); ctx.fill(); ctx.globalAlpha = 1 }); requestAnimationFrame(frame) }
  requestAnimationFrame(frame);
}

// Lightweight utility: format countdown seconds -> hh:mm:ss
function formatCountdown(sec) { const h = Math.floor(sec / 3600); const m = Math.floor((sec % 3600) / 60); const s = sec % 60; return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` }

// Example: initialize simple countdowns for elements with data-countdown attribute
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('[data-countdown]').forEach(el => {
    const target = new Date(el.getAttribute('data-countdown'));
    function tick() { const diff = Math.max(0, Math.floor((target - new Date()) / 1000)); el.textContent = formatCountdown(diff); if (diff > 0) setTimeout(tick, 1000) }
    tick();
  });
});
