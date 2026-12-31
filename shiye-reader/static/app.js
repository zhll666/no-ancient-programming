(() => {
  'use strict';

  /* ------------------------------------------------------------------------
     Constants
     ------------------------------------------------------------------------ */

  const THEME_ORDER = ['paper', 'sepia', 'night'];
  const THEMES = {
    paper: { label: '纸白', icon: '#i-sun' },
    sepia: { label: '羊皮', icon: '#i-leaf' },
    night: { label: '墨夜', icon: '#i-moon' },
  };
  const FORMAT_LABELS = { pdf: 'PDF', docx: 'DOCX', txt: 'TXT' };
  const ALLOWED_EXTENSIONS = ['pdf', 'docx', 'txt'];
  const MAX_UPLOAD_BYTES = 250 * 1024 * 1024;
  const FONT_MIN = 15;
  const FONT_MAX = 26;
  const FONT_DEFAULT = 19;
  const STORAGE = {
    theme: 'shiye.theme',
    fontSize: 'shiye.fontSize',
    sort: 'shiye.sort',
  };
  const COVER_PALETTES = [
    ['#32634c', '#143528', '#f4ead2'],
    ['#b56145', '#743126', '#f9ead3'],
    ['#2b3e58', '#122033', '#e8dec8'],
    ['#556441', '#2c3724', '#eee6d2'],
    ['#604154', '#332031', '#f0e2d8'],
    ['#3b6269', '#1d3a40', '#e9e2cf'],
    ['#8c4c3d', '#52271f', '#f6e5d0'],
    ['#aa853e', '#6b4f22', '#fbf0d8'],
    ['#4a5663', '#252e37', '#e8e0d0'],
  ];
  const NARROW_SIDEBAR_QUERY = window.matchMedia('(max-width: 900px)');

  const $id = (id) => document.getElementById(id);
  const iconMarkup = (name) =>
    `<svg class="icon" aria-hidden="true"><use href="#${name}"></use></svg>`;

  const state = {
    books: [],
    loaded: false,
    loadError: null,
    sort: 'recent',
    search: '',
    uploadInProgress: false,
    uploadResetTimer: null,
    ai: {
      enabled: false,
      ready: false,
      base_url: '',
      model: '',
      vision: false,
      api_key_set: false,
      api_key_hint: '',
      max_chars: 3200,
    },
    aiLoaded: false,
    task: null,
    taskPollTimer: null,
    taskPolling: false,
    taskAction: null,
    readerToken: 0,
    reader: null,
    sidebarOpen: false,
    sidebarPanel: 'toc',
    theme: 'paper',
    fontSize: FONT_DEFAULT,
    isRestoring: false,
    saveTimer: null,
    lastSaved: null,
    dragDepth: 0,
    lightboxPreviousFocus: null,
  };

  let contentResizeObserver = null;

  const els = {
    statBooks: $id('statBooks'),
    statImages: $id('statImages'),
    statCharacters: $id('statCharacters'),

    uploadPanel: $id('uploadPanel'),
    fileInput: $id('fileInput'),
    uploadIdle: $id('uploadIdle'),
    uploadActive: $id('uploadActive'),
    uploadSuccess: $id('uploadSuccess'),
    uploadFileIcon: $id('uploadFileIcon'),
    uploadFileName: $id('uploadFileName'),
    uploadPercent: $id('uploadPercent'),
    uploadStatus: $id('uploadStatus'),
    uploadBar: $id('uploadBar'),
    uploadProgressTrack: $id('uploadProgressTrack'),
    uploadSuccessTitle: $id('uploadSuccessTitle'),
    uploadSuccessDesc: $id('uploadSuccessDesc'),
    aiQuick: $id('aiQuick'),
    aiQuickStatus: $id('aiQuickStatus'),
    aiQuickSettings: $id('aiQuickSettings'),
    aiQuickToggle: $id('aiQuickToggle'),
    privacyText: $id('privacyText'),
    aiSettingsBtn: $id('aiSettingsBtn'),
    aiStatusDot: $id('aiStatusDot'),

    aiSettingsDialog: $id('aiSettingsDialog'),
    aiSettingsForm: $id('aiSettingsForm'),
    aiEnabledInput: $id('aiEnabledInput'),
    aiBaseUrlInput: $id('aiBaseUrlInput'),
    aiModelInput: $id('aiModelInput'),
    aiKeyInput: $id('aiKeyInput'),
    aiVisionInput: $id('aiVisionInput'),
    aiSettingsNote: $id('aiSettingsNote'),
    aiTestBtn: $id('aiTestBtn'),
    aiCancelBtn: $id('aiCancelBtn'),
    aiSaveBtn: $id('aiSaveBtn'),

    taskDock: $id('taskDock'),
    taskCloseBtn: $id('taskCloseBtn'),
    taskFileIcon: $id('taskFileIcon'),
    taskFileName: $id('taskFileName'),
    taskFileMeta: $id('taskFileMeta'),
    taskDocument: $id('taskDocument'),
    taskStages: $id('taskStages'),
    taskStageLabel: $id('taskStageLabel'),
    taskPercent: $id('taskPercent'),
    taskBar: $id('taskBar'),
    taskProgressTrack: $id('taskProgressTrack'),
    taskMessage: $id('taskMessage'),
    taskCancelBtn: $id('taskCancelBtn'),
    taskActionBtn: $id('taskActionBtn'),

    booksGrid: $id('booksGrid'),
    shelfLoading: $id('shelfLoading'),
    emptyShelf: $id('emptyShelf'),
    emptyTitle: $id('emptyTitle'),
    emptyText: $id('emptyText'),
    emptyUploadBtn: $id('emptyUploadBtn'),
    emptyActionLabel: $id('emptyActionLabel'),
    noResults: $id('noResults'),
    searchInput: $id('searchInput'),
    sortSelect: $id('sortSelect'),
    clearSearchBtn: $id('clearSearchBtn'),

    dropOverlay: $id('dropOverlay'),
    toastStack: $id('toastStack'),

    readerView: $id('readerView'),
    readerBookTitle: $id('readerBookTitle'),
    readerChapterLabel: $id('readerChapterLabel'),
    backToShelfBtn: $id('backToShelfBtn'),
    tocToggleBtn: $id('tocToggleBtn'),
    addBookmarkBtn: $id('addBookmarkBtn'),
    bookmarksToggleBtn: $id('bookmarksToggleBtn'),
    headerBookmarkCount: $id('headerBookmarkCount'),
    fontSmallerBtn: $id('fontSmallerBtn'),
    fontLargerBtn: $id('fontLargerBtn'),
    themeToggleBtn: $id('themeToggleBtn'),
    themeLabel: $id('themeLabel'),
    themeIcon: $id('themeIcon'),
    readingProgressBar: $id('readingProgressBar'),
    bookmarkTicks: $id('bookmarkTicks'),
    tocPanel: $id('tocPanel'),
    bookmarksPanel: $id('bookmarksPanel'),
    sidebarBackdrop: $id('sidebarBackdrop'),
    tocTabBtn: $id('tocTabBtn'),
    bookmarksTabBtn: $id('bookmarksTabBtn'),
    tocCount: $id('tocCount'),
    sidebarBookmarkCount: $id('sidebarBookmarkCount'),
    readerMain: $id('readerMain'),
    bookContent: $id('bookContent'),
    toTopBtn: $id('toTopBtn'),
    readerLoading: $id('readerLoading'),

    confirmDialog: $id('confirmDialog'),
    confirmIcon: $id('confirmIcon'),
    confirmTitle: $id('confirmTitle'),
    confirmMessage: $id('confirmMessage'),
    confirmCancelBtn: $id('confirmCancelBtn'),
    confirmOkBtn: $id('confirmOkBtn'),

    bookmarkDialog: $id('bookmarkDialog'),
    bookmarkForm: $id('bookmarkForm'),
    bookmarkCancelBtn: $id('bookmarkCancelBtn'),
    bookmarkSaveBtn: $id('bookmarkSaveBtn'),
    bookmarkLabelInput: $id('bookmarkLabelInput'),
    bookmarkChapterPreview: $id('bookmarkChapterPreview'),
    bookmarkPercentPreview: $id('bookmarkPercentPreview'),
    bookmarkSnippetPreview: $id('bookmarkSnippetPreview'),

    lightbox: $id('lightbox'),
    lightboxImage: $id('lightboxImage'),
    lightboxCaption: $id('lightboxCaption'),
    lightboxCloseBtn: $id('lightboxCloseBtn'),
  };

  /* ------------------------------------------------------------------------
     Small utilities
     ------------------------------------------------------------------------ */

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (character) => {
      switch (character) {
        case '&':
          return '&amp;';
        case '<':
          return '&lt;';
        case '>':
          return '&gt;';
        case '"':
          return '&quot;';
        case "'":
          return '&#39;';
        default:
          return character;
      }
    });
  }

  function findUnescaped(text, needle, fromIndex) {
    let index = fromIndex;
    while (index >= 0 && (index = text.indexOf(needle, index)) !== -1) {
      let slashes = 0;
      for (let cursor = index - 1; cursor >= 0 && text[cursor] === '\\'; cursor -= 1) {
        slashes += 1;
      }
      if (slashes % 2 === 0) return index;
      index += needle.length;
    }
    return -1;
  }

  function appendKatex(container, latex, displayMode) {
    if (!window.katex || !latex.trim()) {
      container.appendChild(document.createTextNode(latex));
      return;
    }
    const wrapper = document.createElement(displayMode ? 'span' : 'span');
    wrapper.className = displayMode ? 'math-display-block' : 'math-inline';
    try {
      window.katex.render(latex, wrapper, {
        displayMode: Boolean(displayMode),
        throwOnError: true,
        strict: 'ignore',
        trust: false,
      });
    } catch (error) {
      wrapper.className = 'math-fallback';
      wrapper.textContent = displayMode ? `$$${latex}$$` : `$${latex}$`;
    }
    container.appendChild(wrapper);
  }

  function appendFormattedText(container, value) {
    const text = String(value == null ? '' : value);
    if (!text) return;
    if (!window.katex) {
      container.appendChild(document.createTextNode(text));
      return;
    }
    let buffer = '';
    let index = 0;
    const flush = () => {
      if (!buffer) return;
      container.appendChild(document.createTextNode(buffer));
      buffer = '';
    };
    while (index < text.length) {
      if (text[index] === '\\' && text[index + 1] === '$') {
        buffer += '$';
        index += 2;
        continue;
      }
      if (text.startsWith('$$', index)) {
        const close = findUnescaped(text, '$$', index + 2);
        if (close !== -1) {
          flush();
          appendKatex(container, text.slice(index + 2, close), true);
          index = close + 2;
          continue;
        }
      }
      if (text.startsWith('\\[', index)) {
        const close = findUnescaped(text, '\\]', index + 2);
        if (close !== -1) {
          flush();
          appendKatex(container, text.slice(index + 2, close), true);
          index = close + 2;
          continue;
        }
      }
      if (text.startsWith('\\(', index)) {
        const close = findUnescaped(text, '\\)', index + 2);
        if (close !== -1) {
          flush();
          appendKatex(container, text.slice(index + 2, close), false);
          index = close + 2;
          continue;
        }
      }
      if (text[index] === '$') {
        const close = findUnescaped(text, '$', index + 1);
        if (close !== -1 && text.slice(index + 1, close).trim()) {
          flush();
          appendKatex(container, text.slice(index + 1, close), false);
          index = close + 1;
          continue;
        }
      }
      buffer += text[index];
      index += 1;
    }
    flush();
  }

  function storageGet(key, fallback) {
    try {
      const value = window.localStorage.getItem(key);
      return value == null ? fallback : value;
    } catch (error) {
      return fallback;
    }
  }

  function storageSet(key, value) {
    try {
      window.localStorage.setItem(key, String(value));
    } catch (error) {
      /* preferences are optional */
    }
  }

  function formatNumber(value) {
    const number = Number(value) || 0;
    try {
      return new Intl.NumberFormat('zh-CN').format(number);
    } catch (error) {
      return String(number);
    }
  }

  function formatFormat(format) {
    return FORMAT_LABELS[String(format || '').toLowerCase()] || String(format || 'BOOK').toUpperCase();
  }

  function formatBytes(bytes) {
    const value = Number(bytes) || 0;
    if (value < 1024) return `${value} B`;
    if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
    return `${(value / 1024 / 1024).toFixed(1)} MB`;
  }

  function getProgressPercent(progress) {
    const value = Number(progress && progress.percent);
    if (!Number.isFinite(value)) return 0;
    return clamp(value, 0, 100);
  }

  function formatDateTime(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    const month = date.getMonth() + 1;
    const day = date.getDate();
    const hours = String(date.getHours()).padStart(2, '0');
    const minutes = String(date.getMinutes()).padStart(2, '0');
    return `${month}月${day}日 ${hours}:${minutes}`;
  }

  function truncateText(value, maxLength) {
    const text = String(value == null ? '' : value).replace(/\s+/g, ' ').trim();
    if (text.length <= maxLength) return text;
    return `${text.slice(0, maxLength).trimEnd()}…`;
  }

  function hashString(value) {
    let hash = 0;
    const text = String(value || '');
    for (let index = 0; index < text.length; index += 1) {
      hash = ((hash * 31) + text.charCodeAt(index)) >>> 0;
    }
    return hash;
  }

  function firstGlyph(title) {
    const cleaned = String(title || '').replace(/^[《〈「『\s]+/, '').trim();
    const characters = Array.from(cleaned);
    return characters.length ? characters[0] : '书';
  }

  function bookPalette(book) {
    let key = `${book.title || ''}|${book.author || ''}`;
    if (key === '|') key = String(book.id || 'shiye');
    return COVER_PALETTES[hashString(key) % COVER_PALETTES.length];
  }

  function assetUrl(bookId, relativePath) {
    const path = String(relativePath || '')
      .split('/')
      .filter((part) => part && part !== '.' && part !== '..')
      .map((part) => encodeURIComponent(part))
      .join('/');
    return `/library/${encodeURIComponent(bookId)}/${path}`;
  }

  function formatFromFilename(filename) {
    const match = String(filename || '').toLowerCase().match(/\.([a-z0-9]+)$/);
    return match ? match[1] : '';
  }

  function isEditableElement(element) {
    if (!element) return false;
    const tag = element.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || element.isContentEditable;
  }

  function prefersReducedMotion() {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  /* ------------------------------------------------------------------------
     API + notifications
     ------------------------------------------------------------------------ */

  async function api(path, options = {}) {
    let response;
    try {
      response = await fetch(path, options);
    } catch (error) {
      throw new Error('无法连接到拾页服务，请确认它仍在运行。');
    }
    let data = null;
    try {
      data = await response.json();
    } catch (error) {
      data = null;
    }
    if (!response.ok) {
      const message = (data && data.error) || `请求没有成功（${response.status}）`;
      const error = new Error(message);
      error.status = response.status;
      throw error;
    }
    return data || {};
  }

  function toast(message, kind = 'info', duration = 3200) {
    const item = document.createElement('div');
    item.className = `toast toast--${kind}`;
    const icon = kind === 'error' ? 'i-alert' : kind === 'success' ? 'i-check' : 'i-info';
    item.innerHTML = `${iconMarkup(icon)}<span></span>`;
    const label = item.querySelector('span');
    if (label) label.textContent = message;
    els.toastStack.appendChild(item);
    while (els.toastStack.children.length > 3) {
      els.toastStack.firstElementChild.remove();
    }
    window.setTimeout(() => {
      item.classList.add('is-leaving');
      window.setTimeout(() => item.remove(), 280);
    }, duration);
  }

  /* ------------------------------------------------------------------------
     AI settings
     ------------------------------------------------------------------------ */

  function aiIsReady(settings = state.ai) {
    return Boolean(
      settings &&
        settings.base_url &&
        settings.model &&
        settings.api_key_set
    );
  }

  function updateAiUI() {
    const ready = aiIsReady();
    const enabled = Boolean(state.ai.enabled && ready);
    els.aiQuickToggle.checked = enabled;
    if (ready) {
      if (enabled) {
        els.aiQuickStatus.textContent = `已开启 · ${state.ai.model}${state.ai.vision ? ' · 视觉' : ''}`;
      } else {
        els.aiQuickStatus.textContent = `已关闭 · ${state.ai.model}`;
      }
    } else {
      els.aiQuickStatus.textContent = '未配置 · 点击“设置”填写 API Key';
    }
    els.aiSettingsBtn.classList.toggle('is-configured', ready);
    els.aiSettingsBtn.classList.toggle('is-on', enabled);
    els.aiSettingsBtn.title = ready
      ? enabled
        ? `AI 校正已开启：${state.ai.model}`
        : `AI 校正已关闭：${state.ai.model}`
      : 'AI 校正未配置';
    els.privacyText.textContent = enabled
      ? `本地解析；AI 校正会把文字${state.ai.vision ? '和原页图像' : ''}发送到${state.ai.base_url || '你配置的云端接口'}。`
      : '所有解析都在本机完成，文件不会上传到云端。';
  }

  async function loadAiSettings() {
    try {
      const data = await api('/api/ai/settings');
      state.ai = Object.assign({}, state.ai, data.settings || {});
      state.aiLoaded = true;
      updateAiUI();
      return state.ai;
    } catch (error) {
      state.aiLoaded = true;
      updateAiUI();
      if (!state.books.length) toast(error.message || 'AI 设置读取失败。', 'error');
      return state.ai;
    }
  }

  function fillAiSettingsForm() {
    els.aiEnabledInput.checked = Boolean(state.ai.enabled);
    els.aiBaseUrlInput.value = state.ai.base_url || 'https://api.deepseek.com';
    els.aiModelInput.value = state.ai.model || 'deepseek-chat';
    els.aiVisionInput.checked = Boolean(state.ai.vision);
    els.aiKeyInput.value = '';
    els.aiKeyInput.placeholder = state.ai.api_key_set
      ? `已保存（${state.ai.api_key_hint || '••••'}），留空保持不变`
      : '粘贴 API Key';
  }

  async function openAiSettings() {
    if (!state.aiLoaded) await loadAiSettings();
    fillAiSettingsForm();
    if (!els.aiSettingsDialog.open) {
      if (typeof els.aiSettingsDialog.showModal === 'function') {
        els.aiSettingsDialog.showModal();
      } else {
        els.aiSettingsDialog.setAttribute('open', '');
      }
    }
    window.setTimeout(() => {
      const focusTarget = state.ai.api_key_set ? els.aiModelInput : els.aiKeyInput;
      if (focusTarget) focusTarget.focus();
    }, 20);
  }

  function readAiSettingsForm() {
    const payload = {
      enabled: els.aiEnabledInput.checked,
      base_url: els.aiBaseUrlInput.value.trim(),
      model: els.aiModelInput.value.trim(),
      vision: els.aiVisionInput.checked,
    };
    const key = els.aiKeyInput.value.trim();
    if (key) payload.api_key = key;
    return payload;
  }

  async function saveAiSettings() {
    const payload = readAiSettingsForm();
    els.aiSaveBtn.disabled = true;
    els.aiTestBtn.disabled = true;
    try {
      const data = await api('/api/ai/settings', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      state.ai = Object.assign({}, state.ai, data.settings || {});
      state.aiLoaded = true;
      updateAiUI();
      if (els.aiSettingsDialog.open) els.aiSettingsDialog.close();
      els.aiKeyInput.value = '';
      toast(
        state.ai.enabled
          ? `AI 校正已开启：${state.ai.model}${state.ai.vision ? '（含原页图像）' : ''}`
          : 'AI 校正设置已保存，目前关闭。',
        'success'
      );
    } catch (error) {
      toast(error.message || 'AI 设置保存失败。', 'error');
    } finally {
      els.aiSaveBtn.disabled = false;
      els.aiTestBtn.disabled = false;
    }
  }

  async function testAiSettings() {
    const payload = readAiSettingsForm();
    delete payload.enabled;
    els.aiTestBtn.disabled = true;
    els.aiTestBtn.textContent = '连接中…';
    try {
      const data = await api('/api/ai/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      toast(`连接成功：${data.model || state.ai.model || '云端模型'} 已响应`, 'success');
    } catch (error) {
      toast(error.message || '连接测试失败。', 'error');
    } finally {
      els.aiTestBtn.disabled = false;
      els.aiTestBtn.textContent = '测试连接';
    }
  }

  async function toggleQuickAi() {
    const want = els.aiQuickToggle.checked;
    if (want && !aiIsReady()) {
      els.aiQuickToggle.checked = false;
      await openAiSettings();
      toast('请先填写 API Key、接口地址和模型，再开启 AI 校正。', 'info');
      return;
    }
    els.aiQuickToggle.disabled = true;
    try {
      const data = await api('/api/ai/settings', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: want }),
      });
      state.ai = Object.assign({}, state.ai, data.settings || {});
      updateAiUI();
      toast(want ? 'AI 校正已开启。' : 'AI 校正已关闭，解析只在本机进行。', 'success');
    } catch (error) {
      els.aiQuickToggle.checked = Boolean(state.ai.enabled && aiIsReady());
      toast(error.message || 'AI 开关修改失败。', 'error');
    } finally {
      els.aiQuickToggle.disabled = false;
    }
  }

  /* ------------------------------------------------------------------------
     Processing task dock
     ------------------------------------------------------------------------ */

  const TASK_STAGE_INFO = {
    local: { label: '本地提取 / OCR', icon: 'i-file' },
    ai: { label: 'AI 校正', icon: 'i-sparkle' },
    save: { label: '写入书架', icon: 'i-books' },
  };

  function taskStagesFor(task) {
    if (task.kind === 'ai') return ['ai', 'save'];
    const stages = ['local'];
    if (task.aiEnabled) stages.push('ai');
    stages.push('save');
    return stages;
  }

  function taskFromJob(job, extra = {}) {
    const validStages =
      job.kind === 'ai'
        ? ['ai', 'save']
        : job.ai_enabled
          ? ['local', 'ai', 'save']
          : ['local', 'save'];
    return Object.assign(
      {
        job: job,
        jobId: job.id,
        kind: job.kind,
        filename: job.filename,
        format: job.format,
        fileSize: job.file_size,
        aiEnabled: Boolean(job.ai_enabled),
        status: job.status,
        stage: job.stage,
        lastStage: validStages.includes(job.stage) ? job.stage : validStages[0],
        percent: Number(job.percent) || 0,
        stageLabel: job.stage_label || '',
        message: job.message || '',
        current: Number(job.current) || 0,
        total: Number(job.total) || 0,
        book: job.book || null,
        bookId: job.book_id || (job.book && job.book.id) || null,
        handled: false,
      },
      extra
    );
  }

  function taskStageStates(task, stages) {
    const states = {};
    if (task.status === 'done') {
      stages.forEach((stage) => {
        states[stage] = 'done';
      });
      if (task.kind === 'import' && task.aiEnabled && task.book && task.book.ai && task.book.ai.error) {
        states.ai = 'error';
      }
      return states;
    }
    if (task.status === 'error' || task.status === 'cancelled') {
      const failed = stages.includes(task.lastStage) ? task.lastStage : stages[0];
      let reached = false;
      stages.forEach((stage) => {
        if (stage === failed) {
          states[stage] = task.status === 'cancelled' ? 'cancelled' : 'error';
          reached = true;
        } else {
          states[stage] = reached ? 'pending' : 'done';
        }
      });
      return states;
    }
    const current = task.stage === 'queued' ? stages[0] : task.stage;
    let reached = false;
    stages.forEach((stage) => {
      if (stage === current) {
        states[stage] = 'active';
        reached = true;
      } else {
        states[stage] = reached ? 'pending' : 'done';
      }
    });
    return states;
  }

  function renderTaskStages(task) {
    const stages = taskStagesFor(task);
    const states = taskStageStates(task, stages);
    els.taskStages.innerHTML = stages
      .map((stage) => {
        const info = TASK_STAGE_INFO[stage] || { label: stage, icon: 'i-file' };
        const state = states[stage] || 'pending';
        const icon =
          state === 'done'
            ? 'i-check'
            : state === 'error'
              ? 'i-alert'
              : state === 'cancelled'
                ? 'i-x'
                : info.icon;
        return `
          <div class="task-stage is-${state}">
            <span class="task-stage-icon">${iconMarkup(icon)}</span>
            <span>${escapeHtml(info.label)}</span>
          </div>`;
      })
      .join('');
  }

  function renderTask() {
    const task = state.task;
    if (!task) {
      els.taskDock.hidden = true;
      els.taskDock.className = 'task-dock';
      els.taskActionBtn.hidden = true;
      state.taskAction = null;
      document.body.classList.remove('task-dock-open');
      return;
    }

    els.taskDock.hidden = false;
    document.body.classList.add('task-dock-open');
    els.taskDock.classList.toggle(
      'is-running',
      task.status === 'running' || task.status === 'queued' || task.status === 'cancelling'
    );
    els.taskDock.classList.toggle('is-done', task.status === 'done');
    els.taskDock.classList.toggle('is-error', task.status === 'error');
    els.taskDock.classList.toggle('is-cancelled', task.status === 'cancelled');
    els.taskFileIcon.textContent = formatFormat(task.format);
    els.taskFileName.textContent = task.filename || '原文件';
    els.taskFileMeta.textContent = `${formatFormat(task.format)} · ${formatBytes(task.fileSize)}`;

    renderTaskStages(task);

    const percent = clamp(task.status === 'done' ? 100 : Number(task.percent) || 0, 0, 100);
    const rounded = Math.round(percent);
    els.taskPercent.textContent = `${rounded}%`;
    els.taskBar.style.width = `${percent}%`;
    els.taskProgressTrack.setAttribute('aria-valuenow', String(rounded));
    els.taskMessage.textContent =
      task.message ||
      (task.status === 'done'
        ? '处理完成。'
        : task.status === 'error'
          ? '处理失败。'
          : '正在处理原文件…');

    if (task.status === 'done') {
      els.taskStageLabel.textContent = '完成';
    } else if (task.status === 'cancelled') {
      els.taskStageLabel.textContent = '已中断';
    } else if (task.status === 'cancelling') {
      els.taskStageLabel.textContent = '正在中断';
    } else if (task.status === 'error') {
      els.taskStageLabel.textContent = '处理失败';
    } else if (task.status === 'queued') {
      els.taskStageLabel.textContent = '准备中';
    } else {
      els.taskStageLabel.textContent =
        task.stageLabel || (TASK_STAGE_INFO[task.stage] && TASK_STAGE_INFO[task.stage].label) || '处理中';
    }

    const cancellable =
      task.status === 'queued' || task.status === 'running' || task.status === 'cancelling';
    els.taskCancelBtn.hidden = !cancellable;
    els.taskCancelBtn.disabled = task.status === 'cancelling';
    els.taskCancelBtn.textContent = task.status === 'cancelling' ? '正在中断…' : '中断任务';

    if (task.status === 'done' && task.book && task.book.id) {
      els.taskActionBtn.hidden = false;
      els.taskActionBtn.textContent =
        task.kind === 'ai' ? '查看更新后的书' : '打开这本书';
      state.taskAction = {
        kind: task.kind,
        bookId: task.book.id,
      };
    } else {
      els.taskActionBtn.hidden = true;
      if (task.status === 'error' || task.status === 'cancelled') {
        els.taskActionBtn.hidden = true;
      }
      state.taskAction = null;
    }

    if (task.kind === 'import' && state.uploadInProgress) {
      els.uploadActive.classList.remove('is-processing');
      els.uploadActive.classList.add('is-processing');
      if (task.message) els.uploadStatus.textContent = task.message;
    }
  }

  function stopTaskPolling() {
    if (state.taskPollTimer) {
      window.clearTimeout(state.taskPollTimer);
      state.taskPollTimer = null;
    }
    state.taskPolling = false;
  }

  function scheduleTaskPoll(delay = 600) {
    if (!state.task) return;
    if (state.taskPollTimer) window.clearTimeout(state.taskPollTimer);
    state.taskPollTimer = window.setTimeout(() => {
      state.taskPollTimer = null;
      pollTask();
    }, delay);
  }

  function unhideTaskFromJob(job) {
    if (!job) return;
    if (state.task && state.task.jobId === job.id) return;
    state.task = taskFromJob(job);
    renderTask();
    if (job.status === 'done') {
      handleTaskDone(state.task.job);
    } else if (job.status === 'error') {
      handleTaskError(state.task.job);
    } else {
      scheduleTaskPoll();
    }
  }

  function showUploadProcessingPanel(job) {
    state.uploadInProgress = true;
    els.uploadIdle.hidden = true;
    els.uploadSuccess.hidden = true;
    els.uploadActive.hidden = false;
    els.uploadPanel.classList.add('is-busy');
    els.uploadActive.classList.add('is-processing');
    els.uploadFileIcon.textContent = formatFormat(job.format);
    els.uploadFileName.textContent = job.filename || '原文件';
    els.uploadPercent.textContent = '处理中';
    els.uploadBar.style.width = '100%';
    els.uploadProgressTrack.setAttribute('aria-valuenow', '100');
    els.uploadStatus.textContent = job.message || '已上传，正在处理原文件…';
  }

  async function resumeActiveTask() {
    try {
      const data = await api('/api/jobs');
      const jobs = Array.isArray(data.jobs) ? data.jobs : [];
      if (!jobs.length) return;
      const job = jobs[0];
      if (job.kind === 'import') showUploadProcessingPanel(job);
      state.task = taskFromJob(job);
      renderTask();
      scheduleTaskPoll(250);
    } catch (error) {
      /* A resumed task is optional; keep the shelf usable. */
    }
  }

  async function pollTask() {
    const task = state.task;
    if (!task || !task.jobId || state.taskPolling) return;
    state.taskPolling = true;
    try {
      const data = await api(`/api/jobs/${encodeURIComponent(task.jobId)}`);
      const job = data.job;
      if (!state.task || state.task.jobId !== task.jobId) return;
      state.task.job = job;
      state.task.status = job.status;
      state.task.percent = Number(job.percent) || 0;
      state.task.stage = job.stage;
      if (job.stage && ['local', 'ai', 'save'].includes(job.stage)) {
        state.task.lastStage = job.stage;
      }
      state.task.stageLabel = job.stage_label || state.task.stageLabel;
      state.task.message = job.message || state.task.message;
      state.task.current = Number(job.current) || 0;
      state.task.total = Number(job.total) || 0;
      state.task.aiEnabled = Boolean(job.ai_enabled);
      state.task.book = job.book || state.task.book;
      state.task.bookId = job.book_id || (job.book && job.book.id) || state.task.bookId;
      if (job.status === 'done') {
        handleTaskDone(job);
      } else if (job.status === 'error') {
        handleTaskError(job);
      } else if (job.status === 'cancelled') {
        handleTaskCancelled(job);
      } else {
        renderTask();
        scheduleTaskPoll();
      }
    } catch (error) {
      if (state.task && state.task.jobId === task.jobId) {
        state.task.message = '进度查询暂时失败，正在重试…';
        renderTask();
        scheduleTaskPoll(1800);
      }
    } finally {
      state.taskPolling = false;
    }
  }

  function handleTaskDone(job) {
    const task = state.task;
    if (!task || !job || job.id !== task.jobId) return;
    task.status = 'done';
    task.stage = 'done';
    task.percent = 100;
    task.message = job.message || '处理完成';
    task.book = job.book || task.book;
    task.bookId = job.book_id || task.bookId;
    stopTaskPolling();

    if (task.kind === 'import') {
      if (job.book) {
        handleUploadSuccess(job.book);
        if ((job.book.ai || {}).error) {
          toast(`AI 校正未完成，但本地 OCR 结果已保存：${job.book.ai.error}`, 'error', 5200);
        }
      } else {
        state.uploadInProgress = false;
        showUploadIdle();
        loadShelf({ silent: true }).catch(() => {});
      }
    } else {
      if (state.reader && state.reader.book && state.reader.book.id === task.bookId) {
        const banner = els.bookContent.querySelector('.book-ai-banner');
        if (banner) banner.remove();
      }
      if (state.reader && state.reader.book && state.reader.book.id === task.bookId) {
        state.reader.book.ai = (job.book && job.book.ai) || state.reader.book.ai;
      }
      loadShelf({ silent: true }).catch(() => {});
      toast('AI 校正已经完成。点击“查看更新后的书”即可刷新正文。', 'success', 5200);
    }
    renderTask();
  }

  function handleTaskError(job) {
    const task = state.task;
    if (!task || !job || job.id !== task.jobId) return;
    task.status = 'error';
    task.stage = 'error';
    task.message = job.error || job.message || '处理失败';
    stopTaskPolling();
    if (task.kind === 'import') {
      handleUploadError(job.error || '原文件处理失败。');
    } else {
      toast(job.error || 'AI 校正失败，原有内容没有变化。', 'error', 5000);
    }
    renderTask();
  }

  function handleTaskCancelled(job) {
    const task = state.task;
    if (!task || !job || job.id !== task.jobId) return;
    task.status = 'cancelled';
    task.percent = Number(job.percent) || task.percent;
    task.stage = 'cancelled';
    task.message = job.message || '任务已中断。拾页服务仍在运行。';
    stopTaskPolling();
    if (task.kind === 'import') {
      state.uploadInProgress = false;
      showUploadIdle();
      toast('已中断原文件处理，没有写入书架。拾页服务仍在运行。', 'info', 4200);
    } else {
      toast('AI 校正已中断，原书内容没有改动。', 'info', 4200);
    }
    renderTask();
  }

  async function cancelTask() {
    const task = state.task;
    if (!task || !task.jobId) return;
    if (!['queued', 'running', 'cancelling'].includes(task.status)) return;
    if (task.status === 'cancelling') return;
    els.taskCancelBtn.disabled = true;
    els.taskCancelBtn.textContent = '正在中断…';
    task.status = 'cancelling';
    task.message = '正在安全中断当前任务，不会关闭拾页服务…';
    renderTask();
    try {
      const data = await api(`/api/jobs/${encodeURIComponent(task.jobId)}/cancel`, {
        method: 'POST',
      });
      if (!state.task || state.task.jobId !== task.jobId) return;
      if (data.job) {
        state.task.job = data.job;
        state.task.status = data.job.status;
        state.task.message = data.job.message || state.task.message;
        state.task.stageLabel = data.job.stage_label || state.task.stageLabel;
      }
      renderTask();
      if (state.task && state.task.status === 'cancelled') {
        handleTaskCancelled(state.task.job);
      } else {
        scheduleTaskPoll(200);
      }
    } catch (error) {
      if (state.task && state.task.jobId === task.jobId) {
        state.task.status = 'running';
        state.task.message = '中断请求没有成功，请稍后再试。';
        renderTask();
        scheduleTaskPoll();
      }
      toast(error.message || '中断任务失败。', 'error');
    }
  }

  function closeTask() {
    if (!state.task) return;
    if (!['done', 'error', 'cancelled'].includes(state.task.status)) return;
    stopTaskPolling();
    state.task = null;
    renderTask();
  }

  function runTaskAction() {
    const action = state.taskAction;
    if (!action || !action.bookId) return;
    const bookId = action.bookId;
    const kind = action.kind;
    stopTaskPolling();
    state.task = null;
    renderTask();
    if (kind === 'ai') {
      if (state.reader && state.reader.book && state.reader.book.id === bookId) {
        openReader(bookId);
      } else {
        openBook(bookId);
      }
    } else {
      openBook(bookId);
    }
  }

  function taskIsActive() {
    return Boolean(
      state.task &&
        (state.task.status === 'running' ||
          state.task.status === 'queued' ||
          state.task.status === 'cancelling')
    );
  }

  async function startAiCorrection() {
    if (!state.reader || !state.reader.book) return;
    if (taskIsActive()) {
      toast('当前还有原文件处理任务，等它结束再开始 AI 校正。', 'info');
      return;
    }
    if (!state.aiLoaded) await loadAiSettings();
    if (!aiIsReady()) {
      await openAiSettings();
      toast('请先填写 API 信息，再开始 AI 校正。', 'info');
      return;
    }
    const bookId = state.reader.book.id;
    try {
      const data = await api(`/api/books/${encodeURIComponent(bookId)}/ai-correct`, {
        method: 'POST',
      });
      state.task = taskFromJob(data.job);
      renderTask();
      scheduleTaskPoll(250);
      toast('已开始用 AI 校正这本书。', 'info');
    } catch (error) {
      toast(error.message || '无法开始 AI 校正。', 'error');
    }
  }

  /* ------------------------------------------------------------------------
     Confirm dialog
     ------------------------------------------------------------------------ */

  let confirmResolver = null;

  function settleConfirm(result) {
    const resolver = confirmResolver;
    confirmResolver = null;
    if (els.confirmDialog.open) els.confirmDialog.close();
    if (resolver) resolver(result);
  }

  function askConfirm(options) {
    const settings = Object.assign(
      {
        title: '确认操作',
        message: '确定要继续吗？',
        okLabel: '确定',
        cancelLabel: '取消',
        danger: true,
        icon: 'i-trash',
      },
      options || {}
    );
    if (confirmResolver) settleConfirm(false);
    return new Promise((resolve) => {
      confirmResolver = resolve;
      els.confirmTitle.textContent = settings.title;
      els.confirmMessage.textContent = settings.message;
      els.confirmOkBtn.textContent = settings.okLabel;
      els.confirmCancelBtn.textContent = settings.cancelLabel;
      els.confirmOkBtn.className = `btn ${settings.danger ? 'btn-danger' : 'btn-primary'}`;
      els.confirmIcon.innerHTML = iconMarkup(settings.icon);
      if (!els.confirmDialog.open) els.confirmDialog.showModal();
      window.setTimeout(() => {
        (settings.danger ? els.confirmCancelBtn : els.confirmOkBtn).focus();
      }, 0);
    });
  }

  function setupConfirmDialog() {
    els.confirmOkBtn.addEventListener('click', () => settleConfirm(true));
    els.confirmCancelBtn.addEventListener('click', () => settleConfirm(false));
    els.confirmDialog.addEventListener('cancel', (event) => {
      event.preventDefault();
      settleConfirm(false);
    });
    els.confirmDialog.addEventListener('close', () => {
      if (confirmResolver) {
        const resolver = confirmResolver;
        confirmResolver = null;
        resolver(false);
      }
    });
    els.confirmDialog.addEventListener('click', (event) => {
      if (event.target === els.confirmDialog) settleConfirm(false);
    });
  }

  /* ------------------------------------------------------------------------
     Shelf: load, render, search, delete
     ------------------------------------------------------------------------ */

  function updateStats() {
    let images = 0;
    let characters = 0;
    for (const book of state.books) {
      const stats = book.stats || {};
      images += Number(stats.images) || 0;
      characters += Number(stats.characters) || 0;
    }
    els.statBooks.textContent = formatNumber(state.books.length);
    els.statImages.textContent = formatNumber(images);
    els.statCharacters.textContent = formatNumber(characters);
  }

  function setEmptyState() {
    if (state.loadError && !state.books.length) {
      els.emptyTitle.textContent = '书架暂时打不开';
      els.emptyText.textContent = '请确认拾页服务仍在运行，然后重新加载书架。';
      els.emptyActionLabel.textContent = '重新加载书架';
      els.emptyUploadBtn.dataset.action = 'retry';
      const use = els.emptyUploadBtn.querySelector('use');
      if (use) use.setAttribute('href', '#i-sparkle');
    } else {
      els.emptyTitle.textContent = '书架还空着';
      els.emptyText.textContent = '把第一本 PDF、DOCX 或 TXT 放进来，拾页会替你整理成可以慢慢读的网页书。';
      els.emptyActionLabel.textContent = '上传第一本书';
      els.emptyUploadBtn.dataset.action = 'upload';
      const use = els.emptyUploadBtn.querySelector('use');
      if (use) use.setAttribute('href', '#i-upload');
    }
  }

  function bookCardTemplate(book, index) {
    const progress = getProgressPercent(book.progress);
    const rounded = progress > 0 && progress < 1 ? 1 : Math.round(progress);
    const format = formatFormat(book.format);
    const title = escapeHtml(book.title || '未命名书籍');
    const author = escapeHtml(book.author || '佚名');
    const stats = book.stats || {};
    const minutes = Math.max(1, Number(stats.reading_minutes) || 0);
    const imageCount = Number(stats.images) || 0;
    const coverPath = book.cover && /^images\/[^/]+$/.test(String(book.cover)) ? String(book.cover) : '';

    let coverMarkup;
    if (coverPath) {
      const fallbackColors = bookPalette(book);
      coverMarkup = `
        <div class="book-cover has-image" style="--cv-a:${fallbackColors[0]};--cv-b:${fallbackColors[1]};--cv-ink:${fallbackColors[2]}">
          <img src="${escapeHtml(assetUrl(book.id, coverPath))}" alt="${escapeHtml(`《${book.title || '未命名书籍'}》封面`)}" loading="lazy" decoding="async">
          <span class="cover-badge">${escapeHtml(format)}</span>
        </div>`;
    } else {
      const palette = bookPalette(book);
      coverMarkup = `
        <div class="book-cover generated" style="--cv-a:${palette[0]};--cv-b:${palette[1]};--cv-ink:${palette[2]}">
          <span class="cover-glyph" aria-hidden="true">${escapeHtml(firstGlyph(book.title))}</span>
          <div class="cover-top"><span>拾页藏书</span><span>SHIYE</span></div>
          <div class="cover-title-box">
            <h3 class="cover-title">${title}</h3>
            <div class="cover-rule"></div>
            <p class="cover-author">${author}</p>
          </div>
          <div class="cover-bottom"><span>SHIYE LIBRARY</span><span>${escapeHtml(format)}</span></div>
        </div>`;
    }

    const metaParts = [
      `<span class="meta-item">${iconMarkup('i-file')}${escapeHtml(format)}</span>`,
      `<span class="meta-dot"></span>`,
      `<span class="meta-item">${iconMarkup('i-clock')}${minutes} 分钟</span>`,
    ];
    if (imageCount > 0) {
      metaParts.push(
        `<span class="meta-dot"></span>`,
        `<span class="meta-item">${iconMarkup('i-image')}${imageCount} 幅插图</span>`
      );
    }

    return `
      <article class="book-card" tabindex="0" role="button" aria-label="打开《${title}》" data-book-id="${escapeHtml(book.id)}" style="--card-index:${index}">
        ${coverMarkup}
        <button class="book-delete" type="button" data-action="delete" aria-label="移除《${title}》" title="移除这本书">
          ${iconMarkup('i-trash')}
        </button>
        <div class="book-info">
          <h3 class="book-title">${title}</h3>
          <p class="book-author">${author}</p>
          <div class="book-meta">${metaParts.join('')}</div>
          <div class="book-progress">
            <div class="book-progress-track"><div class="book-progress-fill" style="width:${progress}%"></div></div>
            <span class="book-progress-text ${progress > 0 ? 'is-started' : ''}">${progress > 0 ? `${rounded}%` : '未开始'}</span>
          </div>
        </div>
      </article>`;
  }

  function sortBooks(books) {
    const sorted = books.slice();
    if (state.sort === 'title') {
      sorted.sort((left, right) =>
        String(left.title || '').localeCompare(String(right.title || ''), 'zh-Hans-CN', {
          numeric: true,
          sensitivity: 'base',
        })
      );
    } else if (state.sort === 'progress') {
      sorted.sort((left, right) => {
        const difference = getProgressPercent(right.progress) - getProgressPercent(left.progress);
        if (difference !== 0) return difference;
        return String(right.imported_at || '').localeCompare(String(left.imported_at || ''));
      });
    } else {
      sorted.sort((left, right) => {
        const leftTime = new Date(left.imported_at || 0).getTime() || 0;
        const rightTime = new Date(right.imported_at || 0).getTime() || 0;
        return rightTime - leftTime;
      });
    }
    return sorted;
  }

  function renderShelf() {
    els.shelfLoading.hidden = true;
    updateStats();

    if (!state.books.length) {
      els.booksGrid.innerHTML = '';
      els.noResults.hidden = true;
      setEmptyState();
      els.emptyShelf.hidden = false;
      return;
    }

    els.emptyShelf.hidden = true;
    const query = state.search.trim().toLowerCase();
    let list = state.books.slice();
    if (query) {
      list = list.filter((book) => {
        const haystack = `${book.title || ''} ${book.author || ''} ${book.original_filename || ''}`.toLowerCase();
        return haystack.includes(query);
      });
    }
    list = sortBooks(list);

    if (!list.length) {
      els.booksGrid.innerHTML = '';
      els.noResults.hidden = false;
      return;
    }
    els.noResults.hidden = true;
    els.booksGrid.innerHTML = list.map((book, index) => bookCardTemplate(book, index)).join('');
  }

  async function loadShelf(options = {}) {
    const silent = Boolean(options.silent);
    if (!silent) {
      els.shelfLoading.hidden = false;
      els.booksGrid.innerHTML = '';
      els.emptyShelf.hidden = true;
      els.noResults.hidden = true;
    }
    try {
      const data = await api('/api/books');
      state.books = Array.isArray(data.books) ? data.books : [];
      state.loadError = null;
      state.loaded = true;
      renderShelf();
    } catch (error) {
      state.loaded = true;
      if (!state.books.length) state.loadError = error.message || '书架加载失败。';
      renderShelf();
      toast(state.loadError || error.message || '书架加载失败。', 'error');
    } finally {
      els.shelfLoading.hidden = true;
    }
  }

  function openBook(bookId) {
    if (!bookId) return;
    const target = `#/read/${encodeURIComponent(bookId)}`;
    if (window.location.hash === target) return;
    window.location.hash = target;
  }

  async function deleteBook(bookId) {
    const book = state.books.find((item) => item.id === bookId);
    if (!book) return;
    const confirmed = await askConfirm({
      title: '移除这本书？',
      message: `《${book.title || '未命名书籍'}》的文字、插图、阅读进度和书签都会从本机书库中删除，无法恢复。`,
      okLabel: '移除',
      danger: true,
      icon: 'i-trash',
    });
    if (!confirmed) return;
    try {
      await api(`/api/books/${encodeURIComponent(bookId)}`, { method: 'DELETE' });
      state.books = state.books.filter((item) => item.id !== bookId);
      renderShelf();
      toast('这本书已经从书架移除。', 'success');
    } catch (error) {
      toast(error.message || '移除失败。', 'error');
    }
  }

  /* ------------------------------------------------------------------------
     Uploads
     ------------------------------------------------------------------------ */

  function showUploadIdle() {
    els.uploadIdle.hidden = false;
    els.uploadActive.hidden = true;
    els.uploadActive.classList.remove('is-processing');
    els.uploadSuccess.hidden = true;
    els.uploadPanel.classList.remove('is-busy');
  }

  function validateUpload(file) {
    const extension = formatFromFilename(file.name);
    if (!ALLOWED_EXTENSIONS.includes(extension)) {
      return '只支持 PDF、DOCX 和 TXT 文件。';
    }
    if (!file.size) return '这个文件是空的，换一个再试试。';
    if (file.size > MAX_UPLOAD_BYTES) return '文件太大了，请上传小于 250 MB 的文件。';
    return '';
  }

  function openFilePicker() {
    if (state.uploadInProgress || taskIsActive()) {
      toast('等当前原文件处理完成，再放下一本吧。', 'info');
      return;
    }
    els.fileInput.click();
  }

  function setUploadProgress(percent) {
    const rounded = clamp(Math.round(percent), 0, 100);
    els.uploadPercent.textContent = `${rounded}%`;
    els.uploadBar.style.width = `${rounded}%`;
    els.uploadProgressTrack.setAttribute('aria-valuenow', String(rounded));
  }

  function markUploadProcessing() {
    els.uploadStatus.textContent = '已上传，正在本地提取文字、目录与插图…';
    els.uploadPercent.textContent = '处理中';
    els.uploadBar.style.width = '100%';
    els.uploadProgressTrack.setAttribute('aria-valuenow', '100');
    els.uploadActive.classList.add('is-processing');
  }

  function uploadSuccessMessage(book) {
    const stats = book.stats || {};
    const pieces = [];
    if (Number(stats.chapters) > 0) pieces.push(`${stats.chapters} 个目录项`);
    if (Number(stats.images) > 0) pieces.push(`${stats.images} 幅插图`);
    if (Number(stats.characters) > 0) pieces.push(`${formatNumber(stats.characters)} 字`);
    if (!pieces.length) return '已经整理好，可以开始阅读了。';
    return `已整理出 ${pieces.join('、')}。`;
  }

  function handleUploadSuccess(book) {
    state.uploadInProgress = false;
    els.uploadActive.hidden = true;
    els.uploadActive.classList.remove('is-processing');
    els.uploadSuccess.hidden = false;
    els.uploadSuccessTitle.textContent = `《${book.title || '未命名书籍'}》已经上架`;
    els.uploadSuccessDesc.textContent = uploadSuccessMessage(book);
    els.uploadPanel.classList.remove('is-busy');
    toast(`《${book.title || '未命名书籍'}》已经放上书架。`, 'success');

    loadShelf({ silent: true }).catch(() => {});

    if (state.uploadResetTimer) window.clearTimeout(state.uploadResetTimer);
    state.uploadResetTimer = window.setTimeout(() => {
      state.uploadResetTimer = null;
      if (!state.uploadInProgress) showUploadIdle();
    }, 1900);
  }

  function handleUploadError(message) {
    state.uploadInProgress = false;
    showUploadIdle();
    toast(message || '上传没有成功，请再试一次。', 'error');
  }

  function beginUpload(file) {
    if (state.uploadInProgress) {
      toast('正在整理上一本书，请稍等。', 'info');
      return;
    }
    if (taskIsActive()) {
      toast('当前原文件还在处理中，请稍等任务完成。', 'info');
      return;
    }
    const validation = validateUpload(file);
    if (validation) {
      toast(validation, 'error');
      return;
    }
    if (state.uploadResetTimer) {
      window.clearTimeout(state.uploadResetTimer);
      state.uploadResetTimer = null;
    }
    state.uploadInProgress = true;

    els.uploadIdle.hidden = true;
    els.uploadActive.hidden = false;
    els.uploadSuccess.hidden = true;
    els.uploadActive.classList.remove('is-processing');
    els.uploadPanel.classList.add('is-busy');
    els.uploadFileIcon.textContent = (formatFromFilename(file.name) || 'BOOK').toUpperCase();
    els.uploadFileName.textContent = file.name;
    els.uploadStatus.textContent = '正在上传…';
    els.uploadPercent.textContent = '0%';
    els.uploadBar.style.width = '0%';
    els.uploadProgressTrack.setAttribute('aria-valuenow', '0');

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/imports', true);
    xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));
    xhr.setRequestHeader('X-AI-Enabled', state.ai.enabled && aiIsReady() ? '1' : '0');
    xhr.upload.addEventListener('progress', (event) => {
      if (event.lengthComputable) {
        const percent = (event.loaded / event.total) * 100;
        setUploadProgress(Math.min(99, percent));
      }
    });
    xhr.upload.addEventListener('load', () => {
      if (state.uploadInProgress) markUploadProcessing();
    });
    xhr.addEventListener('load', () => {
      let data = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch (error) {
        data = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && data && data.job) {
        state.task = taskFromJob(data.job);
        renderTask();
        scheduleTaskPoll(250);
      } else if (xhr.status >= 200 && xhr.status < 300 && data && data.book) {
        handleUploadSuccess(data.book);
      } else {
        handleUploadError((data && data.error) || `上传失败（${xhr.status}）`);
      }
    });
    xhr.addEventListener('error', () => {
      handleUploadError('上传失败，请确认拾页服务仍在运行。');
    });
    xhr.addEventListener('abort', () => {
      handleUploadError('上传被取消了。');
    });
    xhr.send(file);
  }

  function handleChosenFile(file) {
    if (!file) return;
    beginUpload(file);
  }

  function hasFileDrag(event) {
    const transfer = event.dataTransfer;
    if (!transfer || !transfer.types) return false;
    return Array.from(transfer.types).includes('Files');
  }

  function resetDragOverlay() {
    state.dragDepth = 0;
    els.dropOverlay.hidden = true;
  }

  /* ------------------------------------------------------------------------
     Reader setup
     ------------------------------------------------------------------------ */

  function defaultChapterLabel() {
    if (!state.reader) return '';
    const book = state.reader.book || {};
    const count = state.reader.toc.length;
    const author = book.author || '佚名';
    return `${author} · 共 ${count} 节`;
  }

  function bookHeroTemplate(book, tocCount) {
    const stats = book.stats || {};
    const format = formatFormat(book.format);
    const kicker = ['拾页藏书', format];
    if (book.page_count) kicker.push(`${book.page_count} 页`);
    const minutes = Math.max(1, Number(stats.reading_minutes) || 0);
    const images = Number(stats.images) || 0;
    const chips = [
      `<span class="hero-chip">${iconMarkup('i-list')}${tocCount} 个目录</span>`,
      `<span class="hero-chip">${iconMarkup('i-clock')}约 ${minutes} 分钟</span>`,
    ];
    if (images > 0) {
      chips.push(`<span class="hero-chip">${iconMarkup('i-image')}${images} 幅插图</span>`);
    }
    if (book.ocr && book.ocr.used) {
      chips.push(
        `<span class="hero-chip hero-chip-accent" title="${escapeHtml(book.ocr.engine || 'OCR')}">${iconMarkup('i-sparkle')}OCR 识别</span>`
      );
    }
    if (book.ai && book.ai.used) {
      chips.push(
        `<span class="hero-chip hero-chip-ai" title="${escapeHtml(book.ai.model || '云端模型')} / ${book.ai.vision ? '含原页图像' : '纯文字'}">${iconMarkup('i-sparkle')}AI 校正</span>`
      );
    } else if (book.ai && book.ai.error) {
      chips.push(
        `<span class="hero-chip hero-chip-warn" title="${escapeHtml(book.ai.error)}">${iconMarkup('i-alert')}AI 未完成</span>`
      );
    }
    return `
      <header class="book-hero" id="book-start">
        <p class="book-hero-kicker">${escapeHtml(kicker.join(' · '))}</p>
        <h2 class="book-hero-title">${escapeHtml(book.title || '未命名书籍')}</h2>
        <p class="book-hero-author">${escapeHtml(book.author || '佚名')}</p>
        <div class="book-hero-meta">${chips.join('')}</div>
      </header>`;
  }

  function createImageBlock(block, bookId, imageNumber) {
    const figure = document.createElement('figure');
    figure.className = 'book-figure';

    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'figure-image-button';
    const captionText = String(block.caption || '');
    const alt = captionText || block.alt || `插图 ${imageNumber}`;
    button.setAttribute('aria-label', `放大查看${alt}`);

    const image = document.createElement('img');
    image.src = assetUrl(bookId, block.src || '');
    image.alt = alt;
    image.loading = 'lazy';
    image.decoding = 'async';
    image.draggable = false;
    const imageWidth = Number(block.width) || 0;
    const imageHeight = Number(block.height) || 0;
    if (imageWidth > 0) image.setAttribute('width', String(block.width));
    if (imageHeight > 0) image.setAttribute('height', String(block.height));
    if (imageWidth > 0 && imageHeight > 0) {
      // Reserve the exact aspect ratio before the lazy image arrives, so the
      // scroll position and progress bar do not jump while reading.
      button.style.width = `min(100%, ${imageWidth}px)`;
      button.style.aspectRatio = `${imageWidth} / ${imageHeight}`;
      image.style.width = '100%';
    } else {
      image.style.width = 'auto';
    }

    button.appendChild(image);
    figure.appendChild(button);

    if (captionText) {
      const caption = document.createElement('figcaption');
      appendFormattedText(caption, captionText);
      figure.appendChild(caption);
    }
    return figure;
  }

  function createPageLabel(block) {
    const marker = document.createElement('div');
    marker.className = 'book-page-marker';
    marker.dataset.page = String(Number(block.page) || 0);
    marker.textContent = block.text || `第 ${Number(block.page) || 0} 页`;
    return marker;
  }

  function createFigureIndex(block, bookId) {
    const items = Array.isArray(block.items) ? block.items : [];
    if (!items.length) return null;
    const section = document.createElement('section');
    section.className = 'page-figure-index';
    section.setAttribute('aria-label', `第 ${Number(block.page) || 0} 页插图索引`);

    const head = document.createElement('div');
    head.className = 'page-figure-index-head';
    head.innerHTML = `${iconMarkup('i-image')}<span class="page-figure-index-title">本页插图</span><span class="page-figure-index-count">${items.length} 幅</span>`;
    section.appendChild(head);

    const grid = document.createElement('div');
    grid.className = 'page-figure-index-grid';
    for (const item of items) {
      const caption = String(item.caption || item.alt || '插图');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'page-figure-index-item';
      button.setAttribute('aria-label', `放大查看：${caption}`);

      const thumb = document.createElement('span');
      thumb.className = 'page-figure-index-thumb';
      const image = document.createElement('img');
      image.src = assetUrl(bookId, item.src || '');
      image.alt = caption;
      image.loading = 'lazy';
      image.decoding = 'async';
      image.draggable = false;
      thumb.appendChild(image);

      const label = document.createElement('span');
      label.className = 'page-figure-index-caption';
      appendFormattedText(label, caption);

      button.appendChild(thumb);
      button.appendChild(label);
      grid.appendChild(button);
    }
    section.appendChild(grid);
    return section;
  }

  function createAiBanner(book) {
    if (!book.ocr || !book.ocr.used || (book.ai && book.ai.used)) return null;
    if (!state.ai.ready || !state.ai.enabled) return null;
    const banner = document.createElement('div');
    banner.className = 'book-ai-banner';
    banner.innerHTML = `
      <span class="book-ai-banner-icon">${iconMarkup('i-sparkle')}</span>
      <div class="book-ai-banner-copy">
        <strong>本地 OCR 文字还可以更准确</strong>
        <p>用 AI 校正这本书的错字与公式；文字${state.ai.vision ? '和原页图像' : ''}会发送到你配置的云端模型。</p>
      </div>
      <button class="btn btn-primary" type="button" data-action="ai-correct">AI 校正本书</button>`;
    return banner;
  }

  function renderBookContent(book, toc, blocks) {
    const bookId = book.id;
    els.bookContent.innerHTML = bookHeroTemplate(book, toc.length);
    const fragment = document.createDocumentFragment();
    let imageNumber = 0;
    const aiBanner = createAiBanner(book);
    if (aiBanner) fragment.appendChild(aiBanner);

    for (const block of blocks) {
      if (!block || typeof block !== 'object') continue;
      if (block.type === 'anchor') {
        const anchor = document.createElement('span');
        anchor.className = 'book-anchor';
        anchor.id = block.anchor || '';
        if (anchor.id) fragment.appendChild(anchor);
      } else if (block.type === 'heading') {
        const level = clamp(Number(block.level) || 1, 1, 6);
        const heading = document.createElement(`h${Math.min(level + 1, 6)}`);
        heading.className = 'book-heading';
        heading.dataset.level = String(level);
        if (block.anchor) heading.id = block.anchor;
        appendFormattedText(heading, block.text || '');
        fragment.appendChild(heading);
      } else if (block.type === 'paragraph') {
        const paragraph = document.createElement('p');
        paragraph.className = 'book-paragraph';
        appendFormattedText(paragraph, block.text || '');
        fragment.appendChild(paragraph);
      } else if (block.type === 'image') {
        imageNumber += 1;
        fragment.appendChild(createImageBlock(block, bookId, imageNumber));
      } else if (block.type === 'page_label') {
        fragment.appendChild(createPageLabel(block));
      } else if (block.type === 'figure_index') {
        const indexBox = createFigureIndex(block, bookId);
        if (indexBox) fragment.appendChild(indexBox);
      } else if (block.type === 'note') {
        const note = document.createElement('div');
        note.className = 'book-note';
        appendFormattedText(note, block.text || '');
        fragment.appendChild(note);
      }
    }

    const end = document.createElement('section');
    end.className = 'book-end';
    end.innerHTML = `
      <p class="book-end-mark">— 全书完 —</p>
      <p class="book-end-copy">你已经读到这里了。可以留一个书签，或者回到书架挑下一本。</p>
      <button class="book-end-button" type="button" data-action="back-to-shelf">
        ${iconMarkup('i-arrow-left')}回到书架
      </button>`;
    fragment.appendChild(end);
    els.bookContent.appendChild(fragment);
  }

  function renderToc(toc) {
    els.tocPanel.innerHTML = '';
    const list = document.createElement('div');

    toc.forEach((entry, index) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'toc-item';
      button.dataset.anchor = entry.anchor || '';
      const level = clamp(Number(entry.level) || 1, 1, 6);
      button.dataset.level = String(level);
      button.style.paddingLeft = `${11 + (Math.min(level, 5) - 1) * 12}px`;
      button.title = entry.title || '';
      button.setAttribute('aria-label', `跳转到${entry.title || '这一节'}`);

      const number = document.createElement('span');
      number.className = 'toc-number';
      number.setAttribute('aria-hidden', 'true');
      number.textContent = String(index + 1).padStart(2, '0');

      const text = document.createElement('span');
      text.className = 'toc-text';
      appendFormattedText(text, entry.title || '未命名章节');

      button.appendChild(number);
      button.appendChild(text);
      list.appendChild(button);
    });

    if (!toc.length) {
      const empty = document.createElement('p');
      empty.className = 'bookmark-empty';
      empty.textContent = '这本书没有可用的目录。';
      els.tocPanel.appendChild(empty);
    } else {
      els.tocPanel.appendChild(list);
    }
    els.tocCount.textContent = String(toc.length);
    els.tocCount.hidden = toc.length === 0;
  }

  function renderBookmarks() {
    if (!state.reader) return;
    const bookmarks = state.reader.bookmarks || [];
    const sorted = bookmarks.slice().sort((left, right) => {
      const difference = Number(left.percent) - Number(right.percent);
      if (difference !== 0) return difference;
      return String(left.created_at || '').localeCompare(String(right.created_at || ''));
    });

    els.sidebarBookmarkCount.textContent = String(bookmarks.length);
    els.sidebarBookmarkCount.hidden = bookmarks.length === 0;
    els.headerBookmarkCount.textContent = String(bookmarks.length);
    els.headerBookmarkCount.hidden = bookmarks.length === 0;

    els.bookmarkTicks.innerHTML = sorted
      .map((bookmark) => {
        const percent = clamp(Number(bookmark.percent) || 0, 0, 100);
        const label = bookmark.label || '书签';
        return `<button class="bookmark-tick" type="button" data-bookmark-id="${escapeHtml(bookmark.id)}" style="left:${percent}%" title="${escapeHtml(`${label} · ${Math.round(percent)}%`)}" aria-label="跳转到书签：${escapeHtml(label)}"></button>`;
      })
      .join('');

    if (!sorted.length) {
      els.bookmarksPanel.innerHTML = `
        <div class="bookmark-empty">
          ${iconMarkup('i-bookmark')}
          <strong>还没有书签</strong>
          读到想记住的地方，点右上角的“添加书签”。拾页会记住你停下的位置。
        </div>`;
      return;
    }

    els.bookmarksPanel.innerHTML = sorted
      .map((bookmark) => {
        const label = bookmark.label || '未命名书签';
        const percent = clamp(Number(bookmark.percent) || 0, 0, 100);
        const snippet = bookmark.snippet || '';
        const date = formatDateTime(bookmark.created_at);
        return `
          <div class="bookmark-item">
            <button class="bookmark-open" type="button" data-bookmark-id="${escapeHtml(bookmark.id)}" data-percent="${percent}" aria-label="跳转到书签：${escapeHtml(label)}">
              <p class="bookmark-title">${escapeHtml(label)}</p>
              <div class="bookmark-meta">
                <span>${Math.round(percent)}%</span>
                ${date ? '<span class="meta-dot"></span>' : ''}
                ${date ? `<span>${escapeHtml(date)}</span>` : ''}
              </div>
              ${snippet ? `<p class="bookmark-excerpt">${escapeHtml(snippet)}</p>` : ''}
            </button>
            <button class="bookmark-delete" type="button" data-bookmark-id="${escapeHtml(bookmark.id)}" aria-label="删除书签：${escapeHtml(label)}" title="删除书签">
              ${iconMarkup('i-trash')}
            </button>
          </div>`;
      })
      .join('');
  }

  function buildTocTargets() {
    if (!state.reader) return;
    const fallback = $id('book-start');
    state.reader.targets = state.reader.toc.map((entry) => ({
      entry,
      element: $id(entry.anchor) || fallback,
    }));
  }

  function observeBookContent() {
    if (typeof ResizeObserver !== 'function') return;
    if (!contentResizeObserver) {
      contentResizeObserver = new ResizeObserver(() => {
        if (!state.reader || state.isRestoring) return;
        updateReadingState();
        scheduleProgressSave();
      });
    }
    contentResizeObserver.disconnect();
    contentResizeObserver.observe(els.bookContent);
  }

  function setupReader(data, bookId) {
    const book = Object.assign({}, data.book || {}, { id: bookId });
    const toc = Array.isArray(data.toc) ? data.toc : [];
    const blocks = Array.isArray(data.blocks) ? data.blocks : [];
    const bookmarks = Array.isArray(data.bookmarks) ? data.bookmarks : [];

    state.reader = {
      book,
      toc,
      blocks,
      bookmarks,
      targets: [],
      activeAnchor: null,
      activeEntry: null,
      pendingBookmark: null,
    };
    state.lastSaved = null;
    state.isRestoring = false;

    els.readerBookTitle.textContent = book.title || '未命名书籍';
    document.title = `《${book.title || '未命名书籍'}》 · 拾页`;
    els.readerChapterLabel.textContent = defaultChapterLabel();

    setProgressUI(0);
    els.bookmarkTicks.innerHTML = '';
    els.readerMain.scrollTop = 0;
    renderBookContent(book, toc, blocks);
    renderToc(toc);
    renderBookmarks();
    buildTocTargets();
    observeBookContent();
    setActiveTocEntry(null);
    els.readerLoading.hidden = true;

    const initialPercent = getProgressPercent(book.progress);
    const initialAnchor = book.progress && book.progress.anchor;
    if (initialAnchor || initialPercent > 0) {
      restoreReadingPosition(initialPercent, initialAnchor);
    } else {
      updateReadingState();
    }

    window.setTimeout(() => {
      const main = els.readerMain;
      if (main && typeof main.focus === 'function') {
        try {
          main.focus({ preventScroll: true });
        } catch (error) {
          main.focus();
        }
      }
    }, 30);
  }

  function restoreReadingPosition(percent, anchor) {
    state.isRestoring = true;
    window.requestAnimationFrame(() => {
      if (!state.reader) return;
      const main = els.readerMain;
      const target = anchor ? $id(anchor) : null;
      if (target) {
        // Prefer the stored chapter anchor: it remains meaningful even when
        // OCR/reprocessing slightly changes the total scroll height.
        main.scrollTop = Math.max(
          0,
          target.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop - 26
        );
      } else {
        const maxScroll = Math.max(0, main.scrollHeight - main.clientHeight);
        main.scrollTop = (clamp(percent, 0, 100) / 100) * maxScroll;
      }
      updateReadingState();
      window.setTimeout(() => {
        if (!state.reader) return;
        state.isRestoring = false;
        updateReadingState();
      }, 260);
    });
  }

  /* ------------------------------------------------------------------------
     Reader view switching
     ------------------------------------------------------------------------ */

  function resetReaderLayout() {
    resetDragOverlay();
    els.readerLoading.hidden = true;
    els.bookContent.innerHTML = '';
    els.tocPanel.innerHTML = '';
    els.bookmarksPanel.innerHTML = '';
    els.bookmarkTicks.innerHTML = '';
    els.toTopBtn.hidden = true;
    els.readerMain.scrollTop = 0;
    setProgressUI(0);
    els.headerBookmarkCount.textContent = '0';
    els.headerBookmarkCount.hidden = true;
    els.sidebarBookmarkCount.textContent = '0';
    els.sidebarBookmarkCount.hidden = true;
    els.tocCount.textContent = '0';
    els.tocCount.hidden = true;
  }

  async function openReader(bookId) {
    if (state.reader) flushProgress(true);
    const token = ++state.readerToken;
    state.reader = null;
    state.isRestoring = false;
    state.lastSaved = null;
    clearTimeout(state.saveTimer);
    state.saveTimer = null;

    if (els.bookmarkDialog.open) els.bookmarkDialog.close();
    if (els.confirmDialog.open) settleConfirm(false);
    closeLightbox();

    document.body.dataset.view = 'reader';
    document.body.classList.add('reader-open');
    els.readerView.hidden = false;
    els.readerView.classList.remove('is-loading');
    els.readerLoading.hidden = false;
    els.readerBookTitle.textContent = '正在翻开…';
    els.readerChapterLabel.textContent = '正在打开这本书';
    resetReaderLayout();

    applyTheme();
    applyFontSize();

    const cached = state.books.find((book) => book.id === bookId);
    if (cached) els.readerBookTitle.textContent = cached.title || '正在翻开…';

    state.sidebarPanel = 'toc';
    setSidebarPanel('toc');
    const openSidebar = !NARROW_SIDEBAR_QUERY.matches;
    setSidebarOpen(openSidebar);

    try {
      const data = await api(`/api/books/${encodeURIComponent(bookId)}/content`);
      if (token !== state.readerToken || !els.readerView || els.readerView.hidden) return;
      setupReader(data, bookId);
    } catch (error) {
      if (token !== state.readerToken || els.readerView.hidden) return;
      els.readerLoading.hidden = true;
      toast(error.message || '无法打开这本书。', 'error');
      window.history.replaceState(null, '', '#/');
      route();
    }
  }

  function hideReaderView() {
    if (contentResizeObserver) contentResizeObserver.disconnect();
    els.readerView.hidden = true;
    els.readerView.classList.remove('sidebar-open');
    els.readerView.classList.remove('is-loading');
    document.body.dataset.view = 'shelf';
    document.body.classList.remove('reader-open');
    document.title = '拾页 · 本地电子书阅读器';
    els.readerLoading.hidden = true;
    resetDragOverlay();
    closeLightbox();
  }

  function goBackToShelf() {
    if (state.reader) flushProgress(true);
    if (window.location.hash === '#/' || window.location.hash === '') {
      route();
    } else {
      window.history.replaceState(null, '', '#/');
      route();
    }
  }

  function route() {
    const match = window.location.hash.match(/^#\/read\/([^/?#]+)\/?$/);
    if (match) {
      let bookId = '';
      try {
        bookId = decodeURIComponent(match[1]);
      } catch (error) {
        bookId = '';
      }
      if (bookId) {
        openReader(bookId);
        return;
      }
    }

    const wasReader = Boolean(state.reader) || document.body.dataset.view === 'reader';
    if (state.reader) flushProgress(true);
    state.readerToken += 1;
    state.reader = null;
    state.isRestoring = false;
    state.lastSaved = null;
    clearTimeout(state.saveTimer);
    state.saveTimer = null;
    if (els.bookmarkDialog.open) els.bookmarkDialog.close();
    if (els.confirmDialog.open) settleConfirm(false);
    hideReaderView();
    if (!state.loaded || wasReader) loadShelf({ silent: state.loaded });
  }

  /* ------------------------------------------------------------------------
     Reading state: scrollspy, progress, saves
     ------------------------------------------------------------------------ */

  function getCurrentPercent() {
    const main = els.readerMain;
    const maxScroll = main.scrollHeight - main.clientHeight;
    if (maxScroll <= 0) return 100;
    return clamp((main.scrollTop / maxScroll) * 100, 0, 100);
  }

  function setProgressUI(percent) {
    els.readingProgressBar.style.width = `${clamp(percent, 0, 100)}%`;
  }

  function findActiveTocEntry() {
    if (!state.reader) return null;
    const mainRect = els.readerMain.getBoundingClientRect();
    const threshold = mainRect.top + Math.min(165, Math.max(96, mainRect.height * 0.28));
    let bestEntry = null;
    let bestTop = -Infinity;

    for (const target of state.reader.targets) {
      if (!target.element || !target.element.isConnected) continue;
      const top = target.element.getBoundingClientRect().top;
      if (top <= threshold && top > bestTop + 1) {
        bestEntry = target.entry;
        bestTop = top;
      }
    }
    return bestEntry;
  }

  function setActiveTocEntry(entry) {
    if (!state.reader) return;
    const anchor = entry ? entry.anchor || null : null;
    if (state.reader.activeAnchor === anchor) {
      state.reader.activeEntry = entry || null;
      return;
    }
    state.reader.activeAnchor = anchor;
    state.reader.activeEntry = entry || null;

    for (const button of els.tocPanel.querySelectorAll('.toc-item')) {
      const isActive = Boolean(anchor) && button.dataset.anchor === anchor;
      button.classList.toggle('is-active', isActive);
      if (isActive) {
        button.setAttribute('aria-current', 'location');
      } else {
        button.removeAttribute('aria-current');
      }
    }

    els.readerChapterLabel.textContent = entry && entry.title ? entry.title : defaultChapterLabel();
  }

  function updateReadingState() {
    if (!state.reader) return;
    const percent = getCurrentPercent();
    setProgressUI(percent);
    setActiveTocEntry(findActiveTocEntry());
    els.toTopBtn.hidden = els.readerMain.scrollTop < 420;
  }

  function progressPayload() {
    if (!state.reader) return null;
    const entry = state.reader.activeEntry;
    return {
      percent: Math.round(getCurrentPercent() * 100) / 100,
      anchor: (entry && entry.anchor) || 'book-start',
      chapter: (entry && entry.title) || state.reader.book.title || '',
    };
  }

  async function saveProgress(options = {}) {
    if (!state.reader) return;
    const payload = progressPayload();
    if (!payload) return;
    if (
      state.lastSaved &&
      Math.abs(state.lastSaved.percent - payload.percent) < 0.02 &&
      state.lastSaved.anchor === payload.anchor
    ) {
      return;
    }
    state.lastSaved = payload;

    const bookId = state.reader.book.id;
    try {
      const response = await fetch(`/api/books/${encodeURIComponent(bookId)}/progress`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        keepalive: Boolean(options.keepalive),
      });
      if (!response.ok) return;
      const data = await response.json().catch(() => null);
      if (!data || !data.progress) return;
      if (state.reader && state.reader.book.id === bookId) {
        state.reader.book.progress = data.progress;
      }
      const cached = state.books.find((book) => book.id === bookId);
      if (cached) {
        cached.progress = data.progress;
        // If the shelf finished loading before this save reached the server,
        // refresh its progress indicator without disturbing the reader.
        if (document.body.dataset.view === 'shelf' && state.loaded) {
          renderShelf();
        }
      }
    } catch (error) {
      /* Reading progress is best-effort; never interrupt the reader for it. */
    }
  }

  function scheduleProgressSave() {
    if (!state.reader || state.isRestoring) return;
    if (state.saveTimer) window.clearTimeout(state.saveTimer);
    state.saveTimer = window.setTimeout(() => {
      state.saveTimer = null;
      saveProgress();
    }, 850);
  }

  function flushProgress(keepalive = false) {
    if (!state.reader) return;
    if (state.saveTimer) {
      window.clearTimeout(state.saveTimer);
      state.saveTimer = null;
    }
    saveProgress({ keepalive });
  }

  let scrollFrame = null;
  function handleReaderScroll() {
    if (!state.reader) return;
    if (scrollFrame != null) return;
    scrollFrame = window.requestAnimationFrame(() => {
      scrollFrame = null;
      if (!state.reader) return;
      updateReadingState();
      if (!state.isRestoring) scheduleProgressSave();
    });
  }

  /* ------------------------------------------------------------------------
     Navigation, sidebar, theme, font
     ------------------------------------------------------------------------ */

  function setSidebarOpen(open) {
    state.sidebarOpen = Boolean(open);
    els.readerView.classList.toggle('sidebar-open', state.sidebarOpen);
    els.tocToggleBtn.setAttribute('aria-expanded', String(state.sidebarOpen));
  }

  function setSidebarPanel(panel) {
    if (panel !== 'toc' && panel !== 'bookmarks') return;
    state.sidebarPanel = panel;
    const showingToc = panel === 'toc';
    els.tocTabBtn.classList.toggle('is-active', showingToc);
    els.bookmarksTabBtn.classList.toggle('is-active', !showingToc);
    els.tocTabBtn.setAttribute('aria-selected', String(showingToc));
    els.bookmarksTabBtn.setAttribute('aria-selected', String(!showingToc));
    els.tocTabBtn.tabIndex = showingToc ? 0 : -1;
    els.bookmarksTabBtn.tabIndex = showingToc ? -1 : 0;
    els.tocPanel.hidden = !showingToc;
    els.bookmarksPanel.hidden = showingToc;
  }

  function closeSidebarForSmallScreen() {
    if (NARROW_SIDEBAR_QUERY.matches && state.sidebarOpen) setSidebarOpen(false);
  }

  function jumpToAnchor(anchor, options = {}) {
    if (!state.reader) return;
    const target = $id(anchor) || $id('book-start');
    if (!target) return;
    const main = els.readerMain;
    const top =
      target.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop - 26;
    const smooth = options.smooth !== false && !prefersReducedMotion();
    main.scrollTo({ top: Math.max(0, top), behavior: smooth ? 'smooth' : 'auto' });
    if (options.closeSidebar) closeSidebarForSmallScreen();
  }

  function jumpToPercent(percent, options = {}) {
    if (!state.reader) return;
    const main = els.readerMain;
    const maxScroll = Math.max(0, main.scrollHeight - main.clientHeight);
    const smooth = options.smooth !== false && !prefersReducedMotion();
    main.scrollTo({
      top: (clamp(Number(percent) || 0, 0, 100) / 100) * maxScroll,
      behavior: smooth ? 'smooth' : 'auto',
    });
    if (options.closeSidebar) closeSidebarForSmallScreen();
  }

  function applyTheme() {
    if (!THEMES[state.theme]) state.theme = 'paper';
    const theme = THEMES[state.theme];
    els.readerView.dataset.theme = state.theme;
    els.themeLabel.textContent = theme.label;
    const use = els.themeIcon.querySelector('use');
    if (use) use.setAttribute('href', theme.icon);
    els.themeToggleBtn.title = `当前主题：${theme.label}，点击切换`;
    els.themeToggleBtn.setAttribute('aria-label', `切换阅读主题，当前为${theme.label}`);
  }

  function cycleTheme() {
    const current = THEME_ORDER.indexOf(state.theme);
    state.theme = THEME_ORDER[(current + 1 + THEME_ORDER.length) % THEME_ORDER.length];
    storageSet(STORAGE.theme, state.theme);
    applyTheme();
  }

  function applyFontSize() {
    state.fontSize = clamp(Number(state.fontSize) || FONT_DEFAULT, FONT_MIN, FONT_MAX);
    els.readerView.style.setProperty('--reading-size', `${state.fontSize}px`);
    els.fontSmallerBtn.disabled = state.fontSize <= FONT_MIN;
    els.fontLargerBtn.disabled = state.fontSize >= FONT_MAX;
    els.fontSmallerBtn.title = '减小字号';
    els.fontLargerBtn.title = '增大字号';
  }

  function changeFontSize(delta) {
    state.fontSize = clamp(state.fontSize + delta, FONT_MIN, FONT_MAX);
    storageSet(STORAGE.fontSize, state.fontSize);
    applyFontSize();
  }

  /* ------------------------------------------------------------------------
     Bookmarks
     ------------------------------------------------------------------------ */

  function findVisibleSnippet() {
    const mainTop = els.readerMain.getBoundingClientRect().top;
    const threshold = mainTop + 88;
    const nodes = els.bookContent.querySelectorAll(
      '.book-paragraph, .book-heading, .book-hero-title, .book-figure'
    );
    for (const node of nodes) {
      if (node.getBoundingClientRect().bottom < threshold) continue;
      if (node.classList.contains('book-figure')) {
        const caption = node.querySelector('figcaption');
        return caption ? truncateText(caption.textContent, 108) : '插图';
      }
      const text = truncateText(node.textContent, 108);
      if (text) return text;
    }
    if (state.reader && state.reader.book) {
      return truncateText(state.reader.book.title || '', 108);
    }
    return '';
  }

  function openBookmarkDialog() {
    if (!state.reader) return;
    const percent = Math.round(getCurrentPercent() * 100) / 100;
    const entry = findActiveTocEntry() || state.reader.activeEntry;
    const chapterTitle = (entry && entry.title) || state.reader.book.title || '全书';
    const defaultLabel =
      entry && entry.title && entry.title !== '全文'
        ? entry.title
        : state.reader.book.title || chapterTitle;
    const snippet = findVisibleSnippet();

    state.reader.pendingBookmark = {
      percent,
      anchor: (entry && entry.anchor) || 'book-start',
      chapter: chapterTitle,
      defaultLabel,
      snippet,
    };
    els.bookmarkChapterPreview.textContent = chapterTitle;
    els.bookmarkPercentPreview.textContent = `${Math.round(percent)}%`;
    els.bookmarkSnippetPreview.textContent = snippet || '这一刻，停留在书页之间。';
    els.bookmarkLabelInput.value = truncateText(defaultLabel, 60);
    els.bookmarkSaveBtn.disabled = false;

    if (typeof els.bookmarkDialog.showModal === 'function') {
      if (!els.bookmarkDialog.open) els.bookmarkDialog.showModal();
    } else {
      els.bookmarkDialog.setAttribute('open', '');
    }
    window.setTimeout(() => {
      els.bookmarkLabelInput.focus();
      els.bookmarkLabelInput.select();
    }, 20);
  }

  async function submitBookmark(event) {
    if (event) event.preventDefault();
    if (!state.reader || !state.reader.pendingBookmark) return;
    const pending = state.reader.pendingBookmark;
    const label =
      truncateText(els.bookmarkLabelInput.value, 120) || pending.defaultLabel || '未命名书签';
    const bookId = state.reader.book.id;

    els.bookmarkSaveBtn.disabled = true;
    try {
      const data = await api(`/api/books/${encodeURIComponent(bookId)}/bookmarks`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          label,
          anchor: pending.anchor,
          percent: pending.percent,
          snippet: pending.snippet,
        }),
      });
      if (!state.reader || state.reader.book.id !== bookId) {
        if (els.bookmarkDialog.open) els.bookmarkDialog.close();
        return;
      }
      state.reader.bookmarks = Array.isArray(data.bookmarks) ? data.bookmarks : state.reader.bookmarks;
      renderBookmarks();
      if (els.bookmarkDialog.open) els.bookmarkDialog.close();
      toast('书签已保存，拾页会记得这里。', 'success');
    } catch (error) {
      els.bookmarkSaveBtn.disabled = false;
      toast(error.message || '书签保存失败。', 'error');
    }
  }

  async function deleteBookmark(bookmarkId) {
    if (!state.reader) return;
    const bookmark = state.reader.bookmarks.find((item) => item.id === bookmarkId);
    if (!bookmark) return;
    const confirmed = await askConfirm({
      title: '删除这个书签？',
      message: `“${bookmark.label || '未命名书签'}”会从这本书的书签列表中移除。`,
      okLabel: '删除',
      danger: true,
      icon: 'i-bookmark',
    });
    if (!confirmed) return;
    const bookId = state.reader.book.id;
    try {
      const data = await api(
        `/api/books/${encodeURIComponent(bookId)}/bookmarks/${encodeURIComponent(bookmarkId)}`,
        { method: 'DELETE' }
      );
      if (!state.reader || state.reader.book.id !== bookId) return;
      state.reader.bookmarks = Array.isArray(data.bookmarks) ? data.bookmarks : [];
      renderBookmarks();
      toast('书签已删除。', 'success');
    } catch (error) {
      toast(error.message || '删除书签失败。', 'error');
    }
  }

  /* ------------------------------------------------------------------------
     Lightbox
     ------------------------------------------------------------------------ */

  function openLightbox(src, alt, caption) {
    if (!src) return;
    state.lightboxPreviousFocus = document.activeElement;
    els.lightboxImage.src = src;
    els.lightboxImage.alt = alt || '';
    els.lightboxCaption.textContent = caption || alt || '';
    els.lightbox.hidden = false;
    window.setTimeout(() => els.lightboxCloseBtn.focus(), 20);
  }

  function closeLightbox() {
    if (els.lightbox.hidden) return;
    els.lightbox.hidden = true;
    els.lightboxImage.removeAttribute('src');
    els.lightboxImage.alt = '';
    const previous = state.lightboxPreviousFocus;
    state.lightboxPreviousFocus = null;
    if (previous && typeof previous.focus === 'function' && document.contains(previous)) {
      try {
        previous.focus({ preventScroll: true });
      } catch (error) {
        previous.focus();
      }
    }
  }

  /* ------------------------------------------------------------------------
     Event wiring
     ------------------------------------------------------------------------ */

  function bindShelfEvents() {
    els.uploadIdle.addEventListener('click', openFilePicker);
    els.uploadIdle.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        openFilePicker();
      }
    });
    els.emptyUploadBtn.addEventListener('click', () => {
      if (els.emptyUploadBtn.dataset.action === 'retry') {
        loadShelf();
      } else {
        openFilePicker();
      }
    });
    els.fileInput.addEventListener('change', (event) => {
      const file = event.target.files && event.target.files[0];
      event.target.value = '';
      handleChosenFile(file);
    });

    els.booksGrid.addEventListener('click', (event) => {
      const deleteButton = event.target.closest('[data-action="delete"]');
      if (deleteButton) {
        event.preventDefault();
        event.stopPropagation();
        const card = deleteButton.closest('.book-card');
        if (card) deleteBook(card.dataset.bookId);
        return;
      }
      const card = event.target.closest('.book-card');
      if (card) openBook(card.dataset.bookId);
    });
    els.booksGrid.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      if (event.target.closest('button')) return;
      if (!event.target.classList.contains('book-card')) return;
      event.preventDefault();
      openBook(event.target.dataset.bookId);
    });

    els.searchInput.addEventListener('input', (event) => {
      state.search = event.target.value || '';
      renderShelf();
    });
    els.sortSelect.addEventListener('change', (event) => {
      const value = event.target.value;
      state.sort = value === 'title' || value === 'progress' ? value : 'recent';
      storageSet(STORAGE.sort, state.sort);
      renderShelf();
    });
    els.clearSearchBtn.addEventListener('click', () => {
      els.searchInput.value = '';
      state.search = '';
      renderShelf();
      els.searchInput.focus();
    });

    // Drag and drop anywhere on the shelf.
    window.addEventListener('dragenter', (event) => {
      if (document.body.dataset.view !== 'shelf' || !hasFileDrag(event)) return;
      event.preventDefault();
      state.dragDepth += 1;
      if (!state.uploadInProgress) els.dropOverlay.hidden = false;
    });
    window.addEventListener('dragover', (event) => {
      if (document.body.dataset.view !== 'shelf' || !hasFileDrag(event)) return;
      event.preventDefault();
      if (event.dataTransfer) {
        event.dataTransfer.dropEffect = state.uploadInProgress ? 'none' : 'copy';
      }
    });
    window.addEventListener('dragleave', (event) => {
      if (document.body.dataset.view !== 'shelf') return;
      if (state.dragDepth > 0) {
        state.dragDepth -= 1;
        if (state.dragDepth === 0) els.dropOverlay.hidden = true;
      }
    });
    window.addEventListener('drop', (event) => {
      if (document.body.dataset.view !== 'shelf' || !hasFileDrag(event)) return;
      event.preventDefault();
      resetDragOverlay();
      const files = event.dataTransfer ? Array.from(event.dataTransfer.files || []) : [];
      if (!files.length) return;
      if (files.length > 1) {
        toast('一次放一本就好，已选择第一本。', 'info');
      }
      beginUpload(files[0]);
    });

    window.addEventListener('dragover', (event) => {
      // Keep the browser from navigating away when a file is dropped outside
      // the shelf (for example while the reader is open).
      if (hasFileDrag(event)) event.preventDefault();
    });
    window.addEventListener('drop', (event) => {
      if (hasFileDrag(event)) event.preventDefault();
    });
  }

  function bindReaderEvents() {
    els.backToShelfBtn.addEventListener('click', goBackToShelf);

    els.readerMain.addEventListener('scroll', handleReaderScroll, { passive: true });
    els.toTopBtn.addEventListener('click', () => {
      els.readerMain.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
    });

    els.tocToggleBtn.addEventListener('click', () => {
      if (!state.reader) return;
      if (state.sidebarOpen) {
        setSidebarOpen(false);
      } else {
        setSidebarPanel('toc');
        setSidebarOpen(true);
      }
    });
    els.bookmarksToggleBtn.addEventListener('click', () => {
      if (!state.reader) return;
      if (state.sidebarOpen && state.sidebarPanel === 'bookmarks') {
        setSidebarOpen(false);
      } else {
        setSidebarPanel('bookmarks');
        setSidebarOpen(true);
      }
    });
    els.addBookmarkBtn.addEventListener('click', openBookmarkDialog);
    els.themeToggleBtn.addEventListener('click', cycleTheme);
    els.fontSmallerBtn.addEventListener('click', () => changeFontSize(-1));
    els.fontLargerBtn.addEventListener('click', () => changeFontSize(1));

    els.tocTabBtn.addEventListener('click', () => {
      setSidebarPanel('toc');
      setSidebarOpen(true);
    });
    els.bookmarksTabBtn.addEventListener('click', () => {
      setSidebarPanel('bookmarks');
      setSidebarOpen(true);
    });
    els.sidebarBackdrop.addEventListener('click', () => setSidebarOpen(false));

    els.tocPanel.addEventListener('click', (event) => {
      const button = event.target.closest('.toc-item');
      if (!button || !state.reader) return;
      jumpToAnchor(button.dataset.anchor, { smooth: true, closeSidebar: true });
    });

    els.bookmarksPanel.addEventListener('click', (event) => {
      if (!state.reader) return;
      const deleteButton = event.target.closest('.bookmark-delete');
      if (deleteButton) {
        event.preventDefault();
        event.stopPropagation();
        deleteBookmark(deleteButton.dataset.bookmarkId);
        return;
      }
      const openButton = event.target.closest('.bookmark-open');
      if (openButton) {
        jumpToPercent(openButton.dataset.percent, { smooth: true, closeSidebar: true });
      }
    });
    els.bookmarkTicks.addEventListener('click', (event) => {
      const tick = event.target.closest('.bookmark-tick');
      if (!tick || !state.reader) return;
      const bookmark = state.reader.bookmarks.find((item) => item.id === tick.dataset.bookmarkId);
      if (bookmark) jumpToPercent(bookmark.percent, { smooth: true });
    });

    els.bookContent.addEventListener('click', (event) => {
      const backButton = event.target.closest('[data-action="back-to-shelf"]');
      if (backButton) {
        goBackToShelf();
        return;
      }
      const aiCorrectButton = event.target.closest('[data-action="ai-correct"]');
      if (aiCorrectButton) {
        startAiCorrection();
        return;
      }
      const figureButton = event.target.closest('.figure-image-button');
      if (figureButton) {
        const image = figureButton.querySelector('img');
        const caption = figureButton.parentElement.querySelector('figcaption');
        if (image) openLightbox(image.currentSrc || image.src, image.alt, caption ? caption.textContent : '');
        return;
      }
      const indexButton = event.target.closest('.page-figure-index-item');
      if (indexButton) {
        const image = indexButton.querySelector('img');
        const caption = indexButton.querySelector('.page-figure-index-caption');
        if (image) {
          openLightbox(
            image.currentSrc || image.src,
            image.alt,
            caption ? caption.textContent : image.alt
          );
        }
      }
    });

    els.bookmarkForm.addEventListener('submit', submitBookmark);
    els.bookmarkCancelBtn.addEventListener('click', () => {
      if (els.bookmarkDialog.open) els.bookmarkDialog.close();
    });
    els.bookmarkDialog.addEventListener('close', () => {
      els.bookmarkSaveBtn.disabled = false;
      if (state.reader) state.reader.pendingBookmark = null;
    });
    els.bookmarkDialog.addEventListener('click', (event) => {
      if (event.target === els.bookmarkDialog) els.bookmarkDialog.close();
    });

    els.lightboxCloseBtn.addEventListener('click', closeLightbox);
    els.lightbox.addEventListener('click', (event) => {
      if (event.target === els.lightbox) closeLightbox();
    });
  }

  function bindAiEvents() {
    els.aiSettingsBtn.addEventListener('click', openAiSettings);
    els.aiQuickSettings.addEventListener('click', openAiSettings);
    els.aiQuickToggle.addEventListener('change', toggleQuickAi);
    els.aiCancelBtn.addEventListener('click', () => {
      if (els.aiSettingsDialog.open) els.aiSettingsDialog.close();
    });
    els.aiSettingsForm.addEventListener('submit', (event) => {
      event.preventDefault();
      saveAiSettings();
    });
    els.aiTestBtn.addEventListener('click', testAiSettings);
    els.aiSettingsDialog.addEventListener('click', (event) => {
      if (event.target === els.aiSettingsDialog) els.aiSettingsDialog.close();
    });
    els.aiSettingsDialog.addEventListener('close', () => {
      els.aiKeyInput.value = '';
    });
    els.taskCloseBtn.addEventListener('click', closeTask);
    els.taskActionBtn.addEventListener('click', runTaskAction);
    els.taskCancelBtn.addEventListener('click', cancelTask);
  }

  function bindGlobalEvents() {
    window.addEventListener('hashchange', route);
    window.addEventListener('resize', () => {
      if (state.reader) updateReadingState();
    });

    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        if (!els.lightbox.hidden) {
          closeLightbox();
          return;
        }
        const openDialog = document.querySelector('dialog[open]');
        if (openDialog) return;
        if (state.reader && NARROW_SIDEBAR_QUERY.matches && state.sidebarOpen) {
          setSidebarOpen(false);
        }
        return;
      }
      if (
        event.key === '/' &&
        document.body.dataset.view === 'shelf' &&
        !isEditableElement(event.target) &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey
      ) {
        event.preventDefault();
        els.searchInput.focus();
      }
    });

    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden' && state.reader) flushProgress(true);
    });
    window.addEventListener('pagehide', () => {
      if (state.reader) flushProgress(true);
    });
    window.addEventListener('beforeunload', () => {
      if (state.reader) flushProgress(true);
    });
  }

  function init() {
    const savedTheme = storageGet(STORAGE.theme, 'paper');
    state.theme = THEME_ORDER.includes(savedTheme) ? savedTheme : 'paper';
    const savedFont = parseInt(storageGet(STORAGE.fontSize, String(FONT_DEFAULT)), 10);
    state.fontSize = Number.isFinite(savedFont) ? clamp(savedFont, FONT_MIN, FONT_MAX) : FONT_DEFAULT;
    const savedSort = storageGet(STORAGE.sort, 'recent');
    state.sort = ['recent', 'title', 'progress'].includes(savedSort) ? savedSort : 'recent';
    els.sortSelect.value = state.sort;

    applyTheme();
    applyFontSize();
    setupConfirmDialog();
    bindShelfEvents();
    bindReaderEvents();
    bindAiEvents();
    bindGlobalEvents();
    loadAiSettings();
    route();
    resumeActiveTask();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
