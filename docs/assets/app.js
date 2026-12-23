
(function() {
  // Theme init
  const themes = ['light', 'dark', 'sepia'];
  const savedTheme = localStorage.getItem('book-theme') || 'light';
  document.documentElement.setAttribute('data-theme', savedTheme);
  updateThemeLabel(savedTheme);

  window.cycleTheme = function() {
    const cur = document.documentElement.getAttribute('data-theme') || 'light';
    const next = themes[(themes.indexOf(cur) + 1) % themes.length];
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('book-theme', next);
    updateThemeLabel(next);
  };

  function updateThemeLabel(t) {
    const el = document.getElementById('theme-btn');
    if (!el) return;
    el.textContent = t === 'dark' ? '🌙 Koyu' : (t === 'sepia' ? '📜 Sepya' : '☀️ Açık');
  }

  // Font size
  let fsize = parseFloat(localStorage.getItem('book-fsize') || '16.5');
  document.documentElement.style.setProperty('--font-size', fsize + 'px');
  window.adjustFont = function(delta) {
    fsize = Math.min(22, Math.max(13.5, fsize + delta));
    document.documentElement.style.setProperty('--font-size', fsize + 'px');
    localStorage.setItem('book-fsize', String(fsize));
  };

  // Sidebar mobile drawer
  window.toggleSidebar = function() {
    document.getElementById('sidebar').classList.toggle('open');
    document.getElementById('overlay').classList.toggle('show');
  };

  // Chapter accordion
  document.querySelectorAll('.chap-toggle').forEach(btn => {
    btn.addEventListener('click', () => {
      btn.parentElement.classList.toggle('open');
    });
  });

  // Reading progress & read lessons tracker
  const readSet = new Set(JSON.parse(localStorage.getItem('book-read-lessons') || '[]'));
  const currentLessonId = document.body.dataset.lessonId || '';

  if (currentLessonId) {
    localStorage.setItem('book-last-lesson', JSON.stringify({
      id: currentLessonId,
      href: window.location.pathname,
      title: document.body.dataset.lessonTitle || ''
    }));
  }

  function refreshReadUI() {
    document.querySelectorAll('.lesson-link[data-id]').forEach(a => {
      if (readSet.has(a.dataset.id)) a.classList.add('read');
      else a.classList.remove('read');
    });
    const stat = document.getElementById('read-count');
    const fill = document.getElementById('read-fill');
    if (stat) stat.textContent = readSet.size + ' / 70 Ders Okundu';
    if (fill) fill.style.width = Math.round((readSet.size / 70) * 100) + '%';
    const doneBtn = document.getElementById('mark-done-btn');
    if (doneBtn && currentLessonId) {
      const isDone = readSet.has(currentLessonId);
      doneBtn.classList.toggle('done', isDone);
      doneBtn.textContent = isDone ? '✓ Okundu' : 'Okundu Olarak İşaretle';
    }
  }
  refreshReadUI();

  window.toggleReadCurrent = function() {
    if (!currentLessonId) return;
    if (readSet.has(currentLessonId)) readSet.delete(currentLessonId);
    else readSet.add(currentLessonId);
    localStorage.setItem('book-read-lessons', JSON.stringify([...readSet]));
    refreshReadUI();
  };

  // Resume button on home page
  const resumeBtn = document.getElementById('resume-btn');
  if (resumeBtn) {
    try {
      const last = JSON.parse(localStorage.getItem('book-last-lesson') || 'null');
      if (last && last.id) {
        resumeBtn.href = last.id + '.html';
        resumeBtn.textContent = 'Kaldığın Yerden Devam Et →';
        resumeBtn.style.display = 'inline-block';
      }
    } catch (_) {}
  }

  // Copy code button
  window.copyCode = function(btn) {
    const code = btn.closest('.code-wrap').querySelector('pre code').innerText;
    navigator.clipboard.writeText(code).then(() => {
      const orig = btn.textContent;
      btn.textContent = 'Kopyalandı ✓';
      setTimeout(() => btn.textContent = orig, 1400);
    });
  };

  // Scroll progress bar & TOC highlight
  const pbar = document.getElementById('progress-bar');
  const tocLinks = [...document.querySelectorAll('.toc a')];
  const headings = tocLinks.map(a => document.getElementById(a.getAttribute('href').slice(1))).filter(Boolean);

  window.addEventListener('scroll', () => {
    const docH = document.documentElement.scrollHeight - window.innerHeight;
    if (pbar && docH > 0) {
      pbar.style.width = Math.min(100, (window.scrollY / docH) * 100) + '%';
    }
    if (headings.length) {
      let activeId = headings[0].id;
      for (const h of headings) {
        if (h.getBoundingClientRect().top <= 110) activeId = h.id;
      }
      tocLinks.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + activeId));
    }
  }, { passive: true });

  // Keyboard navigation (Left / Right arrows when not typing)
  document.addEventListener('keydown', (e) => {
    if (document.activeElement && ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
    if (e.key === 'ArrowLeft') {
      const prev = document.getElementById('prev-lesson');
      if (prev) window.location.href = prev.href;
    } else if (e.key === 'ArrowRight') {
      const next = document.getElementById('next-lesson');
      if (next) window.location.href = next.href;
    }
  });

  // Instant search
  const searchInput = document.getElementById('search-input');
  const navEl = document.getElementById('sidebar-nav');
  const resEl = document.getElementById('search-results');
  let searchData = null;

  if (searchInput) {
    searchInput.addEventListener('input', async () => {
      const q = searchInput.value.trim().toLowerCase();
      if (!q) {
        resEl.classList.remove('visible');
        navEl.style.display = 'block';
        return;
      }
      if (!searchData) {
        const prefix = document.body.dataset.rootPrefix || '';
        const resp = await fetch(prefix + 'search-index.json');
        searchData = await resp.json();
      }
      const prefix = document.body.dataset.rootPrefix || '';
      const hits = searchData.filter(item =>
        item.title.toLowerCase().includes(q) ||
        item.chapter.toLowerCase().includes(q) ||
        item.excerpt.toLowerCase().includes(q)
      ).slice(0, 20);

      navEl.style.display = 'none';
      resEl.classList.add('visible');
      if (!hits.length) {
        resEl.innerHTML = '<div style="padding:12px;font-size:0.84rem;color:var(--text-muted)">Sonuç bulunamadı.</div>';
        return;
      }
      resEl.innerHTML = hits.map(h =>
        `<a class="search-item" href="${prefix}${h.url}">
          <div class="search-item-chap">${h.chapter}</div>
          <div class="search-item-title">${h.title}</div>
          <div class="search-item-snip">${h.excerpt.slice(0, 120)}...</div>
        </a>`
      ).join('');
    });
  }
})();
