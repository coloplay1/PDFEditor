/* FoldPDF Phase 2 & 3 Interactive Canvas Editor, Stamp/Signature, Light Text Edit, Forms, Redaction & OCR */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const MODE_META = {
    highlight: { pill: "螢光筆", hint: "在 PDF 文字上拖曳即可加上螢光標記" },
    underline: { pill: "底線", hint: "在 PDF 文字下方拖曳即可加上底線" },
    rect: { pill: "框選方框", hint: "在頁面上拖曳即可繪製框線" },
    ink: { pill: "手繪塗鴉", hint: "按住滑鼠在頁面上自由手繪" },
    textbox: { pill: "文字方塊", hint: "點擊頁面任意處輸入文字方塊，可拖曳移動與縮放" },
    note: { pill: "便利貼", hint: "點擊頁面任意處加入便利貼，可拖曳移動與縮放" },
    stamp: { pill: "蓋章模式", hint: "點擊 PDF 頁面任意位置蓋上印章，放置後可拖曳與調整大小" },
    signature: { pill: "放置簽名", hint: "點擊 PDF 頁面任意位置放上手寫簽名，放置後可拖曳與調整大小" },
    image: { pill: "插入圖片", hint: "點擊 PDF 頁面任意位置放上圖片，放置後可拖曳與調整大小" },
    text_edit: { pill: "輕度改字", hint: "點擊藍色虛線文字區塊即可遮蓋並改字，或在空白處拖曳框選自訂區域" },
    redact: { pill: "敏感資料塗黑", hint: "拖曳框選要永久塗黑的敏感區域，或於右側輸入關鍵字自動標記" },
  };

  const TYPE_LABELS = {
    highlight: "螢光筆",
    underline: "底線",
    rect: "框選",
    ink: "手繪塗鴉",
    textbox: "文字方塊",
    note: "便利貼",
    stamp: "公司章／職章",
    signature: "手寫簽名",
    image: "圖片",
    text_edit: "輕度改字",
    redact: "永久塗黑",
  };

  const SIG_STORAGE_KEY = "foldpdf_saved_signatures_v1";

  let host = null; // Supplied by app.js via init(ctx)

  const ed = {
    mode: null, // null | highlight | underline | rect | ink | textbox | note | stamp | signature | image | text_edit | redact
    drafts: [], // annotation + text_edit items
    redactions: [], // redaction items
    selectedId: null,
    pendingImageDataUrl: null,
    pendingImageAspect: 2.0,
    pendingImageKind: "stamp",
    pendingImageLabel: "印章",
    textBlocksByUid: new Map(),
    loadingTextUids: new Set(),
    formFields: [],
    activeFormHighlight: null, // { page_index, nx, ny, nw, nh }
    pageElements: new Map(), // uid -> { el, pageIndex, pageInfo }
    textModalCallback: null,
    sigColor: "#111827",
    sigHasInk: false,
  };

  function uidShort() {
    return "d_" + Math.random().toString(36).slice(2, 10);
  }

  function escapeHtml(s) {
    return String(s || "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function getDocPages() {
    return (host && host.getDoc && host.getDoc().pages) || [];
  }

  function hasDoc() {
    return Boolean(host && host.getDoc && host.getDoc().has_document);
  }

  // --- Stamp Generator (High-DPI Transparent PNG on Offscreen Canvas) ---
  function generateStampPng(text, color, shape, includeDate) {
    const label = (text || "已核准").trim();
    const ink = color || "#C81E1E";
    const today = new Date();
    const dateStr = `${today.getFullYear()}/${String(today.getMonth() + 1).padStart(2, "0")}/${String(today.getDate()).padStart(2, "0")}`;

    const canvas = document.createElement("canvas");
    if (shape === "round") {
      canvas.width = 320;
      canvas.height = 320;
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, 320, 320);
      ctx.strokeStyle = ink;
      ctx.fillStyle = ink;
      ctx.lineWidth = 10;
      ctx.beginPath();
      ctx.arc(160, 160, 142, 0, Math.PI * 2);
      ctx.stroke();
      ctx.lineWidth = 3.5;
      ctx.beginPath();
      ctx.arc(160, 160, 128, 0, Math.PI * 2);
      ctx.stroke();

      const fs = label.length <= 3 ? 52 : label.length <= 5 ? 38 : 28;
      ctx.font = `700 ${fs}px "Microsoft JhengHei", "Noto Sans TC", sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      if (includeDate) {
        ctx.fillText(label, 160, 134, 230);
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.moveTo(64, 174);
        ctx.lineTo(256, 174);
        ctx.stroke();
        ctx.font = '700 26px "Segoe UI", "Microsoft JhengHei", sans-serif';
        ctx.fillText(dateStr, 160, 206, 210);
      } else {
        ctx.fillText(label, 160, 162, 230);
      }
      return { dataUrl: canvas.toDataURL("image/png"), aspect: 1.0 };
    }

    canvas.width = 480;
    canvas.height = includeDate ? 210 : 160;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.strokeStyle = ink;
    ctx.fillStyle = ink;

    const r = 18;
    const drawRoundedRect = (x, y, rw, rh, rad) => {
      ctx.beginPath();
      ctx.moveTo(x + rad, y);
      ctx.lineTo(x + rw - rad, y);
      ctx.quadraticCurveTo(x + rw, y, x + rw, y + rad);
      ctx.lineTo(x + rw, y + rh - rad);
      ctx.quadraticCurveTo(x + rw, y + rh, x + rw - rad, y + rh);
      ctx.lineTo(x + rad, y + rh);
      ctx.quadraticCurveTo(x, y + rh, x, y + rh - rad);
      ctx.lineTo(x, y + rad);
      ctx.quadraticCurveTo(x, y, x + rad, y);
      ctx.closePath();
      ctx.stroke();
    };

    ctx.lineWidth = 10;
    drawRoundedRect(10, 10, w - 20, h - 20, r);
    ctx.lineWidth = 3;
    drawRoundedRect(22, 22, w - 44, h - 44, 10);

    const fs = label.length <= 3 ? 68 : label.length <= 6 ? 48 : 34;
    ctx.font = `700 ${fs}px "Microsoft JhengHei", "Noto Sans TC", sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    if (includeDate) {
      ctx.fillText(label, w / 2, h * 0.41, w - 76);
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(46, h * 0.65);
      ctx.lineTo(w - 46, h * 0.65);
      ctx.stroke();
      ctx.font = '700 28px "Segoe UI", "Microsoft JhengHei", sans-serif';
      ctx.fillText(dateStr, w / 2, h * 0.80, w - 76);
    } else {
      ctx.fillText(label, w / 2, h * 0.52, w - 76);
    }
    return { dataUrl: canvas.toDataURL("image/png"), aspect: w / h };
  }

  // --- Saved Signatures (localStorage) ---
  function loadSavedSignatures() {
    try {
      const raw = localStorage.getItem(SIG_STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveSignatureLocally(dataUrl, aspect) {
    const list = loadSavedSignatures();
    list.unshift({ id: uidShort(), dataUrl, aspect: aspect || 2.5 });
    const trimmed = list.slice(0, 4);
    try {
      localStorage.setItem(SIG_STORAGE_KEY, JSON.stringify(trimmed));
    } catch {
      // ignore quota
    }
    renderSavedSignatures();
  }

  function renderSavedSignatures() {
    const box = $("saved-sig-list");
    if (!box) return;
    const list = loadSavedSignatures();
    box.innerHTML = "";
    if (!list.length) return;
    list.forEach((sig) => {
      const row = document.createElement("div");
      row.className = "saved-sig-item";
      row.title = "點擊使用此簽名放置到 PDF 頁面";
      row.innerHTML = `
        <img src="${sig.dataUrl}" alt="常用簽名" />
        <span class="muted" style="font-size:11px; margin-left:auto;">點擊蓋用</span>
        <button type="button" class="btn btn-xs btn-ghost btn-danger-text btn-del-sig" title="刪除簽名">✕</button>
      `;
      row.addEventListener("click", (ev) => {
        if (ev.target.classList.contains("btn-del-sig")) return;
        armImagePlacement("signature", sig.dataUrl, sig.aspect || 2.4, "手寫簽名");
      });
      row.querySelector(".btn-del-sig").addEventListener("click", (ev) => {
        ev.stopPropagation();
        const next = loadSavedSignatures().filter((x) => x.id !== sig.id);
        localStorage.setItem(SIG_STORAGE_KEY, JSON.stringify(next));
        renderSavedSignatures();
      });
      box.appendChild(row);
    });
  }

  function armImagePlacement(kind, dataUrl, aspect, label) {
    if (!hasDoc()) {
      host.toast("請先開啟一份 PDF 文件。", "error");
      return;
    }
    ed.pendingImageKind = kind;
    ed.pendingImageDataUrl = dataUrl;
    ed.pendingImageAspect = aspect || 2.0;
    ed.pendingImageLabel = label || TYPE_LABELS[kind] || "圖片";
    setMode(kind);
    host.toast(`已備妥「${ed.pendingImageLabel}」，請直接點擊中央 PDF 頁面放置。`, "success");
  }

  // --- Mode & Floating Bar Management ---
  function setMode(mode) {
    if (mode && !hasDoc()) {
      host.toast("請先開啟一份 PDF 文件再使用此工具。", "error");
      return;
    }
    ed.mode = mode || null;
    if (ed.mode && host.ensureReaderView) {
      host.ensureReaderView();
    }
    document.querySelectorAll("#ann-tool-grid .tool-chip[data-canvas-tool]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.canvasTool === ed.mode);
    });

    // Sensible default color when switching annotation tools
    const colInput = $("ann-color");
    if (colInput) {
      if (ed.mode === "highlight") colInput.value = "#FDE047";
      else if (ed.mode === "underline" || ed.mode === "ink") colInput.value = "#E11D48";
      else if (ed.mode === "rect") colInput.value = "#00695F";
      else if (ed.mode === "textbox") colInput.value = "#202124";
      else if (ed.mode === "note") colInput.value = "#FEF08A";
    }

    if (ed.mode === "text_edit") {
      ensureTextBlocksLoadedForRenderedPages();
    }
    updateFloatingBar();
    refreshAllPageOverlays();
  }

  function updateFloatingBar() {
    const bar = $("editor-floating-bar");
    if (!bar) return;
    const isRedact = ed.mode === "redact" || (ed.mode === null && ed.redactions.length > 0 && ed.drafts.length === 0);
    const activeItems = isRedact ? ed.redactions : ed.drafts;
    const showBar = Boolean(ed.mode) || ed.drafts.length > 0 || ed.redactions.length > 0;

    bar.classList.toggle("hidden", !showBar);
    bar.classList.toggle("mode-redact", isRedact);

    const meta = MODE_META[ed.mode] || (isRedact ? MODE_META.redact : { pill: "批註暫存", hint: "尚有未套用的批註項目" });
    $("editor-mode-pill").textContent = meta.pill;
    $("editor-mode-hint").textContent = meta.hint;

    const badge = $("editor-pending-badge");
    badge.textContent = isRedact ? `待塗黑：${ed.redactions.length} 處` : `待套用：${ed.drafts.length} 項`;
    badge.classList.toggle("hidden", activeItems.length === 0);

    $("btn-canvas-undo-draft").disabled = activeItems.length === 0;
    $("btn-canvas-clear-draft").disabled = activeItems.length === 0;
    const commitBtn = $("btn-canvas-commit");
    commitBtn.disabled = activeItems.length === 0;
    commitBtn.textContent = isRedact ? "永久執行塗黑" : "套用至 PDF 預覽";
    commitBtn.classList.toggle("btn-danger", isRedact);
    commitBtn.classList.toggle("btn-primary", !isRedact);

    updateDrawerLists();
  }

  function updateDrawerLists() {
    // 1. General annotations list
    const annItems = ed.drafts.filter((d) => d.type !== "text_edit");
    const annCount = $("ann-draft-count");
    if (annCount) annCount.textContent = String(annItems.length);
    const annBtn = $("btn-apply-annotations");
    if (annBtn) annBtn.disabled = ed.drafts.length === 0;
    renderDraftListBox($("ann-draft-list"), annItems, "選擇上方工具後，直接在中央 PDF 頁面上操作", (id) => removeDraftById(id));

    // 2. Text edits list
    const teItems = ed.drafts.filter((d) => d.type === "text_edit");
    const teCount = $("te-draft-count");
    if (teCount) teCount.textContent = String(teItems.length);
    const teBtn = $("btn-apply-text-edits");
    if (teBtn) teBtn.disabled = teItems.length === 0;
    renderDraftListBox($("te-draft-list"), teItems, "尚未新增文字修改項目", (id) => removeDraftById(id));

    // 3. Redactions list
    const redCount = $("redact-draft-count");
    if (redCount) redCount.textContent = String(ed.redactions.length);
    const redBtn = $("btn-apply-redactions");
    if (redBtn) redBtn.disabled = ed.redactions.length === 0;
    renderDraftListBox($("redact-draft-list"), ed.redactions, "尚未標記任何塗黑區域", (id) => removeRedactionById(id));
  }

  function renderDraftListBox(box, items, emptyMsg, onRemove) {
    if (!box) return;
    box.innerHTML = "";
    if (!items.length) {
      box.innerHTML = `<div class="empty-hint">${escapeHtml(emptyMsg)}</div>`;
      return;
    }
    items.forEach((item) => {
      const row = document.createElement("div");
      row.className = "draft-row";
      const label = item.summaryLabel || TYPE_LABELS[item.type] || item.type;
      const preview = item.text ? `：${item.text.slice(0, 18)}` : "";
      row.innerHTML = `
        <span class="draft-row-label" title="${escapeHtml(label + preview)}">第 ${item.page_index + 1} 頁 • ${escapeHtml(label + preview)}</span>
        <button type="button" class="btn btn-xs btn-ghost btn-danger-text" title="移除">✕</button>
      `;
      row.querySelector("button").addEventListener("click", () => onRemove(item.id));
      box.appendChild(row);
    });
  }

  function removeDraftById(id) {
    ed.drafts = ed.drafts.filter((x) => x.id !== id);
    if (ed.selectedId === id) ed.selectedId = null;
    updateFloatingBar();
    refreshAllPageOverlays();
  }

  function removeRedactionById(id) {
    ed.redactions = ed.redactions.filter((x) => x.id !== id);
    if (ed.selectedId === id) ed.selectedId = null;
    updateFloatingBar();
    refreshAllPageOverlays();
  }

  // --- Text Modal (Light Text Edit / Textbox / Sticky Note) ---
  function openTextModal({ title, text = "", fontSize = 13, color = "#202124", bgColor = "#FFFFFF", showBg = true, onConfirm }) {
    $("text-edit-modal-title").textContent = title || "輸入文字";
    $("te-modal-text").value = text;
    $("te-modal-size").value = String(fontSize);
    $("te-modal-fg").value = color;
    $("te-modal-bg").value = bgColor;
    $("te-modal-bg-wrap").classList.toggle("hidden", !showBg);
    ed.textModalCallback = onConfirm;
    $("text-edit-modal").classList.remove("hidden");
    setTimeout(() => {
      const ta = $("te-modal-text");
      ta.focus();
      ta.select();
    }, 30);
  }

  function closeTextModal() {
    $("text-edit-modal").classList.add("hidden");
    ed.textModalCallback = null;
  }

  // --- Text Block Fetching for Light Text Edit ---
  async function fetchTextBlocksForUid(uid) {
    if (!uid || ed.textBlocksByUid.has(uid) || ed.loadingTextUids.has(uid)) return;
    ed.loadingTextUids.add(uid);
    try {
      const res = await host.apiGet(`/api/doc/page/${encodeURIComponent(uid)}/text_blocks`);
      ed.textBlocksByUid.set(uid, res.blocks || []);
      const entry = ed.pageElements.get(uid);
      if (entry) renderOverlayForPage(uid);
    } catch {
      // ignore
    } finally {
      ed.loadingTextUids.delete(uid);
    }
  }

  function ensureTextBlocksLoadedForRenderedPages() {
    ed.pageElements.forEach((_entry, uid) => {
      fetchTextBlocksForUid(uid);
    });
  }

  // --- Attach & Render Interactive Overlay Layer on Each Rendered PDF Page ---
  function attachToPageElement(pageEl, pageInfo, pageIndex) {
    if (!pageEl || !pageInfo) return;
    let layer = pageEl.querySelector(".page-overlay-layer");
    if (!layer) {
      layer = document.createElement("div");
      layer.className = "page-overlay-layer";
      layer.dataset.uid = pageInfo.uid;
      pageEl.appendChild(layer);
      bindLayerPointerEvents(layer, pageInfo.uid);
    }
    ed.pageElements.set(pageInfo.uid, { el: pageEl, layer, pageInfo, pageIndex });
    if (ed.mode === "text_edit") {
      fetchTextBlocksForUid(pageInfo.uid);
    }
    renderOverlayForPage(pageInfo.uid);
  }

  function refreshAllPageOverlays() {
    ed.pageElements.forEach((_entry, uid) => renderOverlayForPage(uid));
  }

  function renderOverlayForPage(uid) {
    const entry = ed.pageElements.get(uid);
    if (!entry || !entry.layer) return;
    const { layer, pageIndex, pageInfo } = entry;

    const isDrawMode = ["highlight", "underline", "rect", "ink", "redact", "text_edit"].includes(ed.mode);
    const isClickMode = ["textbox", "note", "stamp", "signature", "image"].includes(ed.mode);
    layer.classList.toggle("interactive", isDrawMode);
    layer.classList.toggle("interactive-click", isClickMode);

    layer.innerHTML = "";

    // 1. Active form field highlight box
    if (ed.activeFormHighlight && ed.activeFormHighlight.page_index === pageIndex) {
      const hf = ed.activeFormHighlight;
      const box = document.createElement("div");
      box.className = "overlay-form-highlight";
      box.style.left = `${hf.nx * 100}%`;
      box.style.top = `${hf.ny * 100}%`;
      box.style.width = `${hf.nw * 100}%`;
      box.style.height = `${hf.nh * 100}%`;
      layer.appendChild(box);
    }

    // 2. Clickable detected text blocks when in Light Text Edit mode
    if (ed.mode === "text_edit") {
      const blocks = ed.textBlocksByUid.get(uid) || [];
      blocks.forEach((b) => {
        const el = document.createElement("div");
        el.className = "overlay-text-block";
        el.title = `點擊修改文字：${b.text}`;
        el.style.left = `${b.nx * 100}%`;
        el.style.top = `${b.ny * 100}%`;
        el.style.width = `${b.nw * 100}%`;
        el.style.height = `${b.nh * 100}%`;
        el.addEventListener("mousedown", (ev) => ev.stopPropagation());
        el.addEventListener("click", (ev) => {
          ev.stopPropagation();
          openTextModal({
            title: "輕度改字（遮蓋原字並寫入新文字）",
            text: b.text,
            fontSize: b.font_size || 12,
            color: $("te-default-fg").value || "#202124",
            bgColor: $("te-default-bg").value || "#FFFFFF",
            showBg: true,
            onConfirm: ({ text, fontSize, color, bgColor }) => {
              ed.drafts.push({
                id: uidShort(),
                type: "text_edit",
                page_index: pageIndex,
                nx: b.nx,
                ny: b.ny,
                nw: Math.max(b.nw, 0.06),
                nh: Math.max(b.nh, 0.018),
                text,
                font_size: fontSize,
                color,
                bg_color: bgColor,
                summaryLabel: "輕度改字",
              });
              updateFloatingBar();
              renderOverlayForPage(uid);
            },
          });
        });
        layer.appendChild(el);
      });
    }

    // 3. SVG layer for vector strokes (highlight, underline, rect, ink)
    const pageDrafts = ed.drafts.filter((d) => d.page_index === pageIndex);
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("class", "page-overlay-svg");
    svg.setAttribute("viewBox", "0 0 1000 1000");
    svg.setAttribute("preserveAspectRatio", "none");

    pageDrafts.forEach((d) => {
      if (d.type === "highlight") {
        const r = document.createElementNS(svgNS, "rect");
        r.setAttribute("x", String(d.nx * 1000));
        r.setAttribute("y", String(d.ny * 1000));
        r.setAttribute("width", String(d.nw * 1000));
        r.setAttribute("height", String(d.nh * 1000));
        r.setAttribute("fill", d.color || "#FDE047");
        r.setAttribute("fill-opacity", String(d.opacity || 0.36));
        svg.appendChild(r);
      } else if (d.type === "underline") {
        const ln = document.createElementNS(svgNS, "line");
        ln.setAttribute("x1", String(d.nx * 1000));
        ln.setAttribute("y1", String((d.ny + d.nh) * 1000));
        ln.setAttribute("x2", String((d.nx + d.nw) * 1000));
        ln.setAttribute("y2", String((d.ny + d.nh) * 1000));
        ln.setAttribute("stroke", d.color || "#E11D48");
        ln.setAttribute("stroke-width", String((d.stroke_width || 2) * 1.5));
        svg.appendChild(ln);
      } else if (d.type === "rect") {
        const r = document.createElementNS(svgNS, "rect");
        r.setAttribute("x", String(d.nx * 1000));
        r.setAttribute("y", String(d.ny * 1000));
        r.setAttribute("width", String(d.nw * 1000));
        r.setAttribute("height", String(d.nh * 1000));
        r.setAttribute("fill", "none");
        r.setAttribute("stroke", d.color || "#00695F");
        r.setAttribute("stroke-width", String((d.stroke_width || 2) * 1.5));
        svg.appendChild(r);
      } else if (d.type === "ink" && d.points && d.points.length >= 2) {
        const pl = document.createElementNS(svgNS, "polyline");
        pl.setAttribute(
          "points",
          d.points.map((pt) => `${(pt[0] * 1000).toFixed(1)},${(pt[1] * 1000).toFixed(1)}`).join(" ")
        );
        pl.setAttribute("fill", "none");
        pl.setAttribute("stroke", d.color || "#E11D48");
        pl.setAttribute("stroke-width", String((d.stroke_width || 2.4) * 1.6));
        pl.setAttribute("stroke-linecap", "round");
        pl.setAttribute("stroke-linejoin", "round");
        svg.appendChild(pl);
      }
    });
    layer.appendChild(svg);

    // 4. Draggable / Resizable box items (textbox, note, stamp, signature, image, text_edit)
    const boxKinds = new Set(["textbox", "note", "stamp", "signature", "image", "text_edit"]);
    const renderedH = layer.clientHeight || pageInfo.height || 800;
    const scaleFactor = renderedH / Math.max(1, pageInfo.height || 842);

    pageDrafts
      .filter((d) => boxKinds.has(d.type))
      .forEach((d) => {
        const itemEl = createDraggableBoxElement(d, false, scaleFactor, layer, uid);
        layer.appendChild(itemEl);
      });

    // 5. Redaction preview boxes
    ed.redactions
      .filter((r) => r.page_index === pageIndex)
      .forEach((r) => {
        const itemEl = createDraggableBoxElement(r, true, scaleFactor, layer, uid);
        layer.appendChild(itemEl);
      });
  }

  function createDraggableBoxElement(item, isRedact, scaleFactor, layer, uid) {
    const el = document.createElement("div");
    el.className = `overlay-draft-item kind-${isRedact ? "redact" : item.type}` + (ed.selectedId === item.id ? " selected" : "");
    el.style.left = `${item.nx * 100}%`;
    el.style.top = `${item.ny * 100}%`;
    el.style.width = `${item.nw * 100}%`;
    el.style.height = `${item.nh * 100}%`;

    if (isRedact) {
      el.textContent = item.label || "待永久塗黑";
    } else if (item.type === "stamp" || item.type === "signature" || item.type === "image") {
      const img = document.createElement("img");
      img.src = item.image_base64;
      img.alt = item.summaryLabel || "圖片";
      el.appendChild(img);
    } else if (item.type === "text_edit") {
      el.style.background = item.bg_color || "#FFFFFF";
      el.style.color = item.color || "#202124";
      el.style.fontSize = `${Math.max(9, Math.round((item.font_size || 12) * scaleFactor))}px`;
      el.textContent = item.text || "";
    } else if (item.type === "textbox") {
      el.style.background = item.bg_color && item.bg_color !== "transparent" ? item.bg_color : "rgba(255,255,255,0.88)";
      el.style.color = item.color || "#202124";
      el.style.fontSize = `${Math.max(10, Math.round((item.font_size || 13) * scaleFactor))}px`;
      el.textContent = item.text || "";
    } else if (item.type === "note") {
      el.style.background = item.color || "#FEF08A";
      el.textContent = `📌 ${item.text || "便利貼"}`;
    }

    // Delete button
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "draft-del-btn";
    delBtn.title = "刪除此項目";
    delBtn.textContent = "✕";
    delBtn.addEventListener("mousedown", (ev) => ev.stopPropagation());
    delBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (isRedact) removeRedactionById(item.id);
      else removeDraftById(item.id);
    });
    el.appendChild(delBtn);

    // Resize handle
    const handle = document.createElement("div");
    handle.className = "draft-resize-handle";
    handle.title = "拖曳調整大小";
    handle.addEventListener("mousedown", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const rect = layer.getBoundingClientRect();
      const startX = ev.clientX;
      const startY = ev.clientY;
      const origW = item.nw;
      const origH = item.nh;
      const onMove = (mv) => {
        const dx = (mv.clientX - startX) / Math.max(1, rect.width);
        const dy = (mv.clientY - startY) / Math.max(1, rect.height);
        item.nw = Math.max(0.025, Math.min(1 - item.nx, origW + dx));
        item.nh = Math.max(0.016, Math.min(1 - item.ny, origH + dy));
        el.style.width = `${item.nw * 100}%`;
        el.style.height = `${item.nh * 100}%`;
      };
      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
    el.appendChild(handle);

    // Drag-to-move
    el.addEventListener("mousedown", (ev) => {
      if (ev.target === delBtn || ev.target === handle) return;
      ev.preventDefault();
      ev.stopPropagation();
      ed.selectedId = item.id;
      const rect = layer.getBoundingClientRect();
      const startX = ev.clientX;
      const startY = ev.clientY;
      const origX = item.nx;
      const origY = item.ny;
      const onMove = (mv) => {
        const dx = (mv.clientX - startX) / Math.max(1, rect.width);
        const dy = (mv.clientY - startY) / Math.max(1, rect.height);
        item.nx = Math.max(0, Math.min(1 - item.nw, origX + dx));
        item.ny = Math.max(0, Math.min(1 - item.nh, origY + dy));
        el.style.left = `${item.nx * 100}%`;
        el.style.top = `${item.ny * 100}%`;
      };
      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });

    // Double-click to edit text items
    if (item.type === "textbox" || item.type === "note" || item.type === "text_edit") {
      el.addEventListener("dblclick", (ev) => {
        ev.stopPropagation();
        openTextModal({
          title: item.type === "note" ? "編輯便利貼" : item.type === "text_edit" ? "修改文字內容" : "編輯文字方塊",
          text: item.text || "",
          fontSize: item.font_size || 13,
          color: item.type === "note" ? "#1F2937" : (item.color || "#202124"),
          bgColor: item.bg_color || "#FFFFFF",
          showBg: item.type === "text_edit",
          onConfirm: ({ text, fontSize, color, bgColor }) => {
            item.text = text;
            item.font_size = fontSize;
            if (item.type !== "note") item.color = color;
            if (item.type === "text_edit") item.bg_color = bgColor;
            updateFloatingBar();
            renderOverlayForPage(uid);
          },
        });
      });
    }

    return el;
  }

  function bindLayerPointerEvents(layer, uid) {
    layer.addEventListener("mousedown", (ev) => {
      if (ev.button !== 0 || !ed.mode) return;
      const entry = ed.pageElements.get(uid);
      if (!entry) return;
      const { pageIndex, pageInfo } = entry;
      const rect = layer.getBoundingClientRect();
      if (rect.width < 10 || rect.height < 10) return;

      const startNx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
      const startNy = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));

      // Click-placement modes: stamp, signature, image, textbox, note
      if (ed.mode === "stamp" || ed.mode === "signature" || ed.mode === "image") {
        if (!ed.pendingImageDataUrl) {
          host.toast("請先於右側產生印章、繪製簽名或選擇圖片。", "error");
          return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        const defaultW = ed.mode === "stamp" ? 0.22 : ed.mode === "signature" ? 0.24 : 0.28;
        const pageAspect = (pageInfo.width || 595) / Math.max(1, pageInfo.height || 842);
        const defaultH = Math.max(0.04, Math.min(0.45, (defaultW * pageAspect) / Math.max(0.2, ed.pendingImageAspect)));
        const nx = Math.max(0, Math.min(1 - defaultW, startNx - defaultW * 0.5));
        const ny = Math.max(0, Math.min(1 - defaultH, startNy - defaultH * 0.5));
        const newItem = {
          id: uidShort(),
          type: ed.mode,
          page_index: pageIndex,
          nx,
          ny,
          nw: defaultW,
          nh: defaultH,
          image_base64: ed.pendingImageDataUrl,
          opacity: ed.mode === "stamp" ? 0.9 : 1.0,
          summaryLabel: ed.pendingImageLabel,
        };
        ed.drafts.push(newItem);
        ed.selectedId = newItem.id;
        updateFloatingBar();
        renderOverlayForPage(uid);
        return;
      }

      if (ed.mode === "textbox" || ed.mode === "note") {
        ev.preventDefault();
        ev.stopPropagation();
        const isNote = ed.mode === "note";
        const defaultCol = $("ann-color").value || (isNote ? "#FEF08A" : "#202124");
        const defaultSize = Number($("ann-size").value || (isNote ? 11 : 13));
        openTextModal({
          title: isNote ? "新增便利貼" : "新增文字方塊",
          text: "",
          fontSize: defaultSize,
          color: isNote ? "#1F2937" : defaultCol,
          bgColor: "#FFFFFF",
          showBg: false,
          onConfirm: ({ text, fontSize, color }) => {
            if (!text.trim()) return;
            const nw = isNote ? 0.24 : 0.30;
            const nh = isNote ? 0.11 : 0.065;
            ed.drafts.push({
              id: uidShort(),
              type: isNote ? "note" : "textbox",
              page_index: pageIndex,
              nx: Math.max(0, Math.min(1 - nw, startNx)),
              ny: Math.max(0, Math.min(1 - nh, startNy)),
              nw,
              nh,
              text,
              font_size: fontSize,
              color: isNote ? ($("ann-color").value || "#FEF08A") : color,
              bg_color: isNote ? undefined : "#FFFFFF",
              border_color: isNote ? "#CA8A04" : "#00B8A5",
              summaryLabel: isNote ? "便利貼" : "文字方塊",
            });
            updateFloatingBar();
            renderOverlayForPage(uid);
          },
        });
        return;
      }

      // Freehand ink drawing
      if (ed.mode === "ink") {
        ev.preventDefault();
        ev.stopPropagation();
        const points = [[startNx, startNy]];
        const strokeColor = $("ann-color").value || "#E11D48";
        const strokeWidth = Math.max(1.5, Math.min(14, Number($("ann-size").value || 3) * 0.25));
        const svg = layer.querySelector(".page-overlay-svg");
        const svgNS = "http://www.w3.org/2000/svg";
        const livePoly = document.createElementNS(svgNS, "polyline");
        livePoly.setAttribute("fill", "none");
        livePoly.setAttribute("stroke", strokeColor);
        livePoly.setAttribute("stroke-width", String(strokeWidth * 1.6));
        livePoly.setAttribute("stroke-linecap", "round");
        livePoly.setAttribute("stroke-linejoin", "round");
        if (svg) svg.appendChild(livePoly);

        const onMove = (mv) => {
          const nx = Math.max(0, Math.min(1, (mv.clientX - rect.left) / rect.width));
          const ny = Math.max(0, Math.min(1, (mv.clientY - rect.top) / rect.height));
          const last = points[points.length - 1];
          if (Math.hypot(nx - last[0], ny - last[1]) < 0.003) return;
          points.push([nx, ny]);
          livePoly.setAttribute(
            "points",
            points.map((pt) => `${(pt[0] * 1000).toFixed(1)},${(pt[1] * 1000).toFixed(1)}`).join(" ")
          );
        };
        const onUp = () => {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          if (points.length >= 2) {
            ed.drafts.push({
              id: uidShort(),
              type: "ink",
              page_index: pageIndex,
              points,
              color: strokeColor,
              stroke_width: strokeWidth,
              summaryLabel: "手繪塗鴉",
            });
            updateFloatingBar();
            renderOverlayForPage(uid);
          } else {
            livePoly.remove();
          }
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
        return;
      }

      // Drag-box modes: highlight, underline, rect, redact, custom text_edit region
      if (["highlight", "underline", "rect", "redact", "text_edit"].includes(ed.mode)) {
        ev.preventDefault();
        ev.stopPropagation();
        const rubber = document.createElement("div");
        rubber.className = "overlay-live-rubberband" + (ed.mode === "redact" ? " redact" : "");
        rubber.style.left = `${startNx * 100}%`;
        rubber.style.top = `${startNy * 100}%`;
        rubber.style.width = "0%";
        rubber.style.height = "0%";
        layer.appendChild(rubber);

        let curX = startNx;
        let curY = startNy;
        const onMove = (mv) => {
          curX = Math.max(0, Math.min(1, (mv.clientX - rect.left) / rect.width));
          curY = Math.max(0, Math.min(1, (mv.clientY - rect.top) / rect.height));
          const x = Math.min(startNx, curX);
          const y = Math.min(startNy, curY);
          const w = Math.abs(curX - startNx);
          const h = Math.abs(curY - startNy);
          rubber.style.left = `${x * 100}%`;
          rubber.style.top = `${y * 100}%`;
          rubber.style.width = `${w * 100}%`;
          rubber.style.height = `${h * 100}%`;
        };
        const onUp = () => {
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
          rubber.remove();
          const nx = Math.min(startNx, curX);
          const ny = Math.min(startNy, curY);
          const nw = Math.abs(curX - startNx);
          const nh = Math.abs(curY - startNy);
          if (nw < 0.008 && nh < 0.008) return;

          if (ed.mode === "redact") {
            ed.redactions.push({
              id: uidShort(),
              type: "redact",
              page_index: pageIndex,
              nx,
              ny,
              nw: Math.max(0.015, nw),
              nh: Math.max(0.012, nh),
              color: $("redact-color").value || "#000000",
              label: $("redact-label").value.trim(),
              summaryLabel: "手動框選塗黑",
            });
            updateFloatingBar();
            renderOverlayForPage(uid);
          } else if (ed.mode === "text_edit") {
            const estFs = Math.max(8, Math.min(36, Math.round(nh * (pageInfo.height || 842) * 0.72)));
            openTextModal({
              title: "自訂區域遮蓋改字",
              text: "",
              fontSize: estFs,
              color: $("te-default-fg").value || "#202124",
              bgColor: $("te-default-bg").value || "#FFFFFF",
              showBg: true,
              onConfirm: ({ text, fontSize, color, bgColor }) => {
                ed.drafts.push({
                  id: uidShort(),
                  type: "text_edit",
                  page_index: pageIndex,
                  nx,
                  ny,
                  nw: Math.max(0.03, nw),
                  nh: Math.max(0.016, nh),
                  text,
                  font_size: fontSize,
                  color,
                  bg_color: bgColor,
                  summaryLabel: "自訂改字",
                });
                updateFloatingBar();
                renderOverlayForPage(uid);
              },
            });
          } else {
            const col = $("ann-color").value || "#FDE047";
            const sw = Math.max(1.2, Math.min(12, Number($("ann-size").value || 12) * 0.2));
            ed.drafts.push({
              id: uidShort(),
              type: ed.mode,
              page_index: pageIndex,
              nx,
              ny,
              nw: Math.max(0.015, nw),
              nh: Math.max(0.01, nh),
              color: col,
              stroke_width: sw,
              opacity: ed.mode === "highlight" ? 0.36 : 1.0,
              summaryLabel: TYPE_LABELS[ed.mode],
            });
            updateFloatingBar();
            renderOverlayForPage(uid);
          }
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      }
    });
  }

  // --- Commit Annotations / Light Text Edits ---
  async function commitAnnotations() {
    if (!ed.drafts.length) return;
    host.setLoading(true, `正在套用 ${ed.drafts.length} 項批註／修改至 PDF 預覽…`);
    try {
      const payload = ed.drafts.map((d) => ({
        type: d.type,
        page_index: d.page_index,
        nx: d.nx || 0,
        ny: d.ny || 0,
        nw: d.nw || 0,
        nh: d.nh || 0,
        points: d.points || [],
        color: d.color,
        bg_color: d.bg_color,
        border_color: d.border_color,
        opacity: d.opacity,
        stroke_width: d.stroke_width,
        font_size: d.font_size,
        text: d.text,
        image_base64: d.image_base64,
      }));
      const count = payload.length;
      const res = await host.apiPost("/api/tools/annotate", {
        annotations: payload,
        preview_only: true,
      });
      ed.drafts = [];
      ed.selectedId = null;
      ed.textBlocksByUid.clear();
      if (res.document) {
        host.applyDocState(res.document, { switchToReader: true });
      }
      host.showPreviewBanner(`已套用 ${count} 項批註／編輯至預覽（不滿意可點「復原」，確認後再列印或另存）。`, "save", "已套用批註預覽");
      updateFloatingBar();
    } catch (err) {
      host.toast(err.message, "error");
    } finally {
      host.setLoading(false);
    }
  }

  // --- Keyword Search & True Permanent Redaction ---
  async function searchAndMarkRedactions() {
    if (!hasDoc()) {
      host.toast("請先開啟一份 PDF 文件。", "error");
      return;
    }
    const q = ($("redact-search-input").value || "").trim();
    if (!q) {
      host.toast("請輸入要搜尋並塗黑的敏感關鍵字。", "error");
      return;
    }
    host.setLoading(true, `正在全文件搜尋「${q}」…`);
    try {
      const res = await host.apiPost("/api/tools/redact_search", { query: q, case_sensitive: false });
      const matches = res.matches || [];
      if (!matches.length) {
        host.toast(`文件中找不到「${q}」。`, "error");
        return;
      }
      const color = $("redact-color").value || "#000000";
      const label = $("redact-label").value.trim();
      matches.forEach((m) => {
        ed.redactions.push({
          id: uidShort(),
          type: "redact",
          page_index: m.page_index,
          nx: m.nx,
          ny: m.ny,
          nw: m.nw,
          nh: m.nh,
          color,
          label,
          text: m.text,
          summaryLabel: "關鍵字塗黑",
        });
      });
      setMode("redact");
      host.toast(`已找到並標記 ${matches.length} 處「${q}」，請確認紅框位置後按「永久執行塗黑」。`, "success");
      const firstPage = getDocPages()[matches[0].page_index];
      if (firstPage && host.scrollToPageUid) {
        host.scrollToPageUid(firstPage.uid, { smooth: true });
      }
    } catch (err) {
      host.toast(err.message, "error");
    } finally {
      host.setLoading(false);
    }
  }

  async function commitRedactions() {
    if (!ed.redactions.length) return;
    host.setLoading(true, `正在永久塗黑 ${ed.redactions.length} 處敏感資料並清除底層文字…`);
    try {
      const payload = ed.redactions.map((r) => ({
        page_index: r.page_index,
        nx: r.nx,
        ny: r.ny,
        nw: r.nw,
        nh: r.nh,
        color: $("redact-color").value || r.color || "#000000",
        label: $("redact-label").value.trim() || r.label || "",
      }));
      const count = payload.length;
      const res = await host.apiPost("/api/tools/redact", {
        redactions: payload,
        dpi: 220,
        preview_only: true,
      });
      ed.redactions = [];
      ed.selectedId = null;
      ed.textBlocksByUid.clear();
      ed.mode = null;
      if (res.document) {
        host.applyDocState(res.document, { switchToReader: true });
      }
      const pagesTxt = (res.summary && res.summary.redacted_pages || []).join(", ");
      host.showPreviewBanner(
        `已完成永久塗黑 ${count} 處（第 ${pagesTxt} 頁底層文字已徹底清除），確認預覽無誤後請另存新檔。`,
        "save",
        `已永久塗黑 ${count} 處`
      );
      updateFloatingBar();
    } catch (err) {
      host.toast(err.message, "error");
    } finally {
      host.setLoading(false);
    }
  }

  // --- AcroForm Inspector & Filler ---
  async function loadFormFields() {
    const listEl = $("forms-fields-list");
    const applyCard = $("forms-apply-card");
    if (!listEl) return;
    ed.activeFormHighlight = null;
    refreshAllPageOverlays();
    if (!hasDoc()) {
      listEl.innerHTML = '<div class="empty-hint">請先開啟一份 PDF 文件</div>';
      if (applyCard) applyCard.classList.add("hidden");
      return;
    }
    listEl.innerHTML = '<div class="empty-hint">正在掃描表單欄位…</div>';
    try {
      const res = await host.apiGet("/api/doc/forms");
      ed.formFields = res.fields || [];
      renderFormFieldsDrawer();
    } catch (err) {
      listEl.innerHTML = `<div class="empty-hint">${escapeHtml(err.message)}</div>`;
      if (applyCard) applyCard.classList.add("hidden");
    }
  }

  function renderFormFieldsDrawer() {
    const listEl = $("forms-fields-list");
    const applyCard = $("forms-apply-card");
    if (!listEl) return;
    listEl.innerHTML = "";

    if (!ed.formFields.length) {
      listEl.innerHTML = `
        <div class="empty-hint" style="padding:12px 8px;">
          此 PDF 未偵測到互動式 AcroForm 表單欄位。<br/>
          若為掃描或一般靜態表格，可直接點下方按鈕改用文字方塊與手寫簽名填寫！
          <button type="button" class="btn btn-secondary btn-block" id="btn-forms-fallback-ann" style="margin-top:10px;">前往「文字方塊／手寫簽名」填寫</button>
        </div>
      `;
      if (applyCard) applyCard.classList.add("hidden");
      const fb = $("btn-forms-fallback-ann");
      if (fb) fb.addEventListener("click", () => {
        host.openRightDrawer("annotate");
        setMode("textbox");
      });
      return;
    }

    if (applyCard) applyCard.classList.remove("hidden");
    ed.formFields.forEach((f, idx) => {
      const card = document.createElement("div");
      card.className = "form-field-card";
      const inputId = `pdf-form-inp-${idx}`;
      let controlHtml = "";
      if (f.field_type === "checkbox") {
        controlHtml = `<label class="check-row" style="margin:0;"><input type="checkbox" id="${inputId}" data-form-name="${escapeHtml(f.name)}" ${f.value ? "checked" : ""} /> 勾選此欄位</label>`;
      } else if (f.field_type === "choice" || f.field_type === "radio") {
        const opts = ['<option value="">（未選擇）</option>']
          .concat((f.options || []).map((o) => `<option value="${escapeHtml(o)}" ${String(f.value) === String(o) ? "selected" : ""}>${escapeHtml(o)}</option>`))
          .join("");
        controlHtml = `<select id="${inputId}" data-form-name="${escapeHtml(f.name)}" style="width:100%;padding:6px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);font-size:12px;">${opts}</select>`;
      } else {
        controlHtml = `<input type="text" id="${inputId}" data-form-name="${escapeHtml(f.name)}" value="${escapeHtml(f.value || "")}" placeholder="輸入內容…" style="width:100%;padding:6px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);font-size:12px;" />`;
      }

      card.innerHTML = `
        <div class="form-field-card-head">
          <strong style="color:var(--text); font-size:12px;">${escapeHtml(f.label || f.name)}</strong>
          <span>第 ${f.page_number} 頁</span>
        </div>
        ${controlHtml}
      `;
      const ctrl = card.querySelector("[data-form-name]");
      if (ctrl) {
        ctrl.addEventListener("focus", () => {
          ed.activeFormHighlight = {
            page_index: f.page_index,
            nx: f.nx,
            ny: f.ny,
            nw: f.nw,
            nh: f.nh,
          };
          const pg = getDocPages()[f.page_index];
          if (pg && host.scrollToPageUid) {
            host.ensureReaderView();
            host.scrollToPageUid(pg.uid, { smooth: true });
          }
          refreshAllPageOverlays();
        });
      }
      listEl.appendChild(card);
    });
  }

  async function applyFormFields() {
    if (!ed.formFields.length) return;
    const values = {};
    document.querySelectorAll("#forms-fields-list [data-form-name]").forEach((el) => {
      const name = el.dataset.formName;
      values[name] = el.type === "checkbox" ? el.checked : el.value;
    });
    const flatten = Boolean($("forms-flatten").checked);
    host.setLoading(true, "正在寫入表單內容並更新預覽…");
    try {
      const res = await host.apiPost("/api/tools/fill_forms", {
        values,
        flatten,
        preview_only: true,
      });
      ed.activeFormHighlight = null;
      if (res.document) {
        host.applyDocState(res.document, { switchToReader: true });
      }
      host.showPreviewBanner(
        `已套用 ${res.summary.filled_count} 個表單欄位${flatten ? "（已平面化鎖定）" : ""}，可復原、列印或另存。`,
        "save",
        "表單內容已套用"
      );
      if (flatten) {
        await loadFormFields();
      }
    } catch (err) {
      host.toast(err.message, "error");
    } finally {
      host.setLoading(false);
    }
  }

  // --- Offline OCR ---
  async function runOfflineOcr() {
    if (!hasDoc()) {
      host.toast("請先開啟一份掃描 PDF 文件。", "error");
      return;
    }
    host.setLoading(true, "正在本機離線執行 OCR 文字辨識（首次載入模型需數秒，請稍候）…");
    try {
      const res = await host.apiPost("/api/tools/ocr", {
        ranges: ($("ocr-ranges").value || "").trim(),
        dpi: Number($("ocr-dpi").value || 180),
        skip_existing_text: Boolean($("ocr-skip-existing").checked),
        preview_only: true,
      });
      const s = res.summary || {};
      ed.textBlocksByUid.clear();
      if (res.document) {
        host.applyDocState(res.document, { switchToReader: true });
      }
      const box = $("ocr-result-box");
      $("ocr-result-summary").innerHTML = `<strong>離線 OCR 完成</strong>：辨識 ${s.ocr_pages || 0} 頁，共偵測 <strong>${s.total_lines || 0} 行文字</strong>${(s.skipped_pages && s.skipped_pages.length) ? `（略過已有文字 ${s.skipped_pages.length} 頁）` : ""}。已嵌入透明可搜尋／可複製文字層。`;
      $("ocr-text-output").value = s.full_text || "（未辨識到文字）";
      box.classList.remove("hidden");
      host.showPreviewBanner(
        `離線 OCR 辨識完成（共 ${s.total_lines || 0} 行文字），已將掃描檔轉為可搜尋／可複製 PDF，確認後可另存。`,
        "save",
        `OCR 完成（${s.total_lines || 0} 行）`
      );
    } catch (err) {
      host.toast(err.message, "error");
    } finally {
      host.setLoading(false);
    }
  }

  // --- Signature Pad Canvas ---
  function initSignaturePad() {
    const canvas = $("signature-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    let drawing = false;
    let lastPt = null;

    const getPos = (ev) => {
      const r = canvas.getBoundingClientRect();
      const clientX = ev.touches ? ev.touches[0].clientX : ev.clientX;
      const clientY = ev.touches ? ev.touches[0].clientY : ev.clientY;
      return {
        x: ((clientX - r.left) / Math.max(1, r.width)) * canvas.width,
        y: ((clientY - r.top) / Math.max(1, r.height)) * canvas.height,
      };
    };

    const start = (ev) => {
      ev.preventDefault();
      drawing = true;
      lastPt = getPos(ev);
      ed.sigHasInk = true;
    };
    const move = (ev) => {
      if (!drawing || !lastPt) return;
      ev.preventDefault();
      const pt = getPos(ev);
      ctx.strokeStyle = ed.sigColor;
      ctx.lineWidth = Number($("sig-stroke-width").value || 3) * 1.4;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.beginPath();
      ctx.moveTo(lastPt.x, lastPt.y);
      ctx.lineTo(pt.x, pt.y);
      ctx.stroke();
      lastPt = pt;
    };
    const end = () => {
      drawing = false;
      lastPt = null;
    };

    canvas.addEventListener("mousedown", start);
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", end);
    canvas.addEventListener("touchstart", start, { passive: false });
    canvas.addEventListener("touchmove", move, { passive: false });
    canvas.addEventListener("touchend", end);

    document.querySelectorAll("[data-sig-color]").forEach((btn) => {
      btn.addEventListener("click", () => {
        ed.sigColor = btn.dataset.sigColor;
        document.querySelectorAll("[data-sig-color]").forEach((b) => b.classList.toggle("active", b === btn));
      });
    });

    $("btn-sig-clear").addEventListener("click", () => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ed.sigHasInk = false;
    });

    $("btn-sig-cancel").addEventListener("click", () => $("signature-modal").classList.add("hidden"));
    $("signature-modal").addEventListener("click", (ev) => {
      if (ev.target.id === "signature-modal") $("signature-modal").classList.add("hidden");
    });

    $("btn-sig-use").addEventListener("click", () => {
      if (!ed.sigHasInk) {
        host.toast("請先在簽名板中手寫簽名。", "error");
        return;
      }
      // Trim transparent margins tightly around the ink strokes
      const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
      let minX = canvas.width, minY = canvas.height, maxX = 0, maxY = 0;
      for (let y = 0; y < canvas.height; y++) {
        for (let x = 0; x < canvas.width; x++) {
          if (imgData[(y * canvas.width + x) * 4 + 3] > 10) {
            if (x < minX) minX = x;
            if (x > maxX) maxX = x;
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
          }
        }
      }
      const pad = 10;
      const sx = Math.max(0, minX - pad);
      const sy = Math.max(0, minY - pad);
      const sw = Math.max(20, Math.min(canvas.width - sx, maxX - minX + pad * 2));
      const sh = Math.max(20, Math.min(canvas.height - sy, maxY - minY + pad * 2));

      const out = document.createElement("canvas");
      out.width = sw;
      out.height = sh;
      out.getContext("2d").drawImage(canvas, sx, sy, sw, sh, 0, 0, sw, sh);
      const dataUrl = out.toDataURL("image/png");
      const aspect = sw / sh;
      if ($("chk-sig-save-local").checked) {
        saveSignatureLocally(dataUrl, aspect);
      }
      $("signature-modal").classList.add("hidden");
      armImagePlacement("signature", dataUrl, aspect, "手寫簽名");
    });
  }

  // --- Bind Drawer & Modal Controls ---
  function bindControls() {
    // Annotation tool chips
    document.querySelectorAll("#ann-tool-grid .tool-chip[data-canvas-tool]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = ed.mode === btn.dataset.canvasTool ? null : btn.dataset.canvasTool;
        setMode(next);
      });
    });

    // Color swatches
    document.querySelectorAll("#ann-color-swatches .color-swatch").forEach((sw) => {
      sw.addEventListener("click", () => {
        $("ann-color").value = sw.dataset.swatch;
      });
    });

    // Insert image / upload stamp PNG
    const triggerImgPick = (kind, label) => {
      if (!hasDoc()) {
        host.toast("請先開啟一份 PDF 文件。", "error");
        return;
      }
      ed.pendingImageKind = kind;
      ed.pendingImageLabel = label;
      const inp = $("input-overlay-image");
      inp.value = "";
      inp.click();
    };
    $("btn-ann-insert-img").addEventListener("click", () => triggerImgPick("image", "插入圖片"));
    $("btn-upload-stamp-img").addEventListener("click", () => triggerImgPick("stamp", "自訂印章圖"));
    $("input-overlay-image").addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = () => {
        const dataUrl = String(reader.result || "");
        const probe = new Image();
        probe.onload = () => {
          const aspect = probe.naturalWidth / Math.max(1, probe.naturalHeight);
          armImagePlacement(ed.pendingImageKind || "image", dataUrl, aspect, f.name);
        };
        probe.src = dataUrl;
      };
      reader.readAsDataURL(f);
    });

    // Quick stamps
    document.querySelectorAll("[data-quick-stamp]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [txt, col, shape] = btn.dataset.quickStamp.split("|");
        const incDate = Boolean($("stamp-include-date").checked);
        const { dataUrl, aspect } = generateStampPng(txt, col, shape, incDate);
        armImagePlacement("stamp", dataUrl, aspect, `${txt}章`);
      });
    });
    $("btn-place-custom-stamp").addEventListener("click", () => {
      const txt = ($("stamp-custom-text").value || "已核准").trim();
      const col = $("stamp-color").value || "#C81E1E";
      const shape = $("stamp-shape").value || "rect";
      const incDate = Boolean($("stamp-include-date").checked);
      const { dataUrl, aspect } = generateStampPng(txt, col, shape, incDate);
      armImagePlacement("stamp", dataUrl, aspect, `${txt}章`);
    });

    // Signature modal open
    $("btn-open-sig-modal").addEventListener("click", () => {
      if (!hasDoc()) {
        host.toast("請先開啟一份 PDF 文件。", "error");
        return;
      }
      const c = $("signature-canvas");
      c.getContext("2d").clearRect(0, 0, c.width, c.height);
      ed.sigHasInk = false;
      $("signature-modal").classList.remove("hidden");
    });

    // Light text edit drawer
    $("btn-start-text-edit").addEventListener("click", () => setMode("text_edit"));
    $("btn-apply-annotations").addEventListener("click", commitAnnotations);
    $("btn-apply-text-edits").addEventListener("click", commitAnnotations);

    // Forms drawer
    $("btn-reload-forms").addEventListener("click", loadFormFields);
    $("btn-apply-forms").addEventListener("click", applyFormFields);

    // Redaction drawer
    $("btn-start-redact-draw").addEventListener("click", () => setMode("redact"));
    $("btn-redact-search").addEventListener("click", searchAndMarkRedactions);
    $("redact-search-input").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") searchAndMarkRedactions();
    });
    $("btn-apply-redactions").addEventListener("click", commitRedactions);

    // OCR drawer
    $("btn-run-ocr").addEventListener("click", runOfflineOcr);
    $("btn-ocr-copy-text").addEventListener("click", async () => {
      const txt = $("ocr-text-output").value || "";
      if (!txt) return;
      try {
        await navigator.clipboard.writeText(txt);
        host.toast("已複製全部 OCR 辨識文字至剪貼簿！", "success");
      } catch {
        $("ocr-text-output").select();
        document.execCommand("copy");
        host.toast("已複製全部 OCR 辨識文字。", "success");
      }
    });

    // Floating bar controls
    $("btn-canvas-undo-draft").addEventListener("click", () => {
      const isRedact = ed.mode === "redact" || (ed.mode === null && ed.redactions.length > 0 && ed.drafts.length === 0);
      if (isRedact) ed.redactions.pop();
      else ed.drafts.pop();
      updateFloatingBar();
      refreshAllPageOverlays();
    });
    $("btn-canvas-clear-draft").addEventListener("click", () => {
      const isRedact = ed.mode === "redact" || (ed.mode === null && ed.redactions.length > 0 && ed.drafts.length === 0);
      if (isRedact) ed.redactions = [];
      else ed.drafts = [];
      updateFloatingBar();
      refreshAllPageOverlays();
    });
    $("btn-canvas-commit").addEventListener("click", () => {
      const isRedact = ed.mode === "redact" || (ed.mode === null && ed.redactions.length > 0 && ed.drafts.length === 0);
      if (isRedact) commitRedactions();
      else commitAnnotations();
    });
    $("btn-canvas-exit").addEventListener("click", () => setMode(null));

    // Text modal buttons
    $("btn-te-modal-cancel").addEventListener("click", closeTextModal);
    $("text-edit-modal").addEventListener("click", (ev) => {
      if (ev.target.id === "text-edit-modal") closeTextModal();
    });
    $("btn-te-modal-ok").addEventListener("click", () => {
      const cb = ed.textModalCallback;
      const payload = {
        text: $("te-modal-text").value,
        fontSize: Number($("te-modal-size").value || 12),
        color: $("te-modal-fg").value || "#202124",
        bgColor: $("te-modal-bg").value || "#FFFFFF",
      };
      closeTextModal();
      if (cb) cb(payload);
    });

    initSignaturePad();
    renderSavedSignatures();
  }

  function onDocumentChanged({ clearDrafts = false } = {}) {
    ed.pageElements.clear();
    ed.textBlocksByUid.clear();
    ed.loadingTextUids.clear();
    ed.activeFormHighlight = null;
    if (clearDrafts) {
      ed.drafts = [];
      ed.redactions = [];
      ed.selectedId = null;
      ed.mode = null;
    }
    updateFloatingBar();
  }

  function onDrawerOpened(drawerName) {
    if (drawerName === "forms") {
      loadFormFields();
    } else if (drawerName === "text-edit" && hasDoc()) {
      setMode("text_edit");
    } else if (drawerName === "redact" && hasDoc()) {
      setMode("redact");
    } else if (drawerName === "annotate") {
      renderSavedSignatures();
    }
  }

  function closeEditorModals() {
    closeTextModal();
    const sig = $("signature-modal");
    if (sig) sig.classList.add("hidden");
  }

  window.FoldPDFEditor = {
    init(ctx) {
      host = ctx;
      bindControls();
    },
    attachToPageElement,
    onDocumentChanged,
    onDrawerOpened,
    setMode,
    closeEditorModals,
    isActive() {
      return Boolean(ed.mode);
    },
  };
})();
