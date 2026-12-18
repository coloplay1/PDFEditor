(() => {
  const BOOT = window.__FOLDPDF_BOOTSTRAP__ || {
    token: "",
    appName: "FoldPDF",
    version: "0.2.0",
    hasNativeDialogs: false,
  };
  const Anim = window.FoldAnimations;

  const state = {
    activeTab: "editor",
    leftTab: "thumbs",
    propsOpen: true,
    doc: { has_document: false, pages: [], bookmarks: [], page_count: 0, doc_name: "", dirty: false, can_undo: false, can_redo: false },
    mergeQueue: { count: 0, items: [], incoming_seq: 0 },
    currentUid: null,
    selectedUids: new Set(),
    zoom: 1.0,
    lastEventSeq: 0,
    mergeSortReverse: false,
    wmImageBase64: "",
    unprotectFile: null,
    pendingPasswordCallback: null,
  };

  const $ = (id) => document.getElementById(id);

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

  function toast(message, type = "info") {
    const stack = $("toast-stack");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  function setLoading(visible, message = "處理中，請稍候…") {
    $("loading-message").textContent = message;
    $("loading-overlay").classList.toggle("hidden", !visible);
  }

  async function apiGet(path) {
    const resp = await fetch(path, {
      headers: { "X-FoldPDF-Token": BOOT.token },
    });
    const data = await resp.json();
    if (!resp.ok) {
      const err = new Error(data.error || `請求失敗 (${resp.status})`);
      err.code = data.code;
      throw err;
    }
    return data;
  }

  async function apiPost(path, payload = {}) {
    const resp = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-FoldPDF-Token": BOOT.token,
      },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok) {
      const err = new Error(data.error || `請求失敗 (${resp.status})`);
      err.code = data.code;
      throw err;
    }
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
    const a = document.createElement("a");
    a.href = url;
    a.download = filename || "";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function handleExportResponse(res, boxEl, extraSummaryHtml = "", feedbackKind = "save", feedbackMsg = "已儲存完成") {
    if (res.cancelled) {
      toast("已取消儲存。");
      return;
    }
    if (res.saved_path) {
      toast(`已儲存至：${res.saved_path}`, "success");
    } else if (res.download_url) {
      triggerDownload(res.download_url, res.filename);
      toast(`已完成匯出：${res.filename}`, "success");
    }
    if (Anim && feedbackKind) {
      Anim.showFeedback(feedbackKind, feedbackMsg);
    }
    if (boxEl) {
      const where = res.saved_path
        ? `已儲存至：<code>${escapeHtml(res.saved_path)}</code>`
        : `<a href="${res.download_url}" download="${escapeHtml(res.filename)}">重新下載 ${escapeHtml(res.filename)}</a>`;
      boxEl.innerHTML = `${extraSummaryHtml}<div>${where}（${formatBytes(res.size_bytes)}）</div>`;
      boxEl.classList.remove("hidden");
    }
  }

  function syncThemeControls() {
    if (!Anim) return;
    const mode = Anim.getStoredThemeMode();
    const resolved = Anim.resolveTheme(mode);
    $("select-theme-mode").value = mode;
    $("ico-theme-moon").classList.toggle("hidden", resolved === "dark");
    $("ico-theme-sun").classList.toggle("hidden", resolved !== "dark");
    $("chk-reduced-motion").checked = Anim.isReducedMotion();
  }

  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll(".view").forEach((view) => {
      view.classList.toggle("active", view.id === `view-${tabName}`);
    });
  }

  function switchLeftTab(tabName) {
    state.leftTab = tabName;
    document.querySelectorAll("[data-left-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.leftTab === tabName);
    });
    $("thumb-list").classList.toggle("hidden", tabName !== "thumbs");
    $("bookmark-list").classList.toggle("hidden", tabName !== "bookmarks");
  }

  function setPropsPanelOpen(open) {
    state.propsOpen = Boolean(open);
    $("prop-panel").classList.toggle("collapsed", !state.propsOpen);
    $("btn-toggle-props").classList.toggle("is-active", state.propsOpen);
  }

  function askPassword(onSubmit) {
    state.pendingPasswordCallback = onSubmit;
    $("modal-password-input").value = "";
    $("password-modal").classList.remove("hidden");
    setTimeout(() => $("modal-password-input").focus(), 40);
  }

  function closePasswordModal() {
    $("password-modal").classList.add("hidden");
    state.pendingPasswordCallback = null;
  }

  // --- Document Rendering, Bookmarks & Page Management ---
  function pageRenderUrl(uid, scale, rotation) {
    return `/api/doc/page/${encodeURIComponent(uid)}/render?scale=${scale}&rot=${rotation}&token=${encodeURIComponent(BOOT.token)}`;
  }

  function applyDocState(docState, { animateOpen = false } = {}) {
    state.doc = docState;
    const validUids = new Set(docState.pages.map((p) => p.uid));
    state.selectedUids = new Set([...state.selectedUids].filter((u) => validUids.has(u)));
    if (!state.currentUid || !validUids.has(state.currentUid)) {
      state.currentUid = docState.pages.length ? docState.pages[0].uid : null;
    }

    const hasDoc = docState.has_document;
    $("btn-top-save").disabled = !hasDoc;
    $("btn-insert-file").disabled = !hasDoc;
    $("btn-insert-blank").disabled = !hasDoc;
    $("btn-select-all").disabled = !hasDoc;
    $("btn-clear-select").disabled = !hasDoc;
    $("btn-zoom-in").disabled = !hasDoc;
    $("btn-zoom-out").disabled = !hasDoc;
    $("zoom-slider").disabled = !hasDoc;
    $("btn-undo").disabled = !docState.can_undo;
    $("btn-redo").disabled = !docState.can_redo;

    const actionCount = state.selectedUids.size || (state.currentUid ? 1 : 0);
    const canAct = hasDoc && actionCount > 0;
    $("btn-rotate-left").disabled = !canAct;
    $("btn-rotate-right").disabled = !canAct;
    $("btn-delete-pages").disabled = !canAct || docState.page_count <= 1;
    $("prop-btn-rot-l").disabled = !canAct;
    $("prop-btn-rot-r").disabled = !canAct;
    $("prop-btn-blank").disabled = !hasDoc;
    $("prop-btn-extract-cur").disabled = !canAct;

    $("thumb-summary").textContent = String(docState.page_count);
    $("bookmark-summary").textContent = String((docState.bookmarks || []).length);
    $("tools-doc-name").textContent = hasDoc
      ? `${docState.doc_name}（共 ${docState.page_count} 頁）`
      : "尚未開啟文件（請先在「閱讀與整理」開啟 PDF）";

    $("editor-dropzone").classList.toggle("hidden", hasDoc);
    $("preview-canvas-wrap").classList.toggle("hidden", !hasDoc);
    $("status-page-nav").classList.toggle("hidden", !hasDoc);

    if (hasDoc) {
      const dirtyTag = docState.dirty ? " • 未儲存變更" : "";
      $("status-doc-info").textContent = `${docState.doc_name}（共 ${docState.page_count} 頁）${dirtyTag}`;
    } else {
      $("status-doc-info").textContent = "尚未開啟文件";
    }

    renderThumbnails();
    renderBookmarks();
    renderMainPreview(animateOpen);
    renderRightProperties();
  }

  function renderRightProperties() {
    const page = state.doc.pages.find((p) => p.uid === state.currentUid);
    if (!page) {
      $("prop-page-num").textContent = "—";
      $("prop-page-size").textContent = "—";
      $("prop-page-rot").textContent = "—";
      $("prop-selected-count").textContent = "0 頁";
      return;
    }
    $("prop-page-num").textContent = `第 ${page.page_number} / ${state.doc.page_count} 頁`;
    $("prop-page-size").textContent = `${Math.round(page.width)} × ${Math.round(page.height)} pt`;
    $("prop-page-rot").textContent = `${page.rotation}°`;
    $("prop-selected-count").textContent = `${state.selectedUids.size || 1} 頁`;
  }

  function renderBookmarks() {
    const list = $("bookmark-list");
    const bookmarks = state.doc.bookmarks || [];
    list.innerHTML = "";
    if (!state.doc.has_document) {
      list.innerHTML = '<div class="empty-hint">尚未開啟文件</div>';
      return;
    }
    if (!bookmarks.length) {
      list.innerHTML = '<div class="empty-hint">此文件無內建書籤（使用「資料夾批次合併」並勾選建立書籤後即可在此快速跳頁）</div>';
      return;
    }
    const curPage = state.doc.pages.find((p) => p.uid === state.currentUid);
    const curNum = curPage ? curPage.page_number : -1;

    bookmarks.forEach((bm) => {
      const btn = document.createElement("button");
      btn.className = "bookmark-item" + (bm.page_number === curNum ? " active" : "");
      btn.style.paddingLeft = `${12 + Math.min(3, bm.level || 0) * 12}px`;
      btn.innerHTML = `
        <span class="bookmark-title" title="${escapeHtml(bm.title)}">${escapeHtml(bm.title)}</span>
        <span class="bookmark-page">P.${bm.page_number}</span>
      `;
      btn.addEventListener("click", () => {
        const target = state.doc.pages[bm.page_number - 1];
        if (target) {
          state.currentUid = target.uid;
          applyDocState(state.doc);
        }
      });
      list.appendChild(btn);
    });
  }

  function renderThumbnails() {
    const list = $("thumb-list");
    list.innerHTML = "";
    if (!state.doc.pages.length) {
      list.innerHTML = '<div class="empty-hint">尚未開啟文件</div>';
      return;
    }

    let dragSrcUid = null;
    state.doc.pages.forEach((page) => {
      const item = document.createElement("div");
      item.className = "thumb-item" + (page.uid === state.currentUid ? " active" : "");
      item.draggable = true;
      item.dataset.uid = page.uid;

      const checked = state.selectedUids.has(page.uid) ? "checked" : "";
      const rotText = page.rotation ? ` • ${page.rotation}°` : "";
      const blankText = page.is_blank ? "（空白）" : "";
      item.innerHTML = `
        <div class="thumb-img-wrap">
          <img loading="lazy" src="${pageRenderUrl(page.uid, 0.4, page.rotation)}" alt="第 ${page.page_number} 頁" />
        </div>
        <div class="thumb-meta">
          <label>
            <input type="checkbox" class="thumb-check" ${checked} />
            <span>第 ${page.page_number} 頁${blankText}${rotText}</span>
          </label>
        </div>
      `;

      item.addEventListener("click", (ev) => {
        if (ev.target.classList.contains("thumb-check")) return;
        state.currentUid = page.uid;
        applyDocState(state.doc);
      });

      item.querySelector(".thumb-check").addEventListener("change", (ev) => {
        if (ev.target.checked) state.selectedUids.add(page.uid);
        else state.selectedUids.delete(page.uid);
        applyDocState(state.doc);
      });

      item.addEventListener("dragstart", (ev) => {
        dragSrcUid = page.uid;
        ev.dataTransfer.effectAllowed = "move";
        ev.dataTransfer.setData("text/plain", page.uid);
      });

      item.addEventListener("dragover", (ev) => {
        ev.preventDefault();
        item.classList.add("drag-over");
      });

      item.addEventListener("dragleave", () => item.classList.remove("drag-over"));

      item.addEventListener("drop", async (ev) => {
        ev.preventDefault();
        item.classList.remove("drag-over");
        const srcUid = dragSrcUid || ev.dataTransfer.getData("text/plain");
        if (!srcUid || srcUid === page.uid) return;
        const order = state.doc.pages.map((p) => p.uid);
        const fromIdx = order.indexOf(srcUid);
        const toIdx = order.indexOf(page.uid);
        if (fromIdx < 0 || toIdx < 0) return;
        order.splice(fromIdx, 1);
        order.splice(toIdx, 0, srcUid);
        try {
          const res = await apiPost("/api/doc/reorder", { ordered_uids: order });
          applyDocState(res.document);
          toast("已更新頁面順序。", "success");
        } catch (err) {
          toast(err.message, "error");
        }
      });

      list.appendChild(item);
    });
  }

  function renderMainPreview(animateOpen = false) {
    const page = state.doc.pages.find((p) => p.uid === state.currentUid);
    const pct = Math.round(state.zoom * 100);
    $("zoom-label").textContent = `${pct}%`;
    $("zoom-slider").value = String(pct);
    if (!page) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const renderScale = Math.min(3.0, Math.max(0.6, state.zoom * 1.25 * dpr));
    const img = $("preview-image");
    const url = pageRenderUrl(page.uid, renderScale, page.rotation);
    img.dataset.retry = "0";
    img.onerror = async () => {
      if (img.dataset.retry === "0") {
        img.dataset.retry = "1";
        img.src = `${url}&r=${Date.now()}`;
        return;
      }
      try {
        const resp = await fetch(url);
        const txt = await resp.text();
        toast(`頁面預覽載入失敗 (${resp.status})：${txt.slice(0, 140)}`, "error");
      } catch {
        toast("頁面預覽載入失敗，請檢查本機日誌。", "error");
      }
    };
    img.src = url;
    img.style.width = `${Math.round(page.width * state.zoom)}px`;
    img.style.height = "auto";
    $("page-indicator").textContent = `第 ${page.page_number} / ${state.doc.page_count} 頁`;
    $("btn-prev-page").disabled = page.page_number <= 1;
    $("btn-next-page").disabled = page.page_number >= state.doc.page_count;
    if (animateOpen && Anim) {
      Anim.animateSheetUnfold($("preview-canvas-wrap"));
    }
  }

  function getTargetUids() {
    if (state.selectedUids.size > 0) return [...state.selectedUids];
    return state.currentUid ? [state.currentUid] : [];
  }

  function getTargetPageNumbersSpec() {
    const uids = new Set(getTargetUids());
    return state.doc.pages
      .filter((p) => uids.has(p.uid))
      .map((p) => p.page_number)
      .join(", ");
  }

  async function openUploadedFile(file, password = "") {
    setLoading(true, `正在開啟 ${file.name}…`);
    try {
      const b64 = await fileToBase64(file);
      const res = await apiPost("/api/doc/open", {
        filename: file.name,
        data_base64: b64,
        password,
      });
      state.selectedUids.clear();
      state.currentUid = null;
      applyDocState(res.document, { animateOpen: true });
      switchTab("editor");
      if (Anim) Anim.showFeedback("open", `已展開 ${res.document.doc_name}`);
    } catch (err) {
      if (err.code === "PASSWORD_REQUIRED") {
        setLoading(false);
        askPassword((pw) => openUploadedFile(file, pw));
        return;
      }
      toast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  async function openNativeOrBrowserFile() {
    if (BOOT.hasNativeDialogs) {
      try {
        const res = await apiPost("/api/dialogs/pick_open_pdf");
        if (!res.cancelled && res.document) {
          state.selectedUids.clear();
          state.currentUid = null;
          applyDocState(res.document, { animateOpen: true });
          switchTab("editor");
          if (Anim) Anim.showFeedback("open", `已展開 ${res.document.doc_name}`);
        }
      } catch (err) {
        toast(err.message, "error");
      }
    } else {
      $("input-open-pdf").value = "";
      $("input-open-pdf").click();
    }
  }

  // --- Merge Queue UI ---
  function applyMergeQueue(qState) {
    state.mergeQueue = qState;
    const badge = $("merge-count-badge");
    badge.textContent = String(qState.count);
    badge.classList.toggle("hidden", qState.count === 0);

    const list = $("merge-list");
    list.innerHTML = "";
    if (!qState.items.length) {
      list.innerHTML = '<div class="empty-hint">合併清單目前為空，請加入要合併的 PDF、圖片或 Office 檔案。</div>';
      return;
    }

    let dragId = null;
    qState.items.forEach((item, index) => {
      const row = document.createElement("div");
      row.className = "merge-row";
      row.draggable = true;
      row.dataset.id = item.id;

      const kindLabel = item.kind === "pdf" ? "PDF" : item.kind === "image" ? "圖片" : "Office";
      const pageLabel = item.pages != null ? `${item.pages} 頁` : item.kind === "office" ? "合併時自動轉 PDF" : "需密碼或自動偵測";

      row.innerHTML = `
        <span class="merge-index">${index + 1}</span>
        <span class="kind-tag kind-${item.kind}">${kindLabel}</span>
        <div class="merge-info">
          <div class="merge-name" title="${escapeHtml(item.path)}">${escapeHtml(item.name)}</div>
          <div class="merge-sub">${pageLabel} • ${formatBytes(item.size_bytes)}</div>
        </div>
        <div class="btn-row">
          <button class="btn btn-xs btn-up" ${index === 0 ? "disabled" : ""}>↑</button>
          <button class="btn btn-xs btn-down" ${index === qState.items.length - 1 ? "disabled" : ""}>↓</button>
          <button class="btn btn-xs btn-danger-text btn-del">移除</button>
        </div>
      `;

      row.querySelector(".btn-up").addEventListener("click", () => moveMergeItem(index, index - 1));
      row.querySelector(".btn-down").addEventListener("click", () => moveMergeItem(index, index + 1));
      row.querySelector(".btn-del").addEventListener("click", async () => {
        const res = await apiPost("/api/merge/remove", { id: item.id });
        applyMergeQueue(res.merge_queue);
      });

      row.addEventListener("dragstart", (ev) => {
        dragId = item.id;
        ev.dataTransfer.setData("text/plain", item.id);
      });
      row.addEventListener("dragover", (ev) => {
        ev.preventDefault();
        row.classList.add("drag-over");
      });
      row.addEventListener("dragleave", () => row.classList.remove("drag-over"));
      row.addEventListener("drop", async (ev) => {
        ev.preventDefault();
        row.classList.remove("drag-over");
        const srcId = dragId || ev.dataTransfer.getData("text/plain");
        if (!srcId || srcId === item.id) return;
        const ids = state.mergeQueue.items.map((x) => x.id);
        const from = ids.indexOf(srcId);
        const to = ids.indexOf(item.id);
        if (from < 0 || to < 0) return;
        ids.splice(from, 1);
        ids.splice(to, 0, srcId);
        const res = await apiPost("/api/merge/reorder", { ordered_ids: ids });
        applyMergeQueue(res.merge_queue);
      });

      list.appendChild(row);
    });
  }

  async function moveMergeItem(from, to) {
    const ids = state.mergeQueue.items.map((x) => x.id);
    if (to < 0 || to >= ids.length) return;
    const [moved] = ids.splice(from, 1);
    ids.splice(to, 0, moved);
    const res = await apiPost("/api/merge/reorder", { ordered_ids: ids });
    applyMergeQueue(res.merge_queue);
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
      if (added > 0) toast(`已加入 ${added} 個檔案到合併清單。`, "success");
    } finally {
      setLoading(false);
    }
  }

  // --- System Info & Shell Integration ---
  async function refreshSystemInfo() {
    try {
      const info = await apiGet("/api/info");
      $("app-version").textContent = `v${info.version}`;
      $("info-ver").textContent = `${info.app_name} v${info.version}`;
      $("info-font").textContent = info.font_info || "預設";
      $("info-msoffice").textContent = info.office.ms_office_available
        ? "已偵測到本機 Microsoft Office"
        : "未偵測到（Windows 裝有 Office 時自動啟用）";
      $("info-libreoffice").textContent = info.office.libreoffice_available
        ? `可用（${info.office.libreoffice_path}）`
        : "未安裝";

      const sh = info.shell_integration;
      $("shell-note").textContent = sh.note || "";
      $("status-sendto").textContent = sh.supported
        ? sh.sendto_installed ? "狀態：已啟用" : "狀態：尚未啟用"
        : "狀態：非 Windows 環境";
      $("status-ctx").textContent = sh.supported
        ? sh.context_menu_installed ? "狀態：已啟用" : "狀態：尚未啟用"
        : "狀態：非 Windows 環境";
      ["btn-install-sendto", "btn-uninstall-sendto", "btn-install-ctx", "btn-uninstall-ctx"].forEach((id) => {
        $(id).disabled = !sh.supported;
      });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function syncServerState(initial = false) {
    try {
      const data = await apiGet("/api/state");
      if (initial) {
        applyDocState(data.document, { animateOpen: data.document.has_document });
        applyMergeQueue(data.merge_queue);
        if (data.event && data.event.seq) state.lastEventSeq = data.event.seq;
        if (!data.document.has_document && data.merge_queue.count > 0) {
          switchTab("merge");
        }
        return;
      }

      if (data.event && data.event.seq && data.event.seq > state.lastEventSeq) {
        state.lastEventSeq = data.event.seq;
        applyDocState(data.document, { animateOpen: data.event.kind === "open" });
        applyMergeQueue(data.merge_queue);
        if (data.event.kind === "merge") {
          switchTab("merge");
          if (Anim) Anim.showFeedback("merge", `已匯入檔案（共 ${data.merge_queue.count} 項）`);
        } else if (data.event.kind === "open") {
          switchTab("editor");
          if (Anim) Anim.showFeedback("open", `已展開 ${data.document.doc_name}`);
        }
      }
    } catch {
      // Ignore transient poll errors
    }
  }

  async function runRotate(delta) {
    try {
      const res = await apiPost("/api/doc/rotate", { uids: getTargetUids(), delta });
      applyDocState(res.document);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function runInsertBlank() {
    const curIdx = state.doc.pages.findIndex((p) => p.uid === state.currentUid);
    const atIdx = curIdx >= 0 ? curIdx + 1 : state.doc.pages.length;
    try {
      const res = await apiPost("/api/doc/insert_blank", { at_index: atIdx, preset: "match" });
      applyDocState(res.document);
      toast("已插入空白頁。", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function bindEvents() {
    // Theme & Reduced Motion controls
    $("btn-theme-toggle").addEventListener("click", () => {
      if (!Anim) return;
      const cur = Anim.resolveTheme(Anim.getStoredThemeMode());
      Anim.applyTheme(cur === "dark" ? "light" : "dark");
      syncThemeControls();
    });
    $("select-theme-mode").addEventListener("change", (ev) => {
      if (!Anim) return;
      Anim.applyTheme(ev.target.value);
      syncThemeControls();
    });
    $("chk-reduced-motion").addEventListener("change", (ev) => {
      if (!Anim) return;
      Anim.applyReducedMotion(ev.target.checked);
      toast(ev.target.checked ? "已啟用減少動態效果。" : "已恢復標準品牌動態效果。");
    });
    $("btn-replay-splash").addEventListener("click", () => {
      if (Anim) Anim.replaySplashPreview();
    });

    // Main tabs & Left sidebar tabs & Right panel collapse
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    document.querySelectorAll("[data-left-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchLeftTab(btn.dataset.leftTab));
    });
    $("btn-toggle-props").addEventListener("click", () => setPropsPanelOpen(!state.propsOpen));
    $("btn-close-props").addEventListener("click", () => setPropsPanelOpen(false));

    // Quick jump buttons in right properties panel
    document.querySelectorAll("[data-jump-tool]").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchTab("tools");
        const target = btn.dataset.jumpTool;
        document.querySelectorAll(".tool-nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tool === target));
        document.querySelectorAll(".tool-panel").forEach((p) => p.classList.toggle("active", p.id === `tool-${target}`));
      });
    });

    // Top & empty open / save
    $("btn-top-open").addEventListener("click", openNativeOrBrowserFile);
    $("btn-empty-open").addEventListener("click", openNativeOrBrowserFile);
    $("btn-empty-goto-merge").addEventListener("click", () => switchTab("merge"));

    $("input-open-pdf").addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      if (f) openUploadedFile(f);
    });

    $("btn-top-save").addEventListener("click", async () => {
      setLoading(true, "正在組裝並儲存 PDF…");
      try {
        const res = await apiPost("/api/doc/save", {
          filename: state.doc.doc_name || "FoldPDF_輸出.pdf",
          use_dialog: BOOT.hasNativeDialogs,
        });
        handleExportResponse(res, null, "", "save", "PDF 儲存完成");
        if (res.document) applyDocState(res.document);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Editor dropzone
    const stage = $("preview-stage");
    stage.addEventListener("dragover", (ev) => {
      if (ev.dataTransfer.types.includes("Files")) {
        ev.preventDefault();
        stage.classList.add("drag-active");
      }
    });
    stage.addEventListener("dragleave", () => stage.classList.remove("drag-active"));
    stage.addEventListener("drop", (ev) => {
      stage.classList.remove("drag-active");
      if (!ev.dataTransfer.files || !ev.dataTransfer.files.length) return;
      ev.preventDefault();
      if (ev.dataTransfer.files.length > 1) {
        switchTab("merge");
        uploadFilesToMergeQueue(ev.dataTransfer.files);
      } else {
        openUploadedFile(ev.dataTransfer.files[0]);
      }
    });

    // Editor toolbar & right panel actions
    $("btn-insert-file").addEventListener("click", () => {
      $("input-insert-file").value = "";
      $("input-insert-file").click();
    });
    $("input-insert-file").addEventListener("change", async (ev) => {
      const f = ev.target.files[0];
      if (!f) return;
      const curIdx = state.doc.pages.findIndex((p) => p.uid === state.currentUid);
      const atIdx = curIdx >= 0 ? curIdx + 1 : state.doc.pages.length;
      setLoading(true, `正在插入 ${f.name}…`);
      try {
        const b64 = await fileToBase64(f);
        const res = await apiPost("/api/doc/insert", { filename: f.name, data_base64: b64, at_index: atIdx });
        applyDocState(res.document);
        if (Anim) Anim.showFeedback("merge", `已插入 ${f.name}`);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    $("btn-insert-blank").addEventListener("click", runInsertBlank);
    $("prop-btn-blank").addEventListener("click", runInsertBlank);
    $("btn-rotate-left").addEventListener("click", () => runRotate(270));
    $("prop-btn-rot-l").addEventListener("click", () => runRotate(270));
    $("btn-rotate-right").addEventListener("click", () => runRotate(90));
    $("prop-btn-rot-r").addEventListener("click", () => runRotate(90));

    $("prop-btn-extract-cur").addEventListener("click", async () => {
      const spec = getTargetPageNumbersSpec();
      if (!spec) return;
      setLoading(true, "正在抽取選取頁面…");
      try {
        const res = await apiPost("/api/tools/split_extract", {
          ranges: spec,
          use_dialog: BOOT.hasNativeDialogs,
        });
        handleExportResponse(res, null, "", "split", `已抽取第 ${spec} 頁`);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    $("btn-delete-pages").addEventListener("click", async () => {
      try {
        const res = await apiPost("/api/doc/delete", { uids: getTargetUids() });
        state.selectedUids.clear();
        applyDocState(res.document);
        toast("已刪除選取頁面（可按「復原」還原）。", "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("btn-undo").addEventListener("click", async () => {
      const res = await apiPost("/api/doc/undo");
      applyDocState(res.document);
    });
    $("btn-redo").addEventListener("click", async () => {
      const res = await apiPost("/api/doc/redo");
      applyDocState(res.document);
    });
    $("btn-select-all").addEventListener("click", () => {
      state.doc.pages.forEach((p) => state.selectedUids.add(p.uid));
      applyDocState(state.doc);
    });
    $("btn-clear-select").addEventListener("click", () => {
      state.selectedUids.clear();
      applyDocState(state.doc);
    });

    $("btn-zoom-in").addEventListener("click", () => {
      state.zoom = Math.min(2.2, +(state.zoom + 0.15).toFixed(2));
      renderMainPreview();
    });
    $("btn-zoom-out").addEventListener("click", () => {
      state.zoom = Math.max(0.5, +(state.zoom - 0.15).toFixed(2));
      renderMainPreview();
    });
    $("zoom-slider").addEventListener("input", (ev) => {
      state.zoom = Number(ev.target.value) / 100;
      renderMainPreview();
    });

    const stepPage = (delta) => {
      const idx = state.doc.pages.findIndex((p) => p.uid === state.currentUid);
      const next = idx + delta;
      if (next >= 0 && next < state.doc.pages.length) {
        state.currentUid = state.doc.pages[next].uid;
        applyDocState(state.doc);
      }
    };
    $("btn-prev-page").addEventListener("click", () => stepPage(-1));
    $("btn-next-page").addEventListener("click", () => stepPage(1));

    // Keyboard shortcuts
    document.addEventListener("keydown", (ev) => {
      if (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA") return;
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "z") {
        ev.preventDefault();
        if (!$("btn-undo").disabled) $("btn-undo").click();
      } else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "y") {
        ev.preventDefault();
        if (!$("btn-redo").disabled) $("btn-redo").click();
      } else if (state.activeTab === "editor" && state.doc.has_document) {
        if (ev.key === "ArrowLeft" || ev.key === "PageUp") stepPage(-1);
        else if (ev.key === "ArrowRight" || ev.key === "PageDown") stepPage(1);
      }
    });

    // Password modal
    $("btn-pw-cancel").addEventListener("click", closePasswordModal);
    $("btn-pw-submit").addEventListener("click", () => {
      const pw = $("modal-password-input").value;
      const cb = state.pendingPasswordCallback;
      closePasswordModal();
      if (cb) cb(pw);
    });
    $("modal-password-input").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") $("btn-pw-submit").click();
    });

    // Merge hub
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

    $("btn-merge-add-folder").addEventListener("click", async () => {
      if (BOOT.hasNativeDialogs) {
        const res = await apiPost("/api/dialogs/pick_merge_folder", { recursive: false });
        if (!res.cancelled && res.merge_queue) {
          applyMergeQueue(res.merge_queue);
          toast(`已匯入資料夾檔案，共 ${res.merge_queue.count} 項。`, "success");
        }
      } else {
        toast("瀏覽器模式請直接於檔案選擇器框選整個資料夾內的多個檔案（Ctrl+A）。");
        $("input-merge-files").value = "";
        $("input-merge-files").click();
      }
    });

    const mergeDrop = $("merge-dropzone");
    mergeDrop.addEventListener("dragover", (ev) => {
      ev.preventDefault();
      mergeDrop.classList.add("drag-active");
    });
    mergeDrop.addEventListener("dragleave", () => mergeDrop.classList.remove("drag-active"));
    mergeDrop.addEventListener("drop", (ev) => {
      ev.preventDefault();
      mergeDrop.classList.remove("drag-active");
      if (ev.dataTransfer.files && ev.dataTransfer.files.length) {
        uploadFilesToMergeQueue(ev.dataTransfer.files);
      }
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
      const res = await apiPost("/api/merge/clear");
      applyMergeQueue(res.merge_queue);
      $("merge-result-box").classList.add("hidden");
    });

    $("btn-merge-run").addEventListener("click", async () => {
      setLoading(true, "正在合併檔案（若含 Office 檔案將自動轉檔）…");
      try {
        const res = await apiPost("/api/merge/execute", {
          filename: $("merge-filename").value.trim() || "FoldPDF_合併結果.pdf",
          image_page_mode: $("merge-image-mode").value,
          add_bookmarks: $("merge-add-bookmarks").checked,
          open_after_merge: $("merge-open-after").checked,
          skip_errors: $("merge-skip-errors").checked,
          use_dialog: BOOT.hasNativeDialogs,
        });
        const extra = res.summary ? `<div><strong>合併完成：</strong>共 ${res.summary.total_pages} 頁</div>` : "";
        handleExportResponse(res, $("merge-result-box"), extra, "merge", `已合併完成（共 ${res.summary ? res.summary.total_pages : ""} 頁）`);
        if (res.document) {
          state.selectedUids.clear();
          state.currentUid = null;
          applyDocState(res.document, { animateOpen: true });
        }
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Tools navigation
    document.querySelectorAll(".tool-nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tool-nav-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".tool-panel").forEach((p) => {
          p.classList.toggle("active", p.id === `tool-${btn.dataset.tool}`);
        });
        $("tools-result-box").classList.add("hidden");
      });
    });

    // Tool: Split
    $("btn-run-extract").addEventListener("click", async () => {
      setLoading(true, "正在抽取頁面…");
      try {
        const res = await apiPost("/api/tools/split_extract", {
          ranges: $("split-ranges").value,
          use_dialog: BOOT.hasNativeDialogs,
        });
        handleExportResponse(res, $("tools-result-box"), `<div>已抽取 ${res.summary.page_count} 頁。</div>`, "split", `已抽取 ${res.summary.page_count} 頁`);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    $("btn-run-split-n").addEventListener("click", async () => {
      setLoading(true, "正在批次拆分並打包 ZIP…");
      try {
        const res = await apiPost("/api/tools/split_every_n", {
          every_n: Number($("split-every-n").value || 1),
          use_dialog: BOOT.hasNativeDialogs,
        });
        handleExportResponse(res, $("tools-result-box"), `<div>已拆分為 ${res.summary.count} 份 PDF 檔案。</div>`, "split", `已拆分為 ${res.summary.count} 份 PDF`);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Tool: Watermark
    document.querySelectorAll('input[name="wm-type"]').forEach((r) => {
      r.addEventListener("change", () => {
        const isImg = document.querySelector('input[name="wm-type"]:checked').value === "image";
        $("wm-text-fields").classList.toggle("hidden", isImg);
        $("wm-image-fields").classList.toggle("hidden", !isImg);
      });
    });
    $("btn-pick-wm-image").addEventListener("click", () => {
      $("input-wm-image").value = "";
      $("input-wm-image").click();
    });
    $("input-wm-image").addEventListener("change", async (ev) => {
      const f = ev.target.files[0];
      if (!f) return;
      state.wmImageBase64 = await fileToBase64(f);
      $("wm-image-label").textContent = f.name;
    });
    $("btn-run-watermark").addEventListener("click", async () => {
      const isImg = document.querySelector('input[name="wm-type"]:checked').value === "image";
      setLoading(true, "正在套用浮水印…");
      try {
        const payload = {
          text: isImg ? "" : $("wm-text").value,
          image_base64: isImg ? state.wmImageBase64 : "",
          font_size: Number($("wm-fontsize").value || 36),
          color: $("wm-color").value,
          angle: Number(isImg ? $("wm-img-angle").value : $("wm-angle").value),
          image_scale: Number($("wm-img-scale").value || 0.35),
          opacity: Number($("wm-opacity").value || 0.22),
          ranges: $("wm-ranges").value,
          tiled: $("wm-tiled").checked,
          apply_to_session: $("wm-apply-session").checked,
          use_dialog: BOOT.hasNativeDialogs,
        };
        const res = await apiPost("/api/tools/watermark", payload);
        if (res.document) applyDocState(res.document);
        handleExportResponse(res, $("tools-result-box"), "<div>浮水印套用完成。</div>", "save", "浮水印套用完成");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Tool: Header & Footer
    document.querySelectorAll("[data-hf-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("hf-fc").value = btn.dataset.hfPreset;
      });
    });
    $("btn-run-hf").addEventListener("click", async () => {
      setLoading(true, "正在加入頁碼與頁首頁尾…");
      try {
        const res = await apiPost("/api/tools/header_footer", {
          header_left: $("hf-hl").value,
          header_center: $("hf-hc").value,
          header_right: $("hf-hr").value,
          footer_left: $("hf-fl").value,
          footer_center: $("hf-fc").value,
          footer_right: $("hf-fr").value,
          start_number: Number($("hf-start").value || 1),
          font_size: Number($("hf-size").value || 10),
          margin_pt: Number($("hf-margin").value || 28),
          apply_to_session: $("hf-apply-session").checked,
          use_dialog: BOOT.hasNativeDialogs,
        });
        if (res.document) applyDocState(res.document);
        handleExportResponse(res, $("tools-result-box"), "<div>頁碼與頁首頁尾套用完成。</div>", "save", "頁碼與頁首頁尾完成");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Tool: Compress
    $("btn-run-compress").addEventListener("click", async () => {
      const level = document.querySelector('input[name="cmp-level"]:checked').value;
      setLoading(true, "正在壓縮最佳化 PDF…");
      try {
        const res = await apiPost("/api/tools/compress", { level, use_dialog: BOOT.hasNativeDialogs });
        const s = res.summary;
        const extra = `<div><strong>壓縮完成：</strong>${formatBytes(s.original_bytes)} → ${formatBytes(s.compressed_bytes)}（節省 ${s.saved_percent}%）</div>`;
        handleExportResponse(res, $("tools-result-box"), extra, "save", `壓縮完成（節省 ${s.saved_percent}%）`);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Tool: Security
    $("btn-run-protect").addEventListener("click", async () => {
      setLoading(true, "正在進行 AES-256 加密…");
      try {
        const res = await apiPost("/api/tools/protect", {
          user_password: $("sec-user-pw").value,
          owner_password: $("sec-owner-pw").value,
          allow_print: $("sec-allow-print").checked,
          allow_copy: $("sec-allow-copy").checked,
          allow_modify: $("sec-allow-modify").checked,
          use_dialog: BOOT.hasNativeDialogs,
        });
        handleExportResponse(res, $("tools-result-box"), "<div>已完成 AES-256 密碼保護。</div>", "save", "AES-256 加密完成");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    $("btn-pick-unprotect-file").addEventListener("click", () => {
      $("input-unprotect-pdf").value = "";
      $("input-unprotect-pdf").click();
    });
    $("input-unprotect-pdf").addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      state.unprotectFile = f || null;
      $("unprotect-file-label").textContent = f ? f.name : "使用目前開啟的文件";
    });
    $("btn-run-unprotect").addEventListener("click", async () => {
      setLoading(true, "正在解除密碼保護…");
      try {
        const payload = {
          password: $("sec-unlock-pw").value,
          use_dialog: BOOT.hasNativeDialogs,
        };
        if (state.unprotectFile) {
          payload.filename = state.unprotectFile.name;
          payload.data_base64 = await fileToBase64(state.unprotectFile);
        }
        const res = await apiPost("/api/tools/unprotect", payload);
        handleExportResponse(res, $("tools-result-box"), "<div>已成功解除密碼保護。</div>", "save", "已解除密碼保護");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Tool: PDF to Images
    $("btn-run-to-images").addEventListener("click", async () => {
      setLoading(true, "正在將 PDF 轉換為圖片…");
      try {
        const res = await apiPost("/api/tools/to_images", {
          format: $("img-format").value,
          dpi: Number($("img-dpi").value || 150),
          ranges: $("img-ranges").value,
          use_dialog: BOOT.hasNativeDialogs,
        });
        handleExportResponse(res, $("tools-result-box"), `<div>已匯出 ${res.summary.count} 張圖片。</div>`, "save", `已匯出 ${res.summary.count} 張圖片`);
      } catch (err) {
        toast(err.message, "error");
      } finally {
        setLoading(false);
      }
    });

    // Settings: Shell integration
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
  }

  bindEvents();
  syncThemeControls();
  const initPromise = Promise.all([refreshSystemInfo(), syncServerState(true)]);
  if (Anim) Anim.dismissSplashWhenReady(initPromise);
  setInterval(() => syncServerState(false), 1200);
})();
