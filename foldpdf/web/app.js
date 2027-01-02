(() => {
  const BOOT = window.__FOLDPDF_BOOTSTRAP__ || {
    token: "",
    appName: "FoldPDF",
    version: "1.0.0",
    hasNativeDialogs: false,
  };
  const prefs = BOOT.preferences || {};
  const Anim = window.FoldAnimations;
  const Editor = window.FoldPDFEditor;
  const URL_PARAMS = new URLSearchParams(window.location.search);
  const IS_SPLIT_PANE = URL_PARAMS.get("split") === "1";
  let splitPinnedTabId = IS_SPLIT_PANE ? (URL_PARAMS.get("tab") || "") : "";
  if (IS_SPLIT_PANE) {
    document.documentElement.classList.add("is-split-pane");
    document.body.classList.add("is-split-pane");
  }

  let unanswered = null;  // The question that is open

  function _openAppDialog({ title = "確認操作", message = "", okText = "確定", cancelText = "取消", altText = "", danger = false, promptMode = false, defaultValue = "", placeholder = "" }) {
    const dlg = document.getElementById("app-confirm-dialog");
    if (!dlg) return Promise.resolve(promptMode ? null : false);
    const titleEl = document.getElementById("app-confirm-title");
    const msgEl = document.getElementById("app-confirm-message");
    const inputWrap = document.getElementById("app-confirm-input-wrap");
    const inputEl = document.getElementById("app-confirm-input");
    const okBtn = document.getElementById("app-confirm-ok");
    const cancelBtn = document.getElementById("app-confirm-cancel");
    if (titleEl) titleEl.textContent = title;
    if (msgEl) {
      msgEl.textContent = message;
      msgEl.classList.toggle("hidden", !message);
    }
    if (inputWrap && inputEl) {
      inputWrap.classList.toggle("hidden", !promptMode);
      inputEl.value = promptMode ? String(defaultValue ?? "") : "";
      inputEl.placeholder = placeholder || "";
    }
    if (okBtn) {
      okBtn.textContent = okText;
      okBtn.classList.toggle("btn-danger", Boolean(danger));
      okBtn.classList.toggle("btn-primary", !danger);
    }
    if (cancelBtn) {
      cancelBtn.textContent = cancelText;
      cancelBtn.classList.toggle("hidden", !cancelText);
    }
    // A second way to go on. The answer is "alt" then.
    const altBtn = document.getElementById("app-confirm-alt");
    altBtn.textContent = altText;
    altBtn.classList.toggle("hidden", !altText);

    return new Promise((resolve) => {
      let settled = false;
      const finish = (val) => {
        if (settled) return;
        settled = true;
        unanswered = null;
        cleanup();
        if (dlg.open) dlg.close();
        resolve(val);
      };
      const onOk = () => finish(promptMode ? (inputEl ? inputEl.value : "") : true);
      const onAlt = () => finish("alt");
      const onCancel = () => finish(promptMode ? null : false);
      const onKeyDown = (ev) => {
        if (ev.key === "Enter" && promptMode && document.activeElement === inputEl) {
          ev.preventDefault();
          onOk();
        }
      };
      // It comes later. The next question may be open by then, and has not been answered.
      const onClose = () => { if (!dlg.open) finish(promptMode ? null : false); };
      const cleanup = () => {
        okBtn?.removeEventListener("click", onOk);
        altBtn.removeEventListener("click", onAlt);
        cancelBtn?.removeEventListener("click", onCancel);
        dlg.removeEventListener("cancel", onCancel);
        dlg.removeEventListener("close", onClose);
        inputEl?.removeEventListener("keydown", onKeyDown);
      };
      okBtn?.addEventListener("click", onOk);
      altBtn.addEventListener("click", onAlt);
      cancelBtn?.addEventListener("click", onCancel);
      dlg.addEventListener("cancel", onCancel);
      dlg.addEventListener("close", onClose);
      inputEl?.addEventListener("keydown", onKeyDown);
      unanswered?.();
      unanswered = onCancel;
      dlg.showModal();
      if (promptMode && inputEl) {
        inputEl.focus();
        inputEl.select();
      } else {
        okBtn?.focus();
      }
    });
  }

  window.foldpdfConfirm = (message, opts = {}) => _openAppDialog({ ...opts, message, promptMode: false });
  window.foldpdfPrompt = (title, defaultValue = "", opts = {}) =>
    _openAppDialog({ ...opts, title, defaultValue, promptMode: true });

  const DRAWER_TITLES = {
    "text-edit": "改字",
    organize: "組織頁面",
    annotate: "印章與簽核",
    history: "歷史紀錄",
    forms: "表單填寫",
    redact: "敏感資料塗黑",
    ocr: "掃描檔離線 OCR",
    create: "建立 PDF",
    merge: "合併檔案",
    split: "拆分與抽取",
    "crop-resize": "裁切與頁面尺寸",
    compare: "比對兩份 PDF",
    batch: "多檔批次處理中心",
    watermark: "浮水印",
    "header-footer": "頁碼與頁首頁尾",
    compress: "壓縮最佳化",
    mono: "轉灰階／黑白",
    scan: "掃描檔修正",
    "to-images": "轉存為圖片",
    security: "保護與解密",
    settings: "設定與右鍵整合",
  };

  const COMPRESS_PRESETS_UI = {
    lossless: {
      desc: "不更動圖片畫質與色彩，僅清理冗餘物件並最佳化 PDF 串流結構。",
      dpi: "none", quality: 92, color: "keep", unref: true, streams: true, metadata: false, rasterize: false,
    },
    balanced: {
      desc: "均衡縮放內嵌大圖至 150 DPI（品質 76%），兼顧閱讀清晰度與顯著瘦身。",
      dpi: "150", quality: 76, color: "keep", unref: true, streams: true, metadata: false, rasterize: false,
    },
    email: {
      desc: "適合 Email 附檔寄送：120 DPI、品質 62%，並清除檔案中繼資料。",
      dpi: "120", quality: 62, color: "keep", unref: true, streams: true, metadata: true, rasterize: false,
    },
    extreme: {
      desc: "針對龐大掃描檔極致瘦身：100 DPI 灰階並啟用全頁重繪壓縮。",
      dpi: "100", quality: 50, color: "grayscale", unref: true, streams: true, metadata: true, rasterize: true,
    },
  };

  const ADVANCED_DEFAULTS = {
    ocrEnabled: true,
    lowMemoryPreview: false,
    disableThumbnails: false,
    readerTextLayer: true,
    selectionBar: true,
    historyLimit: 40,
    recovery: true,
    motion: false,
    skipSplash: false,
  };

  function savedAdvanced() {
    return {
      ocrEnabled: prefs.ocrEnabled !== false,
      lowMemoryPreview: Boolean(prefs.lowMemoryPreview),
      disableThumbnails: Boolean(prefs.disableThumbnails),
      readerTextLayer: prefs.readerTextLayer !== false,
      selectionBar: prefs.selectionBar !== false,
      historyLimit: [1, 10, 40].includes(prefs.historyLimit) ? prefs.historyLimit : 40,
      recovery: prefs.recovery !== false,
      motion: typeof prefs.motion === "boolean" ? prefs.motion : Boolean(Anim?.isReducedMotion?.()),
      skipSplash: Boolean(prefs.skipSplash),
    };
  }

  const state = {
    centerView: "home", // home | tools | reader | organize
    leftOpen: false,    // collapsed by default like Acrobat DC for maximum reading space
    leftTab: "thumbs",
    rightOpen: prefs.rightOpen !== false,
    rightCompact: prefs.compact !== false,
    // The tool list and an open tool share one width, so the page does not jump between them.
    rightRailWidth: Math.max(230, Math.min(480, prefs.railWidth || 230)),
    // Only the batch centre, which fills the window with its own layout, keeps a separate width.
    rightDrawerWidth: Math.max(260, Math.min(560, prefs.drawerWidth || 344)),
    activeDrawer: null, // null -> show vertical tool rail; string -> show drawer
    advanced: savedAdvanced(),
    tabs: [],
    activeTabId: null,
    pendingCloseTabId: null,
    doc: { has_document: false, pages: [], bookmarks: [], page_count: 0, size_bytes: 0, doc_name: "", dirty: false, can_undo: false, can_redo: false },
    mergeQueue: { count: 0, items: [], incoming_seq: 0 },
    currentUid: null,
    selectedUids: new Set(),
    zoomMode: "fit-width", // fit-width | fit-page | custom
    zoom: 1.0,
    twoPageMode: false,
    twoPageCover: false,
    orgZoom: Math.max(60, Math.min(200, Number(localStorage.getItem("foldpdf.orgZoom")) || 100)),
    splitOpen: false,
    splitTabId: "",
    splitPairs: [],  // Every split in the tab bar: { left, right } with "" for an empty side
    splitPair: null,  // The one on the screen, or the last one that was
    splitFocusedSide: "left",
    splitChildState: null,
    rightTools: "",
    pendingCloseKeepSplit: false,
    splitRatio: Math.max(28, Math.min(72, Number(localStorage.getItem("foldpdf.splitRatio")) || 50)),
    organizeRatio: Math.max(20, Math.min(80, Number(localStorage.getItem("foldpdf.organizeRatio")) || 50)),
    splitSyncScroll: false,
    splitSyncing: false,
    lastEventSeq: 0,
    lastAutoMergedSeq: 0,
    autoMergeTimer: null,
    autoMergeInFlight: false,
    readerObserver: null,
    scrollSyncRaf: null,
    suppressScrollSyncUntil: 0,
    docFromMerge: false,
    mergeResult: { tab: "", revision: -1 },
    pendingInsertIndex: null,
    mergeSortReverse: false,
    wmImageBase64: "",
    wmImageDataUrl: "",
    wmPreviewActive: false,
    wmBakedTabId: null,
    wmBakedRev: -1,
    wmTarget: "text",
    wmLayers: {},
    wmUndoing: null,
    unprotectFile: null,
    pendingPasswordCallback: null,
  };

  // The right split document's page and bookmark panel is shown in the main window (see hostPagePanel),
  // so its elements are looked up in the panel itself once they have left this document.
  const pagePanel = document.getElementById("left-pane");
  const $ = (id) => document.getElementById(id) || (IS_SPLIT_PANE && pagePanel?.querySelector(`#${id}`)) || null;

  function formatBytes(bytes) {
    if (!bytes && bytes !== 0) return "—";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  let refused = "";  // Said by the question for the password already
  function toast(message, type = "info") {
    if (message && message === refused) return;
    const stack = $("toast-stack"), error = type === "error", text = String(message ?? "");
    // The same message again only starts anew.
    [...stack.children].find((old) => old.classList.contains(type) && old.textContent === text)?.remove();
    const el = document.createElement("div"), words = document.createElement("span"), close = document.createElement("button");
    el.className = `toast ${type}`;
    el.setAttribute("role", error ? "alert" : "status");
    words.textContent = text;
    close.type = "button";
    close.className = "toast-close";
    close.title = "關閉";
    close.setAttribute("aria-label", "關閉訊息");
    close.onclick = () => el.remove();
    el.append(words, close);
    // Beside the panel with the tools, so that its buttons stay free
    const stage = document.querySelector(".center-stage")?.getBoundingClientRect();
    stack.style.right = `${Math.max(0, stage?.width > 480 ? innerWidth - stage.right : 0) + 16}px`;
    stack.classList.toggle("above-notice", !$("saved-notice").classList.contains("hidden"));
    stack.appendChild(el);
    while (stack.children.length > 3) stack.firstElementChild.remove();
    // Long enough to be read, longer for problems, and as long as the pointer is on it.
    const time = Math.min(12000, Math.max(error ? 7000 : 3600, 1800 + text.length * 130));
    let timer = 0;
    const wait = () => { clearTimeout(timer); timer = setTimeout(() => el.remove(), time); };
    el.onpointerenter = () => clearTimeout(timer);
    el.onpointerleave = wait;
    wait();
    return el;
  }

  // After saving. It stays longer than a toast, and as long as the pointer is on it.
  let savedTimer = 0;
  function showSaved(path, title = "已儲存") {
    const host = IS_SPLIT_PANE && window.parent.__foldpdfSplitHost?.showSaved;
    if (host) return host(path, title);
    const notice = $("saved-notice"), cut = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/")), name = path.slice(cut + 1) || path;
    const hide = () => notice.classList.add("hidden");
    const wait = () => { clearTimeout(savedTimer); savedTimer = setTimeout(hide, 8000); };
    $("saved-notice-title").textContent = title;
    $("saved-notice-name").textContent = name;
    $("saved-notice-folder").textContent = path.slice(0, Math.max(cut, 0));
    notice.title = path;
    notice.onpointerenter = notice.onfocusin = () => clearTimeout(savedTimer);
    notice.onpointerleave = wait;
    $("saved-notice-close").onclick = hide;
    $("saved-notice-open").onclick = () => apiPost("/api/saved/reveal", { path }).then(hide, (err) => toast(err.message, "error"));
    notice.classList.remove("hidden");
    wait();
  }

  function setLoading(visible, message = "處理中，請稍候…") {
    $("loading-message").textContent = message;
    $("loading-overlay").classList.toggle("hidden", !visible);
    if (!visible) {
      $("loading-progress").classList.add("hidden");
      $("btn-loading-stop").classList.add("hidden");
    }
  }

  // Long documents show which page is being worked on and can be stopped. Returns a function that stops asking.
  // label: what to say for a share that is done, where that is not simply the page.
  function followProgress(id, label = (done, pages) => (done < 1 ? `第 ${Math.min(pages, Math.floor(done * pages) + 1)} / ${pages} 頁` : "正在儲存…"), stop = "中止") {
    let timer, stopped = false;
    const button = $("btn-loading-stop");
    button.disabled = false;
    button.textContent = stop;
    button.onclick = async () => {
      button.disabled = true;
      button.textContent = `正在${stop.slice(0, 2)}…`;  // The page being worked on is finished first.
      try {
        await apiPost("/api/tool_cancel", { id });
      } catch (err) {
        button.disabled = false;
        button.textContent = stop;
        toast(err.message, "error");
      }
    };
    const ask = async () => {
      try {
        const { done, pages } = await apiGet(`/api/tool_progress?id=${id}`);
        if (stopped) return;
        if (pages) {
          const percent = Math.floor(done * 100);
          button.classList.toggle("hidden", done >= 1);
          $("loading-progress").classList.remove("hidden");
          $("loading-progress").setAttribute("aria-valuenow", percent);
          $("loading-progress-fill").style.width = `${percent}%`;
          $("loading-progress-text").textContent = label(done, pages);
        }
      } catch { /* The conversion itself reports errors. */ }
      if (!stopped) timer = setTimeout(ask, 300);
    };
    $("loading-progress-fill").style.width = "0%";
    timer = setTimeout(ask, 300);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }

  // Stopping is the user's choice, and a file that is open in another window is shown there. Neither is a fault.
  function toastFailure(err) {
    toast(err.message, ["CANCELLED", "OTHER_WINDOW"].includes(err.code) ? "info" : "error");
  }

  function syncTabsFromPayload(data) {
    if (data && Array.isArray(data.tabs)) {
      state.tabs = data.tabs;
      if (data.active_tab_id !== undefined && state.activeTabId !== data.active_tab_id) {
        if (!IS_SPLIT_PANE && state.splitOpen && !state.splitMutatingLeft) {
          closeSplitView({ preservePair: true, stayInReader: true, skipRender: true });
        }
        state.activeTabId = data.active_tab_id;
        if (state.activeDrawer === "watermark" && state.doc.has_document) resetWatermarkForm();  // What was set before a document is open is for the first one.
      } else if (!IS_SPLIT_PANE && state.splitOpen && !state.splitMutatingLeft && !state.doc.has_document &&
          data.tabs.some((tab) => tab.tab_id === state.activeTabId)) {
        // A document opened while the left side was empty. Only what is put into the split belongs there.
        closeSplitView({ preservePair: true, stayInReader: true, skipRender: true });
      }
    }
  }

  async function apiGet(path) {
    const headers = { "X-FoldPDF-Token": BOOT.token };
    const tab = IS_SPLIT_PANE ? splitPinnedTabId : path.startsWith("/api/doc/page/") && state.activeTabId;
    if (tab) headers["X-FoldPDF-Tab"] = tab;
    const resp = await fetch(path, { headers });
    const data = await resp.json();
    if (!resp.ok) {
      const err = new Error(data.error || `請求失敗 (${resp.status})`);
      err.code = data.code;
      throw err;
    }
    return data;
  }

  const tabPages = new Map(), tabViews = new Map(), tabSources = new Map(), closedTabs = [];
  // Two-page reading belongs to the document it was chosen for. Both split windows share the main window's list.
  const tabSpreads = new Map();
  const spreads = () => (IS_SPLIT_PANE && window.parent?.__foldpdfSplitHost?.tabSpreads) || tabSpreads;
  let lastPositionKey, pendingPosition, positionTimer, writes = Promise.resolve();

  function flushPosition() {
    clearTimeout(positionTimer);
    const payload = pendingPosition;
    pendingPosition = null;
    if (payload) {
      writes = writes.then(() => apiPost("/api/workspace/position", payload)).catch(() => {});
    }
    return writes;
  }

  function rememberPage(page) {
    const tab = state.activeTabId;
    const container = $("reader-scroll");
    const wrap = $("reader-pages-stack").children[page.page_number - 1]?.querySelector(".preview-canvas-wrap");
    const rect = wrap?.getBoundingClientRect();
    if (!rect?.height || wrap.dataset.uid !== page.uid || state.centerView !== "reader") return;
    const view = {
      mode: state.zoomMode, zoom: state.zoom,
      x: container.scrollLeft / Math.max(1, container.scrollWidth - container.clientWidth),
      y: Math.max(-1, Math.min(1, (container.getBoundingClientRect().top - rect.top) / rect.height)),
    };
    const key = [tab, state.doc.revision, page.uid, view.mode, view.zoom, view.x, view.y].join("/");
    if (key === lastPositionKey) return;
    lastPositionKey = key;
    tabViews.set(tab, view);
    tabPages.set(tab, page.page_number);
    if (!state.doc.origin_path || state.doc.dirty || prefs.remember === false) return;
    if (pendingPosition && pendingPosition.tab_id !== tab) flushPosition();
    pendingPosition = { tab_id: tab, page: page.page_number, uid: page.uid, view };
    clearTimeout(positionTimer);
    positionTimer = setTimeout(flushPosition, 350);
  }

  function recordClosed(ids) {
    for (const id of ids) {
      const source = tabSources.get(id);
      if (source && prefs.remember !== false) {
        closedTabs.push({ ...source, page: tabPages.get(id) || 1, view: tabViews.get(id) });
        if (closedTabs.length > 10) closedTabs.shift();
      }
      forgetTab(id);
    }
  }

  function forgetTab(id) {
    for (const cache of [tabPages, tabViews, tabSources, tabSpreads, scanChoices]) cache.delete(id);
  }

  function reopenTab() {
    const source = closedTabs.pop();
    if (!source) return;
    if (source.path) return openPathWithPassword(source.path, "", { resume: source.page, view: source.view, addTab: true });
    if (source.file) return openUploadedFile(source.file, "", source.page, source.view, true);
    $("btn-new-tab").click();
  }

  // A new sheet that nobody has worked on, including edits not yet sent to the server.
  function untouchedBlank() {
    if (!state.doc.untitled || state.doc.dirty || state.doc.page_count !== 1) return false;
    Editor?.finishInline();
    const steps = Editor?.historyState();
    return !Editor?.pending().total && !steps?.canUndo && !steps?.canRedo;  // Undone work can be brought back.
  }

  // The same tab now holds another document. Nothing remembered for the blank sheet may leak into it.
  function forgetReplacedBlank() {
    forgetTab(state.activeTabId);
    clearTimeout(positionTimer);
    pendingPosition = null;
    lastPositionKey = "";
    Editor?.activateTab(null, (state.tabs || []).filter((tab) => tab.tab_id !== state.activeTabId));
  }

  const NOT_ON_THE_PAGE = "請先調整超出頁面的文字框。";

  async function apiPost(path, payload = {}) {
    if (path.startsWith("/api/tabs/") || path === "/api/window/detach" || payload.new_tab || path === "/api/doc/new" || path === "/api/tools/ocr" ||
        path === "/api/workspace/exit") await flushPosition();
    // Operations on the PDF must see what the reader shows. Committing the
    // overlays replaces page IDs, so remap any page references by position.
    const needsDocument = /^\/api\/doc\/(rotate|insert|insert_blank|delete|reorder|page\/export_image)$/.test(path) ||
      path === "/api/dialogs/pick_insert_file" ||
      (path.startsWith("/api/tools/") && !["/api/tools/annotate", "/api/tools/redact", "/api/tools/redact_search"].includes(path));
    if (needsDocument && state.activeTabId) {
      payload = { expected_tab_id: state.activeTabId, ...payload };
    }
    // Ids of pages that were given before the pages got new ones
    const withNewIds = (before) => {
      const ids = new Map(before.map((page, i) => [page.uid, state.doc.pages[i]?.uid]));
      payload = { ...payload };
      if (payload.uid) payload.uid = ids.get(payload.uid) ?? payload.uid;
      for (const key of ["uids", "ordered_uids"]) if (payload[key]) payload[key] = payload[key].map((uid) => ids.get(uid) ?? uid);
    };
    // A turn itself may need the scan correction first, so that does not wait here.
    if (rotating && needsDocument && !["/api/doc/rotate", "/api/tools/scan_fix"].includes(path)) {
      const shown = state.doc.pages, tab = state.activeTabId;
      if (!await turnsSettled() || state.activeTabId !== tab) throw new Error(TURN_FAILED);
      withNewIds(shown);
    }
    // The same goes for a scan correction that is on screen and not in the document yet.
    if (needsDocument && path !== "/api/tools/scan_fix" && scanFix?.unapplied()) {
      const shown = state.doc.pages, tab = state.activeTabId;
      if (!await scanFix.run() || state.activeTabId !== tab) throw new Error("掃描檔修正尚未套用，已停止操作。");
      withNewIds(shown);
    }
    if (path === "/api/tools/ocr") {
      if (!await Editor.fitsPages()) throw new Error(NOT_ON_THE_PAGE);
      if (Editor.pending().redactions) throw new Error("請先確認或移除待塗黑區域。");
      payload = { ...payload, revision: state.doc.revision, annotations: Editor.annotationPayload() };
    } else if (needsDocument && Editor?.pending().redactions) {
      throw new Error("請先確認或移除待塗黑區域。");
    } else if (needsDocument && Editor?.staysOnPages(path, payload)) {
      // What is drawn stays where it can be changed. It belongs to its page, wherever that goes.
      Editor.finishInline();
      if (path === "/api/doc/page/export_image" && !await Editor.fitsPages(payload.uid ? [payload.uid] : payload.uids)) throw new Error(NOT_ON_THE_PAGE);
      if (path === "/api/doc/page/export_image") payload = { ...payload, annotations: Editor.annotationPayload() };
    } else if (needsDocument && (path === "/api/tools/scan_fix" ? Editor?.changesText() : Editor?.pending().total)) {
      // A scan correction goes under what was drawn, as on screen, and leaves that open to further changes.
      const tab = state.activeTabId;
      const pages = state.doc.pages;
      const loading = !$("loading-overlay").classList.contains("hidden");
      const message = $("loading-message").textContent;
      if (!await Editor.commitAnnotations({ settle: path !== "/api/tools/scan_fix" }) || state.activeTabId !== tab) throw new Error("編輯尚未寫入，已停止操作。");
      if (loading) setLoading(true, message);
      withNewIds(pages);
      payload.expected_tab_id = tab;
    }
    const opensHere = payload.new_tab || (path !== "/api/tools/split_extract" && payload.open_in_new_tab);
    if (opensHere && !payload.keep_active && !IS_SPLIT_PANE && !state.splitOpen && !("replace_blank" in payload) && untouchedBlank()) payload = { ...payload, replace_blank: true };
    const postHeaders = { "Content-Type": "application/json", "X-FoldPDF-Token": BOOT.token };
    if (IS_SPLIT_PANE && splitPinnedTabId) postHeaders["X-FoldPDF-Tab"] = splitPinnedTabId;
    const resp = await fetch(path, {
      method: "POST",
      headers: postHeaders,
      body: window.objectLayout.asBody(payload),
    });
    const data = await resp.json();
    if (!resp.ok) {
      const err = new Error(data.error || `請求失敗 (${resp.status})`);
      err.code = data.code;
      if (err.code === "LOCKED" && path !== "/api/tabs/copy_pages") {
        refused = err.message;
        // Then it goes on with what was asked for, once. The pages are the same as before.
        const busy = !$("loading-overlay").classList.contains("hidden"), message = $("loading-message").textContent;
        if (busy) setLoading(false);
        const unlocked = await new Promise((done) => askUnlock(() => done(true), () => done(false)));
        if (busy) setLoading(true, message);
        if (unlocked) return apiPost(path, payload);
      }
      throw err;
    }
    if (data.document?.replaced_blank && !payload.keep_active) forgetReplacedBlank();
    if (path === "/api/tabs/close") recordClosed([payload.tab_id]);
    if (path === "/api/tabs/close_all") recordClosed(state.tabs.map(t => t.tab_id).filter(id => id !== payload.keep_tab_id));
    if (path === "/api/doc/new") tabSources.set(data.active_tab_id, { blank: true });
    if ((path === "/api/workspace/recent" && ["clear", "remove"].includes(payload.action)) ||
        (path === "/api/workspace/settings" && payload.remember === false)) closedTabs.length = 0;
    syncTabsFromPayload(data);
    return data;
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const str = String(reader.result || "");
        const idx = str.indexOf(",");
        resolve(idx >= 0 ? str.slice(idx + 1) : str);
      };
      reader.onerror = () => reject(new Error(`無法讀取檔案：${file.name}`));
      reader.readAsDataURL(file);
    });
  }

  function triggerDownload(url, filename) {
    // The window of the right document may be closed as soon as it is saved, which would end its download.
    const page = IS_SPLIT_PANE ? window.parent.document : document;
    const a = page.createElement("a");
    a.href = url;
    a.download = filename || "";
    page.body.appendChild(a);
    a.click();
    a.remove();
  }

  // --- Heartbeat Keep-Alive (prevents first-launch Edge app mode disconnect) ---
  function sendHeartbeat() {
    fetch(`/api/heartbeat?token=${encodeURIComponent(BOOT.token)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-FoldPDF-Token": BOOT.token },
      body: "{}",
    }).catch(() => {});
  }
  window.addEventListener("beforeunload", ev => {
    if (!BOOT.nativeExit && !workspace.isExiting() &&
        (workspace.dirtyTabs().length || document.querySelector(".inline-pdf-text"))) {
      ev.preventDefault();
      ev.returnValue = true;
    }
  });
  window.addEventListener("pagehide", () => {
    if (navigator.sendBeacon) {
      navigator.sendBeacon(`/api/shutdown?token=${encodeURIComponent(BOOT.token)}`, "{}");
    }
  });

  // --- Layout & Panel Controls ---
  // Paint immediately and serialize saves so the final choice wins even
  // when the user toggles several times in a row.
  let themeSave = Promise.resolve();
  function chooseTheme(mode) {
    const choice = Anim.applyTheme(mode).mode;
    syncThemeControls();
    themeSave = themeSave.then(() => apiPost("/api/preferences/theme", { mode: choice }))
      .catch(() => {
        if (choice === Anim.getStoredThemeMode()) toast("主題已切換，但無法儲存。下次啟動可能恢復原設定。", "error");
      });
  }

  function syncThemeControls() {
    if (!Anim) return;
    const mode = Anim.getStoredThemeMode();
    const resolved = Anim.resolveTheme(mode);
    $("select-theme-mode").value = mode;
    $("ico-theme-moon").classList.toggle("hidden", resolved === "dark");
    $("ico-theme-sun").classList.toggle("hidden", resolved !== "dark");
    $("chk-reduced-motion").checked = Anim.isReducedMotion();
    if (!IS_SPLIT_PANE) {
      getSplitChild()?.setTheme?.(mode);
    }
  }

  function filterToolRail() {
    const q = $("tool-search-input").value.trim().toLowerCase();
    document.querySelectorAll("#tool-rail-list .rail-item").forEach(item => {
      const hay = (item.textContent + " " + (item.dataset.keywords || "")).toLowerCase();
      item.classList.toggle("hidden", item.dataset.excluded === "true" || (Boolean(q) && !hay.includes(q)));
    });
  }

  function applyRightPaneWidth() {
    const pane = $("right-pane");
    const resizer = $("right-resizer");
    if (!pane) return;
    pane.classList.toggle("collapsed", !state.rightOpen);
    pane.inert = !state.rightOpen;
    const gear = $("btn-open-settings");
    const settingsOpen = state.rightOpen && state.activeDrawer === "settings";
    gear.setAttribute("aria-expanded", String(settingsOpen));
    gear.title = settingsOpen ? "關閉設定，返回先前的工具" : "設定與右鍵整合";
    const historyOpen = state.rightOpen && state.activeDrawer === "history";
    $("btn-history").setAttribute("aria-expanded", String(historyOpen));
    $("btn-history").classList.toggle("is-active", historyOpen);
    pane.classList.toggle("drawer-open", Boolean(state.activeDrawer));
    const compact = state.rightCompact && !state.activeDrawer;
    pane.classList.toggle("compact-rail", compact);
    // An invisible search field must never leave the icon strip filtered.
    if (compact && $("tool-search-input").value) {
      $("tool-search-input").value = "";
      filterToolRail();
    }
    const switcher = $("btn-right-compact");
    switcher.title = compact ? "展開工具名稱與搜尋" : "切換為圖示列";
    switcher.setAttribute("aria-label", switcher.title);
    switcher.setAttribute("aria-expanded", String(!compact));
    if (resizer) resizer.classList.toggle("hidden", !state.rightOpen);

    if (!state.rightOpen) {
      pane.style.width = "";
    } else if (state.activeDrawer) {
      pane.style.width = `${state.activeDrawer === "batch" ? state.rightDrawerWidth : state.rightRailWidth}px`;
    } else if (state.rightCompact) {
      pane.style.width = "54px";
    } else {
      pane.style.width = `${state.rightRailWidth}px`;
    }
    const toggle = $("btn-toggle-right");
    toggle.textContent = state.rightOpen ? "▸" : "◂";
    toggle.title = state.rightOpen ? "收合右側工具列" : "顯示右側工具列";
    toggle.setAttribute("aria-label", toggle.title);
    toggle.setAttribute("aria-expanded", String(state.rightOpen));
  }

  function setRightCompact(compact) {
    state.rightCompact = Boolean(compact);
    workspace.savePrefs({ compact: state.rightCompact });
    applyRightPaneWidth();
    if (state.centerView === "reader") {
      setTimeout(() => renderMainPreview(false, { scrollToCurrent: true }), 220);
    }
  }

  function setLeftOpen(open) {
    state.leftOpen = Boolean(open);
    if (open) renderThumbnails();
    $("left-pane").classList.toggle("collapsed", !state.leftOpen);
    syncPagePanel();
    $("btn-toggle-left").textContent = state.leftOpen ? "◂" : "▸";
    if (state.centerView === "reader") {
      setTimeout(() => renderMainPreview(false, { scrollToCurrent: true }), 220);
    }
  }

  function setRightOpen(open) {
    state.rightOpen = Boolean(open);
    workspace.savePrefs({ rightOpen: state.rightOpen });
    applyRightPaneWidth();
    if (state.activeDrawer === "watermark" && !open) resetWatermarkForm();
    syncScanPreviews();
    if (state.centerView === "reader") {
      setTimeout(() => renderMainPreview(false, { scrollToCurrent: true }), 220);
    }
  }

  let beforeSettings = null;
  function toggleSettings() {
    if (state.activeDrawer === "settings" && state.rightOpen) {
      const previous = beforeSettings;
      openRightDrawer(previous?.drawer || null);
      if (previous && !previous.open) setRightOpen(false);
    } else {
      beforeSettings = { open: state.rightOpen, drawer: state.activeDrawer === "settings" ? null : state.activeDrawer };
      openRightDrawer("settings");
    }
  }

  // Tools that read or change one document. Merge, batch, compare and settings always belong to the main window.
  const DOCUMENT_TOOLS = new Set(["annotate", "history", "forms", "redact", "ocr", "split", "crop-resize", "watermark",
    "header-footer", "compress", "mono", "scan", "to-images", "security"]);

  // What dropping a document on each of them is for
  const DOCUMENT_BOXES = { annotate: "蓋章", forms: "填寫", redact: "塗黑", ocr: "辨識", split: "拆分", "crop-resize": "裁切", watermark: "套用",
    "header-footer": "加頁碼", compress: "壓縮", mono: "轉灰階", scan: "修正", "to-images": "轉成圖片", security: "處理" };

  // Tools without settings of their own. They work on the page itself, so they start as soon as it is on screen.
  const START_TOOLS = {
    "text-edit": () => {
      if (state.centerView !== "reader") setCenterView("reader");
      Editor.setMode("text_edit");
    },
    organize: () => setCenterView("organize"),
  };

  // Home, the tools page and similar views show no document.
  function documentHidden() {
    return !IS_SPLIT_PANE && state.centerView !== "reader" && state.centerView !== "organize";
  }

  function startTool(name) {
    openRightDrawer(null);
    START_TOOLS[name]();
  }

  // In split view the right document runs tools in its own window, which has the complete panel.
  // Its panel takes the exact place of the main one, so every tool works without a second implementation.
  // Leaving a tool ends what it armed, such as stamping, and returns to the selection arrow.
  const TOOL_MODES = { annotate: ["stamp", "signature", "image"], redact: ["redact"] };
  function endToolMode(from, to) {
    if (!from || from === to) return;
    const child = getSplitChild();
    if (!TOOL_MODES[from]?.includes(Editor?.getMode?.() || child?.getMode?.())) return;
    Editor.setMode("");
    child?.setMode?.("");
  }

  function openRightDrawer(drawerName) {
    if (!IS_SPLIT_PANE) endToolMode(state.rightTools || state.activeDrawer, drawerName);
    const splitHost = IS_SPLIT_PANE ? window.parent?.__foldpdfSplitHost : null;
    if (splitHost) {
      if (DOCUMENT_TOOLS.has(drawerName)) return splitHost.openRightTools(drawerName);
      if (!drawerName) return splitHost.closeRightTools();
      if (drawerName !== "text-edit") return splitHost.openMainDrawer(drawerName);
    } else if (DOCUMENT_TOOLS.has(drawerName) && isRightPaneActive() && hasRightDocument()) {
      return openRightTools(drawerName);
    } else if (!IS_SPLIT_PANE && (drawerName !== "text-edit" || documentHidden())) {
      closeRightTools({ render: false });
    }
    showDrawer(drawerName);
  }

  let movingTools = false;
  function openRightTools(drawerName, { render = true } = {}) {
    const child = getSplitChild();
    if (!hasRightDocument() || !child) return;
    if (state.splitFocusedSide !== "right") setSplitFocus("right");
    if (state.activeDrawer) showDrawer(null, { render: false });
    state.rightTools = drawerName;
    syncRightTools();
    child.showTools(drawerName, state.rightRailWidth + 21, render);
    syncScanPreviews();
    if (render) refreshLeftPreview();
  }

  function closeRightTools({ render = true } = {}) {
    if (IS_SPLIT_PANE || !state.rightTools) return;
    state.rightTools = "";
    syncRightTools();
    getSplitChild()?.showTools?.(null, 0, render);
    syncScanPreviews();
    if (render) refreshLeftPreview();
  }

  function syncRightTools() {
    const open = Boolean(state.rightTools);
    document.querySelector(".workspace").classList.toggle("tools-in-right-pane", open);
    // 21px is the resize handle and collapse strip that disappear together with the main panel.
    document.querySelector(".workspace").style.setProperty("--tools-w", open ? `${state.rightRailWidth + 21}px` : "0px");
    syncLowerTools();
    syncSharedActionBar();
  }

  // While organizing, the right document's window covers only the lower half. For its tool panel it reaches
  // up to the top, and everything except that half and the panel is cut away (see .lower-tools).
  function syncLowerTools() {
    const stage = document.querySelector(".center-stage");
    const lower = Boolean(state.rightTools) && stage.classList.contains("split-organize") && !stage.classList.contains("left-vacant");
    stage.classList.toggle("lower-tools", lower);
    getSplitChild()?.setLowerTools?.(lower ? state.organizeRatio : 0);
  }

  function refreshLeftPreview() {
    if (state.centerView !== "reader") return;
    setTimeout(() => renderMainPreview(false, { scrollToCurrent: true }), 220);
  }

  // An open tool follows the pane in use. Both panels cover the same area, so no page moves.
  function handOverTools(side) {
    movingTools = true;
    if (side === "left" && state.rightTools) {
      const name = state.rightTools;
      closeRightTools({ render: false });
      showDrawer(name, { render: false });
    } else if (side === "right" && state.rightOpen && DOCUMENT_TOOLS.has(state.activeDrawer) && isRightPaneActive()) {
      openRightTools(state.activeDrawer, { render: false });
    }
    movingTools = false;
    syncScanPreviews();
  }

  // The tool on screen, whichever document it is for.
  const toolInUse = () => (state.rightTools || state.activeDrawer) || "";

  // Each side keeps showing what was chosen for it while the tool is used on the other side.
  function syncScanPreviews() {
    if (movingTools) return;
    scanFix?.sync();
    cropTool?.sync();
    syncComparison();
    if (!IS_SPLIT_PANE) getSplitChild()?.syncScanPreview?.();
  }

  function showDrawer(drawerName, { render = true } = {}) {
    if (drawerName !== "settings") beforeSettings = null;
    if (drawerName === "text-edit" && !documentHidden()) {
      if (!state.doc.has_document && !hasRightDocument()) return toast("請先開啟 PDF。");
      if (state.activeDrawer && state.rightOpen) openRightDrawer(null);
      Editor.setMode("text_edit");
      return;
    }
    if (drawerName === "watermark" || state.activeDrawer === "watermark") resetWatermarkForm();
    if (state.activeDrawer === "batch" && drawerName !== "batch" && state.centerView === "batch") {
      state.activeDrawer = null;
      setCenterView(state.doc.has_document ? "reader" : "home");
    }
    state.activeDrawer = drawerName;
    state.rightOpen = true;
    $("right-rail-view").classList.toggle("hidden", Boolean(drawerName));
    $("right-drawer-view").classList.toggle("hidden", !drawerName);

    if (drawerName) {
      $("drawer-title").textContent = DRAWER_TITLES[drawerName] || "工具";
      syncDrawerTarget();
      document.querySelectorAll(".drawer-section").forEach((sec) => {
        sec.classList.toggle("active", sec.id === `drawer-${drawerName}`);
      });
    }
    applyRightPaneWidth();
    if (drawerName === "history") {
      renderDocHistory();
    } else if (drawerName === "compare") {
      refreshCompareSources();
    } else if (drawerName === "batch") {
      batchCenter?.onOpened();
    }
    if (drawerName === "scan") scanFix?.opened();
    if (drawerName === "split") splitTool.opened();
    syncScanPreviews();
    if (Editor && drawerName) {
      Editor.onDrawerOpened(drawerName);
    }
    if (render && state.centerView === "reader") {
      setTimeout(() => renderMainPreview(false, { scrollToCurrent: true }), 220);
    }
  }

  // While no document is on screen, the panel says which one the tool will change.
  function syncDrawerTarget() {
    const tool = DOCUMENT_TOOLS.has(state.activeDrawer);
    const offScreen = (tool || state.activeDrawer in START_TOOLS) && documentHidden();
    const named = tool && !offScreen && (IS_SPLIT_PANE || state.splitOpen);
    $("drawer-doc-name").textContent = $("drawer-doc-name").title = named ? state.doc.doc_name || "" : "";
    $("drawer-doc-name").classList.toggle("hidden", !named);
    $("drawer-target").classList.toggle("hidden", !offScreen);
    const box = $("doc-dropzone");
    box.hidden = !(state.activeDrawer in DOCUMENT_BOXES);
    // While areas are marked, dragging on the page draws one.
    const from = state.activeDrawer === "redact" ? "檔案、分頁或縮圖" : "檔案、分頁或頁面";
    box.textContent = box.hidden ? "" : state.activeDrawer === "watermark" ? "拖曳圖片到此當作浮水印，或拖曳文件到此套用"
      : `拖曳${from}到此${DOCUMENT_BOXES[state.activeDrawer]}`;
    if (!offScreen) return;
    const docs = (state.tabs || []).filter((tab) => tab.page_count > 0);
    const chosen = docs.find((tab) => tab.tab_id === state.activeTabId);
    const select = $("drawer-target-select");
    select.replaceChildren(...docs.map((tab) => new Option(`${tab.doc_name}（${tab.page_count} 頁）`, tab.tab_id)));
    if (!chosen) select.prepend(new Option(docs.length ? "請選擇文件…" : "尚未開啟 PDF", ""));
    select.value = chosen?.tab_id || "";
    select.disabled = !docs.length;
    document.querySelectorAll("[data-start-tool]").forEach((btn) => { btn.disabled = !chosen; });
    $("btn-drawer-target").textContent = chosen ? "顯示" : "開啟檔案…";
    $("btn-drawer-target").title = chosen ? "在畫面上顯示這份文件，再使用工具" : "";
  }

  function openBatchFor(operation, options = null) {
    openRightDrawer("batch");
    batchCenter?.enable(operation, options);
  }

  function openMonoBatch() {
    openBatchFor("mono");
  }

  function isCloseConfirmDisabled() {
    return prefs.skipClose !== false;
  }

  function syncCloseConfirmCheckbox() {
    const chk = $("chk-confirm-close-tab");
    if (chk) chk.checked = !isCloseConfirmDisabled();
    $("chk-snap-objects").checked = prefs.snapObjects !== false;
  }

  function requestCloseDocTab(tabId, options = {}) {
    // A page that is still being turned is an unsaved change as well.
    if (rotating && tabId === state.activeTabId) turnsSettled().then(() => askToClose(tabId, options));
    else askToClose(tabId, options);
  }

  function askToClose(tabId, { keepSplit = false } = {}) {
    const tab = (state.tabs || []).find((t) => t.tab_id === tabId);
    if (!tab) return;
    if (tabId === state.activeTabId) Editor?.finishInline();
    if (!IS_SPLIT_PANE && state.splitOpen && tabId === state.splitTabId) {
      pullSplitDraftToParent();
    }
    const unapplied = hasUnapplied(tabId), pending = Editor?.unsaved(tabId) || 0;
    const changed = Boolean(tab.dirty || pending || unapplied);
    if (isCloseConfirmDisabled() && !changed) {
      inTurn(() => closeDocTab(tabId, tab.revision, { keepSplit }));
      return;
    }
    state.pendingCloseTabId = tabId;
    state.pendingCloseKeepSplit = keepSplit;
    $("close-tab-title").textContent = "確定要關閉這份 PDF 嗎？";
    $("close-tab-message").textContent = `即將關閉「${tab.doc_name}」（共\u00a0${tab.page_count}\u00a0頁）。`;  // The number of pages stays together at the end of a line.
    const dirtyWarn = $("close-tab-dirty-warn");
    const saveCloseBtn = $("btn-close-tab-save-and-close");
    if (dirtyWarn) {
      dirtyWarn.textContent = pending ? `有 ${pending} 項未儲存的編輯，直接關閉會遺失變更。` : unapplied
        ? "掃描檔修正尚未儲存，直接關閉會遺失。選擇儲存時會先套用修正。" : "此文件尚未儲存，直接關閉會遺失變更。";
      dirtyWarn.classList.toggle("hidden", !changed);
    }
    if (saveCloseBtn) saveCloseBtn.classList.toggle("hidden", !changed);
    const dontAsk = $("chk-close-dont-ask");
    if (dontAsk) {
      dontAsk.checked = false;
      dontAsk.closest("label").classList.toggle("hidden", isCloseConfirmDisabled());
    }
    $("btn-close-tab-confirm").textContent = changed ? "不儲存並關閉" : "確認關閉";
    $("close-tab-confirm-modal").classList.remove("hidden");
  }

  function closeTabConfirmModal() {
    const modal = $("close-tab-confirm-modal");
    if (modal) modal.classList.add("hidden");
    state.pendingCloseTabId = null;
    state.pendingCloseKeepSplit = false;
  }

  // Percent. foldpdf/workspace.py accepts the same range for remembered views.
  const MIN_ZOOM = 10;
  const MAX_ZOOM = 220;

  const pageDragType = "application/x-foldpdf-pages";
  let pageDrag = null;

  function startPageDrag(ev, uid) {
    const uids = state.selectedUids.has(uid) ? [...state.selectedUids] : [uid];
    pageDrag = { expected_tab_id: state.activeTabId, revision: state.doc.revision, uids };
    ev.dataTransfer.effectAllowed = "copyMove";
    ev.dataTransfer.setData(pageDragType, uid);
    ev.dataTransfer.setData("text/plain", uid);
  }

  // The window beside this one in a split view.
  function otherPane() {
    if (IS_SPLIT_PANE) return window.parent?.__foldpdfSplitHost || null;
    return hasRightDocument() ? getSplitChild() : null;
  }

  // Pages can also be dragged out of the other split document.
  function draggedPages() {
    return pageDrag || otherPane()?.draggedPages() || null;
  }

  // Runs in the window that shows the source, which knows the edits that are not in the PDF yet.
  async function requestPageCopy(drag, target) {
    const source = IS_SPLIT_PANE ? splitPinnedTabId : state.activeTabId;
    if (drag.expected_tab_id !== source || drag.revision !== state.doc.revision) throw new Error("文件已變更，請重新拖曳。");
    Editor.finishInline();
    if (Editor.pending().redactions) throw new Error("請先確認或移除來源文件的待塗黑區域。");
    if (target.move) {
      // The pages leave this document, so its edits go into the PDF first. That gives the pages new ids.
      let { uids } = drag;
      if (uids.length >= state.doc.pages.length) throw new Error("原文件至少要保留一頁，無法全部移走。請改用「複製」。");
      if (Editor.drawnOn(uids)) {
        const at = state.doc.pages.flatMap((page, i) => (uids.includes(page.uid) ? [i] : []));
        if (!await Editor.commitAnnotations()) throw new Error("編輯尚未寫入，已停止操作。");
        uids = at.map((i) => state.doc.pages[i].uid);
      }
      const res = await apiPost("/api/tabs/copy_pages", { ...drag, ...target, uids, revision: state.doc.revision });
      state.selectedUids.clear();
      applyDocState(res.source_document);
      return res;
    }
    const pages = new Set(drag.uids);
    if (!await Editor.fitsPages(drag.uids)) throw new Error(NOT_ON_THE_PAGE);
    const annotations = Editor.annotationPayload().filter(a => pages.has(state.doc.pages[a.page_index]?.uid));
    return apiPost("/api/tabs/copy_pages", { ...drag, ...target, annotations });
  }

  // Runs in the window that shows the target.
  async function insertDraggedPages(index, move = false) {
    const other = otherPane(), drag = other?.draggedPages();
    const tab = IS_SPLIT_PANE ? splitPinnedTabId : state.activeTabId;
    if (!drag || drag.expected_tab_id === tab || !state.doc.has_document) return;
    setLoading(true, move ? "正在移動頁面…" : "正在複製頁面…");
    try {
      Editor.finishInline();
      if (Editor.pending().redactions) throw new Error("請先確認或移除目標文件的待塗黑區域。");
      const res = await other.requestPageCopy(drag, { target_tab_id: tab, target_revision: state.doc.revision, at_index: index, move });
      syncTabsFromPayload({ ...res, active_tab_id: tab });
      const added = res.document.pages.slice(res.first, res.first + res.copied);
      state.selectedUids.clear();
      added.forEach((page) => state.selectedUids.add(page.uid));
      state.currentUid = added[0].uid;
      applyDocState(res.document);
      window.focus();  // Ctrl+Z now belongs to the document that has changed.
      if (IS_SPLIT_PANE) other.onChildFocus(tab);
      else setSplitFocus("left");
      showPreviewBanner(move
        ? `已移動 ${res.copied} 頁，放在第 ${res.first + 1} 頁起，並從「${res.source_document.doc_name}」移除。按 Ctrl+Z 會同時復原兩份文件。`
        : `已複製 ${res.copied} 頁，放在第 ${res.first + 1} 頁起，來源頁保留。可按 Ctrl+Z 復原。`);
    } catch (err) { toast(err.message, "error"); }
    finally { setLoading(false); }
  }

  // Pages dropped on the other split document are copied or moved. The choice sits on the line between them.
  // As in Windows, Shift moves and Ctrl copies for a single drag.
  let movesPages = false;
  try { movesPages = localStorage.getItem("foldpdf.pageDrag") === "move"; } catch {}

  function setMovesPages(moves, persist = true) {
    movesPages = moves;
    $("btn-drag-copy").setAttribute("aria-pressed", String(!moves));
    $("btn-drag-move").setAttribute("aria-pressed", String(moves));
    if (persist) try { localStorage.setItem("foldpdf.pageDrag", moves ? "move" : "copy"); } catch {}
  }

  function dropMoves(ev) {
    if (ev.shiftKey !== ev.ctrlKey) return ev.shiftKey;
    return IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost.movesPages() : movesPages;
  }

  // Documents that a linked undo or redo may take along: nothing was drawn on them since.
  function tabsWithoutEdits(forward) {
    if (IS_SPLIT_PANE) return window.parent?.__foldpdfSplitHost?.tabsWithoutEdits(forward) || [];
    const right = hasRightDocument() ? state.splitTabId : "";
    return state.tabs.map((t) => t.tab_id).filter((id) => !(id === right ? getSplitChild()?.editComesFirst?.(forward) : Editor.editComesFirst(id, forward)));
  }

  // The other half of an undone or repeated move. A document that is not on the screen loads when it is opened.
  function showLinkedStep(res, done, name) {
    if (res.other) {
      const pane = otherPane();
      if (pane?.shownTab() === res.other.tab_id) pane.applyLinkedDocument(res.other.document);
      return pageFeedback(`已${name}頁面移動，兩份文件都已更新。`);
    }
    if (res.left_behind) return toast(`只${name}了這份文件。移動的另一半請到「${res.left_behind}」的歷史紀錄處理。`, "info");
    pageFeedback(done);
  }

  function clearDropMarks() {
    for (const list of [$("organize-grid"), $("thumb-list")]) {
      list?.querySelectorAll(".drop-before, .drop-after").forEach((el) => el.classList.remove("drop-before", "drop-after"));
    }
  }

  // One line shows where dragged pages will go, for sorting and for pages of the other split document.
  function bindPageDrops(list, selector, vertical) {
    const slotAt = (ev) => {
      const items = [...list.querySelectorAll(selector)];
      const past = (box) => (vertical ? ev.clientY >= box.top + box.height / 2 : ev.clientX >= box.left + box.width / 2);
      const hit = ev.target.closest?.(selector);
      let index = items.indexOf(hit);
      if (index >= 0) {
        let after = past(hit.getBoundingClientRect());
        // Onto a neighbour, the near side would leave the page where it is. The far side is meant.
        if (pageDrag && !pageDrag.uids.includes(state.doc.pages[index]?.uid) && !orderAfterDrop(pageDrag.uids, index + after)) after = !after;
        return { index: index + after, el: hit, side: after ? "after" : "before" };
      }
      // Between two pages, beside a row or below the last one.
      index = items.findIndex((item) => {
        const box = item.getBoundingClientRect();
        return ev.clientY < box.top || (ev.clientY <= box.bottom && !past(box));
      });
      if (index === 0) return { index, el: items[0], side: "before" };
      if (index < 0) index = items.length;
      return { index, el: items[index - 1], side: "after" };
    };
    list.addEventListener("dragover", (ev) => {
      const drag = draggedPages();
      if (!drag || !state.doc.has_document || !ev.dataTransfer.types.includes(pageDragType)) return;
      ev.preventDefault();
      const moves = Boolean(pageDrag) || dropMoves(ev);
      ev.dataTransfer.dropEffect = moves ? "move" : "copy";
      const effect = pageDrag ? "sort" : moves ? "move" : "copy";
      if (list.dataset.drop !== effect) list.dataset.drop = effect;
      const { el, side } = slotAt(ev);
      if (el?.classList.contains(`drop-${side}`)) return;
      clearDropMarks();
      el?.classList.add(`drop-${side}`);
    });
    list.addEventListener("dragleave", (ev) => {
      if (!list.contains(ev.relatedTarget)) clearDropMarks();
    });
    list.addEventListener("drop", (ev) => {
      clearDropMarks();
      if (!draggedPages() || !ev.dataTransfer.types.includes(pageDragType)) return;
      ev.preventDefault();
      const { index } = slotAt(ev);
      if (pageDrag) reorderPagesByDrop(pageDrag.uids, index);
      else insertDraggedPages(index, dropMoves(ev));
    });
  }

  async function copyPagesToTab(targetId, drag) {
    if (!drag || drag.expected_tab_id !== state.activeTabId || drag.revision !== state.doc.revision) return;
    const target = state.tabs.find(t => t.tab_id === targetId);
    if (!target || targetId === state.activeTabId) return;
    setLoading(true, "正在複製頁面…");
    try {
      const res = await requestPageCopy(drag, { target_tab_id: targetId, target_revision: target.revision });
      state.selectedUids.clear();
      const message = "已複製 " + res.copied + " 頁至文件末端，來源頁保留。可按 Ctrl+Z 復原。";
      if (IS_SPLIT_PANE) return await window.parent.__foldpdfSplitHost.showCopiedPages(targetId, res, message);
      state.currentUid = res.document.pages[res.first].uid;
      applyDocState(res.document, { switchToReader: true });
      showPreviewBanner(message);
    } catch (err) { toast(err.message, "error"); }
    finally { setLoading(false); }
  }

  // Every split that this document can go into
  function splitEntries(tab) {
    const id = tab.tab_id, entries = [];
    const nameOf = (other) => {
      const name = (state.tabs.find((t) => t.tab_id === other)?.doc_name || "").replace(/\.pdf$/i, "");
      return name.length > 11 ? name.slice(0, 10) + "…" : name;
    };
    for (const pair of splitGroups()) {
      const free = ["left", "right"].find((side) => !pair[side]);
      if (!free) continue;
      const beside = nameOf(pair.left || pair.right);
      entries.push({ ico: "◫", label: beside ? `加入分割：${beside}` : "加入分割畫面", action: async () => {
        if (!isLivePair(pair)) await restoreSplitPair(free, pair);
        await handleSplitDropTab(free, id);
      } });
    }
    if (state.splitOpen) {
      if (state.splitTabId && state.doc.has_document) entries.push(
        { ico: "◧", label: "加入分割左側", action: () => handleSplitDropTab("left", id) },
        { ico: "◨", label: "加入分割右側", action: () => handleSplitDropTab("right", id) },
      );
    } else if (state.doc.has_document && id !== state.activeTabId && !waitingPair(state.activeTabId)) {
      entries.push({ ico: "◫", label: `加入分割：${nameOf(state.activeTabId)}`, action: () => openSplitView(id, "right") });
    }
    entries.push({ ico: "＋", label: entries.length ? "開新的分割" : "加入分割畫面", action: () => startSplit(id) });
    return entries;
  }

  const isBlank = (pair) => !pair.left && !pair.right;
  // What the tab bar holds: single tabs and splits, also those without a document
  const tabEntries = () => tabGroups().length + splitGroups().filter(isBlank).length;
  const splitWith = (id) => (id && splitGroups().find((p) => p.left === id || p.right === id)) || null;

  // What belongs to these tabs and is only known to this page
  function packTabs(ids, pair) {
    const live = isLivePair(pair), tabs = {};
    for (const tab of ids) {
      // The document on the right is edited and scrolled in its own page.
      const own = live && tab === state.splitTabId && getSplitChild()?.tabMemory?.();
      tabs[tab] = { ...(own || tabMemory(tab)), spread: tabSpreads.get(tab), scan: scanChoices.get(tab) };
    }
    return Editor.packWork({ tabs, split: pair && { left: pair.left, right: pair.right, focus: live ? state.splitFocusedSide : "left" } });
  }

  // The tab goes into a window of its own, and a split goes there as a whole, also with an empty side.
  // With `follow` the new window stays at the mouse until its button is released.
  async function detachTab(id, { pair = splitWith(id), follow = false } = {}) {
    if (tabEntries() < 2) return;
    if (workspace.isBusy()) return toast("請等目前的工作完成，再移到新視窗。", "info");
    const ids = pair ? [pair.left, pair.right].filter(Boolean) : [id];
    const live = isLivePair(pair), focus = live ? state.splitFocusedSide : "left";
    const handoff = packTabs(ids, pair);
    const showing = live || ids.includes(state.activeTabId);
    const reading = ["reader", "organize"].includes(state.centerView);
    if (live) closeSplitView({ preservePair: true, stayInReader: true, skipRender: true });
    $("loading-overlay").classList.toggle("quiet", follow);
    setLoading(true, "正在開啟新視窗…");
    try {
      const res = await apiPost("/api/window/detach", {
        tabs: ids, handoff, follow, split_stays: state.splitPairs.some((p) => p !== pair && isBlank(p)),
      });
      ids.forEach(forgetTab);
      if (pair) forgetPair(pair);
      if (!showing) return renderDocTabs();
      state.selectedUids.clear();
      state.currentUid = null;
      state.docFromMerge = false;
      hidePreviewBanner();
      applyDocState(res.document, { switchToReader: reading && res.document.has_document });
      if (!reading) return;
      if (res.document.has_document) await restoreActivePair();
      else if (state.tabs.length) await switchDocTab(state.tabs.at(-1).tab_id);
      else if (state.splitPairs.length) await restoreSplitPair("left", state.splitPairs.at(-1));
      else setCenterView("home");
    } catch (err) {
      toast(err.message, "error");
      if (live) await restoreSplitPair(focus, pair);
    } finally {
      setLoading(false);
      $("loading-overlay").classList.remove("quiet");
    }
  }

  // Tabs follow the pointer instead of being dragged and dropped. A drop would show a "no entry" sign outside the
  // window, and nothing could happen before the button is released.
  function bindTabDrag(el, id, strip, ownPair = null) {
    el.addEventListener("pointerdown", (down) => {
      if (down.button !== 0 || down.pointerType === "touch" || down.target.closest(".tab-close")) return;
      const pull = 24;  // How far a tab has to leave the tab bar before it is a window
      const bar = document.querySelector(".tabstrip");
      const pair = ownPair || splitWith(id);
      let ghost = null, over = null, side = "", out = false, box = null;

      const mark = (tab, part) => {
        if (over !== tab) {
          over?.classList.remove("tab-drop");
          tab?.classList.add("tab-drop");
        }
        for (const name of ["left", "right"]) $(`split-drop-${name}`).classList.toggle("is-over", part === name);
        over = tab;
        side = part;
      };
      const stop = () => {
        mark(null, "");
        markToolDrop(box = null);
        ghost?.remove();
        clearSplitDropState();
        document.body.classList.remove("is-tab-dragging");
        for (const [name, run] of [["pointermove", move], ["pointerup", up], ["pointercancel", stop], ["blur", stop]]) {
          window.removeEventListener(name, run);
        }
        window.removeEventListener("keydown", key, true);
      };
      const leave = () => {
        stop();
        if (!BOOT.moreWindows) return;
        // The last tab takes its window along.
        if (tabEntries() < 2) apiPost("/api/window/move").then((res) => res.dock && dockTabs()).catch(() => {});
        else detachTab(id, { pair, follow: true });
      };
      const key = (ev) => {
        if (ev.key !== "Escape" || !ghost) return;
        ev.preventDefault();
        ev.stopImmediatePropagation();
        stop();
      };
      const move = (ev) => {
        const { clientX: x, clientY: y } = ev;
        if (!(ev.buttons & 1)) return stop();
        if (!ghost) {
          if (Math.hypot(x - down.clientX, y - down.clientY) < 6) return;
          Editor.finishInline();
          strip.setPointerCapture(ev.pointerId);
          document.body.classList.add("is-tab-dragging");
          ghost = document.createElement("div");
          ghost.className = "tab-ghost";
          ghost.textContent = [...(pair ? el.parentElement : el).querySelectorAll(".doc-tab-title")].map((t) => t.textContent.trim()).join("　｜　");
          document.body.append(ghost);
        }
        ghost.style.transform = `translate(${x + 12}px, ${y + 14}px)`;
        const band = bar.getBoundingClientRect();
        const inWindow = x > -pull && y > -pull && x < innerWidth + pull && y < innerHeight + pull;
        out = !inWindow || y > band.bottom + pull;
        markToolDrop(box = id && inWindow ? toolDropAt(x, y) : null);
        if (box) return mark(null, "");
        if (!out) {
          if (state.splitOpen) document.body.classList.remove("is-split-dragging");
          const box = strip.getBoundingClientRect();
          if (x > box.right - 24) strip.scrollLeft += 12;
          if (x < box.left + 24) strip.scrollLeft -= 12;
          const tab = document.elementFromPoint(x, box.top + box.height / 2)?.closest(".doc-tab[data-tab-id]");
          return mark(id && tab && !(pair ? el.parentElement : el).contains(tab) ? tab : null, "");
        }
        // Next to a split on the screen the tab can go into one of its sides. Everywhere else it is a window right away.
        const intoSplit = id && inWindow && state.splitOpen && state.centerView === "reader" && !isLivePair(pair);
        if (!intoSplit) {
          // With the boxes of a tool on the screen the tab may be on its way there. It is a window once it is let go.
          if (inWindow && TAKES_DOCUMENTS.includes(toolInUse()) && state.rightOpen) return mark(null, "");
          return leave();
        }
        document.body.classList.add("is-split-dragging");
        const body = $("reader-split-body").getBoundingClientRect(), right = $("split-pane-host").getBoundingClientRect();
        const inside = x >= body.left && x < body.right && y >= body.top && y < body.bottom;
        mark(null, inside ? (x >= right.left ? "right" : "left") : "");
      };
      const up = async () => {
        const target = over?.dataset.tabId, part = side, dropped = Boolean(ghost), pulled = out, zone = box;
        if (dropped && zone) {
          stop();
          return dropOnTool(zone, pair ? [pair.left, pair.right].filter(Boolean) : [id], id);
        }
        if (dropped && pulled && !part) return leave();
        stop();
        if (part) return handleSplitDropTab(part, id);
        if (target) await reorderTabs(pair ? [pair.left, pair.right].filter(Boolean) : [id], target);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", stop);
      window.addEventListener("blur", stop);
      window.addEventListener("keydown", key, true);
    });
  }

  async function reorderTabs(ids, target) {
    const order = state.tabs.map((t) => t.tab_id);
    const to = order.indexOf(target);
    if (to < 0) return;
    const rest = order.filter((id) => !ids.includes(id));
    // Moved to the right it takes the place after the target, moved to the left the place before it.
    rest.splice(rest.indexOf(target) + (order.indexOf(ids[0]) < to ? 1 : 0), 0, ...ids);
    try {
      await apiPost("/api/tabs/reorder", { order: rest });
      renderDocTabs();
    } catch (err) { toast(err.message, "error"); }
  }

  const tabMemory = (tab) => ({ work: Editor.exportTabDraft(tab), page: tabPages.get(tab), view: tabViews.get(tab) });

  // What came along from the window these tabs were in. Later the page asks for each tab as if it had always been here.
  async function receiveTabs() {
    const { handoff } = await apiPost("/api/window/handoff");
    return handoff && unpackTabs(handoff);
  }

  function unpackTabs(handoff) {
    const { tabs, split } = Editor.unpackWork(handoff);
    for (const [tab, { work, page, view, spread, scan }] of Object.entries(tabs)) {
      if (work) Editor.importTabDraft(tab, work);
      for (const [cache, value] of [[tabPages, page], [tabViews, view], [tabSpreads, spread], [scanChoices, scan]]) {
        if (value) cache.set(tab, value);
      }
    }
    return split;
  }

  async function showSplit({ focus, ...pair }) {
    state.splitPairs.push(pair);
    await restoreSplitPair(focus, pair);
  }

  // This window was let go over the tab bar of another one. Everything in it goes there, and the window closes.
  let started = Promise.resolve(), docking = false;
  async function dockTabs() {
    if (docking) return;
    docking = true;
    try {
      await started;
      while (workspace.isBusy()) await new Promise((done) => setTimeout(done, 200));
      const pair = splitGroups()[0] || null;
      const ids = tabEntries() !== 1 ? [] : pair ? [pair.left, pair.right].filter(Boolean) : [state.tabs[0].tab_id];
      if (tabEntries() !== 1) throw new Error("這個視窗已有其他分頁，請拖曳要移動的那個分頁。");
      const handoff = packTabs(ids, pair);
      setLoading(true, "正在移到另一個視窗…");
      await apiPost("/api/window/dock", { tabs: ids, handoff });
    } catch (err) {
      setLoading(false);
      await apiPost("/api/window/dock", { cancel: true }).catch(() => {});
      toast(err.message, "error");
    } finally {
      docking = false;
    }
  }

  // Tabs that were let go over the tab bar of this window
  let receiving = false;
  async function takeArrivals() {
    if (receiving || workspace.isBusy() || document.querySelector("dialog[open], .modal-backdrop:not(.hidden)")) return;
    receiving = true;
    try {
      Editor.finishInline();
      const { arrivals } = await apiPost("/api/window/arrivals");
      for (const { tabs: ids, handoff, x } of arrivals) {
        const split = unpackTabs(handoff);
        // They go to the place in the tab bar where they were let go.
        const at = x / devicePixelRatio;
        const next = [...document.querySelectorAll("#doc-tabs-strip > *:not(.compare-tab)")].find((el) => {
          const box = el.getBoundingClientRect();
          return at < box.left + box.width / 2;
        });
        const before = next && (next.dataset.tabId || next.querySelector("[data-tab-id]")?.dataset.tabId);
        const order = state.tabs.map((t) => t.tab_id).filter((id) => !ids.includes(id));
        order.splice(before ? order.indexOf(before) : order.length, 0, ...ids);
        if (ids.length) await apiPost("/api/tabs/reorder", { order });
        if (split) await showSplit(split);
        else await switchDocTab(ids[0]);
      }
    } catch (err) {
      toast(err.message, "error");
    } finally {
      receiving = false;
    }
  }

  // Settings and the merge list belong to all windows.
  let settingsSeen = 0, quietSeen = 0;
  async function syncWindows(focused) {
    try {
      const { preferences, theme, merge_queue: queue } = await apiPost("/api/window/shared", { focused });
      if (JSON.stringify(queue.items) !== JSON.stringify(state.mergeQueue.items)) applyMergeQueue(queue);
      if (focused) return;
      const prev = { ...state.advanced };
      Object.assign(prefs, preferences);
      state.advanced = savedAdvanced();
      applyAdvancedRuntime({ prev });
      syncCloseConfirmCheckbox();
      if (theme !== Anim.getStoredThemeMode()) Anim.applyTheme(theme);
      syncThemeControls();
      window.dispatchEvent(new Event("foldpdf-settings"));
    } catch { /* Asked again the next time */ }
  }

  function bindDocTab(el, id, strip) {
    el.addEventListener("contextmenu", ev => {
      ev.preventDefault();
      Editor.finishInline();
      const tabInfo = (state.tabs || []).find(t => t.tab_id === id);
      const pair = splitGroups().find((p) => p.left === id || p.right === id);
      const items = [];
      if (pair) {
        if (isLivePair(pair)) items.push(
          { ico: "⇄", label: "左右互換", disabled: !state.splitTabId || !state.doc.has_document, action: () => swapSplitPanes() },
        );
        items.push({ ico: "◫", label: "解除分割", action: () => dissolvePair(pair, id) });
      } else items.push(...splitEntries(tabInfo));
      if (BOOT.moreWindows) items.push(
        { ico: "⧉", label: pair ? "整組移到新視窗" : "移到新視窗", disabled: tabEntries() < 2, action: () => detachTab(id) },
      );
      items.push(
        { ico: "✕", label: "關閉", action: () => requestCloseDocTab(id) },
        { ico: "⊟", label: "關閉其他分頁", disabled: state.tabs.length < 2,
          action: () => workspace.requestExit(true, null, id) },
        { ico: "↶", label: "還原關閉的分頁", disabled: !closedTabs.length, action: reopenTab },
      );
      showContextMenu(ev, el.querySelector(".doc-tab-title").textContent, items);
    });
    el.addEventListener("mousedown", ev => {
      if (ev.button === 1) ev.preventDefault();
    });
    el.addEventListener("auxclick", ev => {
      if (ev.button !== 1) return;
      ev.preventDefault();
      Editor.finishInline();
      requestCloseDocTab(id);
    });
    bindTabDrag(el, id, strip);
    // Pages dragged onto a tab are copied into its document.
    el.addEventListener("dragover", ev => {
      if (!draggedPages() || !ev.dataTransfer.types.includes(pageDragType) || id === draggedPages().expected_tab_id) return;
      ev.dataTransfer.dropEffect = "copy";
      ev.preventDefault();
      el.classList.add("tab-drop");
      const box = strip.getBoundingClientRect();
      if (ev.clientX > box.right - 24) strip.scrollLeft += 12;
      if (ev.clientX < box.left + 24) strip.scrollLeft -= 12;
    });
    el.addEventListener("dragleave", () => el.classList.remove("tab-drop"));
    el.addEventListener("drop", async ev => {
      el.classList.remove("tab-drop");
      if (!draggedPages() || !ev.dataTransfer.types.includes(pageDragType)) return;
      ev.preventDefault();
      if (pageDrag) return copyPagesToTab(id, pageDrag);
      return getSplitChild().copyDraggedPages(id);
    });
  }

  function updateTabArrows() {
    const strip = $("doc-tabs-strip");
    $("tab-scroll-left").disabled = strip.scrollLeft < 1;
    $("tab-scroll-right").disabled = strip.scrollLeft + strip.clientWidth >= strip.scrollWidth - 1;
  }

  function layoutTabs(reveal = true, previousLeft = $("doc-tabs-strip").scrollLeft) {
    const strip = $("doc-tabs-strip");
    const arrows = [$("tab-scroll-left"), $("tab-scroll-right")];
    $("tab-search-button").classList.toggle("hidden", state.tabs.length < 2);
    // Measure with both arrows removed so they disappear as soon as all tabs fit.
    arrows.forEach(btn => btn.classList.add("hidden"));
    if (strip.scrollWidth > strip.clientWidth) arrows.forEach(btn => btn.classList.remove("hidden"));
    strip.scrollLeft = previousLeft;
    if (reveal) strip.querySelector(".active")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    updateTabArrows();
  }

  // Tabs in the order of the tab strip. A split pair counts as one entry with two documents.
  function tabGroups() {
    const pairs = splitGroups();
    const byId = new Map(state.tabs.map((tab) => [tab.tab_id, tab]));
    const groups = [], placed = new Set();
    for (const tab of state.tabs) {
      const pair = pairs.find((p) => p.left === tab.tab_id || p.right === tab.tab_id);
      if (!pair) groups.push([tab]);
      else if (!placed.has(pair)) {
        placed.add(pair);
        groups.push([pair.left, pair.right].map((id) => byId.get(id)).filter(Boolean));
      }
    }
    return groups;
  }

  function currentTabId() {
    return state.splitOpen && (state.splitFocusedSide === "right" || !state.doc.has_document) && state.splitTabId || state.activeTabId;
  }

  function renderTabResults() {
    const list = $("tab-results"), query = $("tab-query").value.trim().toLowerCase();
    list.replaceChildren();
    const matches = (tab) => tab.doc_name.toLowerCase().includes(query);
    const order = tabGroups().flat();
    const addRow = (tab, box) => {
      const index = order.indexOf(tab);
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("aria-current", String(tab.tab_id === currentTabId()));
      // Enter opens the document that was searched for, not the one shown beside it.
      if (!matches(tab)) button.dataset.companion = "true";
      const child = tab.tab_id === state.splitTabId ? state.splitChildState : null;
      const dirty = tab.dirty || Editor?.unsaved(tab.tab_id) || child?.dirty || child?.pending;
      button.innerHTML = '<small></small><span></span><small></small>';
      button.firstChild.textContent = index + 1;
      button.querySelector("span").textContent = tab.doc_name;
      button.lastChild.textContent = (dirty ? "未儲存 · " : "") + tab.page_count + " 頁";
      button.onclick = () => {
        $("tab-search").close();
        if (tab.active && !waitingPair(tab.tab_id) && !state.splitOpen && ["reader", "organize"].includes(state.centerView)) layoutTabs();
        else inTurn(() => switchDocTab(tab.tab_id));
      };
      box.appendChild(button);
    };
    for (const group of tabGroups()) {
      if (!group.some(matches)) continue;
      let box = list;
      if (group.length > 1) {
        box = document.createElement("div");
        box.className = "tab-result-pair";
        box.setAttribute("role", "group");
        box.setAttribute("aria-label", "分割檢視");
        box.innerHTML = "<small>分割檢視</small>";
        list.appendChild(box);
      }
      group.forEach((tab) => addRow(tab, box));
    }
    if (!list.childElementCount) list.innerHTML = "<p>找不到相符的分頁</p>";
    list.scrollTop = 0;
  }

  function openTabSearch() {
    if (state.tabs.length < 2) return;
    Editor.finishInline();
    const dialog = $("tab-search");
    $("tab-query").value = "";
    renderTabResults();
    dialog.showModal();
    const right = $("tab-search-button").getBoundingClientRect().right;
    dialog.style.left = Math.max(6, right - dialog.offsetWidth) + "px";
    $("tab-query").focus();
  }

  function bindTabNavigation() {
    const strip = $("doc-tabs-strip"), dialog = $("tab-search"), input = $("tab-query");
    strip.addEventListener("scroll", updateTabArrows, { passive: true });
    strip.addEventListener("wheel", ev => {
      if (ev.ctrlKey || strip.scrollWidth <= strip.clientWidth) return;
      const delta = Math.abs(ev.deltaX) > Math.abs(ev.deltaY) ? ev.deltaX : ev.deltaY;
      ev.preventDefault();
      strip.scrollLeft += delta * (ev.deltaMode === 1 ? 24 : ev.deltaMode === 2 ? strip.clientWidth : 1);
    }, { passive: false });
    const move = dir => strip.scrollBy({ left: dir * Math.max(116, strip.clientWidth * .75) });
    $("tab-scroll-left").onclick = () => move(-1);
    $("tab-scroll-right").onclick = () => move(1);
    $("tab-search-button").onclick = openTabSearch;
    $("tab-search-close").onclick = () => dialog.close();
    dialog.addEventListener("click", ev => {
      if (ev.target !== dialog) return;
      const { left, right, top, bottom } = dialog.getBoundingClientRect();
      if (ev.clientX < left || ev.clientX > right || ev.clientY < top || ev.clientY > bottom) dialog.close();
    });
    input.oninput = renderTabResults;
    dialog.addEventListener("keydown", ev => {
      if (ev.isComposing) return;
      const buttons = [...$("tab-results").querySelectorAll("button")];
      if (ev.key === "Enter" && ev.target === input) {
        ev.preventDefault();
        (buttons.find((button) => !button.dataset.companion) || buttons[0])?.click();
      } else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        const index = buttons.indexOf(ev.target);
        const next = ev.key === "ArrowDown" ? index + 1 : (index < 0 ? buttons.length : index) - 1;
        (buttons[next] || input).focus();
      }
    });
    dialog.addEventListener("close", () => {
      input.value = "";
      $("tab-results").replaceChildren();
    });
    window.addEventListener("resize", () => {
      if (dialog.open) dialog.close();
      layoutTabs();
    });
  }

  // Every split in the tab bar. The one on the screen follows what is shown, and a document belongs to one split only.
  function splitGroups() {
    if (IS_SPLIT_PANE) return [];
    const valid = new Set((state.tabs || []).map((t) => t.tab_id));
    if (state.splitOpen) {
      const left = state.doc.has_document && valid.has(state.activeTabId) ? state.activeTabId : "";
      const right = valid.has(state.splitTabId) && state.splitTabId !== left ? state.splitTabId : "";
      if (!state.splitPairs.includes(state.splitPair)) state.splitPairs.push(state.splitPair = {});
      Object.assign(state.splitPair, { left, right });
      for (const pair of state.splitPairs) {
        if (pair === state.splitPair) continue;
        const taken = ["left", "right"].filter((side) => pair[side] && [left, right].includes(pair[side]));
        for (const side of taken) pair[side] = "";
        if (taken.length && !pair.left && !pair.right) forgetPair(pair);
      }
    }
    // An empty side is kept as well, so a split waits unchanged until something is put into it.
    // Without one of its documents a split that is not on the screen ends, and the other document gets its own tab.
    for (const pair of [...state.splitPairs]) {
      if (!isLivePair(pair) && [pair.left, pair.right].some((id) => id && !valid.has(id))) forgetPair(pair);
    }
    return [...state.splitPairs];
  }

  function isLivePair(pair) {
    return Boolean(state.splitOpen && pair && pair === state.splitPair);
  }

  function forgetPair(pair) {
    state.splitPairs = state.splitPairs.filter((p) => p !== pair);
    if (state.splitPair === pair) state.splitPair = null;
  }

  // The split that is waiting in the tab bar with this document
  function waitingPair(tabId) {
    return (tabId && splitGroups().find((p) => !isLivePair(p) && (p.left === tabId || p.right === tabId))) || null;
  }

  function renderDocTabs() {
    const strip = $("doc-tabs-strip");
    if (!strip) return;
    const previousLeft = strip.scrollLeft;
    const before = strip.querySelector(".active")?.dataset.tabId;
    strip.innerHTML = "";
    const inDocView = state.centerView === "reader" || state.centerView === "organize";
    const tabsById = new Map((state.tabs || []).map((t) => [t.tab_id, t]));
    const pairs = splitGroups();
    // Nothing can bring the split back any more, so its hidden right document must not stay in memory.
    if (!IS_SPLIT_PANE && !state.splitPair && $("split-pane-host").classList.contains("is-parked")) unloadSplitPane();

    const makeSplitHalf = (pair, tab, side, groupActive) => {
      const el = document.createElement("div");
      const isFocused = Boolean(groupActive && state.splitFocusedSide === side);
      const isPlaceholder = !tab;
      el.className = `doc-tab split-half split-half-${side}${isFocused ? " is-focused" : ""}${isPlaceholder ? " is-placeholder" : ""}`;
      el.setAttribute("role", "tab");
      if (tab) {
        el.dataset.tabId = tab.tab_id;
        bindDocTab(el, tab.tab_id, strip);
        el.title = `${tab.doc_name}（${tab.page_count} 頁）· ${side === "left" ? "左側分割" : "右側分割"}`;
        const isDirty = tab.dirty || hasUnapplied(tab.tab_id) || Editor?.unsaved(tab.tab_id) ||
          (side === "right" && isLivePair(pair) && state.splitTabId === tab.tab_id && (state.splitChildState?.dirty || state.splitChildState?.pending));
        el.innerHTML = `
          <span class="dirty-dot ${isDirty ? "" : "hidden"}" title="有尚未儲存的編輯，儲存後就會消失"></span>
          <span class="doc-tab-title">${escapeHtml(tab.doc_name)}</span>
          <button class="tab-close" type="button" title="關閉此分頁">✕</button>
        `;
        el.addEventListener("click", async (ev) => {
          if (ev.target.classList.contains("tab-close")) return;
          await inTurn(() => restoreSplitPair(side, pair));
        });
        el.querySelector(".tab-close").addEventListener("click", (ev) => {
          ev.stopPropagation();
          requestCloseDocTab(tab.tab_id);
        });
      } else {
        const label = side === "left" ? "＋ 選擇左側…" : "＋ 選擇右側…";
        el.title = !groupActive ? "回到分割畫面" : side === "left" ? "點此挑選左側 PDF" : "點此挑選右側 PDF";
        el.innerHTML = `
          <span class="doc-tab-title">${label}</span>
          <button class="tab-close" type="button" title="關閉分割檢視">✕</button>
        `;
        bindTabDrag(el, pair.left || pair.right, strip, pair);
        el.addEventListener("contextmenu", (ev) => {
          ev.preventDefault();
          const items = [{ ico: "◫", label: "解除分割", action: () => dissolvePair(pair) }];
          if (BOOT.moreWindows) items.push(
            { ico: "⧉", label: "整組移到新視窗", disabled: tabEntries() < 2, action: () => detachTab("", { pair }) },
          );
          showContextMenu(ev, "分割畫面", items);
        });
        el.addEventListener("click", (ev) => {
          if (ev.target.classList.contains("tab-close")) return;
          if (!isLivePair(pair)) return inTurn(() => restoreSplitPair(side, pair));
          // From Home and other pages a tab first brings its view back. Only there does it ask for a file.
          const away = !showsBothSplitDocuments();
          if (away) setCenterView("reader");
          setSplitFocus(side);
          if (away) return;
          if (side === "right") openFileInSplitPane();
          else openFileInLeftPane();
        });
        el.querySelector(".tab-close").addEventListener("click", (ev) => {
          ev.stopPropagation();
          dissolvePair(pair);
        });
      }
      return el;
    };

    const appendSplitGroup = (pair) => {
      const leftTab = pair.left ? tabsById.get(pair.left) || null : null;
      const rightTab = pair.right ? tabsById.get(pair.right) || null : null;
      const groupActive = Boolean(isLivePair(pair) && inDocView);
      const group = document.createElement("div");
      group.className = "doc-tab-split-group" + (groupActive ? " active" : "");
      group.dataset.splitPair = `${pair.left || ""}|${pair.right || ""}`;
      const sep = document.createElement("span");
      sep.className = "split-tab-sep";
      group.appendChild(makeSplitHalf(pair, leftTab, "left", groupActive));
      group.appendChild(sep);
      group.appendChild(makeSplitHalf(pair, rightTab, "right", groupActive));
      strip.appendChild(group);
    };

    const rendered = new Set();
    (state.tabs || []).forEach((tab) => {
      const pair = pairs.find((p) => p.left === tab.tab_id || p.right === tab.tab_id);
      if (pair) {
        if (!rendered.has(pair)) appendSplitGroup(pair);
        rendered.add(pair);
        return;
      }
      const el = document.createElement("div");
      const isAct = Boolean(tab.active) && inDocView && !state.splitOpen;
      el.className = "doc-tab" + (isAct ? " active" : "");
      el.dataset.tabId = tab.tab_id;
      bindDocTab(el, tab.tab_id, strip);
      el.setAttribute("role", "tab");
      el.title = `${tab.doc_name}（${tab.page_count} 頁）`;
      el.innerHTML = `
        <span class="dirty-dot ${tab.dirty || hasUnapplied(tab.tab_id) || Editor?.unsaved(tab.tab_id) ? "" : "hidden"}" title="有尚未儲存的編輯，儲存後就會消失"></span>
        <span class="doc-tab-title">${escapeHtml(tab.doc_name)}</span>
        <button class="tab-close" type="button" title="關閉此分頁">✕</button>
      `;
      el.addEventListener("click", (ev) => {
        if (ev.target.classList.contains("tab-close")) return;
        inTurn(() => {
          const shown = tab.tab_id === state.activeTabId && !state.splitOpen && ["reader", "organize"].includes(state.centerView);
          return shown ? null : switchDocTab(tab.tab_id);
        });
      });
      el.querySelector(".tab-close").addEventListener("click", (ev) => {
        ev.stopPropagation();
        requestCloseDocTab(tab.tab_id);
      });
      strip.appendChild(el);
    });
    pairs.filter((pair) => !rendered.has(pair)).forEach(appendSplitGroup);
    if (!IS_SPLIT_PANE && compareState.result) strip.appendChild(compareTab());

    layoutTabs(before !== strip.querySelector(".active")?.dataset.tabId, previousLeft);
    syncDrawerTarget();
    renderSplitChoices();
    if (state.activeDrawer === "compare") refreshCompareSources();
    if ($("tab-search").open) {
      if (state.tabs.length < 2) $("tab-search").close();
      else renderTabResults();
    }
  }

  // The result of a comparison stays open like a document until it is closed.
  function compareTab() {
    const el = document.createElement("div"), { old_name: before, new_name: after } = compareState.result;
    el.className = "doc-tab compare-tab" + (state.centerView === "compare" ? " active" : "");
    el.setAttribute("role", "tab");
    el.title = `比對結果：${before} 與 ${after}`;
    el.innerHTML = `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h6v14H4zM14 5h6v14h-6zM10 12h4"/></svg>
      <span class="doc-tab-title">比對：${escapeHtml(before)} ↔ ${escapeHtml(after)}</span>
      <button class="tab-close" type="button" title="結束比對">✕</button>`;
    el.addEventListener("click", () => { if (state.centerView !== "compare") setCenterView("compare"); });
    el.querySelector(".tab-close").addEventListener("click", (ev) => {
      ev.stopPropagation();
      exitCompareMode();
    });
    return el;
  }

  async function restoreSplitPair(focusSide = "left", pair = state.splitPair) {
    if (IS_SPLIT_PANE || !pair) return;
    if (isLivePair(pair)) {
      if (!showsBothSplitDocuments()) setCenterView("reader");
      return setSplitFocus(focusSide);
    }
    // Another split stays in the tab bar. Its sides are read before anything changes on the screen.
    if (state.splitOpen) closeSplitView({ preservePair: true, stayInReader: true, skipRender: true });
    const { left, right } = pair;
    if (!left) await emptyLeftSide();
    else if (left !== state.activeTabId) await switchDocTab(left, { fromSplitDrop: true });
    openSplitView(right, focusSide, pair);
  }

  // Both documents go on in tabs next to each other, where the split was. Their old places can be far apart, and then
  // one of them seemed to be gone. The document that was used last stays on the screen.
  function dissolvePair(pair, used = "") {
    return inTurn(() => takeApart(pair, used));
  }

  async function takeApart(pair, used) {
    const live = isLivePair(pair), ids = [pair.left, pair.right].filter(Boolean);
    const show = used || pair[state.splitFocusedSide] || ids[0];
    const mode = Editor.getMode(), placement = mode && Editor.placement();
    if (live) closeSplitView({ stayInReader: ids.length > 0, skipRender: ids.length > 0 });
    else forgetPair(pair);
    if (ids.length > 1) {
      const order = state.tabs.map((t) => t.tab_id), rest = order.filter((id) => !ids.includes(id));
      rest.splice(Math.min(...ids.map((id) => order.indexOf(id))), 0, ...ids);
      try { await apiPost("/api/tabs/reorder", { order: rest }); }
      catch (err) { toast(err.message, "error"); }
    }
    if (live && show && show !== state.activeTabId) {
      await switchDocTab(show, { solo: true });
      if (mode && state.activeTabId === show) Editor.mirrorMode(mode, placement);  // The tool stays in the hand.
      return;
    }
    renderDocTabs();
    if (live && ids.length) {
      syncSharedActionBar();
      if (state.centerView === "reader") renderMainPreview(false, { scrollToCurrent: true });
    }
  }

  // A further split with this document on the left, or an empty one. The split on the screen stays in the tab bar.
  function startSplit(tabId = "") {
    return inTurn(() => putIntoSplit(tabId));
  }

  async function putIntoSplit(tabId) {
    try {
      if (state.splitOpen) closeSplitView({ preservePair: true, stayInReader: true, skipRender: true });
      if (!tabId) await emptyLeftSide();
      else if (tabId !== state.activeTabId || !state.doc.has_document) await switchDocTab(tabId, { fromSplitDrop: true });
      openSplitView("", tabId ? "right" : "left");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // Paired documents always come back together, whichever way they are reached.
  async function restoreActivePair() {
    const pair = state.splitOpen ? null : waitingPair(state.activeTabId);
    if (pair) await restoreSplitPair(pair.left === state.activeTabId ? "left" : "right", pair);
  }

  // solo shows one document without its split partner, for jobs that work through the tabs one by one.
  let tabSwitch = Promise.resolve();  // The switch in progress, for actions that need the new document

  // A click on a tab can come while the server still works on the one before. Each waits for its turn: an answer that
  // came late would bring back a document that has been left, or put a tab into a split it does not belong to.
  let tabJobs = Promise.resolve();
  function inTurn(job) {
    const run = tabJobs.then(job);
    tabJobs = run.catch(() => {});
    return run;
  }

  // Every tab that was clicked before now has had its turn.
  async function tabsSettled() {
    await tabJobs;
    await tabSwitch;
  }

  function switchDocTab(tabId, options) {
    const run = runTabSwitch(tabId, options);
    tabSwitch = run.catch(() => {});
    return run;
  }

  async function runTabSwitch(tabId, { fromSwap = false, fromSplitDrop = false, solo = false } = {}) {
    const waiting = !fromSwap && !fromSplitDrop && !solo && waitingPair(tabId);
    if (waiting) return restoreSplitPair(waiting.left === tabId ? "left" : "right", waiting);
    if (!fromSwap && !fromSplitDrop && !IS_SPLIT_PANE && state.splitOpen) {
      if (tabId && tabId === state.splitTabId) {
        if (!showsBothSplitDocuments()) setCenterView("reader");
        setSplitFocus("right");
        return;
      }
      if (tabId && tabId === state.activeTabId) {
        if (!showsBothSplitDocuments()) setCenterView("reader");
        setSplitFocus("left");
        return;
      }
      // Clicking a normal tab outside the split pair preserves the paired pill in the tab bar (Chrome Split View style)
      closeSplitView({ preservePair: true, stayInReader: true });
    }
    await turnsSettled();  // Turns still to come belong to the document that is left now.
    const mutateLeft = Boolean(fromSwap || fromSplitDrop);
    if (mutateLeft) state.splitMutatingLeft = true;
    try {
      const res = await apiPost("/api/tabs/switch", { tab_id: tabId });
      state.selectedUids.clear();
      state.currentUid = null;
      hidePreviewBanner();
      applyDocState(res.document, { animateOpen: false, switchToReader: true });
    } catch (err) {
      toast(err.message, "error");
    } finally {
      if (mutateLeft) state.splitMutatingLeft = false;
    }
  }

  // The pane's own ✕ empties that side and leaves the other document and the split untouched.
  async function closeSplitPaneDoc(tabId, cleanRevision) {
    const side = tabId === state.splitTabId ? "right" : "left";
    try {
      const res = await apiPost("/api/tabs/close", {
        tab_id: tabId, clean_revision: cleanRevision, keep_slot: side === "left",
      });
      if (side === "right") {
        closeRightTools();
        state.splitTabId = "";
        state.splitChildState = null;
        syncSplitSelector();
        syncSplitView();
        renderDocTabs();
      } else {
        state.selectedUids.clear();
        state.currentUid = null;
        state.docFromMerge = false;
        hidePreviewBanner();
        applyDocState(res.document);
      }
      const otherOpen = side === "right" ? state.doc.has_document : Boolean(state.splitTabId);
      setSplitFocus(otherOpen === (side === "right") ? "left" : "right");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function closeDocTab(tabId, cleanRevision, { keepSplit = false } = {}) {
    if (keepSplit && !IS_SPLIT_PANE && state.splitOpen && tabId && [state.splitTabId, state.activeTabId].includes(tabId)) {
      await closeSplitPaneDoc(tabId, cleanRevision);
      return;
    }
    const closingRightSplit = !IS_SPLIT_PANE && state.splitOpen && tabId && tabId === state.splitTabId;
    const closingLeftSplit = !IS_SPLIT_PANE && state.splitOpen && tabId && tabId === state.activeTabId;
    const savedRightTabId = closingLeftSplit ? state.splitTabId : "";
    const waiting = waitingPair(tabId);
    if (waiting) forgetPair(waiting);
    if (closingRightSplit || closingLeftSplit) {
      closeSplitView({ stayInReader: true });
    }
    const viewed = state.centerView;
    try {
      const res = await apiPost("/api/tabs/close", { tab_id: tabId, clean_revision: cleanRevision });
      const wentHome = state.centerView === "home" && viewed !== "home";  // While the tab was being closed
      state.selectedUids.clear();
      state.currentUid = null;
      hidePreviewBanner();
      if (!res.document.has_document) {
        state.docFromMerge = false;
      }
      if (savedRightTabId && (state.tabs || []).some((t) => t.tab_id === savedRightTabId) && state.activeTabId !== savedRightTabId) {
        await switchDocTab(savedRightTabId, { fromSplitDrop: true });
        return;
      }
      applyDocState(res.document, { switchToReader: res.document.has_document && !wentHome });
      if (!res.document.has_document) setCenterView("home");
      else if (!wentHome) await restoreActivePair();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function setCenterView(viewName) {
    if (viewName === "organize" && !state.doc.has_document && !hasRightDocument()) {
      viewName = "home";
    } else if (viewName === "reader" && !state.doc.has_document && !state.splitOpen) {
      viewName = "home";
    }
    if (viewName === "organize" && scanFix?.unapplied()) scanFix.run();  // The small pages show the document itself
    if (viewName === "home") workspace.recent();
    if (viewName === "organize" || viewName === "compare" || viewName === "batch") {
      Editor?.finishInline();
      hidePreviewBanner();
      state.readerObserver?.disconnect();
    }
    if (state.centerView === "batch" && viewName !== "batch") batchCenter?.onClosed();
    const compared = state.centerView === "compare";
    state.centerView = viewName;
    if (viewName !== "reader") beforeView?.end({ redraw: false });
    ["home", "tools", "reader", "organize", "compare", "batch"].forEach((v) => {
      $(`stage-${v}`)?.classList.toggle("active", v === viewName);
    });
    $("tab-home").classList.toggle("active", viewName === "home");
    $("tab-tools").classList.toggle("active", viewName === "tools");
    $("btn-toggle-organize").classList.toggle("is-active", viewName === "organize");
    syncSplitView();
    if (IS_SPLIT_PANE) window.parent?.__foldpdfSplitHost?.onChildView?.(splitPinnedTabId, viewName);
    renderDocTabs();
    // Views without the right document control the left one, so the shared toolbar follows what is on screen.
    if (!IS_SPLIT_PANE && (state.splitOpen || compared || viewName === "compare")) syncSharedActionBar();
    if (viewName === "compare") sizeComparePages();

    if (viewName !== "batch" && state.activeDrawer === "batch") openRightDrawer(null);
    if (viewName === "reader") {
      renderThumbnails();
      renderMainPreview(false, { scrollToCurrent: true });
    }
    if (viewName === "organize") {
      renderOrganizeGrid();
      focusCard(state.currentUid);
    }
  }

  // Repeated rotations and undo should not cover the next thumbnail.
  function pageFeedback(message) {
    if (state.centerView !== "organize") return toast(message);
    $("organize-feedback")?.remove();
    toast(message, "success").id = "organize-feedback";
  }

  function showPreviewBanner(message, feedbackKind = null, feedbackMsg = null) {
    if (state.centerView === "organize") return pageFeedback(message);
    $("preview-banner-text").textContent = message;
    $("preview-banner").classList.remove("hidden");
    setBannerButtons();
    $("banner-btn-undo").disabled = !state.doc.can_undo;
    if (Anim && feedbackKind) {
      Anim.showFeedback(feedbackKind, feedbackMsg || message);
    }
  }

  // Saving and printing are in the toolbar right above. The banner has only what belongs to its message.
  function setBannerButtons(about = "") {
    $("banner-btn-undo").classList.toggle("hidden", about !== "");
  }

  // In a split it speaks of one of two documents, so it goes above the pages of that one, below its row of tools.
  function placePreviewBanner() {
    if (IS_SPLIT_PANE || state.splitOpen) $("reader-scroll").before($("preview-banner"));
    else $("center-stage").prepend($("preview-banner"));
  }

  function hidePreviewBanner() {
    $("preview-banner").classList.add("hidden");
  }

  function switchLeftTab(tabName) {
    state.leftTab = tabName;
    pagePanel.querySelectorAll("[data-left-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.leftTab === tabName);
    });
    $("thumb-list").classList.toggle("hidden", tabName !== "thumbs");
    const bmToolbar = $("bookmark-toolbar");
    if (bmToolbar) bmToolbar.classList.toggle("hidden", tabName !== "bookmarks");
    $("bookmark-list").classList.toggle("hidden", tabName !== "bookmarks");
    if (IS_SPLIT_PANE) window.parent?.__foldpdfSplitHost?.onPanelTab?.(tabName);
  }

  // --- What the author allows ---
  const allows = (change) => state.doc.limits?.[change] !== false;

  // Reading goes on without the password. Only a change asks for it.
  function askUnlock(then = null, otherwise = null) {
    const tabId = state.activeTabId;
    askPassword(async (password) => {
      if (state.activeTabId !== tabId) return otherwise?.();
      try {
        const res = await apiPost("/api/doc/unlock", { expected_tab_id: tabId, password });
        if (state.activeTabId !== tabId) return otherwise?.();
        applyDocState(res.document);
        toast("可以修改了。儲存時會保留原本的限制。", "success");
      } catch (err) {
        toast(err.message, "error");
        return askUnlock(then, otherwise);
      }
      then?.();
    }, "", { onCancel: otherwise, title: "這份文件禁止修改", text: `要修改「${state.doc.doc_name}」，請輸入作者設定的權限密碼。沒有密碼仍可閱讀。`, ok: "開始修改" });
  }

  const noticesClosed = new Set();
  function syncDocNotice() {
    const { limits, signatures, has_document: open } = state.doc, locked = limits?.modify === false;
    const may = !locked ? "" : limits.annotate ? "可以加註解與填寫表單。" : limits.form ? "可以填寫表單。" : "";
    $("doc-notice").hidden = !open || !(locked || signatures) || noticesClosed.has(state.activeTabId);
    $("doc-notice-text").textContent = (locked ? "這份文件禁止修改。" + may : "") + (signatures ? "這份文件有電子簽章，修改並儲存後簽章會失效。" : "");
    $("doc-notice-icon").setAttribute("d", locked ? "M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3" : "M4 20h16M5 15c3-8 6-11 8-9s-3 8-2 9 3-3 4-3 0 3 4 2");
    $("btn-doc-unlock").hidden = !locked;
  }

  function askPassword(onSubmit, path = "", { title = "此 PDF 受密碼保護", text = "", ok = "確認開啟", onCancel = null } = {}) {
    state.pendingPasswordCancel?.();  // Another question takes its place.
    state.pendingPasswordCancel = onCancel;
    const name = path.split(/[\\/]/).pop();
    $("password-title").textContent = title;
    $("btn-pw-submit").textContent = ok;
    $("password-file").textContent = text || (name ? `請輸入「${name}」的開啟密碼` : "請輸入開啟密碼以解鎖文件");
    state.pendingPasswordCallback = onSubmit;
    $("modal-password-input").value = "";
    $("password-modal").classList.remove("hidden");
    setTimeout(() => $("modal-password-input").focus(), 40);
  }

  function closePasswordModal() {
    $("password-modal").classList.add("hidden");
    $("modal-password-input").value = "";
    state.pendingPasswordCallback = null;
    state.pendingPasswordCancel = null;
  }

  function cancelPassword() {
    const cancelled = state.pendingPasswordCancel;
    closePasswordModal();
    cancelled?.();
  }

  // --- Document Rendering, Zoom & Organize Grid ---
  function pageRenderUrl(uid, scale, rotation) {
    // Files opened from Explorer change the active tab before this window knows, so say whose page it is.
    const tab = IS_SPLIT_PANE ? splitPinnedTabId : state.activeTabId;
    const tabParam = tab ? `&tab=${encodeURIComponent(tab)}` : "";
    return `/api/doc/page/${encodeURIComponent(uid)}/render?scale=${scale}&rot=${rotation}&token=${encodeURIComponent(BOOT.token)}${tabParam}`;
  }

  // "in" and "out" go to the next full 10%, so every step shows a round number.
  function setZoom(value) {
    if (comparing()) return setCompareZoom(value);
    if (!state.doc.has_document) return;
    if (value === "fit-width" || value === "fit-page") {
      state.zoomMode = value;
    } else {
      const now = Math.round(state.zoom * 100);
      const percent = value === "in" ? Math.floor(now / 10 + 1) * 10 : value === "out" ? Math.ceil(now / 10 - 1) * 10 : Number(value);
      if (!Number.isFinite(percent)) return;
      state.zoomMode = "custom";
      state.zoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, percent)) / 100;
    }
    renderMainPreview(false, { scrollToCurrent: true });
  }

  function zoomInfo() {
    if (comparing()) {
      const percent = Math.round(compareZoom(compareState.result.pages[compareState.pageIndex]) * 100);
      return { value: compareState.zoomMode === "custom" ? String(percent) : compareState.zoomMode, percent, open: true };
    }
    const percent = Math.round(state.zoom * 100);
    return { value: state.zoomMode === "custom" ? String(percent) : state.zoomMode, percent, open: Boolean(state.doc.has_document) };
  }

  // The list keeps its usual steps and also contains the exact current percentage.
  function showZoomValue(value) {
    const select = $("zoom-select");
    select.querySelector("[data-exact]")?.remove();
    if (![...select.options].some((opt) => opt.value === String(value))) {
      const exact = new Option(`${value}%`, value);
      exact.dataset.exact = "1";
      select.add(exact, [...select.options].find((opt) => Number(opt.value) > Number(value)) || null);
    }
    select.value = String(value);
  }

  // In split view the control belongs to the pane in use, like the rest of the toolbar.
  let zoomTimer = 0;
  function syncZoomControl() {
    const right = !IS_SPLIT_PANE && isRightPaneActive();
    const info = !right ? zoomInfo() : state.splitTabId && state.splitChildState?.zoom || { value: "fit-width", percent: 100, open: false };
    const slider = $("zoom-slider");
    slider.disabled = $("zoom-select").disabled = !info.open;
    $("btn-zoom-out").disabled = !info.open || info.percent <= MIN_ZOOM;
    $("btn-zoom-in").disabled = !info.open || info.percent >= MAX_ZOOM;
    if (zoomTimer) return;
    slider.value = String(info.percent);
    slider.setAttribute("aria-valuetext", `${info.percent}%`);
    showZoomValue(info.value);
  }

  function computeEffectiveZoom(page) {
    if (!page) return 1.0;
    const container = $("reader-scroll");
    if (!container || container.clientWidth < 120) return state.zoom;
    const isTwoPage = state.twoPageMode && (state.doc?.page_count || 0) >= 2;
    const availW = isTwoPage
      ? Math.max(180, (container.clientWidth - 48 - 18) / 2)
      : Math.max(240, container.clientWidth - 48);
    const availH = Math.max(240, container.clientHeight - 48);
    // Slides and drawings can be far larger than A4. Fitting must show all of them, so it has its own low limit.
    const fit = (zoom) => Math.max(0.02, Math.min(MAX_ZOOM / 100, zoom));
    if (state.zoomMode === "fit-width") {
      return fit(availW / page.width);
    }
    if (state.zoomMode === "fit-page") {
      return fit(Math.min(availW / page.width, availH / page.height));
    }
    return state.zoom;
  }

  function syncTwoPageUI() {
    const active = Boolean(state.twoPageMode);
    const canSpread = active && (state.doc?.page_count || 0) >= 2;
    const btnTwo = $("btn-two-page");
    const btnCover = $("btn-cover-page");
    if (btnTwo) {
      btnTwo.setAttribute("aria-pressed", String(active));
      btnTwo.title = active ? "雙頁閱讀已開啟（點此切回單頁）" : "雙頁閱讀模式（左右並排）";
    }
    if (btnCover) {
      btnCover.classList.toggle("hidden", !active);
      btnCover.setAttribute("aria-pressed", String(Boolean(state.twoPageCover)));
    }
    const stack = $("reader-pages-stack");
    if (stack) {
      stack.classList.toggle("two-page", canSpread);
      stack.classList.toggle("cover-alone", canSpread && Boolean(state.twoPageCover));
    }
  }

  function syncEditControls() {
    const history = Editor?.historyState();
    const pending = Editor?.unsaved() || 0, unapplied = Boolean(scanFix?.unapplied());
    $("btn-undo").disabled = !history?.canUndo;
    $("btn-redo").disabled = !history?.canRedo;
    $("banner-btn-undo").disabled = $("btn-undo").disabled;
    const crUndoBtn = $("btn-cr-undo");
    // Each of the two takes back its own work, and nothing that was done after it.
    const last = Editor?.nextStep() === "document" && (state.doc.history || []).find((entry) => entry.current)?.label;
    if (crUndoBtn) crUndoBtn.disabled = !/^(裁切頁面邊距|統一頁面為 )/.test(last || "");
    const wmUndoBtn = $("btn-wm-undo");
    if (wmUndoBtn) wmUndoBtn.disabled = last !== "套用浮水印" || !currentWatermarkApplied();
    $("btn-history").disabled = !state.doc.has_document;
    const redactions = Editor?.pending().redactions || 0;
    $("status-save").textContent = redactions ? "待塗黑 " + redactions + " 處" :
      pending || unapplied || state.doc.dirty ? "尚未儲存" : state.doc.untitled ? "空白文件" : "已儲存";
    drawnPages?.sync();
    $("status-save").classList.toggle("unsaved", !!pending || unapplied || state.doc.dirty);
    const current = document.querySelector(`.doc-tab[data-tab-id="${state.activeTabId}"] .dirty-dot`);
    if (current) current.classList.toggle("hidden", !pending && !unapplied && !state.doc.dirty);
    if (IS_SPLIT_PANE && splitPinnedTabId) {
      notifySplitParentState();
    } else if (state.splitOpen && state.splitFocusedSide === "right") {
      syncSharedActionBar();
    }
  }

  async function jumpDocHistory(entry) {
    if (!entry || entry.current || state.busy) return;
    if (!await turnsSettled()) return;
    Editor?.finishInline();
    if (Editor?.pending().redactions) return warnRedactions(Editor.pending().redactions);
    try {
      const res = await apiPost("/api/doc/history/jump", { index: entry.index });
      hidePreviewBanner();
      applyDocState(res.document);
      pageFeedback(`已回復至「${entry.label}」`);
    } catch (err) {
      toast(err.message || "無法回復至該歷史步驟。", "error");
    }
  }

  function renderDocHistory() {
    const section = $("doc-history-section");
    const list = $("doc-history");
    const countEl = $("doc-history-count");
    if (!section || !list) return;
    const entries = Array.isArray(state.doc?.history) ? state.doc.history : [];
    section.classList.toggle("hidden", !state.doc?.has_document || !entries.length);
    if (!entries.length) {
      list.replaceChildren();
      if (countEl) countEl.textContent = "";
      return;
    }
    const changes = Math.max(0, entries.length - 1);
    if (countEl) countEl.textContent = changes ? `共 ${changes} 步變更` : "尚未變更";
    list.replaceChildren();
    let currentIdx = 0;
    entries.forEach((entry, idx) => {
      if (entry.current) currentIdx = idx;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.setAttribute("aria-current", String(Boolean(entry.current)));
      btn.classList.toggle("future", Boolean(entry.future));
      const top = document.createElement("span");
      top.className = "history-row-top";
      const title = document.createElement("span");
      title.textContent = entry.label || "文件狀態";
      top.appendChild(title);
      if (entry.time) {
        const tm = document.createElement("time");
        tm.textContent = entry.time;
        top.appendChild(tm);
      }
      btn.appendChild(top);
      if (entry.detail) {
        const info = document.createElement("small");
        info.textContent = entry.detail;
        btn.appendChild(info);
      }
      btn.addEventListener("click", () => jumpDocHistory(entry));
      list.appendChild(btn);
    });
    const current = list.children[currentIdx];
    if (current?.offsetHeight) list.scrollTop = current.offsetTop - list.clientHeight / 2;
  }

  // What a tool says about its work belongs to the document it was done with, and is gone as soon as another one is open
  // or the step is undone. A file that waits to be saved ("again") is offered once more when its document comes back.
  const results = new Map();  // Box -> { tab, step }
  const resultTab = () => (IS_SPLIT_PANE ? splitPinnedTabId : state.activeTabId);
  function showResult(id, { step = 0 } = {}) {
    results.set(id, { tab: resultTab(), step });
    $(id).classList.remove("hidden");
    syncResults();
  }
  function syncResults() {
    const { has_document: open, history = [], history_index: now } = state.doc;
    for (const [id, { tab, step }] of results) {
      const closed = !open || tab !== resultTab() || !(state.tabs || []).some((one) => one.tab_id === tab);
      if (!closed && !(step && !history.some((entry) => entry.step === step && entry.index <= now))) continue;
      results.delete(id);
      $(id).classList.add("hidden");
    }
    syncWaitingFiles();
    syncComparison();
  }

  // A file that waits to be saved: one for each document and tool. Both windows of a split know all of them.
  const waitingFiles = (IS_SPLIT_PANE && window.parent.__foldpdfSplitHost?.waitingFiles) || new Map();  // "tab box" -> file
  const WAITING_BOXES = { "img-result-box": "btn-save-img-zip", "sec-result-box": "btn-save-sec-pdf" };
  function addWaitingFile(id, tab, file) {
    waitingFiles.set(`${tab} ${id}`, { ...file, tab });
    syncWaitingFiles();
  }
  function syncWaitingFiles() {
    if (!IS_SPLIT_PANE) {  // Here all tabs are known.
      for (const [key, { tab }] of waitingFiles) if (!(state.tabs || []).some((one) => one.tab_id === tab)) waitingFiles.delete(key);
    }
    for (const [id, button] of Object.entries(WAITING_BOXES)) {
      const key = `${resultTab()} ${id}`, file = state.doc.has_document ? waitingFiles.get(key) : null, box = $(id);
      box.classList.toggle("hidden", !file);
      if (box.dataset.file === (file?.id || "")) continue;
      box.dataset.file = file?.id || "";
      box.innerHTML = file ? `<div>${file.about}</div><button class="btn btn-primary btn-block" id="${button}">${escapeHtml(file.label)}</button>` : "";
      if (!file) continue;
      $(button).addEventListener("click", async () => {
        if (await saveExportById(file.id, file.url, file.name) !== "gone") return;
        if (waitingFiles.get(key) === file) waitingFiles.delete(key);
        syncWaitingFiles();
      });
    }
  }

  // The pages before a conversion can be looked at as long as it is the last step: beside the document, or in its place.
  const LOOKS = {
    "cmp-result-box": { id: "cmp", before: "壓縮前", after: "壓縮後" },
    "mono-result-box": { id: "mono", before: "轉換前", after: "轉換後" },
  };
  const looksHtml = ({ id }) => `<div class="compare-looks">
      <button type="button" class="btn btn-secondary btn-block" id="btn-${id}-beside"></button>
      <button type="button" class="btn btn-secondary btn-block" id="btn-${id}-toggle-orig"></button>
      <div class="muted hidden" id="${id}-toggle-note"></div></div>`;
  function bindLooks({ id, before, after }, step, size) {
    const use = (look) => {
      if (beforeView.look() === look) beforeView.end();
      else if (beforeView.start(step, look, { before, after, size })) {
        if (look === "beside") {
          hidePreviewBanner();
          renderMainPreview(false, { scrollToCurrent: true });
        } else {
          showPreviewBanner(`目前顯示${before}的樣子，只供對照。儲存與列印仍使用${after}的內容。`);
          setBannerButtons("compare");
        }
      }
      syncComparison();
      syncPaneTools();
    };
    $(`btn-${id}-beside`).addEventListener("click", () => use("beside"));
    $(`btn-${id}-toggle-orig`).addEventListener("click", () => use("cover"));
    syncComparison();
  }
  function syncComparison() {
    beforeView?.sync();
    for (const [box, { id, before, after }] of Object.entries(LOOKS)) {
      const step = results.get(box)?.step, beside = $(`btn-${id}-beside`), toggle = $(`btn-${id}-toggle-orig`);
      if (!beside || !step) continue;
      const possible = beforeView.possible(step), split = IS_SPLIT_PANE || state.splitOpen;
      const look = beforeView.step() === step ? beforeView.look() : "";
      toggle.disabled = !possible;
      beside.disabled = !possible || split;
      beside.textContent = look === "beside" ? "結束左右對照" : `左右對照${before}與${after}`;
      toggle.textContent = look === "cover" ? `切換檢視：回到${after}畫面` : `切換檢視：對照${before}原檔`;
      $(`${id}-toggle-note`).textContent = !possible ? `${after}又做了其他變更，無法再對照。復原那些變更後就能使用。`
        : split ? "分割檢視中已有兩份文件，解除分割後才能左右對照。" : "";
      $(`${id}-toggle-note`).classList.toggle("hidden", possible && !split);
    }
  }

  function applyDocState(docState, { animateOpen = false, switchToReader = false, showTools = false, restored = null } = {}) {
    // Extracted pages and OCR results open as a new tab. Show it in the main window, never inside the source pane.
    if (IS_SPLIT_PANE && docState.tab_id && docState.tab_id !== splitPinnedTabId) {
      window.parent?.__foldpdfSplitHost?.openResultTab?.(docState.tab_id, docState.doc_name);
      return;
    }
    const previous = state.doc;
    const prevPage = state.doc.pages.find((p) => p.uid === state.currentUid);
    const prevPageNum = prevPage ? prevPage.page_number : 1;

    state.doc = docState;
    const spread = spreads().get(splitPinnedTabId || state.activeTabId);
    state.twoPageMode = Boolean(spread);
    state.twoPageCover = Boolean(spread?.cover);
    reader.sync();
    speech.sync();
    splitTool?.sync();
    syncResults();
    if (!IS_SPLIT_PANE) syncMergeStatus();
    if (docState.origin_path) tabSources.set(state.activeTabId, { path: docState.origin_path });
    Editor?.activateTab(docState.has_document ? state.activeTabId : null, state.tabs || [], restored);
    Editor?.follow(docState);
    syncDocNotice();
    const validUids = new Set(docState.pages.map((p) => p.uid));
    state.selectedUids = new Set([...state.selectedUids].filter((u) => validUids.has(u)));
    if (!state.currentUid || !validUids.has(state.currentUid)) {
      if (docState.pages.length) {
        const resume = state.currentUid ? prevPageNum : tabPages.get(state.activeTabId) || docState.resume_page || 1;
        if (!state.currentUid) {
          const view = tabViews.get(state.activeTabId) || docState.resume_view;
          state.zoomMode = view?.mode || "fit-width";
          state.zoom = view?.zoom || 1;
          if (view) {
            tabViews.set(state.activeTabId, view);
            tabPages.set(state.activeTabId, resume);
          }
        }
        const clampedIdx = Math.max(0, Math.min(resume - 1, docState.pages.length - 1));
        state.currentUid = docState.pages[clampedIdx].uid;
      } else {
        state.currentUid = null;
      }
    }

    const hasDoc = docState.has_document;
    document.body.classList.toggle("no-document", !hasDoc && !state.splitOpen);
    $("btn-top-save").disabled = !hasDoc;
    $("btn-top-print").disabled = !hasDoc;
    workspace?.syncDocStarButton?.();
    syncEditControls();
    renderDocHistory();
    $("input-page-jump").disabled = !hasDoc;
    $("btn-fit-page").disabled = !hasDoc;
    $("btn-fit-width").disabled = !hasDoc;
    if ($("btn-two-page")) $("btn-two-page").disabled = !hasDoc;
    if ($("btn-cover-page")) $("btn-cover-page").disabled = !hasDoc;
    if ($("btn-split-view")) $("btn-split-view").disabled = false;
    syncTwoPageUI();
    if (!IS_SPLIT_PANE && state.splitOpen) {
      syncSplitLeftEmptyState();
      syncSplitSelector();
    }
    $("btn-rotate-left").disabled = !hasDoc;
    $("btn-rotate-right").disabled = !hasDoc;
    $("btn-insert-blank").disabled = !hasDoc;
    $("btn-insert-file").disabled = !hasDoc;
    $("btn-toggle-organize").disabled = !hasDoc;
    $("btn-primary-cta").textContent = leftSaveLabel();

    $("page-total-label").textContent = String(docState.page_count);
    $("thumb-summary").textContent = String(docState.page_count);
    $("bookmark-summary").textContent = String((docState.bookmarks || []).length);
    const cmpMeta = $("cmp-doc-meta");
    if (cmpMeta) {
      cmpMeta.textContent = hasDoc
        ? `${formatBytes(docState.size_bytes)}（${docState.page_count} 頁）`
        : "尚未開啟文件";
    }

    if (!hasDoc) {
      $("input-page-jump").value = "0";
      $("btn-prev-page").disabled = true;
      $("btn-next-page").disabled = true;
      hidePreviewBanner();
      if ((state.centerView === "organize" && !hasRightDocument()) || (state.centerView === "reader" && !state.splitOpen)) {
        setCenterView("home");
      }
    }
    if (!IS_SPLIT_PANE && state.splitOpen && state.splitFocusedSide === "right") {
      syncSharedActionBar();
    }
    if (hasDoc && switchToReader && state.centerView !== "reader") {
      if (state.centerView === "batch") batchCenter?.onClosed();
      state.centerView = "reader";
      if (state.activeDrawer === "batch") openRightDrawer(null);
      ["home", "tools", "reader", "organize", "compare", "batch"].forEach((v) => {
        $(`stage-${v}`).classList.toggle("active", v === "reader");
      });
      $("tab-home").classList.remove("active");
      $("tab-tools").classList.remove("active");
      $("btn-toggle-organize").classList.remove("is-active");
    }

    syncSplitView();
    syncCompareBar();
    if (hasDoc && showTools) revealDocumentTools();
    renderDocTabs();
    renderBookmarks();
    if (hasDoc && state.centerView === "organize") {
      // Do not repaint the hidden continuous reader or reload unchanged thumbnails.
      const sameOrder = previous.pages.length === docState.pages.length &&
        docState.pages.every((p, i) => previous.pages[i].uid === p.uid);
      if (!sameOrder || state.leftOpen) renderThumbnails();
      if (!sameOrder || $("organize-grid").children.length !== docState.pages.length) {
        renderOrganizeGrid();
      } else {
        docState.pages.forEach((page, i) => {
          if (previous.pages[i].rotation !== page.rotation) {
            const card = $("organize-grid").children[i];
            card.querySelector("img").src = pageRenderUrl(page.uid, 0.45, page.rotation);
            card.querySelector(".org-label").textContent = cardLabel(page);
          }
        });
        syncGridSelection();
      }
    } else {
      renderThumbnails();
      renderMainPreview(animateOpen, { scrollToCurrent: true });
    }
  }

  // Pages in the lists show what is drawn on them, although it is not part of the document.
  const drawnPages = window.FoldPDFDrawnPages?.({ state, Editor: () => Editor, token: BOOT.token, tab: () => splitPinnedTabId || state.activeTabId });
  let stepDocument = async () => false;

  function renderThumbnails() {
    const list = $("thumb-list");
    list.innerHTML = "";
    if (!state.doc.pages.length) {
      list.innerHTML = '<div class="empty-hint">尚未開啟文件</div>';
      return;
    }

    const disableThumbs = Boolean(state.advanced?.disableThumbnails);
    if (disableThumbs) {
      const banner = document.createElement("div");
      banner.className = "thumb-disabled-banner";
      banner.textContent = "已在「檔案 → 進階」停用縮圖預覽，改以輕量頁碼清單顯示以節省記憶體。";
      list.appendChild(banner);
    }

    state.doc.pages.forEach((page, idx) => {
      const item = document.createElement("div");
      item.className = "thumb-item" + (disableThumbs ? " thumb-compact" : "") + (page.uid === state.currentUid ? " active" : "");
      item.draggable = true;
      item.title = "拖曳排序或拖至其他分頁複製";
      item.dataset.uid = page.uid;

      const checked = state.selectedUids.has(page.uid) ? "checked" : "";
      const rotText = page.rotation ? ` • ${page.rotation}°` : "";
      const blankText = page.is_blank ? "（空白）" : "";
      const lazyAttr = state.leftOpen && idx < 10 ? "" : 'loading="lazy"';
      const thumbImgHtml = disableThumbs
        ? ""
        : `<div class="thumb-img-wrap">
          <img draggable="false" ${lazyAttr} src="${pageRenderUrl(page.uid, 0.36, page.rotation)}" alt="第 ${page.page_number} 頁" />
        </div>`;
      item.innerHTML = `
        ${thumbImgHtml}
        <div class="thumb-meta">
          <label>
            <input type="checkbox" class="thumb-check" ${checked} />
            <span>第 ${page.page_number} 頁${blankText}${rotText}</span>
          </label>
        </div>
      `;

      item.addEventListener("click", (ev) => {
        if (ev.target.closest("label")) return;
        if (state.centerView === "organize") {
          selectCard(page.uid);
          focusCard(page.uid);
        } else {
          scrollToPageUid(page.uid, { smooth: true });
        }
      });
      item.addEventListener("contextmenu", (ev) => openPageContextMenu(ev, page.uid));

      item.querySelector(".thumb-check").addEventListener("change", (ev) => {
        if (ev.target.checked) state.selectedUids.add(page.uid);
        else state.selectedUids.delete(page.uid);
        if (state.centerView === "organize") {
          syncGridSelection(ev.target.checked ? page.uid : lastSelection());
          focusCard(state.currentUid);
        }
      });

      item.addEventListener("dragstart", (ev) => {
        startPageDrag(ev, page.uid);
      });

      list.appendChild(item);
    });
    drawnPages?.sync(true);
  }

  function lastSelection() {
    return Array.from(state.selectedUids).at(-1) || state.currentUid;
  }

  function cardLabel(page) {
    return "第 " + page.page_number + " 頁" + (page.rotation ? " · " + page.rotation + "°" : "");
  }

  function syncGridSelection(uid = state.currentUid) {
    setActivePageIndicator(uid, { scrollThumb: false });
    const selected = state.selectedUids;
    const count = selected.size;
    $("org-selection").textContent = count ? "已選 " + count + " 頁" : "點選縮圖，勾選多頁或拖曳排序";
    for (const id of ["org-rot-l", "org-rot-r", "org-extract", "org-clear-select"]) {
      $(id).disabled = !count;
    }
    $("org-delete").disabled = !count || count === state.doc.page_count;
    for (const card of $("organize-grid").children) {
      const checked = selected.has(card.dataset.uid);
      card.classList.toggle("selected", checked);
      card.classList.toggle("current", card.dataset.uid === uid);
      card.querySelector("input").checked = checked;
    }
    for (const item of $("thumb-list").querySelectorAll(".thumb-item")) {
      item.querySelector("input").checked = selected.has(item.dataset.uid);
    }
  }

  function focusCard(uid) {
    const i = state.doc.pages.findIndex(page => page.uid === uid);
    $("organize-grid").children[i]?.scrollIntoView({ block: "nearest", behavior: "instant" });
  }

  let rangeAnchor = null;  // Where a selection with Shift starts
  function selectRange(uid) {
    const at = (id) => state.doc.pages.findIndex((page) => page.uid === id);
    if (at(rangeAnchor) < 0) rangeAnchor = state.currentUid;
    const [from, to] = [at(rangeAnchor), at(uid)].sort((a, b) => a - b);
    state.selectedUids.clear();
    for (const page of state.doc.pages.slice(Math.max(0, from), to + 1)) state.selectedUids.add(page.uid);
    syncGridSelection(uid);
  }

  // Keys of the organize view. The buttons do the work, so what they do not allow is not possible here either.
  function organizeAction(ev) {
    if (state.centerView !== "organize" || ev.isComposing) return null;
    const el = ev.target;
    if (el.isContentEditable || ["TEXTAREA", "SELECT"].includes(el.tagName) || (el.tagName === "INPUT" && el.type !== "checkbox") ||
        el.closest?.("#right-pane, [role=menu], [role=separator], .zoom-control, #doc-tabs-strip")) return null;
    const ctrl = ev.ctrlKey || ev.metaKey, arrow = /^Arrow/.test(ev.key), plain = !ctrl && !ev.altKey;
    const press = (id) => () => { if (!ev.repeat) $(id).click(); };
    if (ctrl && !ev.altKey && !ev.shiftKey) {
      if (ev.key.toLowerCase() === "a") return press("org-select-all");
      if (ev.key === "ArrowLeft") return press("org-rot-l");
      if (ev.key === "ArrowRight") return press("org-rot-r");
    }
    if (ev.altKey && !ctrl && !ev.shiftKey && ["ArrowLeft", "ArrowRight"].includes(ev.key)) return () => shiftSelected(ev.key === "ArrowLeft" ? -1 : 1);
    if (!plain) return null;
    if (ev.key === "Delete" && !ev.shiftKey) return press("org-delete");
    if (ev.key === "Escape" && state.selectedUids.size && state.activeDrawer !== "settings") return press("org-clear-select");
    if (arrow || ev.key === "Home" || ev.key === "End") return () => walkCards(ev.key, ev.shiftKey);
    const uid = el === document.body ? state.currentUid : el.closest?.(".org-card")?.dataset.uid;
    if (uid && !ev.shiftKey && !el.closest?.(".org-view-btn")) {
      if (ev.key === "Enter") return () => { if (!ev.repeat) scrollToPageUid(uid, { smooth: false }); };
      if (ev.key === " " && el.tagName !== "INPUT") return () => { if (!ev.repeat) selectCard(uid, true, true); };
    }
    return null;
  }

  function walkCards(key, extend) {
    const pages = state.doc.pages, cards = [...$("organize-grid").children];
    const now = pages.findIndex((page) => page.uid === state.currentUid);
    const columns = Math.max(1, cards.filter((card) => card.offsetTop === cards[0].offsetTop).length);
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns }[key];
    let next = key === "Home" ? 0 : key === "End" ? pages.length - 1 : now + step;
    if (now < 0 || (!state.selectedUids.size && step)) next = Math.max(0, now);  // The first press shows where one is
    if (!pages[next]) return;
    if (extend) selectRange(pages[next].uid);
    else selectCard(pages[next].uid);
    focusCard(pages[next].uid);
    cards[next].querySelector(".org-thumb").focus({ preventScroll: true });
  }

  // One place earlier or later. Pages apart from each other come together, as when they are dragged.
  let shifting = Promise.resolve();
  function shiftSelected(step) {
    const tab = state.activeTabId;
    shifting = shifting.then(async () => {
      if (tab !== state.activeTabId) return;
      const spots = state.doc.pages.flatMap((page, i) => (state.selectedUids.has(page.uid) ? [i] : []));
      if (!spots.length) return;
      const index = step < 0 ? spots[0] - 1 : spots.at(-1) + 2;
      if (index < 0 || index > state.doc.pages.length) return;
      await reorderPagesByDrop([...state.selectedUids], index);
      focusCard(state.doc.pages[step < 0 ? index : index - 1]?.uid);
    });
  }

  // stay keeps the page as the current one when it is taken out of the selection
  function selectCard(uid, additive = false, stay = false) {
    rangeAnchor = uid;
    if (!additive) state.selectedUids.clear();
    if (additive && state.selectedUids.has(uid)) state.selectedUids.delete(uid);
    else state.selectedUids.add(uid);
    syncGridSelection(stay || state.selectedUids.has(uid) ? uid : lastSelection());
  }

  function orgRenderScale(pct) {
    if (pct >= 150) return 1.0;
    if (pct >= 115) return 0.72;
    return 0.45;
  }

  let orgZoomRefreshTimer = null;
  function applyOrganizeZoom(pct, { persist = true, refreshImages = true } = {}) {
    const raw = Number(pct);
    const clamped = Math.max(60, Math.min(200, Math.round((Number.isFinite(raw) ? raw : 100) / 10) * 10));
    const prevScale = orgRenderScale(state.orgZoom);
    state.orgZoom = clamped;
    const grid = $("organize-grid");
    if (grid) {
      grid.style.setProperty("--org-card-min", `${Math.round(175 * clamped / 100)}px`);
      grid.style.setProperty("--org-thumb-h", `${Math.round(190 * clamped / 100)}px`);
      grid.classList.toggle("is-compact", clamped <= 80);
    }
    const slider = $("org-zoom-slider");
    if (slider) slider.value = String(clamped);
    const val = $("org-zoom-val");
    if (val) val.textContent = `${clamped}%`;
    const outBtn = $("org-zoom-out");
    if (outBtn) outBtn.disabled = clamped <= 60;
    const inBtn = $("org-zoom-in");
    if (inBtn) inBtn.disabled = clamped >= 200;
    if (persist) {
      try { localStorage.setItem("foldpdf.orgZoom", String(clamped)); } catch {}
    }
    const nextScale = orgRenderScale(clamped);
    if (refreshImages && nextScale !== prevScale && grid && state.doc?.pages?.length) {
      clearTimeout(orgZoomRefreshTimer);
      orgZoomRefreshTimer = setTimeout(() => {
        const scale = orgRenderScale(state.orgZoom);
        const byUid = new Map(state.doc.pages.map((p) => [p.uid, p]));
        grid.querySelectorAll(".org-card").forEach((card) => {
          const page = byUid.get(card.dataset.uid);
          const img = card.querySelector(".org-thumb img");
          if (page && img) img.src = pageRenderUrl(page.uid, scale, page.rotation);
        });
        drawnPages?.sync(true);
      }, 140);
    }
  }

  function renderOrganizeGrid() {
    const grid = $("organize-grid");
    const scroll = grid.scrollTop;
    const fragment = document.createDocumentFragment();
    applyOrganizeZoom(state.orgZoom, { persist: false, refreshImages: false });
    if (!state.doc.pages.length) return;
    const thumbScale = orgRenderScale(state.orgZoom);

    state.doc.pages.forEach((page) => {
      const card = document.createElement("div");
      card.className = "org-card" + (state.selectedUids.has(page.uid) ? " selected" : "");
      card.draggable = true;

      const checked = state.selectedUids.has(page.uid) ? "checked" : "";
      card.dataset.uid = page.uid;
      card.innerHTML = `
        <button class="org-thumb" type="button" title="點選此頁，雙擊直接檢視，Ctrl 加選，Shift 選取一段，拖曳排序，或拖到另一份文件">
          <img draggable="false" loading="lazy" src="${pageRenderUrl(page.uid, thumbScale, page.rotation)}" alt="第 ${page.page_number} 頁" />
        </button>
        <div class="org-foot">
          <label title="${cardLabel(page)}"><input type="checkbox" class="org-check" ${checked} /> <span class="org-label">${cardLabel(page)}</span></label>
          <button type="button" class="btn btn-ghost btn-icon org-view-btn" title="在閱讀模式檢視此頁" aria-label="檢視第 ${page.page_number} 頁"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg></button>
        </div>
      `;

      card.querySelector(".org-check").addEventListener("change", (ev) => {
        if (ev.target.checked) state.selectedUids.add(page.uid);
        else state.selectedUids.delete(page.uid);
        syncGridSelection(ev.target.checked ? page.uid : lastSelection());
      });
      card.addEventListener("click", (ev) => {
        if (ev.target.closest("label, .org-view-btn")) return;
        if (ev.shiftKey) selectRange(page.uid);
        else selectCard(page.uid, ev.ctrlKey || ev.metaKey);
      });
      card.querySelector(".org-thumb").addEventListener("dblclick", () => {
        scrollToPageUid(page.uid, { smooth: false });
      });
      card.querySelector(".org-view-btn").addEventListener("click", () => {
        scrollToPageUid(page.uid, { smooth: false });
      });
      card.addEventListener("contextmenu", (ev) => openPageContextMenu(ev, page.uid));

      card.addEventListener("dragstart", (ev) => {
        startPageDrag(ev, page.uid);
      });

      fragment.appendChild(card);
    });
    grid.replaceChildren(fragment);
    grid.scrollTop = scroll;
    syncGridSelection();
    drawnPages?.sync(true);
  }

  // The pages, in their present order, before the page that is now at `index`. Null when nothing would change.
  function orderAfterDrop(uids, index) {
    const before = state.doc.pages.map((p) => p.uid);
    const moving = before.filter((uid) => uids.includes(uid));
    const stays = (uid) => !uids.includes(uid);
    const order = [...before.slice(0, index).filter(stays), ...moving, ...before.slice(index).filter(stays)];
    return order.some((uid, i) => uid !== before[i]) ? order : null;
  }

  async function reorderPagesByDrop(uids, index) {
    const order = orderAfterDrop(uids, index);
    if (!order) return;
    try {
      const res = await apiPost("/api/doc/reorder", { ordered_uids: order });
      applyDocState(res.document);
      showPreviewBanner("已更新頁面順序，可繼續編輯、復原、列印或儲存。");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function mutateBookmark(payload, successMsg = "") {
    if (!state.doc.has_document) return;
    try {
      const res = await apiPost("/api/doc/bookmarks", payload);
      applyDocState(res.document);
      if (successMsg) pageFeedback(successMsg);
    } catch (err) {
      toast(err.message || "書籤更新失敗。", "error");
    }
  }

  let activeBookmarkId = "";

  function openBookmarkAddPanel(open = true) {
    const panel = $("bm-add-panel");
    const toggleBtn = $("btn-bm-toggle-add");
    if (!panel || !toggleBtn) return;
    if (!open || !state.doc.has_document) {
      panel.classList.add("hidden");
      toggleBtn.classList.remove("hidden");
      return;
    }
    const curPage = state.doc.pages.find((p) => p.uid === state.currentUid) || state.doc.pages[0];
    const pageInput = $("bm-new-page");
    if (pageInput) {
      pageInput.max = String(Math.max(1, state.doc.page_count || 1));
      pageInput.value = String(curPage ? curPage.page_number : 1);
    }
    const titleInput = $("bm-new-title");
    if (titleInput) titleInput.value = "";
    toggleBtn.classList.add("hidden");
    panel.classList.remove("hidden");
    titleInput?.focus();
  }

  // From the split tool: the list in the sidebar, ready for a first bookmark when there is none.
  async function showBookmarks() {
    if (documentHidden()) await switchDocTab(state.activeTabId);
    if (IS_SPLIT_PANE) window.parent.__foldpdfSplitHost?.openPagePanel?.();
    else if (!state.leftOpen) setLeftOpen(true);
    switchLeftTab("bookmarks");
    if (!state.doc.bookmarks?.length) openBookmarkAddPanel(true);
  }

  async function addCurrentPageBookmark() {
    if (!state.doc.has_document) return toast("請先開啟一份 PDF 文件。");
    const input = $("bm-new-title");
    const pageInput = $("bm-new-page");
    const curPage = state.doc.pages.find((p) => p.uid === state.currentUid) || state.doc.pages[0];
    let targetNum = parseInt(pageInput?.value || "", 10);
    if (!Number.isFinite(targetNum) || targetNum < 1) targetNum = curPage ? curPage.page_number : 1;
    targetNum = Math.max(1, Math.min(state.doc.page_count || 1, targetNum));
    const targetPage = state.doc.pages[targetNum - 1] || curPage;
    const title = (input?.value || "").trim() || `第 ${targetPage.page_number} 頁`;
    await mutateBookmark(
      { action: "add", title, page_number: targetPage.page_number, page_uid: targetPage.uid, level: 0 },
      `已新增書籤「${title}」`
    );
    if (input) input.value = "";
    openBookmarkAddPanel(false);
  }

  function syncActiveBookmarkHighlight(pageNumber) {
    const rows = Array.from($("bookmark-list").querySelectorAll(".bm-row"));
    if (!rows.length) return;
    let chosenId = "";
    if (activeBookmarkId) {
      const hit = rows.find(
        (r) => r.dataset.bookmarkId === activeBookmarkId && Number(r.dataset.pageNumber) === pageNumber
      );
      if (hit) chosenId = activeBookmarkId;
    }
    if (!chosenId) {
      const firstMatch = rows.find((r) => Number(r.dataset.pageNumber) === pageNumber);
      if (firstMatch) chosenId = firstMatch.dataset.bookmarkId || "";
    }
    rows.forEach((r) => {
      const act = Boolean(chosenId) && r.dataset.bookmarkId === chosenId;
      r.classList.toggle("is-active", act);
      r.querySelector(".bookmark-item")?.classList.toggle("active", act);
    });
  }

  function renderBookmarks() {
    const list = $("bookmark-list");
    const bookmarks = state.doc.bookmarks || [];
    const toggleBtn = $("btn-bm-toggle-add");
    const addInput = $("bm-new-title");
    const addBtn = $("btn-bm-add");
    if (toggleBtn) toggleBtn.disabled = !state.doc.has_document;
    if (addInput) addInput.disabled = !state.doc.has_document;
    if (addBtn) addBtn.disabled = !state.doc.has_document;
    if (!state.doc.has_document) openBookmarkAddPanel(false);
    list.innerHTML = "";
    if (!state.doc.has_document) {
      list.innerHTML = '<div class="empty-hint">尚未開啟文件</div>';
      return;
    }
    if (!bookmarks.length) {
      list.innerHTML = '<div class="empty-hint">尚無書籤，可點上方「＋ 新增書籤」建立</div>';
      return;
    }
    const curPage = state.doc.pages.find((p) => p.uid === state.currentUid);
    const curNum = curPage ? curPage.page_number : -1;

    bookmarks.forEach((bm, idx) => {
      const row = document.createElement("div");
      row.className = "bm-row";
      row.dataset.bookmarkId = bm.id || "";
      row.dataset.bookmarkIndex = String(idx);
      row.dataset.pageNumber = String(bm.page_number);

      const level = Math.min(3, Math.max(0, bm.level || 0));
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "bookmark-item";
      btn.dataset.pageNumber = String(bm.page_number);
      btn.style.paddingLeft = `${8 + level * 12}px`;
      const levelMark = level > 0 ? '<span class="bm-level-mark" aria-hidden="true"></span>' : "";
      btn.innerHTML = `
        ${levelMark}<span class="bookmark-title" title="${escapeHtml(bm.title)}（雙擊改名 · 長按拖曳排序 · 右鍵更多操作）">${escapeHtml(bm.title)}</span>
        <span class="bookmark-page">P.${bm.page_number}</span>
      `;

      let suppressClick = false;
      btn.addEventListener("click", () => {
        if (suppressClick) { suppressClick = false; return; }
        activeBookmarkId = bm.id || "";
        syncActiveBookmarkHighlight(bm.page_number);
        const target = state.doc.pages[bm.page_number - 1];
        if (target) {
          scrollToPageUid(target.uid, { smooth: true });
        }
      });

      const startInlineRename = () => {
        const editRow = document.createElement("div");
        editRow.className = "bm-rename-row";
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "bm-rename-input";
        inp.value = bm.title;
        inp.setAttribute("aria-label", "編輯書籤名稱");
        const okBtn = document.createElement("button");
        okBtn.type = "button";
        okBtn.className = "btn btn-primary btn-xs";
        okBtn.textContent = "確定";
        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn btn-ghost btn-xs";
        cancelBtn.textContent = "取消";
        const commit = () => {
          const nextTitle = inp.value.trim();
          if (!nextTitle) return toast("書籤名稱不能為空白。", "error");
          mutateBookmark({ action: "rename", id: bm.id, title: nextTitle }, `已重新命名書籤為「${nextTitle}」`);
        };
        okBtn.addEventListener("click", commit);
        cancelBtn.addEventListener("click", () => renderBookmarks());
        inp.addEventListener("keydown", (ev) => {
          if (ev.key === "Enter") { ev.preventDefault(); commit(); }
          else if (ev.key === "Escape") { ev.preventDefault(); renderBookmarks(); }
        });
        editRow.append(inp, okBtn, cancelBtn);
        row.replaceChildren(editRow);
        inp.focus();
        inp.select();
      };

      const startInlineSetPage = () => {
        const editRow = document.createElement("div");
        editRow.className = "bm-rename-row";
        const lbl = document.createElement("span");
        lbl.className = "bm-page-label";
        lbl.textContent = "跳至第";
        const inp = document.createElement("input");
        inp.type = "number";
        inp.className = "bm-rename-input bm-page-input";
        inp.min = "1";
        inp.max = String(Math.max(1, state.doc.page_count || 1));
        inp.value = String(bm.page_number);
        inp.setAttribute("aria-label", "指定書籤目標頁碼");
        const okBtn = document.createElement("button");
        okBtn.type = "button";
        okBtn.className = "btn btn-primary btn-xs";
        okBtn.textContent = "確定";
        const cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn btn-ghost btn-xs";
        cancelBtn.textContent = "取消";
        const commit = () => {
          const num = parseInt(inp.value, 10);
          if (!Number.isFinite(num) || num < 1 || num > (state.doc.page_count || 1)) {
            return toast(`請輸入 1 到 ${state.doc.page_count || 1} 之間的頁碼。`, "error");
          }
          mutateBookmark({ action: "set_page", id: bm.id, page_number: num }, `已將「${bm.title}」指向第 ${num} 頁`);
        };
        okBtn.addEventListener("click", commit);
        cancelBtn.addEventListener("click", () => renderBookmarks());
        inp.addEventListener("keydown", (ev) => {
          if (ev.key === "Enter") { ev.preventDefault(); commit(); }
          else if (ev.key === "Escape") { ev.preventDefault(); renderBookmarks(); }
        });
        editRow.append(lbl, inp, okBtn, cancelBtn);
        row.replaceChildren(editRow);
        inp.focus();
        inp.select();
      };

      const openBookmarkMenu = (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        const menuEv = ev.clientX || ev.clientY
          ? ev
          : (() => {
            const r = row.getBoundingClientRect();
            return { clientX: r.right, clientY: r.bottom, target: row };
          })();
        showContextMenu(
          menuEv,
          bm.title,
          [
            { ico: "✎", label: "重新命名", action: startInlineRename },
            { ico: "#", label: "更改頁碼…", action: startInlineSetPage },
            { sep: true },
            {
              ico: "⇥",
              label: "設為子書籤",
              disabled: level >= 3,
              action: () => mutateBookmark({ action: "level", id: bm.id, delta: 1 }),
            },
            {
              ico: "⇤",
              label: "移回上層",
              disabled: level <= 0,
              action: () => mutateBookmark({ action: "level", id: bm.id, delta: -1 }),
            },
            {
              ico: "↑",
              label: "上移",
              disabled: idx === 0,
              action: () => mutateBookmark({ action: "move", id: bm.id, direction: "up" }),
            },
            {
              ico: "↓",
              label: "下移",
              disabled: idx === bookmarks.length - 1,
              action: () => mutateBookmark({ action: "move", id: bm.id, direction: "down" }),
            },
            { sep: true },
            {
              ico: "✕",
              label: "刪除",
              danger: true,
              action: () => mutateBookmark({ action: "delete", id: bm.id }, `已刪除書籤「${bm.title}」`),
            },
          ],
          `第 ${bm.page_number} 頁`
        );
      };

      btn.addEventListener("dblclick", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        startInlineRename();
      });
      row.addEventListener("contextmenu", openBookmarkMenu);

      // Long-press / vertical drag to reorder bookmarks smoothly
      btn.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0 || bookmarks.length < 2) return;
        const view = btn.ownerDocument.defaultView;
        const startY = ev.clientY;
        const startX = ev.clientX;
        let dragging = false;
        let targetIdx = idx;

        const clearIndicators = () => {
          list.querySelectorAll(".bm-row").forEach((el) => {
            el.classList.remove("drop-before", "drop-after", "is-dragging");
          });
        };

        const beginDrag = () => {
          if (dragging) return;
          dragging = true;
          suppressClick = true;
          row.classList.add("is-dragging");
          try { btn.setPointerCapture(ev.pointerId); } catch (_) {}
        };

        const holdTimer = setTimeout(beginDrag, 220);

        const updateDropTarget = (clientY) => {
          const allRows = Array.from(list.querySelectorAll(".bm-row"));
          allRows.forEach((el) => el.classList.remove("drop-before", "drop-after"));
          let chosen = null;
          let after = false;
          for (const el of allRows) {
            const rect = el.getBoundingClientRect();
            const mid = rect.top + rect.height / 2;
            if (clientY < mid) {
              chosen = el;
              after = false;
              break;
            }
            chosen = el;
            after = true;
          }
          if (!chosen) return;
          chosen.classList.add(after ? "drop-after" : "drop-before");
          const hoveredIdx = Number(chosen.dataset.bookmarkIndex || 0);
          let nextIdx = after ? hoveredIdx + 1 : hoveredIdx;
          if (idx < nextIdx) nextIdx -= 1;
          targetIdx = Math.max(0, Math.min(bookmarks.length - 1, nextIdx));
        };

        const onMove = (moveEv) => {
          const dy = Math.abs(moveEv.clientY - startY);
          const dx = Math.abs(moveEv.clientX - startX);
          if (!dragging) {
            if (dx > 10 && dx > dy) {
              cleanup(false);
              return;
            }
            if (dy > 8) {
              clearTimeout(holdTimer);
              beginDrag();
            } else {
              return;
            }
          }
          updateDropTarget(moveEv.clientY);
        };

        const onKey = (keyEv) => {
          if (keyEv.key === "Escape") cleanup(false);
        };

        const cleanup = (commit) => {
          clearTimeout(holdTimer);
          view.removeEventListener("pointermove", onMove);
          view.removeEventListener("pointerup", onUp);
          view.removeEventListener("pointercancel", onCancel);
          view.removeEventListener("keydown", onKey);
          try { btn.releasePointerCapture(ev.pointerId); } catch (_) {}
          const wasDragging = dragging;
          dragging = false;
          clearIndicators();
          if (commit && wasDragging && targetIdx !== idx) {
            mutateBookmark({ action: "reorder", id: bm.id, target_index: targetIdx }, `已調整書籤「${bm.title}」順序`);
          }
          if (wasDragging) {
            setTimeout(() => { suppressClick = false; }, 50);
          }
        };

        const onUp = () => cleanup(true);
        const onCancel = () => cleanup(false);

        view.addEventListener("pointermove", onMove);
        view.addEventListener("pointerup", onUp);
        view.addEventListener("pointercancel", onCancel);
        view.addEventListener("keydown", onKey);
      });

      const moreBtn = document.createElement("button");
      moreBtn.type = "button";
      moreBtn.className = "bm-more-btn";
      moreBtn.textContent = "⋯";
      moreBtn.title = "書籤選項（改名、指定頁碼、縮排、刪除）";
      moreBtn.setAttribute("aria-label", `更多書籤選項：${bm.title}`);
      moreBtn.addEventListener("click", (ev) => {
        const r = moreBtn.getBoundingClientRect();
        openBookmarkMenu({
          preventDefault: () => ev.preventDefault(),
          stopPropagation: () => ev.stopPropagation(),
          clientX: r.right,
          clientY: r.bottom + 2,
          target: moreBtn,
        });
      });

      row.append(btn, moreBtn);
      list.appendChild(row);
    });

    syncActiveBookmarkHighlight(curNum);
  }

  function setActivePageIndicator(uid, { scrollThumb = true } = {}) {
    const page = state.doc.pages.find((p) => p.uid === uid);
    if (!page) return;
    state.currentUid = page.uid;
    rememberPage(page);
    Editor?.updateTextHint();

    scanFix?.sync();
    cropTool?.place();
    $("input-page-jump").value = String(page.page_number);
    $("status-page").textContent = "第 " + page.page_number + " / " + state.doc.page_count + " 頁";
    const mm = length => Math.round(length * 25.4 / 72);
    $("status-size").textContent = mm(page.width) + " × " + mm(page.height) + " mm";
    $("status-bytes").textContent = "約 " + formatBytes(state.doc.size_bytes);
    $("status-zoom").textContent = Math.round(computeEffectiveZoom(page) * 100) + "%";
    $("btn-prev-page").disabled = page.page_number <= 1;
    $("btn-next-page").disabled = page.page_number >= state.doc.page_count;

    document.querySelectorAll("#reader-pages-stack .reader-page-item").forEach((el) => {
      el.classList.toggle("is-current", el.dataset.uid === page.uid);
    });
    $("thumb-list").querySelectorAll(".thumb-item").forEach((el) => {
      const isAct = el.dataset.uid === page.uid;
      el.classList.toggle("active", isAct);
      if (isAct && scrollThumb && state.leftOpen && state.leftTab === "thumbs") {
        el.scrollIntoView({ block: "nearest" });
      }
    });
    syncActiveBookmarkHighlight(page.page_number);
    if (IS_SPLIT_PANE && splitPinnedTabId) notifySplitParentState();
    else if (state.splitOpen && state.splitFocusedSide === "right") syncSharedActionBar();
    syncSplitPagers();
  }

  function loadReaderPageImage(img) {
    if (!img || img.dataset.loaded === "1") return;
    const url = img.dataset.src;
    if (!url) return;
    img.dataset.loaded = "1";
    reader.load(img.parentElement);
    reader.paint(img.parentElement);
    speech.paint(img.parentElement);
    img.dataset.retry = "0";
    img.onerror = async () => {
      if (!img.isConnected || !img.dataset.loaded) return;
      if (img.dataset.retry === "0") {
        img.dataset.retry = "1";
        img.src = `${url}&r=${Date.now()}`;
        return;
      }
      try {
        const resp = await fetch(url);
        const txt = await resp.text();
        // Another document came up meanwhile. Its own pages are loading, so there is nothing to report.
        if (!img.isConnected || !state.doc.pages.some((p) => url.includes(`/page/${encodeURIComponent(p.uid)}/`))) return;
        toast(`頁面預覽載入失敗 (${resp.status})：${txt.slice(0, 140)}`, "error");
      } catch {
        toast("頁面預覽載入失敗，請檢查本機日誌。", "error");
      }
    };
    img.src = url;
  }

  function scrollToPageUid(uid, { smooth = true } = {}) {
    if (!state.doc.has_document) return;
    const targetPage = state.doc.pages.find((p) => p.uid === uid);
    if (!targetPage) return;
    state.currentUid = targetPage.uid;

    const stack = $("reader-pages-stack");
    const needRebuild = !stack || stack.children.length !== state.doc.pages.length;
    if (state.centerView !== "reader") {
      setCenterView("reader");
      if (!needRebuild) {
        // setCenterView("reader") already called renderMainPreview; ensure we scroll to target
      }
    } else if (needRebuild) {
      renderMainPreview(false, { scrollToCurrent: false });
    }

    setActivePageIndicator(targetPage.uid);
    const items = [...$("reader-pages-stack").querySelectorAll(".reader-page-item")];
    const targetIdx = items.findIndex((el) => el.dataset.uid === targetPage.uid);
    if (targetIdx < 0) return;

    state.suppressScrollSyncUntil = Date.now() + (smooth ? 480 : 120);
    items[targetIdx].scrollIntoView({
      behavior: smooth ? "smooth" : "auto",
      block: "start",
    });
  }

  function syncActivePageFromScroll() {
    if (state.centerView !== "reader" || !state.doc.has_document) return;
    if (Date.now() < state.suppressScrollSyncUntil) return;
    const container = $("reader-scroll");
    const items = $("reader-pages-stack").querySelectorAll(".reader-page-item");
    if (!container || !items.length) return;

    const cRect = container.getBoundingClientRect();
    const anchorY = cRect.top + cRect.height * 0.35;
    let bestUid = null;
    let bestDist = Infinity;

    for (const item of items) {
      const r = item.getBoundingClientRect();
      // If anchor line falls directly inside this page, pick it immediately
      if (r.top <= anchorY && r.bottom >= anchorY) {
        bestUid = item.dataset.uid;
        break;
      }
      const center = (r.top + r.bottom) / 2;
      const dist = Math.abs(center - anchorY);
      if (dist < bestDist) {
        bestDist = dist;
        bestUid = item.dataset.uid;
      }
    }

    if (bestUid && bestUid !== state.currentUid) {
      setActivePageIndicator(bestUid, { scrollThumb: true });
    }
  }

  // Setting the pages anew takes away the one the mouse is drawing on. That waits until the button is let go.
  let pagePressed = false, renderLater = null;
  function watchPagePress() {
    document.addEventListener("pointerdown", (ev) => {
      pagePressed = ev.button === 0 && Boolean(ev.target.closest?.("#reader-scroll .preview-canvas-wrap"));
    }, true);
    for (const [on, type] of [[document, "pointerup"], [document, "pointercancel"], [window, "blur"]]) {
      on.addEventListener(type, () => {
        pagePressed = false;
        if (renderLater) setTimeout(catchUp, 80);
      }, true);
    }
  }

  function catchUp() {
    if (!renderLater || pagePressed) return;
    // A text box that has just been drawn is being written in. It would close.
    if (document.activeElement?.closest?.("#reader-scroll :is(textarea, input)")) return setTimeout(catchUp, 300);
    renderMainPreview(...renderLater);
  }
  const showsThesePagesAlready = (stack) => {
    const shown = [...stack.querySelectorAll(".reader-page-item")];
    return shown.length === state.doc.pages.length && shown.every((item, i) => item.dataset.uid === state.doc.pages[i].uid);
  };

  function renderMainPreview(animateOpen = false, { scrollToCurrent = false } = {}) {
    const stack = $("reader-pages-stack");
    const container = $("reader-scroll");
    if (!stack || !container || state.centerView === "organize") return;
    if (pagePressed && showsThesePagesAlready(stack)) {
      renderLater = [animateOpen, { scrollToCurrent }];
      return;
    }
    renderLater = null;

    if (state.readerObserver) {
      state.readerObserver.disconnect();
      state.readerObserver = null;
    }

    if (!state.doc.has_document || !state.doc.pages.length) {
      stack.innerHTML = "";
      if (Editor) Editor.onDocumentChanged();
      return;
    }

    if (Editor) Editor.onDocumentChanged();
    syncTwoPageUI();

    const activePage = state.doc.pages.find((p) => p.uid === state.currentUid) || state.doc.pages[0];
    state.currentUid = activePage.uid;

    const view = tabPages.get(state.activeTabId) === activePage.page_number ? tabViews.get(state.activeTabId) : null;
    const refZoom = computeEffectiveZoom(activePage);
    state.zoom = refZoom;
    syncZoomControl();
    if (IS_SPLIT_PANE && splitPinnedTabId) notifySplitParentState();

    const lowMem = Boolean(state.advanced?.lowMemoryPreview);
    const dpr = lowMem ? 1 : Math.min(2, window.devicePixelRatio || 1);
    const total = state.doc.page_count;
    const activeIdx = state.doc.pages.findIndex((p) => p.uid === state.currentUid);

    const frag = document.createDocumentFragment();
    let activeWrapEl = null;

    state.doc.pages.forEach((page, idx) => {
      const pageZoom = state.zoomMode === "custom" ? state.zoom : computeEffectiveZoom(page);
      const dispW = Math.max(120, Math.round(page.width * pageZoom));
      const dispH = Math.max(120, Math.round(page.height * pageZoom));
      const renderScale = lowMem
        ? Math.min(1.75, Math.max(0.7, pageZoom))
        : Math.min(3.0, Math.max(0.7, pageZoom * 1.25 * dpr));
      const url = pageRenderUrl(page.uid, renderScale, page.rotation);

      const item = document.createElement("div");
      item.className = "reader-page-item" + (page.uid === state.currentUid ? " is-current" : "");
      item.dataset.uid = page.uid;
      item.dataset.pageNumber = String(page.page_number);

      const wrap = document.createElement("div");
      wrap.className = "preview-canvas-wrap";
      wrap.dataset.uid = page.uid;
      wrap.style.position = "relative";
      wrap.style.width = `${dispW}px`;
      wrap.style.height = `${dispH}px`;

      const img = document.createElement("img");
      img.alt = `第 ${page.page_number} 頁預覽`;
      img.dataset.src = url;
      wrap.appendChild(img);

      if (Editor) {
        Editor.attachToPageElement(wrap, page, idx);
      }

      const cap = document.createElement("div");
      cap.className = "reader-page-caption";
      cap.textContent = `第 ${page.page_number} / ${total} 頁`;

      item.appendChild(wrap);
      item.appendChild(cap);

      item.addEventListener("click", () => {
        if (state.currentUid !== page.uid) {
          setActivePageIndicator(page.uid, { scrollThumb: true });
        }
      });
      item.addEventListener("contextmenu", (ev) => openPageContextMenu(ev, page.uid));

      if (page.uid === state.currentUid) {
        activeWrapEl = wrap;
      }

      if (idx === activeIdx || (state.twoPageMode && Math.abs(idx - activeIdx) <= 1)) {
        loadReaderPageImage(img);
      }

      frag.appendChild(item);
    });

    stack.innerHTML = "";
    stack.appendChild(frag);
    cropTool?.sync();

    if ("IntersectionObserver" in window) {
      state.readerObserver = new IntersectionObserver(
        (entries, observer) => {
          if (observer !== state.readerObserver) return;
          for (const entry of entries) {
            // Release the bitmap and selectable text. Keep the layout, edit layer and source URL.
            const img = entry.target.querySelector(".preview-canvas-wrap > img");
            if (entry.isIntersecting) {
              loadReaderPageImage(img);
            } else if (img?.dataset.loaded) {
              img.onerror = null;
              reader.unload(img.parentElement);
              img.removeAttribute("src");
              delete img.dataset.loaded;
            }
          }
        },
        { root: container, rootMargin: lowMem ? "350px 0px" : "900px 0px", threshold: 0 }
      );
      for (const item of stack.children) state.readerObserver.observe(item);
    } else {
      stack.querySelectorAll("img").forEach(loadReaderPageImage);
    }

    setActivePageIndicator(state.currentUid, { scrollThumb: false });

    if (scrollToCurrent && activeIdx >= 0) {
      const targetEl = stack.children[activeIdx];
      if (targetEl) {
        state.suppressScrollSyncUntil = Date.now() + 180;
        const wrap = targetEl.querySelector(".preview-canvas-wrap").getBoundingClientRect();
        const top = container.getBoundingClientRect().top;
        container.scrollTop += view ? wrap.top - top + view.y * wrap.height : targetEl.getBoundingClientRect().top - top;
        container.scrollLeft = (view?.x || 0) * Math.max(0, container.scrollWidth - container.clientWidth);
      }
    }

    rememberPage(activePage);
    if (animateOpen && activeWrapEl && Anim) {
      Anim.animateSheetUnfold(activeWrapEl);
    }
    renderWatermarkLivePreview();
    scanFix?.sync();
    syncComparison();
  }

  function getTargetUids() {
    if (state.selectedUids.size > 0) return [...state.selectedUids];
    return state.currentUid ? [state.currentUid] : [];
  }

  function getTargetPageNumbersSpec() {
    const uids = new Set(getTargetUids());
    return state.doc.pages.filter((p) => uids.has(p.uid)).map((p) => p.page_number).join(", ");
  }

  // --- Save & Print Actions (User-initiated only!) ---
  let saving = false;

  function warnRedactions(count) {
    const modal = $("pending-save");
    $("pending-message").textContent = "還有 " + count + " 處待塗黑。請先確認並執行永久塗黑，或移除待塗黑區域。";
    modal.classList.remove("hidden");
    $("pending-cancel").focus();
  }

  // wanted: the only tab that may be saved, when something is done with it afterwards, as closing it
  async function saveCurrentDocument(saveAs = false, wanted = "") {
    if (saving) return false;
    saving = true;
    let shown = false;
    try {
      await tabsSettled();  // Another tab was clicked just before. It is the one that is meant.
      if (!state.doc.has_document) return false;
      const tabId = state.activeTabId;
      if (wanted && wanted !== tabId) {
        toast("已切換到其他文件，剛才的文件尚未儲存。", "error");
        return false;
      }
      if (!await settlePages()) return false;
      if (tabId !== state.activeTabId) {
        toast("已切換到其他文件，剛才的文件尚未儲存。", "error");
        return false;
      }
      Editor.finishInline();
      if (Editor.pending().redactions) {
        warnRedactions(Editor.pending().redactions);
        return false;
      }
      if (!await Editor.fitsPages() || tabId !== state.activeTabId) return false;
      const annotations = Editor.annotationPayload(), point = Editor.savePoint();
      let filename = state.doc.doc_name || "FoldPDF_輸出.pdf";
      if (state.doc.signatures && (annotations.length || state.doc.changed)) {
        if (!await window.foldpdfConfirm("這份文件有電子簽章，內容已經修改。儲存後，簽章會變成無效。請存成新檔，並保留原檔。",
          { title: "儲存後電子簽章會失效", okText: "存成新檔…" })) return false;
        if (tabId !== state.activeTabId) return false;
        saveAs = true;
        filename = filename.replace(/(\.pdf)?$/i, "_修改.pdf");
      }
      shown = true;
      setLoading(true, "正在組裝並儲存 PDF…");
      const res = await apiPost("/api/doc/save", {
        annotations,
        reuse_destination: saveAs !== true,
        expected_tab_id: tabId,
        filename,
        use_dialog: BOOT.hasNativeDialogs,
      });
      if (res.cancelled) {
        toast("已取消儲存。");
        return false;
      }
      if (tabId !== state.activeTabId) return false;
      if (res.saved_path) {
        showSaved(res.saved_path);
      } else if (res.download_url) {
        triggerDownload(res.download_url, res.filename);
        toast(`已下載：${res.filename}`, "success");
        if (Anim) Anim.showFeedback("save", "PDF 已儲存完成");
      } else return false;
      Editor.markSaved(point);  // It can still be changed. The next time all of it is written again, on the same pages.
      if (res.document) applyDocState(res.document);
      hidePreviewBanner();
      return true;
    } catch (err) {
      toast(err.message, "error");
      return false;
    } finally {
      saving = false;
      if (shown) setLoading(false);
    }
  }

  async function saveTab(tabId) {
    await tabsSettled();
    if (state.splitOpen && tabId === state.splitTabId) {
      // The right document and its unsaved edits live in the embedded window.
      if (!await getSplitChild()?.save?.(tabId)) return false;
      pullSplitDraftToParent();  // The exit list looks at the copy that is kept here.
      return true;
    }
    if (state.activeTabId !== tabId) await switchDocTab(tabId, { solo: true });
    return saveCurrentDocument(false, tabId);
  }

  // Working through all tabs may leave the split. Returns a function that brings the same view back.
  function rememberTabView() {
    const active = state.activeTabId, side = state.splitFocusedSide, split = state.splitOpen && state.splitPair;
    return async () => {
      if (split && isLivePair(split)) return;
      if (splitGroups().includes(split)) await restoreSplitPair(side, split);
      else if (state.activeTabId !== active && state.tabs.some((t) => t.tab_id === active)) await switchDocTab(active);
    };
  }

  // Corrections that are on screen and not in the document yet.
  const scanChoices = new Map();
  // What the scan tool and its batch step start with: everything at first, then what was used last.
  const scanStart = {
    get: () => ({ straighten: true, clean: true, edges: true, white: true, level: "normal", ...prefs.scanChoice }),
    set(choice) {
      const before = scanStart.get();
      if (!Object.keys(choice).some((key) => choice[key] !== before[key]) && prefs.scanChoice) return;
      prefs.scanChoice = choice;
      apiPost("/api/workspace/settings", { scanChoice: choice }).catch(() => {});
    },
  };
  const cropChoice = {};  // What was set last in the crop tool, on either side of a split
  const hasUnapplied = (tabId) => Boolean(scanChoices.get(tabId)?.changes);

  function hasSplitChanges(tabId) {
    return Boolean(state.splitOpen && tabId === state.splitTabId && (state.splitChildState?.dirty || state.splitChildState?.pending));
  }

  // What is on screen is what gets saved, printed and exported.
  const settleScan = async () => !scanFix?.unapplied() || Boolean(await scanFix.run());
  async function settlePages() {
    if (await turnsSettled()) return settleScan();
    toast(TURN_FAILED, "error");
    return false;
  }

  async function printCurrentDocument() {
    // A page that is still being turned, or a tab that was clicked just before, is what is meant to be printed.
    await tabsSettled();
    for (let left = 300; left && workspace.isBusy() && !$("word-dialog").open; left--) await new Promise((done) => setTimeout(done, 50));
    if (!state.doc.has_document || !await settlePages()) return;
    Editor.finishInline();
    if (Editor.pending().redactions) return warnRedactions(Editor.pending().redactions);
    if (!await Editor.fitsPages()) return;
    files.openPrint();
  }

  let toolWaiting = "";  // The tool whose panel asked for a document. It stays open once there is one.

  function revealDocumentTools() {
    const keep = toolWaiting && toolWaiting === state.activeDrawer;
    toolWaiting = "";
    if (keep) {
      const name = state.activeDrawer;
      if (name in START_TOOLS) setTimeout(() => startTool(name));
      return;
    }
    $("tool-search-input").value = "";
    filterToolRail();
    if (!state.rightOpen || state.activeDrawer) openRightDrawer(null);
  }

  // All file-open paths share the same reader and tool rail setup. Switching
  // existing tabs or redrawing the document should respect a manual collapse.
  let droppedOn = null;  // { tool, at }: the box a file was dropped on. The tool stays open for it.

  function showOpenedDocument(doc, initial = false) {
    showOpened(doc, initial);
    const { tool, at } = droppedOn || {};
    droppedOn = null;
    if (!tool || Date.now() - at > 60000) return;
    if (IS_SPLIT_PANE) window.parent?.__foldpdfSplitHost?.openToolWhenShown(tool);  // The document opens beside the split.
    else if (tool !== "watermark" || state.activeDrawer !== tool || !state.rightOpen) openRightDrawer(tool);  // Opening it anew would clear it.
  }

  function showOpened(doc, initial) {
    state.docFromMerge = false;
    const alreadyOpen = Boolean(doc && doc.already_open);
    if (alreadyOpen && ["reader", "organize"].includes(state.centerView) &&
        doc.pages.some(p => p.uid === state.currentUid) && state.doc.revision === doc.revision) {
      if (state.centerView === "reader") revealDocumentTools();
      layoutTabs();
      restoreActivePair();
      return;
    }
    state.selectedUids.clear();
    state.currentUid = null;
    if (!alreadyOpen) hidePreviewBanner();
    applyDocState(doc, { animateOpen: !alreadyOpen, switchToReader: true, showTools: true });
    if (alreadyOpen) {
      toast(`已切換至已開啟的分頁：${doc.doc_name}`, "info");
      restoreActivePair();
    } else if (doc.converted?.kind === "office") {
      showPreviewBanner(`已將「${doc.converted.name}」轉成 PDF 開啟，原檔不會改變。`);
    } else if (Anim && !initial) {
      Anim.showFeedback("open", `已開啟 ${doc.doc_name}`);
    }
  }

  async function openUploadedFile(file, password = "", resume = 0, view = null, addTab = false) {
    setLoading(true, `正在開啟 ${file.name}…`);
    try {
      const b64 = await fileToBase64(file);
      await tabsSettled();  // A slow answer to the click on a tab just before would hide the new one.
      const res = await apiPost("/api/doc/open", { filename: file.name, data_base64: b64, password, new_tab: true, ...(addTab && { replace_blank: false }) });
      tabSources.set(state.activeTabId, { file });
      if (resume) res.document.resume_page = resume;
      if (view) res.document.resume_view = view;
      showOpenedDocument(res.document);
    } catch (err) {
      if (err.code === "PASSWORD_REQUIRED") {
        setLoading(false);
        askPassword((pw) => openUploadedFile(file, pw, resume, view, addTab), file.name);
        return;
      }
      toast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  // Several files at once, each in a tab of its own. Those with a password are asked for at the end.
  async function openSeveral(sources) {
    const locked = [];
    let first = null, count = 0;
    const box = droppedOn;
    const open = async ({ path, file }, password = "") => {
      const res = await apiPost("/api/doc/open", { password, new_tab: true,
        ...(path ? { path } : { filename: file.name, data_base64: await fileToBase64(file) }) });
      if (file && !path) tabSources.set(res.document.tab_id || state.activeTabId, { file });
      if (box) droppedOn = { ...box, at: Date.now() };
      showOpenedDocument(res.document);
      first ||= state.activeTabId;
    };
    setLoading(true);
    try {
      for (const source of sources) {
        setLoading(true, `正在開啟 ${++count} / ${sources.length}：${source.name}`);
        try {
          await open(source);
        } catch (err) {
          if (err.code === "PASSWORD_REQUIRED") locked.push(source);
          else toastFailure(err.code === "OTHER_WINDOW" ? err : new Error(`${source.name}：${err.message}`));
        }
      }
    } finally {
      setLoading(false);
    }
    if (first && first !== state.activeTabId) await switchDocTab(first);
    const unlock = () => {
      if (!locked.length) return;
      askPassword(async (password) => {
        try {
          await open(locked[0], password);
          locked.shift();
        } catch (err) {
          const again = err.code === "PASSWORD_REQUIRED";
          toast(again ? "密碼不正確，請重新輸入。" : err.message, "error");
          if (!again) locked.shift();
        }
        unlock();
      }, locked[0].name);
    };
    unlock();
  }

  function openRecent(path) {
    return openPathWithPassword(path);
  }

  async function openPathWithPassword(filePath, password = "", { resume = 0, view = null, addTab = false } = {}) {
    setLoading(true, password ? "正在解鎖並開啟文件…" : "正在開啟文件…");
    try {
      await tabsSettled();
      const res = await apiPost("/api/doc/open", { path: filePath, password, new_tab: true, ...(addTab && { replace_blank: false }) });
      if (resume) res.document.resume_page = resume;
      if (view) res.document.resume_view = view;
      showOpenedDocument(res.document);
    } catch (err) {
      if (err.code === "PASSWORD_REQUIRED") {
        setLoading(false);
        if (password) toast("密碼不正確，請重新輸入。", "error");
        askPassword((pw) => openPathWithPassword(filePath, pw, { resume, view, addTab }), filePath);
        return;
      }
      toastFailure(err);
    } finally {
      setLoading(false);
    }
  }

  async function saveExportById(downloadId, fallbackUrl, fallbackFilename) {
    if (BOOT.hasNativeDialogs && downloadId) {
      try {
        const res = await apiPost("/api/download/save_as", { download_id: downloadId, use_dialog: true });
        if (res.gone) {
          toast("這個檔案已不在暫存中，請重新產生。", "error");
          return "gone";
        }
        if (res.cancelled) {
          toast("已取消儲存。");
          return;
        }
        if (res.saved_path) {
          showSaved(res.saved_path);
          return;
        }
      } catch (err) {
        toast(err.message, "error");
        return;
      }
    }
    triggerDownload(fallbackUrl, fallbackFilename);
  }

  async function openNativeOrBrowserFile() {
    if (BOOT.hasNativeDialogs) {
      try {
        const res = await apiPost("/api/dialogs/pick_open_pdf", { new_tab: true });
        if (res.cancelled) return;
        if (res.password_required && res.path) {
          askPassword((pw) => openPathWithPassword(res.path, pw), res.path);
          return;
        }
        if (res.document) showOpenedDocument(res.document);
      } catch (err) {
        toast(err.message, "error");
      }
    } else {
      $("input-open-pdf").value = "";
      $("input-open-pdf").click();
    }
  }

  // --- Merge Queue UI & Interactive Merge Ordering Modal ---
  // A list that was set aside, with files added to it since
  const hasKeptAndNew = (items) => items.some((item) => item.kept) && items.some((item) => !item.kept);

  function renderMergeItemsInto(containerEl, items) {
    if (!containerEl) return;
    containerEl.innerHTML = "";
    if (!items.length) {
      containerEl.innerHTML = '<div class="empty-hint">合併清單目前為空</div>';
      if (state.mergeQueue.can_restore) {
        const back = document.createElement("button");
        back.className = "btn btn-secondary btn-block";
        back.id = "btn-merge-restore";
        back.textContent = "還原剛才的清單";
        back.addEventListener("click", restoreMergeList);
        containerEl.appendChild(back);
      }
      return;
    }

    const mixed = hasKeptAndNew(items);
    items.forEach((item, index) => {
      const row = document.createElement("div");
      row.className = "merge-row";
      row.draggable = true;
      row.tabIndex = 0;
      row.dataset.id = item.id;
      row.title = item.name;
      const kindLabel = item.kind === "pdf" ? "PDF" : item.kind === "image" ? "圖片" : "Office";
      const pageLabel = item.pages != null ? `${item.pages} 頁` : item.kind === "office" ? "自動轉 PDF" : "自動偵測";
      row.innerHTML = `
        <svg class="ico merge-grip" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01"/></svg>
        <div class="merge-info">
          <div class="merge-name">${index + 1}. ${escapeHtml(item.name)}</div>
          <div class="merge-sub"><span class="kind-tag">${kindLabel}</span> ${mixed && item.kept ? "上次保留・" : ""}${pageLabel}・${formatBytes(item.size_bytes)}</div>
        </div>
        <button class="btn btn-xs btn-danger-text btn-del" title="移除" aria-label="移除「${escapeHtml(item.name)}」">✕</button>
      `;
      row.querySelector(".btn-del").addEventListener("click", async () => {
        const res = await apiPost("/api/merge/remove", { id: item.id });
        applyMergeQueue(res.merge_queue);
      });
      row.addEventListener("keydown", async (ev) => {
        const step = ev.altKey && { ArrowUp: -1, ArrowDown: 2 }[ev.key];
        if (!step) return;
        ev.preventDefault();
        ev.stopPropagation();
        await moveMergeItem(item.id, index + step);
        [...containerEl.children].find((one) => one.dataset.id === item.id)?.focus();
      });
      row.addEventListener("dragstart", (ev) => {
        ev.dataTransfer.effectAllowed = "move";
        ev.dataTransfer.setData("application/x-foldpdf-merge", item.id);
        state.mergeDragId = item.id;
        row.classList.add("is-dragged");
      });
      row.addEventListener("dragend", () => { state.mergeDragId = ""; markMergeSpot(containerEl, -1); row.classList.remove("is-dragged"); });
      containerEl.appendChild(row);
    });
  }

  async function restoreMergeList() {
    try {
      const res = await apiPost("/api/merge/restore");
      $("merge-filename").value = state.clearedMergeName || "";
      applyMergeQueue(res.merge_queue);
      // The same list again, and its result is still open: they belong together as before.
      if (state.mergeResult.settings === mergeSettings() && (state.tabs || []).some((t) => t.tab_id === state.mergeResult.tab)) {
        state.docFromMerge = true;
        syncMergeStatus();
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // The rows are dragged over the whole list, so the space between two of them counts as well.
  function markMergeSpot(listEl, at) {
    [...listEl.children].forEach((row, i) => {
      row.classList.toggle("drop-before", i === at);
      row.classList.toggle("drop-after", at === listEl.children.length && i === at - 1);
    });
  }
  function bindMergeListDrag(listEl) {
    const spot = (ev) => {
      const at = [...listEl.children].findIndex((row) => {
        const box = row.getBoundingClientRect();
        return ev.clientY < box.top + box.height / 2;
      });
      return at < 0 ? listEl.children.length : at;
    };
    listEl.addEventListener("dragover", (ev) => {
      if (!state.mergeDragId) return;  // Files from outside are taken by the window
      ev.preventDefault();
      ev.stopPropagation();
      ev.dataTransfer.dropEffect = "move";
      markMergeSpot(listEl, spot(ev));
    });
    listEl.addEventListener("dragleave", (ev) => { if (!listEl.contains(ev.relatedTarget)) markMergeSpot(listEl, -1); });
    listEl.addEventListener("drop", (ev) => {
      if (!state.mergeDragId) return;
      ev.preventDefault();
      ev.stopPropagation();
      const id = state.mergeDragId, at = spot(ev);
      state.mergeDragId = "";
      moveMergeItem(id, at);
    });
  }

  function applyMergeQueue(qState) {
    if ((qState.batch || 0) !== (state.mergeQueue.batch || 0)) {
      // Another merge from Explorer. The document from the last one stays as it is, in its own tab.
      state.docFromMerge = false;
      resetMergeFilename();
      closeMergeConfirmModal();
    }
    state.mergeQueue = qState;
    // Files that were merged already are not waiting for anything.
    const waiting = qState.merged ? 0 : qState.count;
    const badge = $("merge-count-badge");
    badge.textContent = String(qState.count);
    badge.classList.toggle("hidden", waiting === 0);

    const callout = $("home-queue-callout");
    if (callout) {
      callout.classList.toggle("hidden", waiting === 0);
      if (waiting > 0) {
        $("home-queue-title").textContent = `合併清單已有 ${qState.count} 個待合併檔案`;
        $("home-queue-desc").textContent = "可調整合併順序、增刪檔案，或按右側按鈕開始合併並預覽。";
      }
    }

    renderMergeItemsInto($("merge-list"), qState.items);
    $("merge-drag-hint").classList.toggle("hidden", qState.count < 2);
    for (const id of ["btn-merge-open-page", "btn-merge-sort-name", "btn-merge-sort-time", "btn-merge-clear"]) $(id).disabled = !qState.count;
    // Whatever is added to an empty list has nothing to do with the document from the last one.
    if (qState.count) state.clearedMergeName = $("merge-filename").value;
    else state.docFromMerge = false;
    if (mergePage?.isOpen()) mergePage.render();

    $("merge-kept-note").classList.toggle("hidden", !hasKeptAndNew(qState.items));
    $("merge-kept-text").textContent = `其中 ${qState.items.filter((item) => item.kept).length} 個是上次保留的檔案，會一起合併。`;

    syncMergeStatus();
    const hint = buildAutoMergePlaceholder(qState.items);
    if ($("merge-filename")) $("merge-filename").placeholder = hint;
    if ($("prep-merge-filename")) $("prep-merge-filename").placeholder = hint;
  }

  function mergeFilenameStem(items = state.mergeQueue?.items || []) {
    const first = items[0]?.filename || items[0]?.name || "";
    return first
      .replace(/\.[^.]+$/, "")
      .replace(/[\\/:*?"<>|]/g, "_")
      .trim()
      .slice(0, 32);
  }

  function buildAutoMergePlaceholder(items = state.mergeQueue?.items || []) {
    const stem = mergeFilenameStem(items);
    if (!stem) return "留空自動以首檔名＋合併時間命名";
    const suffix = items.length > 1 ? `_等${items.length}檔` : "";
    return `留空自動命名：${stem}${suffix}_合併_時間.pdf`;
  }

  function buildAutoMergeFilename(items = state.mergeQueue?.items || []) {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
    const stem = mergeFilenameStem(items);
    if (!stem) return `FoldPDF_合併_${stamp}.pdf`;
    const suffix = items.length > 1 ? `_等${items.length}檔` : "";
    return `${stem}${suffix}_合併_${stamp}.pdf`;
  }

  function resetMergeFilename() {
    if ($("merge-filename")) $("merge-filename").value = "";
    if ($("prep-merge-filename")) $("prep-merge-filename").value = "";
  }

  // Files from Explorer were chosen only for this page. A list from the panel is still needed there afterwards.
  function openMergePrepModal({ fromExplorer = false } = {}) {
    closeMergeConfirmModal();
    state.mergePageFromExplorer = fromExplorer;
    $("btn-prep-cancel").textContent = fromExplorer ? "關閉" : "返回";
    $("btn-prep-cancel").title = fromExplorer ? "關閉，不合併這些檔案" : "回到右側的合併清單，檔案與順序都會保留";
    $("btn-prep-later").classList.toggle("hidden", !fromExplorer);
    const modal = $("merge-prep-modal");
    if (!modal) return;
    $("prep-merge-filename").value = $("merge-filename").value || "";
    $("prep-merge-image-mode").value = $("merge-image-mode").value || "a4";
    $("prep-merge-bookmarks").checked = $("merge-add-bookmarks").checked;
    $("prep-merge-skip").checked = $("merge-skip-errors").checked;
    Editor?.finishInline();
    closePageContextMenu();
    applyMergeQueue(state.mergeQueue);
    modal.classList.remove("hidden");
    mergePage.opened();
  }

  function closeMergePrepModal() {
    const modal = $("merge-prep-modal");
    if (modal) modal.classList.add("hidden");
  }

  async function keepMergeList() {
    try {
      applyMergeQueue((await apiPost("/api/merge/keep")).merge_queue);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function syncPrepSettingsToDrawer() {
    if ($("prep-merge-filename")) {
      $("merge-filename").value = $("prep-merge-filename").value.trim();
    }
    if ($("prep-merge-image-mode")) {
      $("merge-image-mode").value = $("prep-merge-image-mode").value;
    }
    if ($("prep-merge-bookmarks")) {
      $("merge-add-bookmarks").checked = $("prep-merge-bookmarks").checked;
    }
    $("merge-skip-errors").checked = $("prep-merge-skip").checked;
  }

  function showMergeConfirmModal(res, sourceItems) {
    closeMergePrepModal();
    const modal = $("merge-confirm-modal");
    if (!modal) return;
    const totalPages = res.summary ? res.summary.total_pages : (res.document ? res.document.page_count : 0);
    const outName = (res.document && res.document.doc_name) || res.filename || "FoldPDF_合併結果.pdf";
    const items = (res.summary && res.summary.items) || [];
    const okCount = items.filter((it) => it.status === "ok").length || sourceItems.length;
    const errItems = items.filter((it) => it.status !== "ok");

    $("merge-confirm-subtitle").textContent = `已合併 ${okCount} 個檔案，共 ${totalPages} 頁（${formatBytes(res.size_bytes)}）`;
    $("merge-confirm-summary").innerHTML = `
      <div><strong>檔案名稱：</strong>${escapeHtml(outName)}</div>
      <div>尚未存檔。可以先檢查頁面，再從上方工具列儲存或列印。</div>
      ${errItems.length ? `<div style="color:var(--danger);margin-top:4px;">已略過 ${errItems.length} 個異常檔案</div>` : ""}
    `;
    const listEl = $("merge-confirm-items");
    listEl.innerHTML = "";
    const displayRows = sourceItems.length
      ? sourceItems.map((src, i) => ({
          name: src.name,
          pages: items[i] ? items[i].pages_added : src.pages,
          status: items[i] ? items[i].status : "ok",
        }))
      : items.map((it) => ({ name: it.name, pages: it.pages_added, status: it.status }));

    displayRows.forEach((row, i) => {
      const div = document.createElement("div");
      div.className = "merge-confirm-item";
      const badge = row.status === "ok" ? `${row.pages != null ? row.pages : "?"} 頁` : "略過";
      div.innerHTML = `
        <span class="merge-confirm-item-name" title="${escapeHtml(row.name)}">${i + 1}. ${escapeHtml(row.name)}</span>
        <span class="muted" style="flex-shrink:0;">${badge}</span>
      `;
      listEl.appendChild(div);
    });
    modal.classList.remove("hidden");
    $("btn-merge-modal-preview").focus();  // Enter goes on with the document
  }

  function closeMergeConfirmModal() {
    const modal = $("merge-confirm-modal");
    if (modal) modal.classList.add("hidden");
  }

  const mergeSettings = () => JSON.stringify([state.mergeQueue.items.map((item) => item.id), $("merge-filename").value.trim(),
    $("merge-image-mode").value, $("merge-add-bookmarks").checked, $("merge-skip-errors").checked]);
  // Merging again replaces the result it is a new version of, never another document or later edits.
  const mergeReplacesResult = () => Boolean(showsMergeResult() && state.doc.dirty &&
    state.doc.revision === state.mergeResult.revision && !Editor?.pending().total);

  // Says whether the document shows the list as it is now, right above the button that brings it up to date.
  function syncMergeStatus() {
    const box = $("merge-result-box"), run = $("btn-merge-run"), count = state.mergeQueue.count;
    const shown = Boolean(count && showsMergeResult());
    const changed = shown && state.mergeResult.settings !== mergeSettings();
    run.disabled = !count;
    run.textContent = changed ? "重新合併並更新預覽" : shown ? "重新合併" : "合併並開啟預覽";
    run.classList.toggle("btn-primary", !shown || changed);
    run.classList.toggle("btn-secondary", shown && !changed);
    box.classList.toggle("hidden", !shown);
    box.classList.toggle("needs-merge", changed);
    if (!shown) return;
    box.textContent = !changed ? `預覽與清單一致（共 ${state.mergeResult.pages} 頁）`
      : mergeReplacesResult() ? "清單或設定已變更，按下方按鈕更新預覽。"
      : "清單或設定已變更。目前的文件已修改或存檔，重新合併會開在新分頁。";
  }

  const showsMergeResult = () => Boolean(state.docFromMerge && state.doc.has_document && state.activeTabId === state.mergeResult.tab);

  async function runMergePreview({ isAuto = false } = {}) {
    if (!state.mergeQueue.count) return;
    if (state.autoMergeInFlight) return;
    state.autoMergeInFlight = true;
    const seqAtStart = state.mergeQueue.incoming_seq || 0;
    const itemsSnapshot = [...state.mergeQueue.items];
    const again = mergeReplacesResult(), settings = mergeSettings();
    const openNewTab = Boolean(state.doc.has_document && !again);
    setLoading(true, `正在合併 ${state.mergeQueue.count} 個檔案並載入預覽…`);
    let mergedRes = null;
    try {
      const res = await apiPost("/api/merge/execute", {
        filename: $("merge-filename").value.trim() || buildAutoMergeFilename(itemsSnapshot),
        image_page_mode: $("merge-image-mode").value,
        add_bookmarks: $("merge-add-bookmarks").checked,
        skip_errors: $("merge-skip-errors").checked,
        preview_only: true,
        open_in_new_tab: openNewTab,
      });
      mergedRes = res;
      state.lastAutoMergedSeq = Math.max(state.lastAutoMergedSeq, seqAtStart);
      if (res.merge_queue) applyMergeQueue(res.merge_queue);
      state.docFromMerge = true;
      state.selectedUids.clear();
      state.currentUid = null;
      if (res.document) {
        applyDocState(res.document, { animateOpen: !again, switchToReader: true });
        state.mergeResult = { tab: state.activeTabId, revision: state.doc.revision, settings, pages: res.summary.total_pages };
        if (!state.leftOpen) {
          setLeftOpen(true);
        }
      }
      // The list stays beside the result, to change the order or add files and merge again.
      if (state.activeDrawer !== "merge") openRightDrawer("merge");
      showPreviewBanner(`${again ? "已重新合併" : "合併完成"}，共 ${res.summary.total_pages} 頁（${formatBytes(res.size_bytes)}），尚未存檔。`);
      setBannerButtons("merge");
      syncMergeStatus();
    } catch (err) {
      state.lastAutoMergedSeq = Math.max(state.lastAutoMergedSeq, seqAtStart);
      toast(err.message, "error");
    } finally {
      state.autoMergeInFlight = false;
      setLoading(false);
      // An update of what is on the screen needs no questions, unless a file was left out.
      if (mergedRes && !(again && (mergedRes.summary?.items || []).every((item) => item.status === "ok"))) {
        showMergeConfirmModal(mergedRes, itemsSnapshot);
      }
    }
  }

  function scheduleExternalMergePrompt() {
    if (state.autoMergeTimer) clearTimeout(state.autoMergeTimer);
    const prepModal = $("merge-prep-modal");
    // If the merge ordering modal is already open, items are updated live via applyMergeQueue
    if (prepModal && !prepModal.classList.contains("hidden")) {
      state.lastAutoMergedSeq = Math.max(state.lastAutoMergedSeq, state.mergeQueue.incoming_seq || 0);
      return;
    }
    state.autoMergeTimer = setTimeout(() => {
      state.autoMergeTimer = null;
      if (state.mergeQueue.count > 0) {
        state.lastAutoMergedSeq = Math.max(state.lastAutoMergedSeq, state.mergeQueue.incoming_seq || 0);
        openMergePrepModal({ fromExplorer: true });
      }
    }, 350);
  }

  // To the place in front of the row that has this number now
  async function moveMergeItem(id, before) {
    const ids = state.mergeQueue.items.map((x) => x.id), from = ids.indexOf(id);
    const to = before > from ? before - 1 : before;
    if (from < 0 || to === from || to < 0 || to >= ids.length) return;
    ids.splice(from, 1);
    ids.splice(to, 0, id);
    try {
      applyMergeQueue((await apiPost("/api/merge/reorder", { ordered_ids: ids })).merge_queue);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  const MERGEABLE = /\.(pdf|png|jpe?g|bmp|tiff?|webp|docx?|xlsx?|pptx?)$/i;
  async function dropIntoMergeQueue(transfer) {
    try {
      const { files, fromFolder } = await window.collectDroppedFiles(transfer);
      const usable = fromFolder ? files.filter((f) => MERGEABLE.test(f.name)) : files;
      if (!usable.length) return toast("這個資料夾沒有可以合併的檔案。", "info");
      await uploadFilesToMergeQueue(usable);
    } catch {
      toast("無法讀取拖曳的資料夾，請改用合併面板的「＋ 加資料夾」。", "error");
    }
  }

  async function uploadFilesToMergeQueue(fileList) {
    const files = [...fileList];
    if (!files.length) return;
    setLoading(true, `正在加入 ${files.length} 個檔案…`);
    let added = 0;
    try {
      for (const f of files) {
        try {
          const b64 = await fileToBase64(f);
          const res = await apiPost("/api/merge/add", { filename: f.name, data_base64: b64 });
          applyMergeQueue(res.merge_queue);
          added++;
        } catch (err) {
          toast(`${f.name}：${err.message}`, "error");
        }
      }
      if (added > 0) {
        openRightDrawer("merge");
        // Beside a result the panel itself says what to press, where this message would cover the button.
        if (!showsMergeResult()) toast(`已加入 ${added} 個檔案，調整順序後按「合併並開啟預覽」。`, "success");
      }
    } finally {
      setLoading(false);
    }
  }

  // --- System Info & IPC Polling ---
  async function refreshSystemInfo() {
    try {
      const info = await apiGet("/api/info");
      $("app-version").textContent = `v${info.version}`;
      $("info-ver").textContent = `版本：${info.app_name} v${info.version}`;
      $("info-font").textContent = `繁中字型：${info.font_info || "預設"}`;
      const ocrInfo = $("info-ocr");
      if (ocrInfo) {
        if (!state.advanced.ocrEnabled) {
          ocrInfo.textContent = "離線 OCR：已在「檔案 → 進階」中停用";
        } else {
          ocrInfo.textContent = info.ocr_available
            ? "離線 OCR：RapidOCR（PP-OCRv6）已就緒"
            : "離線 OCR：缺少 RapidOCR、ONNX Runtime 或本機模型";
        }
      }
      $("info-msoffice").textContent = info.office.ms_office_available
        ? "MS Office：已偵測可用"
        : "MS Office：未偵測（Windows 裝有 Office 時自動啟用）";
      $("info-libreoffice").textContent = info.office.libreoffice_available
        ? "LibreOffice：可用"
        : "LibreOffice：未安裝";

      const sh = info.shell_integration;
      $("shell-note").textContent = sh.note || "";
      $("status-sendto").textContent = sh.supported ? (sh.sendto_installed ? "狀態：已啟用" : "狀態：尚未啟用") : "非 Windows 環境";
      $("status-ctx").textContent = sh.supported ? (sh.context_menu_installed ? "狀態：已啟用" : "狀態：尚未啟用") : "非 Windows 環境";
      ["btn-install-sendto", "btn-uninstall-sendto", "btn-install-ctx", "btn-uninstall-ctx", "btn-open-default-apps"].forEach((id) => {
        const el = $(id);
        if (el) el.disabled = !sh.supported;
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // --- Office-Style File -> Advanced Options ---
  function syncOcrUiState() {
    const enabled = state.advanced.ocrEnabled !== false;
    const runBtn = $("btn-run-ocr");
    if (runBtn) {
      runBtn.disabled = !enabled;
      runBtn.textContent = enabled ? "開始離線 OCR 辨識" : "離線 OCR 已在「檔案 → 進階」中停用";
    }
    const ocrInfo = $("info-ocr");
    if (ocrInfo && !enabled) {
      ocrInfo.textContent = "離線 OCR：已在「檔案 → 進階」中停用";
    }
  }

  function applyAdvancedRuntime({ prev = null } = {}) {
    const adv = state.advanced;
    if (Anim) {
      Anim.applyReducedMotion(adv.motion);
      Anim.applySkipSplash(adv.skipSplash);
    }
    const motionChk = $("chk-reduced-motion");
    if (motionChk) motionChk.checked = Boolean(adv.motion);
    const recChk = $("pref-recovery");
    if (recChk) recChk.checked = Boolean(adv.recovery);
    if (Editor?.setHistoryLimit) Editor.setHistoryLimit(adv.historyLimit);
    if (reader?.setTextLayerEnabled) reader.setTextLayerEnabled(adv.readerTextLayer);
    syncOcrUiState();

    if (prev) {
      if (prev.disableThumbnails !== adv.disableThumbnails) {
        if (adv.disableThumbnails && state.leftOpen) setLeftOpen(false);
        if (state.doc.has_document) renderThumbnails();
      }
      if (prev.lowMemoryPreview !== adv.lowMemoryPreview && state.doc.has_document && state.centerView === "reader") {
        renderMainPreview(false, { scrollToCurrent: true });
      }
      if (prev.ocrEnabled !== adv.ocrEnabled) {
        refreshSystemInfo();
      }
    }
  }

  function renderAdvancedStats(perf) {
    if (!perf) return;
    const cacheEl = $("adv-stat-cache");
    const ocrEl = $("adv-stat-ocr");
    const recEl = $("adv-stat-recovery");
    const tempEl = $("adv-stat-temp");
    if (cacheEl) {
      const lim = perf.limits || {};
      const maxMb = lim.max_render_bytes ? Math.round(lim.max_render_bytes / (1024 * 1024)) : 64;
      cacheEl.textContent = `${perf.cache_items || 0} 張 · ${formatBytes(perf.cache_bytes || 0)}（上限 ${maxMb} MB）`;
    }
    if (ocrEl) {
      if (!perf.ocr_enabled) ocrEl.textContent = "已停用（未載入）";
      else if (perf.ocr_loaded) ocrEl.textContent = "已載入記憶體";
      else if (perf.ocr_available) ocrEl.textContent = "待命（尚未載入）";
      else ocrEl.textContent = "未安裝模型";
    }
    if (recEl) {
      recEl.textContent = `${perf.recovery_files || 0} 份 · ${formatBytes(perf.recovery_bytes || 0)}`;
    }
    if (tempEl) {
      const dirs = Number(perf.orphan_temp_dirs || 0);
      const bytes = Number(perf.orphan_temp_bytes || 0);
      tempEl.textContent = dirs > 0 ? `${dirs} 個 · ${formatBytes(bytes)}` : "乾淨（0 個）";
    }
  }

  async function refreshAdvancedStats() {
    try {
      const perf = await apiGet("/api/workspace/performance");
      renderAdvancedStats(perf);
    } catch {
      /* Dialog stays usable even if stats call fails. */
    }
  }

  function syncAdvancedForm(values = state.advanced) {
    $("adv-ocr-enabled").checked = values.ocrEnabled !== false;
    $("adv-low-mem").checked = Boolean(values.lowMemoryPreview);
    $("adv-disable-thumbs").checked = Boolean(values.disableThumbnails);
    $("adv-reader-text").checked = values.readerTextLayer !== false;
    $("adv-selection-bar").checked = values.selectionBar !== false;
    $("adv-history-limit").value = String([1, 10, 40].includes(Number(values.historyLimit)) ? values.historyLimit : 40);
    $("adv-recovery").checked = values.recovery !== false;
    $("adv-reduced-motion").checked = Boolean(values.motion);
    $("adv-skip-splash").checked = Boolean(values.skipSplash);
  }

  function readAdvancedForm() {
    const limit = parseInt($("adv-history-limit").value, 10);
    return {
      ocrEnabled: $("adv-ocr-enabled").checked,
      lowMemoryPreview: $("adv-low-mem").checked,
      disableThumbnails: $("adv-disable-thumbs").checked,
      readerTextLayer: $("adv-reader-text").checked,
      selectionBar: $("adv-selection-bar").checked,
      historyLimit: [1, 10, 40].includes(limit) ? limit : 40,
      recovery: $("adv-recovery").checked,
      motion: $("adv-reduced-motion").checked,
      skipSplash: $("adv-skip-splash").checked,
    };
  }

  function openAdvancedDialog() {
    const dlg = $("advanced-dialog");
    if (!dlg) return;
    // Pull live state of shared checkboxes from right settings drawer in case changed there.
    const recChk = $("pref-recovery");
    if (recChk) state.advanced.recovery = recChk.checked;
    if (Anim) state.advanced.motion = Anim.isReducedMotion();
    syncAdvancedForm(state.advanced);
    const releaseStatus = $("adv-release-status");
    if (releaseStatus) releaseStatus.textContent = "";
    document.querySelectorAll(".adv-nav-item").forEach((b, i) => b.classList.toggle("active", i === 0));
    const body = $("adv-body");
    if (body) body.scrollTop = 0;
    if (!dlg.open) dlg.showModal();
    refreshAdvancedStats();
  }

  async function saveAdvancedFromDialog() {
    const prev = { ...state.advanced };
    const next = readAdvancedForm();
    const saveBtn = $("adv-save");
    saveBtn.disabled = true;
    try {
      const res = await apiPost("/api/workspace/settings", next);
      Object.assign(prefs, res.preferences || next);
      state.advanced = { ...next };
      applyAdvancedRuntime({ prev });
      if (res.performance) renderAdvancedStats(res.performance);
      if (prev.historyLimit !== next.historyLimit && state.doc.has_document) {
        const fresh = await apiGet("/api/state");
        if (fresh?.document?.has_document) {
          state.doc.history = fresh.document.history;
          state.doc.history_index = fresh.document.history_index;
          state.doc.can_undo = fresh.document.can_undo;
          state.doc.can_redo = fresh.document.can_redo;
          syncEditControls();
          renderDocHistory();
        }
      }
      $("advanced-dialog").close();
      toast("已儲存進階效能與資源設定。", "success");
    } catch (err) {
      toast(err.message || "無法儲存進階設定。", "error");
    } finally {
      saveBtn.disabled = false;
    }
  }

  async function releaseMemoryNow() {
    const btn = $("adv-release-mem");
    const statusEl = $("adv-release-status");
    btn.disabled = true;
    try {
      const res = await apiPost("/api/workspace/release_memory", {});
      renderAdvancedStats(res.performance);
      const parts = [`已清空預覽快取（${formatBytes(res.freed_cache_bytes || 0)}）`];
      if (res.unloaded_ocr) parts.push("已卸載 OCR 模型");
      if (res.removed_temp_dirs > 0) {
        parts.push(`已清理 ${res.removed_temp_dirs} 個殘留暫存（${formatBytes(res.freed_temp_bytes || 0)}）`);
      }
      const msg = parts.join("、") + "。";
      if (statusEl) statusEl.textContent = msg;
      toast(msg, "success");
    } catch (err) {
      toast(err.message || "釋放記憶體失敗。", "error");
    } finally {
      btn.disabled = false;
    }
  }

  // --- Side-by-Side PDF Comparison ---
  const compareState = {
    oldFile: null, // { kind: "path", path, name } | { kind: "blob", file, name }
    newFile: null,
    compareId: "",
    result: null,
    pageIndex: 0,
    flatChanges: [],
    activeChangeId: "",
    syncingScroll: false,
    observers: [],
    zoomMode: "fit-width",
    zoom: 1,
    only: "",  // One kind of differences, or all
    words: Boolean(prefs.compareWords),  // Also marks single words where a whole paragraph is another one
  };
  const DIFF_KINDS = { replace: "修改", insert: "新增", delete: "刪除", move: "移動", visual: "視覺" };
  const shownChanges = () => compareState.flatChanges.filter((chg) => !compareState.only || chg.kind === compareState.only);

  // A paragraph that is mostly another one is one change. Word by word, what it consists of takes its place.
  const inWords = () => compareState.words;
  const pageChanges = (page) => (page.changes || []).flatMap((chg) => (inWords() && chg.parts?.length ? chg.parts.map((part, i) => (i ? part : { ...part, alert: chg.alert })) : [chg]));
  function gatherChanges() {
    // A header that changed on every page is told once.
    compareState.flatChanges = (compareState.result.pages || []).flatMap(pageChanges).filter((chg) => !chg.repeat_of);
    const blocks = compareState.result.pages.some((page) => page.changes?.some((chg) => chg.parts?.length));
    $("cmp-detail").hidden = !blocks;
    for (const input of $("cmp-detail").querySelectorAll("input")) input.checked = (input.value === "words") === inWords();
  }

  function setCompareDetail(words) {
    const page = compareState.pageIndex, chosen = compareState.flatChanges.find((chg) => chg.id === compareState.activeChangeId);
    workspace.savePrefs({ compareWords: words });
    compareState.words = words;
    gatherChanges();
    // The same place stays chosen, as a whole or by its first word.
    const ids = compareState.flatChanges.map((chg) => chg.id), id = chosen?.id || "";
    compareState.activeChangeId = ids.find((other) => other === id || other.startsWith(`${id}_`) || id.startsWith(`${other}_`)) || ids[0] || "";
    renderCompareDiffList();
    renderAllComparePages(page);
    if (compareState.activeChangeId) focusCompareChange(compareState.activeChangeId, { scrollDiffList: true });
  }

  // After comparing, the list takes the place of what was chosen for it.
  function showCompareSources(open) {
    const list = !open && Boolean(compareState.result);
    $("drawer-compare").classList.toggle("has-result", list);
    $("cmp-source-card").hidden = list;
    $("cmp-chosen").hidden = !list;
    if (!list) return;
    $("cmp-chosen-old").textContent = $("cmp-chosen-old").title = compareState.result.old_name;
    $("cmp-chosen-new").textContent = $("cmp-chosen-new").title = compareState.result.new_name;
  }

  // Two texts as pieces that are the same or not. Long equal stretches are left out where only the change matters.
  function differingPieces(before, after) {
    const a = [...before], b = [...after];
    let head = 0, tail = 0;
    while (head < a.length && head < b.length && a[head] === b[head]) head++;
    while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
    const x = a.slice(head, a.length - tail), y = b.slice(head, b.length - tail), kept = [new Set(), new Set()];
    if (x.length * y.length <= 400000) {
      const best = Array.from({ length: x.length + 1 }, () => new Uint16Array(y.length + 1));
      for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) best[i][j] = x[i] === y[j] ? best[i + 1][j + 1] + 1 : Math.max(best[i + 1][j], best[i][j + 1]);
      const runs = [];
      for (let i = 0, j = 0; i < x.length && j < y.length;) {
        if (x[i] === y[j]) {
          const last = runs.at(-1);
          if (last && last[0] + last[2] === i && last[1] + last[2] === j) last[2]++;
          else runs.push([i, j, 1]);
          i++; j++;
        } else if (best[i + 1][j] >= best[i][j + 1]) i++;
        else j++;
      }
      // A single letter in common says nothing.
      for (const [i, j, n] of runs) if (n > 1) for (let k = 0; k < n; k++) { kept[0].add(i + k); kept[1].add(j + k); }
    }
    const pieces = (all, part, same) => {
      const out = [];
      all.forEach((ch, i) => {
        const equal = i < head || i >= head + part.length || same.has(i - head);
        if (out.at(-1)?.equal === equal) out.at(-1).text += ch;
        else out.push({ equal, text: ch });
      });
      return out;
    };
    return [pieces(a, x, kept[0]), pieces(b, y, kept[1])];
  }

  function differenceLine(label, pieces) {
    const line = document.createElement("div"), name = document.createElement("small"), words = document.createElement("span");
    line.className = "cmp-diff-line";
    name.textContent = label;
    pieces.forEach(({ equal, plain, text }, i) => {
      if (plain) words.append(text);
      else if (!equal) {
        const mark = document.createElement("mark");
        mark.textContent = text;
        words.append(mark);
      } else if ([...text].length > 26) {
        // The rest is there when the entry is chosen.
        const all = [...text], cut = document.createElement("span"), start = i ? 9 : 0, end = i < pieces.length - 1 ? 9 : 0;
        cut.className = "cmp-diff-rest";
        cut.textContent = all.slice(start, end ? -end : undefined).join("");
        words.append(all.slice(0, start).join(""), cut, end ? all.slice(-end).join("") : "");
      } else words.append(text);
    });
    line.append(name, words);
    return line;
  }

  const comparing = () => state.centerView === "compare" && Boolean(compareState.result?.pages?.length);
  const comparePanes = () => [$("cmp-scroll-old"), $("cmp-scroll-new")];

  // Both sides share one zoom, so equal letters are equally large.
  function compareZoom(page) {
    if (compareState.zoomMode === "custom") return compareState.zoom;
    const panes = comparePanes(), wide = Math.max(page.old_width, page.new_width) || 595, tall = Math.max(page.old_height, page.new_height) || 842;
    const fit = Math.max(200, Math.min(...panes.map((el) => el.clientWidth)) - 40) / wide;
    const whole = Math.max(200, Math.min(...panes.map((el) => el.clientHeight)) - 56) / tall;
    return Math.max(0.02, Math.min(MAX_ZOOM / 100, compareState.zoomMode === "fit-page" ? Math.min(fit, whole) : fit));
  }

  function setCompareZoom(value) {
    if (value === "fit-width" || value === "fit-page") compareState.zoomMode = value;
    else {
      const now = Math.round(compareZoom(compareState.result.pages[compareState.pageIndex]) * 100);
      const percent = value === "in" ? Math.floor(now / 10 + 1) * 10 : value === "out" ? Math.ceil(now / 10 - 1) * 10 : Number(value);
      if (!Number.isFinite(percent)) return;
      compareState.zoomMode = "custom";
      compareState.zoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, percent)) / 100;
    }
    sizeComparePages();
  }

  // Gives the pages their size. What is at the top of the view stays there.
  function sizeComparePages() {
    const panes = comparePanes();
    if (!comparing() || !panes[0].clientWidth) return;
    const slotOf = (pane) => pane.querySelector(`.compare-page-slot[data-page-index="${compareState.pageIndex}"]`);
    const held = panes.map((pane) => {
      const slot = slotOf(pane), spare = pane.scrollWidth - pane.clientWidth;
      return { down: slot ? (pane.scrollTop - slot.offsetTop) / slot.offsetHeight : 0, across: spare > 4 ? pane.scrollLeft / spare : 0.5 };
    });
    compareState.result.pages.forEach((page, i) => {
      const zoom = compareZoom(page), sides = [["old", page.old_width, page.old_height], ["new", page.new_width, page.new_height]];
      const size = sides.map(([, w, h]) => [Math.round((w || page.old_width || page.new_width || 595) * zoom), Math.round((h || page.old_height || page.new_height || 842) * zoom)]);
      const tall = Math.max(size[0][1], size[1][1]);
      panes.forEach((pane, side) => {
        const slot = pane.children[i], sheet = slot?.querySelector(".compare-canvas-wrap, .compare-empty-page");
        if (!sheet) return;
        slot.style.minHeight = `${tall + 28}px`;
        sheet.style.width = `${size[side][0]}px`;
        if (sheet.classList.contains("compare-empty-page")) return void (sheet.style.minHeight = `${tall}px`);
        const img = sheet.querySelector("img"), src = compareRenderUrl(sides[side][0], page[`${sides[side][0]}_page_index`], zoom);
        if (img.dataset.src === src) return;
        img.dataset.src = src;
        img.dataset.loaded = "";
      });
    });
    compareState.syncingScroll = true;
    panes.forEach((pane, side) => {
      const slot = slotOf(pane);
      if (slot) pane.scrollTop = slot.offsetTop + held[side].down * slot.offsetHeight;
      pane.scrollLeft = held[side].across * (pane.scrollWidth - pane.clientWidth);
    });
    setTimeout(() => { compareState.syncingScroll = false; }, 60);
    loadComparePageImages(compareState.pageIndex);
    syncZoomControl();
  }

  // While comparing, the toolbar pages and zooms the comparison. The rest of it belongs to documents that are not on screen.
  const NOT_FOR_COMPARING = ["btn-find", "btn-speech", "btn-undo", "btn-redo", "btn-two-page", "btn-cover-page", "btn-split-view",
    "btn-rotate-left", "btn-rotate-right", "btn-insert-blank", "btn-insert-file", "btn-history"];
  function syncCompareBar() {
    if (IS_SPLIT_PANE) return;
    const on = comparing();
    document.body.classList.toggle("is-comparing", on);
    for (const id of NOT_FOR_COMPARING) $(id).inert = on;
    if (!on) return;
    const at = compareState.pageIndex + 1, total = compareState.result.pages.length;
    for (const id of ["input-page-jump", "btn-fit-page", "btn-fit-width"]) $(id).disabled = false;
    if (document.activeElement !== $("input-page-jump")) $("input-page-jump").value = String(at);
    $("page-total-label").textContent = String(total);
    $("btn-prev-page").disabled = at <= 1;
    $("btn-next-page").disabled = at >= total;
    syncZoomControl();
  }

  function disconnectCompareObservers() {
    for (const obs of compareState.observers || []) {
      try { obs.disconnect(); } catch (_) {}
    }
    compareState.observers = [];
  }

  // The whole name of what is chosen on each side, whether a tab or a file
  function showCompareNames() {
    for (const side of ["old", "new"]) {
      const source = $(`cmp-${side}-source`).value, name = $(`cmp-${side}-file-name`);
      const tab = state.tabs.find((other) => source === `tab:${other.tab_id}`);
      const text = tab ? tab.doc_name : source === "file" ? compareState[`${side}File`]?.name : "";
      name.textContent = text || (state.tabs.some((other) => other.page_count > 0) ? "拖入檔案、上方分頁或頁面，也可以按「瀏覽」" : "拖入檔案或最近開啟的文件，也可以按「瀏覽」");
      name.classList.toggle("is-empty", !text);
      $(`btn-cmp-remove-${side}`).hidden = !text;
    }
  }

  function setCompareFile(side, picked) {
    compareState[`${side}File`] = picked;
    $(`cmp-${side}-source`).value = "file";
    showCompareNames();
  }

  function swapCompareSides() {
    const sources = ["old", "new"].map((side) => $(`cmp-${side}-source`)), [left, right] = sources.map((el) => el.value);
    [compareState.oldFile, compareState.newFile] = [compareState.newFile, compareState.oldFile];
    [sources[0].value, sources[1].value] = [right, left];
    showCompareNames();
  }

  async function addTabsToMerge(tabs) {
    for (const tab of tabs) {
      const child = state.splitOpen && tab.tab_id === state.splitTabId && getSplitChild(), here = child || tab.tab_id === state.activeTabId;
      if (here ? !await (child || Editor).fitsPages() : Editor.tooLong(tab.tab_id).length) {
        if (!here) toast(`「${tab.doc_name}」有文字框超出頁面，請先切換到該文件調整。`, "error");
        return;
      }
    }
    setLoading(true, `正在加入 ${tabs.length} 份文件…`);
    try {
      const res = await apiPost("/api/merge/add_tabs", { tabs: tabs.map((tab) => ({ tab_id: tab.tab_id, annotations: drawnOn(tab.tab_id) })) });
      applyMergeQueue(res.merge_queue);
      if (!showsMergeResult()) toast(`已加入${tabs.map((tab) => `「${tab.doc_name}」`).join("與")}目前的內容。`, "success");
    } catch (err) {
      toast(err.message || "加入合併清單失敗。", "error");
    } finally {
      setLoading(false);
    }
  }

  // People drag what they see to where it should go: a tab, a small page or the page itself onto a box of the tool.
  // Each stands for its whole document.
  const TAKES_DOCUMENTS = ["merge", "compare", ...Object.keys(DOCUMENT_BOXES)];

  function toolDropAt(x, y) {
    const at = IS_SPLIT_PANE ? null : document.elementFromPoint(x, y);
    if (at?.closest("#drawer-merge.active")) return { tool: "merge" };
    let box = at?.closest(".doc-dropzone");
    if (at === $("split-pane-frame") && state.rightTools in DOCUMENT_BOXES) {
      // The panel for the right document lies in its own window.
      const frame = at.getBoundingClientRect();
      box = at.contentDocument?.elementFromPoint(x - frame.left, y - frame.top)?.closest(".doc-dropzone");
    }
    if (box) return { tool: "open", name: toolInUse() };
    if (!at?.closest("#cmp-source-card")) return null;
    return { tool: "compare", side: at.closest(".cmp-side")?.dataset.side || (compareSideChosen("old") ? "new" : "old") };
  }

  function markToolDrop(zone) {
    $("merge-dropzone").classList.toggle("is-over", zone?.tool === "merge");
    for (const page of [document, $("split-pane-frame")?.contentDocument]) page?.querySelectorAll(".doc-dropzone").forEach((el) => el.classList.toggle("is-over", zone?.tool === "open"));
    for (const el of document.querySelectorAll(".cmp-side")) el.classList.toggle("is-over", zone?.tool === "compare" && el.dataset.side === zone.side);
  }

  // The document that was pulled onto the box is the one the tool works on.
  async function workOnDocument(tabId) {
    if (tabId === currentTabId() && !documentHidden()) return toast(`這個工具已經在處理「${state.tabs.find((tab) => tab.tab_id === tabId)?.doc_name || ""}」。`);
    await inTurn(() => switchDocTab(tabId));
    if (toolInUse() === "redact") openRightDrawer("redact");  // Areas can be marked right away.
  }

  function dropOnTool(zone, tabIds, pulled = tabIds[0]) {
    markToolDrop(null);
    if (zone?.tool === "open") return workOnDocument(pulled);
    const tabs = tabIds.map((id) => state.tabs.find((tab) => tab.tab_id === id && tab.page_count > 0)).filter(Boolean);
    if (!zone || !tabs.length) return;
    if (zone.tool === "merge" && state.docFromMerge && tabs.some((tab) => tab.tab_id === state.mergeResult.tab)) toast("這份文件就是合併結果，不能再加入自己的清單。");
    else if (zone.tool === "merge") addTabsToMerge(tabs);
    else if (tabs.length > 1) ["old", "new"].forEach((side, i) => useTabForCompare(side, tabs[i].tab_id));
    else useTabForCompare(zone.side, tabs[0].tab_id);
  }

  // A file of the lists on the home page, which need not be open
  async function dropFileOnTool(zone, path) {
    const name = path.split(/[\\/]/).pop();
    if (zone.tool === "open") {
      droppedOn = { tool: zone.name, at: Date.now() };
      return openRecent(path);
    }
    if (zone.tool === "compare") return /\.pdf$/i.test(name) ? setCompareFile(zone.side, { kind: "path", path, name }) : toast("只能比對 PDF 檔案。", "error");
    try {
      const res = await apiPost("/api/merge/add", { paths: [path] });
      applyMergeQueue(res.merge_queue);
      if (res.merge_queue.added_count) toast(`已加入「${name}」。`, "success");
      else toast(`找不到「${name}」，檔案可能已移動或刪除。`, "error");
    } catch (err) { toast(err.message || "加入合併清單失敗。", "error"); }
  }

  let pageGhost = null;
  const toolBoxes = {
    textOf: "",  // The document whose selected words are being dragged
    // The name goes along with the pointer: all the way when nothing else can be meant, else over a box.
    over(x, y, name, always = false) {
      const zone = toolDropAt(x, y), shown = Boolean(zone) || always;
      if (!shown) this.away();
      markToolDrop(zone);
      if (shown && !pageGhost) {
        pageGhost = document.createElement("div");
        pageGhost.className = "tab-ghost";
        pageGhost.textContent = name;
        document.body.append(pageGhost);
      }
      if (pageGhost) pageGhost.style.transform = `translate(${Math.min(x + 12, innerWidth - pageGhost.offsetWidth - 8)}px, ${y + 14}px)`;
      document.body.classList.toggle("is-tab-dragging", shown);
      return Boolean(zone);
    },
    away() {
      pageGhost?.remove();
      pageGhost = null;
      markToolDrop(null);
      document.body.classList.remove("is-tab-dragging");
    },
    drop(x, y, tabId) {
      const zone = toolDropAt(x, y);
      this.away();
      dropOnTool(zone, [tabId]);
    },
  };

  // Pressing on a page and pulling it onto a box of the tool. Until it is there, the same movement selects text as ever.
  function bindPagePull() {
    const boxes = () => (IS_SPLIT_PANE ? window.parent?.__foldpdfSplitHost?.toolBoxes : toolBoxes);
    const place = (ev) => {
      const frame = IS_SPLIT_PANE ? window.frameElement.getBoundingClientRect() : { left: 0, top: 0 };
      return [ev.clientX + frame.left, ev.clientY + frame.top];
    };
    $("reader-scroll").addEventListener("pointerdown", (down) => {
      if (down.button !== 0 || down.pointerType === "touch" || Editor.getMode() || !down.target.closest(".preview-canvas-wrap") ||
        down.target.closest(".shape-hit, .shape-frame, .shape-grip, .overlay-draft-item, input, select, textarea, button, a")) return;
      const tabId = splitPinnedTabId || state.activeTabId;
      let over = false;
      const move = (ev) => {
        if (!(ev.buttons & 1)) return stop();
        over = boxes()?.over(...place(ev), state.tabs.find((tab) => tab.tab_id === tabId)?.doc_name || state.doc.doc_name || "");
        if (over) window.getSelection()?.removeAllRanges();
      };
      const up = (ev) => {
        stop();
        if (over) boxes().drop(...place(ev), tabId);
      };
      const stop = () => {
        boxes()?.away();
        for (const [name, run] of [["pointermove", move], ["pointerup", up], ["pointercancel", stop], ["blur", stop]]) window.removeEventListener(name, run);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", stop);
      window.addEventListener("blur", stop);
    });
    // Pressed on words that are selected already, the browser drags those words. The page is meant all the same.
    $("reader-scroll").addEventListener("dragstart", (ev) => {
      if (boxes() && (ev.target.nodeType === Node.TEXT_NODE || ev.target.closest?.(".preview-canvas-wrap"))) boxes().textOf = splitPinnedTabId || state.activeTabId;
    });
    $("reader-scroll").addEventListener("dragend", () => {
      if (boxes()) boxes().textOf = "";
    });
  }

  // The files listed on the home page, recent or starred
  function bindRowPull() {
    $("recent-list").addEventListener("pointerdown", (down) => {
      const path = down.target.closest(".home-recent-row")?.dataset.path;
      if (!path || down.button !== 0 || down.pointerType === "touch" || down.target.closest(".home-recent-actions")) return;
      if (!state.rightOpen || !TAKES_DOCUMENTS.includes(state.activeDrawer)) return;
      let pulled = false;
      const move = (ev) => {
        if (!(ev.buttons & 1)) return stop();
        pulled = pulled || Math.hypot(ev.clientX - down.clientX, ev.clientY - down.clientY) >= 6;
        if (!pulled) return;
        toolBoxes.over(ev.clientX, ev.clientY, path.split(/[\\/]/).pop(), true);
        window.getSelection()?.removeAllRanges();
      };
      const up = (ev) => {
        const zone = pulled && toolDropAt(ev.clientX, ev.clientY);
        stop();
        if (zone) return dropFileOnTool(zone, path);
        // Let go on its own name again it was not meant to be opened.
        if (pulled) {
          const quiet = (click) => { click.preventDefault(); click.stopImmediatePropagation(); };
          window.addEventListener("click", quiet, { capture: true, once: true });
          setTimeout(() => window.removeEventListener("click", quiet, true));
        }
      };
      const stop = () => {
        toolBoxes.away();
        for (const [name, run] of [["pointermove", move], ["pointerup", up], ["pointercancel", stop], ["blur", stop]]) window.removeEventListener(name, run);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", stop);
      window.addEventListener("blur", stop);
    });
  }

  // The small pages at the side, of either document of a split
  function bindThumbnailPull() {
    const pulled = (ev) => (ev.dataTransfer?.types.includes(pageDragType) ? draggedPages()?.expected_tab_id : toolBoxes.textOf) || "";
    const zoneOf = (ev) => (pulled(ev) ? toolDropAt(ev.clientX, ev.clientY) : null);
    document.addEventListener("dragover", (ev) => {
      if (!pulled(ev)) return;
      const zone = zoneOf(ev);
      markToolDrop(zone);
      if (!zone) return;
      ev.preventDefault();
      ev.dataTransfer.dropEffect = "copy";
    });
    document.addEventListener("drop", (ev) => {
      const zone = zoneOf(ev);
      if (!zone) return;
      ev.preventDefault();
      ev.stopPropagation();  // It is no file.
      dropOnTool(zone, [pulled(ev)]);
      toolBoxes.textOf = "";
    }, true);
    document.addEventListener("dragend", () => {
      toolBoxes.textOf = "";
      markToolDrop(null);
    });
  }

  function useTabForCompare(side, tabId) {
    const source = $(`cmp-${side}-source`), other = $(`cmp-${side === "old" ? "new" : "old"}-source`);
    if (![...source.options].some((opt) => opt.value === `tab:${tabId}`)) return;
    source.value = `tab:${tabId}`;
    if (other.value === source.value) {  // The same document on both sides tells nothing.
      other.value = "file";
      compareState[side === "old" ? "newFile" : "oldFile"] = null;
    }
    showCompareNames();
  }

  const compareSideChosen = (side) => $(`cmp-${side}-source`).value !== "file" || Boolean(compareState[`${side}File`]);

  // Files dropped on the panel. One goes to the side it was dropped on, two fill both, the one changed earlier on the left.
  function dropIntoCompare(files, side, paths) {
    let picked = files.map((file, i) => ({ file, item: paths?.[i] ? { kind: "path", path: paths[i], name: file.name } : { kind: "blob", file, name: file.name } }))
      .filter(({ file }) => /\.pdf$/i.test(file.name));
    if (!picked.length) return toast("只能比對 PDF 檔案。", "error");
    showCompareSources(true);
    if (picked.length > 1) {
      if (picked.length > 2) toast("一次只能比對兩份，已選用前兩份 PDF。");
      picked = picked.slice(0, 2).sort((a, b) => a.file.lastModified - b.file.lastModified || a.file.name.localeCompare(b.file.name, "zh-Hant", { numeric: true }));
      setCompareFile("old", picked[0].item);
      setCompareFile("new", picked[1].item);
    } else setCompareFile(side || (compareSideChosen("old") ? "new" : "old"), picked[0].item);
  }

  function refreshCompareSources() {
    const oldSel = $("cmp-old-source");
    const newSel = $("cmp-new-source");
    if (!oldSel || !newSel) return;
    const openTabs = (state.tabs || []).filter((t) => t.page_count > 0);
    // An open list is only built again when it has changed.
    const listed = JSON.stringify(openTabs.map((tab) => [tab.tab_id, tab.doc_name, tab.page_count]));
    if (oldSel.dataset.listed === listed) return;
    oldSel.dataset.listed = listed;
    // Neither side is filled in by itself. Which of two documents is the older one is for the user to say.
    for (const sel of [oldSel, newSel]) {
      const chosen = sel.value;
      sel.replaceChildren();
      const fileOpt = document.createElement("option");
      fileOpt.value = "file";
      fileOpt.textContent = "電腦檔案";
      sel.appendChild(fileOpt);
      openTabs.forEach((tab) => {
        const opt = document.createElement("option");
        opt.value = `tab:${tab.tab_id}`;
        opt.textContent = `分頁：${tab.doc_name}（${tab.page_count} 頁）`;
        sel.appendChild(opt);
      });
      sel.value = [...sel.options].some((opt) => opt.value === chosen) ? chosen : "file";
    }
    showCompareNames();
  }

  async function pickCompareFile(side) {
    if (BOOT.hasNativeDialogs) {
      try {
        const res = await apiPost("/api/dialogs/pick_compare_file", {});
        if (res.cancelled) return;
        setCompareFile(side, { kind: "path", path: res.path, name: res.filename });
      } catch (err) {
        toast(err.message || "選擇檔案失敗。", "error");
      }
      return;
    }
    const inp = $(`input-cmp-${side}`);
    if (inp) {
      inp.value = "";
      inp.click();
    }
  }

  function compareRenderUrl(side, pageIndex, zoom = 1) {
    const sharp = zoom * devicePixelRatio, scale = state.advanced?.lowMemoryPreview ? 1.1 : [1.45, 2.2].find((s) => s >= sharp * 0.95) || 3;
    return `/api/compare/render?id=${encodeURIComponent(compareState.compareId)}&side=${side}&page=${pageIndex}&scale=${scale}&token=${encodeURIComponent(BOOT.token)}`;
  }

  function loadCompareImage(img) {
    if (!img || !img.dataset.src || img.dataset.loaded === "1") return;
    img.dataset.loaded = "1";
    if (!img.src) return void (img.src = img.dataset.src);
    // A sharper picture takes the place of the old one when it is there.
    const next = new Image(), src = img.dataset.src;
    next.onload = () => { if (img.dataset.src === src) img.src = src; };
    next.src = src;
  }

  function loadComparePageImages(centerPageIndex) {
    const targets = [centerPageIndex - 1, centerPageIndex, centerPageIndex + 1];
    for (const side of ["old", "new"]) {
      const scrollEl = $(`cmp-scroll-${side}`);
      if (!scrollEl) continue;
      for (const idx of targets) {
        if (idx < 0) continue;
        const img = scrollEl.querySelector(`.compare-page-slot[data-page-index="${idx}"] img`);
        if (img) loadCompareImage(img);
      }
    }
  }

  function updateCompareHeaderForPage(pageIndex) {
    const res = compareState.result;
    if (!res || !res.pages?.length) return;
    const total = res.pages.length;
    const clamped = Math.max(0, Math.min(total - 1, pageIndex));
    compareState.pageIndex = clamped;
    const pageInfo = res.pages[clamped];

    $("cmp-old-label").textContent = res.old_name || "舊版.pdf";
    $("cmp-new-label").textContent = res.new_name || "新版.pdf";
    $("cmp-page-indicator").textContent = `第 ${pageInfo.page_number} / ${total} 頁`;
    $("btn-cmp-prev-page").disabled = clamped <= 0;
    $("btn-cmp-next-page").disabled = clamped >= total - 1;
    const hasChanges = compareState.flatChanges.length > 0;
    $("btn-cmp-prev-diff").disabled = !hasChanges;
    $("btn-cmp-next-diff").disabled = !hasChanges;

    const setSideMeta = (side) => {
      const metaEl = $(`cmp-${side}-page-meta`);
      if (!metaEl) return;
      const pIdx = side === "old" ? pageInfo.old_page_index : pageInfo.new_page_index;
      if (pIdx === null || pIdx === undefined) {
        metaEl.textContent = side === "old" ? "舊版無此頁" : "新版已刪除";
        return;
      }
      const w = side === "old" ? pageInfo.old_width : pageInfo.new_width;
      const h = side === "old" ? pageInfo.old_height : pageInfo.new_height;
      const mmW = Math.round((w || 595) * 25.4 / 72);
      const mmH = Math.round((h || 842) * 25.4 / 72);
      metaEl.textContent = `第 ${pIdx + 1} 頁 · ${mmW} × ${mmH} mm`;
    };
    setSideMeta("old");
    setSideMeta("new");
    syncCompareBar();
  }

  function buildComparePageSlot(side, pageInfo, pageIndex) {
    const slot = document.createElement("div");
    slot.className = "compare-page-slot";
    slot.dataset.pageIndex = String(pageIndex);

    const tag = document.createElement("div");
    tag.className = "compare-page-tag";
    const numSpan = document.createElement("span");
    const ownIndex = side === "old" ? pageInfo.old_page_index : pageInfo.new_page_index;
    numSpan.textContent = ownIndex === null || ownIndex === undefined ? "沒有對應的頁面" : `第 ${ownIndex + 1} 頁`;
    tag.appendChild(numSpan);

    const badge = document.createElement("span");
    const changeCount = pageChanges(pageInfo).length;
    if (pageInfo.status === "added") {
      badge.className = "cmp-page-badge has-diff";
      badge.textContent = "新版新增頁";
    } else if (pageInfo.status === "removed") {
      badge.className = "cmp-page-badge has-diff";
      badge.textContent = "舊版已刪頁";
    } else if (changeCount > 0) {
      badge.className = "cmp-page-badge has-diff";
      badge.textContent = `${changeCount} 處差異`;
    } else if (pageInfo.failed) {
      badge.className = "cmp-page-badge has-diff";
      badge.textContent = "未完成比對";
    } else {
      badge.className = "cmp-page-badge";
      badge.textContent = "未偵測到差異";
    }
    tag.appendChild(badge);
    slot.appendChild(tag);

    const pageIdx = side === "old" ? pageInfo.old_page_index : pageInfo.new_page_index;
    const w = side === "old" ? pageInfo.old_width : pageInfo.new_width;
    const h = side === "old" ? pageInfo.old_height : pageInfo.new_height;

    if (pageIdx === null || pageIdx === undefined) {
      const empty = document.createElement("div");
      empty.className = "compare-empty-page";
      empty.textContent = side === "old"
        ? `舊版沒有這一頁（新版第 ${pageInfo.new_page_index + 1} 頁）`
        : `新版沒有這一頁（舊版第 ${pageInfo.old_page_index + 1} 頁）`;
      slot.appendChild(empty);
      return slot;
    }

    const wrap = document.createElement("div");
    wrap.className = "compare-canvas-wrap";
    wrap.style.aspectRatio = `${w || 595} / ${h || 842}`;

    const img = document.createElement("img");
    img.alt = `${side === "old" ? "舊版" : "新版"}第 ${pageIdx + 1} 頁`;
    img.addEventListener("load", () => {
      if (img.naturalWidth > 0 && img.naturalHeight > 0) {
        wrap.style.aspectRatio = `${img.naturalWidth} / ${img.naturalHeight}`;
      }
    });
    wrap.appendChild(img);

    const overlay = document.createElement("div");
    overlay.className = "compare-overlay";
    for (const chg of pageChanges(pageInfo)) {
      const boxes = side === "old" ? chg.old_boxes : chg.new_boxes;
      const cls = chg.kind === "visual"
        ? "diff-visual"
        : chg.kind === "delete"
          ? "diff-delete"
          : chg.kind === "insert"
            ? "diff-insert"
            : chg.kind === "move" ? "diff-move" : "diff-replace";
      for (const box of boxes || []) {
        const el = document.createElement("div");
        el.className = `diff-box ${cls}` + (chg.block ? " is-block" : "") + (chg.watermark ? " is-block is-mark" : "") + (chg.id === compareState.activeChangeId ? " is-focused" : "");
        el.dataset.changeId = chg.id;
        el.style.left = `${Math.max(0, box.nx * 100)}%`;
        el.style.top = `${Math.max(0, box.ny * 100)}%`;
        el.style.width = `${Math.max(0.8, box.nw * 100)}%`;
        el.style.height = `${Math.max(1.2, box.nh * 100)}%`;
        const tip = chg.block ? `整段${DIFF_KINDS[chg.kind]}` : chg.kind === "replace"
          ? `舊：${chg.old_text}\n新：${chg.new_text}`
          : (chg.old_text || chg.new_text || "差異區塊");
        el.title = tip;
        if (!chg.repeat_of) el.addEventListener("click", () => focusCompareChange(chg.id, { scrollDiffList: true }));
        overlay.appendChild(el);
      }
    }
    wrap.appendChild(overlay);
    slot.appendChild(wrap);
    return slot;
  }

  function renderAllComparePages(initialPage = 0) {
    const res = compareState.result;
    const oldScroll = $("cmp-scroll-old");
    const newScroll = $("cmp-scroll-new");
    if (!res || !res.pages?.length || !oldScroll || !newScroll) return;

    disconnectCompareObservers();
    oldScroll.replaceChildren();
    newScroll.replaceChildren();

    const clampedInit = Math.max(0, Math.min(res.pages.length - 1, initialPage));

    const oldFrag = document.createDocumentFragment();
    const newFrag = document.createDocumentFragment();
    res.pages.forEach((pageInfo, idx) => {
      oldFrag.appendChild(buildComparePageSlot("old", pageInfo, idx));
      newFrag.appendChild(buildComparePageSlot("new", pageInfo, idx));
    });
    oldScroll.appendChild(oldFrag);
    newScroll.appendChild(newFrag);
    compareState.pageIndex = clampedInit;
    sizeComparePages();

    if (typeof IntersectionObserver !== "undefined") {
      [oldScroll, newScroll].forEach((scrollEl) => {
        const obs = new IntersectionObserver(
          (entries) => {
            for (const entry of entries) {
              if (!entry.isIntersecting) continue;
              const img = entry.target.querySelector("img");
              if (img) loadCompareImage(img);
            }
          },
          { root: scrollEl, rootMargin: "700px 0px" }
        );
        scrollEl.querySelectorAll(".compare-page-slot").forEach((slot) => obs.observe(slot));
        compareState.observers.push(obs);
      });
    }
    if (typeof ResizeObserver !== "undefined") {
      // The panel beside it was opened or the window changed its size.
      let width = oldScroll.clientWidth;
      const obs = new ResizeObserver(() => {
        if (!oldScroll.clientWidth || compareState.zoomMode === "custom" || Math.abs(oldScroll.clientWidth - width) < 8) return;
        width = oldScroll.clientWidth;
        sizeComparePages();
      });
      obs.observe(oldScroll);
      compareState.observers.push(obs);
    }

    updateCompareHeaderForPage(clampedInit);
    if (clampedInit > 0) {
      scrollToComparePage(clampedInit, { smooth: false });
    } else {
      oldScroll.scrollTop = 0;
      newScroll.scrollTop = 0;
    }
  }

  function scrollToComparePage(pageIndex, { smooth = false } = {}) {
    const res = compareState.result;
    if (!res || !res.pages?.length) return;
    const target = Math.max(0, Math.min(res.pages.length - 1, pageIndex));
    loadComparePageImages(target);
    updateCompareHeaderForPage(target);

    const oldScroll = $("cmp-scroll-old");
    const newScroll = $("cmp-scroll-new");
    const oldSlot = oldScroll?.querySelector(`.compare-page-slot[data-page-index="${target}"]`);
    const newSlot = newScroll?.querySelector(`.compare-page-slot[data-page-index="${target}"]`);

    const scrollPaneToSlot = (scrollEl, slot) => {
      if (!scrollEl || !slot) return;
      const sRect = scrollEl.getBoundingClientRect();
      const slotRect = slot.getBoundingClientRect();
      const targetTop = Math.max(0, Math.round(scrollEl.scrollTop + (slotRect.top - sRect.top) - 12));
      scrollEl.scrollTop = targetTop;
    };

    if (compareState.syncScrollTimer) {
      clearTimeout(compareState.syncScrollTimer);
      compareState.syncScrollTimer = null;
    }
    compareState.syncingScroll = true;
    try {
      scrollPaneToSlot(oldScroll, oldSlot);
      scrollPaneToSlot(newScroll, newSlot);
    } finally {
      compareState.syncScrollTimer = setTimeout(() => {
        compareState.syncingScroll = false;
        compareState.syncScrollTimer = null;
      }, 60);
    }
  }

  function updateVisibleComparePageFromScroll(scrollEl) {
    if (!scrollEl || !compareState.result?.pages?.length) return;
    const slots = scrollEl.querySelectorAll(".compare-page-slot");
    if (!slots.length) return;
    const sRect = scrollEl.getBoundingClientRect();
    const probeY = Math.min(180, scrollEl.clientHeight * 0.3);
    let bestIdx = 0;
    let bestDist = Infinity;
    for (const slot of slots) {
      const r = slot.getBoundingClientRect();
      const top = r.top - sRect.top;
      const bottom = r.bottom - sRect.top;
      if (probeY >= top && probeY <= bottom) {
        bestIdx = Number(slot.dataset.pageIndex || 0);
        break;
      }
      const dist = Math.min(Math.abs(probeY - top), Math.abs(probeY - bottom));
      if (dist < bestDist) {
        bestDist = dist;
        bestIdx = Number(slot.dataset.pageIndex || 0);
      }
    }
    if (bestIdx !== compareState.pageIndex) {
      updateCompareHeaderForPage(bestIdx);
      loadComparePageImages(bestIdx);
    }
  }

  function renderComparePage(pageIndex = compareState.pageIndex) {
    scrollToComparePage(pageIndex, { smooth: false });
  }

  function focusCompareChange(changeId, { scrollDiffList = false } = {}) {
    const item = compareState.flatChanges.find((c) => c.id === changeId);
    if (!item) return;
    compareState.activeChangeId = changeId;
    const targetIdx = item.page_number - 1;
    loadComparePageImages(targetIdx);
    updateCompareHeaderForPage(targetIdx);

    document.querySelectorAll("#stage-compare .diff-box").forEach((el) => {
      el.classList.toggle("is-focused", el.dataset.changeId === changeId);
    });
    document.querySelectorAll("#cmp-diff-list .cmp-diff-item").forEach((el) => {
      const act = el.dataset.changeId === changeId;
      el.classList.toggle("active", act);
      if (act && scrollDiffList) el.scrollIntoView({ block: "nearest" });
    });

    const oldScroll = $("cmp-scroll-old");
    const newScroll = $("cmp-scroll-new");
    const oldBox = oldScroll?.querySelector(`.diff-box[data-change-id="${changeId}"]`);
    const newBox = newScroll?.querySelector(`.diff-box[data-change-id="${changeId}"]`);
    const refBox = oldBox || newBox;
    const refScroll = oldBox ? oldScroll : newScroll;
    if (refBox && refScroll) {
      const scrollRect = refScroll.getBoundingClientRect();
      const boxRect = refBox.getBoundingClientRect();
      const targetTop = Math.max(
        0,
        refScroll.scrollTop + (boxRect.top - scrollRect.top) - Math.max(40, refScroll.clientHeight * 0.35)
      );
      // On an enlarged page it may be beside what is on screen.
      const past = boxRect.left - scrollRect.left, outside = past < 0 || boxRect.right > scrollRect.right;
      const targetLeft = outside ? refScroll.scrollLeft + past - Math.max(20, (refScroll.clientWidth - boxRect.width) / 2) : refScroll.scrollLeft;
      compareState.syncingScroll = true;
      for (const pane of comparePanes()) Object.assign(pane, { scrollTop: targetTop, scrollLeft: targetLeft });
      requestAnimationFrame(() => { compareState.syncingScroll = false; });
    } else {
      scrollToComparePage(targetIdx, { smooth: false });
    }
  }

  function stepCompareDiff(delta) {
    const list = shownChanges();
    if (!list.length) return;
    const cur = list.findIndex((c) => c.id === compareState.activeChangeId);
    const nextIdx = cur < 0 ? (delta > 0 ? 0 : list.length - 1) : (cur + delta + list.length) % list.length;
    focusCompareChange(list[nextIdx].id, { scrollDiffList: true });
  }

  function renderCompareDiffList() {
    const res = compareState.result;
    const card = $("cmp-summary-card");
    const summaryEl = $("cmp-summary-text");
    const listEl = $("cmp-diff-list");
    if (!res || !card || !listEl) return;
    card.classList.remove("hidden");
    const s = res.summary || {};
    const counts = new Map();
    for (const { kind } of compareState.flatChanges) counts.set(kind, (counts.get(kind) || 0) + 1);
    const metaText = !compareState.flatChanges.length
      ? res.notes.result || "比對未完成"
      : `共 ${compareState.flatChanges.length} 處差異（${Object.entries(DIFF_KINDS).filter(([kind]) => counts.has(kind)).map(([kind, name]) => `${name} ${counts.get(kind)}`).join(" · ")}），影響 ${s.pages_changed} / ${res.total_pages} 頁`;
    if (summaryEl) summaryEl.textContent = metaText;
    const stageMeta = $("cmp-stage-meta");
    if (stageMeta) stageMeta.textContent = metaText;
    if (summaryEl && compareState.flatChanges.length) summaryEl.textContent = `影響 ${s.pages_changed} / ${res.total_pages} 頁`;

    // What the result cannot vouch for stays in sight above the list.
    const remark = (kind, ...lines) => {
      const el = document.createElement("div");
      el.className = `cmp-remark ${kind}`;
      el.append(...lines.filter(Boolean).map((line) => Object.assign(document.createElement("div"), { textContent: line })));
      return el;
    };
    $("cmp-remarks").replaceChildren(...(res.notes.failed ? [remark("failed", res.notes.failed)] : []),
      ...(res.notes.unread ? [remark("unread", res.notes.unread, res.notes.unread_where)] : []));

    // The kinds that there are, each with how many. Choosing one leaves out the others, also on the pages and for 上／下個差異.
    if (!counts.has(compareState.only)) compareState.only = "";
    $("cmp-filters").replaceChildren(...(counts.size > 1 ? ["", ...Object.keys(DIFF_KINDS).filter((kind) => counts.has(kind))] : []).map((kind) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "cmp-filter " + kind;
      chip.dataset.kind = kind;
      chip.setAttribute("aria-pressed", String(compareState.only === kind));
      chip.textContent = `${kind ? DIFF_KINDS[kind] : "全部"} ${kind ? counts.get(kind) : compareState.flatChanges.length}`;
      chip.addEventListener("click", () => {
        compareState.only = kind;
        renderCompareDiffList();
        const list = shownChanges();
        if (list.length && !list.some((chg) => chg.id === compareState.activeChangeId)) focusCompareChange(list[0].id, { scrollDiffList: true });
      });
      return chip;
    }));
    $("stage-compare").dataset.only = compareState.only;

    listEl.replaceChildren();
    if (!compareState.flatChanges.length) {
      const hint = document.createElement("div");
      hint.className = "empty-hint";
      hint.textContent = res.notes.result || "比對未完成，沒有可以列出的差異。";
      listEl.append(hint);
      return;
    }
    let shownPage = 0;
    const list = shownChanges();
    for (const chg of list) {
      if (chg.page_number !== shownPage) {
        shownPage = chg.page_number;
        const head = document.createElement("div");
        head.className = "cmp-diff-page";
        head.textContent = `${res.pages[shownPage - 1]?.label || `第 ${shownPage} 頁`} · ${list.filter((other) => other.page_number === shownPage).length} 處`;
        listEl.appendChild(head);
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cmp-diff-item" + (chg.id === compareState.activeChangeId ? " active" : "");
      btn.dataset.changeId = chg.id;
      const tag = document.createElement("span");
      tag.className = `cmp-tag ${chg.kind}`;
      tag.textContent = `${chg.block ? "整段" : ""}${DIFF_KINDS[chg.kind] || "變更"}`;
      btn.appendChild(tag);
      if (chg.kind === "replace") {
        // Of a paragraph that is another one, no single word is marked.
        const [before, after] = chg.block ? [chg.old_text, chg.new_text].map((text) => [{ equal: false, plain: true, text }]) : differingPieces(chg.old_text, chg.new_text);
        btn.append(differenceLine("舊", before), differenceLine("新", after));
      } else {
        const text = document.createElement("div");
        text.className = "cmp-diff-snippet";
        text.textContent = chg.new_text || chg.old_text || "";
        btn.appendChild(text);
      }
      if (chg.alert?.length) {
        const alert = document.createElement("div");
        alert.className = "cmp-alert";
        const [first, ...values] = chg.alert;
        alert.append(Object.assign(document.createElement("strong"), { textContent: `⚠ ${first}` }), ...values.map((text) => Object.assign(document.createElement("div"), { textContent: text })));
        btn.appendChild(alert);
      }
      if (chg.on_pages) {
        const note = document.createElement("div");
        note.className = "cmp-diff-note";
        note.textContent = chg.watermark ? `共 ${chg.on_pages} 頁相同，內文另外比對` : `頁首或頁尾，共 ${chg.on_pages} 頁有相同的變更`;
        btn.appendChild(note);
      }
      btn.addEventListener("click", () => focusCompareChange(chg.id));
      listEl.appendChild(btn);
    }
  }

  // What was drawn or written on a tab and is not in the document yet. The right side of the split keeps its own.
  function drawnOn(tabId) {
    if (!state.splitOpen || tabId !== state.splitTabId) return Editor.annotationPayload(tabId);
    if (onItsWay?.tabId === tabId) return Editor.asPayload(onItsWay.draft?.drafts || []);  // The right side is still loading.
    return getSplitChild()?.drawings?.() || Editor.annotationPayload(tabId);
  }

  async function runComparePdfs() {
    const oldVal = $("cmp-old-source")?.value || "file";
    const newVal = $("cmp-new-source")?.value || "file";
    const payload = {
      ignore_whitespace: $("cmp-ignore-ws")?.checked !== false,
      visual_diff: $("cmp-visual-diff")?.checked !== false,
    };

    const attachSide = async (prefix, selVal) => {
      if (selVal !== "file") {
        payload[`${prefix}_source`] = selVal;
        payload[`${prefix}_annotations`] = drawnOn(selVal.slice(4));  // Also what is not saved yet
        return;
      }
      const picked = compareState[`${prefix}File`];
      if (!picked) {
        throw new Error(prefix === "old" ? "請先選擇「舊版 PDF」檔案或分頁。" : "請先選擇「新版 PDF」檔案或分頁。");
      }
      if (picked.kind === "path") {
        payload[`${prefix}_path`] = picked.path;
      } else {
        payload[`${prefix}_data_base64`] = await fileToBase64(picked.file);
        payload[`${prefix}_filename`] = picked.name;
      }
    };

    setLoading(true, "正在本機離線比對兩份 PDF 差異…");
    let stopProgress = () => {};
    try {
      await attachSide("old", oldVal);
      await attachSide("new", newVal);
      payload.progress_id = crypto.randomUUID();
      // The words of both files are read first, which is about a third of the time.
      stopProgress = followProgress(payload.progress_id, (done, pages) => (done < 0.35 ? "正在讀取文字…" : `正在比對第 ${Math.min(pages, Math.floor((done - 0.35) / 0.65 * pages + 0.001) + 1)} / ${pages} 頁`), "取消比對");
      const res = await apiPost("/api/compare/run", payload);
      stopProgress();
      compareState.compareId = res.compare_id;
      compareState.result = res;
      gatherChanges();
      compareState.activeChangeId = compareState.flatChanges[0]?.id || "";
      compareState.only = "";
      showCompareSources(false);
      const firstPage = compareState.flatChanges[0] ? compareState.flatChanges[0].page_number - 1 : 0;
      setCenterView("compare");
      renderCompareDiffList();
      renderAllComparePages(firstPage);
      toast(
        [res.notes.failed ? "" : `比對完成：${res.notes.result || `共發現 ${compareState.flatChanges.length} 處差異。`}`, res.notes.failed, res.notes.unread].filter(Boolean).join("\n"),
        res.notes.failed ? "error" : res.notes.unread ? "info" : "success"
      );
    } catch (err) {
      if (err.code === "CANCELLED") toast("已取消比對，選好的檔案仍保留。", "info");
      else toast(err.message || "比對 PDF 失敗。", "error");
    } finally {
      stopProgress();
      setLoading(false);
    }
  }

  async function exportCompareReport() {
    if (!compareState.result) return toast("尚未執行檔案比對。", "error");
    try {
      const res = await apiPost("/api/compare/report", { use_dialog: BOOT.hasNativeDialogs });
      if (res.cancelled) return;
      if (res.saved_path) {
        showSaved(res.saved_path, "已儲存比對報告");
      } else if (res.download_url) {
        triggerDownload(res.download_url, res.filename || "比對報告.html");
        toast("已產生並下載比對報告（HTML）。", "success");
      }
    } catch (err) {
      toast(err.message || "匯出比對報告失敗。", "error");
    }
  }

  function clearCompareFiles() {
    compareState.oldFile = null;
    compareState.newFile = null;
    const oldInp = $("input-cmp-old");
    const newInp = $("input-cmp-new");
    if (oldInp) oldInp.value = "";
    if (newInp) newInp.value = "";
    const oldSel = $("cmp-old-source");
    const newSel = $("cmp-new-source");
    if (oldSel) oldSel.value = "file";
    if (newSel) newSel.value = "file";
    showCompareNames();

    const hadResult = Boolean(compareState.result || compareState.compareId);
    disconnectCompareObservers();
    compareState.compareId = "";
    compareState.result = null;
    compareState.flatChanges = [];
    compareState.activeChangeId = "";
    compareState.pageIndex = 0;
    $("cmp-scroll-old")?.replaceChildren();
    $("cmp-scroll-new")?.replaceChildren();
    $("cmp-summary-card")?.classList.add("hidden");
    if (hadResult) {
      apiPost("/api/compare/clear", {}).catch(() => {});
    }
    const clearText = (id, text) => { const el = $(id); if (el) el.textContent = text; };
    clearText("cmp-old-label", "—");
    clearText("cmp-new-label", "—");
    clearText("cmp-old-page-meta", "");
    clearText("cmp-new-page-meta", "");
    clearText("cmp-stage-meta", "");
    if (state.centerView === "compare") {
      setCenterView(state.doc.has_document || state.splitOpen ? "reader" : "home");
    } else renderDocTabs();
    showCompareSources(true);
    toast("已清空兩份比對檔案。", "info");
  }

  async function exitCompareMode() {
    disconnectCompareObservers();
    compareState.compareId = "";
    compareState.result = null;
    compareState.flatChanges = [];
    compareState.activeChangeId = "";
    compareState.pageIndex = 0;
    $("cmp-scroll-old")?.replaceChildren();
    $("cmp-scroll-new")?.replaceChildren();
    $("cmp-summary-card")?.classList.add("hidden");
    apiPost("/api/compare/clear", {}).catch(() => {});
    showCompareSources(true);
    if (state.centerView === "compare") setCenterView(state.doc.has_document || state.splitOpen ? "reader" : "home");
    else renderDocTabs();
  }

  let passwordBusy = false;
  async function promptExternalUnlock() {
    if (passwordBusy || state.pendingPasswordCallback ||
        document.querySelector("dialog[open], .modal-backdrop:not(.hidden), #loading-overlay:not(.hidden)")) return;
    passwordBusy = true;
    try {
      const { path } = await apiPost("/api/ipc/next-unlock");
      if (path) askPassword((pw) => openPathWithPassword(path, pw), path);
    } finally {
      passwordBusy = false;
    }
  }

  // --- Chrome-Style Dual-Pane Live Split View (Paired Tabs + Focus-Follows-Click Shared Actionbar) ---
  function getSplitChild() {
    try {
      return $("split-pane-frame")?.contentWindow?.__foldpdfSplitChild || null;
    } catch {
      return null;
    }
  }

  function notifySplitParentState() {
    if (!IS_SPLIT_PANE || !splitPinnedTabId) return;
    const history = Editor?.historyState?.(), unapplied = Boolean(scanFix?.unapplied());
    const pending = Editor?.unsaved?.() || 0;
    const curPage = state.doc.pages.find((p) => p.uid === state.currentUid);
    const pageNum = curPage ? curPage.page_number : (state.doc.page_count > 0 ? 1 : 0);
    window.parent?.__foldpdfSplitHost?.onChildUpdate?.(splitPinnedTabId, {
      dirty: Boolean(state.doc.dirty),
      pending: pending || Number(unapplied),
      tabs: state.tabs,
      hasDoc: Boolean(state.doc.has_document),
      blank: Boolean(state.doc.untitled && !state.doc.dirty && !Editor?.pending().total && state.doc.page_count === 1),
      page: pageNum,
      total: Number(state.doc.page_count || 0),
      canUndo: Boolean(history?.canUndo),
      canRedo: Boolean(history?.canRedo),
      zoom: zoomInfo(),
      twoPage: state.twoPageMode,
      cover: state.twoPageCover,
      starrable: !$("btn-doc-star").disabled,
      starred: $("btn-doc-star").classList.contains("is-starred"),
    });
  }

  function closeSplitViewMenu() {
    const menu = $("split-view-menu");
    const btn = $("btn-split-view");
    if (menu) menu.classList.add("hidden");
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  function toggleSplitViewMenu(forceOpen = null) {
    const menu = $("split-view-menu");
    const btn = $("btn-split-view");
    if (!menu || !btn) return;
    const shouldOpen = forceOpen === null ? menu.classList.contains("hidden") : Boolean(forceOpen);
    menu.classList.toggle("hidden", !shouldOpen);
    btn.setAttribute("aria-expanded", String(shouldOpen));
  }

  function syncSplitPagers() {
    syncZoomControl();
    if (IS_SPLIT_PANE || !state.splitOpen) return;
    const current = state.doc.pages.find((p) => p.uid === state.currentUid);
    const right = state.splitTabId ? state.splitChildState : null;
    const panes = {
      left: { open: Boolean(state.doc.has_document), page: current?.page_number || 1, total: state.doc.page_count || 0 },
      right: { open: Boolean(state.splitTabId), page: Number(right?.page || 0), total: Number(right?.total || 0) },
    };
    for (const [side, info] of Object.entries(panes)) {
      const page = info.open && info.total ? info.page : 0;
      const input = $(`input-split-${side}-page`);
      $(`split-${side}-bar`).classList.toggle("is-empty", !info.open);
      $(`btn-split-${side}-prev`).disabled = page <= 1;
      $(`btn-split-${side}-next`).disabled = !page || page >= info.total;
      input.disabled = !page;
      if (document.activeElement !== input) input.value = String(page);
      $(`split-${side}-total`).textContent = String(page ? info.total : 0);
    }
  }

  function syncSharedActionBar() {
    if (IS_SPLIT_PANE) return;
    syncCompareBar();
    if (comparing()) return;
    syncSplitPagers();
    document.body.classList.toggle("no-document", !state.doc.has_document && !state.splitOpen);
    const rightFocused = isRightPaneActive();
    if (rightFocused) {
      const info = state.splitTabId ? state.splitChildState : null;
      const hasDoc = Boolean(info?.hasDoc && state.splitTabId);
      const page = hasDoc ? Number(info.page || 1) : 0;
      const total = hasDoc ? Number(info.total || 0) : 0;
      $("btn-top-save").disabled = !hasDoc;
      $("btn-top-print").disabled = !hasDoc;
      $("btn-undo").disabled = !(hasDoc && info.canUndo);
      $("btn-redo").disabled = !(hasDoc && info.canRedo);
      for (const id of ["btn-find", "btn-speech"]) $(id).disabled = !hasDoc;
      $("btn-prev-page").disabled = !hasDoc || page <= 1;
      $("btn-next-page").disabled = !hasDoc || page >= total;
      $("input-page-jump").disabled = !hasDoc;
      if (document.activeElement !== $("input-page-jump")) {
        $("input-page-jump").value = String(page);
      }
      $("page-total-label").textContent = String(total);
      $("btn-fit-page").disabled = !hasDoc;
      $("btn-fit-width").disabled = !hasDoc;
      $("btn-rotate-left").disabled = !hasDoc;
      $("btn-rotate-right").disabled = !hasDoc;
      $("btn-insert-blank").disabled = !hasDoc;
      $("btn-insert-file").disabled = !hasDoc;
      $("btn-primary-cta").textContent = hasDoc ? "儲存右側 PDF" : "合併檔案";
      $("btn-history").disabled = !hasDoc;
      $("btn-history").classList.toggle("is-active", state.rightTools === "history");
      $("btn-two-page").disabled = !hasDoc;
      $("btn-two-page").setAttribute("aria-pressed", String(Boolean(info?.twoPage)));
      $("btn-cover-page").disabled = !hasDoc;
      $("btn-cover-page").classList.toggle("hidden", !info?.twoPage);
      $("btn-cover-page").setAttribute("aria-pressed", String(Boolean(info?.cover)));
      $("btn-doc-star").disabled = !info?.starrable;
      $("btn-doc-star").classList.toggle("is-starred", Boolean(info?.starred));
      $("btn-doc-star").setAttribute("aria-pressed", String(Boolean(info?.starred)));
      return;
    }

    // Restore shared top actionbar to reflect Left (parent) document state
    const hasDoc = Boolean(state.doc.has_document);
    const history = Editor?.historyState?.();
    const curPage = state.doc.pages.find((p) => p.uid === state.currentUid);
    const pageNum = curPage ? curPage.page_number : (hasDoc ? 1 : 0);
    $("btn-top-save").disabled = !hasDoc;
    $("btn-top-print").disabled = !hasDoc;
    $("btn-undo").disabled = !history?.canUndo;
    $("btn-redo").disabled = !history?.canRedo;
    for (const id of ["btn-find", "btn-speech"]) $(id).disabled = !hasDoc;
    $("btn-prev-page").disabled = !hasDoc || pageNum <= 1;
    $("btn-next-page").disabled = !hasDoc || pageNum >= state.doc.page_count;
    $("input-page-jump").disabled = !hasDoc;
    if (document.activeElement !== $("input-page-jump")) {
      $("input-page-jump").value = String(pageNum);
    }
    $("page-total-label").textContent = String(state.doc.page_count || 0);
    $("btn-fit-page").disabled = !hasDoc;
    $("btn-fit-width").disabled = !hasDoc;
    $("btn-rotate-left").disabled = !hasDoc;
    $("btn-rotate-right").disabled = !hasDoc;
    $("btn-insert-blank").disabled = !hasDoc;
    $("btn-insert-file").disabled = !hasDoc;
    $("btn-primary-cta").textContent = leftSaveLabel();
    $("btn-history").disabled = !hasDoc;
    $("btn-history").classList.toggle("is-active", state.rightOpen && state.activeDrawer === "history");
    $("btn-two-page").disabled = !hasDoc;
    $("btn-cover-page").disabled = !hasDoc;
    for (const id of ["btn-two-page", "btn-cover-page"]) $(id).setAttribute("aria-pressed", "false");
    $("btn-two-page").setAttribute("aria-pressed", String(Boolean(state.twoPageMode)));
    $("btn-cover-page").classList.toggle("hidden", !state.twoPageMode);
    $("btn-cover-page").setAttribute("aria-pressed", String(Boolean(state.twoPageCover)));
    workspace?.syncDocStarButton?.();
  }

  function leftSaveLabel() {
    if (!state.doc.has_document) return "合併檔案";
    return hasRightDocument() && showsBothSplitDocuments() ? "儲存左側 PDF" : "儲存 PDF";
  }

  // The right window hands over its own page and bookmark panel. It keeps working on that document from here.
  function hostPagePanel(panel) {
    removeHostedPanel();
    panel.classList.add("hosted");
    pagePanel.after(document.adoptNode(panel));
    syncPagePanel();
  }

  function removeHostedPanel() {
    document.querySelector("#left-pane.hosted")?.remove();
  }

  // Both panels take the same place; the one of the document in use is shown.
  function syncPagePanel() {
    if (IS_SPLIT_PANE) return;
    const hosted = document.querySelector("#left-pane.hosted");
    const useRight = Boolean(hosted && hasRightDocument() && isRightPaneActive());
    pagePanel.classList.toggle("panel-idle", useRight);
    if (!hosted) return;
    hosted.classList.toggle("panel-idle", !useRight);
    hosted.classList.toggle("collapsed", !state.leftOpen);
    if (useRight) getSplitChild()?.showPagePanel?.(state.leftOpen, state.leftTab);
  }

  function hasRightDocument() {
    return Boolean(!IS_SPLIT_PANE && state.splitOpen && state.splitTabId);
  }

  // Reading shows the documents side by side, organizing shows them one above the other.
  function showsBothSplitDocuments() {
    return !IS_SPLIT_PANE && state.splitOpen &&
      (state.centerView === "reader" || (state.centerView === "organize" && hasRightDocument()));
  }

  // The right document stays in its own window. Only the layout and that window's view change.
  function syncSplitView() {
    $("org-doc-name").textContent = IS_SPLIT_PANE || state.splitOpen ? state.doc.doc_name || "" : "";
    if (IS_SPLIT_PANE) return;
    syncPagePanel();
    if (!showsBothSplitDocuments() || !state.splitTabId) closeRightTools();
    const both = state.centerView === "organize" && hasRightDocument();
    const stage = document.querySelector(".center-stage");
    stage.classList.toggle("split-organize", both);
    stage.classList.toggle("left-vacant", both && !state.doc.has_document);
    syncLowerTools();
    $("btn-toggle-organize").disabled = !state.doc.has_document && !hasRightDocument();
    getSplitChild()?.setView?.(both ? "organize" : "reader");
  }

  function setSplitFocus(side) {
    if (IS_SPLIT_PANE) return;
    const next = side === "right" ? "right" : "left";
    state.splitFocusedSide = next;
    $("reader-main-col")?.classList.toggle("is-split-focused", Boolean(state.splitOpen && next === "left"));
    $("stage-organize").classList.toggle("is-split-focused", Boolean(state.splitOpen && next === "left"));
    $("split-pane-host")?.classList.toggle("is-split-focused", Boolean(state.splitOpen && next === "right"));
    document.querySelectorAll(".doc-tab-split-group.active .split-half-left").forEach((el) => {
      el.classList.toggle("is-focused", next === "left");
    });
    document.querySelectorAll(".doc-tab-split-group.active .split-half-right").forEach((el) => {
      el.classList.toggle("is-focused", next === "right");
    });
    Editor?.closeToolMenus?.();
    getSplitChild()?.setActive?.(next === "right");
    // Also when the side stays the same: a tool chosen on the tools page opened in the main panel.
    if (state.splitOpen) handOverTools(next);
    syncPagePanel();
    syncSharedActionBar();
  }

  // Tools share the page row when the pane is wide enough; otherwise they keep their own row below it.
  function syncPaneTools() {
    const width = $("reader-main-col")?.clientWidth || 0;
    if (!width) return;
    const inSplit = IS_SPLIT_PANE || state.splitOpen || beforeView?.look() === "beside";
    Editor?.setPaneTools?.(inSplit && width >= 560, width >= 720);
  }

  // The focused right pane only owns commands while its document is on screen.
  function isRightPaneActive() {
    return state.splitFocusedSide === "right" && showsBothSplitDocuments();
  }

  // Menu entries and Ctrl shortcuts share these, so both always reach the focused document.
  function rightPaneCommands() {
    if (!isRightPaneActive()) return null;
    const child = state.splitTabId ? getSplitChild() : null;
    return {
      can: (id) => Boolean(state.splitTabId && (id === "close" || child?.canFile?.(id))),
      run(id) {
        if (id === "close") return requestCloseDocTab(state.splitTabId);
        $("split-pane-frame").contentWindow.focus();
        return child?.runFile?.(id);
      },
    };
  }

  function copyKeyEvent(ev) {
    return {
      key: ev.key, code: ev.code, ctrlKey: ev.ctrlKey, metaKey: ev.metaKey, shiftKey: ev.shiftKey,
      altKey: ev.altKey, repeat: ev.repeat, bubbles: true, cancelable: true,
    };
  }

  // Toolbar and tab clicks leave the keyboard in this window. Send reading and editing keys to the right document.
  function forwardKeyToRightPane(ev) {
    const organizing = Boolean(organizeAction(ev));
    if (!isRightPaneActive() || ev.isComposing || (ev.altKey && !organizing)) return;
    if (document.querySelector("dialog[open], .modal-backdrop:not(.hidden), .file-popup:not([hidden])")) return;
    if (!$("loading-overlay").classList.contains("hidden")) return;
    const el = ev.target;
    const typing = el.isContentEditable || ["TEXTAREA", "SELECT"].includes(el.tagName) ||
      (el.tagName === "INPUT" && !["color", "range", "checkbox", "radio"].includes(el.type));
    const key = ev.key.toLowerCase();
    const ctrl = ev.ctrlKey || ev.metaKey;
    const find = ev.key === "F3" || (ctrl && (ev.shiftKey ? key === "u" : ["f", "h"].includes(key)));
    const edit = ctrl && (["z", "y"].includes(key) || (key === "a" && !ev.shiftKey));
    const move = !ctrl && !ev.shiftKey && ["ArrowLeft", "ArrowRight", "PageUp", "PageDown"].includes(ev.key) &&
      !el.closest?.("#right-pane, [role=menu], .zoom-control");
    const object = !typing && el.type !== "range" && getSplitChild()?.wantsObjectKey?.(copyKeyEvent(ev));
    if (!find && (typing || !(edit || move || organizing || object))) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    const child = state.splitTabId && $("split-pane-frame").contentWindow;
    if (!child?.__foldpdfSplitChild) return;
    child.focus();
    child.document.body.dispatchEvent(new child.KeyboardEvent("keydown", copyKeyEvent(ev)));
  }

  // The embedded window has no tab strip or menu of its own; those shortcuts belong to the main window.
  function forwardKeyToHost(ev) {
    if (ev.isComposing || document.querySelector("dialog[open], .modal-backdrop:not(.hidden)")) return;
    const ctrl = ev.ctrlKey || ev.metaKey;
    const combo = (ctrl ? "ctrl+" : "") + (ev.altKey ? "alt+" : "") + (ev.shiftKey ? "shift+" : "") + ev.key.toLowerCase();
    if (!["ctrl+w", "ctrl+shift+w", "ctrl+n", "ctrl+t", "ctrl+shift+t", "ctrl+o", "ctrl+alt+s", "ctrl+tab",
      "ctrl+shift+tab", "ctrl+shift+a", "alt+f", "f1", "shift+f1"].includes(combo)) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    Editor?.finishInline?.();
    window.parent.__foldpdfSplitHost?.onChildShortcut?.(copyKeyEvent(ev));
  }

  function forwardIfRightFocused(cmd, val) {
    if (!isRightPaneActive()) return false;
    getSplitChild()?.exec?.(cmd, val);
    return true;
  }

  function pullSplitDraftToParent() {
    if (IS_SPLIT_PANE || !state.splitOpen || !state.splitTabId) return;
    const child = getSplitChild();
    const snap = child?.exportDraft?.();
    if (snap && Editor?.importTabDraft) {
      Editor.importTabDraft(state.splitTabId, snap);
    }
  }

  function applySplitRatio(pct, persist = true) {
    const clamped = Math.max(28, Math.min(72, Math.round(Number(pct) || 50)));
    state.splitRatio = clamped;
    const body = $("reader-split-body");
    if (body) body.style.setProperty("--split-left-n", String(clamped / 100));
    $("btn-split-even").hidden = clamped === 50;
    $("btn-split-even-menu").disabled = clamped === 50;
    if (persist) {
      try { localStorage.setItem("foldpdf.splitRatio", String(clamped)); } catch {}
    }
  }

  function syncSplitSelector() {
    if (IS_SPLIT_PANE) return;
    const sel = $("split-tab-select");
    const emptyEl = $("split-empty-state");
    const frame = $("split-pane-frame");
    const swapBtn = $("btn-split-swap");
    if (!sel) return;
    const others = (state.tabs || []).filter((t) => t.tab_id !== state.activeTabId && t.page_count > 0);
    sel.replaceChildren();
    if (!others.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "尚無其他已開啟的 PDF";
      sel.appendChild(opt);
      sel.disabled = true;
      state.splitTabId = "";
      state.splitChildState = null;
      if (emptyEl) emptyEl.classList.remove("hidden");
      if (frame) {
        frame.classList.add("hidden");
        removeHostedPanel();
        if (frame.src && frame.src !== "about:blank") frame.src = "about:blank";
      }
      if (swapBtn) swapBtn.disabled = true;
      syncSharedActionBar();
      return;
    }
    sel.disabled = false;
    others.forEach((t) => {
      const opt = document.createElement("option");
      opt.value = t.tab_id;
      const dirtyMark = t.dirty || Editor?.unsaved(t.tab_id) ? "● " : "";
      opt.textContent = `${dirtyMark}${t.doc_name}（${t.page_count} 頁）`;
      sel.appendChild(opt);
    });
    // Never pick a document on our own. Until one is chosen this side stays empty.
    if (!others.some((t) => t.tab_id === state.splitTabId)) {
      state.splitTabId = "";
      state.splitChildState = null;
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "選擇右側文件…";
      sel.prepend(opt);
      sel.value = "";
      emptyEl?.classList.remove("hidden");
      if (frame) {
        frame.classList.add("hidden");
        removeHostedPanel();
        if (frame.src && frame.src !== "about:blank") frame.src = "about:blank";
      }
      if (swapBtn) swapBtn.disabled = true;
      syncSharedActionBar();
      return;
    }
    sel.value = state.splitTabId;
    if (swapBtn) swapBtn.disabled = !state.splitTabId || !state.doc.has_document;
  }

  function loadSplitTabInFrame(tabId, explicitDraft = undefined) {
    if (IS_SPLIT_PANE || !tabId) return;
    const emptyEl = $("split-empty-state");
    const frame = $("split-pane-frame");
    if (!frame) return;
    state.splitTabId = tabId;
    state.splitChildState = null;
    if (emptyEl) emptyEl.classList.add("hidden");
    frame.classList.remove("hidden");
    const draftToSend = explicitDraft !== undefined ? explicitDraft : Editor?.exportTabDraft?.(tabId);
    const child = getSplitChild();
    if (child && frame.src && frame.src !== "about:blank") {
      const revision = state.tabs.find((t) => t.tab_id === tabId)?.revision;
      if (explicitDraft === undefined && child.resume(tabId, revision, draftToSend || null)) return;
      const sent = onItsWay = { tabId, draft: draftToSend };
      Promise.resolve(child.setTabId(tabId, draftToSend || null)).finally(() => { if (onItsWay === sent) onItsWay = null; });
      return;
    }
    onItsWay = { tabId, draft: draftToSend };
    pendingSplitDraftForChild = draftToSend ? { tabId, draft: draftToSend } : null;
    frame.src = `/?split=1&tab=${encodeURIComponent(tabId)}`;
  }

  let pendingSplitDraftForChild = null;
  let onItsWay = null;  // The document the right side is loading, and what is drawn on it. It has neither yet.

  // Keep the right document loaded behind the page while another tab is shown, so the split returns at once.
  // It keeps its size too; a hidden frame would otherwise lay out its pages again at zero width.
  function parkSplitPane() {
    const host = $("split-pane-host"), pair = state.splitPair;
    const { width, height } = host.getBoundingClientRect();
    if (!pair || state.advanced?.lowMemoryPreview || width < 120 || getSplitChild()?.getTabId?.() !== pair.right) return false;
    host.style.width = `${width}px`;
    host.style.height = `${height}px`;
    host.classList.add("is-parked");
    return true;
  }

  function unloadSplitPane() {
    const host = $("split-pane-host"), frame = $("split-pane-frame");
    host.classList.remove("is-parked");
    host.classList.add("hidden");
    host.style.width = host.style.height = "";
    frame.classList.add("hidden");
    removeHostedPanel();
    if (frame.src && frame.src !== "about:blank") frame.src = "about:blank";
  }

  function clearSplitDropState() {
    document.body.classList.remove("is-split-dragging");
    $("split-drop-left")?.classList.remove("is-over");
    $("split-drop-right")?.classList.remove("is-over");
  }

  function syncSplitLeftEmptyState() {
    if (IS_SPLIT_PANE) return;
    const leftEmpty = $("split-left-empty");
    const leftScroll = $("reader-scroll");
    const showEmpty = Boolean(state.splitOpen && !state.doc.has_document);
    if (leftEmpty) leftEmpty.classList.toggle("hidden", !showEmpty);
    if (leftScroll) leftScroll.classList.toggle("hidden", showEmpty);
  }

  async function handleSplitDropTab(side, tabId) {
    if (IS_SPLIT_PANE || !tabId) return;
    const tab = (state.tabs || []).find((t) => t.tab_id === tabId && t.page_count > 0);
    if (!tab) return;
    if (!state.splitOpen) openSplitView();
    if (side === "right") {
      if (tabId === state.activeTabId) {
        if (state.splitTabId) {
          await swapSplitPanes();
        } else {
          toast("這份分頁目前已在左側開啟，請拖曳另一份分頁至右側。", "info");
        }
        return;
      }
      pullSplitDraftToParent();
      state.splitTabId = tabId;
      loadSplitTabInFrame(tabId);
      syncSplitSelector();
      renderDocTabs();
      setSplitFocus("right");
      pageFeedback(`已將「${tab.doc_name}」載入右側分割檢視`);
    } else {
      if (tabId === state.activeTabId && state.doc.has_document) {
        setSplitFocus("left");
        return;
      }
      await switchDocTab(tabId, { fromSplitDrop: true });
      syncSplitLeftEmptyState();
      syncSplitSelector();
      renderDocTabs();
      setSplitFocus("left");
      pageFeedback(`已將「${tab.doc_name}」載入左側分割檢視`);
    }
  }

  // The split's empty left side is a tab without pages. Documents that are already open stay in their own tabs.
  async function emptyLeftSide() {
    if (!state.tabs.length) return;
    state.splitMutatingLeft = true;
    try {
      const res = await apiPost("/api/tabs/empty_slot");
      state.selectedUids.clear();
      state.currentUid = null;
      hidePreviewBanner();
      applyDocState(res.document);
    } finally {
      state.splitMutatingLeft = false;
    }
  }

  // An empty side offers the documents that are already open.
  function renderSplitChoices() {
    if (IS_SPLIT_PANE) return;
    for (const [side, other] of [["left", state.splitTabId], ["right", state.activeTabId]]) {
      const box = $(`split-${side}-tabs`);
      const tabs = state.splitOpen ? (state.tabs || []).filter((tab) => tab.page_count > 0 && tab.tab_id !== other) : [];
      box.replaceChildren(...tabs.map((tab) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn btn-secondary btn-xs";
        button.textContent = tab.doc_name;
        button.title = `放到${side === "left" ? "左" : "右"}側：${tab.doc_name}`;
        button.addEventListener("click", () => handleSplitDropTab(side, tab.tab_id));
        return button;
      }));
      box.classList.toggle("hidden", !tabs.length);
    }
  }

  // Home offers an empty split.
  async function openBlankSplit() {
    // Once a split has both documents, this makes another one. A split with room is used first.
    const open = splitGroups().find((p) => !p.left || !p.right);
    if (open) return inTurn(() => restoreSplitPair(open.left && !open.right ? "right" : "left", open));
    await startSplit();
  }

  function openSplitView(preferredTabId = "", focusSide = "", pair = null) {
    if (IS_SPLIT_PANE) return;
    closeSplitViewMenu();
    beforeView?.end({ redraw: false });  // Two documents take its room.
    if (!state.splitOpen) state.splitPair = pair;
    state.splitOpen = true;
    if (state.centerView !== "reader") setCenterView("reader");
    const body = $("reader-split-body");
    const divider = $("split-divider");
    const host = $("split-pane-host");
    const btn = $("btn-split-view");
    applySplitRatio(state.splitRatio, false);
    body?.classList.add("is-split");
    placePreviewBanner();
    divider?.classList.remove("hidden");
    host?.classList.remove("hidden", "is-parked");
    host.style.width = host.style.height = "";
    btn?.setAttribute("aria-pressed", "true");
    syncSplitLeftEmptyState();

    const others = (state.tabs || []).filter((t) => t.tab_id !== state.activeTabId && t.page_count > 0);
    const chosen = [preferredTabId, state.splitTabId].find((id) => id && others.some((t) => t.tab_id === id)) || "";
    state.splitTabId = chosen;
    syncSplitSelector();
    if (chosen) {
      loadSplitTabInFrame(chosen);
    }
    const initialFocus = focusSide || (!state.doc.has_document && chosen ? "right" : "left");
    renderDocTabs();
    setSplitFocus(initialFocus);
    if (state.doc.has_document) {
      requestAnimationFrame(() => renderMainPreview(false, { scrollToCurrent: true }));
    }
    pageFeedback(
      chosen
        ? "已開啟分割檢視（點選左／右側畫面即可由上方工具列控制該側，左右皆可直接編輯）"
        : "已開啟分割檢視，請選擇要放到空位的 PDF"
    );
  }

  function closeSplitView({ preservePair = false, stayInReader = false, skipRender = false } = {}) {
    if (IS_SPLIT_PANE || !state.splitOpen) return;
    closeSplitViewMenu();
    closeRightTools({ render: false });
    pullSplitDraftToParent();
    clearSplitDropState();
    splitGroups();
    if (!preservePair) forgetPair(state.splitPair);
    const parked = preservePair && parkSplitPane();
    state.splitOpen = false;
    state.splitTabId = "";
    state.splitChildState = null;
    state.splitFocusedSide = "left";
    pendingSplitDraftForChild = null;
    const body = $("reader-split-body");
    const divider = $("split-divider");
    const host = $("split-pane-host");
    const btn = $("btn-split-view");
    body?.classList.remove("is-split");
    placePreviewBanner();
    $("reader-main-col")?.classList.remove("is-split-focused");
    host?.classList.remove("is-split-focused");
    $("stage-organize").classList.remove("is-split-focused");
    syncSplitView();
    divider?.classList.add("hidden");
    if (!parked) unloadSplitPane();
    btn?.setAttribute("aria-pressed", "false");
    syncSplitLeftEmptyState();
    if (!skipRender) {
      renderDocTabs();
      syncSharedActionBar();
      if (!state.doc.has_document && !stayInReader) {
        setCenterView("home");
      } else if (state.centerView === "reader" && state.doc.has_document) {
        requestAnimationFrame(() => renderMainPreview(false, { scrollToCurrent: true }));
      }
    }
  }

  async function swapSplitPanes() {
    if (IS_SPLIT_PANE || !state.splitOpen || !state.splitTabId || !state.activeTabId || !state.doc.has_document) return;
    closeSplitViewMenu();
    const leftId = state.activeTabId;
    const rightId = state.splitTabId;
    if (leftId === rightId) return;
    const leftDraft = Editor?.exportTabDraft?.(leftId) || null;
    const rightDraft = getSplitChild()?.exportDraft?.() || null;
    if (Editor?.importTabDraft) {
      Editor.importTabDraft(rightId, rightDraft);
    }
    state.splitTabId = leftId;
    await switchDocTab(rightId, { fromSwap: true });
    loadSplitTabInFrame(leftId, leftDraft);
    syncSplitSelector();
    renderDocTabs();
    setSplitFocus(state.splitFocusedSide === "left" ? "right" : "left");
  }

  // Replace the left document but keep the split. The previous left document stays open as a normal tab.
  async function openFileInLeftPane(fileObj = null, path = "", password = "") {
    if (!fileObj && !path && !BOOT.hasNativeDialogs) return pickForSplit("left");
    const name = fileObj?.name || path.split(/[\\/]/).pop();
    if (name) setLoading(true, `正在載入「${name}」至左側分割檢視…`);
    try {
      const source = path ? { path } : fileObj && { filename: fileObj.name, data_base64: await fileToBase64(fileObj) };
      if (source && state.doc.has_document && untouchedBlank()) {
        // The blank sheet on this side is replaced where it is.
        const opened = await apiPost("/api/doc/open", { ...source, password, new_tab: true, replace_blank: true });
        if (!path) tabSources.set(state.activeTabId, { file: fileObj });
        return showOpenedDocument(opened.document);
      }
      const res = source
        ? await apiPost("/api/doc/open", { ...source, password, new_tab: true, keep_active: true })
        : await apiPost("/api/dialogs/pick_open_pdf", { new_tab: true, keep_active: true });
      if (res.cancelled) return;
      if (res.password_required && res.path) {
        askPassword((pw) => openFileInLeftPane(null, res.path, pw), res.path);
        return;
      }
      const tabId = res.split_tab_id || res.document?.tab_id || "";
      if (!tabId) return;
      if (tabId === state.splitTabId) {
        setSplitFocus("right");
        toast("這份 PDF 目前已在右側開啟。", "info");
        return;
      }
      if (tabId !== state.activeTabId) {
        if (!path) tabSources.set(tabId, { file: fileObj });
        if (!tabPages.has(tabId) && res.document?.resume_page) tabPages.set(tabId, res.document.resume_page);
        if (!tabViews.has(tabId) && res.document?.resume_view) tabViews.set(tabId, res.document.resume_view);
      }
      await handleSplitDropTab("left", tabId);
    } catch (err) {
      if (err.code === "PASSWORD_REQUIRED") {
        setLoading(false);
        if (password) toast("密碼不正確，請重新輸入。", "error");
        askPassword((pw) => openFileInLeftPane(fileObj, path, pw), name);
        return;
      }
      toast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  let splitPickSide = "right";

  function pickForSplit(side) {
    splitPickSide = side;
    $("input-split-open").value = "";
    $("input-split-open").click();
  }

  async function openFileInSplitPane(fileObj = null, pathOverride = "", password = "") {
    if (IS_SPLIT_PANE) return;
    closeSplitViewMenu();
    // The right side may still be loading. Only it knows whether its blank sheet is untouched.
    for (let i = 0; i < 40 && state.splitTabId && !state.splitChildState; i++) await new Promise((done) => setTimeout(done, 50));
    const replace_tab = state.splitTabId && state.splitChildState?.blank ? state.splitTabId : "";
    try {
      let res = null;
      if (pathOverride) {
        res = await apiPost("/api/doc/open", { path: pathOverride, password, new_tab: true, keep_active: true, replace_tab });
      } else if (fileObj) {
        setLoading(true, `正在載入「${fileObj.name}」至右側分割檢視…`);
        const b64 = await fileToBase64(fileObj);
        res = await apiPost("/api/doc/open", {
          filename: fileObj.name,
          data_base64: b64,
          password,
          new_tab: true,
          keep_active: true,
          replace_tab,
        });
      } else if (BOOT.hasNativeDialogs) {
        res = await apiPost("/api/dialogs/pick_open_pdf", { new_tab: true, keep_active: true, replace_tab });
        if (res.cancelled) return;
        if (res.password_required && res.path) {
          askPassword((pw) => openFileInSplitPane(null, res.path, pw), res.path);
          return;
        }
      } else {
        return pickForSplit("right");
      }
      if (res?.tabs) {
        state.tabs = res.tabs;
      }
      const newTid = res?.split_tab_id || res?.tab_id || res?.document?.tab_id || "";
      if (!newTid) {
        renderDocTabs();
        return;
      }
      if (newTid === state.activeTabId && state.doc.has_document) {
        renderDocTabs();
        toast("這份 PDF 目前已在左側開啟。", "info");
        return;
      }
      if (!state.splitOpen) {
        openSplitView(newTid, "right");
      } else {
        pullSplitDraftToParent();
        state.splitTabId = newTid;
        syncSplitSelector();
        loadSplitTabInFrame(newTid);
        renderDocTabs();
        setSplitFocus("right");
      }
      if (res?.document?.doc_name) {
        pageFeedback(`已將「${res.document.doc_name}」載入右側分割檢視`);
      }
    } catch (err) {
      if (err.code === "PASSWORD_REQUIRED") {
        askPassword((pw) => openFileInSplitPane(fileObj, pathOverride, pw), pathOverride || fileObj?.name || "");
        return;
      }
      toastFailure(err);
    } finally {
      setLoading(false);
    }
  }

  function tabsSignature(tabs) {
    if (!Array.isArray(tabs)) return "";
    return tabs.map((t) => `${t.tab_id}:${t.doc_name}:${t.page_count}:${t.dirty ? 1 : 0}:${t.active ? 1 : 0}`).join("|");
  }

  if (!IS_SPLIT_PANE) {
    window.__foldpdfSyncSplitDrafts = pullSplitDraftToParent;
    window.__foldpdfSplitHost = {
      snaps: () => prefs.snapObjects !== false,
      toolInUse,
      openPagePanel: () => { if (!state.leftOpen) setLeftOpen(true); },
      scanChoices,
      waitingFiles,
      scanStart,
      cropChoice,
      toolsAreMoving: () => movingTools,
      showSaved,
      showsIcons: () => state.advanced.selectionBar !== false,
      toolBoxes,
      draggedPages: () => pageDrag,
      endPageDrag() { pageDrag = null; clearDropMarks(); },
      requestPageCopy,
      quietSpeech: () => speech.quiet(),
      movesPages: () => movesPages,
      tabsWithoutEdits,
      shownTab: () => state.activeTabId,
      applyLinkedDocument: (doc) => applyDocState(doc),
      tabSpreads,
      onChildReady(tabId) {
        if (pendingSplitDraftForChild && pendingSplitDraftForChild.tabId === tabId) {
          const { draft } = pendingSplitDraftForChild;
          pendingSplitDraftForChild = null;
          getSplitChild()?.importDraft?.(tabId, draft);
        }
        if (onItsWay?.tabId === tabId) onItsWay = null;
        if (Anim) getSplitChild()?.setTheme?.(Anim.getStoredThemeMode());
        const activeMode = Editor?.getMode?.();
        if (activeMode) getSplitChild()?.setMode?.(activeMode, Editor.placement());
        syncSplitView();
        getSplitChild()?.setActive?.(state.splitFocusedSide === "right");
      },
      onChildFocus(tabId) {
        if (!state.splitOpen || tabId !== state.splitTabId) return;
        closePageContextMenu();
        if (state.splitFocusedSide !== "right") setSplitFocus("right");
      },
      // The right document can switch views by itself, for example by double-clicking a page thumbnail.
      onChildView(tabId, view) {
        if (tabId !== state.splitTabId || !showsBothSplitDocuments() || view === state.centerView) return;
        if (view === "reader" || view === "organize") setCenterView(view);
      },
      onChildLoaded: () => syncSplitView(),
      hostPagePanel,
      showContextMenu,
      onPanelTab(name) {
        if (isRightPaneActive() && state.leftTab !== name) switchLeftTab(name);
      },
      onChildMode(tabId, mode, placement) {
        if (state.splitOpen && tabId === state.splitTabId) Editor?.mirrorMode?.(mode, placement);
      },
      async openResultTab(tabId, name) {
        await switchDocTab(tabId);
        toast(`已在新分頁開啟「${name}」，原本的分割可從上方分頁切回。`, "success");
      },
      openToolWhenShown: (tool) => inTurn(() => tabSwitch).then(() => openRightDrawer(tool)),
      async showCopiedPages(tabId, res, message) {
        if (tabId === state.activeTabId) {
          setSplitFocus("left");
          applyDocState(res.document);
        } else await switchDocTab(tabId);
        if (state.activeTabId === tabId) scrollToPageUid(res.document.pages[res.first].uid, { smooth: false });
        showPreviewBanner(message);
      },
      openRightTools(name) {
        endToolMode(state.rightTools || state.activeDrawer, name);
        openRightTools(name);
      },
      closeRightTools() {
        endToolMode(state.rightTools, null);
        closeRightTools();
      },
      openMonoBatch() {
        setSplitFocus("left");
        openMonoBatch();
      },
      openBatchFor(operation, options) {
        setSplitFocus("left");
        openBatchFor(operation, options);
      },
      openMainDrawer(name) {
        setSplitFocus("left");
        openRightDrawer(name);
      },
      onChildShortcut(init) {
        if (!state.splitOpen) return;
        window.focus();
        document.body.dispatchEvent(new KeyboardEvent("keydown", init));
      },
      onChildUpdate(tabId, info) {
        if (!state.splitOpen || tabId !== state.splitTabId) return;
        // The right window only knows its own tab reliably. Tabs opened elsewhere are missing from its list.
        const own = info?.tabs?.find((t) => t.tab_id === tabId);
        const merged = own ? state.tabs.map((t) => (t.tab_id === tabId ? { ...own, active: t.active } : t)) : state.tabs;
        const tabsChanged = tabsSignature(merged) !== tabsSignature(state.tabs);
        // Keep the revision current even when nothing visible in the tab strip changed.
        state.tabs = merged;
        if (tabsChanged) renderDocTabs();
        const dot = document.querySelector(`.doc-tab[data-tab-id="${tabId}"] .dirty-dot`);
        if (dot) dot.classList.toggle("hidden", !info?.dirty && !info?.pending);
        if (state.splitOpen && tabId === state.splitTabId) {
          state.splitChildState = info;
          syncSplitPagers();
          if (state.splitFocusedSide === "right") {
            syncSharedActionBar();
          }
          if (tabsChanged) syncSplitSelector();
          else {
            const sel = $("split-tab-select");
            const opt = sel?.querySelector(`option[value="${tabId}"]`);
            const tab = (state.tabs || []).find((t) => t.tab_id === tabId);
            if (opt && tab) {
              const dirtyMark = info?.dirty || info?.pending ? "● " : "";
              opt.textContent = `${dirtyMark}${tab.doc_name}（${tab.page_count} 頁）`;
            }
          }
        }
      },
      onChildScroll(ratio) {
        if (!state.splitOpen || !state.splitSyncScroll || state.splitSyncing) return;
        const leftScroll = $("reader-scroll");
        if (!leftScroll) return;
        const maxTop = Math.max(0, leftScroll.scrollHeight - leftScroll.clientHeight);
        state.splitSyncing = true;
        leftScroll.scrollTop = Math.round(maxTop * ratio);
        requestAnimationFrame(() => { state.splitSyncing = false; });
      },
    };
  }

  // Polling must not commit text being typed, so any open inline editor also counts as use.
  function unusedBlankTab() {
    const unused = !state.splitOpen && state.doc.untitled && !state.doc.dirty && state.doc.page_count === 1 &&
      !Editor?.pending().total && !Editor?.getMode() && !document.querySelector(".inline-pdf-text");
    return unused ? state.activeTabId : "";
  }

  async function syncServerState(initial = false) {
    try {
      const stateUrl = IS_SPLIT_PANE && splitPinnedTabId
        ? `/api/state?tab=${encodeURIComponent(splitPinnedTabId)}`
        : (initial ? "/api/state" : `/api/state?since=${state.lastEventSeq}&blank=${unusedBlankTab()}`);
      const data = await apiGet(stateUrl);
      if (!IS_SPLIT_PANE && data.unlock_pending) promptExternalUnlock().catch(err => toast(err.message, "error"));
      if (initial) {
        syncTabsFromPayload(data);
        if (!IS_SPLIT_PANE) applyMergeQueue(data.merge_queue);
        if (data.document.has_document) showOpenedDocument(data.document, true);
        else applyDocState(data.document);
        if (data.event && data.event.seq) state.lastEventSeq = data.event.seq;
        if (!IS_SPLIT_PANE && data.merge_queue.count > 0 && (data.merge_queue.incoming_seq || 0) > state.lastAutoMergedSeq) {
          openRightDrawer("merge");
          scheduleExternalMergePrompt();
        }
        if (IS_SPLIT_PANE) {
          window.parent?.__foldpdfSplitHost?.onChildReady?.(splitPinnedTabId);
          notifySplitParentState();
        }
        return;
      }

      if ((data.quiet || 0) !== quietSeen) {
        quietSeen = data.quiet;
        speech.quiet();
        getSplitChild()?.quietSpeech?.();
      }
      if (data.dock) dockTabs();
      if (data.arrivals) takeArrivals();
      if ((data.settings || 0) !== settingsSeen) {
        settingsSeen = data.settings;
        syncWindows(false);
      }
      if (data.close_requested && !files?.isPrinting?.()) workspace.requestExit();
      if (data.event && data.event.seq && data.event.seq > state.lastEventSeq) {
        state.lastEventSeq = data.event.seq;
        applyMergeQueue(data.merge_queue);
        if (data.event.kind === "merge") {
          openRightDrawer("merge");
          if (Anim) Anim.showFeedback("merge", `已從資料夾匯入（共 ${data.merge_queue.count} 項）`);
          if (data.merge_queue.count > 0) {
            scheduleExternalMergePrompt();
          }
        } else if (data.event.kind === "open") {
          if (data.event.payload?.already_open) data.document.already_open = true;
          if (data.event.payload?.replaced_blank) forgetReplacedBlank();
          syncTabsFromPayload(data);
          showOpenedDocument(data.document);
        }
      }
    } catch {
      // Ignore transient poll errors
    }
  }

  let rotationQueue = Promise.resolve();
  let rotating = 0, failedTurns = 0;
  const TURN_FAILED = "頁面旋轉沒有完成，已停止操作。請確認頁面方向後再試一次。";

  // Whatever takes up the pages, or what is drawn on them, waits here until every turn asked for before is on screen.
  // False when a turn failed meanwhile. The turns themselves must not wait for it, nor what they do first.
  async function turnsSettled() {
    const failed = failedTurns;
    while (rotating) await rotationQueue;
    return failed === failedTurns;
  }

  function runRotate(delta, explicitUids = null) {
    if (!explicitUids && state.centerView === "organize" && !state.selectedUids.size) return;
    const uids = explicitUids?.length ? explicitUids : getTargetUids();
    if (!uids.length) return;
    const tab = state.activeTabId;
    const selected = new Set(uids);
    const indices = state.doc.pages.flatMap((p, i) => selected.has(p.uid) ? [i] : []);
    // Preserve every click, including a quick double click for 180 degrees.
    // Never follow the current tab or selection after a request was queued.
    rotating++;
    rotationQueue = rotationQueue.then(async () => {
      if (tab !== state.activeTabId) return;
      // The turn before this one may have put changed text into the PDF, which gives the pages new ids.
      const now = uids.every((uid) => state.doc.pages.some((page) => page.uid === uid)) ? uids : indices.map((i) => state.doc.pages[i]?.uid);
      const res = await apiPost("/api/doc/rotate", { uids: now, delta, expected_tab_id: tab });
      if (tab !== state.activeTabId) return;
      if (state.centerView === "organize" && !state.selectedUids.size &&
          indices.some(i => !selected.has(res.document.pages[i]?.uid))) {
        // Committing pending text before rotation regenerates the page IDs.
        state.selectedUids = new Set(indices.map(i => res.document.pages[i].uid));
      }
      applyDocState(res.document);
      if (rotating === 1) showPreviewBanner("已旋轉 " + uids.length + " 頁，可按 Ctrl+Z 復原。");
    }).catch(async (err) => {
      failedTurns++;
      toast(err.message, "error");
      // The page may have been turned all the same. Show it as it is.
      const { document: doc } = await apiGet(`/api/state?tab=${encodeURIComponent(tab)}`);
      if (tab === state.activeTabId && doc?.revision !== state.doc.revision) applyDocState(doc);
    }).catch(() => {}).finally(() => { rotating--; });
    return rotationQueue;
  }

  let insertTarget;
  function chooseInsertion(file) {
    const anchor = lastSelection();
    const index = state.doc.pages.findIndex(p => p.uid === anchor);
    insertTarget = { file, tab: state.activeTabId, doc: state.doc };
    $("insert-heading").textContent = file ? "插入檔案" : "插入空白頁";
    $("insert-ok").textContent = file ? "選擇檔案…" : "插入空白頁";
    $("insert-page").max = state.doc.page_count;
    $("insert-page").value = Math.max(1, index + 1);
    $("insert-side").value = "after";
    updateInsertionHint();
    $("organize-feedback")?.remove();
    $("insert-dialog").showModal();
    $("insert-page").select();
  }

  function insertionIndex() {
    return $("insert-page").valueAsNumber - ($("insert-side").value === "before" ? 1 : 0);
  }

  function updateInsertionHint() {
    const count = state.doc.page_count;
    $("insert-hint").textContent = $("insert-page").validity.valid
      ? `共 ${count} 頁，插入後從第 ${insertionIndex() + 1} 頁開始。`
      : `請輸入 1 到 ${count} 的整數頁次。`;
  }

  function showInsertion(doc, at) {
    const page = doc.pages[at];
    state.currentUid = page.uid;
    state.selectedUids.clear();
    if (state.centerView === "organize") state.selectedUids.add(page.uid);
    applyDocState(doc);
    if (state.centerView === "organize") focusCard(page.uid);
  }

  async function runInsertBlank(explicitAtIdx = null) {
    let atIdx = explicitAtIdx;
    if (atIdx === null || atIdx === undefined) {
      const curIdx = state.doc.pages.findIndex((p) => p.uid === state.currentUid);
      atIdx = curIdx >= 0 ? curIdx + 1 : state.doc.pages.length;
    }
    try {
      const res = await apiPost("/api/doc/insert_blank", { at_index: atIdx, preset: "match" });
      showInsertion(res.document, atIdx);
      showPreviewBanner(`已於第 ${atIdx + 1} 頁位置插入空白頁（可繼續編輯、復原、列印或儲存）。`);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function runInsertFileAt(explicitAtIdx = null) {
    let atIdx = explicitAtIdx;
    if (atIdx === null || atIdx === undefined) {
      const curIdx = state.doc.pages.findIndex((p) => p.uid === state.currentUid);
      atIdx = curIdx >= 0 ? curIdx + 1 : state.doc.pages.length;
    }
    if (BOOT.hasNativeDialogs) {
      setLoading(true, "等待選擇要插入的檔案…");
      try {
        const res = await apiPost("/api/dialogs/pick_insert_file", { at_index: atIdx });
        if (res.cancelled) return;
        if (res.document) {
          showInsertion(res.document, atIdx);
          showPreviewBanner(`已插入 ${res.filename || "檔案"}（可繼續編輯、復原、列印或儲存）。`, "merge", `已插入 ${res.filename || "檔案"}`);
        }
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    } else {
      state.pendingInsertIndex = atIdx;
      state.insertDoc = state.doc;
      $("input-insert-file").value = "";
      $("input-insert-file").click();
    }
  }

  async function runDeleteSelected(explicitUids = null) {
    const uids = explicitUids && explicitUids.length ? explicitUids : getTargetUids();
    if (!uids.length) return;
    try {
      const res = await apiPost("/api/doc/delete", { uids });
      state.selectedUids.clear();
      applyDocState(res.document);
      showPreviewBanner(`已刪除 ${uids.length} 頁（可按「復原」或 Ctrl+Z 還原）。`);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function getPageNumbersSpecForUids(uids) {
    const set = new Set(uids);
    return state.doc.pages.filter((p) => set.has(p.uid)).map((p) => p.page_number).join(", ");
  }

  async function runExtractPagesSaveAs(uids) {
    const spec = getPageNumbersSpecForUids(uids);
    if (spec) await saveExtractedPages(spec);
  }

  async function saveExtractedPages(spec) {
    setLoading(true, `正在擷取第 ${spec} 頁並準備另存…`);
    try {
      const res = await apiPost("/api/tools/split_extract", {
        ranges: spec,
        preview_only: false,
        apply_to_session: false,
        use_dialog: BOOT.hasNativeDialogs,
      });
      if (res.cancelled) {
        toast("已取消另存擷取頁面。");
        return;
      }
      if (res.saved_path) {
        showSaved(res.saved_path, `已另存第 ${spec} 頁`);
      } else if (res.download_url) {
        triggerDownload(res.download_url, res.filename);
        toast(`已下載擷取頁面：${res.filename}`, "success");
      }
      if (Anim) Anim.showFeedback("split", `已擷取另存第 ${spec} 頁`);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  async function runExtractPagesPreview(uids) {
    const spec = getPageNumbersSpecForUids(uids);
    if (!spec) return;
    setLoading(true, `正在擷取第 ${spec} 頁並開啟新分頁…`);
    try {
      const res = await apiPost("/api/tools/split_extract", {
        ranges: spec,
        preview_only: true,
        open_in_new_tab: true,
      });
      state.docFromMerge = false;
      state.selectedUids.clear();
      state.currentUid = null;
      if (res.document) applyDocState(res.document, { animateOpen: true, switchToReader: true });
      showPreviewBanner(`已於新分頁開啟第 ${spec} 頁（原檔案分頁保留不變，可繼續編輯、列印或另存）。`, "split", `已開啟新分頁（第 ${spec} 頁）`);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  async function runExportPagePng(uid, pageNum) {
    setLoading(true, `正在匯出第 ${pageNum} 頁高畫質 PNG 圖片…`);
    try {
      const res = await apiPost("/api/doc/page/export_image", {
        uid,
        dpi: 200,
        use_dialog: BOOT.hasNativeDialogs,
      });
      if (res.cancelled) {
        toast("已取消匯出圖片。");
        return;
      }
      if (res.saved_path) {
        showSaved(res.saved_path, `已將第 ${pageNum} 頁存成圖片`);
      } else if (res.download_url) {
        triggerDownload(res.download_url, res.filename);
        toast(`已下載圖片：${res.filename}`, "success");
      }
      if (Anim) Anim.showFeedback("save", `第 ${pageNum} 頁已存成 PNG`);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  async function extractImage(point, format) {
    if (Editor?.pending().redactions) return toast("請先完成永久塗黑，再擷取圖片。", "error");
    if (point.expected_tab_id !== state.activeTabId || point.revision !== state.doc.revision) {
      return toast("文件已變更，請重新選擇圖片。", "error");
    }
    const path = "/api/doc/embedded_image";
    setLoading(true, "正在擷取原始圖片…");
    try {
      if (format === "copy") {
        if (!navigator.clipboard?.write || !window.ClipboardItem) throw new Error("此環境無法複製圖片，請改用另存圖片。");
        const copyHeaders = { "Content-Type": "application/json", "X-FoldPDF-Token": BOOT.token };
        if (IS_SPLIT_PANE && splitPinnedTabId) copyHeaders["X-FoldPDF-Tab"] = splitPinnedTabId;
        const resp = await fetch(path, { method: "POST",
          headers: copyHeaders,
          body: JSON.stringify({ ...point, copy: true }) });
        if (!resp.ok) throw new Error((await resp.json()).error);
        const blob = await resp.blob();
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        toast("已複製原始圖片，貼上前請確認沒有被遮蓋的敏感內容。", "success");
      } else {
        const res = await apiPost(path, { ...point, format, use_dialog: BOOT.hasNativeDialogs });
        if (res.cancelled) return;
        if (res.saved_path) return showSaved(res.saved_path, "已儲存圖片");
        triggerDownload(res.download_url, res.filename);
        toast("已匯出圖片 " + res.filename, "success");
      }
    } catch (err) {
      toast(err.name === "NotAllowedError" ? "無法寫入剪貼簿，請改用另存圖片。" : err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  // Part of a page as a picture or as text, for the tool in the left rail. True when it is done.
  async function captureArea(action, pageIndex, area) {
    const annotations = Editor.annotationPayload();
    if (Editor.pending().redactions) {
      toast("請先完成永久塗黑，再截圖。", "error");
      return false;
    }
    const request = { ...area, action, annotations, uid: state.doc.pages[pageIndex]?.uid, revision: state.doc.revision,
      scan: scanFix?.shown() || null };
    const path = "/api/doc/page/capture";
    setLoading(true, action === "text" ? "正在辨識框選範圍的文字（首次使用需載入模型）…" : "正在產生截圖…");
    try {
      if (action === "copy") {
        if (!navigator.clipboard?.write || !window.ClipboardItem) throw new Error("此環境無法複製圖片，請改用「存成圖片」。");
        const headers = { "Content-Type": "application/json", "X-FoldPDF-Token": BOOT.token };
        if (IS_SPLIT_PANE && splitPinnedTabId) headers["X-FoldPDF-Tab"] = splitPinnedTabId;
        const resp = await fetch(path, { method: "POST", headers, body: window.objectLayout.asBody(request) });
        if (!resp.ok) throw new Error((await resp.json()).error);
        const blob = await resp.blob();
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        const { width, height } = await createImageBitmap(blob);
        toast("已複製截圖，可用 Ctrl+V 貼到其他程式或這份文件。", "success");
        return { width, height };
      }
      const res = await apiPost(path, { ...request, use_dialog: BOOT.hasNativeDialogs });
      if (action === "text") {
        if (!res.text) {
          toast("框選範圍沒有辨識到文字。", "error");
          return false;
        }
        $("capture-text").value = res.text;
        $("capture-text-dialog").showModal();
        return true;
      }
      if (res.cancelled) return false;
      if (res.saved_path) showSaved(res.saved_path, "已儲存截圖");
      else {
        triggerDownload(res.download_url, res.filename);
        toast("已將截圖存成 " + res.filename, "success");
      }
      return true;
    } catch (err) {
      toast(err.name === "NotAllowedError" ? "無法寫入剪貼簿，請改用「存成圖片」。" : err.message, "error");
      return false;
    } finally {
      setLoading(false);
    }
  }

  function closePageContextMenu() {
    clearTimeout(submenuTimer);
    for (const id of ["pdf-context-menu", "pdf-context-submenu"]) $(id)?.classList.add("hidden");
  }

  async function copyTextToClipboard(text, label = "文字") {
    const clean = String(text || "");
    if (!clean.trim()) {
      toast(`沒有可複製的${label}。`, "info");
      return;
    }
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(clean);
        copied = true;
      }
    } catch (_) {}
    if (!copied) {
      const ta = document.createElement("textarea");
      ta.value = clean;
      ta.setAttribute("readonly", "");
      ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0;";
      document.body.appendChild(ta);
      ta.select();
      try { copied = document.execCommand("copy"); } catch (_) {}
      ta.remove();
    }
    if (copied) {
      toast(`已複製${label}（${clean.length} 字）。`, "success");
    } else {
      toast("無法存取系統剪貼簿，請改用 Ctrl+C 複製。", "error");
    }
  }

  async function copyPageAllText(pageUid, pageNumber) {
    try {
      const data = await apiGet("/api/doc/page/" + encodeURIComponent(pageUid) + "/reader_text");
      const text = (data.blocks || []).map((b) => String(b.text || "").trim()).filter(Boolean).join("\n");
      if (!text) {
        toast(`第 ${pageNumber} 頁尚無可複製文字（掃描頁可先執行 OCR 辨識）。`, "info");
        return;
      }
      await copyTextToClipboard(text, `第 ${pageNumber} 頁文字`);
    } catch (err) {
      toast(err.message || "讀取本頁文字失敗。", "error");
    }
  }

  // Ctrl+V gets the clipboard with its event. A menu has to ask for it.
  async function pasteFromMenu(place) {
    try {
      const headers = { "Content-Type": "application/json", "X-FoldPDF-Token": BOOT.token };
      const resp = await fetch("/api/clipboard/picture", { method: "POST", headers, body: "{}" });
      let picture = null;
      if (resp.headers.get("Content-Type")?.startsWith("image/")) picture = await resp.blob();
      else {
        const answer = await resp.json();
        if (!resp.ok) throw new Error(answer.error);
        if (!answer.empty) {
          for (const item of await navigator.clipboard.read()) {
            const type = item.types.find((t) => t.startsWith("image/"));
            if (type) picture = await item.getType(type);
          }
        }
      }
      if (!await Editor.pasteAt(picture, place)) toast("剪貼簿裡沒有圖片或複製的物件。");
    } catch (err) {
      toast(err.name === "NotAllowedError" ? "無法讀取剪貼簿，請改按 Ctrl+V。" : err.message, "error");
    }
  }

  function openPageContextMenu(ev, pageUid) {
    if (!state.doc.has_document) return;
    ev.preventDefault();
    ev.stopPropagation();

    const pageIdx = state.doc.pages.findIndex((p) => p.uid === pageUid);
    if (pageIdx < 0) return;
    const page = state.doc.pages[pageIdx];
    const icons = state.centerView === "reader" && ev.target.closest(".preview-canvas-wrap") ? selectionBar.iconsFor(ev, pageUid) : null;
    const words = icons ? speech.selection() : state.centerView === "reader" && ev.target.closest(".preview-canvas-wrap") ? Editor.framedLines(pageUid) : null;
    selectionBar.hide();

    if (state.centerView === "organize" && !state.selectedUids.has(pageUid)) {
      selectCard(pageUid);
    } else if (state.currentUid !== pageUid) {
      setActivePageIndicator(pageUid, { scrollThumb: false });
    }

    const useMulti = state.selectedUids.size > 1 && state.selectedUids.has(pageUid);
    const targetUids = useMulti ? [...state.selectedUids] : [pageUid];
    const targetCount = targetUids.length;
    const canDelete = state.doc.page_count - targetCount >= 1;
    const targetLabel = useMulti ? `已選取 ${targetCount} 頁` : `第 ${page.page_number} 頁`;
    // With several pages chosen, what is about one page names it.
    const here = useMulti ? `第 ${page.page_number} 頁` : "";

    const turn = [
      { ico: "↻", label: "向右旋轉", action: () => runRotate(90, targetUids) },
      { ico: "↺", label: "向左旋轉", action: () => runRotate(270, targetUids) },
    ];
    const insert = [
      { ico: "↑", label: `${here}前面插入空白頁`, action: () => runInsertBlank(pageIdx) },
      { ico: "↓", label: `${here}後面插入空白頁`, action: () => runInsertBlank(pageIdx + 1) },
      { ico: "＋", label: `${here}後面插入檔案…`, action: () => runInsertFileAt(pageIdx + 1) },
    ];
    const take = [
      { ico: "⧉", label: "開成新分頁", action: () => runExtractPagesPreview(targetUids) },
      { ico: "↧", label: "另存成 PDF…", action: () => runExtractPagesSaveAs(targetUids) },
      { ico: "▧", label: `${here}另存成 PNG…`, action: () => runExportPagePng(page.uid, page.page_number) },
    ];
    const remove = { ico: "✕", label: useMulti ? "刪除這些頁面" : "刪除這一頁", danger: true, disabled: !canDelete,
      action: () => runDeleteSelected(targetUids) };

    const wrap = ev.target.closest(".preview-canvas-wrap");
    if (!wrap || state.centerView !== "reader") {
      // On a thumbnail everything is about the page.
      return showContextMenu(ev, targetLabel, [...turn, { sep: true }, ...insert, { sep: true }, ...take, { sep: true }, remove],
        "共 " + state.doc.page_count + " 頁");
    }

    const rect = wrap.getBoundingClientRect(), nx = (ev.clientX - rect.left) / rect.width, ny = (ev.clientY - rect.top) / rect.height;
    // On something that was drawn or pasted the menu is about that.
    const object = Editor.objectMenu(ev, () => pasteFromMenu({ uid: pageUid, nx, ny }));
    if (object) return showContextMenu(ev, ...object, targetLabel);
    const mark = Editor.markAt(pageUid, ev.clientX, ev.clientY);
    const unmark = mark ? [{ ico: "✕", label: "移除" + mark.summaryLabel, action: () => Editor.removeObject(mark.id) }] : [];
    const point = { uid: pageUid, expected_tab_id: state.activeTabId, revision: state.doc.revision, nx, ny };
    showContextMenu(ev, targetLabel, [
      ...(icons ? [{ node: icons }] : []),
      ...(words ? [{ ico: "✎", label: "改字", action: () => Editor.editWords(words) }, { sep: true }] : icons ? [{ sep: true }] : []),
      ...unmark,
      { ico: "▣", label: "貼上", key: "Ctrl+V", action: () => pasteFromMenu({ uid: pageUid, nx, ny }) },
      { ico: "⎘", label: "複製整頁文字", disabled: Boolean(page.is_blank), action: () => copyPageAllText(pageUid, page.page_number) },
      { ico: "▶", label: "朗讀", disabled: Boolean(page.is_blank), items: [
        { ico: "▶", label: "從這裡開始", action: () => speech.readFrom(pageUid, nx, ny) },
        { ico: "▤", label: "只唸這個區塊", action: () => speech.readFrom(pageUid, nx, ny, true) },
      ] },
      ...(!page.is_blank && reader.pictureAt(wrap, nx, ny) ? [{ ico: "▧", label: "圖片", items: [
        { ico: "⎘", label: "複製圖片", action: () => extractImage(point, "copy") },
        { ico: "↧", label: "另存成 PNG…", action: () => extractImage(point, "png") },
        { ico: "↧", label: "另存成 JPG…", action: () => extractImage(point, "jpg") },
      ] }] : []),
      { sep: true },
      { ico: "↻", label: "旋轉", items: turn },
      { ico: "＋", label: "插入", items: insert },
      { ico: "⧉", label: "擷取", items: take },
      { ico: "⎙", label: "列印…", key: "Ctrl+P", action: () => printCurrentDocument() },
      { sep: true },
      remove,
    ], "共 " + state.doc.page_count + " 頁");
  }

  // The help menu looks and works like the file menu.
  const helpCommands = new Map();
  function bindHelpMenu(entries) {
    const menu = $("help-menu"), trigger = $("btn-help");
    const dismiss = (restore = false) => {
      menu.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      if (restore) trigger.focus();
    };
    const run = (action) => {
      dismiss();
      closePageContextMenu();
      Editor?.finishInline();
      action();
    };
    for (const entry of entries) {
      if (!entry) { menu.append(document.createElement("hr")); continue; }
      const [id, title, shortcut, action] = entry;
      const button = document.createElement("button"), label = document.createElement("span"), key = document.createElement("kbd");
      button.id = "help-" + id;
      button.setAttribute("role", "menuitem");
      label.textContent = title;
      key.textContent = shortcut;
      button.append(label, key);
      button.addEventListener("click", () => run(action));
      helpCommands.set(id, () => run(action));
      menu.append(button);
    }
    const open = () => {
      Editor?.finishInline();
      menu.hidden = false;
      const box = trigger.getBoundingClientRect();
      menu.style.left = Math.max(6, Math.min(box.left, innerWidth - menu.offsetWidth - 6)) + "px";
      menu.style.top = box.bottom + "px";
      trigger.setAttribute("aria-expanded", "true");
      menu.querySelector("button").focus();
    };
    trigger.addEventListener("click", () => (menu.hidden ? open() : dismiss(true)));
    trigger.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowDown" && menu.hidden) { ev.preventDefault(); open(); }
    });
    menu.addEventListener("keydown", (ev) => {
      const items = [...menu.querySelectorAll("button")], at = items.indexOf(ev.target);
      const step = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
      if (step) items[(at + step + items.length) % items.length].focus();
      else if (ev.key === "Escape" || ev.key === "Tab") dismiss(true);
      else if (["Enter", " "].includes(ev.key)) return;
      else return dismiss();
      ev.preventDefault();
      ev.stopPropagation();
    });
    document.addEventListener("pointerdown", (ev) => {
      if (!menu.hidden && !ev.target.closest("#btn-help, #help-menu")) dismiss();
    });
    window.addEventListener("resize", () => dismiss());
    window.addEventListener("blur", () => dismiss());
  }

  // Entries with `items` open them in a second menu beside the first.
  let submenuTimer = 0, menuTrail = [];
  // On the way to an open submenu the pointer crosses other entries. They wait until it stops or turns away.
  function headingForSubmenu() {
    const submenu = $("pdf-context-submenu"), now = performance.now();
    menuTrail = menuTrail.filter((p) => now - p.time < 200);
    if (submenu.classList.contains("hidden") || menuTrail.length < 2) return false;
    const a = menuTrail[0], b = menuTrail[menuTrail.length - 1], box = submenu.getBoundingClientRect();
    const toRight = box.left >= $("pdf-context-menu").getBoundingClientRect().left + 20, near = toRight ? box.left : box.right;
    const gone = (b.x - a.x) * (toRight ? 1 : -1), left = (near - b.x) * (toRight ? 1 : -1);
    if (gone < 1) return false;
    const reach = b.y + (b.y - a.y) / gone * Math.max(left, 0);  // Where it will arrive
    return reach > box.top - 30 && reach < box.bottom + 30;
  }

  function fillContextMenu(menu, entries) {
    const submenu = $("pdf-context-submenu"), first = menu !== submenu;
    const fold = () => {
      submenu.classList.add("hidden");
      menu.querySelector(".ctx-item.open")?.classList.remove("open");
      menu.querySelector("[aria-expanded=true]")?.setAttribute("aria-expanded", "false");
    };
    for (const entry of entries) {
      if (entry.node) {
        menu.appendChild(entry.node);
        continue;
      }
      if (entry.sep) {
        const hr = document.createElement("div");
        hr.className = "ctx-sep";
        menu.appendChild(hr);
        continue;
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.setAttribute("role", "menuitem");
      btn.className = "ctx-item" + (entry.danger ? " danger" : "");
      btn.disabled = Boolean(entry.disabled);
      btn.innerHTML = `<span class="ctx-ico">${entry.ico}</span><span>${escapeHtml(entry.label)}</span>` +
        (entry.items ? '<span class="ctx-more" aria-hidden="true">›</span>' : entry.key ? `<kbd>${escapeHtml(entry.key)}</kbd>` : "");
      const unfold = () => {
        if (btn.classList.contains("open") || !btn.isConnected || menu.classList.contains("hidden")) return;
        fold();
        btn.classList.add("open");
        btn.setAttribute("aria-expanded", "true");
        submenu.replaceChildren();
        submenu.setAttribute("aria-label", entry.label);
        fillContextMenu(submenu, entry.items);
        submenu.classList.remove("hidden");
        const from = menu.getBoundingClientRect(), row = btn.getBoundingClientRect(), wide = submenu.offsetWidth;
        // Beside the menu, or over it where a narrow window has no room on either side
        const left = from.right - 4 + wide <= window.innerWidth - 8 ? from.right - 4 : Math.max(8, from.left + 4 - wide);
        submenu.style.left = `${left}px`;
        submenu.style.top = `${Math.max(8, Math.min(row.top - 7, window.innerHeight - submenu.offsetHeight - 8))}px`;
      };
      if (entry.items) btn.setAttribute("aria-haspopup", "menu");
      if (first) btn.addEventListener("pointerenter", (ev) => {
        clearTimeout(submenuTimer);
        if (ev.pointerType === "touch") return;
        const choose = () => {
          if (headingForSubmenu()) submenuTimer = setTimeout(choose, 100);
          else if (entry.items && !btn.disabled) unfold();
          else fold();
        };
        submenuTimer = setTimeout(choose, 130);
      });
      btn.addEventListener("click", (clickEv) => {
        clickEv.stopPropagation();
        clearTimeout(submenuTimer);
        if (entry.items) return unfold();
        closePageContextMenu();
        entry.action();
      });
      menu.appendChild(btn);
    }
    if (first) menu.onpointermove = (ev) => menuTrail.push({ x: ev.clientX, y: ev.clientY, time: performance.now() });
    else menu.onpointerenter = () => clearTimeout(submenuTimer);
  }

  function showContextMenu(ev, label, entries, detail = "") {
    // A menu opened from the hosted panel must appear beside it, in the main window.
    if (IS_SPLIT_PANE && ev.target && ev.target.ownerDocument !== document) {
      window.parent.__foldpdfSplitHost.showContextMenu(ev, label, entries, detail);
      return;
    }
    const menu = $("pdf-context-menu");
    menu.replaceChildren();
    menu.scrollTop = 0;
    menu.setAttribute("aria-label", detail ? "PDF 頁面快捷選單" : "分頁快捷選單");
    const head = document.createElement("div");
    head.className = "ctx-menu-head";
    head.innerHTML = "<span>" + escapeHtml(label) + "</span><span>" + escapeHtml(detail) + "</span>";
    menu.appendChild(head);

    $("pdf-context-submenu").classList.add("hidden");
    fillContextMenu(menu, entries);

    const rs = $("reader-scroll");
    state.ctxMenuScrollTop = rs ? rs.scrollTop : 0;
    state.ctxMenuScrollLeft = rs ? rs.scrollLeft : 0;
    menu.classList.remove("hidden");
    menu.style.left = "0px";
    menu.style.top = "0px";
    const mw = menu.offsetWidth;
    const mh = menu.offsetHeight;
    const left = Math.max(8, Math.min(ev.clientX, window.innerWidth - mw - 8));
    const ceiling = document.body.classList.contains("lower-tools") ? $("stage-organize").getBoundingClientRect().top : 0;
    const top = Math.max(ceiling + 8, Math.min(ev.clientY, window.innerHeight - mh - 8));
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
  }

  // --- Live Interactive Watermark Studio ---
  function parseWatermarkPageSet(spec, total) {
    const raw = String(spec || "").trim();
    if (!raw) return null;
    const set = new Set();
    for (const part of raw.split(/[,，、;；]+/)) {
      const seg = part.trim();
      if (!seg) continue;
      const m = seg.match(/^(\d+)\s*[-~～]\s*(\d+)$/);
      if (m) {
        const a = Math.max(1, Math.min(total, Number(m[1])));
        const b = Math.max(1, Math.min(total, Number(m[2])));
        for (let p = Math.min(a, b); p <= Math.max(a, b); p++) set.add(p);
      } else if (/^\d+$/.test(seg)) {
        const p = Number(seg);
        if (p >= 1 && p <= total) set.add(p);
      }
    }
    return set.size ? set : null;
  }

  function watermarkLayer(type = state.wmTarget) {
    return state.wmLayers[type] ??= { x: 0.5, y: 0.5, opacity: 0.25 };
  }

  function currentWatermarkApplied() {
    return state.wmBakedTabId === state.activeTabId && state.wmBakedRev === state.doc.revision;
  }

  function selectWatermarkLayer(type) {
    const layer = watermarkLayer(type);
    state.wmTarget = type;
    document.querySelector(`input[name="wm-type"][value="${type}"]`).checked = true;
    $("wm-text-fields").classList.toggle("hidden", type !== "text");
    $("wm-image-fields").classList.toggle("hidden", type !== "image");
    $("wm-opacity").value = String(layer.opacity);
    syncWatermarkControlsUI();
  }

  function enableWatermarkPair() {
    $("wm-combine").checked = true;
    const other = state.wmTarget === "text" ? "image" : "text";
    const anchor = watermarkLayer();
    const second = watermarkLayer(other);
    // Separate the initial anchors so a logo cannot obscure the other mark.
    if (anchor.x === second.x && anchor.y === second.y) {
      second.y = anchor.y >= 0.5 ? 0.2 : 0.8;
    }
  }

  function syncWatermarkControlsUI() {
    const opacity = Number($("wm-opacity")?.value || 0.25);
    const fontSize = Number($("wm-fontsize")?.value || 36);
    const angle = Number($("wm-angle")?.value || 35);
    const imgScale = Number($("wm-img-scale")?.value || 0.35);
    const imgAngle = Number($("wm-img-angle")?.value || 0);
    const tiled = Boolean($("wm-tiled")?.checked);
    const layer = watermarkLayer();
    const px = Math.round(layer.x * 100);
    const py = Math.round(layer.y * 100);

    if ($("wm-opacity-val")) $("wm-opacity-val").textContent = `${Math.round(opacity * 100)}%`;
    if ($("wm-fontsize-val")) $("wm-fontsize-val").textContent = `${Math.round(fontSize)} pt`;
    if ($("wm-angle-val")) $("wm-angle-val").textContent = `${Math.round(angle)}°`;
    if ($("wm-img-scale-val")) $("wm-img-scale-val").textContent = `${Math.round(imgScale * 100)}%`;
    if ($("wm-img-angle-val")) $("wm-img-angle-val").textContent = `${Math.round(imgAngle)}°`;
    if ($("wm-pos-x")) $("wm-pos-x").value = String(px);
    if ($("wm-pos-y")) $("wm-pos-y").value = String(py);
    if ($("wm-pos-x-val")) $("wm-pos-x-val").textContent = `${px}%`;
    if ($("wm-pos-y-val")) $("wm-pos-y-val").textContent = `${py}%`;
    if ($("wm-pos-section")) $("wm-pos-section").classList.toggle("is-disabled", tiled);

    document.querySelectorAll("#wm-pos-grid .wm-pos-btn").forEach((btn) => {
      const [gx, gy] = String(btn.dataset.wmPos || "0.5,0.5").split(",").map(Number);
      const isMatch = Math.abs(gx - layer.x) < 0.025 && Math.abs(gy - layer.y) < 0.025;
      btn.classList.toggle("active", !tiled && isMatch);
    });
  }

  function setWatermarkPos(nx, ny, { syncLive = true } = {}) {
    watermarkLayer().x = Math.max(0.05, Math.min(0.95, Number(nx)));
    watermarkLayer().y = Math.max(0.05, Math.min(0.95, Number(ny)));
    syncWatermarkControlsUI();
    if (syncLive) renderWatermarkLivePreview();
  }

  function clearWatermarkLivePreview() {
    document.querySelectorAll("#reader-pages-stack .wm-live-overlay").forEach((el) => el.remove());
  }

  async function undoBakedWatermarkForLiveEdit() {
    if (!currentWatermarkApplied()) return;
    if (!state.doc.can_undo) {
      state.wmBakedRev = -1;
      return;
    }
    const curHist = (state.doc.history || []).find((h) => h.current);
    if (!curHist || curHist.label !== "套用浮水印") {
      state.wmBakedRev = -1;
      return;
    }
    try {
      const res = await apiPost("/api/doc/undo", { expected_tab_id: state.activeTabId });
      state.wmBakedRev = -1;
      state.wmPreviewActive = true;
      hidePreviewBanner();
      applyDocState(res.document);
    } catch (err) {
      state.wmPreviewActive = false;
      toast(err.message, "error");
    }
  }

  function onWatermarkInputChanged() {
    watermarkLayer().opacity = Number($("wm-opacity").value);
    syncWatermarkControlsUI();
    state.wmPreviewActive = true;
    if (currentWatermarkApplied()) {
      // Leave the existing PDF intact while waiting for the second layer.
      if ($("wm-combine").checked && (!state.wmImageBase64 || !$("wm-text").value.trim())) {
        state.wmPreviewActive = false;
        return;
      }
      state.wmUndoing ??= undoBakedWatermarkForLiveEdit().finally(() => { state.wmUndoing = null; });
    } else {
      renderWatermarkLivePreview();
    }
  }

  let wmReading = null;
  async function useWatermarkImage(file) {
    wmReading = file;
    const encoded = await fileToBase64(file);
    if (wmReading !== file) return;  // The draft was cleared or replaced while reading.
    state.wmImageBase64 = encoded;
    state.wmImageDataUrl = `data:${file.type || "image/png"};base64,${encoded}`;
    $("wm-image-label").textContent = file.name;
    onWatermarkInputChanged();
  }

  // A picture that is dropped on the panel is meant as the watermark, whatever kind was chosen before.
  function dropWatermarkImage(files) {
    if (files.length > 1) return toast("浮水印一次只能使用一張圖片，請只拖曳一張。", "error");
    if (!/^image\/(png|jpeg|webp)$/.test(files[0].type)) return toast("浮水印圖片只支援 PNG、JPG 與 WebP。", "error");
    const image = document.querySelector('input[name="wm-type"][value="image"]');
    if (!image.checked) image.click();
    if (!state.doc.has_document) toolWaiting = "watermark";
    return useWatermarkImage(files[0]);
  }

  // Reset only the controls and live overlay. Leaving a drawer must never
  // undo an applied PDF operation or let a later Cancel undo that operation.
  function resetWatermarkForm() {
    wmReading = null;
    state.wmImageBase64 = "";
    state.wmImageDataUrl = "";
    state.wmLayers = {};
    state.wmBakedTabId = null;
    state.wmBakedRev = -1;
    state.wmPreviewActive = false;
    clearWatermarkLivePreview();
    $("btn-wm-undo").disabled = true;
    $("wm-combine").checked = false;
    $("wm-tiled").checked = false;
    $("input-wm-image").value = "";
    $("wm-image-label").textContent = "尚未選擇圖片";
    for (const id of ["wm-text", "wm-ranges", "wm-fontsize", "wm-angle", "wm-img-scale", "wm-img-angle", "wm-color"]) {
      $(id).value = $(id).defaultValue;
    }
    selectWatermarkLayer("text");
  }

  function renderWatermarkLivePreview() {
    clearWatermarkLivePreview();
    if (state.activeDrawer !== "watermark" || !state.rightOpen || !state.wmPreviewActive) return;
    if (!state.doc.has_document || state.centerView !== "reader") return;
    const stack = $("reader-pages-stack");
    if (!stack) return;

    const types = $("wm-combine").checked ? ["image", "text"] : [state.wmTarget];
    for (const type of types) renderWatermarkLayer(stack, type);
  }

  function renderWatermarkLayer(stack, type) {
    const isImg = type === "image";
    const layer = watermarkLayer(type);
    const opacity = layer.opacity;
    const tiled = Boolean($("wm-tiled")?.checked);
    const wmText = ($("wm-text")?.value || "").trim();
    if (isImg && !state.wmImageDataUrl) return;
    if (!isImg && !wmText) return;

    const fontSize = Number($("wm-fontsize")?.value || 36);
    const color = $("wm-color")?.value || "#00695F";
    const angle = Number(isImg ? ($("wm-img-angle")?.value || 0) : ($("wm-angle")?.value || 35));
    const imgScale = Math.max(0.08, Math.min(0.9, Number($("wm-img-scale")?.value || 0.35)));
    const selectedFontId = $("wm-font-id")?.value || "";
    const fontFamily = Editor.getCssFontFamily(selectedFontId);

    const pageSet = parseWatermarkPageSet($("wm-ranges")?.value || "", state.doc.page_count);

    stack.querySelectorAll(".reader-page-item").forEach((item, idx) => {
      const pageNum = idx + 1;
      if (pageSet && !pageSet.has(pageNum)) return;
      const wrap = item.querySelector(".preview-canvas-wrap");
      const page = state.doc.pages[idx];
      if (!wrap || !page) return;
      const onMove = type !== state.wmTarget ? null : () => {
        syncWatermarkControlsUI();
        stack.querySelectorAll(`.wm-live-overlay[data-layer="${type}"] .wm-live-item`).forEach(node => {
          node.style.left = `${layer.x * 100}%`;
          node.style.top = `${layer.y * 100}%`;
        });
      };
      appendWatermarkLayer(wrap, page, { type, layer, opacity, tiled, wmText, fontSize,
        color, angle, imgScale, fontFamily, imageUrl: state.wmImageDataUrl, onMove });
    });
  }

  // Both readers use the same point-to-pixel mapping, tiling and drag anchors.
  function appendWatermarkLayer(wrap, page, { type, layer, opacity, tiled, wmText,
    fontSize, color, angle, imgScale, fontFamily, imageUrl, onMove }) {
    const isImg = type === "image";
    const wrapW = parseFloat(wrap.style.width) || wrap.clientWidth || 595;
    const scaleRatio = wrapW / Math.max(1, page.width || 595);
    const shortEdgePx = Math.min(page.width || wrapW, page.height || wrapW) * scaleRatio;

    const overlay = document.createElement("div");
    overlay.className = "wm-live-overlay" + (tiled ? " is-tiled" : "");
    overlay.dataset.layer = type;
    if (!onMove) overlay.classList.add("is-inactive");

    const makeItem = (leftPct, topPct) => {
      const el = document.createElement("div");
      el.className = "wm-live-item";
      el.style.left = `${leftPct}%`;
      el.style.top = `${topPct}%`;
      el.style.opacity = String(opacity);
      el.style.transform = `translate(-50%, -50%) rotate(${-angle}deg)`;
      if (isImg) {
        el.style.width = `${Math.round(shortEdgePx * imgScale)}px`;
        const img = document.createElement("img");
        img.src = imageUrl;
        img.alt = "浮水印預覽";
        el.appendChild(img);
      } else {
        el.textContent = wmText;
        el.style.color = color;
        el.style.fontFamily = fontFamily;
        el.style.fontSize = `${fontSize * scaleRatio}px`;
      }
      return el;
    };

    if (tiled) {
      if (isImg) {
        for (const xp of [25, 75]) {
          for (const yp of [25, 75]) overlay.appendChild(makeItem(xp, yp));
        }
      } else {
        const stepX = Math.max(160, fontSize * Math.max(4, wmText.length * 0.95));
        const stepY = Math.max(130, fontSize * 4.2);
        const pw = Math.max(1, page.width || 595);
        const ph = Math.max(1, page.height || 842);
        const cols = Math.max(2, Math.ceil(pw / stepX) + 1);
        const rows = Math.max(2, Math.ceil(ph / stepY) + 1);
        if (rows * cols > 5000) return;
        for (let r = 0; r < rows; r++) {
          for (let c = 0; c < cols; c++) {
            const cx = (c + (r % 2 ? 0.5 : 0)) * stepX;
            const cy = r * stepY + stepY * 0.4;
            overlay.appendChild(makeItem((cx / pw) * 100, (1 - cy / ph) * 100));
          }
        }
      }
    } else {
      const el = makeItem(layer.x * 100, layer.y * 100);
      overlay.appendChild(el);

      if (!onMove) {
        wrap.appendChild(overlay);
        return;
      }
      // Drag only the layer selected in the drawer.
      let dragging = false;
      let offsetX = 0;
      let offsetY = 0;
      const applyPointer = (ev, useOffset) => {
        const rect = overlay.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const nx = (ev.clientX - rect.left - (useOffset ? offsetX : 0)) / rect.width;
        const ny = (ev.clientY - rect.top - (useOffset ? offsetY : 0)) / rect.height;
        layer.x = Math.max(0.05, Math.min(0.95, nx));
        layer.y = Math.max(0.05, Math.min(0.95, ny));
        el.style.left = `${layer.x * 100}%`;
        el.style.top = `${layer.y * 100}%`;
        onMove(layer);
      };

      overlay.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        ev.stopPropagation();
        dragging = true;
        const onItem = ev.target.closest?.(".wm-live-item") === el;
        if (onItem) {
          const itemRect = el.getBoundingClientRect();
          offsetX = ev.clientX - (itemRect.left + itemRect.width / 2);
          offsetY = ev.clientY - (itemRect.top + itemRect.height / 2);
        } else {
          offsetX = 0;
          offsetY = 0;
          applyPointer(ev, false);
        }
        el.classList.add("is-dragging");
        try { overlay.setPointerCapture(ev.pointerId); } catch (_) {}
      });

      overlay.addEventListener("pointermove", (ev) => {
        if (!dragging) return;
        ev.preventDefault();
        applyPointer(ev, true);
      });

      const stopDrag = (ev) => {
        if (!dragging) return;
        dragging = false;
        el.classList.remove("is-dragging");
        try {
          if (overlay.hasPointerCapture?.(ev.pointerId)) overlay.releasePointerCapture(ev.pointerId);
        } catch (_) {}
      };
      overlay.addEventListener("pointerup", stopDrag);
      overlay.addEventListener("pointercancel", stopDrag);
    }

    wrap.appendChild(overlay);
  }

  function resolveCropResizeRanges(scopeId, customId) {
    const scope = $(scopeId)?.value || "all";
    if (scope === "current") {
      const cur = state.doc.pages.find((p) => p.uid === state.currentUid) || state.doc.pages[0];
      return cur ? String(cur.page_number) : "1";
    }
    if (scope === "custom") {
      const raw = ($(customId)?.value || "").trim();
      if (!raw) throw new Error("請輸入自訂頁碼範圍（例如 1-3, 5）。");
      return raw;
    }
    return "";
  }

  function bindEvents() {
    document.addEventListener("dragend", () => {
      pageDrag = null;
      clearDropMarks();
      otherPane()?.endPageDrag();
      document.querySelectorAll(".doc-tab.tab-drop").forEach(el => el.classList.remove("tab-drop"));
    });

    bindPageDrops($("organize-grid"), ".org-card", false);
    bindPageDrops($("thumb-list"), ".thumb-item", true);

    // Top tabs
    bindTabNavigation();
    $("tab-home").addEventListener("click", () => setCenterView("home"));
    $("tab-tools").addEventListener("click", () => setCenterView("tools"));

    // Edge collapsible handles & Right pane resize / compact icon mode
    $("btn-toggle-left").addEventListener("click", () => setLeftOpen(!state.leftOpen));
    $("pending-cancel").addEventListener("click", () => {
      $("pending-save").classList.add("hidden");
      openRightDrawer("redact");
    });
    $("btn-history").addEventListener("click", () => {
      if (state.rightTools === "history" && isRightPaneActive()) closeRightTools();
      else if (state.rightOpen && state.activeDrawer === "history") openRightDrawer(null);
      else openRightDrawer("history");
    });
    $("btn-toggle-right").addEventListener("click", () => {
      if (state.activeDrawer === "settings") openRightDrawer(null);
      setRightOpen(!state.rightOpen);
    });
    const compactBtn = $("btn-right-compact");
    if (compactBtn) {
      compactBtn.addEventListener("click", () => setRightCompact(!state.rightCompact));
    }

    // Add hover tooltips to rail items for compact icon-strip mode
    document.querySelectorAll("#tool-rail-list .rail-item").forEach((item) => {
      const labelEl = item.querySelector("span:not(.rail-ico):not(.rail-badge)");
      if (labelEl && !item.title) {
        item.title = labelEl.textContent.trim();
        item.setAttribute("aria-label", item.title);
      }
    });

    // Drag-to-resize right tool rail & drawer
    const resizer = $("right-resizer");
    if (resizer) {
      let dragging = false;
      resizer.addEventListener("mousedown", (ev) => {
        if (!state.rightOpen) return;
        ev.preventDefault();
        dragging = true;
        resizer.classList.add("dragging");
        $("right-pane").classList.add("resizing");
        document.body.style.cursor = "col-resize";
        document.body.style.userSelect = "none";
      });
      window.addEventListener("mousemove", (ev) => {
        if (!dragging) return;
        const rawW = window.innerWidth - ev.clientX;
        if (state.activeDrawer && state.activeDrawer !== "batch") {
          state.rightRailWidth = Math.max(230, Math.min(480, Math.round(rawW)));
        } else if (state.activeDrawer) {
          state.rightDrawerWidth = Math.max(260, Math.min(560, Math.round(rawW)));
        } else {
          state.rightCompact = rawW < 110;
          if (!state.rightCompact) state.rightRailWidth = Math.max(230, Math.min(480, Math.round(rawW)));
        }
        applyRightPaneWidth();
      });
      window.addEventListener("mouseup", () => {
        if (!dragging) return;
        dragging = false;
        resizer.classList.remove("dragging");
        $("right-pane").classList.remove("resizing");
        document.body.style.cursor = "";
        document.body.style.userSelect = "";
        workspace.savePrefs({ railWidth: state.rightRailWidth, drawerWidth: state.rightDrawerWidth,
          compact: state.rightCompact });
        if (state.centerView === "reader") {
          renderMainPreview(false, { scrollToCurrent: true });
        }
      });
    }

    pagePanel.querySelectorAll("[data-left-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchLeftTab(btn.dataset.leftTab));
    });

    // Long explanations stay available behind an info button instead of filling the panel.
    document.querySelectorAll("#right-drawer-view .drawer-help").forEach((help) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "help-toggle";
      button.textContent = "ⓘ";
      button.title = "說明";
      button.setAttribute("aria-label", "顯示說明");
      button.setAttribute("aria-expanded", "false");
      button.addEventListener("click", (ev) => {
        ev.preventDefault();
        button.setAttribute("aria-expanded", String(help.classList.toggle("open")));
      });
      const heading = help.closest(".form-field")?.querySelector("label") ||
        help.closest(".sub-card")?.querySelector("h4") || help.previousElementSibling ||
        help.parentElement.querySelector(".history-group-head > span");
      heading.append(button);
    });
    $("cmp-preset").addEventListener("change", (ev) => {
      if (ev.target.value === "custom") $("cmp-more").open = true;
    });

    // Right rail search & drawer triggers
    $("tool-search-input").addEventListener("input", filterToolRail);

    document.querySelectorAll("[data-open-drawer]").forEach((btn) => {
      btn.addEventListener("click", () => openRightDrawer(btn.dataset.openDrawer));
    });
    document.querySelectorAll("[data-action='organize']").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (documentHidden()) return openRightDrawer("organize");
        if (!state.doc.has_document && !hasRightDocument()) {
          toast("請先開啟或合併一份 PDF 文件再整理頁面。");
          return;
        }
        setCenterView("organize");
      });
    });
    $("btn-drawer-back").addEventListener("click", () => {
      if (state.activeDrawer === "scan" && scanFix?.unapplied()) toast("掃描檔修正會保留在畫面上，儲存時一併套用。要取消請回到這個工具取消勾選。");
      if (state.activeDrawer === "settings") toggleSettings();
      else openRightDrawer(null);
    });
    $("btn-open-settings").addEventListener("click", toggleSettings);

    const updates = $("update-dialog"), email = $("about-email");
    document.querySelectorAll(".version-tag").forEach((tag) => { tag.textContent = "v" + BOOT.version; });
    const check = $("check-update"), get = $("get-update"), cancel = $("cancel-update");
    const status = $("update-status"), title = $("update-title"), notes = $("update-notes");
    const progress = $("update-progress");
    let offer, ready = false, busy = false;
    if (BOOT.storeApp) {
      document.querySelectorAll(".not-in-store").forEach((part) => { part.hidden = true; });
      check.hidden = true;
      title.textContent = "自動更新";
      status.textContent = "這個版本從 Microsoft Store 安裝，有新版時會由 Microsoft Store 自動更新。";
    } else if (BOOT.updatesDisabled) {
      check.disabled = true;
      status.textContent = "此電腦已停用線上更新。";
    }
    check.onclick = async () => {
      check.disabled = busy = true;
      get.hidden = notes.hidden = true;
      notes.open = ready = false;
      title.textContent = "檢查新版";
      status.textContent = "正在查詢 GitHub 正式版…";
      try {
        offer = await apiPost("/api/update/check");
        if (!offer.available) {
          status.textContent = "目前已是最新版本。";
          return;
        }
        title.textContent = "新版 v" + offer.version;
        notes.querySelector("div").textContent = offer.notes;
        notes.hidden = !offer.notes;
        if (offer.mode === "preview") {
          status.textContent = "請從 Windows 桌面版執行更新。";
          return;
        }
        const kind = offer.mode === "portable" ? "免安裝版 ZIP" : "安裝版";
        status.textContent = kind + " · " + formatBytes(offer.size) + "。下載並驗證後，由你決定何時重新啟動。";
        get.textContent = "下載更新";
        get.hidden = false;
      } catch (err) { status.textContent = err.message; }
      finally { check.disabled = busy = false; }
    };
    cancel.onclick = async () => {
      cancel.disabled = true;
      status.textContent = "正在取消下載…";
      try { await apiPost("/api/update/cancel"); }
      catch (err) { status.textContent = err.message; }
    };
    get.onclick = async () => {
      if (ready) {
        updates.close();
        await workspace.requestExit(false, offer.id);
        return;
      }
      get.hidden = check.disabled = busy = true;
      cancel.hidden = cancel.disabled = progress.hidden = false;
      progress.max = offer.size;
      progress.value = 0;
      status.textContent = "正在下載更新…";
      const timer = setInterval(async () => {
        try {
          const {received} = await apiPost("/api/update/progress");
          if (progress.hidden || cancel.disabled) return;
          progress.value = received;
          status.textContent = "已下載 " + formatBytes(received) + " / " + formatBytes(offer.size);
        } catch { /* The download request reports errors. */ }
      }, 500);
      try {
        await apiPost("/api/update/download", {id: offer.id});
        ready = true;
        status.textContent = "SHA-256 驗證通過。更新會關閉所有分頁，未儲存的文件會先提示儲存。";
        get.textContent = "重新啟動並更新";
      } catch (err) { status.textContent = err.message; }
      finally {
        clearInterval(timer);
        get.hidden = check.disabled = busy = false;
        cancel.hidden = progress.hidden = true;
      }
    };
    $("compose-email").href = "mailto:" + email.textContent + "?subject=" +
      encodeURIComponent("FoldPDF v" + BOOT.version + " 使用回饋");
    const helpDialogs = [...document.querySelectorAll(".help-dialog")];
    const openHelp = (id) => {
      helpDialogs.forEach((dialog) => dialog.close());
      $(id).showModal();
      $(id).scrollTop = 0;
    };
    for (const dialog of helpDialogs) {
      dialog.querySelector(".help-close").addEventListener("click", () => dialog.close());
      dialog.addEventListener("keydown", (ev) => {
        ev.stopPropagation();
        if (ev.key === "F1") ev.preventDefault();
      });
    }
    $("btn-shortcuts-manual").addEventListener("click", () => openManualViewer());
    bindHelpMenu([
      ["manual", "使用手冊", "F1", () => openManualViewer()],
      ["manual-pdf", "使用手冊 PDF", "", () => openManualPdfTab()],
      ["shortcuts", "快捷鍵與常用操作…", "Shift+F1", () => openHelp("shortcuts-dialog")],
      null,
      // Choosing this is the manual check. What was found or downloaded before stays.
      ["update", BOOT.storeApp ? "版本更新…" : "檢查更新…", "", () => { openHelp("update-dialog"); if (!offer?.available && !busy && !check.disabled) check.click(); }],
      null,
      ["about", "關於 FoldPDF…", "", () => openHelp("about-dialog")],
      ["contact", "聯絡方式…", "", () => { $("copy-feedback").textContent = ""; openHelp("contact-dialog"); }],
    ]);
    const manualDlg = $("manual-dialog");
    const manualFrame = $("manual-dialog-frame");
    const openManualViewer = () => {
      if (!manualDlg || !manualFrame) {
        window.open("/manual.html", "_blank", "noopener");
        return;
      }
      helpDialogs.forEach((dialog) => dialog.close());
      if (!manualFrame.getAttribute("src")) manualFrame.src = "/manual.html";
      if (!manualDlg.open) manualDlg.showModal();
    };
    const openManualPdfTab = async () => {
      try {
        if (manualDlg?.open) manualDlg.close();
        const res = await apiPost("/api/help/open_manual_pdf", {});
        if (res.document) {
          applyDocState(res.document, { switchToReader: true });
          toast("已開啟《FoldPDF 使用手冊.pdf》，可點左側「書籤」快速跳轉章節。", "success");
        }
      } catch (err) {
        toast(err.message || "找不到離線 PDF 手冊，請先使用網頁版使用手冊。", "error");
      }
    };
    $("btn-manual-open-pdf")?.addEventListener("click", openManualPdfTab);
    $("btn-manual-open-tab")?.addEventListener("click", () => window.open("/manual.html", "_blank", "noopener"));
    $("btn-manual-close")?.addEventListener("click", () => manualDlg?.close());
    $("copy-email").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(email.textContent);
        $("copy-feedback").textContent = "已複製信箱";
      } catch {
        window.getSelection().selectAllChildren(email);
        $("copy-feedback").textContent = "已選取信箱，請按 Ctrl+C 複製。";
      }
    });

    // Theme & Reduced Motion
    window.addEventListener("foldpdf-theme-changed", syncThemeControls);
    $("btn-theme-toggle").addEventListener("click", () => {
      if (!Anim) return;
      const cur = Anim.resolveTheme(Anim.getStoredThemeMode());
      chooseTheme(cur === "dark" ? "light" : "dark");
    });
    $("select-theme-mode").addEventListener("change", (ev) => {
      if (!Anim) return;
      chooseTheme(ev.target.value);
    });
    $("chk-reduced-motion").addEventListener("change", (ev) => {
      if (!Anim) return;
      state.advanced.motion = ev.target.checked;
      Anim.applyReducedMotion(ev.target.checked);
      workspace.savePrefs({ motion: ev.target.checked });
      toast(ev.target.checked ? "已啟用減少動態效果。" : "已恢復標準動態效果。");
    });
    $("btn-replay-splash").addEventListener("click", () => {
      if (Anim) Anim.replaySplashPreview();
    });
    $("btn-open-advanced")?.addEventListener("click", openAdvancedDialog);
    $("adv-cancel")?.addEventListener("click", () => $("advanced-dialog").close());
    $("adv-save")?.addEventListener("click", saveAdvancedFromDialog);
    $("adv-reset")?.addEventListener("click", () => {
      syncAdvancedForm(ADVANCED_DEFAULTS);
      toast("已還原為預設選項，按「確定」後套用。");
    });
    $("adv-release-mem")?.addEventListener("click", releaseMemoryNow);
    document.querySelectorAll(".adv-nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".adv-nav-item").forEach((b) => b.classList.toggle("active", b === btn));
        const target = $(btn.dataset.advTarget);
        if (target) target.scrollIntoView({ behavior: state.advanced.motion ? "auto" : "smooth", block: "start" });
      });
    });

    // Open / Save / Print (routes to whichever split pane is currently focused!)
    $("btn-top-open").addEventListener("click", () => {
      if (isRightPaneActive()) {
        openFileInSplitPane();
        return;
      }
      openNativeOrBrowserFile();
    });
    $("btn-home-open").addEventListener("click", openNativeOrBrowserFile);
    // Choosing a document also shows it, so that the tool is used on something the reader can see.
    $("drawer-target-select").addEventListener("change", async (ev) => {
      const tab = ev.target.value, name = state.activeDrawer;
      if (!tab) return;
      await switchDocTab(tab);
      if (name in START_TOOLS && !documentHidden()) startTool(name);
    });
    document.querySelectorAll("[data-start-tool]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        // A document in a split view comes back together with its partner.
        if (documentHidden()) await switchDocTab(state.activeTabId);
        startTool(btn.dataset.startTool);
      });
    });
    $("btn-drawer-target").addEventListener("click", () => {
      const tab = $("drawer-target-select").value;
      if (tab) return switchDocTab(tab);
      toolWaiting = state.activeDrawer;
      openNativeOrBrowserFile();
    });
    $("btn-home-empty-open")?.addEventListener("click", openNativeOrBrowserFile);
    $("btn-drawer-create-open").addEventListener("click", openNativeOrBrowserFile);
    $("btn-home-split")?.addEventListener("click", openBlankSplit);
    $("btn-split-left-open")?.addEventListener("click", () => {
      setSplitFocus("left");
      openFileInLeftPane();
    });
    $("btn-home-new-blank")?.addEventListener("click", () => $("btn-new-tab")?.click());
    $("input-open-pdf").addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      if (f) openUploadedFile(f);
    });

    $("btn-top-save").addEventListener("click", () => {
      if (forwardIfRightFocused("save")) return;
      saveCurrentDocument();
    });
    $("btn-primary-cta").addEventListener("click", () => {
      if (isRightPaneActive() && state.splitChildState?.hasDoc) {
        getSplitChild()?.exec?.("save");
        return;
      }
      if (state.doc.has_document) saveCurrentDocument();
      else openRightDrawer("merge");
    });

    $("btn-top-print").addEventListener("click", () => {
      if (forwardIfRightFocused("print")) return;
      printCurrentDocument();
    });
    $("banner-btn-close").addEventListener("click", hidePreviewBanner);
    placePreviewBanner();

    // These buttons keep their own handlers; when the right pane is in use its window handles the click.
    for (const id of ["btn-two-page", "btn-cover-page", "btn-doc-star", "btn-ann-insert-img", "quick-sign"]) {
      $(id).addEventListener("click", (ev) => {
        if (!isRightPaneActive() || !hasRightDocument()) return;
        // Images and signatures are shared by both panes, so only borrow the right window when the left is empty.
        if ($(id).dataset.placement && state.doc.has_document) return;
        ev.stopImmediatePropagation();
        getSplitChild()?.press?.(id);
      }, true);
    }

    // Capture-phase forwarding for Find so shared #btn-find opens Right's find bar when Right is focused
    for (const tool of ["find", "speech"]) $("btn-" + tool)?.addEventListener("click", (ev) => {
      if (forwardIfRightFocused(tool)) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
      }
    }, true);

    // Undo / Redo
    let stepping = false;
    stepDocument = async (forward) => {
      if (stepping || Editor?.nextStep(forward) !== "document") return false;
      stepping = true;
      try {
        const res = await apiPost(forward ? "/api/doc/redo" : "/api/doc/undo", { linked_tabs: tabsWithoutEdits(forward) });
        hidePreviewBanner();
        const crBox = $("cr-result-box");
        if (crBox) crBox.classList.add("hidden");
        applyDocState(res.document);
        if (forward) showLinkedStep(res, "已重做變更。", "重做");
        else showLinkedStep(res, "已復原上一步變更。", "復原");
        return true;
      } catch (err) {
        toast(err.message, "error");
        return false;
      } finally {
        stepping = false;
      }
    };
    // A step of the pages takes a moment. What is pressed meanwhile follows in its order, for the same document.
    // Only a few wait, so that a key held down stops soon after it is let go.
    const waitingSteps = [];
    const takeStep = async (forward) => {
      if (stepping && !waitingSteps.running) return;  // Several steps chosen from the list are under way.
      if (waitingSteps.running) {
        if (waitingSteps.length < 4) waitingSteps.push([forward, state.activeTabId]);
        return;
      }
      waitingSteps.running = true;
      try {
        for (let next = [forward, state.activeTabId]; next; next = waitingSteps.shift()) {
          if (rotating) await turnsSettled();  // The turn is the last step, also when its answer is still to come.
          const taken = next[1] === state.activeTabId && Editor?.takeStep(next[0]);
          if (taken?.then) await taken;
        }
      } finally {
        waitingSteps.running = false;
      }
    };
    const doUndo = () => takeStep(false);
    const doRedo = () => takeStep(true);
    $("btn-undo").addEventListener("click", () => {
      if (forwardIfRightFocused("undo")) return;
      doUndo();
    });
    $("banner-btn-undo").addEventListener("click", doUndo);
    $("btn-cr-undo")?.addEventListener("click", doUndo);
    $("btn-redo").addEventListener("click", () => {
      if (forwardIfRightFocused("redo")) return;
      doRedo();
    });

    // Page navigation & jump (smooth continuous scrolling)
    const navigate = page => {
      if (state.centerView !== "organize") return scrollToPageUid(page.uid);
      selectCard(page.uid);
      focusCard(page.uid);
    };
    const stepPage = (delta) => {
      if (state.centerView === "compare" && compareState.result?.pages?.length) {
        scrollToComparePage(compareState.pageIndex + delta, { smooth: true });
        return;
      }
      const idx = state.doc.pages.findIndex((p) => p.uid === state.currentUid);
      if (idx < 0) return;
      let next;
      if (state.centerView === "reader" && state.twoPageMode && state.doc.pages.length >= 2) {
        if (state.twoPageCover) {
          if (delta > 0) next = idx === 0 ? 1 : (idx % 2 === 1 ? idx + 2 : idx + 1);
          else next = idx <= 2 ? 0 : (idx % 2 === 1 ? idx - 2 : idx - 3);
        } else {
          if (delta > 0) next = idx % 2 === 0 ? idx + 2 : idx + 1;
          else next = idx % 2 === 0 ? idx - 2 : idx - 3;
        }
        next = Math.max(0, Math.min(state.doc.pages.length - 1, next));
        if (next === idx) return;
      } else {
        next = idx + delta;
      }
      if (next >= 0 && next < state.doc.pages.length) {
        navigate(state.doc.pages[next]);
      }
    };
    $("btn-prev-page").addEventListener("click", () => {
      if (forwardIfRightFocused("prev")) return;
      stepPage(-1);
    });
    $("btn-next-page").addEventListener("click", () => {
      if (forwardIfRightFocused("next")) return;
      stepPage(1);
    });
    $("input-page-jump").addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter") return;
      if (forwardIfRightFocused("jump", ev.target.value)) {
        ev.preventDefault();
        ev.target.blur();
        return;
      }
      const num = Number(ev.target.value);
      if (state.centerView === "compare" && compareState.result?.pages?.length) {
        if (Number.isInteger(num) && num >= 1 && num <= compareState.result.pages.length) {
          scrollToComparePage(num - 1, { smooth: false });
        } else {
          ev.target.value = String(compareState.pageIndex + 1);
        }
        return;
      }
      if (Number.isInteger(num) && num >= 1 && num <= state.doc.page_count) {
        navigate(state.doc.pages[num - 1]);
      } else {
        setActivePageIndicator(state.currentUid, { scrollThumb: false });
      }
    });

    // Continuous scroll passive page tracking + Ctrl+Wheel zoom
    const readerScrollEl = $("reader-scroll");
    if (readerScrollEl) {
      readerScrollEl.addEventListener("scroll", () => {
        if (!state.splitSyncing) {
          const maxTop = Math.max(1, readerScrollEl.scrollHeight - readerScrollEl.clientHeight);
          const ratio = Math.max(0, Math.min(1, readerScrollEl.scrollTop / maxTop));
          if (IS_SPLIT_PANE) {
            window.parent?.__foldpdfSplitHost?.onChildScroll?.(ratio);
          } else if (state.splitOpen && state.splitSyncScroll) {
            getSplitChild()?.setScrollRatio?.(ratio);
          }
        }
        if (state.scrollSyncRaf) return;
        state.scrollSyncRaf = requestAnimationFrame(() => {
          state.scrollSyncRaf = null;
          syncActivePageFromScroll();
          const current = state.doc.pages.find(p => p.uid === state.currentUid);
          if (current) rememberPage(current);
        });
      }, { passive: true });

      readerScrollEl.addEventListener("wheel", (ev) => {
        if (!ev.ctrlKey || !state.doc.has_document) return;
        ev.preventDefault();
        setZoom(ev.deltaY < 0 ? "in" : "out");
      }, { passive: false });
    }

    // Zoom controls & Two-page reading mode
    const applyZoom = (value) => { if (!forwardIfRightFocused("zoom", value)) setZoom(value); };
    // The number follows the handle at once; the pages are drawn when it pauses.
    let dragged = null;
    const drawZoom = () => {
      clearTimeout(zoomTimer);
      zoomTimer = 0;
      if (dragged) applyZoom(dragged);
      dragged = null;
    };
    $("zoom-slider").addEventListener("input", (ev) => {
      dragged = ev.target.value;
      showZoomValue(dragged);
      clearTimeout(zoomTimer);
      zoomTimer = setTimeout(drawZoom, 120);
    });
    // Hand the keyboard back, so the arrow and page keys turn pages again.
    $("zoom-slider").addEventListener("pointerup", (ev) => { drawZoom(); ev.target.blur(); });
    $("zoom-select").addEventListener("change", (ev) => { applyZoom(ev.target.value); ev.target.blur(); });
    $("btn-zoom-out").addEventListener("click", () => applyZoom("out"));
    $("btn-zoom-in").addEventListener("click", () => applyZoom("in"));
    $("btn-fit-page").addEventListener("click", () => {
      if (forwardIfRightFocused("fit_page")) return;
      if (comparing()) return setZoom("fit-page");
      state.zoomMode = "fit-page";
      renderMainPreview(false, { scrollToCurrent: true });
    });
    $("btn-fit-width").addEventListener("click", () => {
      if (forwardIfRightFocused("fit_width")) return;
      if (comparing()) return setZoom("fit-width");
      state.zoomMode = "fit-width";
      renderMainPreview(false, { scrollToCurrent: true });
    });
    $("btn-two-page")?.addEventListener("click", () => {
      state.twoPageMode = !state.twoPageMode;
      state.twoPageCover = false;
      const tab = splitPinnedTabId || state.activeTabId;
      if (state.twoPageMode) spreads().set(tab, { cover: false });
      else spreads().delete(tab);
      syncTwoPageUI();
      if (state.doc.has_document) {
        renderMainPreview(false, { scrollToCurrent: true });
        pageFeedback(state.twoPageMode ? "已切換為雙頁閱讀模式" : "已切回單頁閱讀模式");
      }
    });
    $("btn-cover-page")?.addEventListener("click", () => {
      state.twoPageCover = !state.twoPageCover;
      spreads().set(splitPinnedTabId || state.activeTabId, { cover: state.twoPageCover });
      syncTwoPageUI();
      if (state.doc.has_document) {
        pageFeedback(state.twoPageCover ? "已開啟封面單獨顯示（第 1 頁獨立置中）" : "已關閉封面單獨顯示");
      }
    });

    // Chrome-Style Split View button & popover menu
    $("btn-split-view")?.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      await tabsSettled();
      if (state.splitOpen) toggleSplitViewMenu();
      else openSplitView();
    });
    document.addEventListener("click", (ev) => {
      const menu = $("split-view-menu");
      if (!menu || menu.classList.contains("hidden")) return;
      if (!ev.target?.closest?.(".split-menu-anchor")) closeSplitViewMenu();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") closeSplitViewMenu();
    });
    $("split-tab-select")?.addEventListener("change", (ev) => {
      const nextTid = ev.target.value;
      closeSplitViewMenu();
      if (!nextTid || nextTid === state.splitTabId) return;
      pullSplitDraftToParent();
      loadSplitTabInFrame(nextTid);
      syncSplitSelector();
      renderDocTabs();
      setSplitFocus("right");
    });
    $("btn-split-open")?.addEventListener("click", () => openFileInSplitPane());
    $("btn-split-empty-open")?.addEventListener("click", () => {
      setSplitFocus("right");
      openFileInSplitPane();
    });
    $("input-split-open")?.addEventListener("change", (ev) => {
      const f = ev.target.files?.[0];
      if (f) (splitPickSide === "left" ? openFileInLeftPane : openFileInSplitPane)(f);
    });
    $("btn-split-swap")?.addEventListener("click", () => swapSplitPanes());
    $("chk-split-sync-scroll")?.addEventListener("change", (ev) => {
      state.splitSyncScroll = Boolean(ev.target.checked);
    });
    $("btn-split-close")?.addEventListener("click", () => {
      closeSplitViewMenu();
      dissolvePair(state.splitPair);
    });
    $("btn-split-new")?.addEventListener("click", () => {
      closeSplitViewMenu();
      startSplit();
    });

    // Per-pane page controls act on their own side, whichever pane is focused.
    if (!IS_SPLIT_PANE) {
      // Hand the keyboard to the right document so a following Ctrl+S/Ctrl+Z reaches it.
      const runRight = (cmd, val) => {
        getSplitChild()?.exec?.(cmd, val);
        $("split-pane-frame").contentWindow?.focus();
      };
      $("btn-split-left-prev").addEventListener("click", () => stepPage(-1));
      $("btn-split-left-next").addEventListener("click", () => stepPage(1));
      $("btn-split-right-prev").addEventListener("click", () => runRight("prev"));
      $("btn-split-right-next").addEventListener("click", () => runRight("next"));
      for (const side of ["left", "right"]) {
        const input = $(`input-split-${side}-page`);
        input.addEventListener("focus", () => { setSplitFocus(side); input.select(); });
        input.addEventListener("blur", syncSplitPagers);
        input.addEventListener("keydown", (ev) => {
          if (ev.key !== "Enter") return;
          ev.preventDefault();
          const num = Number(input.value);
          const total = side === "left" ? state.doc.page_count : state.splitChildState?.total || 0;
          input.blur();
          if (!Number.isInteger(num) || num < 1 || num > total) return;
          if (side === "left") navigate(state.doc.pages[num - 1]);
          else runRight("jump", num);
        });
        $(`btn-split-${side}-close`).addEventListener("click", () => {
          requestCloseDocTab(side === "left" ? state.activeTabId : state.splitTabId, { keepSplit: true });
        });
      }
    }

    // Focus-follows-click on Left & Right split panes
    if (!IS_SPLIT_PANE) {
      $("reader-main-col")?.addEventListener("pointerdown", () => {
        if (state.splitOpen && state.splitFocusedSide !== "left") setSplitFocus("left");
      }, true);
      $("stage-organize").addEventListener("pointerdown", () => {
        if (state.splitOpen && state.splitFocusedSide !== "left") setSplitFocus("left");
      }, true);
      $("split-pane-host")?.addEventListener("pointerdown", () => {
        if (state.splitOpen && state.splitFocusedSide !== "right") setSplitFocus("right");
      }, true);
    }

    new ResizeObserver(syncPaneTools).observe($("reader-main-col"));

    // Draggable vertical divider between left and right live PDF editors
    const splitDivider = $("split-divider");
    if (splitDivider && !IS_SPLIT_PANE) {
      const evenSides = () => {
        closeSplitViewMenu();
        applySplitRatio(50);
        if (state.zoomMode !== "custom") renderMainPreview(false, { scrollToCurrent: true });
      };
      splitDivider.addEventListener("dblclick", evenSides);
      $("btn-split-even").addEventListener("pointerdown", (ev) => ev.stopPropagation());
      $("btn-split-even").addEventListener("click", evenSides);
      $("btn-split-even-menu").addEventListener("click", evenSides);
      splitDivider.addEventListener("pointerdown", (ev) => {
        if (!state.splitOpen) return;
        ev.preventDefault();
        const body = $("reader-split-body");
        if (!body) return;
        splitDivider.classList.add("dragging");
        body.classList.add("resizing");
        const rect = body.getBoundingClientRect();
        const width = rect.width - (state.rightTools ? state.rightRailWidth + 21 : 0);
        const onMove = (moveEv) => {
          const pct = ((moveEv.clientX - rect.left) / Math.max(1, width)) * 100;
          applySplitRatio(pct, false);
        };
        const onUp = () => {
          splitDivider.classList.remove("dragging");
          body.classList.remove("resizing");
          window.removeEventListener("pointermove", onMove);
          window.removeEventListener("pointerup", onUp);
          applySplitRatio(state.splitRatio, true);
          if (state.zoomMode !== "custom") renderMainPreview(false, { scrollToCurrent: true });
        };
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp);
      });
    }

    // Horizontal divider between the two documents while organizing a split
    const orgDivider = $("split-org-divider");
    if (!IS_SPLIT_PANE) {
      const setRatio = (pct, persist) => {
        state.organizeRatio = Math.max(20, Math.min(80, Math.round(Number(pct) || 50)));
        document.querySelector(".center-stage").style.setProperty("--organize-top", state.organizeRatio);
        orgDivider.setAttribute("aria-valuenow", String(state.organizeRatio));
        $("btn-org-even").hidden = state.organizeRatio === 50;
        syncLowerTools();
        if (persist) try { localStorage.setItem("foldpdf.organizeRatio", String(state.organizeRatio)); } catch {}
      };
      setRatio(state.organizeRatio, false);
      orgDivider.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        const top = $("stage-organize").getBoundingClientRect().top;
        const bottom = $("stage-reader").getBoundingClientRect().bottom;
        orgDivider.setPointerCapture(ev.pointerId);
        orgDivider.classList.add("dragging");
        // The line stays under the pointer at the point where it was taken.
        const line = orgDivider.getBoundingClientRect();
        const grip = ev.clientY - line.top;
        const onMove = (move) => setRatio((move.clientY - grip - top) / Math.max(1, bottom - top - line.height) * 100, false);
        const onEnd = () => {
          orgDivider.classList.remove("dragging");
          orgDivider.removeEventListener("pointermove", onMove);
          orgDivider.removeEventListener("lostpointercapture", onEnd);
          setRatio(state.organizeRatio, true);
        };
        orgDivider.addEventListener("pointermove", onMove);
        orgDivider.addEventListener("lostpointercapture", onEnd);
      });
      orgDivider.addEventListener("dblclick", () => setRatio(50, true));
      setMovesPages(movesPages, false);
      for (const type of ["pointerdown", "dblclick", "keydown"]) $("page-drag-mode").addEventListener(type, (ev) => ev.stopPropagation());
      $("btn-drag-copy").addEventListener("click", () => setMovesPages(false));
      $("btn-drag-move").addEventListener("click", () => setMovesPages(true));
      $("btn-org-even").addEventListener("pointerdown", (ev) => ev.stopPropagation());
      $("btn-org-even").addEventListener("click", () => setRatio(50, true));
      orgDivider.addEventListener("keydown", (ev) => {
        const step = { ArrowUp: -5, ArrowDown: 5 }[ev.key];
        if (!step) return;
        ev.preventDefault();
        setRatio(state.organizeRatio + step, true);
      });
    }

    let paneSize = "";
    window.addEventListener("resize", () => {
      closePageContextMenu();
      if (IS_SPLIT_PANE) {
        // Hiding the pane reports a zero size, and showing it again the old one. Neither changes the page.
        const size = `${innerWidth}x${innerHeight}`;
        if (innerWidth < 120 || size === paneSize) return;
        paneSize = size;
      }
      if (state.centerView === "reader" && state.zoomMode !== "custom") {
        renderMainPreview(false, { scrollToCurrent: true });
      }
    });

    // Quick page edits & Organize Grid
    $("btn-rotate-left").addEventListener("click", () => {
      if (forwardIfRightFocused("rotate_left")) return;
      runRotate(270);
    });
    $("btn-rotate-right").addEventListener("click", () => {
      if (forwardIfRightFocused("rotate_right")) return;
      runRotate(90);
    });
    $("btn-insert-blank").addEventListener("click", () => {
      if (forwardIfRightFocused("insert_blank")) return;
      runInsertBlank();
    });
    $("btn-insert-file").addEventListener("click", () => {
      if (forwardIfRightFocused("insert_file")) return;
      runInsertFileAt();
    });
    $("btn-toggle-organize").addEventListener("click", () => {
      setCenterView(state.centerView === "organize" ? "reader" : "organize");
    });

    $("org-zoom-slider")?.addEventListener("input", (ev) => applyOrganizeZoom(ev.target.value));
    $("org-zoom-out")?.addEventListener("click", () => applyOrganizeZoom(state.orgZoom - 10));
    $("org-zoom-in")?.addEventListener("click", () => applyOrganizeZoom(state.orgZoom + 10));
    $("org-zoom-val")?.addEventListener("click", () => applyOrganizeZoom(100));
    $("organize-grid")?.addEventListener("wheel", (ev) => {
      if (!ev.ctrlKey) return;
      ev.preventDefault();
      applyOrganizeZoom(state.orgZoom + (ev.deltaY < 0 ? 10 : -10));
    }, { passive: false });

    $("org-select-all").addEventListener("click", () => {
      state.doc.pages.forEach((p) => state.selectedUids.add(p.uid));
      syncGridSelection();
    });
    $("org-clear-select").addEventListener("click", () => {
      state.selectedUids.clear();
      syncGridSelection();
    });
    $("org-rot-l").addEventListener("click", () => runRotate(270));
    $("org-rot-r").addEventListener("click", () => runRotate(90));
    $("org-insert-blank").addEventListener("click", () => chooseInsertion(false));
    $("org-insert-file").addEventListener("click", () => chooseInsertion(true));
    $("insert-page").addEventListener("input", updateInsertionHint);
    $("insert-side").addEventListener("change", updateInsertionHint);
    $("insert-cancel").onclick = () => $("insert-dialog").close();
    $("insert-form").onsubmit = ev => {
      ev.preventDefault();
      const { file, tab, doc } = insertTarget;
      $("insert-dialog").close();
      if (tab !== state.activeTabId || doc !== state.doc) return toast("文件已變更，請重選插入位置。", "error");
      if (file) runInsertFileAt(insertionIndex());
      else runInsertBlank(insertionIndex());
    };
    $("insert-dialog").onclose = () => { insertTarget = null; };
    $("org-delete").addEventListener("click", () => runDeleteSelected());
    $("org-done").addEventListener("click", () => setCenterView("reader"));
    $("org-extract").addEventListener("click", () => runExtractPagesPreview(getTargetUids()));

    $("input-insert-file").addEventListener("cancel", () => {
      state.pendingInsertIndex = state.insertDoc = null;
    });
    $("input-insert-file").addEventListener("change", async (ev) => {
      const f = ev.target.files[0];
      if (!f) return;
      const curIdx = state.doc.pages.findIndex((p) => p.uid === state.currentUid);
      if (state.insertDoc !== state.doc) return toast("文件已變更，請重新選擇插入位置。", "error");
      const tab = state.activeTabId;
      const atIdx = state.pendingInsertIndex !== null
        ? state.pendingInsertIndex
        : (curIdx >= 0 ? curIdx + 1 : state.doc.pages.length);
      state.pendingInsertIndex = null;
      state.insertDoc = null;
      setLoading(true, `正在插入 ${f.name}…`);
      try {
        const b64 = await fileToBase64(f);
        const res = await apiPost("/api/doc/insert", { expected_tab_id: tab, filename: f.name, data_base64: b64, at_index: atIdx });
        showInsertion(res.document, atIdx);
        showPreviewBanner(`已插入 ${f.name}（可繼續編輯、復原、列印或儲存）。`, "merge", `已插入 ${f.name}`);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Window-wide external file drag & drop (prevents WebView2/Chrome from hijacking
    // files dropped onto the Bookmarks/Thumbnails sidebar, toolbar, or edges).
    const stage = $("center-stage");
    const isExternalFileDrag = (ev) => {
      const types = ev.dataTransfer?.types;
      return Boolean(types && Array.from(types).includes("Files"));
    };
    const isInsideMergeDrop = (target) => Boolean(target?.closest?.("#merge-dropzone, #drawer-merge .merge-list, #merge-prep-modal"));
    const isInsideCompare = (target) => !IS_SPLIT_PANE && Boolean(target?.closest?.("#drawer-compare"));
    const isInsidePanel = (target) => isInsideMergeDrop(target) || isInsideCompare(target);
    // Shows where a file would go before it is let go.
    const markCompareDrop = (ev) => {
      const inside = ev && isInsideCompare(ev.target), own = inside && ev.target.closest(".cmp-side")?.dataset.side;
      const both = inside && ev.dataTransfer.items.length > 1, side = own || (compareSideChosen("old") ? "new" : "old");
      for (const el of document.querySelectorAll(".cmp-side")) el.classList.toggle("is-over", Boolean(inside && (both || el.dataset.side === side)));
      const box = ev && (ontoWatermark(ev, ev.dataTransfer.items)?.box || ev.target?.closest?.(".doc-dropzone"));
      for (const page of [document, $("split-pane-frame")?.contentDocument]) page?.querySelectorAll(".doc-dropzone").forEach((el) => el.classList.toggle("is-over", el === box));
    };
    // Pictures that are let go on a page become part of it. With Shift they are opened as a document of their own.
    const picturesOnly = (list) => list?.length > 0 && [...list].every((one) => (one.kind || "file") === "file" && /^image\/(png|jpe?g|webp|gif|bmp)$/.test(one.type));
    const overPage = (ev) => {
      const pane = !IS_SPLIT_PANE && state.splitOpen && isInsideRightSplit(ev.target), child = pane && getSplitChild();
      if (pane ? !state.splitTabId || !child : state.centerView !== "reader" || !state.doc.has_document || !stage.contains(ev.target)) return null;
      const from = pane ? $("split-pane-frame").getBoundingClientRect() : { left: 0, top: 0 };
      return (files) => (pane ? child : Editor).dropPictures(files, ev.clientX - from.left, ev.clientY - from.top);
    };
    // The panel of the watermark takes a picture as the watermark. In a split the one on the right has its own window.
    const ontoWatermark = (ev, list) => {
      if (!picturesOnly(list)) return null;
      const pane = !IS_SPLIT_PANE && state.splitOpen && isInsideRightSplit(ev.target), child = pane && getSplitChild();
      if (pane && !child) return null;
      const from = pane && $("split-pane-frame").getBoundingClientRect(), page = pane ? $("split-pane-frame").contentDocument : document;
      const body = (pane ? page.elementFromPoint(ev.clientX - from.left, ev.clientY - from.top) : ev.target)?.closest?.(".drawer-body");
      if (!body || !page.getElementById("drawer-watermark").classList.contains("active")) return null;
      return { box: page.getElementById("doc-dropzone"), take: (files) => (pane ? child : { dropWatermarkImage }).dropWatermarkImage(files) };
    };
    const dropHint = (ev) => (ontoWatermark(ev, ev.dataTransfer?.items) ? "放開以當作浮水印圖片" : picturesOnly(ev.dataTransfer?.items) && overPage(ev)
      ? ev.shiftKey ? "放開以開成新分頁" : "放開以插入圖片，按住 Shift 可開成新分頁" : "");
    const isInsideRightSplit = (target) => Boolean(target?.closest?.("#split-pane-host, #split-drop-right, #split-empty-state"));
    for (const shield of [$("split-drop-left"), $("split-drop-right")]) {
      if (IS_SPLIT_PANE) break;
      shield.addEventListener("dragover", (ev) => {
        if (!isExternalFileDrag(ev) || !state.splitOpen) return;
        ev.preventDefault();
        ev.stopPropagation();
        ev.dataTransfer.dropEffect = "copy";
        if (ontoWatermark(ev, ev.dataTransfer.items)) {  // The panel lies below. It takes over from here.
          clearSplitDropState();
          return markCompareDrop(ev);
        }
        shield.classList.add("is-over");
        shield.dataset.plain ||= shield.textContent;
        shield.firstElementChild.textContent = dropHint(ev) || shield.dataset.plain;
      });
      // The drop itself goes on to the body, where pywebview adds the path of the file.
      for (const name of ["dragleave", "drop"]) shield.addEventListener(name, () => shield.classList.remove("is-over"));
    }

    document.body.addEventListener("dragover", (ev) => {
      if (!isExternalFileDrag(ev)) return;
      ev.preventDefault();
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = "copy";
      const inPanel = isInsidePanel(ev.target) || Boolean(ontoWatermark(ev, ev.dataTransfer?.items));
      if (!IS_SPLIT_PANE && state.splitOpen && !inPanel) {
        document.body.classList.add("is-split-dragging");
        stage.classList.remove("drag-active");
      } else {
        stage.classList.toggle("drag-active", !inPanel);
        const hint = dropHint(ev);
        if (hint) stage.dataset.hint = hint;
        else delete stage.dataset.hint;
        if (inPanel) clearSplitDropState();
      }
      markCompareDrop(ev);
    });
    document.body.addEventListener("dragleave", (ev) => {
      if (ev.relatedTarget === null || !document.body.contains(ev.relatedTarget)) {
        stage.classList.remove("drag-active");
        clearSplitDropState();
        markCompareDrop(null);
      }
    });
    const droppedFolder = (ev) => [...ev.dataTransfer.items].some((item) => item.webkitGetAsEntry?.()?.isDirectory);
    // Several files dropped on the home page are opened. Next to a document they go to the merge list.
    const onHome = (ev) => !IS_SPLIT_PANE && state.centerView === "home" && !droppedFolder(ev);
    const onBox = (ev) => (droppedFolder(ev) ? null : ev.target.closest?.(".doc-dropzone"));  // Of a tool that works on one document
    // Stamp the event before pywebview serializes it in the bubble phase.
    // Retain the File only until its native path arrives or we fall back to bytes.
    document.body.addEventListener("drop", (ev) => {
      const hasNative = Boolean(document.body.dataset.nativeDrop || stage.dataset.nativeDrop);
      const count = ev.dataTransfer?.files?.length;
      if (hasNative && (isInsideCompare(ev.target) ? count : (count === 1 || count > 1 && (onHome(ev) || onBox(ev))) && !isInsideMergeDrop(ev.target) && state.centerView !== "batch")) {
        ev.foldpdfDropId = crypto.randomUUID();
      }
    }, true);
    document.body.addEventListener("drop", async (ev) => {
      stage.classList.remove("drag-active");
      const droppedInRight = !IS_SPLIT_PANE && state.splitOpen && isInsideRightSplit(ev.target);
      const droppedInLeft = !IS_SPLIT_PANE && state.splitOpen && Boolean(ev.target?.closest?.("#reader-main-col"));
      const droppedInBlankSplit = (droppedInLeft || droppedInRight) && !state.doc.has_document && !state.splitTabId;
      const mark = !droppedFolder(ev) && ontoWatermark(ev, ev.dataTransfer?.files);
      const inCompare = isInsideCompare(ev.target), compareSide = ev.target.closest?.(".cmp-side")?.dataset.side;
      clearSplitDropState();
      markCompareDrop(null);
      if (!ev.dataTransfer?.files?.length) return;
      ev.preventDefault();
      if (mark) return mark.take([...ev.dataTransfer.files]);
      const box = onBox(ev);
      if (box) droppedOn = { tool: state.activeDrawer, at: Date.now() };
      if (!box && !inCompare && !droppedFolder(ev) && picturesOnly(ev.dataTransfer.files)) {
        const files = [...ev.dataTransfer.files], insert = overPage(ev);
        if (insert && !ev.shiftKey && insert(files)) return;
        if (insert && ev.shiftKey && files.length > 1) return openSeveral(files.map((file) => ({ name: file.name, file })));
        if (insert && ev.shiftKey) return openUploadedFile(files[0], "", 0, null, true);
      }
      if (inCompare) {
        const files = [...ev.dataTransfer.files], id = ev.foldpdfDropId;
        const finish = (paths) => {
          clearTimeout(timeout);
          window.removeEventListener("foldpdf-drop", receive);
          dropIntoCompare(files, compareSide, paths);
        };
        const receive = ({ detail }) => { if (detail.id === id) finish(detail.paths); };
        window.addEventListener("foldpdf-drop", receive);
        const timeout = setTimeout(() => finish(null), id ? 2000 : 0);
        return;
      }
      if (state.centerView === "batch" && !isInsideMergeDrop(ev.target)) {
        batchCenter?.dropFiles(ev.dataTransfer);
        return;
      }
      if (droppedFolder(ev) || isInsideMergeDrop(ev.target)) {
        dropIntoMergeQueue(ev.dataTransfer);
        return;
      }
      if (droppedInBlankSplit && ev.dataTransfer.files.length === 2) {
        const [first, second] = ev.dataTransfer.files;
        await openFileInLeftPane(first);
        await openFileInSplitPane(second);
        return;
      }
      if (ev.dataTransfer.files.length > 1) {
        const files = [...ev.dataTransfer.files], id = ev.foldpdfDropId;
        if (!onHome(ev) && !onBox(ev)) return uploadFilesToMergeQueue(files);
        const finish = (paths) => {
          clearTimeout(timeout);
          window.removeEventListener("foldpdf-drop", receive);
          openSeveral(files.map((file, i) => ({ name: file.name, file, path: paths?.[i] })));
        };
        const receive = ({ detail }) => { if (detail.id === id) finish(detail.paths); };
        window.addEventListener("foldpdf-drop", receive);
        // Without the places of the files, their content is read here.
        const timeout = setTimeout(() => finish(null), id ? 2000 : 0);
      } else if (ev.foldpdfDropId) {
        const file = ev.dataTransfer.files[0], id = ev.foldpdfDropId;
        const finish = path => {
          clearTimeout(timeout);
          window.removeEventListener("foldpdf-drop", receive);
          if (droppedInRight) {
            if (path) openFileInSplitPane(null, path);
            else openFileInSplitPane(file);
          } else if (droppedInLeft) {
            openFileInLeftPane(file, path || "");
          } else {
            if (path) openPathWithPassword(path);
            else openUploadedFile(file);
          }
        };
        const receive = ({ detail }) => {
          if (detail.id === id) finish(detail.path);
        };
        window.addEventListener("foldpdf-drop", receive);
        const timeout = setTimeout(() => finish(null), 2000);
      } else if (droppedInRight) {
        openFileInSplitPane(ev.dataTransfer.files[0]);
      } else if (droppedInLeft) {
        openFileInLeftPane(ev.dataTransfer.files[0]);
      } else {
        openUploadedFile(ev.dataTransfer.files[0]);
      }
    });

    // pywebview turns every drop that reaches the body into text for Python, with the whole page for each element
    // the event names. That froze the window for over a second. Only a file waiting for its path needs to go there.
    document.body.addEventListener("drop", (ev) => {
      if (!ev.foldpdfDropId) return ev.stopImmediatePropagation();
      for (const key in ev) {
        if (ev[key] instanceof Node) Object.defineProperty(ev, key, { value: null, enumerable: true });
      }
    });

    // Merge drawer actions (PREVIEW FIRST!)
    $("btn-merge-add-files").addEventListener("click", async () => {
      if (BOOT.hasNativeDialogs) {
        const res = await apiPost("/api/dialogs/pick_merge_files");
        if (!res.cancelled && res.merge_queue) applyMergeQueue(res.merge_queue);
      } else {
        $("input-merge-files").value = "";
        $("input-merge-files").click();
      }
    });
    $("input-merge-files").addEventListener("change", (ev) => uploadFilesToMergeQueue(ev.target.files));
    bindPagePull();
    if (!IS_SPLIT_PANE) {
      bindThumbnailPull();
      bindRowPull();
    }
    $("btn-merge-add-folder").addEventListener("click", async () => {
      if (BOOT.hasNativeDialogs) {
        const res = await apiPost("/api/dialogs/pick_merge_folder", { recursive: false });
        if (!res.cancelled && res.merge_queue) {
          applyMergeQueue(res.merge_queue);
          toast(`已匯入資料夾檔案，共 ${res.merge_queue.count} 項。`, "success");
        }
      } else {
        toast("請在檔案視窗內框選多個檔案（Ctrl+A）。");
        $("input-merge-files").value = "";
        $("input-merge-files").click();
      }
    });

    const mergeDrop = $("merge-dropzone");
    mergeDrop.addEventListener("dragover", (ev) => { ev.preventDefault(); });
    mergeDrop.addEventListener("drop", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      stage.classList.remove("drag-active");
      if (ev.dataTransfer.files && ev.dataTransfer.files.length) dropIntoMergeQueue(ev.dataTransfer);
    });
    $("btn-merge-sort-name").addEventListener("click", async () => {
      state.mergeSortReverse = !state.mergeSortReverse;
      const res = await apiPost("/api/merge/sort", { by: "name", reverse: state.mergeSortReverse });
      applyMergeQueue(res.merge_queue);
    });
    $("btn-merge-sort-time").addEventListener("click", async () => {
      state.mergeSortReverse = !state.mergeSortReverse;
      const res = await apiPost("/api/merge/sort", { by: "mtime", reverse: state.mergeSortReverse });
      applyMergeQueue(res.merge_queue);
    });
    $("btn-merge-clear").addEventListener("click", async () => {
      if (state.autoMergeTimer) {
        clearTimeout(state.autoMergeTimer);
        state.autoMergeTimer = null;
      }
      const shown = showsMergeResult(), name = $("merge-filename").value;
      const res = await apiPost("/api/merge/clear", { restorable: true });
      applyMergeQueue(res.merge_queue);
      state.clearedMergeName = name;
      resetMergeFilename();
      closeMergeConfirmModal();
      toast(shown ? "已清空合併清單，合併好的文件會保留。" : "已清空合併清單。");
    });
    $("btn-merge-run").addEventListener("click", () => runMergePreview({ isAuto: false }));
    bindMergeListDrag($("merge-list"));
    const homeMergeNow = $("btn-home-merge-now");
    if (homeMergeNow) {
      homeMergeNow.addEventListener("click", () => runMergePreview({ isAuto: false }));
    }

    // Split drawer: extract into a new tab. The rest is in split_tool.js.
    $("btn-run-extract").addEventListener("click", async () => {
      setLoading(true, "正在抽取頁面並開啟新分頁…");
      try {
        const res = await apiPost("/api/tools/split_extract", {
          ranges: $("split-ranges").value,
          preview_only: true,
          open_in_new_tab: true,
        });
        state.docFromMerge = false;
        state.selectedUids.clear();
        state.currentUid = null;
        if (res.document) applyDocState(res.document, { animateOpen: true, switchToReader: true });
        showPreviewBanner(`已於新分頁開啟抽取的 ${res.summary.page_count} 頁（原檔案分頁保留不變，可繼續編輯、列印或儲存）。`, "split", `已開啟新分頁（${res.summary.page_count} 頁）`);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Bookmark editor toolbar
    $("btn-bm-toggle-add")?.addEventListener("click", () => openBookmarkAddPanel(true));
    $("btn-bm-add-cancel")?.addEventListener("click", () => openBookmarkAddPanel(false));
    $("btn-bm-add")?.addEventListener("click", addCurrentPageBookmark);
    const onBmAddKey = (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        addCurrentPageBookmark();
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        openBookmarkAddPanel(false);
      }
    };
    $("bm-new-title")?.addEventListener("keydown", onBmAddKey);
    $("bm-new-page")?.addEventListener("keydown", onBmAddKey);

    // Crop & Normalize Page Sizes drawer (PREVIEW FIRST!)
    document.querySelectorAll('input[name="cr-mode"]').forEach((r) => {
      r.addEventListener("change", () => {
        const mode = document.querySelector('input[name="cr-mode"]:checked')?.value || "resize";
        $("cr-resize-panel")?.classList.toggle("hidden", mode !== "resize");
        $("cr-crop-panel")?.classList.toggle("hidden", mode !== "crop");
      });
    });
    $("cr-resize-scope")?.addEventListener("change", (ev) => {
      $("cr-resize-ranges-wrap")?.classList.toggle("hidden", ev.target.value !== "custom");
    });
    $("cr-crop-scope")?.addEventListener("change", (ev) => {
      $("cr-crop-ranges-wrap")?.classList.toggle("hidden", ev.target.value !== "custom");
    });
    document.querySelectorAll("[data-crop-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const val = Number(btn.dataset.cropPreset || 0);
        cropTool.setAll({ top: val, right: val, bottom: val, left: val });
      });
    });

    $("btn-run-resize")?.addEventListener("click", async () => {
      if (!state.doc.has_document) return toast("請先開啟一份 PDF 文件。", "error");
      let ranges = "";
      try {
        ranges = resolveCropResizeRanges("cr-resize-scope", "cr-resize-ranges");
      } catch (err) {
        return toast(err.message, "error");
      }
      setLoading(true, "正在等比例統一頁面尺寸…");
      try {
        const res = await apiPost("/api/tools/crop_resize", {
          mode: "resize",
          target_size: $("cr-target-size").value,
          orientation: $("cr-orientation").value,
          margin_mm: Number($("cr-margin-mm").value || 0),
          ranges,
          preview_only: true,
        });
        if (res.document) applyDocState(res.document, { switchToReader: true });
        const stats = res.stats || {};
        const msg = `已將 ${stats.affected_pages || 0} 頁統一調整為 ${stats.target_size || "A4"}（目前顯示預覽，確認後再儲存或隨時復原）。`;
        const box = $("cr-result-box");
        if (box) {
          box.textContent = msg;
          box.classList.remove("hidden");
        }
        showPreviewBanner(msg, "save", `已統一尺寸為 ${stats.target_size || "A4"}`);
      } catch (err) {
        toast(err.message || "統一頁面尺寸失敗。", "error");
      } finally {
        setLoading(false);
      }
    });

    $("btn-run-crop")?.addEventListener("click", async () => {
      if (!state.doc.has_document) return toast("請先開啟一份 PDF 文件。", "error");
      let ranges = "";
      try {
        ranges = resolveCropResizeRanges("cr-crop-scope", "cr-crop-ranges");
      } catch (err) {
        return toast(err.message, "error");
      }
      setLoading(true, "正在裁切頁面邊距…");
      try {
        const res = await apiPost("/api/tools/crop_resize", {
          mode: "crop",
          ...await cropTool.margins(),
          ranges,
          preview_only: true,
        });
        cropTool.reset();  // It is done. The next cut starts at the new edge.
        if (res.document) applyDocState(res.document, { switchToReader: true });
        const stats = res.stats || {};
        const msg = `已裁切 ${stats.affected_pages || 0} 頁邊距（目前顯示預覽，確認後再儲存或隨時復原）。`;
        const box = $("cr-result-box");
        if (box) {
          box.textContent = msg;
          box.classList.remove("hidden");
        }
        showPreviewBanner(msg, "save", "已完成頁面裁切");
      } catch (err) {
        toast(err.message || "裁切頁面失敗。", "error");
      } finally {
        setLoading(false);
      }
    });

    // Compare two PDFs drawer & side-by-side stage
    for (const side of ["old", "new"]) {
      $(`cmp-${side}-source`).addEventListener("change", showCompareNames);
      $(`btn-cmp-pick-${side}`).addEventListener("click", () => pickCompareFile(side));
      $(`btn-cmp-remove-${side}`).addEventListener("click", () => {
        $(`input-cmp-${side}`).value = "";
        setCompareFile(side, null);
        $(`btn-cmp-pick-${side}`).focus();
      });
      $(`input-cmp-${side}`).addEventListener("change", (ev) => {
        const file = ev.target.files?.[0];
        if (file) setCompareFile(side, { kind: "blob", file, name: file.name });
      });
    }
    $("btn-cmp-swap").addEventListener("click", swapCompareSides);
    $("btn-run-compare")?.addEventListener("click", runComparePdfs);
    $("btn-cmp-clear-files")?.addEventListener("click", clearCompareFiles);
    $("cmp-detail").addEventListener("change", (ev) => setCompareDetail(ev.target.value === "words"));
    $("btn-cmp-choose").addEventListener("click", () => { showCompareSources(true); $("cmp-old-source").focus(); });
    $("btn-cmp-stage-clear-files")?.addEventListener("click", clearCompareFiles);
    $("btn-cmp-prev-page")?.addEventListener("click", () => scrollToComparePage(compareState.pageIndex - 1, { smooth: true }));
    $("btn-cmp-next-page")?.addEventListener("click", () => scrollToComparePage(compareState.pageIndex + 1, { smooth: true }));
    $("btn-cmp-prev-diff")?.addEventListener("click", () => stepCompareDiff(-1));
    $("btn-cmp-next-diff")?.addEventListener("click", () => stepCompareDiff(1));
    $("btn-cmp-export-report")?.addEventListener("click", exportCompareReport);
    $("btn-cmp-stage-export")?.addEventListener("click", exportCompareReport);
    $("btn-cmp-clear")?.addEventListener("click", exitCompareMode);
    $("btn-cmp-exit")?.addEventListener("click", exitCompareMode);

    const bindSyncScroll = (srcEl, dstEl) => {
      if (!srcEl || !dstEl) return;
      srcEl.addEventListener("scroll", () => {
        if (compareState.syncingScroll) return;
        updateVisibleComparePageFromScroll(srcEl);
        if (!$("chk-cmp-sync-scroll")?.checked) return;
        compareState.syncingScroll = true;
        dstEl.scrollTop = srcEl.scrollTop;
        dstEl.scrollLeft = srcEl.scrollLeft;
        requestAnimationFrame(() => { compareState.syncingScroll = false; });
      }, { passive: true });
    };
    for (const pane of comparePanes()) {
      pane.addEventListener("wheel", (ev) => {
        if (!ev.ctrlKey || !comparing()) return;
        ev.preventDefault();
        setZoom(ev.deltaY < 0 ? "in" : "out");
      }, { passive: false });
    }
    bindSyncScroll($("cmp-scroll-old"), $("cmp-scroll-new"));
    bindSyncScroll($("cmp-scroll-new"), $("cmp-scroll-old"));

    // The radio selects the editing target. Pairing keeps both layers in one preview.
    document.querySelectorAll('input[name="wm-type"]').forEach((r) => {
      r.addEventListener("change", () => {
        const pairApplied = !$("wm-combine").checked && currentWatermarkApplied();
        if (pairApplied) enableWatermarkPair();
        if (!state.wmLayers[r.value]) state.wmLayers[r.value] = { ...watermarkLayer() };
        selectWatermarkLayer(r.value);
        if (pairApplied) onWatermarkInputChanged();
        else if (!currentWatermarkApplied()) renderWatermarkLivePreview();
      });
    });
    $("wm-combine").addEventListener("change", () => {
      if ($("wm-combine").checked) {
        enableWatermarkPair();
        if (!state.wmImageBase64) selectWatermarkLayer("image");
        else if (!$("wm-text").value.trim()) selectWatermarkLayer("text");
      }
      onWatermarkInputChanged();
    });
    $("btn-pick-wm-image").addEventListener("click", () => { $("input-wm-image").value = ""; $("input-wm-image").click(); });
    $("input-wm-image").addEventListener("change", async (ev) => {
      const f = ev.target.files[0];
      if (!f) return;
      await useWatermarkImage(f);
    });
    ["wm-text", "wm-font-id", "wm-color", "wm-fontsize", "wm-angle", "wm-img-scale", "wm-img-angle", "wm-opacity", "wm-ranges", "wm-tiled"].forEach((id) => {
      const el = $(id);
      if (!el) return;
      el.addEventListener("input", onWatermarkInputChanged);
      el.addEventListener("change", onWatermarkInputChanged);
    });
    $("wm-pos-x")?.addEventListener("input", () => {
      watermarkLayer().x = Math.max(0.05, Math.min(0.95, Number($("wm-pos-x").value || 50) / 100));
      onWatermarkInputChanged();
    });
    $("wm-pos-y")?.addEventListener("input", () => {
      watermarkLayer().y = Math.max(0.05, Math.min(0.95, Number($("wm-pos-y").value || 50) / 100));
      onWatermarkInputChanged();
    });
    document.querySelectorAll("#wm-pos-grid .wm-pos-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [gx, gy] = String(btn.dataset.wmPos || "0.5,0.5").split(",").map(Number);
        setWatermarkPos(gx, gy, { syncLive: false });
        onWatermarkInputChanged();
      });
    });
    syncWatermarkControlsUI();

    $("btn-run-watermark").addEventListener("click", async () => {
      if (!state.doc.has_document) return toast("請先開啟一份 PDF 文件。", "error");
      if (state.wmUndoing) await state.wmUndoing;
      const both = $("wm-combine").checked;
      const withImage = both || state.wmTarget === "image";
      const withText = both || state.wmTarget === "text";
      if (withImage && !state.wmImageBase64) {
        selectWatermarkLayer("image");
        return toast("請先選擇浮水印圖片。", "error");
      }
      if (withText && !$("wm-text").value.trim()) {
        selectWatermarkLayer("text");
        return toast("請先輸入浮水印文字。", "error");
      }
      const text = watermarkLayer("text");
      const image = watermarkLayer("image");
      const replacePrevious = currentWatermarkApplied();
      setLoading(true, "正在套用浮水印至預覽…");
      try {
        const res = await apiPost("/api/tools/watermark", {
          text: withText ? $("wm-text").value : "",
          image_base64: withImage ? state.wmImageBase64 : "",
          image_angle: Number($("wm-img-angle").value),
          image_opacity: image.opacity,
          image_pos_x: image.x,
          image_pos_y: image.y,
          font_id: ($("wm-font-id") && $("wm-font-id").value) || "",
          font_size: Number($("wm-fontsize").value || 36),
          color: $("wm-color").value,
          angle: Number($("wm-angle").value),
          image_scale: Number($("wm-img-scale").value || 0.35),
          opacity: text.opacity,
          pos_x: text.x,
          pos_y: text.y,
          ranges: $("wm-ranges").value,
          tiled: $("wm-tiled").checked,
          replace_previous: replacePrevious,
          preview_only: true,
        });
        state.wmPreviewActive = false;
        clearWatermarkLivePreview();
        if (res.document) {
          state.wmBakedTabId = state.activeTabId;
          state.wmBakedRev = res.document.revision;
          applyDocState(res.document, { switchToReader: true });
        }
        showPreviewBanner("已寫入浮水印至預覽（再次拉動滑桿會自動替換，或點「復原」取消）。", "save", "浮水印已套用預覽");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    $("btn-wm-cancel")?.addEventListener("click", async () => {
      if (state.wmUndoing) await state.wmUndoing;
      const hadBaked = currentWatermarkApplied();
      openRightDrawer(null);
      if (hadBaked && state.doc.can_undo) {
        if (Editor?.nextStep() !== "document") return toast("已清空浮水印設定。套用後又做了其他編輯，頁面上的浮水印沒有變更。", "info");
        await doUndo();
      }
      toast("已取消並清空浮水印設定。", "info");
    });

    $("btn-wm-undo")?.addEventListener("click", async () => {
      if (state.wmUndoing || !currentWatermarkApplied()) return;
      state.wmBakedTabId = null;
      state.wmBakedRev = -1;
      state.wmPreviewActive = false;
      clearWatermarkLivePreview();
      await doUndo();
      state.wmPreviewActive = false;
      clearWatermarkLivePreview();
    });

    // Header & Footer drawer (PREVIEW FIRST!)
    document.querySelectorAll("[data-hf-preset]").forEach((btn) => {
      btn.addEventListener("click", () => { $("hf-fc").value = btn.dataset.hfPreset; });
    });
    $("btn-run-hf").addEventListener("click", async () => {
      setLoading(true, "正在套用頁碼與頁首頁尾至預覽…");
      try {
        const res = await apiPost("/api/tools/header_footer", {
          header_left: $("hf-hl").value,
          header_center: $("hf-hc").value,
          header_right: $("hf-hr").value,
          footer_left: $("hf-fl").value,
          footer_center: $("hf-fc").value,
          footer_right: $("hf-fr").value,
          start_number: Number($("hf-start").value || 1),
          font_id: ($("hf-font-id") && $("hf-font-id").value) || "",
          font_size: Number($("hf-size").value || 10),
          margin_pt: Number($("hf-margin").value || 28),
          color: $("hf-color").value || "#202124",
          ranges: $("hf-ranges").value,
          preview_only: true,
        });
        if (res.document) applyDocState(res.document, { switchToReader: true });
        showPreviewBanner("已加入頁碼與頁首頁尾至預覽（可復原、列印或儲存）。", "save", "頁碼已套用預覽");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Compress drawer (Detailed presets + custom controls, PREVIEW FIRST!)
    const updateQualityBadge = () => {
      const q = Number($("cmp-quality").value || 76);
      const label = q >= 85 ? "高畫質" : q >= 68 ? "均衡" : q >= 50 ? "精簡" : "極致瘦身";
      $("cmp-quality-val").textContent = `${q}%（${label}）`;
    };
    const applyCompressPresetToForm = (presetKey) => {
      const p = COMPRESS_PRESETS_UI[presetKey];
      if (!p) {
        $("cmp-preset-desc").textContent = "依下方自訂參數進行精細最佳化與壓縮。";
        return;
      }
      $("cmp-preset-desc").textContent = p.desc;
      $("cmp-dpi").value = p.dpi;
      $("cmp-quality").value = String(p.quality);
      $("cmp-color").value = p.color;
      $("cmp-unref").checked = p.unref;
      $("cmp-streams").checked = p.streams;
      $("cmp-metadata").checked = p.metadata;
      $("cmp-rasterize").checked = p.rasterize;
      updateQualityBadge();
    };
    const markCompressCustom = () => {
      $("cmp-preset").value = "custom";
      $("cmp-preset-desc").textContent = "已切換為自訂進階設定，將依您的勾選參數壓縮。";
    };
    $("cmp-preset").addEventListener("change", (ev) => applyCompressPresetToForm(ev.target.value));
    $("cmp-quality").addEventListener("input", () => {
      updateQualityBadge();
      markCompressCustom();
    });
    ["cmp-dpi", "cmp-color", "cmp-unref", "cmp-streams", "cmp-metadata", "cmp-rasterize"].forEach((id) => {
      $(id).addEventListener("change", markCompressCustom);
    });
    applyCompressPresetToForm($("cmp-preset").value);

    $("btn-run-compress").addEventListener("click", async () => {
      const preset = $("cmp-preset").value;
      const dpiVal = $("cmp-dpi").value;
      setLoading(true, "正在執行最佳化壓縮並載入預覽…");
      const progressId = crypto.randomUUID(), stopProgress = followProgress(progressId);
      try {
        const res = await apiPost("/api/tools/compress", {
          level: preset,
          image_dpi: dpiVal === "none" ? null : Number(dpiVal),
          jpeg_quality: Number($("cmp-quality").value || 76),
          grayscale: $("cmp-color").value === "grayscale",
          remove_unreferenced: $("cmp-unref").checked,
          recompress_streams: $("cmp-streams").checked,
          remove_metadata: $("cmp-metadata").checked,
          rasterize_pages: $("cmp-rasterize").checked,
          preview_only: true,
          progress_id: progressId,
        });
        stopProgress();
        const s = res.summary;
        if (res.document) applyDocState(res.document, { animateOpen: true, switchToReader: true });
        const savedText = s.saved_bytes > 0
          ? `節省 ${s.saved_percent}%（減少 ${formatBytes(s.saved_bytes)}）`
          : "檔案原已相當精簡";
        const modeMap = {
          structural: "結構與圖片最佳化",
          rasterized: "全頁重繪強力瘦身",
          lossless_fallback: "自動改採無損最佳化（避免體積膨脹）",
          original_kept: "原檔已為最佳狀態（維持原大小）",
        };
        const modeLabel = modeMap[s.mode_used] || "最佳化完成";
        const grayTag = s.settings && s.settings.grayscale ? " • 已轉灰階" : "";
        const hintHtml = (s.images_recompressed === 0 && !(s.settings && (s.settings.grayscale || s.settings.rasterize_pages)))
          ? '<div class="muted" style="margin-top:4px;">提示：此頁主要為向量文字／線條，無點陣圖片可重壓；如需更小體積或預覽壓縮效果，可勾選「強力全頁重繪壓縮」或改為灰階。</div>'
          : "";
        const msg = `壓縮完成：${formatBytes(s.original_bytes)} → ${formatBytes(s.compressed_bytes)}（${savedText}），目前已顯示壓縮後預覽。`;
        showPreviewBanner(msg, "save", s.saved_bytes > 0 ? `節省 ${s.saved_percent}%` : "最佳化完成");
        const box = $("cmp-result-box");
        box.innerHTML = `
          <div><strong>壓縮結果</strong>（${formatBytes(s.original_bytes)} → ${formatBytes(s.compressed_bytes)}）</div>
          <div>${escapeHtml(savedText)}</div>
          <div class="muted" style="margin-top:4px;">模式：${escapeHtml(modeLabel)}${grayTag} • 處理影像：${s.images_recompressed} 張</div>
          ${hintHtml}
          ${looksHtml(LOOKS["cmp-result-box"])}
        `;
        const { step } = res.document;
        showResult("cmp-result-box", { step });
        bindLooks(LOOKS["cmp-result-box"], step, formatBytes(s.original_bytes));
      } catch (err) {
        toastFailure(err);
      } finally {
        stopProgress();
        setLoading(false);
      }
    });

    // Grayscale / black and white. The original stays one undo step away.
    for (const radio of document.querySelectorAll('input[name="mono-mode"]')) {
      radio.addEventListener("change", () => {
        $("mono-gray-options").classList.toggle("hidden", radio.value !== "gray");
        $("mono-bw-options").classList.toggle("hidden", radio.value !== "bw");
      });
    }
    $("btn-mono-batch").addEventListener("click", () => {
      const host = IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost : { openMonoBatch };
      host.openMonoBatch();
    });
    $("btn-run-mono").addEventListener("click", async () => {
      if (!state.doc.has_document) return toast("請先開啟 PDF。");
      const mode = document.querySelector('input[name="mono-mode"]:checked').value;
      const label = mode === "gray" ? "灰階" : "黑白";
      setLoading(true, `正在轉為${label}（共 ${state.doc.page_count} 頁）…`);
      const progressId = crypto.randomUUID(), stopProgress = followProgress(progressId);
      try {
        const res = await apiPost("/api/tools/mono", {
          mode, level: $("mono-level").value, dots: $("mono-dots").checked, enhance: $("mono-enhance").checked,
          progress_id: progressId,
        });
        stopProgress();
        applyDocState(res.document, { animateOpen: true, switchToReader: true });
        const size = `${formatBytes(res.summary.original_bytes)} → ${formatBytes(res.summary.size_bytes)}`;
        showPreviewBanner(`已轉為${label}（${size}），可按 Ctrl+Z 復原。`, "save", `已轉為${label}`);
        $("mono-result-box").innerHTML = `<div><strong>目前預覽：${label}</strong>（${size}）</div>` +
          (res.summary.soft_pages ? `<div class="muted" style="margin-top:4px;">${res.summary.soft_pages} 頁的來源解析度較低，已保留平滑邊緣，避免筆畫黏在一起。</div>` : "") +
          '<div class="muted" style="margin-top:4px;">想換另一種效果，請先復原再轉換，結果會比較準確。</div>' + looksHtml(LOOKS["mono-result-box"]);
        showResult("mono-result-box", { step: res.document.step });
        bindLooks(LOOKS["mono-result-box"], res.document.step, formatBytes(res.summary.original_bytes));
      } catch (err) {
        toastFailure(err);
      } finally {
        stopProgress();
        setLoading(false);
      }
    });

    // PDF to Images drawer (native Save As on Windows)
    $("btn-run-to-images").addEventListener("click", async () => {
      const tab = resultTab();
      setLoading(true, "正在產生高畫質圖片壓縮包…");
      const progressId = crypto.randomUUID(), stopProgress = followProgress(progressId);
      try {
        const res = await apiPost("/api/tools/to_images", {
          format: $("img-format").value,
          dpi: Number($("img-dpi").value || 150),
          ranges: $("img-ranges").value,
          preview_only: true,
          progress_id: progressId,
        });
        stopProgress();
        if (Anim) Anim.showFeedback("save", `已轉出 ${res.summary.count} 張圖片`);
        addWaitingFile("img-result-box", tab, { id: res.download_id, url: res.download_url, name: res.filename, label: `另存 ${res.filename}`,
          about: `已產生 <strong>${res.summary.count} 張圖片</strong>（${formatBytes(res.size_bytes)}）` });
      } catch (err) {
        toastFailure(err);
      } finally {
        stopProgress();
        setLoading(false);
      }
    });

    // Security drawer (native Save As on Windows)
    $("btn-run-protect").addEventListener("click", async () => {
      const tab = resultTab();
      setLoading(true, "正在建立 AES-256 加密 PDF…");
      try {
        const res = await apiPost("/api/tools/protect", {
          user_password: $("sec-user-pw").value,
          owner_password: $("sec-owner-pw").value,
          allow_print: $("sec-allow-print").checked,
          allow_copy: $("sec-allow-copy").checked,
          allow_modify: $("sec-allow-modify").checked,
          preview_only: true,
        });
        if (Anim) Anim.showFeedback("save", "AES-256 加密檔案已備妥");
        addWaitingFile("sec-result-box", tab, { id: res.download_id, url: res.download_url, name: res.filename, label: `另存加密檔 ${res.filename}`,
          about: `<strong>AES-256 加密完成</strong>（${formatBytes(res.size_bytes)}）` });
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    $("btn-pick-unprotect-file").addEventListener("click", () => { $("input-unprotect-pdf").value = ""; $("input-unprotect-pdf").click(); });
    $("input-unprotect-pdf").addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      state.unprotectFile = f || null;
      $("unprotect-file-label").textContent = f ? f.name : "使用目前開啟的文件";
    });
    $("btn-run-unprotect").addEventListener("click", async () => {
      setLoading(true, "正在解除密碼並載入預覽…");
      try {
        const payload = { password: $("sec-unlock-pw").value, preview_only: true };
        if (state.unprotectFile) {
          payload.filename = state.unprotectFile.name;
          payload.data_base64 = await fileToBase64(state.unprotectFile);
        }
        const res = await apiPost("/api/tools/unprotect", payload);
        if (res.document) applyDocState(res.document, { animateOpen: true, switchToReader: true });
        showPreviewBanner("已解除密碼保護並載入預覽（可直接編輯、列印或另存無密碼版本）。", "open", "已解除密碼保護");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Shell integration buttons
    const bindShellBtn = (id, endpoint) => {
      $(id).addEventListener("click", async () => {
        try {
          const res = await apiPost(endpoint);
          toast(res.message, res.ok ? "success" : "error");
          refreshSystemInfo();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    };
    bindShellBtn("btn-install-sendto", "/api/shell/install_sendto");
    bindShellBtn("btn-uninstall-sendto", "/api/shell/uninstall_sendto");
    bindShellBtn("btn-install-ctx", "/api/shell/install_context_menu");
    bindShellBtn("btn-uninstall-ctx", "/api/shell/uninstall_context_menu");
    $("btn-open-default-apps")?.addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/shell/default_apps", {});
        toast(res.message || "已開啟 Windows 預設應用程式設定。", res.ok ? "success" : "error");
      } catch (err) {
        toast(err.message || "開啟 Windows 預設應用程式設定失敗。", "error");
      }
    });

    // Send only focus state to the native window, never the field or keystrokes.
    if (BOOT.passwordInput) {
      let inputMode = Promise.resolve();
      const notifyFocus = (focused) => {
        inputMode = inputMode.then(() => apiPost("/api/password-focus", { focused })).catch(() => {});
      };
      document.querySelectorAll(".secret-input").forEach(input => {
        input.addEventListener("focus", () => notifyFocus(true));
        input.addEventListener("blur", () => notifyFocus(false));
      });
    }

    // Password modal
    watchPagePress();
    $("btn-doc-unlock").addEventListener("click", () => askUnlock());
    $("btn-doc-notice-close").addEventListener("click", () => {
      noticesClosed.add(state.activeTabId);
      syncDocNotice();
    });
    $("btn-pw-cancel").addEventListener("click", cancelPassword);
    $("btn-pw-submit").addEventListener("click", async () => {
      const pw = $("modal-password-input").value;
      const cb = state.pendingPasswordCallback;
      closePasswordModal();
      if (!cb) return;
      passwordBusy = true;
      try { await cb(pw); } finally { passwordBusy = false; }
    });
    $("modal-password-input").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.isComposing) $("btn-pw-submit").click();
    });

    // Merge preparation & ordering modal
    $("btn-prep-add-files").addEventListener("click", () => $("btn-merge-add-files").click());
    $("btn-prep-add-folder").addEventListener("click", () => $("btn-merge-add-folder").click());
    $("btn-merge-open-page").addEventListener("click", () => openMergePrepModal());
    for (const id of ["merge-filename", "merge-image-mode", "merge-add-bookmarks", "merge-skip-errors"]) {
      $(id).addEventListener("input", syncMergeStatus);
    }
    $("btn-prep-cancel").addEventListener("click", async () => {
      if (state.autoMergeTimer) {
        clearTimeout(state.autoMergeTimer);
        state.autoMergeTimer = null;
      }
      closeMergePrepModal();
      if (!state.mergePageFromExplorer) {
        syncPrepSettingsToDrawer();
        openRightDrawer("merge");
        await keepMergeList();
        return;
      }
      // Only what was sent for this page goes. Files that were in the list before stay in the panel.
      const { items } = state.mergeQueue, earlier = items.some((item) => item.kept);
      const res = earlier ? await apiPost("/api/merge/remove", { ids: items.filter((item) => !item.kept).map((item) => item.id) })
        : await apiPost("/api/merge/clear");
      applyMergeQueue(res.merge_queue);
      if (!earlier) resetMergeFilename();
      toast(earlier ? "已關閉。先前的合併清單仍保留在右側。" : "已關閉，合併清單已清空。");
    });
    $("btn-prep-later").addEventListener("click", () => {
      syncPrepSettingsToDrawer();
      closeMergePrepModal();
      openRightDrawer("merge");
      keepMergeList();
      toast("已保留合併清單於右側工具列。下次右鍵合併的檔案會加在後面。");
    });
    $("btn-merge-drop-kept").addEventListener("click", async () => {
      applyMergeQueue((await apiPost("/api/merge/drop_kept")).merge_queue);
    });
    $("btn-prep-run").addEventListener("click", () => {
      syncPrepSettingsToDrawer();
      closeMergePrepModal();
      runMergePreview({ isAuto: false });
    });
    // The tabs stay in reach. Going there leaves the list in the panel on the right.
    document.querySelector(".tabstrip").addEventListener("click", (ev) => {
      if (!mergePage.isOpen() || !ev.target.closest(".tabstrip-left button, .tabstrip-left .doc-tab, #btn-open-settings")) return;
      syncPrepSettingsToDrawer();
      closeMergePrepModal();
      keepMergeList();
      if (state.mergeQueue.count) toast("合併清單已保留，可從右側「合併檔案」繼續。");
    }, true);

    // Merge complete confirmation modal
    $("btn-merge-modal-cancel").addEventListener("click", async () => {
      closeMergeConfirmModal();
      const shown = showsMergeResult();
      const qRes = await apiPost("/api/merge/clear");
      applyMergeQueue(qRes.merge_queue);
      resetMergeFilename();
      if (shown) {
        if (Editor?.unsaved()) {
          requestCloseDocTab(state.activeTabId);
          return;
        }
        const closeRes = await apiPost("/api/doc/close");
        state.docFromMerge = false;
        state.selectedUids.clear();
        state.currentUid = null;
        hidePreviewBanner();
        applyDocState(closeRes.document, { switchToReader: closeRes.document.has_document });
        if (!closeRes.document.has_document) setCenterView("home");
      }
      toast("已取消此次合併。");
    });
    $("btn-merge-modal-reorder").addEventListener("click", async () => {
      closeMergeConfirmModal();
      // The list is in use again, so files sent from Explorer meanwhile are added to it.
      const res = await apiPost("/api/merge/reorder", { ordered_ids: state.mergeQueue.items.map((x) => x.id) });
      applyMergeQueue(res.merge_queue);
      openMergePrepModal();
    });
    $("btn-merge-modal-preview").addEventListener("click", closeMergeConfirmModal);
    $("btn-merge-modal-save").addEventListener("click", () => {
      closeMergeConfirmModal();
      saveCurrentDocument();
    });
    $("merge-confirm-modal").addEventListener("click", (ev) => {
      if (ev.target.id === "merge-confirm-modal") closeMergeConfirmModal();
    });

    // Close PDF tab confirmation modal & setting toggle
    const snap = $("chk-snap-objects");
    snap.addEventListener("change", () => workspace.savePrefs({ snapObjects: snap.checked }));
    const chkConfirmClose = $("chk-confirm-close-tab");
    if (chkConfirmClose) {
      chkConfirmClose.addEventListener("change", (ev) => {
        workspace.savePrefs({ skipClose: !ev.target.checked });
        toast(ev.target.checked ? "關閉未變更的分頁也會提醒。" : "僅在有未儲存變更時提醒。");
      });
    }
    $("btn-close-tab-cancel").addEventListener("click", closeTabConfirmModal);
    $("close-tab-confirm-modal").addEventListener("click", (ev) => {
      if (ev.target.id === "close-tab-confirm-modal") closeTabConfirmModal();
    });
    const applyDontAskPref = () => {
      const dontAsk = $("chk-close-dont-ask");
      if (dontAsk && dontAsk.checked) {
        workspace.savePrefs({ skipClose: true });
        syncCloseConfirmCheckbox();
      }
    };
    $("btn-close-tab-confirm").addEventListener("click", async () => {
      const targetTabId = state.pendingCloseTabId;
      const keepSplit = state.pendingCloseKeepSplit;
      applyDontAskPref();
      closeTabConfirmModal();
      if (targetTabId) await inTurn(() => closeDocTab(targetTabId, undefined, { keepSplit }));
    });
    $("btn-close-tab-save-and-close").addEventListener("click", async () => {
      const targetTabId = state.pendingCloseTabId;
      const keepSplit = state.pendingCloseKeepSplit;
      applyDontAskPref();
      closeTabConfirmModal();
      if (!targetTabId) return;
      if (await saveTab(targetTabId)) {
        await inTurn(() => closeDocTab(targetTabId, undefined, { keepSplit }));
      }
    });

    // Dismiss right-click context menu on outside click, user scroll, or Escape
    document.addEventListener("click", closePageContextMenu);
    document.addEventListener("scroll", (ev) => {
      if (ev.target.classList?.contains("context-menu")) return;
      if (Date.now() < state.suppressScrollSyncUntil) return;
      const rs = $("reader-scroll");
      if (ev.target === rs && Math.abs(rs.scrollTop - (state.ctxMenuScrollTop || 0)) < 1 && Math.abs(rs.scrollLeft - (state.ctxMenuScrollLeft || 0)) < 1) {
        return;
      }
      closePageContextMenu();
    }, true);

    // Keyboard shortcuts
    document.addEventListener("keydown", IS_SPLIT_PANE ? forwardKeyToHost : forwardKeyToRightPane, true);
    document.addEventListener("keydown", (ev) => {
      if (ev.defaultPrevented || document.querySelector("dialog[open]") || saving || !$("loading-overlay").classList.contains("hidden")) return;
      if (ev.key !== "Escape" && document.querySelector(".modal-backdrop:not(.hidden)")) return;
      if (ev.ctrlKey && ev.shiftKey && !ev.altKey && !ev.isComposing && ev.code === "KeyA" && state.tabs.length > 1) {
        ev.preventDefault();
        openTabSearch();
        return;
      }
      if (ev.ctrlKey && !ev.altKey && !ev.isComposing && ev.key === "Tab" && state.tabs.length) {
        ev.preventDefault();
        if (ev.repeat) return;
        closePageContextMenu();
        Editor.finishInline();
        inTurn(() => {
          const groups = tabGroups();
          const index = groups.findIndex(group => group.some(t => t.tab_id === currentTabId()));
          const next = groups[(index + (ev.shiftKey ? -1 : 1) + groups.length) % groups.length];
          return next && (groups.length > 1 || index < 0) ? switchDocTab(next[0].tab_id) : null;
        });
        return;
      }
      // Ctrl with a key is for the selected objects first, as Ctrl+D. Without one it means what it always did.
      const forObjects = (ev.ctrlKey || ev.metaKey) && !isRightPaneActive() && Editor?.objectAction(ev);
      if (forObjects) {
        ev.preventDefault();
        forObjects();
        return;
      }
      if (reader.handleKey(ev) || speech.handleKey(ev) || files.handleKey(ev)) return;
      // An open menu closes first.
      const action = $("pdf-context-menu").classList.contains("hidden") &&
        (organizeAction(ev) || (!isRightPaneActive() && Editor?.objectAction(ev)));
      if (action) {
        ev.preventDefault();
        action();
        return;
      }
      if (ev.key === "F1") {
        ev.preventDefault();
        helpCommands.get(ev.shiftKey ? "shortcuts" : "manual")();
        return;
      }
      if (ev.key === "Escape") {
        if (state.activeDrawer === "settings" && state.rightOpen &&
            !document.querySelector(".modal-backdrop:not(.hidden)")) {
          toggleSettings();
          return;
        }
        $("pending-save").classList.add("hidden");
        closePageContextMenu();
        closeMergeConfirmModal();
        closeTabConfirmModal();
        cancelPassword();
        if (Editor) Editor.closeEditorModals();
        return;
      }
      if (ev.target.tagName === "TEXTAREA" || (ev.target.tagName === "INPUT" &&
          !["color", "range"].includes(ev.target.type))) return;
      if ((ev.ctrlKey || ev.metaKey) && comparing() && ["z", "y"].includes(ev.key.toLowerCase())) ev.preventDefault();
      else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z") {
        ev.preventDefault();
        if (ev.shiftKey) {
          if (!$("btn-redo").disabled) doRedo();
        } else if (!$("btn-undo").disabled) doUndo();
      } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "y") {
        ev.preventDefault();
        if (!$("btn-redo").disabled) doRedo();
      } else if ((state.centerView === "reader" && state.doc.has_document) ||
          (state.centerView === "compare" && compareState.result?.pages?.length)) {
        if (ev.target.closest?.(".zoom-control")) return;
        if (ev.key === "ArrowLeft" || ev.key === "PageUp") stepPage(-1);
        else if (ev.key === "ArrowRight" || ev.key === "PageDown") stepPage(1);
      }
    });
  }

  if (Editor) {
    Editor.init({
      draftsChanged: syncEditControls,
      stepDocument: (forward) => stepDocument(forward),
      showPage: (uid) => scrollToPageUid(uid, { smooth: false }),
      snaps: () => (IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost?.snaps?.() ?? true : prefs.snapObjects !== false),
      showMenu: (at, label, entries) => showContextMenu(at, label, entries),
      // The new page, or nothing when it could not be added
      async addPageAfter(index) {
        const res = await apiPost("/api/doc/insert_blank", { at_index: index + 1, preset: "match" });
        showInsertion(res.document, index + 1);
        return res.document.pages[index + 1].uid;
      },
      prefs,
      savePrefs: (change) => workspace.savePrefs(change),
      apiGet,
      apiPost,
      followProgress,
      toast,
      setLoading,
      applyDocState,
      openOcrPreview(doc) {
        const resume = state.doc.pages.find(p => p.uid === state.currentUid)?.page_number || 1;
        state.selectedUids.clear();
        state.currentUid = null;
        state.docFromMerge = false;
        applyDocState({ ...doc, resume_page: resume }, { switchToReader: true });
      },
      showPreviewBanner,
      openRightDrawer,
      scrollToPageUid,
      getDoc: () => state.doc,
      getCurrentUid: () => state.currentUid,
      hasSplitDocument: () => Boolean(!IS_SPLIT_PANE && state.splitOpen && state.splitTabId),
      // Both panes share one active tool, including a prepared stamp, signature or picture.
      // What is written or drawn has to land where the page shows it.
      settle: () => settleScan(),
      // The side that is worked on comes first.
      markSelection: (style) => {
        const other = () => Boolean(getSplitChild()?.markSelection?.(style)), own = () => selectionBar.markSelection(style);
        return isRightPaneActive() ? other() || own() : own() || other();
      },
      settleForDrawing: async () => scanFix?.canWait() || settleScan(),
      captureArea,
      // Keys pressed here can be meant for the document on the right.
      sideClipboard: (type, data, el) => (isRightPaneActive() && el.tagName !== "INPUT" && el.tagName !== "TEXTAREA"
        ? Boolean(getSplitChild()?.clipboardEvent?.(type, data)) : undefined),
      // A capture only looks at the page. Drawings lie on it until they are saved, and the correction goes under
      // them then. Changing the text itself or removing something for good needs the corrected document at once.
      allows,
      askUnlock,
      // In a split, whether this document is the one in use
      inUse: () => (IS_SPLIT_PANE ? document.body.classList.contains("is-pane-active") : !isRightPaneActive()),
      modeStarting: (mode) => {
        if (mode === "capture" || !scanFix?.unapplied()) return;
        if (["text_edit", "text_cover", "redact"].includes(mode) || !scanFix.canWait()) scanFix.run();
      },
      onModeChanged: (mode, placement) => {
        if (IS_SPLIT_PANE) window.parent?.__foldpdfSplitHost?.onChildMode?.(splitPinnedTabId, mode || "", placement);
        else if (hasRightDocument()) getSplitChild()?.setMode?.(mode || "", placement);
      },
      ensureReaderView: () => {
        if (state.centerView !== "reader" && (state.doc.has_document || state.splitOpen)) {
          setCenterView("reader");
        }
      },
    });
  }
  const reader = window.createReaderTools({ state, Editor, apiGet, apiPost, toast, setCenterView, setActivePageIndicator });
  // Only one document is read at a time: not two sides of a split, and not two windows.
  const quietOthers = () => {
    if (IS_SPLIT_PANE) window.parent.__foldpdfSplitHost?.quietSpeech?.();
    else getSplitChild()?.quietSpeech?.();
    apiPost("/api/speech/start").catch(() => {});
  };
  const speech = window.createSpeech({ state, BOOT, Editor, apiPost, toast, setCenterView, setActivePageIndicator, quietOthers,
    savePrefs: (change) => workspace.savePrefs(change), pageText: reader.pageText, parsePages: (...args) => files.parsePages(...args) });
  const showsIcons = () => state.advanced.selectionBar !== false;
  // Both sides of a split keep the icons in the same place.
  const iconHome = IS_SPLIT_PANE ? window.parent : window;
  iconHome.foldpdfIconSpot ||= { place: BOOT.preferences?.selectionBarPlace || [] };
  const selectionBar = window.createSelectionBar({ spot: iconHome.foldpdfIconSpot, savePrefs: (change) => workspace.savePrefs(change),
    Editor, speech, copy: copyTextToClipboard, closeMenu: closePageContextMenu,
    shownByItself: () => (IS_SPLIT_PANE && window.parent.__foldpdfSplitHost?.showsIcons || showsIcons)() });
  const scanFix = window.createScanFix
    ? window.createScanFix({ state, IS_SPLIT_PANE, apiGet, apiPost, toast, toastFailure, setLoading, followProgress,
      applyDocState, showPreviewBanner, showResult, Editor, openBatch: openBatchFor,
      choices: IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost?.scanChoices || scanChoices : scanChoices,
      start: IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost?.scanStart || scanStart : scanStart,
      onUnapplied: () => { syncEditControls(); if (!IS_SPLIT_PANE) renderDocTabs(); },
      tabId: () => (IS_SPLIT_PANE ? splitPinnedTabId : state.activeTabId),
      toolInUse: () => (IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost?.toolInUse() : toolInUse()),
      toolsAreMoving: () => (IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost?.toolsAreMoving() : movingTools) })
    : null;
  const beforeView = window.createBeforeView({ state, inSplit: () => IS_SPLIT_PANE || state.splitOpen, tabId: resultTab, pageUrl: pageRenderUrl, toast, setZoom,
    onEnd: (redraw) => {
      if (/^目前顯示.+前的樣子/.test($("preview-banner-text").textContent)) hidePreviewBanner();
      syncComparison();
      syncPaneTools();
      if (redraw) renderMainPreview(false, { scrollToCurrent: true });
    } });
  const cropTool = window.createCropTool({ state, apiPost, toast, setLoading, followProgress, Editor, ranges: () => resolveCropResizeRanges("cr-crop-scope", "cr-crop-ranges"),
    tabId: () => (IS_SPLIT_PANE ? splitPinnedTabId : state.activeTabId), choice: IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost?.cropChoice || cropChoice : cropChoice, settled: async () => { if (!await turnsSettled()) throw new Error(TURN_FAILED); } });
  const mergePage = window.createMergePage({ state, BOOT, apiPost, toast, formatBytes, applyMergeQueue, showContextMenu, closeContextMenu: closePageContextMenu });
  const splitTool = window.createSplitTool({ state, BOOT, apiPost, toast, showSaved, setLoading, formatBytes, triggerDownload, saveExportById,
    saveExtractedPages, showBookmarks, showFeedback: (text) => Anim?.showFeedback("split", text) });
  const batchCenter = window.createBatchCenter
    ? window.createBatchCenter({ BOOT, apiGet, apiPost, toast, showSaved, setCenterView, openRightDrawer, state, appendWatermarkLayer, scanStart })
    : null;
  bindEvents();
  batchCenter?.init();
  const workspace = window.createWorkspace({
    state, Editor, prefs, apiPost, toast, openRecent, applyDocState, filterToolRail,
    saveCurrentDocument, switchDocTab, saveTab, rememberTabView, hasSplitChanges, hasUnapplied,
    isBusy: () => saving || rotating || $("word-dialog").open || !$("loading-overlay").classList.contains("hidden"),
  });
  const files = window.createFileMenu({
    state, BOOT, Editor, apiGet, apiPost, toast, showSaved, workspace, prefs, applyDocState, inTurn, openNativeOrBrowserFile,
    openRecent, openRightDrawer, openAdvancedDialog, requestCloseDocTab, saveCurrentDocument,
    printCurrentDocument, formatBytes, hidePreviewBanner, triggerDownload, warnRedactions, settleScan: settlePages,
    reopenTab, canReopen: () => closedTabs.length > 0, rightPaneCommands, showContextMenu,
  });
  applyRightPaneWidth();
  applyAdvancedRuntime();
  syncThemeControls();
  syncTwoPageUI();
  applyOrganizeZoom(state.orgZoom, { persist: false, refreshImages: false });
  syncCloseConfirmCheckbox();

  if (IS_SPLIT_PANE) {
    $("splash-overlay")?.remove();
    const notifyChildFocus = () => {
      if (splitPinnedTabId) window.parent?.__foldpdfSplitHost?.onChildFocus?.(splitPinnedTabId);
    };
    window.addEventListener("pointerdown", notifyChildFocus, true);
    window.addEventListener("focus", notifyChildFocus);
    window.__foldpdfSplitChild = {
      getTabId: () => splitPinnedTabId,
      // Returns true when the loaded document is still current and can be shown as it is.
      resume(tabId, revision, draft) {
        if (splitPinnedTabId !== tabId || !state.doc.has_document || state.doc.revision !== revision) return false;
        const edits = (snap) => JSON.stringify([snap?.drafts || [], snap?.redactions || []], (key, part) => (key === "image_base64" ? Editor.pictureId(part) : part));
        if (edits(draft) !== edits(Editor.exportTabDraft(tabId))) Editor.importTabDraft(tabId, draft);
        window.parent?.__foldpdfSplitHost?.onChildReady?.(tabId);
        notifySplitParentState();
        return true;
      },
      async setTabId(newTabId, restoredDraft = null) {
        if (!newTabId) return;
        Editor?.finishInline?.();
        splitPinnedTabId = newTabId;
        state.selectedUids.clear();
        state.currentUid = null;
        await syncServerState(true);
        if (restoredDraft && Editor?.importTabDraft) {
          Editor.importTabDraft(newTabId, restoredDraft);
        }
        window.parent?.__foldpdfSplitHost?.onChildLoaded?.();
        notifySplitParentState();
      },
      setView(view) {
        if (state.centerView !== view && state.doc.has_document) setCenterView(view);
      },
      setMode(mode, placement) {
        Editor?.mirrorMode?.(mode || "", placement);
      },
      syncScanPreview: () => { scanFix?.sync(); cropTool?.sync(); syncComparison(); },
      clipboardEvent: (type, data) => Boolean(Editor?.clipboardEvent(type, data, document.body)),
      wantsObjectKey: (key) => Boolean(Editor?.objectAction({ ...key, target: document.body })),
      showTools(name, width, render) {
        document.body.classList.toggle("has-pane-tools", Boolean(name));
        showDrawer(name, { render });
        // The gap matches the resize handle and collapse strip beside the main panel.
        if (name) $("right-pane").style.width = `${width - 21}px`;
      },
      setLowerTools(ratio) {
        document.body.classList.toggle("lower-tools", Boolean(ratio));
        if (ratio) document.body.style.setProperty("--organize-top", ratio);
      },
      press(id) {
        $(id)?.click();
        notifySplitParentState();
      },
      setActive(active) {
        document.body.classList.toggle("is-pane-active", active);
        Editor?.closeToolMenus?.();
      },
      getMode: () => Editor?.getMode?.() || "",
      save: (tabId) => saveCurrentDocument(false, tabId),
      quietSpeech: () => speech.quiet(),
      markSelection: (style) => selectionBar.markSelection(style),
      draggedPages: () => pageDrag,
      endPageDrag() { pageDrag = null; clearDropMarks(); },
      requestPageCopy,
      editComesFirst: (forward) => Editor.editComesFirst(splitPinnedTabId, forward),
      shownTab: () => splitPinnedTabId,
      applyLinkedDocument: (doc) => applyDocState(doc),
      dropPictures: (files, x, y) => Editor.dropPictures(files, x, y),
      dropWatermarkImage,
      copyDraggedPages: (id) => copyPagesToTab(id, pageDrag),
      showPagePanel(open, tab) {
        const opened = open && !state.leftOpen;
        state.leftOpen = open;
        if (opened) renderThumbnails();
        if (state.leftTab !== tab) switchLeftTab(tab);
      },
      canFile: (id) => files.canRun(id),
      runFile: (id) => files.runById(id),
      exec(cmd, val) {
        if (!state.doc.has_document) return;
        if (cmd === "save") {
          saveCurrentDocument();
        } else if (cmd === "print") {
          printCurrentDocument();
        } else if (cmd === "undo") {
          if (!$("btn-undo")?.disabled) $("btn-undo")?.click();
        } else if (cmd === "redo") {
          if (!$("btn-redo")?.disabled) $("btn-redo")?.click();
        } else if (cmd === "find" || cmd === "speech") {
          $("btn-" + cmd)?.click();
        } else if (cmd === "prev") {
          $("btn-prev-page")?.click();
        } else if (cmd === "next") {
          $("btn-next-page")?.click();
        } else if (cmd === "jump") {
          const num = Number(val);
          if (Number.isInteger(num) && num >= 1 && num <= state.doc.page_count) {
            scrollToPageUid(state.doc.pages[num - 1].uid, { smooth: false });
            setActivePageIndicator(state.doc.pages[num - 1].uid, { scrollThumb: false });
          } else {
            notifySplitParentState();
          }
        } else if (cmd === "zoom") {
          setZoom(val || "fit-width");
        } else if (cmd === "fit_page") {
          $("btn-fit-page")?.click();
          notifySplitParentState();
        } else if (cmd === "fit_width") {
          $("btn-fit-width")?.click();
          notifySplitParentState();
        } else if (cmd === "rotate_left") {
          runRotate(270);
        } else if (cmd === "rotate_right") {
          runRotate(90);
        } else if (cmd === "insert_blank") {
          runInsertBlank();
        } else if (cmd === "insert_file") {
          runInsertFileAt();
        }
      },
      tabMemory: () => tabMemory(splitPinnedTabId),
      drawings: () => Editor.annotationPayload(splitPinnedTabId),
      fitsPages: () => Editor.fitsPages(),
      exportDraft: () => (splitPinnedTabId ? Editor?.exportTabDraft?.(splitPinnedTabId) || null : null),
      importDraft: (tabId, snap) => {
        if (tabId && Editor?.importTabDraft) Editor.importTabDraft(tabId, snap);
      },
      setScrollRatio(ratio) {
        const el = $("reader-scroll");
        if (!el) return;
        const maxTop = Math.max(0, el.scrollHeight - el.clientHeight);
        state.splitSyncing = true;
        el.scrollTop = Math.round(maxTop * ratio);
        requestAnimationFrame(() => { state.splitSyncing = false; });
      },
      setTheme(mode) {
        if (Anim && mode) {
          Anim.applyTheme(mode);
          syncThemeControls();
        }
      },
    };
    window.parent?.__foldpdfSplitHost?.hostPagePanel?.(pagePanel);
    Promise.all([refreshSystemInfo(), syncServerState(true)]);
  } else {
    sendHeartbeat();
    setInterval(sendHeartbeat, 3000);
    const start = async () => {
      const split = BOOT.handoff ? await receiveTabs() : null;
      await syncServerState(true);
      if (split) await showSplit(split);
    };
    started = start();
    refreshSystemInfo();  // Looks at every font of the computer, so the page does not wait for it.
    window.addEventListener("focus", () => syncWindows(true));
    if (Anim) Anim.dismissSplashWhenReady(started);
    setInterval(() => syncServerState(false), 450);
  }
})();
