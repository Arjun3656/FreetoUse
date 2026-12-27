document.addEventListener("DOMContentLoaded", () => {
    const menuBtn = document.getElementById("menuBtn");
    const sidebar = document.getElementById("sidebar");

    if (menuBtn && sidebar) {
        menuBtn.addEventListener("click", () => sidebar.classList.toggle("active"));
    }

    /* PARTICLES (non-blocking) */
    for (let i = 0; i < 40; i++) {
        const particle = document.createElement("div");
        particle.className = "particle";
        Object.assign(particle.style, {
            position: "fixed",
            width: "4px",
            height: "4px",
            background: "#00c6ff",
            borderRadius: "50%",
            left: Math.random() * 100 + "%",
            top: Math.random() * 100 + "%",
            opacity: Math.random(),
            zIndex: "-1",
            animation: `floatParticle ${Math.random() * 10 + 5}s linear infinite`,
        });
        document.body.appendChild(particle);
    }

    const style = document.createElement("style");
    style.innerHTML = `@keyframes floatParticle{0%{transform:translateY(0);}100%{transform:translateY(-1000px);}}`;
    document.head.appendChild(style);

    /* SETTINGS PANEL */
    const settingsToggle = document.getElementById("settingsToggle");
    const settingsPanel = document.getElementById("settingsPanel");
    const heroSection = document.querySelector(".hero");
    const heroSwitch = document.getElementById("heroSwitch");

    if (!settingsToggle || !settingsPanel) {
        console.warn("Settings panel elements not found:", { settingsToggle: !!settingsToggle, settingsPanel: !!settingsPanel });
    } else {
        settingsToggle.addEventListener("click", () => {
            settingsPanel.classList.toggle("active");
            settingsToggle.classList.toggle("active");
        });
    }

    // remove any `flogin` element if present (user requested temporary removal)
    const flogin = document.querySelector('[id*="flogin"], [class*="flogin"]');
    if (flogin) flogin.remove();

    /* HERO TOGGLE (persisted) */
    if (!heroSection || !heroSwitch) {
        console.warn("Hero section or switch not found:", { heroSection: !!heroSection, heroSwitch: !!heroSwitch });
        return;
    }

    // restore saved state (default: visible) and helper to update ARIA
    const stored = localStorage.getItem("heroEnabled");
    const setHeroState = (enabled) => {
        if (enabled) {
            heroSection.classList.remove("hidden");
            heroSwitch.checked = true;
            heroSwitch.setAttribute('aria-checked', 'true');
            heroSection.setAttribute('aria-hidden', 'false');
        } else {
            heroSection.classList.add("hidden");
            heroSwitch.checked = false;
            heroSwitch.setAttribute('aria-checked', 'false');
            heroSection.setAttribute('aria-hidden', 'true');
        }
    };

    if (stored === "false") setHeroState(false); else setHeroState(true);

    heroSwitch.addEventListener("change", () => {
        const enabled = heroSwitch.checked;
        setHeroState(enabled);
        localStorage.setItem("heroEnabled", enabled ? "true" : "false");
    });

    // Top search button (simple behaviour - wire to actual search later)
    const topSearch = document.getElementById('topSearch');
    const searchBtn = document.querySelector('.search-btn');
    if (searchBtn && topSearch) {
        searchBtn.addEventListener('click', () => {
            const q = (topSearch.value || '').trim();
            if (!q) return topSearch.focus();
            console.log('Top search:', q);
        });
        topSearch.addEventListener('keydown', (e) => { if (e.key === 'Enter') searchBtn.click(); });
    }
});