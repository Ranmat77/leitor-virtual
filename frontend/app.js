/* ============================================================================
   Leitor Virtual — Frontend Vanilla (ES2020+, 100% Offline)
   ============================================================================ */

(() => {
  'use strict';

  const STORAGE_KEYS = {
    fontSize: 'leitorVirtual.fontSize',
    speed: 'leitorVirtual.speed',
    voice: 'leitorVirtual.voice',
    autoScroll: 'leitorVirtual.autoScroll',
    positionPrefix: 'leitorVirtual.pos.',
  };

  const FONT_MIN = 15;
  const FONT_MAX = 26;
  const FONT_DEFAULT = 19;

  const SPEED_STEPS = [0.75, 1.0, 1.25, 1.5, 1.75, 2.0];
  const SPEED_DEFAULT = 1.0;

  const WS_BACKOFF_INITIAL = 1000;
  const WS_BACKOFF_MAX = 10000;

  // --------------------------------------------------------------------------
  // Referências DOM
  // --------------------------------------------------------------------------
  const dom = {
    dropOverlay: document.getElementById('drop-overlay'),
    toastContainer: document.getElementById('toast-container'),

    selectionPopover: document.getElementById('selection-popover'),
    btnPlaySelection: document.getElementById('btn-play-selection'),

    btnWatchPick: document.getElementById('btn-watch-pick'),
    btnWatchPathToggle: document.getElementById('btn-watch-path-toggle'),
    watchPathPanel: document.getElementById('watch-path-panel'),
    watchPathForm: document.getElementById('watch-path-form'),
    watchPathInput: document.getElementById('watch-path-input'),
    btnWatchStart: document.getElementById('btn-watch-start'),
    btnWatchPathClose: document.getElementById('btn-watch-path-close'),

    btnOpenFile: document.getElementById('btn-open-file'),
    fileInput: document.getElementById('file-input'),

    btnPasteToggle: document.getElementById('btn-paste-toggle'),
    pastePanel: document.getElementById('paste-panel'),
    pasteForm: document.getElementById('paste-form'),
    pasteTitle: document.getElementById('paste-title'),
    pasteTextarea: document.getElementById('paste-textarea'),
    btnPasteClear: document.getElementById('btn-paste-clear'),
    btnPasteClose: document.getElementById('btn-paste-close'),
    btnPasteLoad: document.getElementById('btn-paste-load'),

    liveBadge: document.getElementById('live-badge'),
    liveBadgeText: document.getElementById('live-badge-text'),
    btnWatchStop: document.getElementById('btn-watch-stop'),

    btnFontDec: document.getElementById('btn-font-dec'),
    btnFontInc: document.getElementById('btn-font-inc'),
    fontSizeLabel: document.getElementById('font-size-label'),

    modelBanner: document.getElementById('model-banner'),
    btnBannerRecheck: document.getElementById('btn-banner-recheck'),

    emptyState: document.getElementById('empty-state'),
    btnEmptyWatch: document.getElementById('btn-empty-watch'),
    btnEmptyPaste: document.getElementById('btn-empty-paste'),

    documentView: document.getElementById('document-view'),
    docSourceBadge: document.getElementById('doc-source-badge'),
    docFilepath: document.getElementById('doc-filepath'),
    btnJumpToggle: document.getElementById('btn-jump-toggle'),
    btnAutoscroll: document.getElementById('btn-autoscroll'),
    docTitle: document.getElementById('doc-title'),
    docStats: document.getElementById('doc-stats'),
    guideWelcomeBanner: document.getElementById('guide-welcome-banner'),
    btnGuidePlay: document.getElementById('btn-guide-play'),
    resumeBar: document.getElementById('resume-bar'),
    resumeBarText: document.getElementById('resume-bar-text'),
    btnResumeGo: document.getElementById('btn-resume-go'),
    btnResumeDismiss: document.getElementById('btn-resume-dismiss'),
    jumpPanel: document.getElementById('jump-panel'),
    jumpSearchInput: document.getElementById('jump-search-input'),
    jumpParagraphForm: document.getElementById('jump-paragraph-form'),
    jumpParagraphInput: document.getElementById('jump-paragraph-input'),
    btnJumpParagraph: document.getElementById('btn-jump-paragraph'),
    jumpResults: document.getElementById('jump-results'),
    jumpHeadingsWrap: document.getElementById('jump-headings-wrap'),
    jumpHeadingsList: document.getElementById('jump-headings-list'),
    blocksContainer: document.getElementById('blocks-container'),

    progressTrack: document.getElementById('progress-track'),
    progressFill: document.getElementById('progress-fill'),
    statusDot: document.getElementById('status-dot'),
    playerStatus: document.getElementById('player-status'),
    playerProgress: document.getElementById('player-progress'),

    btnPrev: document.getElementById('btn-prev'),
    btnPlayPause: document.getElementById('btn-play-pause'),
    iconPlay: document.getElementById('icon-play'),
    iconPause: document.getElementById('icon-pause'),
    btnNext: document.getElementById('btn-next'),
    btnStop: document.getElementById('btn-stop'),

    speedSelect: document.getElementById('speed-select'),
    voiceSelect: document.getElementById('voice-select'),
    btnExportWav: document.getElementById('btn-export-wav'),
    btnExportMp3: document.getElementById('btn-export-mp3'),
  };

  // --------------------------------------------------------------------------
  // Estado da Aplicação
  // --------------------------------------------------------------------------
  const audio = new Audio();
  audio.preload = 'auto';

  const state = {
    health: {
      status: 'unknown',
      model_ready: true,
      ffmpeg_available: false,
      active_watch_path: null,
    },
    voices: [],
    selectedVoice: loadStoredString(STORAGE_KEYS.voice, ''),
    speed: loadStoredSpeed(),
    fontSize: loadStoredFontSize(),
    autoScroll: loadStoredBoolean(STORAGE_KEYS.autoScroll, true),

    document: null,
    currentBlockIndex: -1,
    playableIndices: [],

    playerMode: 'ready', // 'ready' | 'synthesizing' | 'playing' | 'paused'
    playbackSessionId: 0,
    activeAudioUrl: null,
    activeAudioCacheKey: null,
    currentAudioBaseSpeed: 1.0,
    hasLoadedAudioForCurrent: false,

    // Cache de áudio: key "blockId|voice|speed|textHash" -> blobUrl
    audioCache: new Map(),
    // Requisições TTS em andamento: key -> { controller, promise }
    inFlightTts: new Map(),

    isExporting: false,
    dragDepth: 0,

    ws: null,
    wsBackoff: WS_BACKOFF_INITIAL,
    wsReconnectTimer: null,
    wsClosedIntentionally: false,

    // Preserva estado aberto/fechado dos blocos de código em atualizações ao vivo
    openCodeBlockIds: new Set(),

    // Seleção de texto pendente para "Ler a partir daqui"
    pendingSelection: null,
    // Posição salva para exibição na faixa de retomada
    savedResumeTarget: null,
  };

  // --------------------------------------------------------------------------
  // Utilitários
  // --------------------------------------------------------------------------
  function loadStoredString(key, fallback) {
    try {
      const value = localStorage.getItem(key);
      return value !== null ? value : fallback;
    } catch {
      return fallback;
    }
  }

  function saveStored(key, value) {
    try {
      localStorage.setItem(key, String(value));
    } catch {
      // Ignora erro caso armazenamento esteja indisponível
    }
  }

  function loadStoredBoolean(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      if (raw === null) return fallback;
      return raw === 'true';
    } catch {
      return fallback;
    }
  }

  function loadStoredFontSize() {
    const raw = Number.parseInt(loadStoredString(STORAGE_KEYS.fontSize, String(FONT_DEFAULT)), 10);
    if (Number.isNaN(raw)) return FONT_DEFAULT;
    return clamp(raw, FONT_MIN, FONT_MAX);
  }

  function loadStoredSpeed() {
    const raw = Number.parseFloat(loadStoredString(STORAGE_KEYS.speed, String(SPEED_DEFAULT)));
    if (Number.isNaN(raw)) return SPEED_DEFAULT;
    let nearest = SPEED_DEFAULT;
    let bestDiff = Infinity;
    for (const step of SPEED_STEPS) {
      const diff = Math.abs(step - raw);
      if (diff < bestDiff) {
        bestDiff = diff;
        nearest = step;
      }
    }
    return nearest;
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  /** Hash rápido determinístico (FNV-1a 32-bit em hex) para chaves de cache */
  function hashText(text) {
    let hash = 0x811c9dc5;
    for (let i = 0; i < text.length; i += 1) {
      hash ^= text.charCodeAt(i);
      hash = Math.imul(hash, 0x01000193);
    }
    return (hash >>> 0).toString(16);
  }

  function buildCacheKey(block, voice, speed, customText = null) {
    const baseText = (block.spoken_text || '').trim();
    const trimmedCustom = customText ? customText.trim() : '';
    const speedKey = Number(speed).toFixed(2);
    if (trimmedCustom && trimmedCustom !== baseText) {
      return `${block.id}|${voice}|${speedKey}|slice|${hashText(trimmedCustom)}`;
    }
    return `${block.id}|${voice}|${speedKey}|${hashText(baseText)}`;
  }

  function parseCacheKey(key) {
    const parts = key.split('|');
    if (parts.length < 4) return null;
    if (parts[3] === 'slice' && parts.length >= 5) {
      return {
        blockId: parts[0],
        voice: parts[1],
        speed: parts[2],
        isSlice: true,
        textHash: parts.slice(4).join('|'),
      };
    }
    return {
      blockId: parts[0],
      voice: parts[1],
      speed: parts[2],
      isSlice: false,
      textHash: parts.slice(3).join('|'),
    };
  }

  function normalizeForSearch(text) {
    return (text || '')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase();
  }

  /**
   * Mapeia uma string normalizada (sem acentos, minúscula, espaços colapsados)
   * de volta para os índices originais em `original`.
   */
  function findNormalizedSpan(original, query) {
    const src = original || '';
    const normQuery = normalizeForSearch(query).replace(/\s+/g, ' ').trim();
    if (!normQuery) return null;

    let normChars = '';
    const indexMap = [];
    let prevWasSpace = false;

    for (let i = 0; i < src.length; i += 1) {
      const ch = src[i];
      if (/\s/.test(ch)) {
        if (!prevWasSpace && normChars.length > 0) {
          normChars += ' ';
          indexMap.push(i);
          prevWasSpace = true;
        }
        continue;
      }
      prevWasSpace = false;
      const base = ch.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
      for (let j = 0; j < base.length; j += 1) {
        normChars += base[j];
        indexMap.push(i);
      }
    }

    const pos = normChars.indexOf(normQuery);
    if (pos < 0) return null;

    const startIdx = indexMap[pos];
    const endMapIdx = Math.min(indexMap.length - 1, pos + normQuery.length - 1);
    const endIdx = indexMap[endMapIdx] + 1;
    return { start: startIdx, end: endIdx };
  }

  function sliceSpokenTextFromSelection(spokenText, selectedText, tailText) {
    const spoken = (spokenText || '').trim();
    const selected = (selectedText || '').replace(/\s+/g, ' ').trim();
    const tail = (tailText || '').replace(/\s+/g, ' ').trim();

    if (!spoken) return tail || '';
    if (!selected) return spoken;

    const candidates = [
      selected.slice(0, 36),
      selected.slice(0, 24),
      selected.replace(/[.,;:!?()[\]{}"'“”]/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 28),
      selected.split(/\s+/).slice(0, 4).join(' '),
    ].filter((c) => c && c.length >= 2);

    for (const candidate of candidates) {
      const span = findNormalizedSpan(spoken, candidate);
      if (span) {
        let start = span.start;
        // Recua para o início da palavra caso o usuário tenha começado no meio dela
        while (start > 0 && !/[\s(\["'“]/.test(spoken[start - 1])) {
          start -= 1;
        }
        const sliced = spoken.slice(start).trim();
        if (sliced.length >= 2) return sliced;
      }
    }

    // Fallback seguro (ex.: diferença de rótulo em linha de tabela)
    if (tail.length >= 4 && tail.length < spoken.length) {
      return tail;
    }
    return spoken;
  }

  function getSentenceSliceAtIndex(spokenText, matchStart) {
    const spoken = (spokenText || '').trim();
    if (!spoken || matchStart <= 0) return spoken;

    // Volta até o início da frase mais próxima para manter contexto natural
    let sentenceStart = 0;
    for (let i = Math.min(matchStart, spoken.length - 1); i >= 0; i -= 1) {
      if (/[.!?]/.test(spoken[i]) && i + 1 < matchStart) {
        sentenceStart = i + 1;
        break;
      }
    }
    const candidate = spoken.slice(sentenceStart).trim();
    return candidate.length >= 2 ? candidate : spoken;
  }

  function getDocumentStorageKey(doc) {
    if (!doc) return null;
    const identity = doc.file_path || doc.title || '';
    if (!identity) return null;
    return `${STORAGE_KEYS.positionPrefix}${hashText(identity)}`;
  }

  function saveDocumentPosition(doc, blockIndex) {
    if (!doc || doc.source_type === 'guide') return;
    const key = getDocumentStorageKey(doc);
    if (!key || blockIndex < 0) return;
    const { current, total } = getPlayablePosition(blockIndex);
    if (total === 0 || current <= 1) {
      try {
        localStorage.removeItem(key);
      } catch {
        // ignora
      }
      return;
    }
    try {
      localStorage.setItem(
        key,
        JSON.stringify({
          playablePos: current,
          blockIndex,
          updatedAt: Date.now(),
        })
      );
    } catch {
      // ignora
    }
  }

  function loadDocumentPosition(doc) {
    const key = getDocumentStorageKey(doc);
    if (!key) return null;
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed.blockIndex !== 'number') return null;
      return parsed;
    } catch {
      return null;
    }
  }

  function hideResumeBar() {
    state.savedResumeTarget = null;
    dom.resumeBar.classList.add('hidden');
  }

  function maybeShowResumeBar(doc) {
    if (!doc || doc.source_type === 'guide') {
      hideResumeBar();
      return;
    }
    const saved = loadDocumentPosition(doc);
    if (!saved || state.playableIndices.length <= 1) {
      hideResumeBar();
      return;
    }
    const total = state.playableIndices.length;
    const pos = saved.playablePos || 1;
    if (pos <= 1 || pos > total) {
      hideResumeBar();
      return;
    }
    const targetBlockIndex = state.playableIndices[pos - 1];
    if (targetBlockIndex === undefined) {
      hideResumeBar();
      return;
    }
    state.savedResumeTarget = { blockIndex: targetBlockIndex, pos, total };
    dom.resumeBarText.textContent = `Última posição salva: Parágrafo ${pos} de ${total}`;
    dom.resumeBar.classList.remove('hidden');
  }

  function isPlayableBlock(block) {
    return Boolean(
      block &&
      !block.is_code &&
      typeof block.spoken_text === 'string' &&
      block.spoken_text.trim().length > 0
    );
  }

  function extractBasename(filePath) {
    if (!filePath || typeof filePath !== 'string') return '';
    const segments = filePath.split(/[\\/]/);
    return segments[segments.length - 1] || filePath;
  }

  function sanitizeFilename(title) {
    const base = (title || 'leitor-virtual')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/[^a-zA-Z0-9_-]+/g, '-')
      .replace(/^-+|-+$/g, '')
      .slice(0, 60);
    return base || 'leitor-virtual';
  }

  function isSupportedFile(file) {
    if (!file || !file.name) return false;
    return /\.(md|markdown|txt|docx|pdf)$/i.test(file.name.trim());
  }

  function extractFilenameFromDisposition(header, fallbackName) {
    if (!header) return fallbackName;
    const utf8Match = header.match(/filename\*=UTF-8''([^;\n]+)/i);
    if (utf8Match && utf8Match[1]) {
      try {
        return decodeURIComponent(utf8Match[1].trim());
      } catch {
        // segue para fallback
      }
    }
    const plainMatch = header.match(/filename="?([^";\n]+)"?/i);
    if (plainMatch && plainMatch[1]) {
      return plainMatch[1].trim();
    }
    return fallbackName;
  }

  async function readErrorMessage(response, fallback) {
    try {
      const contentType = response.headers.get('content-type') || '';
      if (contentType.includes('application/json')) {
        const data = await response.json();
        if (typeof data.detail === 'string' && data.detail.trim()) return data.detail;
        if (typeof data.message === 'string' && data.message.trim()) return data.message;
        if (typeof data.error === 'string' && data.error.trim()) return data.error;
      } else {
        const text = (await response.text()).trim();
        if (text && text.length < 240) return text;
      }
    } catch {
      // ignora erro de parse
    }
    return fallback;
  }

  function showToast(message, type = 'info', durationMs = 3800) {
    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
    toast.textContent = message;

    dom.toastContainer.appendChild(toast);

    window.setTimeout(() => {
      toast.classList.add('toast-out');
      window.setTimeout(() => {
        toast.remove();
      }, 220);
    }, durationMs);
  }

  function isEditableTarget(target) {
    if (!(target instanceof Element)) return false;
    const tag = target.tagName;
    return (
      tag === 'INPUT' ||
      tag === 'TEXTAREA' ||
      tag === 'SELECT' ||
      target.isContentEditable
    );
  }

  // --------------------------------------------------------------------------
  // Gerenciamento de Preferências Visuais
  // --------------------------------------------------------------------------
  function applyFontSize(size) {
    state.fontSize = clamp(size, FONT_MIN, FONT_MAX);
    document.documentElement.style.setProperty('--reader-font-size', `${state.fontSize}px`);
    dom.fontSizeLabel.textContent = `${state.fontSize}px`;
    dom.btnFontDec.disabled = state.fontSize <= FONT_MIN;
    dom.btnFontInc.disabled = state.fontSize >= FONT_MAX;
    saveStored(STORAGE_KEYS.fontSize, state.fontSize);
  }

  function applyAutoScrollUI() {
    dom.btnAutoscroll.classList.toggle('active', state.autoScroll);
    dom.btnAutoscroll.setAttribute('aria-pressed', String(state.autoScroll));
  }

  function syncSpeedSelect() {
    const target = String(state.speed);
    for (const option of dom.speedSelect.options) {
      if (Math.abs(Number.parseFloat(option.value) - state.speed) < 0.001) {
        dom.speedSelect.value = option.value;
        return;
      }
    }
    dom.speedSelect.value = target;
  }

  // --------------------------------------------------------------------------
  // Gerenciamento de Painéis Colapsáveis
  // --------------------------------------------------------------------------
  function setPanelOpen(panel, toggleBtn, isOpen) {
    panel.classList.toggle('hidden', !isOpen);
    if (toggleBtn) {
      toggleBtn.setAttribute('aria-expanded', String(isOpen));
    }
  }

  function closeAllDrawers() {
    setPanelOpen(dom.watchPathPanel, dom.btnWatchPathToggle, false);
    setPanelOpen(dom.pastePanel, dom.btnPasteToggle, false);
  }

  // --------------------------------------------------------------------------
  // Status de Saúde do Backend & Vozes
  // --------------------------------------------------------------------------
  async function fetchHealth({ notifyIfReady = false } = {}) {
    try {
      const response = await fetch('/api/health');
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      const wasMissing = state.health.model_ready === false;
      state.health = {
        status: data.status || 'ok',
        model_ready: Boolean(data.model_ready),
        ffmpeg_available: Boolean(data.ffmpeg_available),
        active_watch_path: data.active_watch_path || null,
      };
      updateHealthUI();
      if (notifyIfReady && state.health.model_ready) {
        showToast(
          wasMissing
            ? 'Modelo de voz detectado e pronto para uso!'
            : 'Serviço local funcionando normalmente.',
          'success'
        );
      } else if (notifyIfReady && !state.health.model_ready) {
        showToast('Modelo ainda não encontrado. Execute scripts/download_models.py.', 'warning');
      }
    } catch {
      showToast('Não foi possível conectar ao servidor local.', 'error');
    }
  }

  function updateHealthUI() {
    const modelReady = state.health.model_ready !== false;
    dom.modelBanner.classList.toggle('hidden', modelReady);

    const hasPlayable = state.playableIndices.length > 0;
    const ffmpegOk = Boolean(state.health.ffmpeg_available);
    dom.btnExportMp3.disabled = !hasPlayable || !ffmpegOk || state.isExporting;
    if (!ffmpegOk) {
      dom.btnExportMp3.title = 'MP3 indisponível: FFmpeg não encontrado no sistema';
    } else {
      dom.btnExportMp3.title = 'Exportar documento completo como MP3';
    }

    updateLiveBadge();
  }

  function updateLiveBadge() {
    const watchPath =
      state.health.active_watch_path ||
      (state.document && state.document.source_type === 'watch'
        ? state.document.file_path
        : null);

    if (watchPath) {
      const filename = extractBasename(watchPath);
      dom.liveBadgeText.textContent = `Monitorando ao vivo: ${filename}`;
      dom.liveBadge.title = watchPath;
      dom.liveBadge.classList.remove('hidden');
    } else {
      dom.liveBadge.classList.add('hidden');
    }
  }

  async function fetchVoices() {
    try {
      const response = await fetch('/api/voices');
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      const voices = Array.isArray(data.voices) ? data.voices : [];
      state.voices = voices;

      dom.voiceSelect.innerHTML = '';

      if (voices.length === 0) {
        const option = document.createElement('option');
        option.value = data.default_voice || '';
        option.textContent = data.default_voice || 'Voz padrão';
        dom.voiceSelect.appendChild(option);
        state.selectedVoice = option.value;
        return;
      }

      for (const voice of voices) {
        const option = document.createElement('option');
        option.value = voice.id;
        option.textContent = voice.lang ? `${voice.name} (${voice.lang})` : voice.name;
        dom.voiceSelect.appendChild(option);
      }

      const savedStillExists = voices.some((v) => v.id === state.selectedVoice);
      if (savedStillExists) {
        dom.voiceSelect.value = state.selectedVoice;
      } else {
        const defaultId =
          voices.some((v) => v.id === data.default_voice)
            ? data.default_voice
            : voices[0].id;
        state.selectedVoice = defaultId;
        dom.voiceSelect.value = defaultId;
        saveStored(STORAGE_KEYS.voice, defaultId);
      }
    } catch {
      dom.voiceSelect.innerHTML = '';
      const option = document.createElement('option');
      option.value = '';
      option.textContent = 'Voz indisponível';
      dom.voiceSelect.appendChild(option);
    }
  }

  // --------------------------------------------------------------------------
  // Gerenciamento de Cache de Áudio e Requisições TTS
  // --------------------------------------------------------------------------
  function revokeUrlSafely(url) {
    if (!url) return;
    try {
      URL.revokeObjectURL(url);
    } catch {
      // ignora URL já revogada
    }
  }

  function abortAllInFlight() {
    for (const entry of state.inFlightTts.values()) {
      try {
        entry.controller.abort();
      } catch {
        // ignora
      }
    }
    state.inFlightTts.clear();
  }

  function clearAudioCache({ keepActiveUrl = false } = {}) {
    abortAllInFlight();
    for (const [key, url] of state.audioCache.entries()) {
      state.audioCache.delete(key);
      if (keepActiveUrl && url === state.activeAudioUrl) {
        continue;
      }
      revokeUrlSafely(url);
    }
    if (keepActiveUrl && state.activeAudioCacheKey) {
      state.activeAudioCacheKey = null;
    }
  }

  function releaseActiveAudioUrl() {
    if (!state.activeAudioUrl) return;
    const stillCached = state.activeAudioCacheKey &&
      state.audioCache.get(state.activeAudioCacheKey) === state.activeAudioUrl;
    if (!stillCached) {
      revokeUrlSafely(state.activeAudioUrl);
    }
    state.activeAudioUrl = null;
    state.activeAudioCacheKey = null;
  }

  function invalidateChangedBlocks(newBlocks) {
    const newHashById = new Map();
    for (const block of newBlocks) {
      if (isPlayableBlock(block)) {
        newHashById.set(String(block.id), hashText(block.spoken_text.trim()));
      }
    }

    // Revoga entradas do cache cujos blocos foram removidos ou tiveram o texto alterado
    for (const [key, url] of Array.from(state.audioCache.entries())) {
      const parsed = parseCacheKey(key);
      if (!parsed) continue;
      const expectedHash = newHashById.get(parsed.blockId);
      if (!expectedHash || parsed.isSlice || expectedHash !== parsed.textHash) {
        state.audioCache.delete(key);
        if (url !== state.activeAudioUrl) {
          revokeUrlSafely(url);
        }
      }
    }

    // Cancela requisições em andamento para blocos obsoletos
    for (const [key, entry] of Array.from(state.inFlightTts.entries())) {
      const parsed = parseCacheKey(key);
      if (!parsed) continue;
      const expectedHash = newHashById.get(parsed.blockId);
      if (!expectedHash || parsed.isSlice || expectedHash !== parsed.textHash) {
        try {
          entry.controller.abort();
        } catch {
          // ignora
        }
        state.inFlightTts.delete(key);
      }
    }
  }

  function requestBlockAudio(block, voice, speed, customText = null) {
    const baseText = (block.spoken_text || '').trim();
    const text = customText && customText.trim() ? customText.trim() : baseText;
    if (!text) {
      return Promise.reject(new Error('Bloco sem texto falável.'));
    }

    const key = buildCacheKey(block, voice, speed, text !== baseText ? text : null);
    if (state.audioCache.has(key)) {
      return Promise.resolve({
        url: state.audioCache.get(key),
        key,
        speed,
      });
    }

    if (state.inFlightTts.has(key)) {
      return state.inFlightTts.get(key).promise;
    }

    const controller = new AbortController();
    const promise = (async () => {
      try {
        const response = await fetch('/api/tts', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            text,
            voice,
            speed,
          }),
          signal: controller.signal,
        });

        if (!response.ok) {
          const message = await readErrorMessage(
            response,
            `Erro ao sintetizar áudio (HTTP ${response.status}).`
          );
          const error = new Error(message);
          error.status = response.status;
          throw error;
        }

        const blob = await response.blob();
        if (controller.signal.aborted) {
          const abortErr = new DOMException('Requisição cancelada', 'AbortError');
          throw abortErr;
        }

        const blobUrl = URL.createObjectURL(blob);
        state.audioCache.set(key, blobUrl);
        return { url: blobUrl, key, speed };
      } finally {
        state.inFlightTts.delete(key);
      }
    })();

    state.inFlightTts.set(key, { controller, promise });
    return promise;
  }

  function prefetchUpcoming(fromIndex) {
    if (!state.document || !state.document.blocks || state.health.model_ready === false) {
      return;
    }
    const voice = state.selectedVoice;
    const speed = state.speed;
    if (!voice) return;

    const blocks = state.document.blocks;
    const nextPlayable = [];

    for (let i = fromIndex + 1; i < blocks.length && nextPlayable.length < 2; i += 1) {
      if (isPlayableBlock(blocks[i])) {
        nextPlayable.push(blocks[i]);
      }
    }

    for (const block of nextPlayable) {
      const key = buildCacheKey(block, voice, speed);
      if (state.audioCache.has(key) || state.inFlightTts.has(key)) continue;
      requestBlockAudio(block, voice, speed).catch(() => {
        // Silencioso no prefetch em segundo plano
      });
    }
  }

  // --------------------------------------------------------------------------
  // Renderização do Documento
  // --------------------------------------------------------------------------
  function recomputePlayableIndices() {
    state.playableIndices = [];
    if (!state.document || !Array.isArray(state.document.blocks)) return;
    state.document.blocks.forEach((block, index) => {
      if (isPlayableBlock(block)) {
        state.playableIndices.push(index);
      }
    });
  }

  function getSourceLabel(sourceType) {
    switch (sourceType) {
      case 'watch':
        return 'Ao vivo';
      case 'upload':
        return 'Arquivo';
      case 'paste':
        return 'Colado';
      case 'guide':
        return 'Guia inicial';
      default:
        return 'Documento';
    }
  }

  function formatStats(stats) {
    const totalBlocks = stats?.total_blocks ?? state.document?.blocks?.length ?? 0;
    const totalWords = stats?.total_words ?? 0;
    const minutes = Number(stats?.estimated_minutes ?? 0);
    const minLabel =
      minutes > 0 && minutes < 1
        ? '< 1 min'
        : `~${minutes % 1 === 0 ? minutes.toFixed(0) : minutes.toFixed(1)} min`;

    const blockWord = totalBlocks === 1 ? 'bloco' : 'blocos';
    const wordWord = totalWords === 1 ? 'palavra' : 'palavras';
    return `${totalBlocks} ${blockWord} • ${totalWords} ${wordWord} • ${minLabel}`;
  }

  function renderDocument(doc, { preserveOpenCode = false } = {}) {
    if (!doc) {
      dom.emptyState.classList.remove('hidden');
      dom.documentView.classList.add('hidden');
      dom.blocksContainer.innerHTML = '';
      return;
    }

    dom.emptyState.classList.add('hidden');
    dom.documentView.classList.remove('hidden');

    dom.docTitle.textContent = doc.title || 'Documento sem título';
    dom.docStats.textContent = formatStats(doc.stats);

    const sourceType = doc.source_type || 'paste';
    dom.docSourceBadge.textContent = getSourceLabel(sourceType);
    dom.docSourceBadge.className = `source-badge is-${sourceType}`;
    dom.guideWelcomeBanner.classList.toggle('hidden', sourceType !== 'guide');

    if (doc.file_path) {
      dom.docFilepath.textContent = doc.file_path;
      dom.docFilepath.title = doc.file_path;
      dom.docFilepath.classList.remove('hidden');
    } else {
      dom.docFilepath.textContent = '';
      dom.docFilepath.classList.add('hidden');
    }

    if (!preserveOpenCode) {
      state.openCodeBlockIds.clear();
    }

    const fragment = document.createDocumentFragment();
    const blocks = Array.isArray(doc.blocks) ? doc.blocks : [];

    for (let i = 0; i < blocks.length; i += 1) {
      const block = blocks[i];
      if (block.is_code || block.type === 'code') {
        fragment.appendChild(createCodeBlockElement(block, i));
      } else if (block.type === 'table_row' && block.table_id != null) {
        const tableId = block.table_id;
        const groupItems = [{ block, index: i }];
        while (
          i + 1 < blocks.length &&
          blocks[i + 1].type === 'table_row' &&
          blocks[i + 1].table_id === tableId
        ) {
          i += 1;
          groupItems.push({ block: blocks[i], index: i });
        }
        fragment.appendChild(createTableGroupElement(groupItems));
      } else {
        fragment.appendChild(createReadingBlockElement(block, i));
      }
    }

    dom.blocksContainer.innerHTML = '';
    dom.blocksContainer.appendChild(fragment);

    renderJumpHeadings();
    if (!dom.jumpPanel.classList.contains('hidden') && dom.jumpSearchInput.value.trim()) {
      renderJumpSearchResults(dom.jumpSearchInput.value);
    }

    dom.jumpParagraphInput.max = String(Math.max(1, state.playableIndices.length));

    updateActiveBlockHighlight({ scroll: false });
    updatePlayerUI();
    updateHealthUI();
  }

  function attachBlockPlaybackHandlers(el, block, index) {
    el.setAttribute('tabindex', '0');
    el.setAttribute('role', 'button');
    el.setAttribute(
      'aria-label',
      `Ler a partir deste bloco: ${(block.spoken_text || '').slice(0, 80)}`
    );

    el.addEventListener('click', (event) => {
      // Permite clicar em links dentro do texto sem interromper navegação se intencional
      if (event.target instanceof Element && event.target.closest('a')) {
        return;
      }
      // Não reinicia leitura se o usuário acabou de selecionar um trecho com o mouse
      const selText = window.getSelection()?.toString().trim() || '';
      if (selText.length > 0) {
        return;
      }
      hideSelectionPopover();
      startPlaybackAtIndex(index);
    });

    el.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        startPlaybackAtIndex(index);
      }
    });
  }

  function createTableGroupElement(groupItems) {
    const wrapper = document.createElement('div');
    wrapper.className = 'table-group-wrapper';

    const table = document.createElement('table');
    table.className = 'reader-table';

    const first = groupItems[0].block;
    const headersHtml = Array.isArray(first.table_headers_html)
      ? first.table_headers_html
      : null;
    const isHeaderOnly =
      groupItems.length === 1 &&
      Array.isArray(first.table_cells_html) &&
      first.table_cells_html.length === 0;

    if (headersHtml && headersHtml.length > 0) {
      const thead = document.createElement('thead');
      const tr = document.createElement('tr');
      headersHtml.forEach((cellHtml) => {
        const th = document.createElement('th');
        th.innerHTML = cellHtml || '';
        tr.appendChild(th);
      });
      if (isHeaderOnly) {
        tr.className = 'reader-block block-table_row';
        tr.dataset.index = String(groupItems[0].index);
        tr.dataset.blockId = String(first.id);
        const playable = isPlayableBlock(first);
        tr.dataset.playable = playable ? 'true' : 'false';
        if (playable) {
          attachBlockPlaybackHandlers(tr, first, groupItems[0].index);
        }
      }
      thead.appendChild(tr);
      table.appendChild(thead);
    }

    if (!isHeaderOnly) {
      const tbody = document.createElement('tbody');
      groupItems.forEach(({ block, index }) => {
        const tr = document.createElement('tr');
        tr.className = 'reader-block block-table_row';
        tr.dataset.index = String(index);
        tr.dataset.blockId = String(block.id);

        const playable = isPlayableBlock(block);
        tr.dataset.playable = playable ? 'true' : 'false';

        const cells = Array.isArray(block.table_cells_html) ? block.table_cells_html : [];
        cells.forEach((cellHtml) => {
          const td = document.createElement('td');
          td.innerHTML = cellHtml || '';
          tr.appendChild(td);
        });

        if (playable) {
          attachBlockPlaybackHandlers(tr, block, index);
        } else {
          tr.classList.add('block-non-playable-note');
        }
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
    }

    wrapper.appendChild(table);
    return wrapper;
  }

  function createReadingBlockElement(block, index) {
    const wrapper = document.createElement('div');
    const typeClass = block.type ? `block-${block.type}` : 'block-paragraph';
    const classes = ['reader-block', typeClass];

    if (block.type === 'heading' && block.level >= 1 && block.level <= 6) {
      classes.push(`block-h${block.level}`);
    }

    wrapper.className = classes.join(' ');
    wrapper.dataset.index = String(index);
    wrapper.dataset.blockId = String(block.id);

    const playable = isPlayableBlock(block);
    wrapper.dataset.playable = playable ? 'true' : 'false';

    const body = document.createElement('div');
    body.className = 'block-body';
    // display_html já é sanitizado pelo backend conforme contrato da API
    if (block.display_html) {
      body.innerHTML = block.display_html;
    } else {
      body.textContent = block.raw_markdown || block.spoken_text || '';
    }
    wrapper.appendChild(body);

    if (playable) {
      attachBlockPlaybackHandlers(wrapper, block, index);
    } else {
      wrapper.classList.add('block-non-playable-note');
    }

    return wrapper;
  }

  function createCodeBlockElement(block, index) {
    const wrapper = document.createElement('div');
    wrapper.className = 'reader-block block-code';
    wrapper.dataset.index = String(index);
    wrapper.dataset.blockId = String(block.id);
    wrapper.dataset.playable = 'false';

    const details = document.createElement('details');
    details.className = 'code-details';
    if (state.openCodeBlockIds.has(String(block.id))) {
      details.open = true;
    }

    const summary = document.createElement('summary');
    summary.className = 'code-summary';

    const left = document.createElement('span');
    left.className = 'code-summary-left';

    const chevron = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    chevron.setAttribute('viewBox', '0 0 24 24');
    chevron.setAttribute('fill', 'none');
    chevron.setAttribute('stroke', 'currentColor');
    chevron.setAttribute('stroke-width', '2');
    chevron.setAttribute('stroke-linecap', 'round');
    chevron.setAttribute('stroke-linejoin', 'round');
    chevron.classList.add('code-chevron');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
    path.setAttribute('points', '9 18 15 12 9 6');
    chevron.appendChild(path);
    left.appendChild(chevron);

    if (block.code_language) {
      const langBadge = document.createElement('span');
      langBadge.className = 'code-lang';
      langBadge.textContent = block.code_language;
      left.appendChild(langBadge);
    }

    const badge = document.createElement('span');
    badge.className = 'code-badge';
    badge.textContent = 'Bloco de código · pulado na leitura';
    left.appendChild(badge);

    const hint = document.createElement('span');
    hint.className = 'code-toggle-hint';
    hint.textContent = details.open ? 'Ocultar' : 'Mostrar';

    summary.appendChild(left);
    summary.appendChild(hint);

    const content = document.createElement('div');
    content.className = 'code-content';
    if (block.display_html) {
      content.innerHTML = block.display_html;
    } else {
      const pre = document.createElement('pre');
      const code = document.createElement('code');
      code.textContent = block.raw_markdown || '';
      pre.appendChild(code);
      content.appendChild(pre);
    }

    details.addEventListener('toggle', () => {
      hint.textContent = details.open ? 'Ocultar' : 'Mostrar';
      if (details.open) {
        state.openCodeBlockIds.add(String(block.id));
      } else {
        state.openCodeBlockIds.delete(String(block.id));
      }
    });

    details.appendChild(summary);
    details.appendChild(content);
    wrapper.appendChild(details);
    return wrapper;
  }

  function updateActiveBlockHighlight({ scroll = false } = {}) {
    const prevActive = dom.blocksContainer.querySelectorAll('.reader-block.active');
    prevActive.forEach((el) => el.classList.remove('active'));

    if (state.currentBlockIndex < 0) return;

    const currentEl = dom.blocksContainer.querySelector(
      `.reader-block[data-index="${state.currentBlockIndex}"]`
    );
    if (!currentEl) return;

    currentEl.classList.add('active');

    if (scroll && state.autoScroll) {
      currentEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }

  // --------------------------------------------------------------------------
  // Seleção de Trecho ("Ler a partir daqui") e Painel "Ir para trecho"
  // --------------------------------------------------------------------------
  function hideSelectionPopover() {
    state.pendingSelection = null;
    dom.selectionPopover.classList.add('hidden');
  }

  function computeSelectionPlaybackTarget() {
    if (!state.document || !Array.isArray(state.document.blocks)) return null;
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;

    const selectedText = selection.toString().trim();
    if (selectedText.length < 2) return null;

    const range = selection.getRangeAt(0);
    const startEl =
      range.startContainer.nodeType === Node.TEXT_NODE
        ? range.startContainer.parentElement
        : range.startContainer;
    if (!(startEl instanceof Element)) return null;
    if (!dom.blocksContainer.contains(startEl)) return null;

    const blockEl = startEl.closest('.reader-block[data-playable="true"]');
    if (!blockEl) return null;

    const blockIndex = Number.parseInt(blockEl.dataset.index || '-1', 10);
    if (Number.isNaN(blockIndex) || blockIndex < 0) return null;
    const block = state.document.blocks[blockIndex];
    if (!isPlayableBlock(block)) return null;

    let tailText = '';
    try {
      const tailRange = document.createRange();
      tailRange.setStart(range.startContainer, range.startOffset);
      tailRange.setEndAfter(blockEl.lastChild || blockEl);
      tailText = tailRange.toString().trim();
    } catch {
      tailText = selectedText;
    }

    const spokenSlice = sliceSpokenTextFromSelection(block.spoken_text, selectedText, tailText);
    const rects = range.getClientRects();
    const rect = (rects && rects.length > 0 ? rects[0] : range.getBoundingClientRect());
    if (!rect || (rect.width === 0 && rect.height === 0)) return null;

    return { blockIndex, spokenSlice, rect };
  }

  function updateSelectionPopover() {
    const target = computeSelectionPlaybackTarget();
    if (!target) {
      hideSelectionPopover();
      return;
    }

    state.pendingSelection = {
      blockIndex: target.blockIndex,
      spokenSlice: target.spokenSlice,
    };

    const margin = 96;
    const centerX = clamp(
      target.rect.left + target.rect.width / 2,
      margin,
      Math.max(margin, window.innerWidth - margin)
    );
    const placeBelow = target.rect.top < 120;
    const posY = placeBelow ? target.rect.bottom : target.rect.top;

    dom.selectionPopover.style.left = `${centerX}px`;
    dom.selectionPopover.style.top = `${posY}px`;
    dom.selectionPopover.classList.toggle('below', placeBelow);
    dom.selectionPopover.classList.remove('hidden');
  }

  function toggleJumpPanel(forceOpen = null) {
    if (!state.document) return;
    const isHidden = dom.jumpPanel.classList.contains('hidden');
    const shouldOpen = forceOpen !== null ? forceOpen : isHidden;
    dom.jumpPanel.classList.toggle('hidden', !shouldOpen);
    dom.btnJumpToggle.setAttribute('aria-expanded', String(shouldOpen));
    dom.btnJumpToggle.classList.toggle('active', shouldOpen);
    if (shouldOpen) {
      dom.jumpSearchInput.focus();
      dom.jumpSearchInput.select();
    }
  }

  function renderJumpHeadings() {
    dom.jumpHeadingsList.innerHTML = '';
    if (!state.document || !Array.isArray(state.document.blocks)) {
      dom.jumpHeadingsWrap.classList.add('hidden');
      return;
    }

    const headings = [];
    state.document.blocks.forEach((block, index) => {
      if (
        block.type === 'heading' &&
        (block.level === 1 || block.level === 2 || block.level === 3) &&
        isPlayableBlock(block)
      ) {
        headings.push({ block, index });
      }
    });

    if (headings.length === 0) {
      dom.jumpHeadingsWrap.classList.add('hidden');
      return;
    }

    headings.forEach(({ block, index }) => {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = `jump-heading-chip level-${block.level}`;
      chip.textContent = block.spoken_text;
      chip.title = `Ir para: ${block.spoken_text}`;
      chip.addEventListener('click', () => {
        toggleJumpPanel(false);
        startPlaybackAtIndex(index);
      });
      dom.jumpHeadingsList.appendChild(chip);
    });

    dom.jumpHeadingsWrap.classList.remove('hidden');
  }

  function renderJumpSearchResults(rawQuery) {
    const query = (rawQuery || '').trim();
    dom.jumpResults.innerHTML = '';

    if (!query || !state.document || !Array.isArray(state.document.blocks)) {
      dom.jumpResults.classList.add('hidden');
      return;
    }

    const matches = [];
    for (let p = 0; p < state.playableIndices.length && matches.length < 10; p += 1) {
      const blockIndex = state.playableIndices[p];
      const block = state.document.blocks[blockIndex];
      const text = (block.spoken_text || '').trim();
      const span = findNormalizedSpan(text, query);
      if (span) {
        matches.push({
          playablePos: p + 1,
          blockIndex,
          block,
          text,
          span,
        });
      }
    }

    dom.jumpResults.classList.remove('hidden');

    if (matches.length === 0) {
      const empty = document.createElement('p');
      empty.className = 'jump-empty-msg';
      empty.textContent = 'Nenhum trecho encontrado para essa busca.';
      dom.jumpResults.appendChild(empty);
      return;
    }

    matches.forEach(({ playablePos, blockIndex, block, text, span }) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'jump-result-item';
      btn.setAttribute('role', 'option');

      const meta = document.createElement('span');
      meta.className = 'jump-result-meta';
      const typeLabel = block.type === 'table_row'
        ? ` · Tabela (linha ${block.table_row_index || 1})`
        : block.type === 'heading'
          ? ' · Título'
          : '';
      meta.textContent = `Parágrafo ${playablePos}${typeLabel}`;

      const snippetStart = Math.max(0, span.start - 42);
      const snippetEnd = Math.min(text.length, span.end + 68);
      const snippet = document.createElement('span');
      snippet.className = 'jump-result-snippet';
      if (snippetStart > 0) snippet.appendChild(document.createTextNode('…'));
      snippet.appendChild(document.createTextNode(text.slice(snippetStart, span.start)));
      const mark = document.createElement('mark');
      mark.textContent = text.slice(span.start, span.end);
      snippet.appendChild(mark);
      snippet.appendChild(document.createTextNode(text.slice(span.end, snippetEnd)));
      if (snippetEnd < text.length) snippet.appendChild(document.createTextNode('…'));

      btn.appendChild(meta);
      btn.appendChild(snippet);

      btn.addEventListener('click', () => {
        const customSlice = getSentenceSliceAtIndex(text, span.start);
        toggleJumpPanel(false);
        startPlaybackAtIndex(blockIndex, { customText: customSlice });
        showToast(`Pulou para o parágrafo ${playablePos}`, 'info', 1800);
      });

      dom.jumpResults.appendChild(btn);
    });
  }

  // --------------------------------------------------------------------------
  // Carregamento de Documentos
  // --------------------------------------------------------------------------
  function loadNewDocument(doc, { toastMessage = null } = {}) {
    hideSelectionPopover();
    toggleJumpPanel(false);
    dom.jumpSearchInput.value = '';
    dom.jumpResults.classList.add('hidden');
    stopPlayback({ resetIndex: true });
    clearAudioCache({ keepActiveUrl: false });

    state.document = doc;
    if (doc.source_type === 'watch' && doc.file_path) {
      state.health.active_watch_path = doc.file_path;
    }

    recomputePlayableIndices();
    state.currentBlockIndex =
      state.playableIndices.length > 0 ? state.playableIndices[0] : -1;

    renderDocument(doc, { preserveOpenCode: false });
    maybeShowResumeBar(doc);
    updateLiveBadge();

    if (toastMessage) {
      showToast(toastMessage, 'success');
    }
  }

  function applyLiveFileUpdate(payload) {
    const doc = payload.document;
    if (!doc) return;

    if (payload.file_path || doc.file_path) {
      state.health.active_watch_path = payload.file_path || doc.file_path;
    }

    // Se ainda não havia documento aberto, carrega normalmente
    if (!state.document) {
      loadNewDocument(doc, { toastMessage: 'Arquivo atualizado automaticamente' });
      return;
    }

    const previousIndex = state.currentBlockIndex;
    const wasPlayingOrSynth =
      state.playerMode === 'playing' || state.playerMode === 'synthesizing';

    // Invalida apenas os blocos cujo spoken_text mudou ou foi removido
    invalidateChangedBlocks(Array.isArray(doc.blocks) ? doc.blocks : []);

    state.document = doc;
    recomputePlayableIndices();

    const maxIndex = Math.max(0, (doc.blocks?.length || 0) - 1);
    if (doc.blocks && doc.blocks.length > 0) {
      state.currentBlockIndex = clamp(previousIndex >= 0 ? previousIndex : 0, 0, maxIndex);
    } else {
      state.currentBlockIndex = -1;
    }

    renderDocument(doc, { preserveOpenCode: true });
    updateLiveBadge();

    // Não interrompe abruptamente o áudio em reprodução; apenas atualiza prefetch dos próximos blocos
    if (wasPlayingOrSynth && state.currentBlockIndex >= 0) {
      prefetchUpcoming(state.currentBlockIndex);
    }

    showToast('Arquivo atualizado automaticamente', 'success', 3200);
  }

  async function pickWatchFile() {
    dom.btnWatchPick.disabled = true;
    try {
      const response = await fetch('/api/watch/pick', { method: 'POST' });
      if (!response.ok) {
        throw new Error(await readErrorMessage(response, 'Falha ao abrir seletor de arquivos.'));
      }
      const data = await response.json();
      if (data.cancelled) return;
      if (data.document) {
        closeAllDrawers();
        loadNewDocument(data.document, {
          toastMessage: `Monitorando ao vivo: ${extractBasename(data.document.file_path || data.document.title)}`,
        });
      }
    } catch (error) {
      showToast(error.message || 'Erro ao vincular arquivo.', 'error');
    } finally {
      dom.btnWatchPick.disabled = false;
    }
  }

  async function startWatchByPath(filePath) {
    const trimmed = filePath.trim();
    if (!trimmed) {
      showToast('Informe o caminho completo do arquivo (.md, .txt, .docx ou .pdf).', 'warning');
      return;
    }

    dom.btnWatchStart.disabled = true;
    try {
      const response = await fetch('/api/watch/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ file_path: trimmed }),
      });
      if (!response.ok) {
        throw new Error(await readErrorMessage(response, 'Não foi possível monitorar esse arquivo.'));
      }
      const data = await response.json();
      if (data.document) {
        closeAllDrawers();
        loadNewDocument(data.document, {
          toastMessage: `Monitorando ao vivo: ${extractBasename(data.document.file_path || trimmed)}`,
        });
      }
    } catch (error) {
      showToast(error.message || 'Erro ao iniciar monitoramento.', 'error');
    } finally {
      dom.btnWatchStart.disabled = false;
    }
  }

  async function stopWatching() {
    dom.btnWatchStop.disabled = true;
    try {
      const response = await fetch('/api/watch/stop', { method: 'POST' });
      if (!response.ok) {
        throw new Error(await readErrorMessage(response, 'Erro ao parar monitoramento.'));
      }
      state.health.active_watch_path = null;
      if (state.document && state.document.source_type === 'watch') {
        state.document.source_type = 'upload';
        dom.docSourceBadge.textContent = getSourceLabel('upload');
        dom.docSourceBadge.className = 'source-badge is-upload';
      }
      updateLiveBadge();
      showToast('Monitoramento ao vivo encerrado.', 'info');
    } catch (error) {
      showToast(error.message || 'Erro ao parar monitoramento.', 'error');
    } finally {
      dom.btnWatchStop.disabled = false;
    }
  }

  async function uploadMarkdownFile(file) {
    if (!isSupportedFile(file)) {
      showToast(
        'Formato não suportado. Use arquivos .md, .markdown, .txt, .docx ou .pdf.',
        'error'
      );
      return;
    }

    const formData = new FormData();
    formData.append('file', file);

    try {
      const response = await fetch('/api/upload', {
        method: 'POST',
        body: formData,
      });
      if (!response.ok) {
        throw new Error(await readErrorMessage(response, 'Falha ao abrir o documento.'));
      }
      const doc = await response.json();
      closeAllDrawers();
      loadNewDocument(doc, {
        toastMessage: `Arquivo carregado: ${doc.title || file.name}`,
      });
    } catch (error) {
      showToast(error.message || 'Erro ao abrir arquivo.', 'error');
    }
  }

  async function parsePastedMarkdown(markdown, title) {
    const cleanText = markdown.trim();
    if (!cleanText) {
      showToast('Cole algum conteúdo em Markdown antes de carregar.', 'warning');
      return;
    }

    dom.btnPasteLoad.disabled = true;
    try {
      const response = await fetch('/api/parse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          markdown,
          title: title.trim() || 'Texto colado',
        }),
      });
      if (!response.ok) {
        throw new Error(await readErrorMessage(response, 'Não foi possível processar o Markdown.'));
      }
      const doc = await response.json();
      closeAllDrawers();
      loadNewDocument(doc, { toastMessage: 'Texto carregado e pronto para leitura.' });
    } catch (error) {
      showToast(error.message || 'Erro ao processar texto.', 'error');
    } finally {
      dom.btnPasteLoad.disabled = false;
    }
  }

  // --------------------------------------------------------------------------
  // Controle de Reprodução (Player)
  // --------------------------------------------------------------------------
  function findNextPlayableIndex(fromIndex) {
    if (!state.document || !state.document.blocks) return -1;
    for (let i = fromIndex + 1; i < state.document.blocks.length; i += 1) {
      if (isPlayableBlock(state.document.blocks[i])) return i;
    }
    return -1;
  }

  function findPrevPlayableIndex(fromIndex) {
    if (!state.document || !state.document.blocks) return -1;
    for (let i = Math.min(fromIndex - 1, state.document.blocks.length - 1); i >= 0; i -= 1) {
      if (isPlayableBlock(state.document.blocks[i])) return i;
    }
    return -1;
  }

  function getPlayablePosition(blockIndex) {
    const total = state.playableIndices.length;
    if (total === 0) return { current: 0, total: 0 };

    const exact = state.playableIndices.indexOf(blockIndex);
    if (exact >= 0) return { current: exact + 1, total };

    // Caso o cursor esteja sobre um bloco não falável após live-update, usa o mais próximo
    let fallbackPos = 1;
    for (let i = 0; i < total; i += 1) {
      if (state.playableIndices[i] <= blockIndex) {
        fallbackPos = i + 1;
      } else {
        break;
      }
    }
    return { current: fallbackPos, total };
  }

  function setPlayerMode(mode) {
    state.playerMode = mode;

    const labels = {
      ready: 'Pronto',
      synthesizing: 'Sintetizando...',
      playing: 'Lendo',
      paused: 'Pausado',
    };

    dom.playerStatus.textContent = labels[mode] || 'Pronto';
    dom.statusDot.className = `status-dot status-${mode}`;

    const isActivePlay = mode === 'playing' || mode === 'synthesizing';
    dom.iconPlay.classList.toggle('hidden', isActivePlay);
    dom.iconPause.classList.toggle('hidden', !isActivePlay);
    dom.btnPlayPause.setAttribute('aria-label', isActivePlay ? 'Pausar' : 'Reproduzir');
  }

  function updatePlayerUI() {
    const hasDoc = Boolean(state.document);
    const hasPlayable = state.playableIndices.length > 0;

    dom.btnPlayPause.disabled = !hasPlayable;
    dom.btnPrev.disabled = !hasPlayable || findPrevPlayableIndex(state.currentBlockIndex) < 0;
    dom.btnNext.disabled = !hasPlayable || findNextPlayableIndex(state.currentBlockIndex) < 0;
    dom.btnStop.disabled = !hasPlayable || (
      state.playerMode === 'ready' && !state.hasLoadedAudioForCurrent
    );

    dom.btnExportWav.disabled = !hasPlayable || state.isExporting;
    dom.btnExportMp3.disabled = !hasPlayable || !state.health.ffmpeg_available || state.isExporting;

    if (!hasDoc) {
      dom.playerProgress.textContent = 'Nenhum documento';
      dom.progressFill.style.width = '0%';
      dom.progressTrack.setAttribute('aria-valuenow', '0');
      return;
    }

    if (!hasPlayable) {
      dom.playerProgress.textContent = 'Sem texto falável';
      dom.progressFill.style.width = '0%';
      dom.progressTrack.setAttribute('aria-valuenow', '0');
      return;
    }

    const { current, total } = getPlayablePosition(state.currentBlockIndex);
    dom.playerProgress.textContent = `Parágrafo ${current} de ${total}`;

    const pct = total > 0 ? Math.round((current / total) * 100) : 0;
    dom.progressFill.style.width = `${pct}%`;
    dom.progressTrack.setAttribute('aria-valuenow', String(pct));
  }

  async function startPlaybackAtIndex(index, { customText = null } = {}) {
    if (!state.document || !state.document.blocks) return;

    let targetIndex = index;
    if (!isPlayableBlock(state.document.blocks[targetIndex])) {
      targetIndex = findNextPlayableIndex(targetIndex - 1);
      if (targetIndex < 0) {
        showToast('Não há mais parágrafos faláveis neste documento.', 'info');
        return;
      }
    }

    // Incrementa sessão para invalidar chamadas assíncronas antigas
    state.playbackSessionId += 1;
    const sessionId = state.playbackSessionId;

    // Cancela sínteses em andamento se usuário pulou de parágrafo
    abortAllInFlight();

    state.currentBlockIndex = targetIndex;
    saveDocumentPosition(state.document, targetIndex);
    if (state.savedResumeTarget) {
      hideResumeBar();
    }
    updateActiveBlockHighlight({ scroll: true });
    updatePlayerUI();

    audio.pause();
    state.hasLoadedAudioForCurrent = false;
    setPlayerMode('synthesizing');

    const block = state.document.blocks[targetIndex];
    const voice = state.selectedVoice;
    const synthSpeed = state.speed;

    try {
      const result = await requestBlockAudio(block, voice, synthSpeed, customText);
      if (sessionId !== state.playbackSessionId) return;

      releaseActiveAudioUrl();
      state.activeAudioUrl = result.url;
      state.activeAudioCacheKey = result.key;
      state.currentAudioBaseSpeed = result.speed;

      audio.src = result.url;
      audio.currentTime = 0;
      audio.playbackRate = clamp(state.speed / state.currentAudioBaseSpeed, 0.25, 4.0);
      state.hasLoadedAudioForCurrent = true;

      await audio.play();
      if (sessionId !== state.playbackSessionId) return;

      setPlayerMode('playing');
      updatePlayerUI();
      prefetchUpcoming(targetIndex);
    } catch (error) {
      if (sessionId !== state.playbackSessionId) return;
      if (error && error.name === 'AbortError') return;

      setPlayerMode('ready');
      updatePlayerUI();

      if (error && error.status === 503) {
        state.health.model_ready = false;
        updateHealthUI();
        showToast(
          'Modelo de voz ainda não instalado. Execute scripts/download_models.py.',
          'warning',
          6000
        );
      } else {
        showToast(error?.message || 'Erro ao reproduzir áudio.', 'error');
      }
    }
  }

  async function togglePlayPause() {
    if (!state.document || state.playableIndices.length === 0) return;

    if (state.playerMode === 'playing' || state.playerMode === 'synthesizing') {
      // Se estiver sintetizando, cancela para não tocar sozinho depois
      if (state.playerMode === 'synthesizing') {
        state.playbackSessionId += 1;
        abortAllInFlight();
        setPlayerMode(state.hasLoadedAudioForCurrent ? 'paused' : 'ready');
      } else {
        audio.pause();
        setPlayerMode('paused');
      }
      updatePlayerUI();
      return;
    }

    if (state.playerMode === 'paused' && state.hasLoadedAudioForCurrent) {
      const sessionId = ++state.playbackSessionId;
      try {
        audio.playbackRate = clamp(state.speed / state.currentAudioBaseSpeed, 0.25, 4.0);
        await audio.play();
        if (sessionId !== state.playbackSessionId) return;
        setPlayerMode('playing');
        updatePlayerUI();
        prefetchUpcoming(state.currentBlockIndex);
        return;
      } catch {
        // Caso o navegador recuse retomar o buffer, resintetiza
      }
    }

    const startIndex =
      state.currentBlockIndex >= 0
        ? state.currentBlockIndex
        : state.playableIndices[0];
    await startPlaybackAtIndex(startIndex);
  }

  function stopPlayback({ resetIndex = false } = {}) {
    state.playbackSessionId += 1;
    abortAllInFlight();

    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    releaseActiveAudioUrl();
    state.hasLoadedAudioForCurrent = false;

    if (resetIndex) {
      state.currentBlockIndex =
        state.playableIndices.length > 0 ? state.playableIndices[0] : -1;
    }

    setPlayerMode('ready');
    updateActiveBlockHighlight({ scroll: false });
    updatePlayerUI();
  }

  function goPrev() {
    const prevIdx = findPrevPlayableIndex(state.currentBlockIndex);
    if (prevIdx < 0) return;

    if (state.playerMode === 'playing' || state.playerMode === 'synthesizing') {
      startPlaybackAtIndex(prevIdx);
    } else {
      state.currentBlockIndex = prevIdx;
      state.hasLoadedAudioForCurrent = false;
      audio.pause();
      setPlayerMode('ready');
      updateActiveBlockHighlight({ scroll: true });
      updatePlayerUI();
    }
  }

  function goNext() {
    const nextIdx = findNextPlayableIndex(state.currentBlockIndex);
    if (nextIdx < 0) return;

    if (state.playerMode === 'playing' || state.playerMode === 'synthesizing') {
      startPlaybackAtIndex(nextIdx);
    } else {
      state.currentBlockIndex = nextIdx;
      state.hasLoadedAudioForCurrent = false;
      audio.pause();
      setPlayerMode('ready');
      updateActiveBlockHighlight({ scroll: true });
      updatePlayerUI();
    }
  }

  function jumpToProgressRatio(ratio) {
    const total = state.playableIndices.length;
    if (total === 0) return;

    const clampedRatio = clamp(ratio, 0, 1);
    const playablePos = clamp(Math.floor(clampedRatio * total), 0, total - 1);
    const targetBlockIndex = state.playableIndices[playablePos];

    if (state.playerMode === 'playing' || state.playerMode === 'synthesizing') {
      startPlaybackAtIndex(targetBlockIndex);
    } else {
      state.currentBlockIndex = targetBlockIndex;
      state.hasLoadedAudioForCurrent = false;
      audio.pause();
      setPlayerMode('ready');
      updateActiveBlockHighlight({ scroll: true });
      updatePlayerUI();
    }
  }

  function changeSpeed(newSpeed) {
    const validSpeed = clamp(newSpeed, SPEED_STEPS[0], SPEED_STEPS[SPEED_STEPS.length - 1]);
    if (Math.abs(validSpeed - state.speed) < 0.001) return;

    state.speed = validSpeed;
    saveStored(STORAGE_KEYS.speed, validSpeed);
    syncSpeedSelect();

    // Ajusta playbackRate imediatamente para o áudio atual manter fluidez sem corte
    if (state.hasLoadedAudioForCurrent) {
      audio.playbackRate = clamp(
        state.speed / state.currentAudioBaseSpeed,
        0.25,
        4.0
      );
    }

    // Revoga cache sintetizado na velocidade anterior (mantendo vivo apenas o áudio atual tocando)
    clearAudioCache({ keepActiveUrl: state.hasLoadedAudioForCurrent });

    // Se estiver reproduzindo ou pausado, já pré-carrega os próximos na nova velocidade nativa
    if (
      state.currentBlockIndex >= 0 &&
      (state.playerMode === 'playing' || state.playerMode === 'paused')
    ) {
      prefetchUpcoming(state.currentBlockIndex);
    }
  }

  function stepSpeed(delta) {
    let idx = SPEED_STEPS.findIndex((s) => Math.abs(s - state.speed) < 0.001);
    if (idx < 0) idx = SPEED_STEPS.indexOf(SPEED_DEFAULT);
    const nextIdx = clamp(idx + delta, 0, SPEED_STEPS.length - 1);
    if (nextIdx !== idx) {
      changeSpeed(SPEED_STEPS[nextIdx]);
      showToast(`Velocidade: ${SPEED_STEPS[nextIdx].toFixed(2).replace(/\.00$/, '.0')}x`, 'info', 1400);
    }
  }

  function changeVoice(newVoice) {
    if (!newVoice || newVoice === state.selectedVoice) return;
    state.selectedVoice = newVoice;
    saveStored(STORAGE_KEYS.voice, newVoice);

    const wasPlaying = state.playerMode === 'playing' || state.playerMode === 'synthesizing';
    clearAudioCache({ keepActiveUrl: false });
    releaseActiveAudioUrl();
    state.hasLoadedAudioForCurrent = false;

    if (wasPlaying && state.currentBlockIndex >= 0) {
      startPlaybackAtIndex(state.currentBlockIndex);
    } else if (state.currentBlockIndex >= 0) {
      audio.pause();
      setPlayerMode('ready');
      updatePlayerUI();
    }
  }

  // Eventos nativos do elemento Audio
  audio.addEventListener('ended', () => {
    const nextIdx = findNextPlayableIndex(state.currentBlockIndex);
    if (nextIdx >= 0) {
      startPlaybackAtIndex(nextIdx);
    } else {
      state.playbackSessionId += 1;
      releaseActiveAudioUrl();
      state.hasLoadedAudioForCurrent = false;
      setPlayerMode('ready');
      updatePlayerUI();
      showToast('Leitura concluída.', 'success', 2600);
    }
  });

  audio.addEventListener('error', () => {
    if (state.playerMode === 'ready') return;
    setPlayerMode('ready');
    updatePlayerUI();
    showToast('Erro ao reproduzir o áudio sintetizado.', 'error');
  });

  // --------------------------------------------------------------------------
  // Exportação WAV / MP3
  // --------------------------------------------------------------------------
  async function exportAudio(format) {
    if (!state.document || state.isExporting) return;

    const spokenBlocks = (state.document.blocks || [])
      .filter((b) => isPlayableBlock(b))
      .map((b) => b.spoken_text.trim());

    if (spokenBlocks.length === 0) {
      showToast('Nenhum texto falável para exportar.', 'warning');
      return;
    }

    if (format === 'mp3' && !state.health.ffmpeg_available) {
      showToast('Exportação MP3 indisponível: FFmpeg não encontrado.', 'warning');
      return;
    }

    const baseName = sanitizeFilename(state.document.title);
    const targetBtn = format === 'mp3' ? dom.btnExportMp3 : dom.btnExportWav;
    const labelSpan = targetBtn.querySelector('span');
    const originalLabel = labelSpan ? labelSpan.textContent : '';

    state.isExporting = true;
    if (labelSpan) labelSpan.textContent = 'Exportando...';
    updatePlayerUI();

    try {
      const response = await fetch('/api/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          blocks: spokenBlocks,
          voice: state.selectedVoice,
          speed: state.speed,
          format,
          filename: baseName,
        }),
      });

      if (!response.ok) {
        if (response.status === 503) {
          state.health.model_ready = false;
          updateHealthUI();
        }
        throw new Error(
          await readErrorMessage(response, `Falha ao exportar ${format.toUpperCase()}.`)
        );
      }

      const blob = await response.blob();
      const disposition = response.headers.get('Content-Disposition');
      const downloadName = extractFilenameFromDisposition(
        disposition,
        `${baseName}.${format}`
      );

      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = downloadName;
      document.body.appendChild(link);
      link.click();
      link.remove();

      window.setTimeout(() => revokeUrlSafely(url), 3000);
      showToast(`Arquivo ${downloadName} exportado com sucesso!`, 'success');
    } catch (error) {
      showToast(error.message || `Erro ao exportar ${format.toUpperCase()}.`, 'error');
    } finally {
      state.isExporting = false;
      if (labelSpan) labelSpan.textContent = originalLabel;
      updatePlayerUI();
    }
  }

  // --------------------------------------------------------------------------
  // WebSocket /ws/watch com Backoff Exponencial
  // --------------------------------------------------------------------------
  function connectWatchWebSocket() {
    if (state.wsClosedIntentionally) return;
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/watch`;

    let socket;
    try {
      socket = new WebSocket(wsUrl);
    } catch {
      scheduleWsReconnect();
      return;
    }

    state.ws = socket;

    socket.addEventListener('open', () => {
      state.wsBackoff = WS_BACKOFF_INITIAL;
    });

    socket.addEventListener('message', (event) => {
      try {
        const message = JSON.parse(event.data);
        if (message && message.event === 'file_updated') {
          applyLiveFileUpdate(message);
        }
      } catch {
        // Ignora mensagens malformadas
      }
    });

    socket.addEventListener('close', () => {
      state.ws = null;
      if (!state.wsClosedIntentionally) {
        scheduleWsReconnect();
      }
    });

    socket.addEventListener('error', () => {
      // O evento close cuidará da reconexão
    });
  }

  function scheduleWsReconnect() {
    if (state.wsReconnectTimer) return;
    const delay = state.wsBackoff;
    state.wsBackoff = Math.min(state.wsBackoff * 2, WS_BACKOFF_MAX);
    state.wsReconnectTimer = window.setTimeout(() => {
      state.wsReconnectTimer = null;
      connectWatchWebSocket();
    }, delay);
  }

  // --------------------------------------------------------------------------
  // Eventos de Interface
  // --------------------------------------------------------------------------
  function bindEvents() {
    // Watch: seletor nativo e painel por caminho
    dom.btnWatchPick.addEventListener('click', pickWatchFile);
    dom.btnEmptyWatch.addEventListener('click', pickWatchFile);

    dom.btnWatchPathToggle.addEventListener('click', () => {
      const opening = dom.watchPathPanel.classList.contains('hidden');
      setPanelOpen(dom.pastePanel, dom.btnPasteToggle, false);
      setPanelOpen(dom.watchPathPanel, dom.btnWatchPathToggle, opening);
      if (opening) dom.watchPathInput.focus();
    });

    dom.btnWatchPathClose.addEventListener('click', () => {
      setPanelOpen(dom.watchPathPanel, dom.btnWatchPathToggle, false);
    });

    dom.watchPathForm.addEventListener('submit', (event) => {
      event.preventDefault();
      startWatchByPath(dom.watchPathInput.value);
    });

    dom.btnWatchStop.addEventListener('click', stopWatching);

    // Upload de arquivo
    dom.btnOpenFile.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        dom.fileInput.click();
      }
    });

    dom.fileInput.addEventListener('change', () => {
      const file = dom.fileInput.files && dom.fileInput.files[0];
      if (file) {
        uploadMarkdownFile(file);
      }
      dom.fileInput.value = '';
    });

    // Painel colar Markdown
    const openPastePanel = () => {
      const opening = dom.pastePanel.classList.contains('hidden');
      setPanelOpen(dom.watchPathPanel, dom.btnWatchPathToggle, false);
      setPanelOpen(dom.pastePanel, dom.btnPasteToggle, opening);
      if (opening) dom.pasteTextarea.focus();
    };

    dom.btnPasteToggle.addEventListener('click', openPastePanel);
    dom.btnEmptyPaste.addEventListener('click', () => {
      setPanelOpen(dom.watchPathPanel, dom.btnWatchPathToggle, false);
      setPanelOpen(dom.pastePanel, dom.btnPasteToggle, true);
      dom.pasteTextarea.focus();
    });

    dom.btnPasteClose.addEventListener('click', () => {
      setPanelOpen(dom.pastePanel, dom.btnPasteToggle, false);
    });

    dom.btnPasteClear.addEventListener('click', () => {
      dom.pasteTitle.value = '';
      dom.pasteTextarea.value = '';
      dom.pasteTextarea.focus();
    });

    dom.pasteForm.addEventListener('submit', (event) => {
      event.preventDefault();
      parsePastedMarkdown(dom.pasteTextarea.value, dom.pasteTitle.value);
    });

    // Revalidar modelo de voz
    dom.btnBannerRecheck.addEventListener('click', () => {
      fetchHealth({ notifyIfReady: true });
    });

    // Controle de fonte A- / A+
    dom.btnFontDec.addEventListener('click', () => applyFontSize(state.fontSize - 1));
    dom.btnFontInc.addEventListener('click', () => applyFontSize(state.fontSize + 1));

    // Toggle auto-scroll
    dom.btnAutoscroll.addEventListener('click', () => {
      state.autoScroll = !state.autoScroll;
      saveStored(STORAGE_KEYS.autoScroll, state.autoScroll);
      applyAutoScrollUI();
      showToast(
        state.autoScroll ? 'Auto-scroll ativado' : 'Auto-scroll desativado',
        'info',
        1600
      );
    });

    // Painel "Ir para trecho" e faixa de retomada
    dom.btnJumpToggle.addEventListener('click', () => toggleJumpPanel());

    dom.jumpSearchInput.addEventListener('input', () => {
      renderJumpSearchResults(dom.jumpSearchInput.value);
    });

    dom.jumpParagraphForm.addEventListener('submit', (event) => {
      event.preventDefault();
      const total = state.playableIndices.length;
      if (total === 0) return;
      const num = Number.parseInt(dom.jumpParagraphInput.value, 10);
      if (Number.isNaN(num) || num < 1 || num > total) {
        showToast(`Informe um número entre 1 e ${total}.`, 'warning', 2200);
        return;
      }
      const targetIdx = state.playableIndices[num - 1];
      toggleJumpPanel(false);
      startPlaybackAtIndex(targetIdx);
      showToast(`Iniciando no parágrafo ${num} de ${total}`, 'info', 1800);
    });

    dom.btnResumeGo.addEventListener('click', () => {
      if (!state.savedResumeTarget) return;
      const targetIdx = state.savedResumeTarget.blockIndex;
      hideResumeBar();
      startPlaybackAtIndex(targetIdx);
    });

    dom.btnResumeDismiss.addEventListener('click', hideResumeBar);

    dom.btnGuidePlay.addEventListener('click', () => {
      if (!state.document || state.playableIndices.length === 0) return;
      startPlaybackAtIndex(state.playableIndices[0]);
    });

    // Popover flutuante "Ler a partir daqui" ao selecionar texto
    dom.btnPlaySelection.addEventListener('mousedown', (event) => {
      event.preventDefault();
    });

    dom.btnPlaySelection.addEventListener('click', () => {
      const pending = state.pendingSelection;
      if (!pending) return;
      hideSelectionPopover();
      const selection = window.getSelection();
      if (selection) selection.removeAllRanges();
      startPlaybackAtIndex(pending.blockIndex, { customText: pending.spokenSlice });
      showToast('Iniciando leitura a partir do trecho selecionado', 'info', 2000);
    });

    document.addEventListener('mouseup', (event) => {
      if (event.target instanceof Element && dom.selectionPopover.contains(event.target)) {
        return;
      }
      window.setTimeout(updateSelectionPopover, 10);
    });

    document.addEventListener('keyup', (event) => {
      if (event.key === 'Shift' || event.key.startsWith('Arrow')) {
        window.setTimeout(updateSelectionPopover, 10);
      } else if (event.key === 'Escape') {
        hideSelectionPopover();
      }
    });

    document.addEventListener('selectionchange', () => {
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed) {
        hideSelectionPopover();
      }
    });

    window.addEventListener('scroll', hideSelectionPopover, { passive: true });
    window.addEventListener('resize', hideSelectionPopover, { passive: true });

    // Controles do player
    dom.btnPlayPause.addEventListener('click', togglePlayPause);
    dom.btnPrev.addEventListener('click', goPrev);
    dom.btnNext.addEventListener('click', goNext);
    dom.btnStop.addEventListener('click', () => stopPlayback({ resetIndex: false }));

    dom.progressTrack.addEventListener('click', (event) => {
      if (state.playableIndices.length === 0) return;
      const rect = dom.progressTrack.getBoundingClientRect();
      if (rect.width <= 0) return;
      const ratio = (event.clientX - rect.left) / rect.width;
      jumpToProgressRatio(ratio);
    });

    dom.progressTrack.addEventListener('keydown', (event) => {
      if (event.key === 'ArrowLeft') {
        event.preventDefault();
        goPrev();
      } else if (event.key === 'ArrowRight') {
        event.preventDefault();
        goNext();
      }
    });

    dom.speedSelect.addEventListener('change', () => {
      const value = Number.parseFloat(dom.speedSelect.value);
      if (!Number.isNaN(value)) {
        changeSpeed(value);
      }
    });

    dom.voiceSelect.addEventListener('change', () => {
      changeVoice(dom.voiceSelect.value);
    });

    dom.btnExportWav.addEventListener('click', () => exportAudio('wav'));
    dom.btnExportMp3.addEventListener('click', () => exportAudio('mp3'));

    // Drag-and-drop na página inteira
    const hasFiles = (event) => {
      const types = event.dataTransfer?.types;
      return Boolean(types && Array.from(types).includes('Files'));
    };

    window.addEventListener('dragenter', (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      state.dragDepth += 1;
      dom.dropOverlay.classList.remove('hidden');
      dom.dropOverlay.setAttribute('aria-hidden', 'false');
    });

    window.addEventListener('dragover', (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      if (event.dataTransfer) {
        event.dataTransfer.dropEffect = 'copy';
      }
    });

    window.addEventListener('dragleave', (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      state.dragDepth = Math.max(0, state.dragDepth - 1);
      if (state.dragDepth === 0) {
        dom.dropOverlay.classList.add('hidden');
        dom.dropOverlay.setAttribute('aria-hidden', 'true');
      }
    });

    window.addEventListener('drop', (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      state.dragDepth = 0;
      dom.dropOverlay.classList.add('hidden');
      dom.dropOverlay.setAttribute('aria-hidden', 'true');

      const file = event.dataTransfer?.files?.[0];
      if (file) {
        uploadMarkdownFile(file);
      }
    });

    // Atalhos de teclado globais
    window.addEventListener('keydown', (event) => {
      // Ctrl+K / Cmd+K abre busca "Ir para trecho"
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        if (state.document) {
          event.preventDefault();
          toggleJumpPanel(true);
        }
        return;
      }

      if (event.key === 'Escape' && !dom.jumpPanel.classList.contains('hidden')) {
        toggleJumpPanel(false);
        return;
      }

      if (isEditableTarget(event.target)) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;

      switch (event.code) {
        case 'Space':
          if (state.playableIndices.length === 0) return;
          // Evita acionar dois cliques quando foco está em controle interativo
          if (
            event.target instanceof Element &&
            event.target.closest('button, summary, a, label[role="button"]')
          ) {
            return;
          }
          event.preventDefault();
          togglePlayPause();
          break;
        case 'ArrowLeft':
          if (state.playableIndices.length === 0) return;
          event.preventDefault();
          goPrev();
          break;
        case 'ArrowRight':
          if (state.playableIndices.length === 0) return;
          event.preventDefault();
          goNext();
          break;
        case 'ArrowUp':
          event.preventDefault();
          stepSpeed(1);
          break;
        case 'ArrowDown':
          event.preventDefault();
          stepSpeed(-1);
          break;
        default:
          break;
      }
    });

    // Limpeza ao sair da página e aviso rápido para auto-encerramento do servidor
    const notifyTabClosing = () => {
      if (state.wsClosedIntentionally) return;
      state.wsClosedIntentionally = true;
      if (state.wsReconnectTimer) {
        window.clearTimeout(state.wsReconnectTimer);
        state.wsReconnectTimer = null;
      }
      if (state.ws) {
        try {
          state.ws.close(1000, 'tab_closed');
        } catch {
          // ignora
        }
        state.ws = null;
      }
      try {
        if (navigator.sendBeacon) {
          navigator.sendBeacon('/api/client-closing');
        }
      } catch {
        // ignora
      }
      clearAudioCache({ keepActiveUrl: false });
      releaseActiveAudioUrl();
    };

    window.addEventListener('pagehide', notifyTabClosing);
    window.addEventListener('beforeunload', notifyTabClosing);
  }

  async function loadInitialGuide() {
    try {
      const response = await fetch('/api/guide-document');
      if (!response.ok) return;
      const guideDoc = await response.json();
      // Só carrega o guia se o usuário ainda não abriu outro documento
      if (!state.document && guideDoc && Array.isArray(guideDoc.blocks) && guideDoc.blocks.length > 0) {
        loadNewDocument(guideDoc);
      }
    } catch {
      // Fallback silencioso para o estado inicial padrão
    }
  }

  // --------------------------------------------------------------------------
  // Inicialização
  // --------------------------------------------------------------------------
  async function init() {
    applyFontSize(state.fontSize);
    applyAutoScrollUI();
    syncSpeedSelect();
    setPlayerMode('ready');
    updatePlayerUI();
    bindEvents();

    await Promise.all([fetchHealth(), fetchVoices()]);
    connectWatchWebSocket();
    await loadInitialGuide();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
