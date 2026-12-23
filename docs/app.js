/**
 * NightSignal v2.0 — Vanilla ES Module Application
 * Zero-build, pure-Chinese quiet slow-reading magazine with safe Markdown rendering,
 * scroll-memory restoration, offline IndexedDB shelf, and PWA service worker.
 */

import {
  exportShelfJson,
  getAllShelfArticles,
  removeArticleFromShelf,
  saveArticleToShelf,
} from './db.js';

const CATEGORY_LABELS = {
  playbooks: 'AI 应用与玩法',
  builders: '爆款项目与变现',
  engineering: '技术深水区',
  cognition: '深度认知',
};

const GENRE_LABELS = {
  essay: '深度长文',
  playbook: '实战拆解',
};

const PREFS_KEY = 'ns_prefs';
const PROGRESS_KEY = 'ns_progress';

const state = {
  indexData: null,
  currentIssueDate: '',
  currentIssue: null,
  filter: 'all',
  shelfMap: new Map(),
  progressMap: {},
  prefs: {
    theme: 'warm-ink',
    fontSize: 18,
    lineHeight: 1.85,
    fontFamily: 'sans',
  },
  activeArticle: null,
  activeList: [],
  focusedIndex: -1,
  tocObserver: null,
  scrollTimer: null,
  toastTimer: null,
};

const $ = (id) => document.getElementById(id);

/* ==================== Security & Safe Markdown Renderer ==================== */

export function escapeHtml(str) {
  return String(str == null ? '' : str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeUrl(raw) {
  const s = String(raw || '').trim();
  if (/^https?:\/\/[^\s"'<>]+$/i.test(s)) {
    return escapeHtml(s);
  }
  return '';
}

function renderInlineMarkdown(rawText) {
  // 1. Escape ALL raw HTML first so no external payload can ever inject tags
  const codeTokens = [];
  let text = escapeHtml(rawText);

  // Stash inline code spans so bold/italic regexes never alter code
  text = text.replace(/`([^`\n]+)`/g, (_, code) => {
    const idx = codeTokens.length;
    codeTokens.push(`<code>${code}</code>`);
    return `\u0000CODE${idx}\u0000`;
  });

  // Safe links [label](https://...)
  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => {
    const clean = safeUrl(url.replace(/&amp;/g, '&'));
    if (!clean) return label;
    return `<a href="${clean}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  });

  // Bold & italic
  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  text = text.replace(/\*([^*\n]+)\*/g, '<em>$1</em>');

  // Restore inline code spans
  text = text.replace(/\u0000CODE(\d+)\u0000/g, (_, i) => codeTokens[Number(i)] || '');
  return text;
}

function renderMarkdownSafe(markdownText, collectToc = false) {
  const src = String(markdownText || '').replace(/\r\n?/g, '\n');
  const lines = src.split('\n');
  const htmlParts = [];
  const toc = [];
  let headingCounter = 0;
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block (``` or ````)
    const fenceMatch = line.match(/^\s*(`{3,})([a-zA-Z0-9_+#.-]*)\s*$/);
    if (fenceMatch) {
      const fence = fenceMatch[1];
      const lang = escapeHtml(fenceMatch[2] || 'code');
      const codeLines = [];
      i += 1;
      while (i < lines.length && !new RegExp(`^\\s*${fence}\\s*$`).test(lines[i])) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      const escapedCode = escapeHtml(codeLines.join('\n'));
      htmlParts.push(
        `<div class="code-block-wrap">` +
          `<div class="code-block-bar"><span>${lang}</span><button type="button" class="code-copy-btn">复制</button></div>` +
          `<pre><code>${escapedCode}</code></pre>` +
        `</div>`
      );
      continue;
    }

    // Horizontal rule
    if (/^(?:---+|\*\*\*+|___+)$/.test(trimmed)) {
      htmlParts.push('<hr>');
      i += 1;
      continue;
    }

    // Headings (# .. ####)
    const hMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (hMatch) {
      const level = Math.min(4, Math.max(2, hMatch[1].length));
      const rawTitle = hMatch[2].trim();
      headingCounter += 1;
      const hid = `sec-${headingCounter}`;
      if (collectToc && (level === 2 || level === 3)) {
        toc.push({ id: hid, level, text: rawTitle });
      }
      htmlParts.push(`<h${level} id="${hid}">${renderInlineMarkdown(rawTitle)}</h${level}>`);
      i += 1;
      continue;
    }

    // Markdown table
    if (
      line.includes('|') &&
      i + 1 < lines.length &&
      /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[i + 1])
    ) {
      const parseRow = (r) =>
        r
          .trim()
          .replace(/^\|/, '')
          .replace(/\|$/, '')
          .split('|')
          .map((c) => c.trim());
      const headers = parseRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        rows.push(parseRow(lines[i]));
        i += 1;
      }
      const thead = `<thead><tr>${headers.map((h) => `<th>${renderInlineMarkdown(h)}</th>`).join('')}</tr></thead>`;
      const tbody = `<tbody>${rows
        .map((r) => `<tr>${r.map((c) => `<td>${renderInlineMarkdown(c)}</td>`).join('')}</tr>`)
        .join('')}</tbody>`;
      htmlParts.push(`<div class="table-scroll"><table>${thead}${tbody}</table></div>`);
      continue;
    }

    // Blockquote
    if (/^\s*>\s?/.test(line)) {
      const qLines = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        qLines.push(lines[i].replace(/^\s*>\s?/, ''));
        i += 1;
      }
      const inner = qLines
        .join('\n')
        .split(/\n{2,}/)
        .map((p) => `<p>${renderInlineMarkdown(p.replace(/\n/g, ' '))}</p>`)
        .join('');
      htmlParts.push(`<blockquote>${inner}</blockquote>`);
      continue;
    }

    // Unordered list
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*+]\s+/, '').trim());
        i += 1;
      }
      htmlParts.push(`<ul>${items.map((it) => `<li>${renderInlineMarkdown(it)}</li>`).join('')}</ul>`);
      continue;
    }

    // Ordered list
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, '').trim());
        i += 1;
      }
      htmlParts.push(`<ol>${items.map((it) => `<li>${renderInlineMarkdown(it)}</li>`).join('')}</ol>`);
      continue;
    }

    // Paragraph
    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^\s*(?:`{3,}|#{1,4}\s+|>\s?|[-*+]\s+|\d+\.\s+|---+|\*\*\*+)/.test(lines[i])
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    htmlParts.push(`<p>${renderInlineMarkdown(paraLines.join(' '))}</p>`);
  }

  return { html: htmlParts.join('\n'), toc };
}

/* ==================== Preferences & Progress Persistence ==================== */

function loadLocalState() {
  try {
    const p = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}');
    state.prefs = {
      theme: p.theme === 'deep-slate' ? 'deep-slate' : 'warm-ink',
      fontSize: [16, 18, 20, 22].includes(Number(p.fontSize)) ? Number(p.fontSize) : 18,
      lineHeight: Number(p.lineHeight) === 2.05 ? 2.05 : 1.85,
      fontFamily: p.fontFamily === 'serif' ? 'serif' : 'sans',
    };
  } catch {
    // defaults remain
  }
  try {
    const prog = JSON.parse(localStorage.getItem(PROGRESS_KEY) || '{}');
    state.progressMap = prog && typeof prog === 'object' ? prog : {};
  } catch {
    state.progressMap = {};
  }
}

function applyPrefs() {
  const root = document.documentElement;
  root.dataset.theme = state.prefs.theme;
  root.dataset.font = state.prefs.fontFamily;
  root.style.setProperty('--reader-font-size', `${state.prefs.fontSize}px`);
  root.style.setProperty('--reader-line-height', String(state.prefs.lineHeight));
  const meta = $('meta-theme-color');
  if (meta) {
    meta.setAttribute('content', state.prefs.theme === 'deep-slate' ? '#111317' : '#141312');
  }
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(state.prefs));
  } catch {}
  syncPrefsPanelUI();
}

function syncPrefsPanelUI() {
  document.querySelectorAll('[data-pref-theme]').forEach((btn) => {
    btn.classList.toggle('is-active', btn.dataset.prefTheme === state.prefs.theme);
  });
  document.querySelectorAll('[data-pref-size]').forEach((btn) => {
    btn.classList.toggle('is-active', Number(btn.dataset.prefSize) === state.prefs.fontSize);
  });
  document.querySelectorAll('[data-pref-lh]').forEach((btn) => {
    btn.classList.toggle('is-active', Number(btn.dataset.prefLh) === state.prefs.lineHeight);
  });
  document.querySelectorAll('[data-pref-font]').forEach((btn) => {
    btn.classList.toggle('is-active', btn.dataset.prefFont === state.prefs.fontFamily);
  });
}

function saveProgress(articleId, patch) {
  const prev = state.progressMap[articleId] || { pct: 0, completed: false, scrollTop: 0 };
  const next = {
    ...prev,
    ...patch,
    pct: Math.max(prev.pct || 0, Math.min(100, Math.round(patch.pct ?? prev.pct ?? 0))),
    completed: Boolean(prev.completed || patch.completed || (patch.pct ?? 0) >= 94),
    updatedAt: Date.now(),
  };
  state.progressMap[articleId] = next;
  try {
    localStorage.setItem(PROGRESS_KEY, JSON.stringify(state.progressMap));
  } catch {}
}

function showToast(msg, ms = 2800) {
  const el = $('toast');
  if (!el) return;
  el.textContent = msg;
  el.classList.remove('is-hidden');
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => {
    el.classList.add('is-hidden');
  }, ms);
}

/* ==================== Data Loading ==================== */

async function loadShelfCache() {
  const rows = await getAllShelfArticles();
  state.shelfMap.clear();
  for (const r of rows) {
    state.shelfMap.set(r.id, r);
  }
  const badge = $('shelf-count-badge');
  if (badge) badge.textContent = String(state.shelfMap.size);
}

async function loadIndexAndLatest() {
  const resp = await fetch('./issues/index.json', { cache: 'no-cache' });
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  const data = await resp.json();
  state.indexData = data;
  const issues = data.issues || [];

  const select = $('issue-select');
  select.innerHTML = '';
  for (const iss of issues) {
    const opt = document.createElement('option');
    opt.value = iss.date;
    opt.textContent = `${iss.date} · ${iss.article_count} 篇`;
    select.appendChild(opt);
  }

  const hashDate = new URLSearchParams(window.location.search).get('issue');
  const initialDate = issues.some((i) => i.date === hashDate) ? hashDate : data.latest || (issues[0] && issues[0].date);
  if (initialDate) {
    select.value = initialDate;
    await loadIssue(initialDate);
  }
}

async function loadIssue(dateStr) {
  state.currentIssueDate = dateStr;
  const resp = await fetch(`./issues/${encodeURIComponent(dateStr)}.json`);
  if (!resp.ok) throw new Error(`无法加载期次 ${dateStr}`);
  state.currentIssue = await resp.json();
  renderDirectory();
}

/* ==================== Directory Rendering ==================== */

function getFilteredArticles() {
  if (state.filter === 'shelf') {
    return Array.from(state.shelfMap.values());
  }
  const list = (state.currentIssue && state.currentIssue.articles) || [];
  if (state.filter === 'all') return list;
  if (state.filter === 'unread') {
    return list.filter((a) => !(state.progressMap[a.id] && state.progressMap[a.id].completed));
  }
  if (state.filter.startsWith('cat:')) {
    const cat = state.filter.slice(4);
    return list.filter((a) => a.category === cat);
  }
  if (state.filter.startsWith('genre:')) {
    const g = state.filter.slice(6);
    return list.filter((a) => a.genre === g);
  }
  return list;
}

function renderDirectory() {
  const issue = state.currentIssue;
  if (issue) {
    const all = issue.articles || [];
    const doneCount = all.filter((a) => state.progressMap[a.id] && state.progressMap[a.id].completed).length;
    const pct = all.length ? Math.round((doneCount / all.length) * 100) : 0;
    $('issue-title-display').textContent = issue.issue_title || `NightSignal · ${issue.date}`;
    $('issue-stats-text').textContent = `${all.length} 篇深度长文 · 约 ${issue.total_read_min || 0} 分钟慢读 · 已读完 ${doneCount}/${all.length}`;
    $('editor-note').textContent = issue.editor_note || '';
    $('issue-progress-fill').style.width = `${pct}%`;
  }

  const list = getFilteredArticles();
  state.activeList = list;
  state.focusedIndex = -1;

  const container = $('article-list');
  if (!list.length) {
    const msg =
      state.filter === 'shelf'
        ? '书架目前还是空的。阅读时点击右上角 ☆ 即可将完整纯中文文章永久离线保存到本机书架。'
        : '当前筛选条件下没有文章。';
    container.innerHTML = `<div class="empty-state">${escapeHtml(msg)}</div>`;
    return;
  }

  const frag = document.createDocumentFragment();
  list.forEach((art, idx) => {
    const prog = state.progressMap[art.id];
    const isStarred = state.shelfMap.has(art.id);
    const isDone = Boolean(prog && prog.completed);
    const pct = prog ? prog.pct || 0 : 0;

    let statusHtml = '<span class="status-label">未读</span>';
    if (isDone) {
      statusHtml = '<span class="status-label is-done">✓ 已读完</span>';
    } else if (pct > 3) {
      statusHtml = `<span class="status-label is-reading">读至 ${pct}%</span>`;
    }

    const card = document.createElement('article');
    card.className = `article-card${isDone ? ' is-completed' : ''}`;
    card.tabIndex = 0;
    card.dataset.articleId = art.id;
    card.dataset.index = String(idx);

    const catLabel = CATEGORY_LABELS[art.category] || art.category;
    const genreLabel = GENRE_LABELS[art.genre] || art.genre;
    const genreClass = art.genre === 'playbook' ? 'badge-genre-playbook' : 'badge-genre-essay';
    const numStr = String(idx + 1).padStart(2, '0');
    const tagsHtml = (art.tags || []).map((t) => `<span class="tag-pill">#${escapeHtml(t)}</span>`).join('');

    card.innerHTML =
      `<div class="card-kicker">` +
        `<div class="card-kicker-left">` +
          `<span class="card-index">${numStr}</span>` +
          `<span class="badge-cat">${escapeHtml(catLabel)}</span>` +
          `<span class="badge-genre ${genreClass}">${escapeHtml(genreLabel)}</span>` +
          `<span class="card-source">${escapeHtml(art.source_label || art.author || '')}</span>` +
        `</div>` +
        `<span class="card-readtime">${escapeHtml(art.read_min || 8)} 分钟慢读</span>` +
      `</div>` +
      `<h2 class="card-title">${escapeHtml(art.title_zh)}</h2>` +
      `<p class="card-thesis">${escapeHtml(art.thesis_zh)}</p>` +
      `<div class="card-footer">` +
        `<div class="card-tags">${tagsHtml}</div>` +
        `<div class="card-status-group">` +
          `${isStarred ? '<span class="status-starred">★ 已收藏</span>' : ''}` +
          `${statusHtml}` +
        `</div>` +
      `</div>`;

    card.addEventListener('click', () => openArticle(art, true));
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openArticle(art, true);
      }
    });
    frag.appendChild(card);
  });

  container.innerHTML = '';
  container.appendChild(frag);
}

/* ==================== Immersive Reader ==================== */

function openArticle(article, pushHistory = true) {
  state.activeArticle = article;
  closePrefsPanel();

  const catLabel = CATEGORY_LABELS[article.category] || article.category;
  const genreLabel = GENRE_LABELS[article.genre] || article.genre;
  const genreClass = article.genre === 'playbook' ? 'badge-genre-playbook' : 'badge-genre-essay';

  $('reader-topbar-title').textContent = article.title_zh;
  $('reader-kicker').innerHTML =
    `<span class="badge-cat">${escapeHtml(catLabel)}</span>` +
    `<span class="badge-genre ${genreClass}">${escapeHtml(genreLabel)}</span>` +
    `<span>${escapeHtml(article.source_label || '')}</span>`;
  $('reader-title').textContent = article.title_zh;

  const metaParts = [
    article.author ? `作者：${article.author}` : '',
    article.published_at ? `发布：${article.published_at}` : '',
    `约 ${article.word_count_zh || 0} 字 · ${article.read_min || 8} 分钟慢读`,
  ].filter(Boolean);
  $('reader-meta-line').textContent = metaParts.join(' · ');
  $('reader-thesis').textContent = article.thesis_zh || '';

  // Origin link
  const originEl = $('reader-origin-link');
  const safeOrigin = safeUrl(article.url);
  if (safeOrigin) {
    originEl.href = article.url;
    originEl.classList.remove('is-hidden');
  } else {
    originEl.classList.add('is-hidden');
  }

  // Body + TOC
  const { html, toc } = renderMarkdownSafe(article.body_md, true);
  const bodyEl = $('reader-body');
  bodyEl.innerHTML = html;
  wireCodeCopyButtons(bodyEl);
  renderToc(toc);

  // Community chamber
  const commChamber = $('reader-community-chamber');
  if (article.community_md && article.community_md.trim()) {
    const commRendered = renderMarkdownSafe(article.community_md, false);
    $('reader-community-body').innerHTML = commRendered.html;
    const linksEl = $('reader-discussion-links');
    const validLinks = (article.discussion_urls || []).filter((u) => safeUrl(u));
    linksEl.innerHTML = validLinks
      .map((u, idx) => `<a href="${safeUrl(u)}" target="_blank" rel="noopener noreferrer">查看原社区讨论 #${idx + 1} ↗</a>`)
      .join('');
    commChamber.classList.remove('is-hidden');
  } else {
    commChamber.classList.add('is-hidden');
  }

  // Reflection chamber
  const reflRendered = renderMarkdownSafe(article.reflection_md || '', false);
  $('reader-reflection-body').innerHTML = reflRendered.html;

  // Bookmark button & Prev/Next controls
  updateBookmarkButtonUI();
  updateReaderFooterNav();

  // Switch views
  $('directory-view').classList.add('is-hidden');
  const rv = $('reader-view');
  rv.classList.remove('is-hidden');
  rv.setAttribute('aria-hidden', 'false');

  if (pushHistory) {
    try {
      history.pushState({ view: 'reader', articleId: article.id }, '', `#article-${encodeURIComponent(article.id)}`);
    } catch {}
  }

  // Restore saved reading position or start at top
  const prog = state.progressMap[article.id];
  if (prog && !prog.completed && prog.scrollTop > 120) {
    requestAnimationFrame(() => {
      window.scrollTo({ top: prog.scrollTop, behavior: 'instant' });
      updateScrollProgress();
      showToast('已回到上次阅读位置', 3000);
    });
  } else {
    window.scrollTo({ top: 0, behavior: 'instant' });
    updateScrollProgress();
  }
}

function closeReader(fromPopstate = false) {
  if (!state.activeArticle) return;
  if (state.tocObserver) {
    state.tocObserver.disconnect();
    state.tocObserver = null;
  }
  state.activeArticle = null;
  $('reader-view').classList.add('is-hidden');
  $('reader-view').setAttribute('aria-hidden', 'true');
  $('directory-view').classList.remove('is-hidden');
  renderDirectory();
  if (!fromPopstate && window.location.hash.startsWith('#article-')) {
    try {
      history.back();
    } catch {
      window.location.hash = '';
    }
  }
}

function wireCodeCopyButtons(container) {
  container.querySelectorAll('.code-copy-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const pre = btn.closest('.code-block-wrap')?.querySelector('pre code');
      if (!pre) return;
      try {
        await navigator.clipboard.writeText(pre.textContent || '');
        const old = btn.textContent;
        btn.textContent = '已复制';
        setTimeout(() => {
          btn.textContent = old;
        }, 1600);
      } catch {
        showToast('复制失败，请手动选中复制');
      }
    });
  });
}

function renderToc(toc) {
  const desktopList = $('reader-toc-list');
  const mobileList = $('mobile-toc-list');
  const mobileDetails = $('mobile-toc-details');
  const aside = $('reader-toc-aside');

  if (!toc.length) {
    desktopList.innerHTML = '';
    mobileList.innerHTML = '';
    mobileDetails.classList.add('is-hidden');
    aside.style.visibility = 'hidden';
    return;
  }

  aside.style.visibility = 'visible';
  mobileDetails.classList.remove('is-hidden');
  mobileDetails.open = false;

  const html = toc
    .map(
      (item) =>
        `<a class="toc-link toc-level-${item.level}" href="#${escapeHtml(item.id)}" data-toc-id="${escapeHtml(item.id)}">${escapeHtml(item.text)}</a>`
    )
    .join('');

  desktopList.innerHTML = html;
  mobileList.innerHTML = html;

  const bindJump = (rootEl) => {
    rootEl.querySelectorAll('.toc-link').forEach((link) => {
      link.addEventListener('click', (e) => {
        e.preventDefault();
        const target = document.getElementById(link.dataset.tocId);
        if (target) {
          target.scrollIntoView({ behavior: 'smooth', block: 'start' });
          mobileDetails.open = false;
        }
      });
    });
  };
  bindJump(desktopList);
  bindJump(mobileList);

  if (state.tocObserver) state.tocObserver.disconnect();
  const headings = toc.map((t) => document.getElementById(t.id)).filter(Boolean);
  if (headings.length && 'IntersectionObserver' in window) {
    state.tocObserver = new IntersectionObserver(
      (entries) => {
        const visible = entries.filter((en) => en.isIntersecting);
        if (!visible.length) return;
        const activeId = visible[0].target.id;
        desktopList.querySelectorAll('.toc-link').forEach((a) => {
          a.classList.toggle('is-active', a.dataset.tocId === activeId);
        });
      },
      { rootMargin: '-70px 0px -65% 0px', threshold: 0.1 }
    );
    headings.forEach((h) => state.tocObserver.observe(h));
  }
}

function getAdjacentArticles() {
  const list = state.activeList || [];
  const idx = list.findIndex((a) => state.activeArticle && a.id === state.activeArticle.id);
  return {
    idx,
    prev: idx > 0 ? list[idx - 1] : null,
    next: idx >= 0 && idx < list.length - 1 ? list[idx + 1] : null,
  };
}

function updateReaderFooterNav() {
  const { prev, next } = getAdjacentArticles();
  const completeBtn = $('reader-complete-next-btn');
  if (next) {
    completeBtn.textContent = `✓ 读完本篇 · 下一篇：《${next.title_zh}》`;
  } else {
    completeBtn.textContent = '✓ 读完本篇 · 返回期刊目录';
  }
  $('reader-prev-btn').disabled = !prev;
  $('reader-next-btn').disabled = !next;
}

function updateBookmarkButtonUI() {
  const btn = $('reader-bookmark-btn');
  if (!state.activeArticle) return;
  const starred = state.shelfMap.has(state.activeArticle.id);
  btn.textContent = starred ? '★' : '☆';
  btn.classList.toggle('is-starred', starred);
  btn.title = starred ? '已收藏到离线书架（点击移除）' : '收藏到离线书架 (S)';
}

async function toggleBookmarkCurrent() {
  const art = state.activeArticle;
  if (!art) return;
  if (state.shelfMap.has(art.id)) {
    await removeArticleFromShelf(art.id);
    state.shelfMap.delete(art.id);
    showToast('已从离线书架移出');
  } else {
    const saved = await saveArticleToShelf(art, state.currentIssueDate);
    state.shelfMap.set(art.id, saved);
    showToast('已永久保存到本机离线书架');
  }
  const badge = $('shelf-count-badge');
  if (badge) badge.textContent = String(state.shelfMap.size);
  updateBookmarkButtonUI();
}

function updateScrollProgress() {
  if (!state.activeArticle) return;
  const docEl = document.documentElement;
  const maxScroll = Math.max(1, docEl.scrollHeight - window.innerHeight);
  const top = Math.max(0, window.scrollY || docEl.scrollTop || 0);
  const pct = Math.min(100, Math.round((top / maxScroll) * 100));
  const bar = $('reader-progress-bar');
  if (bar) bar.style.width = `${pct}%`;

  clearTimeout(state.scrollTimer);
  state.scrollTimer = setTimeout(() => {
    if (!state.activeArticle) return;
    saveProgress(state.activeArticle.id, { pct, scrollTop: Math.round(top) });
  }, 220);
}

/* ==================== Prefs Panel & Taste Calibration Export ==================== */

function openPrefsPanel() {
  $('prefs-backdrop').classList.remove('is-hidden');
  $('prefs-panel').classList.remove('is-hidden');
}

function closePrefsPanel() {
  $('prefs-backdrop').classList.add('is-hidden');
  $('prefs-panel').classList.add('is-hidden');
}

function togglePrefsPanel() {
  const hidden = $('prefs-panel').classList.contains('is-hidden');
  if (hidden) openPrefsPanel();
  else closePrefsPanel();
}

async function copyTasteCalibrationSummary() {
  const shelf = Array.from(state.shelfMap.values());
  const issueArts = (state.currentIssue && state.currentIssue.articles) || [];
  const completed = issueArts.filter((a) => state.progressMap[a.id] && state.progressMap[a.id].completed);
  const lines = [
    `# NightSignal 品味校准反馈 (${new Date().toISOString().slice(0, 10)})`,
    '',
    `## 收藏到书架的高价值篇目 (${shelf.length} 篇)`,
    ...(shelf.length
      ? shelf.slice(0, 20).map((a) => `- [${CATEGORY_LABELS[a.category] || a.category}] 《${a.title_zh}》 (${a.source_label || a.author})`)
      : ['- 暂无收藏']),
    '',
    `## 本期已读完篇目 (${completed.length} 篇)`,
    ...(completed.length
      ? completed.map((a) => `- [${CATEGORY_LABELS[a.category] || a.category}] 《${a.title_zh}》`)
      : ['- 暂无已读完记录']),
    '',
    '> 建议：将上述偏好粘贴给编辑部，微调 taste_profile.md 的正向加权主题与信源权重。',
  ];
  try {
    await navigator.clipboard.writeText(lines.join('\n'));
    showToast('已复制 AI 品味校准摘要');
  } catch {
    showToast('无法写入剪贴板');
  }
}

async function downloadShelfBackup() {
  const jsonText = await exportShelfJson();
  const blob = new Blob([jsonText], { type: 'application/json;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `nightsignal-shelf-${new Date().toISOString().slice(0, 10)}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  showToast('已导出离线书架 JSON 备份');
}

/* ==================== Event Wiring & Keyboard Navigation ==================== */

function wireEvents() {
  $('issue-select').addEventListener('change', (e) => {
    loadIssue(e.target.value).catch((err) => showToast(err.message));
  });

  $('filter-bar').addEventListener('click', (e) => {
    const btn = e.target.closest('.filter-chip');
    if (!btn) return;
    document.querySelectorAll('.filter-chip').forEach((c) => c.classList.remove('is-active'));
    btn.classList.add('is-active');
    state.filter = btn.dataset.filter || 'all';
    renderDirectory();
  });

  $('dir-prefs-btn').addEventListener('click', togglePrefsPanel);
  $('reader-prefs-btn').addEventListener('click', togglePrefsPanel);
  $('prefs-close-btn').addEventListener('click', closePrefsPanel);
  $('prefs-backdrop').addEventListener('click', closePrefsPanel);

  document.querySelectorAll('[data-pref-theme]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.prefs.theme = btn.dataset.prefTheme;
      applyPrefs();
    });
  });
  document.querySelectorAll('[data-pref-size]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.prefs.fontSize = Number(btn.dataset.prefSize);
      applyPrefs();
    });
  });
  document.querySelectorAll('[data-pref-lh]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.prefs.lineHeight = Number(btn.dataset.prefLh);
      applyPrefs();
    });
  });
  document.querySelectorAll('[data-pref-font]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.prefs.fontFamily = btn.dataset.prefFont;
      applyPrefs();
    });
  });

  $('copy-taste-btn').addEventListener('click', copyTasteCalibrationSummary);
  $('export-shelf-btn').addEventListener('click', downloadShelfBackup);

  $('reader-back-btn').addEventListener('click', () => closeReader(false));
  $('reader-bookmark-btn').addEventListener('click', toggleBookmarkCurrent);

  $('reader-complete-next-btn').addEventListener('click', () => {
    if (!state.activeArticle) return;
    saveProgress(state.activeArticle.id, { pct: 100, completed: true, scrollTop: 0 });
    const { next } = getAdjacentArticles();
    if (next) {
      openArticle(next, false);
      try {
        history.replaceState({ view: 'reader', articleId: next.id }, '', `#article-${encodeURIComponent(next.id)}`);
      } catch {}
    } else {
      showToast('本篇已标记读完');
      closeReader(false);
    }
  });

  $('reader-prev-btn').addEventListener('click', () => {
    const { prev } = getAdjacentArticles();
    if (prev) openArticle(prev, false);
  });
  $('reader-next-btn').addEventListener('click', () => {
    const { next } = getAdjacentArticles();
    if (next) openArticle(next, false);
  });

  window.addEventListener('scroll', updateScrollProgress, { passive: true });

  window.addEventListener('popstate', () => {
    if (state.activeArticle && !window.location.hash.startsWith('#article-')) {
      closeReader(true);
    }
  });

  window.addEventListener('keydown', (e) => {
    const tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;

    if (e.key === 'Escape') {
      if (!$('prefs-panel').classList.contains('is-hidden')) {
        closePrefsPanel();
        return;
      }
      if (state.activeArticle) {
        closeReader(false);
      }
      return;
    }

    if (state.activeArticle) {
      if (e.key === 's' || e.key === 'S') {
        e.preventDefault();
        toggleBookmarkCurrent();
      } else if (e.key === '[') {
        const { prev } = getAdjacentArticles();
        if (prev) openArticle(prev, false);
      } else if (e.key === ']') {
        const { next } = getAdjacentArticles();
        if (next) openArticle(next, false);
      } else if (e.key === 'j' || e.key === 'J') {
        window.scrollBy({ top: 180, behavior: 'smooth' });
      } else if (e.key === 'k' || e.key === 'K') {
        window.scrollBy({ top: -180, behavior: 'smooth' });
      }
    } else {
      const cards = Array.from(document.querySelectorAll('.article-card'));
      if (!cards.length) return;
      if (e.key === 'j' || e.key === 'J') {
        e.preventDefault();
        state.focusedIndex = Math.min(cards.length - 1, state.focusedIndex + 1);
        highlightFocusedCard(cards);
      } else if (e.key === 'k' || e.key === 'K') {
        e.preventDefault();
        state.focusedIndex = Math.max(0, state.focusedIndex - 1);
        highlightFocusedCard(cards);
      } else if (e.key === 'Enter' && state.focusedIndex >= 0 && state.activeList[state.focusedIndex]) {
        e.preventDefault();
        openArticle(state.activeList[state.focusedIndex], true);
      }
    }
  });
}

function highlightFocusedCard(cards) {
  cards.forEach((c, i) => c.classList.toggle('is-focused', i === state.focusedIndex));
  const target = cards[state.focusedIndex];
  if (target) {
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
}

function registerServiceWorker() {
  if ('serviceWorker' in navigator && (window.location.protocol === 'https:' || window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1')) {
    navigator.serviceWorker.register('./sw.js', { scope: './' }).catch(() => {});
  }
}

async function boot() {
  loadLocalState();
  applyPrefs();
  wireEvents();
  await loadShelfCache();
  try {
    await loadIndexAndLatest();
    // Deep link support (#article-...)
    if (window.location.hash.startsWith('#article-')) {
      const targetId = decodeURIComponent(window.location.hash.slice('#article-'.length));
      const found =
        ((state.currentIssue && state.currentIssue.articles) || []).find((a) => a.id === targetId) ||
        state.shelfMap.get(targetId);
      if (found) openArticle(found, false);
    }
  } catch (err) {
    $('article-list').innerHTML = `<div class="empty-state">期刊加载失败：${escapeHtml(err.message)}</div>`;
  }
  registerServiceWorker();
}

boot();
