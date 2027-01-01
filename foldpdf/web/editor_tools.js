/* FoldPDF Phase 2 & 3 Interactive Canvas Editor, Word-Style Font/Paragraph Editor, Stamp/Signature, Forms, Redaction & OCR */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const MODE_META = {
    highlight: { pill: "螢光筆", hint: "在 PDF 文字上拖曳即可加上螢光標記" },
    underline: { pill: "水平底線", hint: "從落筆位置左右拖曳，線條固定在起點高度" },
    line: { pill: "直線", hint: "拖曳畫直線，按住 Shift 可畫水平線。拖曳中間的節點可彎曲" },
    arrow: { pill: "箭頭", hint: "由起點拖曳至箭頭尖端，拖曳中間的節點可彎曲" },
    ellipse: { pill: "橢圓", hint: "拖曳框出橢圓" },
    eraser: { pill: "橡皮擦", hint: "點擊或按住拖過筆畫與圖形即可移除；圖片、印章與簽名請點一下。只限本次編輯新增的內容" },
    rect: { pill: "框選方框", hint: "在頁面上拖曳即可繪製框線" },
    ink: { pill: "自由筆刷", hint: "按住拖曳繪圖，按住 Shift 可畫水平線" },
    textbox: { pill: "文字方塊", hint: "在頁面上拖曳拉出文字框（或輕點建立），放開即可直接輸入文字" },
    note: { pill: "便利貼", hint: "點擊頁面任意處加入便利貼，可拖曳移動與縮放" },
    stamp: { pill: "蓋章模式", hint: "點擊 PDF 頁面任意位置蓋上印章，放置後可拖曳與調整大小" },
    signature: { pill: "放置簽名", hint: "點擊 PDF 頁面任意位置放上手寫簽名，放置後可拖曳與調整大小" },
    image: { pill: "插入圖片", hint: "點擊 PDF 頁面任意位置放上圖片，放置後可拖曳與調整大小" },
    text_edit: { pill: "編輯文字", hint: "單擊文字直接編輯 · Ctrl 點選或拖曳框選多行" },
    text_cover: { pill: "區域遮蓋", hint: "拖曳範圍後輸入替代文字，整個範圍會被底色覆蓋。Esc 取消" },
    capture: { pill: "截圖", hint: "拖曳框出範圍，再選擇複製、存成圖片或辨識文字。Esc 取消" },
    redact: { pill: "敏感資料塗黑", hint: "拖曳框選要永久塗黑的敏感區域，或於右側輸入關鍵字自動標記" },
  };

  const TYPE_LABELS = {
    highlight: "螢光筆",
    textmark: "文字標示",
    underline: "底線",
    line: "直線", arrow: "箭頭", ellipse: "橢圓", eraser: "擦除筆畫",
    rect: "矩形",
    ink: "手繪塗鴉",
    textbox: "文字方塊",
    note: "便利貼",
    stamp: "公司章／職章",
    signature: "手寫簽名",
    image: "圖片",
    text_edit: "改字／換字型",
    redact: "永久塗黑",
  };


  let host = null; // Supplied by app.js via init(ctx)
  let onlyOne = null;

  const ed = {
    mode: null,
    drafts: [],
    redactions: [],
    ocrResult: null,
    // One object, or several of the same page. Whoever selects one lets go of the others.
    chosen: new Set(),
    get selectedId() { return onlyOne; },
    set selectedId(id) {
      onlyOne = id;
      if (ed.chosen.size) ed.chosen = new Set();
    },
    selectedBlocks: new Map(), // blockKey ("uid::blockId") -> { uid, pageIndex, block }
    fonts: [], // catalog from /api/fonts
    fontsById: new Map(),
    loadedFontFaces: new Set(),
    fmt: {
      font_id: "",
      font_size: "", // "" = preserve original paragraph size
      bold: false,
      italic: false,
      underline: false,
      align: "left",
      color: "#202124",
      bg_color: "#FFFFFF",
      line_spacing: 1.28,
    },
    pendingImageDataUrl: null,
    pendingImageAspect: 2.0,
    pendingImageLabel: "印章",
    pendingStamp: null,
    textBlocksByUid: new Map(),
    loadingTextUids: new Map(),
    pageObserver: null,
    formFields: [],
    activeFormHighlight: null,
    pageElements: new Map(), // uid -> { el, layer, pageIndex, pageInfo }
    textModalCallback: null,
    sigColor: "#111827",
    sigHasInk: false,
  };

  // Drafts are private to the open tab, even for two copies of the same path.
  const tabDrafts = new Map();
  let activeTab = null;
  let undo = [];
  let redo = [];
  // How the edits of this tab go together with its document, see follow()
  const newTrack = () => ({ order: null, step: null, newest: 0, saved: [], cut: false,
    // Steps of the document with which the edits became part of it, and the step it was at when it was saved last
    written: [], savedAt: 0, astray: false });
  let track = newTrack();
  let selectionRequest = 0;
  let pageRevision = "";
  let inlineEdit = null;
  let inlineBoxEdit = null;
  let suppressNextTextboxDraw = false;
  let deselectedTextboxOnDown = false;
  let painter = null;

  function setPainter(style) {
    painter = style;
    const btn = $("btn-format-painter");
    btn.classList.toggle("active", !!style);
    btn.setAttribute("aria-pressed", String(!!style));
    document.body.classList.toggle("painting-format", !!style);
  }

  // --- Lines that run another way on the screen, as on a page that has been turned ---
  // They are told, changed and saved upright. On the screen they lie on a sheet that is turned as a whole.
  function sheetOf({ layer, pageInfo }, turn, fresh = false) {
    let sheet = fresh ? null : layer.querySelector(`.turned-sheet.of-lines[data-turn="${turn}"]`);
    if (!sheet) {
      sheet = document.createElement("div");
      sheet.className = "turned-sheet" + (fresh ? "" : " of-lines");
      sheet.dataset.turn = turn;
      const lying = turn % 180, ratio = lying ? pageInfo.height / pageInfo.width : 1;
      Object.assign(sheet.style, { left: turn === 270 ? 0 : "100%", top: turn === 90 ? 0 : "100%", width: ratio * 100 + "%", height: 100 / ratio + "%", rotate: turn + "deg" });
      layer.appendChild(sheet);
    }
    return sheet;
  }

  // The page as its lines see it
  function pageFor(uid, turn) {
    const entry = ed.pageElements.get(uid);
    if (!entry || !turn) return entry;
    const { width, height } = entry.pageInfo;
    return { ...entry, get layer() { return sheetOf(entry, turn); }, pageInfo: turn % 180 ? { ...entry.pageInfo, width: height, height: width } : entry.pageInfo };
  }

  const turnOf = (layer) => Number(layer.closest(".turned-sheet")?.dataset.turn || 0);
  // A way on the screen, as it is on the sheet
  const along = (turn, dx, dy) => (turn === 90 ? [dy, -dx] : turn === 180 ? [-dx, -dy] : turn === 270 ? [-dy, dx] : [dx, dy]);

  // A place on the screen in px from the upper left corner of the sheet
  function placeOn(layer, clientX, clientY) {
    const box = layer.getBoundingClientRect(), turn = turnOf(layer);
    const x = clientX - box.left, y = clientY - box.top;
    if (turn === 90) return [y, box.width - x];
    if (turn === 180) return [box.width - x, box.height - y];
    if (turn === 270) return [box.height - y, x];
    return [x, y];
  }

  // What the pointer is on, for things that lie on a sheet: the place in px, the size of the sheet and its page
  function pointOn(uid, turn, clientX, clientY) {
    const { layer, pageInfo } = pageFor(uid, turn || 0), [x, y] = placeOn(layer, clientX, clientY);
    return { x, y, width: Math.max(1, layer.clientWidth), height: Math.max(1, layer.clientHeight), page: pageInfo };
  }

  // Where something on the sheet is on the page as it is shown. The other way round with 360 - turn.
  function shownBox({ nx, ny, nw, nh }, turn) {
    for (let left = turn || 0; left > 0; left -= 90) [nx, ny, nw, nh] = [1 - ny - nh, nx, nh, nw];
    return { nx, ny, nw, nh };
  }

  let measureCtx = null;

  function measureLineWidthPt(item, fontSizePt) {
    const text = String(item.text || "");
    if (!text) return 0;
    if (!measureCtx) {
      if (typeof document?.createElement !== "function") return 0;
      measureCtx = document.createElement("canvas").getContext?.("2d") || null;
      if (!measureCtx) return 0;
    }
    const style = item.italic ? "italic" : "normal";
    const weight = item.bold ? "700" : "400";
    measureCtx.font = `${style} ${weight} ${fontSizePt}px ${getCssFontFamily(item.font_id)}`;
    return measureCtx.measureText(text).width;
  }

  function fitLineRoom(uid, block, item, { resetSize = false } = {}) {
    const pageInfo = pageFor(uid, block.turn)?.pageInfo;
    if (!pageInfo) return false;
    const baseW = resetSize ? block.nw : (item.line_width ?? block.nw);
    const baseH = resetSize ? block.nh : (item.line_height ?? block.nh);
    const neededH = Math.min(1 - block.ny, item.font_size / (.9 * pageInfo.height));
    const nextH = Math.max(baseH, neededH);
    const pts = fittedLinePoints(item.font_size, nextH * pageInfo.height);
    const measuredPt = measureLineWidthPt(item, pts);
    // Keep a small buffer so ReportLab metrics & faux-bold strokes do not trigger scaleX squishing.
    const neededW = measuredPt > 0
      ? Math.min(1 - block.nx, (measuredPt * 1.02 + 1.5) / pageInfo.width)
      : baseW;
    const nextW = Math.max(baseW, neededW);
    const changed = nextW !== (item.line_width ?? block.nw) || nextH !== (item.line_height ?? block.nh);
    if (nextW > block.nw || nextH > block.nh) {
      item.line_width = nextW;
      item.line_height = nextH;
    } else {
      delete item.line_width;
      delete item.line_height;
    }
    return changed;
  }

  function refitLineWhenFontReady(uid, block, item) {
    const tabAtApply = activeTab;
    document.fonts?.ready?.then(() => {
      if (activeTab !== tabAtApply || !ed.drafts.includes(item) || inlineEdit?.block === block) return;
      if (fitLineRoom(uid, block, item)) renderOverlayForPage(uid);
    });
  }

  function togglePainter() {
    finishInline();
    if (painter) return setPainter(null);
    if (!ed.selectedBlocks.size) return host.toast("請先點選一行來源文字。");
    const [key, { uid, block }] = ed.selectedBlocks.entries().next().value;
    const source = ed.drafts.find(d => d.sourceBlockKey === key) || blockStyle(block);
    const pageInfo = pageFor(uid, block.turn)?.pageInfo;
    const font_size = source.line_height && pageInfo
      ? fittedLinePoints(source.font_size, source.line_height * pageInfo.height)
      : source.font_size;
    const { font_id, bold, italic, underline, align, color } = source;
    setPainter({ font_id, font_size, bold, italic, underline, align, color });
    host.toast("點一下目標行套用格式，按住 Ctrl 可連續套用，Esc 結束。");
  }

  function paintLine(uid, pageIndex, block, key, repeat) {
    const old = ed.drafts.find(d => d.sourceBlockKey === key);
    checkpoint("格式刷", "第 " + (pageIndex + 1) + " 頁");
    const item = upsertTextEditForBlock(uid, pageIndex, block, { ...(old || blockStyle(block)), ...painter });
    // Expand both height and width for larger/wider painted typography while retaining the original cover mask.
    rewrite(item);
    fitLineRoom(uid, block, item, { resetSize: true });
    refitLineWhenFontReady(uid, block, item);
    ed.selectedId = null;
    ed.selectedBlocks.clear();
    ed.selectedBlocks.set(key, { uid, pageIndex, block });
    if (!repeat) setPainter(null);
    syncSelectionStyle();
    updateFloatingBar();
    refreshAllPageOverlays();
  }
  let previewFont = null;
  let colorGesture = null;
  let historyOffset = 0;

  // --- Edits and the document ---
  // An edit belongs to a page and not to its number, so pages can be added, moved, turned and deleted below it. Saving
  // writes the edits into the file and leaves them here, where they can still be changed. The steps of the document
  // and those of the edits are undone in the order in which they were made.
  const live = (items) => (items || []).filter((item) => item.page_index >= 0);  // Not on a page that is deleted

  // How much is drawn and not part of the open document. It can have been saved.
  function pending(tab = activeTab) {
    const data = tab === activeTab ? ed : tabDrafts.get(tab);
    const edits = live(data?.drafts).length;
    const redactions = live(data?.redactions).length;
    return { edits, redactions, total: edits + redactions };
  }

  function alike(a, b) {
    if (!a || !b) return false;
    return [...new Set([...Object.keys(a), ...Object.keys(b)])].every((key) => key === "locked" || a[key] === b[key] ||
      (typeof a[key] === "object" && typeof b[key] === "object" && JSON.stringify(a[key]) === JSON.stringify(b[key])) || (!a[key] && !b[key]));
  }

  // How many edits differ from what was saved last
  function unsaved(tab = activeTab) {
    const data = tab === activeTab ? { ...ed, track } : tabDrafts.get(tab);
    if (!data) return 0;
    const now = live(data.drafts), before = live(data.track?.saved), known = new Map(before.map((d) => [d.id, d]));
    const here = new Set(now.map((d) => d.id));
    const count = now.filter((d) => !alike(d, known.get(d.id))).length + before.filter((d) => !here.has(d.id)).length;
    return live(data.redactions).length + (count || Number(now.some((d, i) => d.id !== before[i].id)));
  }

  function settle(items) {
    for (const item of items) {
      const page = item.place === undefined && track.order?.[item.page_index];
      if (page) Object.assign(item, { place: page.place, rot: page.turned });
    }
    return items;
  }

  // The pages as they are now: every edit goes where its page went, and turns with it.
  function followPages(order) {
    const same = track.order?.length === order.length && order.every((page, i) => page.place === track.order[i].place && page.turned === track.order[i].turned);
    if (!same && track.order) {
      settle(ed.drafts);
      settle(ed.redactions);
      const at = new Map(order.map((page, i) => [page.place, i])), seen = new Set();
      const lists = [ed, { drafts: track.saved }, ...[...undo, ...redo].map((entry) => entry.before)];
      for (const item of lists.flatMap((list) => [...(list.drafts || []), ...(list.redactions || [])])) {
        if (seen.has(item) || item.place === undefined) continue;
        seen.add(item);
        item.page_index = at.get(item.place) ?? -1;
        if (item.page_index < 0) continue;
        const turned = order[item.page_index].turned, by = (turned - (item.rot || 0) + 360) % 360;
        if (by) item.turn = ((item.turn || 0) + by) % 360;
        item.rot = turned;
      }
    }
    track.order = order;
  }

  // Called with every state of the document, before it is shown.
  function follow(doc) {
    if (!doc?.has_document) return;
    if (track.session && track.session !== doc.session) {  // Another document took the place of a blank one in this tab.
      undo = [];
      redo = [];
      historyOffset = 0;
      track = newTrack();
    }
    track.session = doc.session;
    const steps = (doc.history || []).map((entry) => entry.step), here = steps.indexOf(doc.step);
    if (track.step !== null && doc.step !== track.step) {
      const last = (list) => steps.indexOf(list[list.length - 1]?.at);
      if (doc.step > track.newest) {  // Something new was done to the document. What was undone before is gone.
        redo = [];
        if (track.written.some((step) => step > track.step && step <= track.savedAt)) track.astray = true;
        track.written = track.written.filter((step) => step <= track.step);
      }
      else if (here < steps.indexOf(track.step)) while (undo.length && last(undo) > here) swapStep(false);
      else while (redo.length && (last(redo) < here || (last(redo) === here && redo[redo.length - 1].burnt))) swapStep(true);
      track.cut = false;
    }
    track.step = doc.step ?? null;
    track.newest = Math.max(track.newest, doc.step || 0);
    followPages(doc.pages.map(({ place, turned, width, height }) => ({ place, turned, width, height })));
  }

  // One step of the edits back or forward
  function swapStep(forward) {
    const entry = (forward ? redo : undo).pop(), restore = entry.before;
    entry.before = snapshot();
    (forward ? undo : redo).push(entry);
    Object.assign(ed, restore);
  }

  // What Ctrl+Z or Ctrl+Y takes next: "edit", "document" or nothing
  function nextStep(forward = false) {
    const doc = host?.getDoc?.() || {}, list = forward ? redo : undo, top = list[list.length - 1];
    if (top && top.at === track.step && !top.burnt) return "edit";
    if (!live(ed.redactions).length && (forward ? doc.can_redo && !track.cut : doc.can_undo)) return "document";
    return top && !top.burnt ? "edit" : null;
  }

  // Whether an edit of this tab comes before its document's next step back or forward. Then a step that is linked with
  // another document stays out: it would take the edit along.
  function editComesFirst(tab, forward = false) {
    const data = tab === activeTab ? { undo, redo, track } : tabDrafts.get(tab), list = (forward ? data?.redo : data?.undo) || [];
    const top = list[list.length - 1];
    return Boolean((top && top.at === data.track?.step && !top.burnt) || (forward && data?.track?.cut) || pending(tab).redactions);
  }

  const isText = (item) => item.type === "text_edit" || Boolean(item.below);

  // Whether an operation on the document leaves the edits as they are. The lines of a page are read anew once it has
  // been turned, so changes to them go into the document first. Every tool works on the document with all edits in it.
  function staysOnPages(path, payload) {
    if (path === "/api/doc/rotate") {
      const uids = new Set(payload.uids || []), pages = getDocPages();
      return !ed.drafts.some((d) => isText(d) && uids.has(pages[d.page_index]?.uid)) && !inlineEdit && !inlinePara;
    }
    return /^\/api\/doc\/(insert|insert_blank|delete|reorder|page\/export_image)$/.test(path) || path === "/api/dialogs/pick_insert_file";
  }

  const drawnOn = (uids) => live(ed.drafts).some((d) => uids.includes(getDocPages()[d.page_index]?.uid));

  const savePoint = () => snapshot().drafts;
  function markSaved(point) {
    Object.assign(track, { saved: point, savedAt: track.step || 0, astray: false });
    host?.draftsChanged?.();
  }

  function recoverySnapshot(tab) {
    const data = tab === activeTab ? ed : tabDrafts.get(tab);
    const drafts = [...(data?.drafts || [])];
    if (inlineEdit?.tab === tab && inlineChanged(inlineEdit)) {
      const { uid, pageIndex, block, input } = inlineEdit;
      const key = uid + "::" + block.id;
      const i = drafts.findIndex(d => d.sourceBlockKey === key);
      const old = drafts[i];
      const item = { id: inlineEdit.recoveryId, sourceBlockKey: key, type: "text_edit", page_index: pageIndex,
        nx: block.nx, ny: block.ny, nw: block.nw, nh: block.nh, baseline: block.baseline, ...(block.turn && { turn: block.turn }),
        ...(old || blockStyle(block)), text: input.value };
      if (!old) keepLetters(item, block);
      saveLineSize(item, block, inlineEdit);
      if (old) drafts[i] = item;
      else drafts.push(item);
    }
    if (inlinePara?.tab === tab && inlinePara.input.value !== inlinePara.para.text) {
      return { drafts: withParagraph(drafts, inlinePara.para, inlinePara.input.value), redactions: data?.redactions || [] };
    }
    return { drafts, redactions: data?.redactions || [] };
  }

  function activateTab(tab, tabs, restored) {
    const open = new Set(tabs.map(t => t.tab_id));
    for (const id of tabDrafts.keys()) if (!open.has(id)) tabDrafts.delete(id);
    if (tab === activeTab) return;
    // Whoever is marking what to black out goes on with that in the next document.
    const marking = ed.mode === "redact" && $("drawer-redact")?.classList.contains("active") && host.allows("modify");
    if (painter) setPainter(null);
    finishInline();
    dropCapture();
    restoreToolStyle();
    previewFont = colorGesture = null;
    if (activeTab && open.has(activeTab)) {
      tabDrafts.set(activeTab, {
        drafts: ed.drafts, redactions: ed.redactions, undo, redo, historyOffset, mode: ed.mode,
        fmt: ed.fmt, image: ed.pendingImageDataUrl, aspect: ed.pendingImageAspect,
        label: ed.pendingImageLabel,
        stamp: ed.pendingStamp, stampForm: stampForm(),
        drawing: drawingStyle(),
        ocrResult: ed.ocrResult,
        redactLabel: $("redact-label").value, redactColor: $("redact-color").value,
        redactSearch: $("redact-search-input").value,
        track,
      });
    }
    const saved = tabDrafts.get(tab);
    tabDrafts.delete(tab);
    activeTab = tab;
    setTimeout(releasePictures);
    historyOffset = saved?.historyOffset || 0;
    track = { ...newTrack(), ...saved?.track };
    undo = saved?.undo || [];
    redo = saved?.redo || [];
    ed.drafts = restored?.drafts || saved?.drafts || [];
    ed.redactions = restored?.redactions || saved?.redactions || [];
    showOcrResult(saved?.ocrResult);
    ed.mode = saved?.mode || (marking ? "redact" : null);
    ed.fmt = saved?.fmt || { ...ed.fmt };
    ed.pendingImageDataUrl = saved?.image || null;
    ed.pendingImageAspect = saved?.aspect || 2;
    ed.pendingImageLabel = saved?.label || "";
    ed.pendingStamp = saved?.stamp || null;
    loadStampForm(saved?.stampForm);
    $("brush-opacity").max = ed.mode === "highlight" ? 85 : 100;
    $("brush-opacity").value = (saved?.drawing?.opacity ?? 1) * 100;
    $("brush-width").value = saved?.drawing?.stroke_width ?? 2;
    $("brush-pattern").value = saved?.drawing?.dashed ? "dash" : "solid";
    $("ann-color").value = saved?.drawing?.color || "#e11d48";
    $("redact-label").value = saved?.redactLabel || "";
    $("redact-color").value = saved?.redactColor || "#000000";
    $("redact-search-input").value = saved?.redactSearch || "";
    ed.selectedId = null;
    ed.selectedBlocks.clear();
    selectionRequest++;
    closeEditorModals();
    $("fmt-font-size").value = ed.fmt.font_size;
    for (const id of formTyped.keys()) if (!open.has(id)) formTyped.delete(id);
    if (formsShown()) setTimeout(() => { if (formsShown()) loadFormFields(); });  // The fields of this document
  }

  function snapshot() {
    settle(ed.drafts);
    settle(ed.redactions);
    // Completed strokes and image strings never mutate. Share these large
    // values while copying mutable geometry, text and styling for each item.
    return { drafts: ed.drafts.map(d => ({ ...d })), redactions: ed.redactions.map(d => ({ ...d })) };
  }

  let maxDraftHistory = 50;

  function setHistoryLimit(limit) {
    const n = Number(limit);
    maxDraftHistory = n === 1 ? 1 : n === 10 ? 10 : 50;
    let trimmed = false;
    while (undo.length > maxDraftHistory) {
      undo.shift();
      historyOffset++;
      trimmed = true;
    }
    if (trimmed) renderHistory();
  }

  function checkpoint(label = TYPE_LABELS[ed.mode] || "修改批註", detail = "") {
    const time = new Date().toTimeString().slice(0, 8);
    undo.push({ before: snapshot(), label, detail, time, at: track.step });
    while (undo.length > maxDraftHistory) {
      undo.shift();
      historyOffset++;
    }
    dropRedo();
    if (pictureUrls.size > 20) setTimeout(releasePictures);
  }

  // After something new, neither the edits nor the steps of the document that were undone come back.
  function dropRedo() {
    redo = [];
    track.cut = Boolean(host?.getDoc?.().can_redo);
  }

  function historyState() {
    return { canUndo: nextStep() !== null, canRedo: nextStep(true) !== null };
  }

  function jumpHistory(index) {
    if (inlineBoxEdit) finishInlineTextBox(false);
    if (index < 0 || index > undo.length + redo.length || index === undo.length) return false;
    previewFont = colorGesture = null;
    const several = [...ed.chosen];
    while (index !== undo.length) swapStep(index > undo.length);
    // A line or shape stays selected, so after an undo it can be tried again.
    if (!ed.drafts.some((d) => d.id === ed.selectedId && DRAWING_MODES.includes(d.type))) ed.selectedId = null;
    if (several.length) chooseOnly(several);
    selectionRequest++;
    styleShown = null;
    restyling = "";
    syncSelectionStyle();
    updateFloatingBar();
    refreshAllPageOverlays();
    window.dispatchEvent(new Event("foldpdf-history"));
    return true;
  }

  // False when the step belongs to the document
  function stepHistory(forward = false) {
    if (inlineBoxEdit) finishInlineTextBox(false);
    return nextStep(forward) === "edit" && jumpHistory(undo.length + (forward ? 1 : -1));
  }

  // What Ctrl+Z or Ctrl+Y does. Steps of one action go together: pictures on several pages, and the page added for them.
  function takeStep(forward = false) {
    if (inlineBoxEdit) finishInlineTextBox(false);
    const next = nextStep(forward), top = (forward ? redo : undo).at(-1);
    if (next === "edit" && !top.group) return stepHistory(forward);
    if (next === "edit" || (next && forward && top?.newPage)) return stepGroup(forward);
    return next ? host.stepDocument(forward) : false;
  }

  async function stepGroup(forward) {
    const list = () => (forward ? redo : undo), { group } = list().at(-1);
    let added = false;
    while (list().at(-1)?.group === group) {
      const { newPage } = list().at(-1);
      if (forward && newPage && !await host.stepDocument(true)) return false;
      if (!stepHistory(forward)) return false;
      added ||= forward && newPage;
      if (!forward && newPage && !await host.stepDocument(false)) return false;
    }
    if (added) host.showPage(getDocPages()[ed.drafts.at(-1).page_index]?.uid);  // There it goes on, as when they were pasted.
    return true;
  }

  // From the list of steps: all the way there, together with the steps of the document in between
  async function walkHistory(index) {
    for (let left = undo.length + redo.length + 100; left && index !== undo.length; left--) {
      const forward = index > undo.length;
      const before = undo.length;
      if (!await takeStep(forward)) return;
      if (forward ? before < index && undo.length > index : before > index && undo.length < index) return;  // It was in the middle of one action.
    }
  }

  function renderHistory() {
    const list = $("edit-history");
    const entries = [{ label: historyOffset ? "最早保留的狀態" : "目前 PDF", detail: "", time: "" }, ...undo, ...redo.slice().reverse()];
    const countEl = $("edit-history-count");
    if (countEl) countEl.textContent = undo.length + redo.length ? `共 ${undo.length + redo.length} 步` : "尚無草稿";
    list.replaceChildren();
    entries.forEach(({ label, detail, time }, index) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.setAttribute("aria-current", String(index === undo.length));
      btn.classList.toggle("future", index > undo.length);
      const top = document.createElement("span");
      top.className = "history-row-top";
      const title = document.createElement("span");
      title.textContent = label;
      top.appendChild(title);
      if (time) {
        const tm = document.createElement("time");
        tm.textContent = time;
        top.appendChild(tm);
      }
      btn.appendChild(top);
      if (detail) {
        const info = document.createElement("small");
        info.textContent = detail;
        btn.appendChild(info);
      }
      btn.addEventListener("click", () => walkHistory(index));
      list.appendChild(btn);
    });
    const current = list.children[undo.length];
    if (current?.offsetHeight) list.scrollTop = current.offsetTop - list.clientHeight / 2;
  }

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

  // --- Font Catalog & Live Browser @font-face Loader ---
  function ensureWebFontLoaded(fontId) {
    if (!fontId) return;
    const entry = ed.fontsById.get(fontId);
    if (!entry || !entry.web_font_url || ed.loadedFontFaces.has(fontId)) return;
    ed.loadedFontFaces.add(fontId);
    let styleEl = $("foldpdf-dynamic-fonts");
    if (!styleEl) {
      styleEl = document.createElement("style");
      styleEl.id = "foldpdf-dynamic-fonts";
      document.head.appendChild(styleEl);
    }
    const tok = (window.__FOLDPDF_BOOTSTRAP__ && window.__FOLDPDF_BOOTSTRAP__.token) || "";
    const url = `${entry.web_font_url}?token=${encodeURIComponent(tok)}`;
    styleEl.appendChild(
      document.createTextNode(
        `@font-face { font-family: "${entry.css_family}"; src: url("${url}") format("truetype"); font-display: swap; }\n`
      )
    );
  }

  function getCssFontFamily(fontId) {
    const entry = ed.fontsById.get(fontId || ed.fmt.font_id);
    if (!entry) return '"Microsoft JhengHei", "Noto Sans TC", sans-serif';
    ensureWebFontLoaded(entry.id);
    const fallback = ed.fonts.filter(f => f.category === "builtin" && f.id !== entry.id)
      .map(f => JSON.stringify(f.css_family));
    return [JSON.stringify(entry.css_family), ...fallback, '"Microsoft JhengHei"', 'sans-serif'].join(", ");
  }

  function getFontLabel(fontId) {
    const entry = ed.fontsById.get(fontId);
    return entry ? entry.label : "預設繁中字型";
  }

  let defaultFont = "";

  async function loadFontCatalog(refresh = false) {
    try {
      const res = await host.apiGet(refresh ? "/api/fonts?refresh=1" : "/api/fonts");
      ed.fonts = res.fonts || [];
      ed.fontsById.clear();
      ed.fonts.forEach((f) => ed.fontsById.set(f.id, f));

      // Preload bundled open-source fonts for instant WYSIWYG canvas rendering
      ed.fonts.filter((f) => f.category === "builtin").forEach((f) => ensureWebFontLoaded(f.id));

      defaultFont = res.default || "";
      if (!ed.fontsById.has(ed.fmt.font_id) && ed.fonts.length) {
        ed.fmt.font_id = ed.fontsById.has(res.default) ? res.default : ed.fonts[0].id;
      }
      populateAllFontPickers();
      syncFontFormatUI();
      if (refresh) {
        const sysCnt = ed.fonts.filter((f) => f.category === "system").length;
        const biCnt = ed.fonts.filter((f) => f.category === "builtin").length;
        host.toast(`已重新掃描字型：內建 ${biCnt} 套開源繁中 + 電腦系統 ${sysCnt} 套。`, "success");
      }
    } catch {
      // ignore on offline boot error
    }
  }

  // Native option menus on Windows can ignore font-family. Keep the select
  // as the source of truth for the existing toolbar and keyboard bindings.
  function initFontPreview() {
    const select = $("fmt-font-select");
    const trigger = $("font-preview-trigger");
    const menu = $("font-preview-menu");
    // Keep the fixed popup outside the scrolling format strip.
    document.body.appendChild(menu);
    const search = $("font-preview-search");
    const list = $("font-preview-list");
    const preview = (id) => {
      if (previewFont === id) return;
      previewFont = id;
      if (inlineBoxEdit && inlineBoxEdit.item.id === ed.selectedId) {
        inlineBoxEdit.textarea.style.fontFamily = getCssFontFamily(id || inlineBoxEdit.item.font_id);
        return;
      }
      const pages = new Set(Array.from(ed.selectedBlocks.values(), v => v.uid));
      if (ed.selectedId) {
        const selected = ed.drafts.find(d => d.id === ed.selectedId);
        if (selected) pages.add(getDocPages()[selected.page_index]?.uid);
      }
      pages.forEach(renderOverlayForPage);
    };
    const close = (focus) => {
      preview(null);
      menu.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      if (focus) trigger.focus();
    };
    const draw = () => {
      preview(null);
      const term = search.value.trim().toLowerCase();
      list.replaceChildren();
      for (const group of select.querySelectorAll("optgroup")) {
        const options = Array.from(group.children).filter(opt => opt.textContent.toLowerCase().includes(term));
        if (!options.length) continue;
        const title = document.createElement("div");
        title.className = "font-preview-heading";
        title.textContent = group.label;
        list.appendChild(title);
        for (const opt of options) {
          const font = ed.fontsById.get(opt.value);
          const row = document.createElement("button");
          row.type = "button";
          row.className = "font-preview-row";
          row.setAttribute("aria-pressed", String(opt.selected));
          const name = document.createElement("span");
          name.textContent = opt.textContent;
          const sample = document.createElement("span");
          sample.textContent = "繁體中文 Aa 123";
          sample.style.fontFamily = font.category === "builtin" ? getCssFontFamily(font.id) : JSON.stringify(font.css_family);
          if (font.label.endsWith(" Bold")) sample.style.fontWeight = "700";
          row.append(name, sample);
          row.addEventListener("pointerenter", () => preview(font.id));
          row.addEventListener("focus", () => preview(font.id));
          row.addEventListener("click", () => {
            previewFont = null;
            select.value = opt.value;
            select.dispatchEvent(new Event("change", { bubbles: true }));
            close(true);
          });
          list.appendChild(row);
        }
      }
      if (!list.children.length) list.textContent = "找不到符合的字型";
      list.scrollTop = 0;
    };
    trigger.addEventListener("click", () => {
      if (!menu.hidden) return close(true);
      search.value = "";
      draw();
      const rect = trigger.getBoundingClientRect();
      menu.hidden = false;
      menu.style.left = Math.max(4, Math.min(rect.left, window.innerWidth - menu.offsetWidth - 8)) + "px";
      const below = window.innerHeight - rect.bottom - 12, above = below < 260 && rect.top > below;  // The bar can be at the bottom.
      menu.style.top = above ? "auto" : rect.bottom + 4 + "px";
      menu.style.bottom = above ? window.innerHeight - rect.top + 4 + "px" : "auto";
      menu.style.maxHeight = Math.max(90, above ? Math.min(460, rect.top - 12) : below) + "px";
      trigger.setAttribute("aria-expanded", "true");
      search.focus();
      list.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest" });
    });
    list.addEventListener("pointerleave", () => preview(null));
    search.addEventListener("input", draw);
    menu.addEventListener("keydown", (ev) => {
      ev.stopPropagation();
      if (ev.key === "Escape") {
        close(true);
      } else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        const items = [search, ...list.querySelectorAll("button")];
        const index = items.indexOf(document.activeElement);
        items[index + (ev.key === "ArrowDown" ? 1 : -1)]?.focus();
      } else if (ev.key === "Enter" && ev.target === search) {
        list.querySelector("button")?.click();
      }
    });
    const away = ev => {
      if (!menu.hidden && !menu.contains(ev.target) && !trigger.contains(ev.target)) close(false);
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    window.addEventListener("resize", () => close(false));
    closeFontMenu = () => { if (!menu.hidden) close(false); };
  }

  let closeFontMenu = () => {};
  function toggleMoreFormats(open) {
    $("wf-more").classList.toggle("open", open);
    $("wf-more-btn").setAttribute("aria-expanded", String(open));
  }

  // Clicks in the other split document never reach this window, so the host closes menus explicitly.
  function closeToolMenus() {
    closeFontMenu();
    toggleMoreFormats(false);
  }

  function initMoreFormats() {
    const box = $("wf-more"), button = $("wf-more-btn");
    button.addEventListener("click", () => toggleMoreFormats(!box.classList.contains("open")));
    document.addEventListener("pointerdown", ev => {
      if (!box.contains(ev.target) && !button.contains(ev.target)) toggleMoreFormats(false);
    });
    document.addEventListener("keydown", ev => {
      if (ev.key !== "Escape" || !box.classList.contains("open")) return;
      ev.stopImmediatePropagation();
      ev.preventDefault();
      toggleMoreFormats(false);
      button.focus();
    }, true);
  }

  // A wide split pane shows the colours in the row. A narrower one keeps them in the menu.
  function setPaneTools(compact, roomy) {
    const col = $("reader-main-col"), colors = $("wf-color-group"), more = $("wf-more");
    col.classList.toggle("pane-tools", compact);
    col.classList.toggle("is-roomy", compact && roomy);
    if (compact && roomy) {
      if (colors.parentElement === more) $("wf-more-btn").before(colors);
    } else if (colors.parentElement !== more) {
      $("wf-sel-sep").before(colors);
    }
    closeToolMenus();
  }

  function populateAllFontPickers() {
    const builtins = ed.fonts.filter((f) => f.category === "builtin");
    const systems = ed.fonts.filter((f) => f.category === "system");

    document.querySelectorAll("select[data-font-picker]").forEach((sel) => {
      const prev = sel.value || ed.fmt.font_id;
      sel.innerHTML = "";
      if (builtins.length) {
        const og = document.createElement("optgroup");
        og.label = `內建開源繁中字型（免費商用 • ${builtins.length} 套）`;
        builtins.forEach((f) => {
          const opt = document.createElement("option");
          opt.value = f.id;
          opt.textContent = f.label;
          og.appendChild(opt);
        });
        sel.appendChild(og);
      }
      if (systems.length) {
        const og = document.createElement("optgroup");
        og.label = `電腦已安裝字型（系統字型 • ${systems.length} 套）`;
        systems.forEach((f) => {
          const opt = document.createElement("option");
          opt.value = f.id;
          opt.textContent = f.label;
          og.appendChild(opt);
        });
        sel.appendChild(og);
      }
      if (!builtins.length && !systems.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "預設繁中字型";
        sel.appendChild(opt);
      }
      if (prev && ed.fontsById.has(prev)) {
        sel.value = prev;
      } else if (ed.fonts.length) {
        sel.value = ed.fonts[0].id;
      }
    });
  }

  function ownFontName() {
    const first = ed.selectedBlocks.values().next().value;
    if (!first || first.block.font_here !== false || !first.block.font_name) return "";
    const draft = ed.drafts.find((d) => d.sourceBlockKey === first.uid + "::" + first.block.id);
    return (draft ? typeof draft.in_place === "string" : ed.fmt.font_id === first.block.font_id) ? first.block.font_name : "";
  }

  function syncFontFormatUI() {
    const selTop = $("fmt-font-select");
    const sizes = $("fmt-font-size");
    if (ed.fmt.font_size && !Array.from(sizes.options).some(opt => opt.value === ed.fmt.font_size)) {
      sizes.add(new Option(ed.fmt.font_size + " pt", ed.fmt.font_size));
    }
    // How large the letters are in the document
    const sizesNow = new Set([...ed.selectedBlocks.values()].map(({ block }) => Math.round((block.font_size || 0) * 10) / 10).filter(Boolean));
    sizes.options[0].textContent = sizesNow.size > 1 ? "多種字級" : sizesNow.size ? `原 ${[...sizesNow][0]} pt` : "原字級";
    sizes.value = ed.fmt.font_size;
    if (selTop && ed.fmt.font_id) selTop.value = ed.fmt.font_id;

    const trigger = $("font-preview-trigger");
    if (trigger) {
      // A line keeps the font of the document until another one is chosen, also when this computer does not have it.
      const own = ownFontName();
      trigger.textContent = own || getFontLabel(ed.fmt.font_id);
      trigger.title = own ? `文件的字型是「${own}」，這台電腦沒有安裝。原本的字不變，新加的字若文件裡沒有，會用「${getFontLabel(ed.fmt.font_id)}」。` : trigger.textContent;
      trigger.style.fontFamily = getCssFontFamily(ed.fmt.font_id);
      trigger.style.fontWeight = trigger.textContent.endsWith(" Bold") ? "700" : "400";
    }
    const btnB = $("btn-fmt-bold");
    const btnI = $("btn-fmt-italic");
    const btnU = $("btn-fmt-underline");
    if (btnB) btnB.classList.toggle("active", ed.fmt.bold);
    if (btnI) btnI.classList.toggle("active", ed.fmt.italic);
    if (btnU) btnU.classList.toggle("active", ed.fmt.underline);

    document.querySelectorAll("[data-fmt-align]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.fmtAlign === ed.fmt.align);
    });

    $("fmt-line-spacing").value = ed.fmt.line_spacing;
    if ($("fmt-fg-color")) $("fmt-fg-color").value = ed.fmt.color;
    if ($("fmt-bg-color")) $("fmt-bg-color").value = ed.fmt.bg_color;

    updateSelectedBlockButtons();
  }

  function updateSelectedBlockButtons() {
    const count = ed.selectedBlocks.size;
    const clearBtn = $("btn-te-clear-sel");
    clearBtn.disabled = count === 0;
    $("status-selection").textContent = count ? "已選 " + count + " 段" : "";
  }

  function _parseHexRgb(hexStr) {
    const m = /^#?([0-9a-f]{6})$/i.exec(String(hexStr || "").trim());
    if (!m) return null;
    const n = parseInt(m[1], 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  function _relLuminance(r, g, b) {
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  }

  // Infer paper and ink colors from the displayed PDF, including light text on
  // flat or gradient dark headers. Ignore busy photos unless ink is light.
  function sampleLineColors(img, block) {
    if (!img?.naturalWidth || block.bg_color) return;
    const at = shownBox(block, block.turn), lying = block.turn % 180;
    const cw = Math.max(4, Math.min(lying ? 64 : 512, Math.ceil(at.nw * img.naturalWidth)));
    const ch = Math.max(4, Math.min(lying ? 512 : 64, Math.ceil(at.nh * img.naturalHeight)));
    const canvas = document.createElement("canvas");
    canvas.width = cw;
    canvas.height = ch;
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(img, at.nx * img.naturalWidth, at.ny * img.naturalHeight,
      at.nw * img.naturalWidth, at.nh * img.naturalHeight, 0, 0, cw, ch);
    const pixels = ctx.getImageData(0, 0, cw, ch).data;
    const hex = rgb => "#" + rgb.toString(16).padStart(6, "0");

    const counts = new Map();
    let paper = null, most = 0;
    for (let i = 0; i < pixels.length; i += 4) {
      const rgb = (pixels[i] << 16) | (pixels[i + 1] << 8) | pixels[i + 2];
      const count = (counts.get(rgb) || 0) + 1;
      counts.set(rgb, count);
      if (count > most) { most = count; paper = rgb; }
    }

    const knownInk = _parseHexRgb(block.ink_color || block.color);
    const knownInkLum = knownInk ? _relLuminance(knownInk[0], knownInk[1], knownInk[2]) : null;
    let paperRgb = null;

    if (most >= cw * ch * 0.45 && paper !== null) {
      paperRgb = [(paper >> 16) & 255, (paper >> 8) & 255, paper & 255];
    } else {
      // Smooth gradient, subtle card tint, or JPEG-compressed header: sample perimeter pixels.
      const rs = [], gs = [], bs = [];
      const padY = Math.min(2, Math.max(1, Math.floor(ch / 6)));
      const padX = Math.min(2, Math.max(1, Math.floor(cw / 16)));
      for (let y = 0; y < ch; y++) {
        for (let x = 0; x < cw; x++) {
          if (y >= padY && y < ch - padY && x >= padX && x < cw - padX) continue;
          const idx = (y * cw + x) * 4;
          const r = pixels[idx], g = pixels[idx + 1], b = pixels[idx + 2];
          if (knownInk) {
            const dInk = Math.abs(r - knownInk[0]) + Math.abs(g - knownInk[1]) + Math.abs(b - knownInk[2]);
            if (dInk < 48) continue;
          }
          rs.push(r); gs.push(g); bs.push(b);
        }
      }
      if (!rs.length) return;
      rs.sort((a, b) => a - b);
      gs.sort((a, b) => a - b);
      bs.sort((a, b) => a - b);
      const mid = rs.length >> 1;
      const mr = rs[mid], mg = gs[mid], mb = bs[mid];
      let devSum = 0;
      for (let i = 0; i < rs.length; i++) {
        devSum += Math.abs(rs[i] - mr) + Math.abs(gs[i] - mg) + Math.abs(bs[i] - mb);
      }
      const meanDev = devSum / rs.length;
      const inkDist = knownInk ? Math.abs(mr - knownInk[0]) + Math.abs(mg - knownInk[1]) + Math.abs(mb - knownInk[2]) : 0;
      // Accept smooth gradients / uniform noisy backgrounds, or any darker background behind light text.
      if (meanDev > 75 && !(knownInkLum !== null && knownInkLum >= 0.62 && inkDist >= 70)) return;
      paperRgb = [mr, mg, mb];
      paper = (mr << 16) | (mg << 8) | mb;
    }

    block.bg_color = hex(paper);
    if (!knownInk) {
      let ink = null, contrast = 0;
      for (const [rgb, count] of counts) {
        if (count < 2) continue;
        const distance = Math.abs(((rgb >> 16) & 255) - paperRgb[0]) +
          Math.abs(((rgb >> 8) & 255) - paperRgb[1]) + Math.abs((rgb & 255) - paperRgb[2]);
        if (distance > contrast) { ink = rgb; contrast = distance; }
      }
      if (ink !== null && contrast >= 60) block.color = hex(ink);
    }
  }

  // The closest font to that of the line. Scanned lines do not have one.
  function matchFont(block) {
    return block.font_id || ed.fmt.font_id;
  }

  // New text on a page looks like the text that is there: the font most of its letters are in. Scans have none.
  const pageFonts = new Map(), pickedFonts = new Map();

  function findPageFont(uid) {
    if (!uid) return Promise.resolve("");
    const key = uid + ":" + host.getDoc().revision;
    if (!pageFonts.has(key)) {
      if (pageFonts.size > 300) pageFonts.clear();
      const tab = activeTab;
      const asked = Promise.resolve(ed.textBlocksByUid.get(uid) ||
        host.apiGet(`/api/doc/page/${encodeURIComponent(uid)}/text_blocks`).then((res) => res.blocks || [])).then((blocks) => {
        const letters = new Map(), chinese = (text) => /[\u4e00-\u9fff]/.test(text);
        // A font for numbers and English does not have the Chinese letters, so lines with them decide.
        const some = blocks.some((b) => b.font_id && chinese(b.text));
        for (const { font_id, text } of blocks) if (font_id && (!some || chinese(text))) letters.set(font_id, (letters.get(font_id) || 0) + text.length);
        const font = [...letters].sort((a, b) => b[1] - a[1])[0]?.[0] || "";
        pageFonts.set(key, { font, tab });
        return font;
      }).catch(() => { pageFonts.delete(key); return ""; });
      pageFonts.set(key, { asked, tab });
    }
    const found = pageFonts.get(key);
    return found.asked || Promise.resolve(found.font);
  }

  // What was picked for the last text box of this document, else the font of the page or of another page of it
  function fontForNewText(uid) {
    const found = pageFonts.get(uid + ":" + host.getDoc().revision)?.font ||
      [...pageFonts.values()].findLast((page) => page.tab === activeTab && page.font)?.font;
    return [pickedFonts.get(activeTab), found, defaultFont].find((id) => ed.fontsById.has(id)) || ed.fmt.font_id;
  }

  // The page was not read yet when the box was drawn.
  async function followPageFont(item, uid) {
    const before = item.font_id;
    await findPageFont(uid);
    const font = fontForNewText(uid);
    if (item.font_id !== before || font === before || !ed.drafts.includes(item)) return;
    item.font_id = font;
    item.summaryLabel = `文字方塊 (${getFontLabel(font)})`;
    if (inlineBoxEdit?.item === item) inlineBoxEdit.textarea.style.fontFamily = getCssFontFamily(font);
    else renderOverlayForPage(uid);
    syncSelectionStyle();
  }

  function blockStyle(block) {
    const fg = block.ink_color || block.color || "#202124";
    let bg = block.bg_color;
    if (!bg) {
      const rgb = _parseHexRgb(fg);
      bg = rgb && _relLuminance(rgb[0], rgb[1], rgb[2]) > 0.72 ? "#1e293b" : "#ffffff";
    }
    return { font_id: matchFont(block), font_size: block.font_size || 12, bold: !!block.bold,
      italic: !!block.italic, underline: false, align: "left", color: fg, bg_color: bg };
  }

  function syncSelectionStyle() {
    const first = ed.selectedBlocks.values().next().value;
    const item = first
      ? ed.drafts.find(d => d.sourceBlockKey === first.uid + "::" + first.block.id)
      : ed.drafts.find(d => d.id === ed.selectedId);
    const style = item || (first && blockStyle(first.block));
    if (style && (!item || ["text_edit", "textbox"].includes(item.type))) {
      for (const key of Object.keys(ed.fmt)) ed.fmt[key] = style[key] ?? ed.fmt[key];
      if (item?.type === "textbox") ed.fmt.line_spacing = boxSpacing(item);
      ed.fmt.font_size = item?.font_size && item.font_size !== first?.block.font_size ? String(item.font_size) : "";
    }
    syncFontFormatUI();
  }

  // --- Stamp Generator (High-DPI Transparent PNG on Offscreen Canvas) ---
  function localStampDate() {
    const now = new Date();
    return [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(n => String(n).padStart(2, "0")).join("-");
  }

  function stampForm() {
    return { text: $("stamp-custom-text").value, color: $("stamp-color").value, shape: $("stamp-shape").value,
      mode: $("stamp-date-mode").value, format: $("stamp-date-format").value, date: $("stamp-date").value };
  }

  function loadStampForm(form = {}) {
    $("stamp-custom-text").value = form.text ?? "已核准";
    $("stamp-color").value = form.color || "#c81e1e";
    $("stamp-shape").value = form.shape || "rect";
    $("stamp-date-mode").value = form.mode || "today";
    $("stamp-date-format").value = form.format || "slash";
    $("stamp-date-format").disabled = form.mode === "none";
    $("stamp-date").value = form.date || "";
    $("stamp-date").hidden = form.mode !== "custom";
  }

  function formatStampDate(value, format) {
    const [year, month, day] = value.split("-");
    if (format === "roc") {
      const era = year > 1911 ? "民國" + (year - 1911) : "民前" + (1912 - year);
      return era + "年" + month + "月" + day + "日";
    }
    if (format === "chinese") return year + "年" + month + "月" + day + "日";
    return format === "dash" ? value : value.replaceAll("-", "/");
  }

  function stampDate(reportError = true) {
    const mode = $("stamp-date-mode").value;
    if (mode === "none") return "";
    const field = $("stamp-date");
    if (mode === "custom" && !field.validity.valid) {
      if (reportError) {
        host.toast("請選擇有效的印章日期。", "error");
        field.focus();
      }
      return null;
    }
    return formatStampDate(mode === "custom" ? field.value : localStampDate(), $("stamp-date-format").value);
  }

  function updateStampHint() {
    if (ed.mode !== "stamp" || !ed.pendingStamp) return;
    const date = stampDate(false);
    $("editor-mode-hint").textContent = date === null ? "請選擇有效的印章日期" :
      `${ed.pendingImageLabel} · ${date || "不顯示日期"} · 點擊頁面蓋章`;
  }

  function generateStampPng({ text, color, shape }, dateStr) {
    const label = (text || "已核准").trim();
    const ink = color || "#C81E1E";
    const includeDate = Boolean(dateStr);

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

  // Signature images stay in the local user profile, independent of HTTP port.
  let signatureRequest = 0;
  async function renderSavedSignatures(action = {}) {
    const request = ++signatureRequest;
    try {
      const { signatures } = await host.apiPost("/api/workspace/signature", action);
      if (request !== signatureRequest) return;
      const box = $("saved-sig-list");
      box.replaceChildren();
      for (const sig of signatures) {
        const row = document.createElement("div");
        row.className = "saved-sig-item";
        row.innerHTML = `
          <button class="btn btn-ghost use-sig" title="點選後放置到文件"><img alt="" /><span></span></button>
          <button class="btn btn-xs btn-ghost rename-sig">改名</button>
          <button class="btn btn-xs btn-ghost btn-danger-text btn-del-sig">刪除</button>`;
        row.querySelector("img").src = sig.dataUrl;
        row.querySelector("span").textContent = sig.name;
        row.querySelector(".use-sig").onclick = () => armImagePlacement("signature", sig.dataUrl, sig.aspect, sig.name);
        row.querySelector(".rename-sig").onclick = async () => {
          const raw = await window.foldpdfPrompt("重新命名簽名", sig.name, { message: "請輸入新的簽名名稱：", placeholder: "例如：主管核准簽名" });
          const name = raw?.trim();
          if (name) renderSavedSignatures({ action: "rename", id: sig.id, name });
        };
        row.querySelector(".btn-del-sig").onclick = async () => {
          if (await window.foldpdfConfirm("從本機刪除「" + sig.name + "」？", { title: "刪除已儲存簽名", okText: "確定刪除", danger: true })) {
            renderSavedSignatures({ action: "delete", id: sig.id });
          }
        };
        box.appendChild(row);
      }
    } catch (err) {
      host.toast("無法更新簽名清單，" + err.message, "error");
    }
  }

  function armImagePlacement(kind, dataUrl, aspect, label, stamp = null) {
    if (!hasDoc()) {
      host.toast("請先開啟一份 PDF 文件。", "error");
      return;
    }
    ed.pendingStamp = stamp;
    ed.pendingImageDataUrl = dataUrl;
    ed.pendingImageAspect = aspect || 2.0;
    ed.pendingImageLabel = label || TYPE_LABELS[kind] || "圖片";
    setMode(kind);
    host.toast(`已備妥「${ed.pendingImageLabel}」，請直接點擊中央 PDF 頁面放置。`, "success");
  }

  // --- Mode & Floating Bar Management ---
  // What the author of the document has to allow for it
  const changeOf = (mode) => (["text_edit", "text_cover", "redact"].includes(mode) ? "modify" : "annotate");

  const forbidden = (mode) => mode !== "capture" && !host.allows(changeOf(mode));

  let lineColor = "";
  function setMode(mode) {
    if (painter) setPainter(null);
    if (mode && !hasDoc()) {
      if (host?.onModeChanged && host?.hasSplitDocument?.()) {
        host.onModeChanged(mode);
        return;
      }
      host.toast("請先開啟一份 PDF 文件再使用此工具。", "error");
      return;
    }
    if (mode && forbidden(mode) && host.inUse()) {
      host.askUnlock(() => setMode(mode));
      if (!mirroring) return;
      // Chosen for both sides of a split, and allowed on the other one. Here the page itself asks.
    }
    selectionRequest++;
    finishInline();
    dropCapture();
    ed.selectedId = null;
    ed.mode = mode || null;
    if (ed.mode !== "text_edit") {
      ed.selectedBlocks.clear();
    }
    if (ed.mode) host.modeStarting?.(ed.mode);
    if (ed.mode && host.ensureReaderView) {
      host.ensureReaderView();
    }

    restoreToolStyle();
    $("brush-opacity").max = mode === "highlight" ? 85 : 100;
    $("brush-opacity").value = mode === "highlight" ? 36 : 100;
    const colInput = $("ann-color");
    if (colInput) {
      // Text boxes, marks and notes have colors of their own. A line drawn afterwards has the one of the lines before.
      if (["highlight", "textbox", "note"].includes(ed.mode)) lineColor ||= colInput.value;
      else if (["line", "arrow", "ellipse"].includes(ed.mode) && lineColor) colInput.value = lineColor;
      if (DRAWING_MODES.includes(ed.mode) && ed.mode !== "highlight") lineColor = "";
      if (ed.mode === "highlight") colInput.value = "#FDE047";
      else if (ed.mode === "underline" || ed.mode === "ink") colInput.value = "#E11D48";
      else if (ed.mode === "rect") colInput.value = "#00695F";
      else if (ed.mode === "textbox") colInput.value = ed.fmt.color || "#202124";
      else if (ed.mode === "note") colInput.value = noteLook().color;
    }

    if (["textbox", "text_cover", "note"].includes(ed.mode)) findPageFont(host.getCurrentUid());
    if (ed.mode === "text_edit") {
      ed.pageElements.forEach(watchPage);
    } else {
      ed.pageObserver?.disconnect();
    }
    updateFloatingBar();
    refreshAllPageOverlays();
    if (!mirroring) host?.onModeChanged?.(ed.mode, ed.mode ? placement() : null);
  }

  // Follow the other split document without reporting the change back to it.
  let mirroring = false;
  function mirrorMode(mode, prepared) {
    if ((ed.mode || "") === (mode || "") && !prepared) return;
    if (prepared) {
      ed.pendingStamp = prepared.stamp;
      ed.pendingImageDataUrl = prepared.dataUrl;
      ed.pendingImageAspect = prepared.aspect;
      ed.pendingImageLabel = prepared.label;
      loadStampForm(prepared.form);
    }
    mirroring = true;
    try {
      if (!mode || hasDoc()) setMode(mode);
    } finally {
      mirroring = false;
    }
  }

  function placement() {
    if (!["stamp", "signature", "image"].includes(ed.mode)) return null;
    return {
      stamp: ed.pendingStamp, dataUrl: ed.pendingImageDataUrl, aspect: ed.pendingImageAspect,
      label: ed.pendingImageLabel, form: stampForm(),
    };
  }

  function updateFloatingBar() {
    const bar = $("editor-floating-bar");
    if (!bar) return;
    const text = ed.mode === "text_edit";
    const selected = ed.drafts.find(d => d.id === ed.selectedId && !d.locked);
    showGroupBar();
    const hasActiveTextBox = Boolean(inlineBoxEdit || selected?.type === "textbox");
    const typography = text || hasActiveTextBox;
    // A line or shape that is selected shows the same settings as the tool it was drawn with.
    const object = styledObject();
    const stroke = object ? !["highlight", "note", "textmark"].includes(object.type) : ["ink", "underline", "line", "arrow", "rect", "ellipse"].includes(ed.mode);
    const drawing = object ? object.type !== "note" : stroke || ed.mode === "highlight";
    if (object) showObjectStyle(bar, object);
    bar.classList.toggle("for-object", Boolean(object));
    const meta = MODE_META[ed.mode];
    bar.classList.toggle("hidden", !(ed.mode || object) || typography);
    bar.classList.toggle("mode-redact", ed.mode === "redact");
    $("editor-mode-pill").textContent = object ? objectName(object) : meta?.pill || "";
    $("editor-mode-hint").textContent = drawing ? "" : meta?.hint || "";
    updateStampHint();
    $("draw-color").classList.toggle("hidden", !drawing && ed.mode !== "note" && !object);
    $("brush-settings").classList.toggle("hidden", !stroke);
    $("draw-pattern").classList.toggle("hidden", !stroke);
    $("draw-opacity").classList.toggle("hidden", !drawing);
    $("opacity-value").value = $("brush-opacity").value + "%";
    $("btn-canvas-commit").classList.toggle("hidden", ed.mode !== "redact");
    $("btn-canvas-commit").disabled = !ed.redactions.length;
    $("btn-canvas-exit").textContent = ed.mode === "text_cover" ? "取消遮蓋" : "完成";
    updateTextHint();
    const format = $("word-format-bar"), over = !ed.mode && hasActiveTextBox;
    format.classList.toggle("hidden", !typography);
    if (over && !format.classList.contains("for-object")) keepClear(format, selected || inlineBoxEdit.item);
    format.classList.toggle("for-object", over);
    for (const id of ["wf-sel-sep", "wf-sel-group", "fmt-bg-chip", "btn-format-painter"]) $(id).classList.toggle("hidden", !text);
    $("wf-spacing").classList.toggle("hidden", text);
    document.querySelectorAll("[data-canvas-tool], [data-placement]").forEach(btn => {
      const active = (btn.dataset.canvasTool ?? btn.dataset.placement) === (ed.mode || "");
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    $("status-tip").textContent = "";
    host?.draftsChanged?.();
    syncFontFormatUI();
    renderHistory();
    updateDrawerLists();
  }

  function updateDrawerLists() {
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
    if (inlineBoxEdit && inlineBoxEdit.item.id === id) {
      const wasNew = inlineBoxEdit.isNew;
      inlineBoxEdit.textarea?.remove();
      inlineBoxEdit.boxEl?.classList.remove("is-inline-editing");
      inlineBoxEdit = null;
      if (wasNew) {
        ed.drafts = ed.drafts.filter((x) => x.id !== id);
        if (ed.selectedId === id) ed.selectedId = null;
        updateFloatingBar();
        refreshAllPageOverlays();
        return;
      }
    }
    checkpoint("刪除批註");
    ed.drafts = ed.drafts.filter((x) => x.id !== id);
    if (ed.selectedId === id) ed.selectedId = null;
    updateFloatingBar();
    refreshAllPageOverlays();
  }

  function removeRedactionById(id) {
    checkpoint("取消塗黑區域");
    ed.redactions = ed.redactions.filter((x) => x.id !== id);
    if (ed.selectedId === id) ed.selectedId = null;
    updateFloatingBar();
    refreshAllPageOverlays();
  }

  // --- Text Modal (Light Text Edit / Textbox / Sticky Note) ---
  function openTextModal({
    title,
    text = "",
    fontSize = 13,
    fontId = "",
    bold = false,
    italic = false,
    underline = false,
    align = "left",
    color = "#202124",
    bgColor = "#FFFFFF",
    bgOpacity = null,  // Only notes can be seen through.
    showBg = true,
    showFontControls = true,
    noteBox = null,  // The size of the note: nw, nh and its page
    onConfirm,
  }) {
    $("text-edit-modal-title").textContent = title || "輸入文字";
    $("te-modal-text").value = text;
    $("te-modal-size").value = String(fontSize);
    $("te-modal-fg").value = color;
    $("te-modal-bg").value = bgColor;
    $("te-modal-bg-wrap").classList.toggle("hidden", !showBg);
    const note = bgOpacity !== null;
    $("te-modal-bg-label").textContent = note ? "便利貼底色" : "遮罩底色";
    $("te-modal-opacity-wrap").classList.toggle("hidden", !note);
    $("te-modal-opacity").value = String(Math.round((bgOpacity ?? 1) * 100));
    showNoteLook = note;
    fieldNote = noteBox;
    $("btn-te-modal-ok").textContent = text ? "確定" : "確定加入";
    $("te-modal-font-grid").classList.toggle("hidden", !showFontControls && !note);
    $("te-modal-align-wrap").classList.toggle("hidden", !showFontControls);
    $("btn-te-modal-reset").classList.toggle("hidden", !note);
    if ($("te-modal-biu-row")) $("te-modal-biu-row").classList.toggle("hidden", !showFontControls);

    const fSel = $("te-modal-font");
    if (fSel) {
      const targetFont = fontId || ed.fmt.font_id;
      if (targetFont && ed.fontsById.has(targetFont)) fSel.value = targetFont;
    }
    if ($("te-modal-align")) $("te-modal-align").value = align || "left";
    if ($("te-modal-bold")) $("te-modal-bold").checked = Boolean(bold);
    if ($("te-modal-italic")) $("te-modal-italic").checked = Boolean(italic);
    if ($("te-modal-underline")) $("te-modal-underline").checked = Boolean(underline);

    ed.textModalCallback = onConfirm;
    $("text-edit-modal").classList.remove("hidden");
    sizeNoteField();
    previewNote();
    setTimeout(() => {
      const ta = $("te-modal-text");
      ta.focus();
      ta.select();
    }, 30);
  }

  // The field for the words of a note looks like the note.
  let showNoteLook = false, fieldNote = null;

  // It has the size of the note as well, and can be dragged wider and taller like the note itself.
  function sizeNoteField() {
    const field = $("te-modal-text"), modal = $("text-edit-modal"), card = modal.querySelector(".modal-card");
    modal.classList.toggle("for-note", Boolean(fieldNote));
    for (const el of [field, card]) el.removeAttribute("style");
    if (!fieldNote) return;
    const { nw, nh, page, scale } = fieldNote;
    // The dialog stays where it is, so that the corner follows the pointer.
    const rest = card.offsetHeight - field.offsetHeight, left = Math.max(12, (innerWidth - card.offsetWidth) / 2);
    const top = Math.max(12, (innerHeight - rest - 160) / 3);
    const room = { w: innerWidth - left - 60, h: Math.max(80, innerHeight - top - rest - 24) };
    fieldNote.scale = Math.min(Math.max(1.2, scale), room.w / (nw * page.width), room.h / (nh * page.height));
    Object.assign(card.style, { marginLeft: left + "px", marginTop: top + "px" });
    const points = (value) => value * fieldNote.scale + "px";
    Object.assign(field.style, { width: points(Math.max(60, nw * page.width)), height: points(nh * page.height), minWidth: points(60),
      maxWidth: room.w + "px", maxHeight: room.h + "px", padding: `${points(4)} ${points(6)}`, borderRadius: points(5) });
    fieldNote.shown = { w: field.offsetWidth, h: field.offsetHeight };
  }

  // What was dragged, as shares of the page. A side that was left alone keeps its exact size.
  function draggedNoteSize() {
    if (!fieldNote) return {};
    const field = $("te-modal-text"), { shown, page, scale } = fieldNote, size = {};
    if (Math.abs(field.offsetWidth - shown.w) > 1) size.nw = Math.min(1, field.offsetWidth / scale / page.width);
    if (Math.abs(field.offsetHeight - shown.h) > 1) size.nh = Math.min(1, field.offsetHeight / scale / page.height);
    return size;
  }

  function previewNote() {
    const field = $("te-modal-text"), opacity = Number($("te-modal-opacity").value);
    $("te-modal-opacity-value").textContent = opacity + "%";
    field.style.color = showNoteLook ? $("te-modal-fg").value : "";
    field.style.background = showNoteLook ? seeThrough($("te-modal-bg").value, opacity / 100) : "";
    if (!fieldNote) return;
    const size = Math.max(8, Math.min(72, Number($("te-modal-size").value) || 11));
    Object.assign(field.style, { borderColor: darker($("te-modal-bg").value), fontSize: size * fieldNote.scale + "px", fontFamily: getCssFontFamily($("te-modal-font").value) });
    // A longer text makes the note taller, here as on the page.
    if (field.scrollHeight > field.clientHeight + 1 && field.offsetHeight < parseFloat(field.style.maxHeight) - 1) {
      const dragged = Math.abs(field.offsetHeight - fieldNote.shown.h) > 1;
      field.style.height = field.scrollHeight + field.offsetHeight - field.clientHeight + "px";
      if (!dragged) fieldNote.shown.h = field.offsetHeight;
    }
  }

  // Only when it is confirmed, this is also how the next note begins.
  function resetNoteLook() {
    fieldNote.plainFont = fieldNote.font_id;
    for (const [id, value] of [["te-modal-font", fieldNote.font_id], ["te-modal-size", PLAIN_NOTE.font_size], ["te-modal-fg", PLAIN_NOTE.text_color],
      ["te-modal-bg", PLAIN_NOTE.color], ["te-modal-opacity", 100]]) $(id).value = value;
    previewNote();
  }

  function closeTextModal() {
    $("text-edit-modal").classList.add("hidden");
    ed.textModalCallback = null;
  }

  // --- Text Block Fetching & Batch Paragraph Selection (Word-Style) ---
  function updateTextHint() {
    const uid = host.getCurrentUid();
    const empty = ed.mode === "text_edit" && ed.pageElements.has(uid) && ed.textBlocksByUid.get(uid)?.length === 0;
    $("text-ocr-hint").hidden = !empty;
    if (empty) {
      $("text-ocr-page").textContent = "第 " + (ed.pageElements.get(uid).pageIndex + 1) + " 頁沒有可直接編輯的文字。";
      $("btn-te-ocr").disabled = ed.loadingTextUids.has(uid);
    }
  }

  async function fetchTextBlocksForUid(uid, ocr = false) {
    if (!ocr && ed.textBlocksByUid.has(uid)) return ed.textBlocksByUid.get(uid);
    if (ed.loadingTextUids.has(uid)) return ed.loadingTextUids.get(uid);
    const own = chosenLines.get(uid), together = own && own.revision === host.getDoc().revision ? "?together=" + own.groups.map((g) => g.join(",")).join(";") : "";
    const request = host.apiGet(`/api/doc/page/${encodeURIComponent(uid)}/text_blocks` + (ocr ? "?ocr=1" : together))
      .then(res => {
        if (ed.loadingTextUids.get(uid) !== request) return null;
        const blocks = res.blocks || [];
        ed.textBlocksByUid.set(uid, blocks);
        paragraphsOf.set(blocks, res.paragraphs || []);
        if (blocks[0]?.id.startsWith("ocr_")) {
          window.dispatchEvent(new CustomEvent("foldpdf-ocr-lines", { detail: { uid, blocks } }));
        }
        renderOverlayForPage(uid);
        return blocks;
      }).catch(() => {
        if (ed.loadingTextUids.get(uid) === request) {
          host.toast(ocr ? "離線辨識失敗，請檢查 OCR 是否可用。" : "無法讀取本頁文字，請稍後重試。", "error");
        }
        return null;
      }).finally(() => {
        if (ed.loadingTextUids.get(uid) === request) {
          ed.loadingTextUids.delete(uid);
          updateTextHint();
        }
      });
    ed.loadingTextUids.set(uid, request);
    return request;
  }

  function watchPage(entry) {
    if (!window.IntersectionObserver) return fetchTextBlocksForUid(entry.pageInfo.uid);
    if (!ed.pageObserver) {
      ed.pageObserver = new IntersectionObserver(entries => {
        for (const {target, isIntersecting} of entries) {
          if (isIntersecting && ed.mode === "text_edit" && ed.pageElements.get(target.dataset.uid)?.layer === target) {
            fetchTextBlocksForUid(target.dataset.uid);
          }
        }
      }, {root: $("reader-scroll"), rootMargin: "250px 0px"});
    }
    ed.pageObserver.observe(entry.layer);
  }

  function getActivePageEntry() {
    const curUid = host && host.getCurrentUid ? host.getCurrentUid() : null;
    if (curUid && ed.pageElements.has(curUid)) {
      return ed.pageElements.get(curUid);
    }
    const first = ed.pageElements.values().next();
    return first.done ? null : first.value;
  }

  async function selectAllCurrentPageBlocks() {
    if (!hasDoc()) {
      host.toast("請先開啟一份 PDF 文件。", "error");
      return;
    }
    if (ed.mode !== "text_edit") {
      setMode("text_edit");
    }
    const entry = getActivePageEntry();
    if (!entry) return;
    const uid = entry.pageInfo.uid;
    const ticket = ++selectionRequest;
    const blocks = await fetchTextBlocksForUid(uid);
    if (ticket !== selectionRequest) return;
    if (!blocks || ed.mode !== "text_edit" || getActivePageEntry()?.pageInfo.uid !== uid) return;
    clearSelectedBlocks();
    if (!blocks.length) {
      host.toast("此頁沒有可選取的文字，請先使用「辨識本頁文字」。", "error");
      return;
    }
    blocks.forEach((b) => {
      ed.selectedBlocks.set(`${uid}::${b.id}`, { uid, pageIndex: entry.pageIndex, block: b });
    });
    updateSelectedBlockButtons();
    renderOverlayForPage(uid);
    syncSelectionStyle();
    host.toast(`已選取本頁 ${blocks.length} 行，可以從上方一次更改字型、字級或顏色。要改內容請點該段文字。`);
  }

  function clearSelectedBlocks() {
    selectionRequest++;
    ed.selectedBlocks.clear();
    ed.selectedId = null;
    updateSelectedBlockButtons();
    refreshAllPageOverlays();
  }

  function clearLineSuggestion() {
    $("line-ocr-result").hidden = true;
    $("line-ocr-text").textContent = "";
    const source = $("line-ocr-source");
    source.hidden = true;
    source.width = 0;
  }

  async function retryLineOcr() {
    const edit = inlineEdit;
    if (!edit) return;
    const button = $("btn-line-ocr");
    const { uid, block, input } = edit;
    const before = input.value;
    const region = [block.nx, block.ny, block.nw, block.nh].join(",");
    clearLineSuggestion();
    button.disabled = true;
    button.textContent = "辨識中…";
    try {
      const result = await host.apiGet(`/api/doc/page/${encodeURIComponent(uid)}/text_blocks?line=${region}&turn=${block.turn || 0}`);
      if (inlineEdit !== edit || !input.isConnected || input.value !== before || result.uid !== uid) return;
      if (!result.text) return host.toast("無法辨識此行，請對照原文手動修正。");
      if (result.text === before) return host.toast("辨識結果與編輯框文字相同。");
      // Show the source pixels too, since the input covers the printed line.
      const img = ed.pageElements.get(uid)?.el.querySelector("img");
      if (img?.naturalWidth) {
        const source = $("line-ocr-source");
        const at = shownBox(block, block.turn), w = at.nw * img.naturalWidth, h = at.nh * img.naturalHeight, lying = block.turn % 180;
        source.width = Math.ceil(lying ? h : w);
        source.height = Math.ceil(lying ? w : h);
        const brush = source.getContext("2d");
        brush.translate(source.width / 2, source.height / 2);
        brush.rotate(-(block.turn || 0) * Math.PI / 180);
        brush.drawImage(img, at.nx * img.naturalWidth, at.ny * img.naturalHeight, w, h, -w / 2, -h / 2, w, h);
        source.hidden = false;
      }
      $("line-ocr-text").textContent = result.text;
      $("line-ocr-result").hidden = false;
    } catch (err) {
      if (inlineEdit === edit) host.toast(err.message || "無法重新辨識此行。", "error");
    } finally {
      if (inlineEdit === edit) {
        button.textContent = "重新辨識此行";
        button.disabled = false;
      }
    }
  }

  function inlineChanged(edit) {
    return edit.input.value !== edit.original || edit.size.line_width !== edit.startWidth ||
      edit.size.line_height !== edit.startHeight || edit.size.font_size != null;
  }

  function saveLineSize(item, block, { size, startWidth, startHeight }) {
    if (size.font_size != null) item.font_size = size.font_size;
    if (size.line_width !== block.nw || size.line_height !== block.nh || size.font_size != null) {
      Object.assign(item, size);
      // Larger letters have a larger frame. Only one that was dragged gives them another shape.
      if (size.font_size != null || size.line_width !== startWidth || size.line_height !== startHeight) rewrite(item);
    } else {
      delete item.line_width;
      delete item.line_height;
    }
  }

  function setLineSize(el, size) {
    el.style.width = size.line_width * 100 + "%";
    el.style.height = size.line_height * 100 + "%";
  }

  // Keep the original mask independent of the editable line and the OCR retry crop.
  function layoutLine(el, block, size, background) {
    setLineSize(el, size);
    el.style.setProperty("--mask-width", block.nw / size.line_width * 100 + "%");
    el.style.setProperty("--mask-height", block.nh / size.line_height * 100 + "%");
    el.style.setProperty("--mask-color", background);
  }

  function finishInlineTextBox(cancel = false) {
    if (!inlineBoxEdit) return;
    const edit = inlineBoxEdit;
    inlineBoxEdit = null;
    const { item, uid, boxEl, textarea, isNew, origText, origBox, origSnapshot, tab } = edit;
    textarea.remove();
    boxEl.classList.remove("is-inline-editing");
    if (tab !== activeTab) return;
    if (!ed.drafts.includes(item)) {
      updateFloatingBar();
      return;
    }
    const finalText = textarea.value;
    if (cancel) {
      if (isNew) {
        ed.drafts = ed.drafts.filter(d => d.id !== item.id);
        if (ed.selectedId === item.id) ed.selectedId = null;
      } else {
        Object.assign(item, origBox);
      }
    } else if (isNew && !finalText.trim()) {
      ed.drafts = ed.drafts.filter(d => d.id !== item.id);
      if (ed.selectedId === item.id) ed.selectedId = null;
    } else {
      item.text = finalText;
      fitTextbox(item, pageFor(uid, item.turn).pageInfo);
      item.summaryLabel = `文字方塊 (${getFontLabel(item.font_id)})`;
      if (isNew || finalText !== origText) {
        const time = new Date().toTimeString().slice(0, 8);
        undo.push({
          before: origSnapshot,
          label: isNew ? "新增文字方塊" : "編輯文字方塊",
          detail: "第 " + (item.page_index + 1) + " 頁",
          time,
          at: track.step,
        });
        while (undo.length > maxDraftHistory) {
          undo.shift();
          historyOffset++;
        }
        dropRedo();
      }
    }
    syncSelectionStyle();
    updateFloatingBar();
    renderOverlayForPage(uid);
  }

  function openInlineTextBoxEditor(item, uid, { isNew = false, preSnapshot = null } = {}) {
    finishInline();
    const entry = ed.pageElements.get(uid);
    if (!entry || !entry.layer) return;
    const boxEl = entry.layer.querySelector(`.overlay-draft-item[data-id="${item.id}"]`);
    if (!boxEl) return;
    const renderedH = entry.layer.clientHeight || parseFloat(entry.el.style.height) || entry.pageInfo.height || 800;
    const scaleFactor = renderedH / Math.max(1, entry.pageInfo.height || 842), page = pageFor(uid, item.turn).pageInfo;
    const origText = item.text || "";
    const origSnapshot = preSnapshot || snapshot();
    const contentEl = boxEl.querySelector(".textbox-content");
    if (contentEl) contentEl.hidden = true;
    const ta = document.createElement("textarea");
    ta.className = "inline-textbox-input";
    ta.placeholder = "請輸入文字…";
    ta.value = origText;
    ta.spellcheck = false;
    ta.style.color = item.color || "#202124";
    styleTextbox(ta, item, scaleFactor);
    ta.addEventListener("mousedown", (ev) => ev.stopPropagation());
    ta.addEventListener("dblclick", (ev) => ev.stopPropagation());
    ta.addEventListener("input", () => {
      item.text = ta.value;
      fitTextbox(item, page);
      boxEl.style.top = item.ny * 100 + "%";
      sizeTextbox(boxEl, item, page);
    });
    ta.addEventListener("keydown", (ev) => {
      if (ev.isComposing) return;  // The keys are for the input method.
      if (ev.key === "Escape") {
        ev.preventDefault();
        ev.stopPropagation();
        finishInlineTextBox(true);
      } else if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") {
        ev.preventDefault();
        ev.stopPropagation();
        finishInlineTextBox(false);
      } else if ((ev.ctrlKey || ev.metaKey) && ["s", "p"].includes(ev.key.toLowerCase())) {
        finishInlineTextBox(false);
      }
    });
    boxEl.classList.add("is-inline-editing");
    boxEl.appendChild(ta);
    inlineBoxEdit = { item, uid, boxEl, textarea: ta, isNew, origText, origBox: { text: origText, ny: item.ny, nh: item.nh, min_nh: item.min_nh }, origSnapshot, scaleFactor, tab: activeTab };
    ed.selectedId = item.id;
    syncSelectionStyle();
    updateFloatingBar();
    ta.focus({ preventScroll: true });
    if (!isNew) ta.setSelectionRange(ta.value.length, ta.value.length);
  }

  function finishInline(cancel = false) {
    finishInlineTextBox(cancel);
    finishParagraph(cancel);
    if (!inlineEdit) return;
    const edit = inlineEdit, { input, frame, uid, pageIndex, block, tab, previous, size } = edit;
    const changed = inlineChanged(inlineEdit);
    inlineEdit.sizeHint.remove();
    inlineEdit = null;
    clearLineSuggestion();
    $("btn-line-ocr").disabled = true;
    $("btn-line-ocr").textContent = "重新辨識此行";
    frame.remove();
    if (previous) previous.style.visibility = "";
    if (cancel || tab !== activeTab || !changed) return;
    const old = ed.drafts.find(d => d.sourceBlockKey === uid + "::" + block.id);
    checkpoint("修改文字", "第 " + (pageIndex + 1) + " 頁");
    const item = upsertTextEditForBlock(uid, pageIndex, block, {
      ...(old || blockStyle(block)), text: input.value,
    });
    if (!old) keepLetters(item, block);
    saveLineSize(item, block, edit);
    if (item.text.length > block.text.length && typeof item.in_place === "string") offerWrap(item, uid, block);
    syncSelectionStyle();
    updateFloatingBar();
    // Keep the next click target alive when leaving an inline field.
    const entry = pageFor(uid, block.turn);
    if (entry) {
      const { layer, pageInfo } = entry;
      const box = createDraggableBoxElement(item, false, layer.clientHeight / pageInfo.height, layer, uid);
      box.classList.add("source-edit");
      const target = Array.from(layer.querySelectorAll(".overlay-text-block")).find(el => el.dataset.key === item.sourceBlockKey);
      if (target) setLineSize(target, size);
      if (previous) previous.replaceWith(box);
      else layer.appendChild(box);
    }
  }

  // Map the click back into the unscaled input, including alignment and padding.
  // The replacement font may have different advances from the embedded font.
  function placeCaret(input, clientX, clientY) {
    const rect = input.getBoundingClientRect(), long = turnOf(input) % 180 ? rect.height : rect.width;
    const ctx = document.createElement("canvas").getContext("2d");
    const css = getComputedStyle(input);
    ctx.font = [css.fontStyle, css.fontWeight, css.fontSize, css.fontFamily].join(" ");
    const value = input.value;
    const width = ctx.measureText(value).width;
    const inset = parseFloat(css.paddingLeft);
    const inner = input.clientWidth - 2 * inset;
    const offset = (inner - width) * (css.textAlign === "right" ? 1 : css.textAlign === "center" ? .5 : 0);
    const x = placeOn(input, clientX, clientY)[0] * input.clientWidth / Math.max(1, long) - inset - offset;
    const ends = [0];
    for (const ch of value) ends.push(ends.at(-1) + ch.length);
    let lo = 0, hi = ends.length - 1;
    const advance = i => ctx.measureText(value.slice(0, ends[i])).width;
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (x > (advance(mid) + advance(mid + 1)) / 2) lo = mid + 1;
      else hi = mid;
    }
    input.setSelectionRange(ends[lo], ends[lo]);
  }

  // Match the saved PDF's single-line fit in points, independent of viewer zoom.
  function fittedLinePoints(fontSize, heightPt) {
    return Math.min(72, Math.max(6.5, fontSize || 12), Math.max(1, heightPt) * .9);
  }

  function updateSizeHint(hint, grip, points, widthScale) {
    const compression = widthScale < 1 ? " · 字寬 " + Math.round(widthScale * 100) + "%" : "";
    hint.textContent = "字級 " + Number(points.toFixed(1)) + " pt" + compression;
    const rect = grip.getBoundingClientRect();
    const w = hint.offsetWidth, h = hint.offsetHeight;
    const left = rect.right + 10 + w <= window.innerWidth - 6 ? rect.right + 10 : rect.right - w;
    const top = rect.bottom + 8 + h <= window.innerHeight - 6 ? rect.bottom + 8 : rect.top - h - 8;
    hint.style.left = Math.max(6, Math.min(left, window.innerWidth - w - 6)) + "px";
    hint.style.top = Math.max(6, Math.min(top, window.innerHeight - h - 6)) + "px";
  }

  function bindLineGrip(grip, edit, layer) {
    let drag, hintTimer;
    edit.frame.addEventListener("wheel", ev => {
      if (!ev.ctrlKey || !ev.deltaY || drag) return;
      ev.stopPropagation();
      ev.preventDefault();
      const points = Math.round(edit.points * 10) / 10 + (ev.deltaY < 0 ? .5 : -.5);
      const pageInfo = pageFor(edit.uid, edit.block.turn).pageInfo;
      const height = pageInfo.height;
      const limit = Math.min(72, (1 - edit.block.ny) * height * .9);
      if (limit < 6.5) return;
      edit.size.font_size = Math.min(limit, Math.max(6.5, points));
      edit.size.line_height = Math.max(edit.size.line_height, edit.size.font_size / (.9 * height));
      const measuredPt = measureLineWidthPt({ ...edit.style, text: edit.input.value }, edit.size.font_size);
      if (measuredPt > 0) {
        edit.size.line_width = Math.min(
          1 - edit.block.nx,
          Math.max(edit.size.line_width, (measuredPt * 1.02 + 1.5) / pageInfo.width),
        );
      }
      document.body.appendChild(edit.sizeHint);
      edit.fit();
      clearTimeout(hintTimer);
      hintTimer = setTimeout(() => edit.sizeHint.remove(), 1000);
    }, { passive: false });
    grip.addEventListener("pointerdown", ev => {
      clearTimeout(hintTimer);
      if (ev.button !== 0 || drag) return;
      ev.preventDefault();
      ev.stopPropagation();
      grip.setPointerCapture(ev.pointerId);
      drag = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, ...edit.size, points: edit.points, page: { width: layer.clientWidth, height: layer.clientHeight } };
      document.body.appendChild(edit.sizeHint);
      edit.fit();
    });
    grip.addEventListener("pointermove", ev => {
      if (ev.pointerId !== drag?.id) return;
      const { page, x, y, line_width, line_height } = drag;
      const { block, size } = edit, [dx, dy] = along(turnOf(layer), ev.clientX - x, ev.clientY - y);
      size.line_width = Math.min(1 - block.nx, Math.max(Math.min(block.nw, 24 / page.width),
        line_width + dx / page.width));
      size.line_height = Math.min(1 - block.ny, Math.max(Math.min(block.nh, 14 / page.height),
        line_height + dy / page.height));
      if (ev.shiftKey) {
        const ratio = Math.min(size.line_height / line_height, (1 - block.nx) / line_width);
        size.line_height = line_height * ratio;
        size.line_width = line_width * ratio;
      }
      if (size.line_height !== line_height) {
        size.font_size = Math.min(72, Math.max(6.5, Math.round(drag.points * size.line_height / line_height * 10) / 10));
      } else if (drag.font_size == null) delete size.font_size;
      else size.font_size = drag.font_size;
      edit.fit();
    });
    const stopDrag = ev => {
      if (ev.pointerId !== drag?.id) return;
      drag = null;
      edit.sizeHint.remove();
    };
    grip.addEventListener("pointerup", stopDrag);
    grip.addEventListener("pointercancel", stopDrag);
    grip.addEventListener("lostpointercapture", stopDrag);
  }

  function openSingleBlockEditor(uid, pageIndex, block, clientX, clientY) {
    finishInline();
    const entry = pageFor(uid, block.turn);
    if (!entry) return;
    if (wrapOffer) {
      wrapOffer = null;
      document.querySelector(".wrap-offer")?.remove();
    }
    const about = paragraphOf(uid, block), para = about?.lines.length > 1 && readParagraph(uid, about);
    if (para) return openParagraphEditor(para, block, clientX, clientY);
    const existing = ed.drafts.find(d => d.sourceBlockKey === uid + "::" + block.id);
    const style = existing || blockStyle(block);
    const input = document.createElement("input");
    input.type = "text";
    input.className = "inline-pdf-text";
    input.setAttribute("aria-label", "編輯這行文字");
    input.value = existing?.text ?? block.text;
    const frame = document.createElement("div");
    frame.className = "inline-line-frame";
    frame.style.left = block.nx * 100 + "%";
    frame.style.top = block.ny * 100 + "%";
    const grip = document.createElement("div");
    grip.className = "inline-line-grip";
    grip.title = "上下拖曳調整字級，左右調整字寬，Shift 等比例縮放，Ctrl＋滾輪微調字級";
    const sizeHint = document.createElement("span");
    sizeHint.className = "inline-size-hint";
    frame.append(input, grip);
    const previous = existing && Array.from(entry.layer.querySelectorAll(".source-edit")).find(el => el.dataset.id === existing.id);
    if (previous) previous.style.visibility = "hidden";
    const startWidth = existing?.line_width ?? Math.min(1 - block.nx, block.nw);
    const startHeight = existing?.line_height ?? block.nh;
    const size = { line_width: startWidth, line_height: startHeight };
    applyTypographyCss(input, style, entry.layer.clientHeight / entry.pageInfo.height);
    input.style.color = style.color;
    input.style.background = style.bg_color;
    const fit = () => {
      if (!frame.isConnected) return;
      layoutLine(frame, block, size, style.bg_color);
      // Keep the grip reachable even at the clipped page edges.
      grip.style.right = (1 - block.nx - size.line_width) * entry.layer.clientWidth < 8 ? "0" : "";
      grip.style.bottom = (1 - block.ny - size.line_height) * entry.layer.clientHeight < 8 ? "0" : "";
      const scale = entry.layer.clientHeight / entry.pageInfo.height;
      const heightPt = size.line_height * entry.pageInfo.height;
      const points = fittedLinePoints(size.font_size ?? style.font_size, heightPt);
      inlineEdit.points = points;
      input.style.fontSize = points * scale + "px";
      // Native inputs scroll to the caret. Give the field its full text width
      // and fit it into the frame just like the preview, without changing the value.
      input.style.width = "100%";
      input.style.transform = "";
      let widthScale = 1;
      if (input.scrollWidth > input.clientWidth) {
        const width = input.scrollWidth + 6; // two 2px insets and space for the caret
        input.style.width = width + "px";
        widthScale = frame.clientWidth / width;
        input.style.transform = `scaleX(${widthScale})`;
      }
      input.scrollLeft = 0;
      if (sizeHint.isConnected) updateSizeHint(sizeHint, grip, points, widthScale);
    };
    inlineEdit = { input, frame, previous, size, style, sizeHint, startWidth, startHeight, fit,
      recoveryId: uidShort(), original: input.value, uid, pageIndex, block, tab: activeTab };
    bindLineGrip(grip, inlineEdit, entry.layer);
    $("btn-line-ocr").disabled = false;
    input.addEventListener("input", () => {
      clearLineSuggestion();
      fit();
    });
    input.addEventListener("mousedown", ev => ev.stopPropagation());
    input.addEventListener("blur", () => finishInline());
    input.addEventListener("keydown", ev => {
      if (ev.isComposing || ev.keyCode === 229) {
        ev.stopPropagation();
        return;
      }
      if (ev.key === "Escape" || ev.key === "Enter") {
        ev.preventDefault();
        ev.stopPropagation();
        finishInline(ev.key === "Escape");
      } else if ((ev.ctrlKey || ev.metaKey) && ["s", "p"].includes(ev.key.toLowerCase())) {
        finishInline();
      }
    });
    entry.layer.appendChild(frame);
    fit();
    document.fonts.ready.then(fit);
    input.focus({ preventScroll: true });
    placeCaret(input, clientX, clientY);
  }

  function upsertTextEditForBlock(uid, pageIndex, block, styleProps) {
    const blockKey = `${uid}::${block.id}`;
    const existing = ed.drafts.find((d) => d.type === "text_edit" && d.sourceBlockKey === blockKey);
    const fontLabel = getFontLabel(styleProps.font_id);
    if (existing) {
      Object.assign(existing, styleProps, { summaryLabel: `換字型 (${fontLabel})` });
      return existing;
    }
    const created = {
      id: uidShort(),
      sourceBlockKey: blockKey,
      type: "text_edit",
      page_index: pageIndex,
      nx: block.nx,
      ny: block.ny,
      nw: block.nw,
      nh: block.nh,
      baseline: block.baseline,
      ...(block.turn && { turn: block.turn }),
      text: styleProps.text !== undefined ? styleProps.text : block.text,
      font_size: styleProps.font_size,
      font_id: styleProps.font_id,
      bold: Boolean(styleProps.bold),
      italic: Boolean(styleProps.italic),
      underline: Boolean(styleProps.underline),
      align: styleProps.align || "left",
      color: styleProps.color || "#202124",
      bg_color: styleProps.bg_color || "#FFFFFF",
      summaryLabel: `換字型 (${fontLabel})`,
    };
    ed.drafts.push(created);
    return created;
  }

  // The line is written again in one font, as nothing else gives the chosen look.
  function rewrite(item) {
    for (const key of ["in_place", "new_color", "new_size", "old_size"]) delete item[key];
  }

  // Another color or size does not touch the letters: bold words stay bold, and each keeps its font.
  function restyleInPlace(item, block, key, value) {
    if (key === "color") item.new_color = item.color = value;
    else if (Number(value) && Math.abs(Number(value) - block.font_size) > 0.05) {
      Object.assign(item, { new_size: Number(value), font_size: Number(value), old_size: block.font_size });
    } else {
      delete item.new_size;
      item.font_size = block.font_size;
    }
  }

  const lineLook = (item) => [item.text, item.new_color, item.new_size].join("\n");

  // Only the words change. The other letters of the line stay as they are in the document,
  // unless the line is a scan or gets another look afterwards.
  function keepLetters(item, block) {
    if (!block.font_id) return;
    item.in_place = block.text;
    item.summaryLabel = "修改文字";
  }

  // --- Paragraphs. The server tells which lines belong together, paragraph.js spreads the words over them ---
  const paragraphsOf = new WeakMap();  // By the list of lines of a page
  let inlinePara = null, wrapOffer = null;

  function paragraphOf(uid, block) {
    const blocks = ed.textBlocksByUid.get(uid), i = blocks?.indexOf(block) ?? -1;
    return i < 0 ? null : paragraphsOf.get(blocks)?.find((p) => p.lines.includes(i)) || null;
  }

  // Lines that someone has put together by selecting them, by page and as long as the page stays the same
  const chosenLines = new Map();

  // The lines of a page that were framed with the tool in hand, in the form that editWords takes
  function framedLines(uid) {
    if (ed.mode !== "text_edit") return null;
    const lines = [...ed.selectedBlocks.values()].filter((row) => row.uid === uid).map((row) => row.block).sort((a, b) => a.ny - b.ny || a.nx - b.nx);
    return lines.length ? [{ uid, lines, rotation: 0 }] : null;
  }

  // pages: what speech.selection() found. The lines with the selected words are edited as one paragraph.
  async function editWords(pages) {
    const { uid, lines, rotation } = pages[0], tab = activeTab;
    if (rotation) return host.toast("旋轉過的頁面請按左側「改字」，再點要修改的文字。");
    setMode("text_edit");
    const blocks = await fetchTextBlocksForUid(uid);
    if (tab !== activeTab || ed.mode !== "text_edit" || !blocks) return;
    const has = (block) => lines.some((line) => Math.abs(line.ny + line.nh / 2 - block.ny - block.nh / 2) < 0.4 * Math.min(line.nh, block.nh) &&
      Math.abs(line.nh / block.nh - 1) < 0.5 && Math.min(line.nx + line.nw, block.nx + block.nw) - Math.max(line.nx, block.nx) > 0.2 * Math.min(line.nw, block.nw));
    const chosen = blocks.flatMap((block, i) => (has(block) ? [i] : []));
    if (!chosen.length) return host.toast("這裡沒有可以直接修改的文字。掃描檔請先按「辨識本頁文字」。");
    const { revision } = host.getDoc(), before = chosenLines.get(uid);
    const groups = (before?.revision === revision ? before.groups : []).filter((group) => !group.some((i) => chosen.includes(i)));
    groups.push(chosen);
    const res = await host.apiGet(`/api/doc/page/${encodeURIComponent(uid)}/text_blocks?together=` + groups.map((g) => g.join(",")).join(";"));
    if (tab !== activeTab || ed.mode !== "text_edit" || ed.textBlocksByUid.get(uid) !== blocks) return;
    if (res.blocks?.length !== blocks.length) return host.toast("掃描檔辨識出來的文字，請點一下要修改的那一行，一次改一行。");
    const paragraphs = res.paragraphs || [], about = paragraphs.find((p) => p.lines.some((i) => chosen.includes(i)));
    if (!about || (chosen.length > 1 && about.lines.length < 2)) return host.toast("請選取上下相連、屬於同一段的幾行文字。");
    chosenLines.set(uid, { revision, groups });
    paragraphsOf.set(blocks, paragraphs);
    renderOverlayForPage(uid);
    const entry = ed.pageElements.get(uid), last = blocks[about.lines.at(-1)], end = lines.at(-1);
    if (!entry) return;
    ed.selectedBlocks.clear();
    ed.selectedBlocks.set(uid + "::" + last.id, { uid, pageIndex: entry.pageIndex, block: last });
    sampleLineColors(entry.el.querySelector("img"), last);
    syncSelectionStyle();
    const box = entry.layer.getBoundingClientRect();
    openSingleBlockEditor(uid, entry.pageIndex, last, box.left + (end.nx + end.nw) * box.width);
    if (about.lines.length > 1 && !inlinePara) host.toast("這幾行有改過字型或字級，只能一次改一行。");
  }

  let rulerContext = null;
  const ruler = () => (rulerContext ||= document.createElement("canvas").getContext("2d"));
  const isWideLetter = (ch) => ch.codePointAt(0) >= 0x2e80;

  // A paragraph as it is now. Null when a line of it was given another look, since then its letters are not known.
  function readParagraph(uid, about) {
    const blocks = ed.textBlocksByUid.get(uid), turn = blocks?.[0]?.turn, entry = pageFor(uid, turn);
    if (!entry || !blocks) return null;
    const { width: pageWidth, height: pageHeight } = entry.pageInfo;
    const lines = about.lines.map((at, i) => {
      const block = blocks[at], key = uid + "::" + block.id, draft = ed.drafts.find((d) => d.sourceBlockKey === key);
      const middle = block.nx + block.nw / 2;
      const room = about.centered ? 2 * Math.min(about.right - middle, middle - 1 + about.right) : about.ends[i] - block.nx;
      return { block, key, draft, text: draft ? draft.text : block.text, ended: Boolean(draft?.ended), room: Math.max(room, block.nw) * pageWidth };
    });
    if (lines.some(({ draft }) => draft && typeof draft.in_place !== "string")) return null;
    // A color or size that was chosen for all of its lines. A single line with another size is edited on its own.
    const shared = (key) => new Set(lines.map(({ draft }) => draft?.[key])).size === 1 && lines[0].draft?.[key];
    const new_color = shared("new_color"), new_size = shared("new_size");
    if (!new_size && lines.some(({ draft }) => draft?.new_size)) return null;
    const look = { ...(new_color && { new_color, color: new_color }), ...(new_size && { new_size, font_size: new_size }) };
    const style = { ...blockStyle(lines[0].block), ...look }, size = new_size ? about.size * new_size / lines[0].block.font_size : about.size;
    const face = `${style.italic ? "italic " : ""}${style.bold ? 700 : 400} 100px ${getCssFontFamily(style.font_id)}`;
    const measured = (ch) => {
      ruler().font = face;
      return ruler().measureText(ch).width / 100;
    };
    const own = new Map(Object.entries(about.known));
    const width = (ch) => {
      if (!own.has(ch)) own.set(ch, isWideLetter(ch) ? about.wide : measured(ch));
      return own.get(ch) * size;
    };
    const below = lines.at(-1).key, extra = ed.drafts.find((d) => d.below === below) || null;
    const now = window.paragraphFlow.join([...lines, ...(extra ? [{ text: extra.text }] : [])]);
    return { uid, turn, about, pageIndex: entry.pageIndex, pageWidth, pageHeight, lines, style, look, size, width, below, extra, ...now,
      restRoom: (about.right - about.x) * pageWidth };
  }

  // Always from the lines of the document, so that only what differs from it changes, however often it is edited
  const layParagraph = (para, text) => window.paragraphFlow.lay(para.lines.map(({ block, room }) => ({ text: block.text, room, resized: Boolean(para.look.new_size) })), text,
    { width: para.width, wide: para.about.wide * para.size, restRoom: para.restRoom, rows: para.about.rows });

  // The drafts with a paragraph that says something else. Lines that say what the document says need no draft.
  function withParagraph(drafts, para, text, found = layParagraph(para, text)) {
    const { about, pageIndex, pageWidth, pageHeight, size, below, look } = para;
    const lines = new Map(para.lines.map((line, i) => [line.key, { ...line, now: found.lines[i] }]));
    const changed = ({ block, now, draft }) => now.text !== block.text || now.ended || draft?.new_color || Object.keys(look).length > 0;
    const rest = drafts.flatMap((d) => {
      if (d.below === below) {
        return found.rest ? [{ ...d, text: found.rest, ...(look.color && { color: look.color }), font_size: Math.round(size * 100) / 100, nh: Math.max(d.nh, (8 + found.need * 1.28 * size) / pageHeight) }] : [];
      }
      const line = lines.get(d.sourceBlockKey);
      if (!line) return [d];
      lines.delete(d.sourceBlockKey);
      return changed(line) ? [{ ...d, ...look, ...(look.new_size && { old_size: line.block.font_size }), text: line.now.text, ended: line.now.ended }] : [];
    });
    for (const line of lines.values()) {
      if (!changed(line)) continue;
      const { id, ...block } = line.block, { nx, ny, nw, nh, baseline } = block;
      const item = { id: "p_" + line.key, sourceBlockKey: line.key, type: "text_edit", page_index: pageIndex, nx, ny, nw, nh, baseline,
        ...(para.turn && { turn: para.turn }), ...blockStyle(line.block), ...look, ...(look.new_size && { old_size: line.block.font_size }), text: line.now.text, ended: line.now.ended };
      keepLetters(item, line.block);
      rest.push(item);
    }
    if (found.rest && !drafts.some((d) => d.below === below)) {
      const { font_id, bold, italic, color } = { ...blockStyle(para.lines.at(-1).block), ...look };
      rest.push({ id: uidShort(), type: "textbox", below, ...(para.turn && { turn: para.turn }), page_index: pageIndex, text: found.rest, font_id, bold, italic, color,
        font_size: Math.round(size * 100) / 100, underline: false, align: about.centered ? "center" : "left",
        // Where the letters of a text box stand: 4 pt from its edges, the first base line 0.88 em further down
        nx: Math.max(0, about.x - 4 / pageWidth), ny: about.foot + (about.step - 4 - 0.88 * size) / pageHeight,
        nw: Math.min(1 - about.x + 4 / pageWidth, (para.restRoom + 8.5) / pageWidth), nh: (8 + found.need * 1.28 * size) / pageHeight,
        bg_color: "transparent", border_color: "transparent", summaryLabel: "換到下一行的文字" });
    }
    if (look.new_size) {
      const blocks = new Map(para.lines.map((line) => [line.key, line.block]));
      for (const item of rest) if (blocks.has(item.sourceBlockKey)) fitLineRoom(para.uid, blocks.get(item.sourceBlockKey), item, { resetSize: true });
    }
    return rest;
  }

  const FULL = "這一段下方沒有空白，放不下的文字已縮窄字寬留在最後一行。";

  function openParagraphEditor(para, block, clientX, clientY) {
    finishInline();
    const { uid, about, lines, style, pageWidth, pageHeight, size } = para, entry = pageFor(uid, para.turn), { layer } = entry;
    const image = entry.el.querySelector("img");
    lines.forEach((line) => { if (!line.block.bg_color) sampleLineColors(image, line.block); });
    Object.assign(style, blockStyle(lines[0].block), para.look);
    const scale = layer.clientHeight / pageHeight, wide = layer.clientWidth, px = size * scale, first = lines[0].block, last = lines.at(-1).block;
    const row = (about.pitch || about.step) * scale, left = Math.min(first.nx, about.x);
    const frame = document.createElement("div"), input = document.createElement("textarea"), hint = document.createElement("div");
    frame.className = "inline-line-frame inline-paragraph";
    input.className = "inline-pdf-text";
    input.setAttribute("aria-label", "編輯這一段文字");
    input.spellcheck = false;
    input.value = para.text;
    applyTypographyCss(input, { ...style, font_size: size, align: about.centered ? "center" : "left" }, scale);
    // Spaced as in the document, so that the lines break nearly where they will in the end
    const letterRuler = ruler();
    letterRuler.font = `${style.bold ? 700 : 400} 100px ${getCssFontFamily(style.font_id)}`;
    const gap = lines.some((line) => /[\u4e00-\u9fff]/.test(line.text)) ? about.wide - letterRuler.measureText("國").width / 100 : 0;
    const box = letterRuler.measureText("國"), rise = (box.fontBoundingBoxAscent + box.fontBoundingBoxDescent) / 100;
    const baseline = (row - rise * px) / 2 + box.fontBoundingBoxAscent / 100 * px;
    // Words of the first row that belong to something else stay in sight.
    const indent = Math.max(0, (first.nx - left) * wide), paper = `linear-gradient(${style.bg_color}, ${style.bg_color}) no-repeat`;
    Object.assign(input.style, { color: style.color, background: indent > 2 * px ?
      `${paper} ${indent}px 0 / 100% ${row}px, ${paper} 0 ${row - 1}px / 100% 100%` : style.bg_color, lineHeight: row + "px", letterSpacing: gap * px + "px",
      paddingLeft: 2 + (about.x - left) * wide + "px", textIndent: (first.nx - about.x) * wide + "px" });
    const top = (first.ny + first.baseline) * layer.clientHeight - baseline, end = (last.ny + last.nh) * layer.clientHeight;
    // A little wider than the lines, since the font on the screen may be wider than that of the document
    Object.assign(frame.style, { left: left * wide - 2 + "px", top: top + "px", width: (about.right - left) * wide + px * 0.3 + 4 + "px" });
    hint.className = "paragraph-hint";
    frame.append(input, hint);
    const hidden = [...layer.querySelectorAll(".source-edit, .kind-textbox")].filter((el) => el.dataset.id === para.extra?.id ||
      lines.some((line) => line.draft?.id === el.dataset.id));
    hidden.forEach((el) => { el.style.visibility = "hidden"; });
    const fit = () => {
      if (!frame.isConnected) return;
      input.style.height = "0";
      const height = Math.max(input.scrollHeight, end - top);
      input.style.height = frame.style.height = height + "px";
      const found = layParagraph(para, input.value), before = para.extra ? window.paragraphFlow.rowsOf(para.extra.text, para.restRoom, para.width) : 0;
      frame.classList.toggle("is-full", found.full);
      hint.textContent = found.full ? "這一段下方沒有空白，再加字會縮窄字寬。" :
        found.need > before ? `下方會多出 ${found.need} 行。` : "點一下框外完成，Esc 取消。";
    };
    inlinePara = { para, frame, input, hidden, tab: activeTab };
    input.addEventListener("input", fit);
    input.addEventListener("mousedown", (ev) => ev.stopPropagation());
    input.addEventListener("click", (ev) => ev.stopPropagation());
    input.addEventListener("blur", () => finishInline());
    input.addEventListener("keydown", (ev) => {
      if (ev.isComposing || ev.keyCode === 229) return void ev.stopPropagation();
      if (ev.key === "Escape" || (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey))) {
        ev.preventDefault();
        ev.stopPropagation();
        finishInline(ev.key === "Escape");
      } else if ((ev.ctrlKey || ev.metaKey) && ["s", "p"].includes(ev.key.toLowerCase())) finishInline();
    });
    lines.forEach((line) => ed.selectedBlocks.set(line.key, { uid, pageIndex: para.pageIndex, block: line.block }));
    layer.querySelectorAll(".overlay-text-block").forEach((node) => node.classList.toggle("selected", ed.selectedBlocks.has(node.dataset.key)));
    layer.appendChild(frame);
    fit();
    document.fonts.ready.then(fit);
    input.focus({ preventScroll: true });
    // The letter that was clicked
    const at = lines.findIndex((line) => line.block === block), line = lines[at], x = placeOn(layer, clientX, clientY)[0] / wide;
    let place = block.nx * pageWidth, caret = para.starts[at];
    for (const ch of line.text) {
      const step = para.width(ch);
      if (x * pageWidth < place + step / 2) break;
      place += step;
      caret += ch.length;
    }
    input.setSelectionRange(caret, caret);
  }

  function finishParagraph(cancel) {
    if (!inlinePara) return;
    const { para, frame, input, hidden, tab } = inlinePara;
    inlinePara = null;
    frame.remove();
    hidden.forEach((el) => { el.style.visibility = ""; });
    if (cancel || tab !== activeTab || input.value === para.text) return;
    checkpoint("修改文字", "第 " + (para.pageIndex + 1) + " 頁");
    const found = layParagraph(para, input.value);
    ed.drafts = withParagraph(ed.drafts, para, input.value, found);
    showParagraph(para.uid);
    if (found.full) host.toast(FULL, "info");
  }

  // Not the whole layer at once, since the next click may already be on its way to something in it
  function showParagraph(uid) {
    syncSelectionStyle();
    updateFloatingBar();
    const { layer, pageInfo, pageIndex } = ed.pageElements.get(uid) || {};
    if (!layer) return;
    layer.querySelectorAll(".source-edit, .kind-textbox").forEach((el) => el.remove());
    for (const item of ed.drafts) {
      if (item.page_index !== pageIndex || !["text_edit", "textbox"].includes(item.type)) continue;
      const on = item.turn ? pageFor(uid, item.turn).layer : layer;
      const el = createDraggableBoxElement(item, false, layer.clientHeight / pageInfo.height, on, uid);
      if (item.sourceBlockKey) el.classList.add("source-edit");
      on.appendChild(el);
    }
  }

  // --- A single line that got too long can go on below. This is offered and never done by itself ---
  function offerWrap(item, uid, block) {
    const about = paragraphOf(uid, block);
    if (!about || about.lines.length > 1) return;
    const para = readParagraph(uid, about);
    if (!para) return;
    const found = layParagraph(para, para.text);
    if (found.full) return void host.toast("文字超出這一行。下方沒有空白可以換行，已縮窄字寬。", "info");
    if (!found.rest) return;
    wrapOffer = { uid, para, found, text: item.text, id: item.id, tab: activeTab };
    renderOverlayForPage(uid);
  }

  function showWrapOffer(layer, uid) {
    const offer = wrapOffer;
    if (!offer || offer.uid !== uid) return;
    const item = ed.drafts.find((d) => d.id === offer.id);
    if (ed.mode !== "text_edit" || offer.tab !== activeTab || item?.text !== offer.text) return void (wrapOffer = null);
    const bar = document.createElement("div");
    bar.className = "wrap-offer";
    bar.setAttribute("role", "group");
    bar.setAttribute("aria-label", "文字超出這一行");
    const at = shownBox(item, item.turn);
    Object.assign(bar.style, { left: at.nx * 100 + "%", top: `calc(${(at.ny + at.nh) * 100}% + 6px)` });
    const text = document.createElement("span");
    text.textContent = "文字超出這一行。換行會在下方多出一行。";
    const go = document.createElement("button"), close = document.createElement("button");
    go.type = close.type = "button";
    go.className = "btn btn-primary btn-xs";
    go.textContent = "換到下一行";
    go.addEventListener("click", () => {
      wrapOffer = null;
      checkpoint("換到下一行", "第 " + (offer.para.pageIndex + 1) + " 頁");
      ed.drafts = withParagraph(ed.drafts, offer.para, offer.para.text, offer.found);
      renderOverlayForPage(uid);
      updateFloatingBar();
    });
    close.className = "btn btn-ghost btn-xs";
    close.textContent = "維持一行";
    close.addEventListener("click", () => { wrapOffer = null; bar.remove(); });
    for (const kind of ["mousedown", "pointerdown", "click"]) bar.addEventListener(kind, (ev) => ev.stopPropagation());
    bar.append(text, go, close);
    layer.appendChild(bar);
  }

  const lineShots = new Map();  // How changed lines will look in the saved file, by draft
  const linePages = new Set();
  let lineTimer = null, lineBusy = false, lineWatcher = null;

  const showsInPlace = (item) => item.type === "text_edit" && typeof item.in_place === "string" &&
    !(previewFont && (ed.selectedBlocks.has(item.sourceBlockKey) || item.id === ed.selectedId));

  function currentShot(item) {
    const shot = lineShots.get(item.id);
    return shot?.look === lineLook(item) && shot.revision === host.getDoc().revision ? shot : null;
  }

  function showLine(el, item, uid) {
    el.classList.remove("as-saved", "waiting");
    if (!showsInPlace(item)) return;
    const shot = currentShot(item);
    if (!shot) {
      // Do not flash another font before the picture is there.
      el.classList.add("waiting");
      setTimeout(() => el.classList.remove("waiting"), 2500);
      wantLines(uid);
    } else if (shot.image) {
      el.classList.add("as-saved");
      Object.assign(el.style, { left: shot.nx * 100 + "%", top: shot.ny * 100 + "%", width: shot.nw * 100 + "%",
        height: shot.nh * 100 + "%", background: `url("${shot.image}") 0 0 / 100% 100% no-repeat` });
      const width = ed.pageElements.get(uid)?.el.querySelector("img")?.naturalWidth;
      if (width && Math.abs(width / shot.width - 1) > 0.15) wantLines(uid);
    }
  }

  function wantLines(uid) {
    const entry = ed.pageElements.get(uid);
    if (!entry) return;
    lineWatcher ||= new IntersectionObserver((rows) => {
      for (const { isIntersecting, target } of rows) {
        if (!isIntersecting) continue;
        lineWatcher.unobserve(target);
        linePages.add(target.dataset.uid);
        clearTimeout(lineTimer);
        lineTimer = setTimeout(fetchLines, 0);
      }
    }, { rootMargin: "600px 0px" });
    lineWatcher.unobserve(entry.layer);
    lineWatcher.observe(entry.layer);
  }

  async function fetchLines() {
    if (lineBusy || !linePages.size) return;
    const uid = linePages.values().next().value, entry = ed.pageElements.get(uid);
    linePages.delete(uid);
    const items = entry ? ed.drafts.filter(d => showsInPlace(d) && d.page_index === entry.pageIndex) : [];
    if (!items.length) return fetchLines();
    const { revision } = host.getDoc(), tab = activeTab;
    const width = entry.el.querySelector("img")?.naturalWidth || entry.layer.clientWidth * devicePixelRatio;
    const asked = items.map((item) => ({ id: item.id, text: item.text, look: lineLook(item) }));
    lineBusy = true;
    let lines = [];
    try {
      ({ lines } = await host.apiPost("/api/doc/lines", { revision, scale: width / entry.pageInfo.width,
        edits: items.map(({ type, turn, page_index, nx, ny, nw, nh, baseline, text, in_place, new_color, new_size, old_size }) =>
          ({ type, turn, page_index, nx, ny, nw, nh, baseline, text, in_place, new_color, new_size, old_size })) }));
    } catch { /* The line is shown in the closest font instead. */ }
    lineBusy = false;
    if (tab === activeTab && revision === host.getDoc().revision) {
      asked.forEach((one, i) => lineShots.set(one.id, { ...lines[i], ...one, revision, width }));
      while (lineShots.size > 400) lineShots.delete(lineShots.keys().next().value);
      const layer = ed.pageElements.get(uid)?.layer;
      layer?.querySelectorAll(".source-edit").forEach(el => {
        const item = ed.drafts.find(d => d.id === el.dataset.id);
        // One that changed in the meantime asks again.
        if (item) showLine(el, item, uid);
      });
      layer?.dispatchEvent(new CustomEvent("lines-shown", { bubbles: true }));
    }
    fetchLines();
  }

  // Left and right of every letter of a changed line, once it is known
  function lineEdges(key, text) {
    const item = ed.drafts.find(d => d.sourceBlockKey === key);
    const edges = item?.text === text && showsInPlace(item) && currentShot(item)?.edges;
    return edges || null;
  }

  function editedLines() {
    return ed.drafts.filter(d => d.type === "text_edit" && d.sourceBlockKey);
  }

  // Validate the whole batch before creating one undo step. Never overwrite
  // a line that was edited or restored after the search ran.
  function replaceLines(changes, count) {
    if (!host.allows("modify")) {
      host.askUnlock();
      throw new Error("這份文件禁止修改，請先輸入權限密碼。");
    }
    finishInline();
    const drafts = new Map(editedLines().map(d => [d.sourceBlockKey, d]));
    const pages = getDocPages();
    for (const { uid, page_index, block, before, key } of changes) {
      if (pages[page_index]?.uid !== uid || (drafts.get(key)?.text ?? block.text) !== before) {
        throw new Error("文字已變更，請重新搜尋。");
      }
    }
    checkpoint("搜尋取代", count + " 筆");
    const changed = new Set();
    for (const { uid, page_index, block, after, key } of changes) {
      const draft = drafts.get(key);
      if (draft) draft.text = after;
      else {
        sampleLineColors(ed.pageElements.get(uid)?.el.querySelector("img"), block);
        keepLetters(upsertTextEditForBlock(uid, page_index, block, { ...blockStyle(block), text: after }), block);
      }
      changed.add(uid);
    }
    changed.forEach(uid => renderOverlayForPage(uid));
    updateFloatingBar();
  }

  function applyFormatToSelectedBlocks(key = "font_id", continuing = false) {
    const names = { font_id: "字型", font_size: "字級", color: "文字顏色", bg_color: "遮罩底色",
      bold: "粗體", italic: "斜體", underline: "底線", align: "對齊", line_spacing: "行距" };
    const value = ed.fmt[key];
    const label = key === "font_id" ? "換字型 · " + getFontLabel(value) :
      key === "font_size" ? "調整字級 · " + (value ? value + " pt" : "原字級") : "修改" + names[key];
    const selected = ed.drafts.find(d => d.id === ed.selectedId);
    if (!ed.selectedBlocks.size && !["textbox", "text_edit"].includes(selected?.type)) return;
    const pages = new Set(Array.from(ed.selectedBlocks.values(), row => row.pageIndex));
    if (!pages.size) pages.add(selected.page_index);
    const where = pages.size === 1 ? "第 " + ([...pages][0] + 1) + " 頁" : pages.size + " 頁";
    const editingThisBox = Boolean(inlineBoxEdit && inlineBoxEdit.item === selected);
    if (!continuing && !(editingThisBox && inlineBoxEdit.isNew)) {
      checkpoint(label, where + " · " + (ed.selectedBlocks.size || 1) + " 段");
    }
    if (ed.selectedBlocks.size) {
      const drafts = new Map(ed.drafts.map(d => [d.sourceBlockKey, d]));
      const resizesText = ["font_id", "font_size", "bold", "italic"].includes(key), resized = new Map();
      ed.selectedBlocks.forEach(({ uid, pageIndex, block }, id) => {
        const known = drafts.get(id);
        if (["color", "font_size"].includes(key) && (known ? typeof known.in_place === "string" : block.font_id)) {
          const item = known || upsertTextEditForBlock(uid, pageIndex, block, blockStyle(block));
          if (!known) keepLetters(item, block);
          restyleInPlace(item, block, key, value);
          if (key === "font_size") {
            fitLineRoom(uid, block, item, { resetSize: true });
            refitLineWhenFontReady(uid, block, item);
          }
          const about = key === "font_size" && paragraphOf(uid, block);
          if (about && about.lines.length > 1) resized.set(about, uid);
          return;
        }
        const patch = { [key]: key === "font_size" ? Number(value) || block.font_size || 12 : value };
        const old = drafts.get(id);
        const item = old
          ? Object.assign(old, patch)
          : upsertTextEditForBlock(uid, pageIndex, block, { ...blockStyle(block), ...patch });
        rewrite(item);
        if (resizesText) {
          fitLineRoom(uid, block, item, { resetSize: key === "font_size" });
          refitLineWhenFontReady(uid, block, item);
        }
      });
      // Larger or smaller letters need the lines of their paragraph to break elsewhere.
      resized.forEach((uid, about) => {
        const para = readParagraph(uid, about);
        if (para && para.lines.every((line) => line.draft?.new_size === para.look.new_size)) ed.drafts = withParagraph(ed.drafts, para, para.text);
      });
    } else {
      selected[key] = key === "font_size" ? Number(value) || 13 : value;
      if (selected.type === "textbox") {
        const place = entryAt(selected.page_index)?.pageInfo.uid;
        if (place) fitTextbox(selected, pageFor(place, selected.turn).pageInfo);
        selected.summaryLabel = `文字方塊 (${getFontLabel(selected.font_id)})`;
      }
    }
    if (editingThisBox) {
      const ta = inlineBoxEdit.textarea;
      ta.style.color = selected.color || "#202124";
      styleTextbox(ta, selected, inlineBoxEdit.scaleFactor);
      inlineBoxEdit.boxEl.style.top = selected.ny * 100 + "%";
      sizeTextbox(inlineBoxEdit.boxEl, selected, pageFor(inlineBoxEdit.uid, selected.turn).pageInfo);
      updateFloatingBar();
      const activeTag = document.activeElement?.tagName;
      if (activeTag !== "INPUT" && activeTag !== "SELECT") {
        ta.focus({ preventScroll: true });
      }
      return;
    }
    updateFloatingBar();
    ed.pageElements.forEach((entry, uid) => { if (pages.has(entry.pageIndex)) renderOverlayForPage(uid); });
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
      bindMarks(pageEl, pageInfo.uid);
    }
    ed.pageElements.set(pageInfo.uid, { el: pageEl, layer, pageInfo, pageIndex });
    if (ed.mode === "text_edit") {
      watchPage(ed.pageElements.get(pageInfo.uid));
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

    const isDrawMode = ["highlight", "underline", "rect", "ink", "redact", "text_edit", "text_cover", "textbox", "line", "arrow", "ellipse", "eraser", "capture"].includes(ed.mode);
    const isClickMode = ["note", "stamp", "signature", "image"].includes(ed.mode);
    layer.classList.toggle("interactive", isDrawMode);
    layer.classList.toggle("editing-lines", ed.mode === "text_edit");
    layer.classList.toggle("brushing", ["line", "arrow", "ink", "underline", "eraser", "rect", "ellipse", "highlight"].includes(ed.mode));
    layer.classList.toggle("erasing", ed.mode === "eraser");
    // Text, notes and stamps can be put onto a screenshot, so a click goes through it.
    layer.classList.toggle("over-pictures", ["textbox", "note", "stamp", "signature"].includes(ed.mode));
    layer.classList.toggle("capturing", ed.mode === "capture");
    layer.classList.toggle("interactive-click", isClickMode);

    layer.innerHTML = "";
    layer.classList.toggle("selecting", !ed.mode);
    layer.classList.toggle("has-group", ed.chosen.size > 0);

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

    const pageDrafts = ed.drafts.filter(d => d.page_index === pageIndex);
    // 2. Clickable & multi-selectable detected text blocks in Light Text Edit mode
    if (ed.mode === "text_edit") {
      const blocks = ed.textBlocksByUid.get(uid) || [];
      const edited = new Map(pageDrafts.map(d => [d.sourceBlockKey, d]));
      const usual = blocks.map((b) => b.nh).sort((a, b) => a - b)[blocks.length >> 1];
      blocks.forEach((b) => {
        const bKey = `${uid}::${b.id}`;
        const el = document.createElement("div");
        el.className = "overlay-text-block" + (ed.selectedBlocks.has(bKey) ? " selected" : "");
        el.dataset.key = bKey;
        el.title = "單擊編輯這行文字 · Ctrl 點選多行";
        el.style.left = `${b.nx * 100}%`;
        el.style.top = `${b.ny * 100}%`;
        if (b.nh > 2.2 * usual) el.style.zIndex = -1;  // The large letters of a watermark do not get in the way of the text.
        const draft = edited.get(bKey);
        setLineSize(el, draft?.line_width ? draft : { line_width: b.nw, line_height: b.nh });
        el.addEventListener("mousedown", (ev) => ev.stopPropagation());
        el.addEventListener("click", (ev) => {
          ev.stopPropagation();
          selectionRequest++;
          const additive = ev.ctrlKey || ev.metaKey || ev.shiftKey;
          sampleLineColors(entry.el.querySelector("img"), b);
          if (painter) return paintLine(uid, pageIndex, b, bKey, ev.ctrlKey || ev.metaKey);
          if (additive) {
            if (ed.selectedBlocks.has(bKey)) ed.selectedBlocks.delete(bKey);
            else ed.selectedBlocks.set(bKey, { uid, pageIndex, block: b });
          } else {
            ed.selectedBlocks.clear();
            ed.selectedBlocks.set(bKey, { uid, pageIndex, block: b });
          }
          ed.selectedId = null;
          syncSelectionStyle();
          document.querySelectorAll(".overlay-text-block").forEach(node => {
            node.classList.toggle("selected", ed.selectedBlocks.has(node.dataset.key));
          });
          if (!additive) openSingleBlockEditor(uid, pageIndex, b, ev.clientX, ev.clientY);
        });
        (b.turn ? sheetOf(entry, b.turn) : layer).appendChild(el);
      });
    }

    // 3. SVG layer for vector strokes (highlight, underline, rect, ink)
    // Preview only in this render, never mutate drafts, history or the save payload.
    if (previewFont) {
      const visibleKeys = new Set(pageDrafts.map(d => d.sourceBlockKey));
      ed.selectedBlocks.forEach(({ block, uid: source }, key) => {
        if (source !== uid || visibleKeys.has(key)) return;
        pageDrafts.push({ ...block, ...blockStyle(block), id: key, sourceBlockKey: key, type: "text_edit" });
      });
    }
    const svgNS = "http://www.w3.org/2000/svg";
    // Everything lies in the order in which it was drawn, as in the saved file. What follows each other and lies the
    // same way shares one sheet. Changes to the text of the page belong to the page, so they are at the bottom.
    let run = null;
    const lay = (d) => {
      const turn = d?.turn || 0;
      if (!run || run.turn !== turn) run = { turn, on: turn ? sheetOf(entry, turn, true) : layer, page: pageFor(uid, turn).pageInfo, svg: null };
      return run;
    };
    const drawing = (d) => {
      const { on, page } = lay(d);
      if (run.svg) return run.svg;
      run.svg = document.createElementNS(svgNS, "svg");
      run.svg.setAttribute("class", "page-overlay-svg");
      run.svg.setAttribute("viewBox", `0 0 ${page.width} ${page.height}`);
      run.svg.setAttribute("preserveAspectRatio", "none");
      on.appendChild(run.svg);
      return run.svg;
    };
    const boxKinds = new Set(["textbox", "note", "stamp", "signature", "image", "text_edit"]);
    const renderedH = layer.clientHeight || parseFloat(entry.el.style.height) || pageInfo.height || 800;
    const scaleFactor = renderedH / Math.max(1, pageInfo.height || 842);

    [...pageDrafts.filter(isText), ...pageDrafts.filter((d) => !isText(d))].forEach((d) => {
      if (boxKinds.has(d.type)) {
        const preview = previewFont && (ed.selectedBlocks.has(d.sourceBlockKey) || d.id === ed.selectedId), { on } = lay(d);
        const itemEl = createDraggableBoxElement(preview ? { ...d, font_id: previewFont } : d, false, scaleFactor, on, uid);
        if (d.sourceBlockKey) itemEl.classList.add("source-edit");
        on.appendChild(itemEl);
        run.svg = null;
        return;
      }
      drawShape(drawing(d), d, run.page);
    });

    function drawShape(svg, d, pageInfo) {
      if (d.type === "highlight") {
        const r = document.createElementNS(svgNS, "rect");
        r.setAttribute("x", String(d.nx * pageInfo.width));
        r.setAttribute("y", String(d.ny * pageInfo.height));
        r.setAttribute("width", String(d.nw * pageInfo.width));
        r.setAttribute("height", String(d.nh * pageInfo.height));
        r.setAttribute("fill", d.color || "#FDE047");
        r.setAttribute("fill-opacity", String(d.opacity || 0.36));
        svg.appendChild(r);
      } else if (d.type === "textmark") {
        // One path for all lines, so that nothing gets darker where two lines meet
        const path = document.createElementNS(svgNS, "path");
        path.setAttribute("d", markParts(d).map(([x, y, w, h]) =>
          `M${x * pageInfo.width} ${y * pageInfo.height}h${w * pageInfo.width}v${h * pageInfo.height}h${-w * pageInfo.width}z`).join(""));
        path.setAttribute("fill", d.color);
        path.setAttribute("fill-opacity", d.opacity);
        svg.appendChild(path);
      } else if (d.type === "rect" || d.type === "ellipse") {
        const r = document.createElementNS(svgNS, d.type);
        if (d.type === "ellipse") {
          r.setAttribute("cx", (d.nx + d.nw / 2) * pageInfo.width);
          r.setAttribute("cy", (d.ny + d.nh / 2) * pageInfo.height);
          r.setAttribute("rx", d.nw * pageInfo.width / 2);
          r.setAttribute("ry", d.nh * pageInfo.height / 2);
        }
        r.setAttribute("x", String(d.nx * pageInfo.width));
        r.setAttribute("y", String(d.ny * pageInfo.height));
        r.setAttribute("width", String(d.nw * pageInfo.width));
        r.setAttribute("height", String(d.nh * pageInfo.height));
        r.setAttribute("fill", "none");
        r.setAttribute("stroke", d.color || "#00695F");
        strokeStyle(r, d);
        svg.appendChild(r);
      } else if (d.type === "ink" && d.points && d.points.length >= 2) {
        strokeElement(svg, d, pageInfo);
      } else return;
      const shape = svg.lastElementChild;
      if (!ed.mode && !onWords(d)) {  // The words below a mark can still be selected. See bindMarks.
        // Thin lines are hard to hit, so what takes the click is wider than what is drawn.
        const hit = shape.cloneNode();
        const scale = (layer.clientWidth || pageInfo.width) / pageInfo.width;
        hit.setAttribute("class", "shape-hit");
        hit.setAttribute("stroke", "transparent");
        hit.setAttribute("stroke-width", Math.max(d.stroke_width || 1, 12 / scale));
        hit.removeAttribute("stroke-dasharray");
        const filled = ["highlight", "textmark"].includes(d.type);
        if (filled) hit.setAttribute("fill", "transparent");
        hit.style.pointerEvents = filled ? "all" : "stroke";
        hit.dataset.id = d.id;
        hit.addEventListener("mousedown", (ev) => dragObject(ev, d, uid));
        svg.appendChild(hit);
      }
      if (ed.mode === "eraser") shape.dataset.id = d.id;
    }
    // What is being drawn goes on top.
    run = null;
    drawing(null).classList.add("live");
    const chosen = pageDrafts.find((d) => d.id === ed.selectedId && ["highlight", "rect", "ellipse", "ink", "textmark"].includes(d.type));
    // Not after every stroke of the pen, where a frame would only be in the way.
    if (chosen && !["ink", "eraser"].includes(ed.mode)) {
      const frame = document.createElement("div"), b = objectBounds(chosen);
      frame.className = "shape-frame";
      Object.assign(frame.style, { left: `${b.nx * 100}%`, top: `${b.ny * 100}%`, width: `${b.nw * 100}%`, height: `${b.nh * 100}%` });
      frame.dataset.id = chosen.id;
      if (chosen.locked) frame.classList.add("is-locked");
      else if (!ed.mode) {
        if (!onWords(chosen)) {
          frame.classList.add("can-move");
          frame.addEventListener("mousedown", (ev) => dragObject(ev, chosen, uid));
          frame.appendChild(moreButton(chosen));
        }
        const del = document.createElement("button");
        del.type = "button";
        del.className = "draft-del-btn";
        del.title = "刪除此項目（Delete）";
        del.textContent = "✕";
        del.addEventListener("mousedown", (ev) => ev.stopPropagation());
        del.addEventListener("click", () => removeDraftById(chosen.id));
        if (b.ny * pageFor(uid, chosen.turn).layer.clientHeight < 32) Object.assign(del.style, { top: "auto", bottom: "-26px" });
        frame.appendChild(del);
      }
      // With its tool in hand a line can be bent at once. Its ends are left alone, since the next line may start there.
      if (!onWords(chosen) && !chosen.locked && (!ed.mode || ["line", "arrow"].includes(ed.mode))) addGrips(frame, chosen, uid);
      (chosen.turn ? sheetOf(entry, chosen.turn, true) : layer).appendChild(frame);
    }

    showGroup(layer, pageIndex);
    showWrapOffer(layer, uid);
    if (ed.mode === "capture" && capture?.pageIndex === pageIndex) showCapture(layer);

    // 5. Redaction preview boxes
    ed.redactions
      .filter((r) => r.page_index === pageIndex)
      .forEach((r) => {
        const itemEl = createDraggableBoxElement(r, true, scaleFactor, layer, uid);
        layer.appendChild(itemEl);
      });
  }

  function applyTypographyCss(el, item, scaleFactor) {
    el.style.fontFamily = getCssFontFamily(item.font_id);
    el.style.fontSize = `${(item.font_size || 12) * scaleFactor}px`;
    el.style.fontWeight = item.bold ? "700" : "400";
    el.style.fontStyle = item.italic ? "italic" : "normal";
    el.style.textDecoration = item.underline ? "underline" : "none";
    el.style.textAlign = item.align || "left";
    if (item.type === "text_edit") {
      el.style.justifyContent = item.align === "center" ? "center" : item.align === "right" ? "flex-end" : "flex-start";
    }
  }

  // --- Text boxes: the lines are the same on the screen at every zoom, in print and in the saved file ---
  const BOX_PAD = 4, BOX_SPACING = 1.28;  // Points, and the height of a line for each point of the letters. See editor_ops.py
  const measured = new Map(), metrics = new Map();
  let boxRuler = null;

  // A new font has come in: what was measured with another one is no longer right.
  document.fonts?.addEventListener?.("loadingdone", () => {
    const look = () => JSON.stringify(live(ed.drafts).filter((d) => d.type === "textbox" && track.order?.[d.page_index]).map((d) => {
      const page = track.order[d.page_index];
      return [textboxLines(d, d.turn % 180 ? { width: page.height, height: page.width } : page), firstLineShift(d)];
    }));
    const before = look();
    measured.clear();
    metrics.clear();
    if (look() !== before && !inlineBoxEdit) refreshAllPageOverlays();
  });

  function textboxLines(item, page) {
    const wide = Math.max(8, item.nw * page.width - 2 * BOX_PAD), text = item.text || "";
    const key = JSON.stringify([text, item.font_id, item.font_size, item.bold, item.italic, wide.toFixed(3)]);
    if (measured.has(key)) return measured.get(key);
    if (!boxRuler?.isConnected) {
      boxRuler = document.createElement("div");
      boxRuler.className = "textbox-ruler";
      document.body.appendChild(boxRuler);
    }
    // Four times as large as on paper, so that rounding to pixels does not matter
    applyTypographyCss(boxRuler, { ...item, align: "left", underline: false }, 4);
    boxRuler.style.width = wide * 4 + "px";
    boxRuler.textContent = text;
    const node = boxRuler.firstChild, range = document.createRange(), lines = [];
    let line = "", top = null, at = 0;
    for (const ch of text) {
      if (ch === "\n") {
        lines.push(line);
        [line, top] = ["", null];
      } else {
        range.setStart(node, at);
        range.setEnd(node, at + ch.length);
        const y = range.getClientRects()[0]?.top;
        if (y !== undefined && top !== null && y > top + item.font_size * 2) {
          lines.push(line.replace(/\s+$/, ""));
          line = "";
        }
        if (y !== undefined && (top === null || y > top + item.font_size * 2)) top = y;
        line += ch;
      }
      at += ch.length;
    }
    lines.push(line);
    boxRuler.textContent = "";
    if (measured.size > 300) measured.clear();
    measured.set(key, lines);
    return lines;
  }

  const boxSpacing = (item) => item.line_spacing || BOX_SPACING;
  const textboxHeight = (item, page) => 2 * BOX_PAD + textboxLines(item, page).length * item.font_size * boxSpacing(item);

  // A line of the file has its letters 0.88 of their size below its top. The browser puts them in the middle of the line.
  function firstLineShift(item) {
    const font = `${item.italic ? "italic" : "normal"} ${item.bold ? 700 : 400} 100px ${getCssFontFamily(item.font_id)}`;
    if (!metrics.has(font)) {
      measureCtx ||= document.createElement("canvas").getContext("2d");
      measureCtx.font = font;
      const { fontBoundingBoxAscent: up, fontBoundingBoxDescent: down } = measureCtx.measureText("國");
      metrics.set(font, [up / 100, down / 100]);
    }
    const [up, down] = metrics.get(font);
    return item.font_size * (0.88 - (boxSpacing(item) - up - down) / 2 - up);
  }

  function styleTextbox(el, item, scale) {
    applyTypographyCss(el, item, scale);
    el.style.lineHeight = item.font_size * boxSpacing(item) * scale + "px";
    el.style.padding = `${BOX_PAD * scale}px ${BOX_PAD * scale}px 0`;
    el.style.top = firstLineShift(item) * scale + "px";  // Often above the frame, which padding cannot do
  }

  const textboxRows = (item, page) => textboxLines(item, page).map((line) => Object.assign(document.createElement("div"), { textContent: line || "\u200b" }));

  // The frame is as high as its text, and at least as high as it was drawn. It moves up where the page ends.
  let longTold = "";
  // As much of a note as in the file, see _draw_single_annotation.
  const NOTE = { wide: 60, side: 7, top: 5, line: 1.32, foot: 4 };
  function noteHeight(item, page) {
    const size = Math.max(8, Math.min(72, item.font_size || 10.5)), inner = Math.max(NOTE.wide, item.nw * page.width) - 2 * NOTE.side;
    const lines = textboxLines({ ...item, text: (item.text || "").trim(), font_size: size, nw: (inner + 2 * BOX_PAD) / page.width }, page);
    return 2 * NOTE.top + lines.length * size * NOTE.line;
  }
  const heightOf = (item, page) => (item.type === "note" ? noteHeight : textboxHeight)(item, page);

  function fitTextbox(item, page) {
    if (item.type === "note") {
      const tall = Math.max(item.nh, noteHeight(item, page) / page.height), end = 1 - NOTE.foot / page.height;
      if (item.ny + tall > end) item.ny = Math.max(0, end - tall);
    } else {
      if (item.type !== "textbox" || item.below) return;
      item.min_nh ??= item.nh;
      item.nh = Math.max(item.min_nh, textboxHeight(item, page) / page.height);
      if (item.ny + item.nh > 1) item.ny = Math.max(0, 1 - item.nh);
    }
    if (overLong(item) && longTold !== item.id) {
      longTold = item.id;
      host.toast("文字超過一頁，超出的部分看不到。請縮小字級、加寬，或分成兩個。", "error");
    }
  }

  // --- A text box with more lines than its page has room for ---
  function overLong(item) {
    if (item.type !== "note") return item.type === "textbox" && !item.below && item.nh > 1.0005;
    const page = sheetSize(item);
    return Boolean(page.height) && noteHeight(item, page) + NOTE.foot > page.height;
  }
  const FOOT = 18, LEAST_SIZE = { textbox: 6, note: 8 };  // What printers leave empty, and letters that can still be read

  function sheetSize(item) {
    const { width, height } = getDocPages()[item.page_index] || {};
    return item.turn % 180 ? { width: height, height: width } : { width, height };
  }

  // How many of its lines are cut or not seen at all
  function linesLost(item, page) {
    if (!overLong(item)) return 0;
    const note = item.type === "note", top = note ? NOTE.top : BOX_PAD, line = item.font_size * (note ? NOTE.line : boxSpacing(item));
    const seen = Math.floor(((1 - item.ny) * page.height - top) / line + 0.12), all = Math.round((heightOf(item, page) - 2 * top) / line);
    return Math.max(1, all - Math.max(0, seen));
  }

  const tooLong = (tab = activeTab) => live(tab === activeTab ? ed.drafts : tabDrafts.get(tab)?.drafts || []).filter(overLong);

  function fittingSize(item) {
    const page = sheetSize(item);
    for (let size = Math.floor(item.font_size * 2 - 0.01) / 2; size >= LEAST_SIZE[item.type]; size -= 0.5) {
      if (heightOf({ ...item, font_size: size }, page) <= page.height - 2 * FOOT) return size;
    }
    return 0;
  }

  // Before anything is written, printed or handed on. Lines outside of the page are in the file, but nobody sees them.
  // False when the person goes back to change them.
  async function fitsPages(uids = null) {
    finishInline();
    const long = tooLong().filter((item) => !uids || uids.includes(getDocPages()[item.page_index]?.uid));
    if (!long.length) return true;
    const sizes = long.map(fittingSize), can = sizes.every(Boolean), lost = long.reduce((sum, item) => sum + linesLost(item, sheetSize(item)), 0);
    const pages = [...new Set(long.map((item) => item.page_index + 1))].sort((a, b) => a - b);
    const kinds = new Set(long.map((item) => item.type)), name = kinds.size > 1 ? "文字框與便利貼" : kinds.has("note") ? "便利貼" : "文字框";
    const answer = await window.foldpdfConfirm(`第 ${pages.join("、")} 頁的${name}超過一頁，有 ${lost} 行不會出現在儲存或列印的結果。`
      + (can ? "" : `\n文字太多，縮小字級也放不下。請加寬${name}，或分成幾個${name}。`),
      { title: name + "超出頁面", okText: "回去調整", cancelText: "", altText: !can ? "" : long.length > 1 ? "縮小字級並繼續" : `縮小為 ${sizes[0]} pt 並繼續` });
    if (answer !== "alt") {
      host.showPage(getDocPages()[long[0].page_index].uid);
      selectObject(long[0].id);
      return false;
    }
    checkpoint("縮小字級", "第 " + pages.join("、") + " 頁");
    long.forEach((item, i) => {
      const page = sheetSize(item), nh = heightOf({ ...item, font_size: sizes[i] }, page) / page.height;
      Object.assign(item, { font_size: sizes[i], nh, ny: FOOT / page.height }, item.type === "textbox" && { min_nh: Math.min(item.min_nh ?? nh, nh) });
    });
    syncSelectionStyle();
    updateFloatingBar();
    refreshAllPageOverlays();
    return true;
  }

  // The frame holds all of its text, also when it was made smaller.
  function sizeTextbox(el, item, page) {
    const nh = Math.max(item.nh, heightOf(item, page) / page.height), lost = linesLost(item, page);
    if (item.type === "textbox") el.style.height = nh * 100 + "%";
    el.classList.toggle("too-long", lost > 0);
    let flag = el.querySelector(".too-long-flag");
    if (!lost) return flag?.remove();
    if (!flag) {
      flag = document.createElement("div");
      flag.className = "too-long-flag";
      el.appendChild(flag);
    }
    flag.textContent = `超出頁面，有 ${lost} 行看不到`;
    flag.style.top = (1 - item.ny) / nh * 100 + "%";  // At the foot of the page
  }

  const seeThrough = (hex, opacity) => hex + Math.round(Math.max(0, Math.min(1, opacity)) * 255).toString(16).padStart(2, "0");
  // The edge of a note is a darker shade of its color.
  const darker = (hex) => "#" + [1, 3, 5].map((i) => Math.round(parseInt(hex.slice(i, i + 2), 16) * 0.72).toString(16).padStart(2, "0")).join("");
  // How the last note looked, for the next one, also after a restart. Without a chosen font it follows the document.
  const PLAIN_NOTE = { color: "#FEF08A", text_color: "#1F2937", font_id: "", bg_opacity: 1, font_size: 11 };
  const noteLook = () => ({ ...PLAIN_NOTE, ...host.prefs?.noteLook });
  const noteFont = (uid) => (ed.fontsById.has(noteLook().font_id) ? noteLook().font_id : fontForNewText(uid));

  function rememberNote({ fontId, fontSize, color, bgColor, bgOpacity, plainFont }, offered) {
    const font_id = plainFont === fontId ? "" : fontId !== offered ? fontId : noteLook().font_id;
    host.savePrefs({ noteLook: { color: bgColor, text_color: color, font_id, bg_opacity: bgOpacity, font_size: Math.max(6, Math.min(72, fontSize)) } });
  }

  // --- Pictures: one element for each, and one copy of its content, however often the page is drawn anew ---
  const pictures = new Map(), pictureUrls = new Map(), pictureIds = new Map();

  function pictureId(data) {
    if (!pictureIds.has(data)) pictureIds.set(data, "p_" + Array.from(crypto.getRandomValues(new Uint8Array(8)), (byte) => byte.toString(16).padStart(2, "0")).join(""));
    return pictureIds.get(data);
  }

  function pictureOf(item) {
    const data = item.image_base64;
    let img = pictures.get(item.id);
    if (img?.pictureData !== data) {
      if (!pictureUrls.has(data) && !data.includes(";base64,")) pictureUrls.set(data, data);
      if (!pictureUrls.has(data)) {
        const comma = data.indexOf(","), type = /^data:([^;,]+)/.exec(data)?.[1] || "image/png";
        const bytes = Uint8Array.from(atob(data.slice(comma + 1)), (ch) => ch.charCodeAt(0));
        pictureUrls.set(data, URL.createObjectURL(new Blob([bytes], { type })));
      }
      img = document.createElement("img");
      img.pictureData = data;
      img.src = pictureUrls.get(data);
      pictures.set(item.id, img);
    }
    img.alt = item.summaryLabel || "圖片";
    return img;
  }

  // What a tab has on its pages, now or in one of its steps
  const everDrawn = (tab) => [...(tab?.drafts || []), ...[...(tab?.undo || []), ...(tab?.redo || [])].flatMap((entry) => entry.before.drafts)];

  function pictureIdsOf(tab) {
    const items = everDrawn(tab === activeTab ? { drafts: ed.drafts, undo, redo } : tabDrafts.get(tab));
    return [...new Set(items.map((item) => item.image_base64).filter(Boolean))].map(pictureId);
  }

  // Pictures that no document and none of its steps have any more
  function releasePictures() {
    const items = [{ drafts: ed.drafts, undo, redo }, ...tabDrafts.values()].flatMap(everDrawn);
    const data = new Set(items.map((item) => item.image_base64)), here = new Set(ed.drafts.map((item) => item.id));
    for (const id of pictures.keys()) if (!here.has(id)) pictures.delete(id);
    for (const content of pictureIds.keys()) if (!data.has(content)) pictureIds.delete(content);
    for (const [content, url] of pictureUrls) {
      if (data.has(content)) continue;
      URL.revokeObjectURL(url);
      pictureUrls.delete(content);
    }
  }

  function createDraggableBoxElement(item, isRedact, scaleFactor, layer, uid) {
    const el = document.createElement("div");
    el.dataset.id = item.id;
    el.className = `overlay-draft-item kind-${isRedact ? "redact" : item.type}` + (ed.selectedId === item.id ? " selected" : "");
    el.style.left = `${item.nx * 100}%`;
    el.style.top = `${item.ny * 100}%`;
    el.style.width = `${item.nw * 100}%`;
    el.style.height = `${item.nh * 100}%`;

    if (isRedact) {
      // A mark over a single word has no room for it.
      const label = el.title = item.label || "待永久塗黑";
      if (item.nw * layer.clientWidth >= label.length * 11 + 4) el.textContent = label;
    } else if (item.type === "stamp" || item.type === "signature" || item.type === "image") {
      el.appendChild(pictureOf(item));
    } else if (item.type === "text_edit") {
      el.style.color = item.color || "#202124";
      applyTypographyCss(el, item, scaleFactor);
      if (item.line_width) {
        layoutLine(el, item, item, item.bg_color || "#FFFFFF");
        const heightPt = item.line_height * pageFor(uid, item.turn).pageInfo.height;
        el.style.fontSize = fittedLinePoints(item.font_size, heightPt) * scaleFactor + "px";
      } else el.style.background = item.bg_color || "#FFFFFF";
      const span = document.createElement("span");
      span.className = "line-preview";
      span.textContent = item.text || "";
      span.style.transformOrigin = item.align === "right" ? "right" : item.align === "center" ? "center" : "left";
      el.appendChild(span);
      const fit = () => {
        if (el.isConnected && span.offsetWidth > 0) {
          span.style.transform = `scaleX(${Math.min(1, el.clientWidth / span.offsetWidth)})`;
        }
      };
      requestAnimationFrame(() => {
        fit();
        document.fonts.ready.then(fit);
      });
      showLine(el, item, uid);
    } else if (item.type === "textbox") {
      el.style.background = item.bg_color && item.bg_color !== "transparent" ? seeThrough(item.bg_color, item.bg_opacity ?? 0.92) : "transparent";
      el.style.color = item.color || "#202124";
      const page = pageFor(uid, item.turn).pageInfo, content = document.createElement("div");
      content.className = "textbox-content";
      styleTextbox(content, item, scaleFactor);
      content.append(...textboxRows(item, page));
      el.appendChild(content);
      sizeTextbox(el, item, page);
    } else if (item.type === "note") {
      el.style.background = item.color || "#FEF08A";
      // Drawn like the saved note, see _draw_single_annotation.
      const strength = item.bg_opacity ?? 1, px = (points) => points * scaleFactor + "px";
      applyTypographyCss(el, { ...item, font_size: Math.max(8, Math.min(72, item.font_size || 10.5)) }, scaleFactor);
      Object.assign(el.style, { color: item.text_color || "#1F2937", background: seeThrough(item.color || "#FEF08A", strength),
        borderWidth: px(1), borderColor: seeThrough(item.border_color || "#CA8A04", strength), borderRadius: px(5),
        padding: `${px(4)} ${px(6)}`, height: "auto", minHeight: `${item.nh * 100}%`, minWidth: px(60) });
      const content = document.createElement("div");
      content.className = "note-content";
      content.textContent = item.text;
      el.appendChild(content);
      sizeTextbox(el, item, pageFor(uid, item.turn).pageInfo);
    }

    if (item.sourceBlockKey) return el;
    if (item.locked) {
      // It lies there like a part of the page: a click selects it, and it can be unlocked.
      el.classList.add("is-locked");
      el.addEventListener("mousedown", (ev) => dragObject(ev, item, uid));
      return el;
    }
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "draft-del-btn";
    delBtn.title = "刪除此項目";
    delBtn.textContent = "✕";
    delBtn.addEventListener("mousedown", (ev) => ev.stopPropagation());
    delBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (isRedact) removeRedactionById(item.id);
      else if (ev.shiftKey && !ed.mode && ed.selectedId !== item.id) toggleChosen(item);  // One more is meant, not one less.
      else removeDraftById(item.id);
    });
    el.appendChild(delBtn);
    const more = !isRedact && item.type !== "text_edit" && moreButton(item);
    if (more) el.appendChild(more);

    // Pictures and text boxes are resized at every side and corner. Beside the edge of the page the button to remove one
    // comes inside, since there is no room outside.
    const picture = ["image", "stamp", "signature"].includes(item.type), all = picture || item.type === "textbox";
    const placeButton = () => {
      const room = all && el.classList.contains("selected") ? 28 : 12;
      delBtn.style.top = item.ny * layer.clientHeight < room ? "2px" : "";
      delBtn.style.right = (1 - item.nx - item.nw) * layer.clientWidth < room ? "2px" : "";
      if (more) Object.assign(more.style, { top: delBtn.style.top, right: delBtn.style.right && "26px" });
      // At the edge of the page what is dragged comes inside, too.
      const edges = { left: item.nx * layer.clientWidth, right: (1 - item.nx - item.nw) * layer.clientWidth, top: item.ny * layer.clientHeight, bottom: (1 - item.ny - item.nh) * layer.clientHeight };
      for (const [side, way] of Object.entries(edges)) el.classList.toggle("by-" + side, way < 7);
    };
    el.classList.toggle("all-sides", all);
    placeButton();
    const resize = (ev, name) => {
      if (ev.button !== 0) return;
      if (ev.shiftKey && !isRedact && !ed.mode && !inlineBoxEdit && ed.selectedId !== item.id) return dragObject(ev, item, uid);  // One more
      ev.preventDefault();
      ev.stopPropagation();
      const rect = { width: Math.max(1, layer.clientWidth), height: Math.max(1, layer.clientHeight) }, turn = turnOf(layer), page = pageFor(uid, item.turn).pageInfo;
      // A note with much text is taller than its frame.
      const isNote = item.type === "note", origin = { ...item, nh: isNote ? el.offsetHeight / rect.height : item.nh };
      const snap = isRedact ? null : snapping(uid, [item], turn);
      let moved = false;
      const onMove = (mv) => {
        const [x, y] = along(turn, mv.clientX - ev.clientX, mv.clientY - ev.clientY);
        if (!moved && !x && !y) return;
        // The corners of a picture keep its shape, unless Shift is held.
        const shape = picture && name.length === 2 && !mv.shiftKey;
        const next = (snap?.size || withSize)(origin, name, x / rect.width, y / rect.height, shape, page, mv.altKey);
        if (!next || next.nw < 0.02 || next.nh < 0.012) return;
        if (!moved) {
          if (!(inlineBoxEdit && inlineBoxEdit.item === item && inlineBoxEdit.isNew)) checkpoint("調整物件大小");
          moved = true;
          updateFloatingBar();
        }
        Object.assign(item, next);
        if (item.type === "textbox") {
          if (/[ns]/.test(name)) item.min_nh = next.nh;
          fitTextbox(item, page);
          if (name.includes("n")) item.ny = Math.max(0, origin.ny + origin.nh - item.nh);
          const content = el.querySelector(".textbox-content");
          if (content) content.replaceChildren(...textboxRows(item, page));
        }
        Object.assign(el.style, { left: `${item.nx * 100}%`, top: `${item.ny * 100}%`, width: `${item.nw * 100}%` });
        el.style[isNote ? "minHeight" : "height"] = `${item.nh * 100}%`;
        if (isNote) fitTextbox(item, page);
        if (item.type === "textbox" || isNote) sizeTextbox(el, item, page);
        if (isNote) el.style.top = `${item.ny * 100}%`;
        placeButton();
        snap?.show(item, name, mv.altKey);
      };
      const onUp = () => {
        snap?.done();
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        // Its corner belongs to it: pressed there, it is selected like anywhere else.
        if (!isRedact && !ed.mode && !inlineBoxEdit && ed.selectedId !== item.id) selectObject(item.id);
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    };
    const lying = turnOf(layer) % 180, way = (name) => ({ nw: "nwse", se: "nwse", ne: "nesw", sw: "nesw", n: "ns", s: "ns", e: "ew", w: "ew" })[name];
    const cursor = (name) => (lying ? { nwse: "nesw", nesw: "nwse", ns: "ew", ew: "ns" }[way(name)] : way(name)) + "-resize";
    const handle = document.createElement("div");
    handle.className = "draft-resize-handle";
    if ((1 - item.ny - item.nh) * layer.clientHeight < 7) handle.style.bottom = "0";
    if ((1 - item.nx - item.nw) * layer.clientWidth < 7) handle.style.right = "0";
    handle.title = picture ? "拖曳調整大小，按住 Shift 可改變比例" : "拖曳調整大小";
    handle.style.cursor = cursor("se");
    handle.addEventListener("mousedown", (ev) => resize(ev, "se"));
    el.appendChild(handle);
    if (all || item.type === "note") {
      for (const [name, kind] of [["e", "for-width"], ["s", "for-height"], ...(all ? [["w", "for-width at-west"], ["n", "for-height at-north"]] : [])]) {
        const edge = document.createElement("div");
        edge.className = "draft-edge-handle " + kind;
        edge.style.cursor = cursor(name);
        edge.addEventListener("mousedown", (ev) => resize(ev, name));
        el.appendChild(edge);
      }
    }
    if (all) {
      for (const name of ["nw", "ne", "sw"]) {
        const corner = document.createElement("div");
        corner.className = "draft-corner at-" + name;
        corner.style.cursor = cursor(name);
        corner.title = handle.title;
        corner.addEventListener("mousedown", (ev) => resize(ev, name));
        el.appendChild(corner);
      }
    }

    el.addEventListener("mousedown", (ev) => {
      if (ev.target === delBtn || ev.target.matches?.(".draft-resize-handle, .draft-edge-handle, .draft-corner, .draft-more-btn, .inline-textbox-input")) return;
      if (!isRedact && !ed.mode && (ev.shiftKey || ed.chosen.has(item.id))) return dragObject(ev, item, uid);
      ev.preventDefault();
      ev.stopPropagation();
      dropGroupFrames();
      const prevSelected = ed.drafts.find(d => d.id === ed.selectedId);
      ed.selectedId = item.id;
      ed.selectedBlocks.clear();
      document.querySelectorAll(".overlay-draft-item.selected").forEach(node => node.classList.remove("selected"));
      el.classList.add("selected");
      placeButton();
      syncSelectionStyle();
      document.querySelectorAll(".overlay-text-block.selected").forEach(node => node.classList.remove("selected"));
      if (item.type === "textbox" || prevSelected?.type === "textbox") {
        updateFloatingBar();
      }
      const rect = { width: layer.clientWidth, height: layer.clientHeight }, turn = turnOf(layer);
      const startX = ev.clientX;
      const startY = ev.clientY;
      const origX = item.nx;
      const origY = item.ny;
      const snap = isRedact ? null : snapping(uid, [item], turn);
      let moved = false;
      const onMove = (mv) => {
        const [x, y] = along(turn, mv.clientX - startX, mv.clientY - startY);
        const dx = x / Math.max(1, rect.width);
        const dy = y / Math.max(1, rect.height);
        if (!moved && (dx || dy)) {
          if ((ev.ctrlKey || ev.metaKey) && !isRedact) layer.insertBefore(createDraggableBoxElement(leaveCopy(item), false, scaleFactor, layer, uid), el);
          else checkpoint("移動物件");
          moved = true;
          updateFloatingBar();
        }
        if (!moved) return;
        item.nx = Math.max(0, Math.min(1 - item.nw, origX + dx));
        item.ny = Math.max(0, Math.min(1 - objectBounds(item).nh, origY + dy));
        if (snap) Object.assign(item, snap.move(item, mv.altKey));
        el.style.left = `${item.nx * 100}%`;
        el.style.top = `${item.ny * 100}%`;
        snap?.show(item, "", mv.altKey);
      };
      const onUp = () => {
        snap?.done();
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });

    if (item.type === "textbox") {
      el.addEventListener("dblclick", (ev) => {
        ev.stopPropagation();
        openInlineTextBoxEditor(item, uid, { isNew: false });
      });
    } else if (item.type === "note" || item.type === "text_edit") {
      el.addEventListener("dblclick", (ev) => {
        ev.stopPropagation();
        openTextModal({
          title: item.type === "note" ? "編輯便利貼" : "修改文字與字型",
          text: item.text || "",
          fontSize: item.font_size || 13,
          fontId: item.font_id || ed.fmt.font_id,
          bold: Boolean(item.bold),
          italic: Boolean(item.italic),
          underline: Boolean(item.underline),
          align: item.align || "left",
          color: item.type === "note" ? (item.text_color || "#1F2937") : (item.color || "#202124"),
          bgColor: item.type === "note" ? (item.color || "#FEF08A") : (item.bg_color || "#FFFFFF"),
          bgOpacity: item.type === "note" ? (item.bg_opacity ?? 1) : null,
          showBg: true,
          showFontControls: item.type !== "note",
          noteBox: item.type === "note" ? { nw: item.nw, nh: item.nh, font_id: fontForNewText(uid), scale: scaleFactor, page: pageFor(uid, item.turn).pageInfo } : null,
          onConfirm: ({ text, fontSize, fontId, bold, italic, underline, align, color, bgColor, bgOpacity, size, plainFont }) => {
            checkpoint();
            item.text = text;
            item.font_size = fontSize;
            if (item.type !== "note") {
              item.font_id = fontId;
              item.bold = bold;
              item.italic = italic;
              item.underline = underline;
              item.align = align;
              item.color = color;
              item.bg_color = bgColor;
            } else {
              Object.assign(item, { color: bgColor, text_color: color, bg_opacity: bgOpacity, border_color: darker(bgColor), ...size });
              item.nx = Math.max(0, Math.min(1 - item.nw, item.nx));
              item.ny = Math.max(0, Math.min(1 - item.nh, item.ny));
              rememberNote({ fontId, fontSize, color, bgColor, bgOpacity, plainFont }, item.font_id);
              item.font_id = fontId;
              fitTextbox(item, pageFor(uid, item.turn).pageInfo);
            }
            updateFloatingBar();
            renderOverlayForPage(uid);
          },
        });
      });
    }

    return el;
  }

  // --- Objects on the page: select, move, copy and paste, as in a drawing program ---
  // Both windows of a split share what was copied, so it can go from one document to the other.
  function clipboard() {
    const owner = window.parent?.__foldpdfSplitHost ? window.parent : window;
    return (owner.__foldpdfObjectClip ||= { item: null });
  }

  const objectName = (item) => item.summaryLabel || TYPE_LABELS[item.type] || "物件";
  const selectedObject = () => ed.drafts.find((d) => d.id === ed.selectedId && !d.sourceBlockKey);

  function objectBounds(item) {
    if (item.type === "note") {  // As high as its text, and never narrower than it can be
      const page = sheetSize(item);
      if (page.height) return { nx: item.nx, ny: item.ny, nw: Math.max(item.nw, NOTE.wide / page.width), nh: Math.max(item.nh, noteHeight(item, page) / page.height) };
    }
    if (!item.points) return { nx: item.nx, ny: item.ny, nw: item.nw, nh: item.nh };
    const xs = item.points.map((p) => p[0]), ys = item.points.map((p) => p[1]);
    const nx = Math.min(...xs), ny = Math.min(...ys);
    return { nx, ny, nw: Math.max(...xs) - nx, nh: Math.max(...ys) - ny };
  }

  // Moved by a share of the page and kept on it. Points are replaced, since the undo steps share them.
  function shiftedObject(item, dx, dy) {
    const b = objectBounds(item);
    const x = Math.max(-b.nx, Math.min(Math.max(0, 1 - b.nx - b.nw), dx));
    const y = Math.max(-b.ny, Math.min(Math.max(0, 1 - b.ny - b.nh), dy));
    if (!item.points) return { nx: item.nx + x, ny: item.ny + y };
    const moved = ([px, py]) => [px + x, py + y];
    return { points: item.points.map(moved), ...(item.bend && { bend: moved(item.bend) }) };
  }

  const KEEP = {};  // What is selected stays selected
  function selectObject(id) {
    if (id !== KEEP) ed.selectedId = id;
    ed.selectedBlocks.clear();
    if (id) {
      window.getSelection()?.removeAllRanges();  // Ctrl+C is for the object now
      if (document.activeElement?.matches?.("input, select, button")) document.activeElement.blur();
    }
    syncSelectionStyle();
    updateFloatingBar();
    refreshAllPageOverlays();
  }

  function dragObject(ev, item, uid) {
    if (ev.button !== 0) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    if (ev.shiftKey && !ed.mode && !onWords(item)) return toggleChosen(item);
    if (item.locked && !ed.chosen.has(item.id)) return dragArea(ev, uid, item);
    if (ed.chosen.has(item.id)) return dragChosen(ev, item, uid);
    if (ed.selectedId !== item.id) selectObject(item.id);
    const { width, height } = pointOn(uid, item.turn, 0, 0);
    const snap = snapping(uid, [item], item.turn || 0);
    const origin = { ...item };
    let moved = false;
    const onMove = (mv) => {
      const [dx, dy] = along(item.turn || 0, mv.clientX - ev.clientX, mv.clientY - ev.clientY);
      if (!moved && Math.hypot(dx, dy) < 3) return;
      if (!moved) {
        if (ev.ctrlKey || ev.metaKey) {
          leaveCopy(item);
          if (item.type === "textmark") item.free = true;
        } else checkpoint("移動物件");
        moved = true;
        updateFloatingBar();
      }
      Object.assign(item, shiftedObject(origin, dx / width, dy / height));
      Object.assign(item, snap.move(item, mv.altKey));
      renderOverlayForPage(uid);
      snap.show(item, "", mv.altKey);
    };
    const onUp = () => {
      snap.done();
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  // --- Resizing: the ends of a line or an arrow, the corners and sides of everything else ---
  // A line or an arrow can be bent: `bend` is the place on the page that the middle of the curve goes through.
  const isArrow = (item) => item.points && item.summaryLabel === MODE_META.arrow.pill && (item.points.length === 5 || Boolean(item.bend));
  const isLine = (item) => item.points && !isArrow(item) && (item.points.length === 2 || Boolean(item.bend));
  const lineEnds = (item) => [item.points[0], item.points[item.points.length - (isArrow(item) ? 2 : 1)]];

  // The points of a line or an arrow between two ends, straight or bent.
  function linePoints(arrow, start, end, bend, strokeWidth, page) {
    const curve = bend ? curvePoints(start, end, bend) : [start, end];
    if (!arrow) return curve;
    // The head points the way the curve arrives
    const from = bend ? [2 * bend[0] - (start[0] + end[0]) / 2, 2 * bend[1] - (start[1] + end[1]) / 2] : start;
    return [...curve, ...arrowPoints(from, end, strokeWidth, page).slice(2)];
  }

  function curvePoints(start, end, bend, steps = 32) {
    return Array.from({ length: steps + 1 }, (_, i) => {
      const t = i / steps, a = (1 - t) * (1 - 2 * t), b = 4 * t * (1 - t), c = t * (2 * t - 1);
      return [0, 1].map((k) => a * start[k] + b * bend[k] + c * end[k]);
    });
  }

  // Near the straight line it snaps back to it, and nothing of the curve leaves the page.
  function withBend(origin, x, y, page) {
    const [start, end] = lineEnds(origin), middle = [(start[0] + end[0]) / 2, (start[1] + end[1]) / 2];
    const dx = (end[0] - start[0]) * page.width, dy = (end[1] - start[1]) * page.height;
    const off = Math.abs(dx * (y - start[1]) * page.height - dy * (x - start[0]) * page.width) / Math.hypot(dx, dy);
    let bend = null;
    if (off >= 4) {
      const inside = ([px, py]) => px >= -1e-9 && px <= 1 + 1e-9 && py >= -1e-9 && py <= 1 + 1e-9;
      for (let part = 1; part > 0; part -= 0.02) {
        bend = [middle[0] + (x - middle[0]) * part, middle[1] + (y - middle[1]) * part];
        if (curvePoints(start, end, bend).every(inside)) break;
      }
    }
    return { bend, points: linePoints(isArrow(origin), start, end, bend, origin.stroke_width, page) };
  }

  function addGrips(frame, item, uid) {
    const { layer, pageInfo } = pageFor(uid, item.turn), b = objectBounds(item), lying = (item.turn || 0) % 180;
    const add = (name, x, y, cursor, change) => {
      const grip = document.createElement("div");
      grip.className = "shape-grip";
      grip.dataset.grip = name;
      grip.title = name === "bend" ? "拖曳彎曲，點兩下恢復直線" :
        name === "start" || name === "end" ? "拖曳調整長度與方向，按住 Shift 對齊水平、垂直或 45 度" : "拖曳調整大小，按住 Shift 維持比例";
      Object.assign(grip.style, { left: x, top: y, cursor });
      grip.addEventListener("mousedown", (ev) => dragGrip(ev, item, uid, change));
      frame.appendChild(grip);
      return grip;
    };
    if (isLine(item) || isArrow(item)) {
      // The frame lies 5 px outside the line.
      const along = (v, from, size) => `calc(5px + ${size ? (v - from) / size : 0} * (100% - 10px))`;
      const ends = lineEnds(item);
      const place = ([x, y]) => [along(x, b.nx, b.nw), along(y, b.ny, b.nh)];
      const length = Math.hypot((ends[1][0] - ends[0][0]) * layer.clientWidth, (ends[1][1] - ends[0][1]) * layer.clientHeight);
      if (item.summaryLabel !== MODE_META.underline.pill && (item.bend || length >= 36)) {
        const node = add("bend", ...place(item.bend || [(ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2]), "move",
          (origin, x, y, shift, page) => withBend(origin, x, y, page));
        node.addEventListener("dblclick", (ev) => {
          ev.stopPropagation();
          if (!item.bend) return;
          checkpoint("恢復直線", "第 " + (item.page_index + 1) + " 頁");
          Object.assign(item, { bend: null, points: linePoints(isArrow(item), ...ends, null, item.stroke_width, pageInfo) });
          updateFloatingBar();
          renderOverlayForPage(uid);
        });
      }
      if (!ed.mode) ["start", "end"].forEach((name, i) => {
        add(name, ...place(ends[i]), "crosshair", (origin, x, y, shift, page) => withEnd(origin, i, x, y, shift, page));
      });
      return;
    }
    const wide = b.nw * layer.clientWidth >= 26, tall = b.nh * layer.clientHeight >= 26;
    const corners = wide && tall ? ["nw", "ne", "sw", "se"] : !wide && !tall ? ["se"] : [];
    const sides = wide || tall ? ["n", "e", "s", "w"] : [];
    const cursors = lying ? { nw: "nesw", se: "nesw", ne: "nwse", sw: "nwse", n: "ew", s: "ew", e: "ns", w: "ns" } :
      { nw: "nwse", se: "nwse", ne: "nesw", sw: "nesw", n: "ns", s: "ns", e: "ew", w: "ew" };
    for (const name of [...sides, ...corners]) {
      const at = (low, high) => (name.includes(low) ? "0%" : name.includes(high) ? "100%" : "50%");
      add(name, at("w", "e"), at("n", "s"), cursors[name] + "-resize", (origin, x, y, shift, page, snap, free) => snap.size(origin, name, x, y, shift, page, free)).dataset.sizes = name;
    }
  }

  function dragGrip(ev, item, uid, change) {
    if (ev.button !== 0) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    const turn = item.turn || 0, { width, height, page: pageInfo } = pointOn(uid, turn, 0, 0), origin = { ...item };
    // The pointer need not hit the middle of the grip.
    const grip = ev.currentTarget.getBoundingClientRect();
    const ends = isLine(item) || isArrow(item), snap = snapping(uid, [item], turn), { sizes } = ev.currentTarget.dataset;
    const offX = ev.clientX - grip.left - grip.width / 2, offY = ev.clientY - grip.top - grip.height / 2;
    let moved = false;
    const onMove = (mv) => {
      if (!moved && Math.hypot(mv.clientX - ev.clientX, mv.clientY - ev.clientY) < 2) return;
      // For an end the place on the page, for a corner or side how far it went
      const to = pointOn(uid, turn, mv.clientX - offX, mv.clientY - offY), [dx, dy] = along(turn, mv.clientX - ev.clientX, mv.clientY - ev.clientY);
      const next = ends ? change(origin, to.x / width, to.y / height, mv.shiftKey, pageInfo) : change(origin, dx / width, dy / height, mv.shiftKey, pageInfo, snap, mv.altKey);
      if (!next) return;
      if (!moved) {
        checkpoint("調整物件大小");
        moved = true;
        updateFloatingBar();
        document.body.style.cursor = getComputedStyle(ev.target).cursor;
      }
      Object.assign(item, next);
      renderOverlayForPage(uid);
      if (sizes) snap.show(item, sizes, mv.altKey);
    };
    const onUp = () => {
      snap.done();
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  const onPage = (v) => Math.max(0, Math.min(1, v));

  function withEnd(origin, index, x, y, shift, page) {
    const old = lineEnds(origin), fixed = old[1 - index], underline = origin.summaryLabel === MODE_META.underline.pill;
    let end = [onPage(x), underline ? fixed[1] : onPage(y)];
    if (shift && !underline) {
      let dx = (end[0] - fixed[0]) * page.width, dy = (end[1] - fixed[1]) * page.height;
      const turn = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * (Math.PI / 4), cos = Math.cos(turn), sin = Math.sin(turn);
      let length = Math.hypot(dx, dy);
      // Shortened where it would leave the page, so the direction stays true
      const room = (step, from, size) => (Math.abs(step) < 1e-9 ? Infinity : (step > 0 ? (1 - from) * size : from * size) / Math.abs(step));
      length = Math.min(length, room(cos, fixed[0], page.width), room(sin, fixed[1], page.height));
      dx = length * cos;
      dy = length * sin;
      end = [fixed[0] + dx / page.width, fixed[1] + dy / page.height];
    }
    if (Math.hypot((end[0] - fixed[0]) * page.width, (end[1] - fixed[1]) * page.height) < 3) return null;
    const [start, stop] = index ? [fixed, end] : [end, fixed];
    const next = { ...origin, bend: null, points: linePoints(isArrow(origin), start, stop, null, origin.stroke_width, page) };
    if (!origin.bend) return { points: next.points };
    // The curve turns and grows with its ends and keeps its shape.
    const size = [page.width, page.height], way = (a, b) => [0, 1].map((k) => (b[k] - a[k]) * size[k]);
    const [ax, ay] = way(...old), [bx, by] = way(old[0], origin.bend), [cx, cy] = way(start, stop), whole = ax * ax + ay * ay;
    const u = (bx * ax + by * ay) / whole, v = (by * ax - bx * ay) / whole;
    return withBend(next, start[0] + (u * cx - v * cy) / page.width, start[1] + (u * cy + v * cx) / page.height, page);
  }

  function withSize(origin, name, dx, dy, shift, page) {
    const b = objectBounds(origin), least = 4;
    const axis = (low, high, from, size, move, full) => {
      const way = name.includes(high) ? 1 : name.includes(low) ? -1 : 0;
      if (!way || size * full < 0.5) return { way: 0, anchor: from + size / 2, factor: 1, room: Infinity };
      const anchor = way > 0 ? from : from + size;
      return { way, anchor, factor: Math.max(least / (size * full), (size + way * move) / size), room: (way > 0 ? 1 - anchor : anchor) / size };
    };
    const h = axis("w", "e", b.nx, b.nw, dx, page.width), v = axis("n", "s", b.ny, b.nh, dy, page.height);
    if (!h.way && !v.way) return null;
    if (shift) {
      // The side that went further decides. From a side the other direction grows around the middle.
      const wanted = !h.way ? v.factor : !v.way ? h.factor : Math.abs(h.factor - 1) > Math.abs(v.factor - 1) ? h.factor : v.factor;
      const middle = (a, from, size) => (a.way || !size ? a.room : 2 * Math.min(a.anchor, 1 - a.anchor) / size);
      h.factor = v.factor = Math.min(wanted, middle(h, b.nx, b.nw), middle(v, b.ny, b.nh));
    } else {
      h.factor = Math.min(h.factor, h.room);
      v.factor = Math.min(v.factor, v.room);
    }
    const px = (x) => h.anchor + (x - h.anchor) * h.factor, py = (y) => v.anchor + (y - v.anchor) * v.factor;
    if (origin.points) return { points: origin.points.map(([x, y]) => [onPage(px(x)), onPage(py(y))]) };
    return { nx: px(b.nx), ny: py(b.ny), nw: b.nw * h.factor, nh: b.nh * v.factor };
  }

  const DRAWING_MODES = ["highlight", "underline", "rect", "ink", "line", "arrow", "ellipse"];

  // With a drawing tool in hand Ctrl reaches the objects below it, so a line just drawn can be pulled out again.
  function objectUnderCtrl(ev, uid) {
    if (!(ev.ctrlKey || ev.metaKey) || !DRAWING_MODES.includes(ed.mode)) return null;
    const { layer, pageIndex } = ed.pageElements.get(uid) || {};
    if (!layer) return null;
    let x, y, near, page;
    const distance = ([ax, ay], [bx, by]) => {
      const dx = bx - ax, dy = by - ay, length = dx * dx + dy * dy;
      const t = length ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / length)) : 0;
      return Math.hypot(x - ax - t * dx, y - ay - t * dy);
    };
    const hit = (item) => {
      const at = pointOn(uid, item.turn, ev.clientX, ev.clientY), scale = at.width / at.page.width;
      ({ page } = at);
      [x, y, near] = [at.x / scale, at.y / scale, 8 / scale];
      if (item.points && item.id !== ed.selectedId) {
        const points = item.points.map(([px, py]) => [px * page.width, py * page.height]);
        return points.some((p, i) => i && distance(points[i - 1], p) <= Math.max(near, item.stroke_width / 2));
      }
      const b = objectBounds(item);
      return x >= b.nx * page.width - near && x <= (b.nx + b.nw) * page.width + near &&
        y >= b.ny * page.height - near && y <= (b.ny + b.nh) * page.height + near;
    };
    const here = ed.drafts.filter((d) => d.page_index === pageIndex && DRAWING_MODES.includes(d.type) && !d.locked);
    return here.find((d) => d.id === ed.selectedId && hit(d)) || here.reverse().find(hit) || markAt(uid, ev.clientX, ev.clientY);
  }

  // --- Marks on selected words. They belong to the words, so they are neither moved nor resized ---
  // A copy of one is free: it can be put anywhere, like a drawn object.
  const onWords = (item) => item.type === "textmark" && !item.free;

  const MARKS = {
    highlight: { label: "螢光筆", color: "#FDE047", opacity: 0.4 },
    underline: { label: "底線", color: "#E11D48", opacity: 1 },
    strike: { label: "刪除線", color: "#E11D48", opacity: 1 },
  };

  // The parts are kept as shares of the whole mark. Here they are shares of the page.
  const markParts = (item) => item.parts.map(([x, y, w, h]) =>
    [item.nx + x * item.nw, item.ny + y * item.nh, w * item.nw, h * item.nh]);

  // pages: what speech.selection() found, lines in the direction of the text
  async function markText(style, pages) {
    if (!host.allows("annotate")) return host.askUnlock();
    if (host.settleForDrawing && !await host.settleForDrawing()) return;
    const { label, color, opacity } = MARKS[style], items = [];
    for (const { uid, lines, rotation, points, width, height } of pages) {
      const entry = ed.pageElements.get(uid);
      if (!entry) continue;
      const rows = [];
      for (const line of lines) {
        const last = rows[rows.length - 1], gap = last ? (line.nx - last.nx - last.nw) * width : 0;
        // Words of one line are marked together with the space between them.
        if (last && Math.abs(last.ny - line.ny) < line.nh * 0.3 && gap > -2 && gap < line.nh * height * 1.2) last.nw = line.nx + line.nw - last.nx;
        else rows.push({ ...line });
      }
      const boxes = rows.map(({ nx, ny, nw, nh, baseline, font_size }) => {
        let top = ny, tall = nh;
        if (style !== "highlight") {
          const size = font_size ? Math.min(nh, font_size / points) : nh, foot = ny + (baseline || nh * 0.82);
          tall = Math.max(0.9 / points, size * 0.07);
          top = style === "underline" ? foot + size * 0.12 : foot - size * 0.34 - tall / 2;
        }
        let box = [nx, top, nx + nw, top + tall].map(onPage);
        for (let turn = rotation; turn > 0; turn -= 90) box = [1 - box[3], box[0], 1 - box[1], box[2]];
        return box;
      });
      if (!boxes.length) continue;
      const nx = Math.min(...boxes.map((b) => b[0])), ny = Math.min(...boxes.map((b) => b[1]));
      const nw = Math.max(...boxes.map((b) => b[2])) - nx, nh = Math.max(...boxes.map((b) => b[3])) - ny;
      if (!(nw > 0 && nh > 0)) continue;
      items.push({ id: uidShort(), type: "textmark", style, summaryLabel: label, page_index: entry.pageIndex, color, opacity, nx, ny, nw, nh,
        parts: boxes.map((b) => [(b[0] - nx) / nw, (b[1] - ny) / nh, (b[2] - b[0]) / nw, (b[3] - b[1]) / nh]) });
    }
    if (!items.length) return;
    if (ed.mode) setMode(null);
    checkpoint(label, "第 " + (items[0].page_index + 1) + " 頁");
    ed.drafts.push(...items);
    selectObject(items[0].id);
  }

  function markAt(uid, clientX, clientY) {
    const { layer, pageIndex } = ed.pageElements.get(uid) || {};
    if (!layer) return null;
    return ed.drafts.filter((d) => d.type === "textmark" && d.page_index === pageIndex).reverse().find((d) => {
      const at = pointOn(uid, d.turn, clientX, clientY), x = at.x / at.width, y = at.y / at.height, reach = 4 / at.height;  // A line is thin
      return markParts(d).some(([mx, my, mw, mh]) => x >= mx && x <= mx + mw && y >= my - reach && y <= my + mh + reach);
    }) || null;
  }

  function bindMarks(pageEl, uid) {
    // Ctrl pulls a copy out of a mark. Without it the drag selects the words below.
    const underCtrl = (ev) => (ev.ctrlKey || ev.metaKey) && !ed.mode &&
      !ev.target.closest(".shape-hit, .shape-grip, .overlay-draft-item, input, select, textarea, button") ? markAt(uid, ev.clientX, ev.clientY) : null;
    pageEl.addEventListener("mousedown", (ev) => {
      const item = ev.button === 0 && underCtrl(ev);
      if (item) dragObject(ev, item, uid);
    }, true);
    pageEl.addEventListener("mousedown", (ev) => { if (startsArea(ev, pageEl)) dragArea(ev, uid); });
    pageEl.addEventListener("dblclick", (ev) => writeHere(ev, uid));
    pageEl.addEventListener("pointermove", (ev) => pageEl.classList.toggle("copying", Boolean(underCtrl(ev))));
    pageEl.addEventListener("click", (ev) => {
      if (ed.mode || ev.button || !(window.getSelection()?.isCollapsed ?? true) ||
        ev.target.closest(".shape-hit, .shape-frame, .overlay-draft-item, input, select, textarea, button")) return;
      const item = markAt(uid, ev.clientX, ev.clientY);
      if (item) selectObject(item.id);
    });
  }

  function bindObjectCopy(layer, uid) {
    // The brush starts on pointerdown, the frames on mousedown.
    layer.addEventListener("pointerdown", (ev) => { if (ev.button === 0 && objectUnderCtrl(ev, uid)) ev.stopImmediatePropagation(); }, true);
    layer.addEventListener("mousedown", (ev) => {
      const item = objectUnderCtrl(ev, uid);
      if (item) dragObject(ev, item, uid);
    }, true);
    layer.addEventListener("pointermove", (ev) => {
      layer.classList.toggle("copying", (ev.ctrlKey || ev.metaKey) && (ed.mode ? Boolean(objectUnderCtrl(ev, uid)) : true));
    });
  }

  // Dragging with Ctrl takes a copy along: one stays where the object was.
  function leaveCopy(item) {
    checkpoint("複製" + objectName(item), "第 " + (item.page_index + 1) + " 頁");
    const copy = { ...item, id: uidShort() };
    ed.drafts.splice(ed.drafts.indexOf(item), 0, copy);
    return copy;
  }

  // What several objects have in common goes with each of them: the size of their page, and that they were one.
  function copyObjects(items, cut = false) {
    const { width, height } = getDocPages()[items[0].page_index], key = activeTab + ":" + items[0].page_index;
    const plain = items.map(({ id, page_index, place, rot, locked, ...rest }) => rest);
    Object.assign(clipboard(), { id: uidShort(), item: plain[0], items: plain, width, height, pasted: cut ? {} : { [key]: 1 } });
    if (cut) removeObjects(items, "剪下");
    host.toast(`已${cut ? "剪下" : "複製"} ${items.length} 個物件，按 Ctrl+V 貼上。`);
  }

  function copyObject(item, cut = false) {
    const uid = entryAt(item.page_index)?.pageInfo.uid || host.getCurrentUid(), { width, height } = pageFor(uid, item.turn).pageInfo;
    const { id, page_index, place, rot, locked, ...rest } = item;
    // By page, how often it was pasted there. A copy goes beside its original, not on top of it.
    const pasted = cut ? {} : { [activeTab + ":" + page_index]: 1 };
    Object.assign(clipboard(), { id: uidShort(), item: rest, items: null, width, height, pasted });
    if (cut) {
      checkpoint("剪下" + objectName(item), "第 " + (page_index + 1) + " 頁");
      ed.drafts = ed.drafts.filter((d) => d !== item);
      selectObject(null);
    }
    host.toast(`已${cut ? "剪下" : "複製"}「${objectName(item)}」，按 Ctrl+V 貼上。`);
  }

  // From the menu of a page: what was copied last goes where the menu was opened. False when there is nothing.
  async function pasteAt(picture, place) {
    if (!picture && !clipboard().item) return false;
    const index = ed.pageElements.get(place.uid)?.pageIndex;
    if (index === undefined) return true;
    const at = { ...place, pageIndex: index };
    await (picture ? pastePicture(picture, at) : pasteObject(at));
    return true;
  }

  const entryAt = (index) => [...ed.pageElements.values()].find((e) => e.pageIndex === index);

  async function pasteObject(at = null) {
    const { item, items, width, height, pasted } = clipboard();
    if (item && !host.allows("annotate")) return host.askUnlock(() => pasteObject(at));
    if (items) return pasteObjects(at);
    if (!item || (host.settleForDrawing && !await host.settleForDrawing())) return;
    const entry = at ? entryAt(at.pageIndex) : getActivePageEntry();
    if (!entry) return;
    const { pageIndex } = entry, page = pageFor(entry.pageInfo.uid, item.turn).pageInfo;
    if (at) Object.assign(at, shownBox({ nx: at.nx, ny: at.ny, nw: 0, nh: 0 }, (360 - (item.turn || 0)) % 360));
    if (ed.mode) setMode(null);  // What was pasted can be put in its place right away
    // The same size on paper, whatever the size of the other page. Text finds its lines anew on a narrower one, anything
    // else that is larger than the page gets smaller as a whole.
    const b = objectBounds(item), whole = { nw: b.nw * width / page.width, nh: b.nh * height / page.height };
    const share = ["textbox", "note"].includes(item.type) || layout.fits(whole) ? 1 : layout.share(whole, pageRoom(page));
    if (share < 1 && !await askToShrink(1, pageIndex, share)) return;
    const sx = width / page.width * share, sy = height / page.height * share;
    const copy = { ...inSize(item, share), id: uidShort(), page_index: pageIndex, ...(item.type === "textmark" && { free: true }) };
    const resized = ([x, y]) => [b.nx + (x - b.nx) * sx, b.ny + (y - b.ny) * sy];
    if (item.points) Object.assign(copy, { points: item.points.map(resized), ...(item.bend && { bend: resized(item.bend) }) });
    else Object.assign(copy, { nw: Math.min(1, item.nw * sx), nh: Math.min(1, item.nh * sy) });
    if (copy.min_nh) copy.min_nh = Math.min(1, copy.min_nh * sy);
    fitTextbox(copy, page);  // On a narrower page its lines are shorter.
    if (at) {
      const now = objectBounds(copy);
      Object.assign(copy, shiftedObject(copy, at.nx - now.nx - now.nw / 2, at.ny - now.ny - now.nh / 2));
      checkpoint("貼上" + objectName(item), "第 " + (pageIndex + 1) + " 頁");
      ed.drafts.push(copy);
      return selectObject(copy.id);
    }
    const key = activeTab + ":" + pageIndex, times = pasted[key] || 0, step = 14 * times;
    pasted[key] = times + 1;
    if (share < 1) Object.assign(copy, shiftedObject(copy, ...layout.within(objectBounds(copy), pageRoom(page))));
    const before = objectBounds(copy);
    Object.assign(copy, shiftedObject(copy, step / page.width, step / page.height));
    const after = objectBounds(copy);
    if (times && Math.abs(after.nx - before.nx) < 0.004 && Math.abs(after.ny - before.ny) < 0.004) {
      Object.assign(copy, shiftedObject(copy, -step / page.width, -step / page.height));  // In the corner there is only the way back
    }
    checkpoint("貼上" + objectName(item), "第 " + (pageIndex + 1) + " 頁");
    ed.drafts.push(copy);
    selectObject(copy.id);
  }

  // The part of a page that things are made to fit into: printers leave its edge empty.
  const pageRoom = (page) => [1 - 2 * FOOT / page.width, 1 - 2 * FOOT / page.height];

  const askToShrink = (count, pageIndex, share) => window.foldpdfConfirm(
    `${count > 1 ? `這 ${count} 個物件` : "這個物件"}比第 ${pageIndex + 1} 頁大，照原本的大小貼上會超出頁面。\n可以等比例縮小為 ${Math.max(1, Math.floor(share * 100))}%，${count > 1 ? "相對位置不變" : "形狀不變"}。`,
    { title: "這一頁放不下", okText: "縮小並貼上" });

  // Letters and lines get smaller together with the object they belong to, as far as they can be written.
  const inSize = (item, share) => ({ ...item, ...(share < 1 && {
    ...(item.font_size && { font_size: Math.max(item.type === "note" ? 8 : 4, item.font_size * share) }),
    ...(item.stroke_width && { stroke_width: Math.max(0.8, item.stroke_width * share) }) }) });

  // An object with the same size on paper on a page of another size, at the same distance from the corner `from`
  function onOtherPage(item, from, scale, page) {
    const b = objectBounds(item), copy = { ...item, ...(item.type === "textmark" && { free: true }) };
    const [sx, sy] = item.turn % 180 ? [scale[1], scale[0]] : scale;
    const place = ([x, y]) => [b.nx + (x - b.nx) * sx, b.ny + (y - b.ny) * sy];
    if (item.points) Object.assign(copy, { points: item.points.map(place), ...(item.bend && { bend: place(item.bend) }) });
    else Object.assign(copy, { nw: item.nw * sx, nh: item.nh * sy });
    if (copy.min_nh) copy.min_nh *= sy;
    const was = shownBox(b, item.turn), now = shownBox(objectBounds(copy), item.turn);
    return movedOnPage(copy, from.nx + (was.nx - from.nx) * scale[0] - now.nx, from.ny + (was.ny - from.ny) * scale[1] - now.ny, page, false);
  }

  async function pasteObjects(at) {
    const { items, width, height, pasted } = clipboard();
    if (host.settleForDrawing && !await host.settleForDrawing()) return;
    const entry = at ? entryAt(at.pageIndex) : getActivePageEntry();
    if (!entry) return;
    const { pageIndex, pageInfo: page } = entry, from = layout.around(items.map(shownBounds));
    if (ed.mode) setMode(null);
    const inShare = (share) => items.map((item) => {
      const copy = onOtherPage(inSize(item, share), from, [width / page.width * share, height / page.height * share], page);
      const own = pageFor(entry.pageInfo.uid, copy.turn).pageInfo;
      if (copy.type === "textbox") copy.nw += 2 * BOX_PAD * (1 - share) / own.width;  // Its edge stays as wide, so the lines break where they did.
      fitTextbox(copy, own);
      return { ...copy, id: uidShort(), page_index: pageIndex };
    });
    let copies = inShare(1), area = layout.around(copies.map(shownBounds)), share = 1;
    if (!layout.fits(area)) {
      // Text does not get smaller by quite the same share.
      for (let tries = 0; tries < 6 && !(area.nw <= pageRoom(page)[0] + 1e-6 && area.nh <= pageRoom(page)[1] + 1e-6); tries++) {
        share *= layout.share(area, pageRoom(page));
        copies = inShare(share);
        area = layout.around(copies.map(shownBounds));
      }
      if (!await askToShrink(items.length, pageIndex, share)) return;
    }
    const key = activeTab + ":" + pageIndex, times = pasted[key] || 0;
    if (!at) pasted[key] = times + 1;
    let way = at ? [at.nx - area.nx - area.nw / 2, at.ny - area.ny - area.nh / 2] : [14 * times / page.width, 14 * times / page.height];
    if (share < 1) way = layout.within(area, pageRoom(page), way);
    const [dx, dy] = layout.onPage(copies.map(shownBounds), ...way);
    copies = copies.map((copy) => movedOnPage(copy, dx, dy, page));
    checkpoint(`貼上 ${copies.length} 個物件`, "第 " + (pageIndex + 1) + " 頁");
    ed.drafts.push(...copies);
    chooseObjects(copies.map((copy) => copy.id));
  }

  // --- Capture of a part of the page ---
  let capture = null;  // { pageIndex, nx, ny, nw, nh }
  let captureView = null;

  function dropCapture() {
    capture = null;
    captureView?.watch.disconnect();
    captureView = null;
    $("capture-bar").hidden = true;
  }

  function showCapture(layer) {
    const shade = document.createElement("div"), frame = document.createElement("div");
    shade.className = "capture-shade";
    frame.className = "capture-frame";
    shade.appendChild(document.createElement("i"));
    frame.addEventListener("mousedown", (ev) => dragCapture(ev, layer, "move"));
    for (const name of ["n", "e", "s", "w", "nw", "ne", "sw", "se"]) {
      const grip = document.createElement("div");
      grip.className = "capture-grip";
      grip.dataset.grip = name;
      grip.addEventListener("mousedown", (ev) => dragCapture(ev, layer, name));
      frame.appendChild(grip);
    }
    layer.append(shade, frame);
    captureView?.watch.disconnect();
    // Zooming changes where the page is without drawing it again.
    const watch = new ResizeObserver(placeCapture);
    captureView = { layer, frame, hole: shade.firstChild, watch };
    watch.observe(layer);
    placeCapture();
  }

  // The buttons lie under the frame, or where there is room when it reaches down to the edge.
  function placeCapture() {
    if (!capture || !captureView) return;
    const { layer, frame, hole } = captureView, bar = $("capture-bar");
    for (const el of [frame, hole]) {
      Object.assign(el.style, { left: `${capture.nx * 100}%`, top: `${capture.ny * 100}%`, width: `${capture.nw * 100}%`, height: `${capture.nh * 100}%` });
    }
    const view = $("reader-scroll").getBoundingClientRect(), base = bar.offsetParent?.getBoundingClientRect() || $("reader-main-col").getBoundingClientRect();
    const box = layer.getBoundingClientRect(), left = box.left + capture.nx * box.width, top = box.top + capture.ny * box.height;
    const right = left + capture.nw * box.width, bottom = top + capture.nh * box.height;
    bar.hidden = Boolean(capture.drawing) || !layer.isConnected || bottom < view.top || top > view.bottom || right < view.left || left > view.right;
    if (bar.hidden) return;
    const { offsetWidth: w, offsetHeight: h } = bar;
    const y = bottom + 8 + h <= view.bottom - 4 ? bottom + 8 : top - 8 - h >= view.top + 4 ? top - 8 - h : Math.min(bottom, view.bottom) - h - 12;
    const x = Math.max(view.left + 4, Math.min(right - w, view.right - w - 20));
    Object.assign(bar.style, { left: `${x - base.left}px`, top: `${y - base.top}px` });
  }

  function dragCapture(ev, layer, name) {
    if (ev.button !== 0) return;
    ev.preventDefault();
    ev.stopPropagation();
    window.focus();
    if (document.activeElement?.matches?.("input, select, button")) document.activeElement.blur();  // Enter is for the frame now
    const box = layer.getBoundingClientRect(), from = { ...capture }, area = capture;
    const onMove = (mv) => {
      if (capture !== area) return;
      const dx = (mv.clientX - ev.clientX) / box.width, dy = (mv.clientY - ev.clientY) / box.height;
      if (name === "move") {
        area.nx = Math.max(0, Math.min(1 - from.nw, from.nx + dx));
        area.ny = Math.max(0, Math.min(1 - from.nh, from.ny + dy));
      } else {
        // A side can be pulled over to the other side.
        const xs = [from.nx + (name.includes("w") ? dx : 0), from.nx + from.nw + (name.includes("e") ? dx : 0)].map(onPage).sort((a, b) => a - b);
        const ys = [from.ny + (name.includes("n") ? dy : 0), from.ny + from.nh + (name.includes("s") ? dy : 0)].map(onPage).sort((a, b) => a - b);
        Object.assign(area, { nx: xs[0], nw: xs[1] - xs[0], ny: ys[0], nh: ys[1] - ys[0] });
      }
      placeCapture();
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      if (capture !== area) return;
      area.drawing = false;
      if (area.nw * box.width < 6 || area.nh * box.height < 6) {
        dropCapture();
        refreshAllPageOverlays();
      } else placeCapture();
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  async function takeCapture(action) {
    const area = capture, entry = area && [...ed.pageElements.values()].find((e) => e.pageIndex === area.pageIndex);
    if (!entry || area.busy) return;
    area.busy = true;
    window.focus();  // In a split, only the side with the focus may write to the clipboard
    const { nx, ny, nw, nh, pageIndex } = area, { width } = entry.pageInfo;
    // At least as sharp as on the screen
    const density = entry.layer.getBoundingClientRect().width * (window.devicePixelRatio || 1) / width;
    const done = await host.captureArea(action, pageIndex, { nx, ny, nw, nh, density });
    area.busy = false;
    if (!done) return;
    if (action === "copy") clipboard().capture = { ...done, points: nw * width };
    if (capture === area) setMode(null);
  }

  function bindCapture() {
    $("reader-scroll").addEventListener("scroll", placeCapture, { passive: true });
    window.addEventListener("resize", placeCapture);
    $("capture-bar").addEventListener("click", (ev) => {
      const action = ev.target.closest("button")?.dataset.capture;
      if (action === "cancel") setMode(null);
      else if (action) takeCapture(action);
    });
    $("capture-text-close").addEventListener("click", () => $("capture-text-dialog").close());
    $("capture-text-copy").addEventListener("click", async () => {
      const field = $("capture-text");
      try {
        await navigator.clipboard.writeText(field.value);
      } catch {
        field.select();
        document.execCommand("copy");
      }
      $("capture-text-dialog").close();
      host.toast("已複製辨識到的文字。", "success");
    });
  }

  // --- Color, width, opacity and pattern of the selected line or shape ---
  let styleShown = null, restyling = "", toolStyle = null;
  // The next drawing keeps the settings of the tools, whatever object was looked at in between.
  function restoreToolStyle() {
    for (const [id, value] of Object.entries(toolStyle || {})) $(id).value = value;
    toolStyle = styleShown = null;
    restyling = "";
  }
  const framedObject = () => ed.drafts.find((d) => d.id === ed.selectedId && !d.locked && (["note", "textmark"].includes(d.type) || DRAWING_MODES.includes(d.type)));
  const styledObject = () => (ed.mode ? null : framedObject());

  function showObjectStyle(bar, item) {
    // Not while a number is being typed there
    if (styleShown === item.id && bar.contains(document.activeElement)) return;
    styleShown = item.id;
    toolStyle ||= Object.fromEntries(["ann-color", "brush-width", "brush-pattern"].map((id) => [id, $(id).value]));
    if (/^#[0-9a-f]{6}$/i.test(item.color || "")) $("ann-color").value = item.color;
    if (item.stroke_width) $("brush-width").value = Math.round(item.stroke_width * 10) / 10;
    $("brush-opacity").max = item.type === "highlight" || item.style === "highlight" ? 85 : 100;
    $("brush-opacity").value = Math.round((item.opacity || (item.type === "highlight" ? 0.36 : 1)) * 100);
    $("brush-pattern").value = item.dashed ? "dash" : "solid";
    keepClear(bar, item);
  }

  // The settings lie over the page, so that selecting does not move the page, and out of the way of the object.
  function keepClear(bar, item) {
    const layer = [...ed.pageElements.values()].find((e) => e.pageIndex === item.page_index)?.layer, view = $("reader-scroll");
    if (!layer || !view) return;
    const box = layer.getBoundingClientRect(), b = shownBox(objectBounds(item), item.turn), top = view.getBoundingClientRect().top;
    bar.classList.toggle("at-bottom", box.top + b.ny * box.height < top + 64 && box.top + (b.ny + b.nh) * box.height > top);
  }

  function restyleObject(control) {
    // What was just drawn still has its frame. It follows the settings together with the tool.
    const item = framedObject();
    if (!item) return;
    const style = drawingStyle();
    const width = Number($("brush-width").value);
    if (control === "brush-width" && !(width >= 0.8 && width <= 18)) return;  // Still being typed
    const entry = [...ed.pageElements.values()].find((e) => e.pageIndex === item.page_index);
    // Dragging through the colors is one step to undo.
    if (restyling !== item.id + control) checkpoint("變更" + objectName(item) + "樣式", "第 " + (item.page_index + 1) + " 頁");
    restyling = item.id + control;
    if (control === "ann-color") {
      item.color = style.color;
      if (item.type === "note") item.border_color = darker(item.color);
    }
    if (control === "brush-opacity") item.opacity = style.opacity;
    if (control === "brush-pattern") item.dashed = style.dashed;
    if (item.type === "textmark") Object.assign(MARKS[item.style], { color: item.color, opacity: item.opacity });  // Also for the next one
    if (control === "brush-width") {
      item.stroke_width = style.stroke_width;
      if (isArrow(item) && entry) item.points = linePoints(true, ...lineEnds(item), item.bend, item.stroke_width, pageFor(entry.pageInfo.uid, item.turn).pageInfo);
    }
    updateFloatingBar();
    if (entry) renderOverlayForPage(entry.pageInfo.uid);
  }

  function bindObjectStyle() {
    for (const id of ["ann-color", "brush-width", "brush-opacity", "brush-pattern"]) {
      $(id).addEventListener("input", () => restyleObject(id));
      $(id).addEventListener("change", () => { restyling = ""; });
    }
    for (const type of ["copy", "cut", "paste"]) {
      document.addEventListener(type, (ev) => {
        const el = ev.target?.nodeType === 1 ? ev.target : document.body;
        const handled = host.sideClipboard?.(ev.type, ev.clipboardData, el) ?? clipboardEvent(ev.type, ev.clipboardData, el);
        if (handled) ev.preventDefault();
      });
    }
  }

  // --- The clipboard of the system: it knows whether an object here or a picture elsewhere was copied last ---
  const OBJECT_TYPE = "application/x-foldpdf-object";
  function clipboardEvent(type, data, el) {
    if (!data || !objectsReady(el)) return false;
    if (type !== "paste") {
      if (type === "copy" && ed.mode === "capture" && capture) {
        takeCapture("copy");
        return true;
      }
      const items = chosenObjects();
      if (!items.length || !(window.getSelection()?.isCollapsed ?? true)) return false;
      if (type === "cut" && items.some((item) => item.locked)) {
        tellLocked();
        return true;
      }
      if (items.length > 1) copyObjects(items, type === "cut");
      else copyObject(items[0], type === "cut");
      data.setData(OBJECT_TYPE, clipboard().id);
      return true;
    }
    const own = data.getData(OBJECT_TYPE), clip = clipboard();
    if (clip.item && own === clip.id) {
      pasteObject();
      return true;
    }
    const picture = [...data.items].find((entry) => entry.kind === "file" && PICTURES.test(entry.type))?.getAsFile();
    if (!picture) return false;
    pastePicture(picture);
    return true;
  }

  const PICTURES = /^image\/(png|jpe?g|webp|gif|bmp)$/;

  async function readPicture(file) {
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
    const image = new Image();
    image.src = dataUrl;
    await image.decode();
    return { dataUrl, width: image.naturalWidth, height: image.naturalHeight };
  }

  const pastePicture = (file, at = null) => placePictures([file], at);

  // Pictures from the clipboard or from the file manager, one step to undo. at is where they were let go.
  // One after the other: a question about the first one is answered before the next one looks for its place.
  let placing = Promise.resolve();
  async function placePictures(files, at = null, name = "貼上") {
    if (files.some((file) => file.size > 30 * 1024 * 1024)) return host.toast(`圖片超過 30 MB，請先縮小再${name}。`, "error");
    if (!host.allows("annotate")) return host.askUnlock(() => placePictures(files, at, name));
    const tab = activeTab;
    placing = placing.then(() => tab === activeTab && putPictures(files, at, name)).catch((err) => host.toast(err.message, "error"));
    return placing;
  }

  const PICTURE_GAP = 12, NOT_IN_THE_WAY = ["highlight", "textmark"];
  // What takes up room on a page, as shown
  const takenOn = (pageIndex) => live(ed.drafts).filter((d) => d.page_index === pageIndex && !isText(d) && !NOT_IN_THE_WAY.includes(d.type))
    .map((d) => shownBox(objectBounds(d), d.turn));
  const beside = (box, nx, nw) => box.nx + box.nw <= nx + 0.0005 || box.nx >= nx + nw - 0.0005;

  // The first height from here down where nothing is in the way. Null when it does not fit on the page any more.
  function freeHeight(taken, { nx, nw, nh }, from, end, gap) {
    for (let ny = from; ny + nh <= end + 0.0005;) {
      const hits = taken.filter((b) => !beside(b, nx, nw) && b.ny < ny + nh - 0.0005 && b.ny + b.nh > ny + 0.0005);
      if (!hits.length) return ny;
      ny = Math.max(...hits.map((b) => b.ny + b.nh)) + gap;
    }
    return null;
  }

  // Where a picture goes by itself: its size on this page, a free place for it, and the largest one that is left if there is none.
  function placeForPicture({ dataUrl, width, height }, entry) {
    const { layer, pageInfo: page, pageIndex } = entry;
    const box = layer.getBoundingClientRect(), view = $("reader-scroll").getBoundingClientRect();
    // As large as it was on the screen: one of its pixels is one of the screen, at the zoom in use and the scale of Windows.
    // What is larger than the page goes between its margins.
    const shown = page.width / box.width / (window.devicePixelRatio || 1);
    const margin = Math.min(36, page.width * 0.06, page.height * 0.06), room = [page.width - 2 * margin, page.height - 2 * margin];
    // What was captured here comes back in its own size. It has more pixels than the screen shows.
    const own = clipboard().capture, paper = own && own.width === width && own.height === height && own.points / own.width;
    const scale = paper && width * paper <= page.width && height * paper <= page.height ? paper : Math.min(shown, room[0] / width, room[1] / height);
    const size = { nw: Math.max(12, width * scale) / page.width, nh: Math.max(12, height * scale) / page.height };
    const middle = (from, to, low, high) => (Math.min(to, high) > Math.max(from, low) ? ((Math.max(from, low) + Math.min(to, high)) / 2 - from) / (to - from) : 0.5);
    const inView = {
      nx: Math.max(0, Math.min(1 - size.nw, middle(box.left, box.right, view.left, view.right) - size.nw / 2)),
      ny: Math.max(0, Math.min(1 - size.nh, middle(box.top, box.bottom, view.top, view.bottom) - size.nh / 2)),
    };
    const top = margin / page.height, end = 1 - top, gap = PICTURE_GAP / page.height, taken = takenOn(pageIndex);
    const last = live(ed.drafts).filter((d) => d.type === "image" && d.page_index === pageIndex).at(-1);
    let nx = inView.nx, starts = [inView.ny, top];
    if (last) {
      // One under the other, as the steps of a manual
      const above = shownBox(objectBounds(last), last.turn);
      nx = above.nx + size.nw <= 1 ? above.nx : (1 - size.nw) / 2;
      starts = [above.ny + above.nh + gap, top];
    } else if (page.is_blank && !ed.drafts.some((d) => d.page_index === pageIndex)) {
      nx = (1 - size.nw) / 2;  // An empty sheet is filled from the top.
      starts = [top];
    }
    // In view it may reach into the margin of the page, where it would not go by itself.
    for (const from of starts) {
      const ny = freeHeight(taken, { nx, ...size }, from, !last && from === inView.ny ? 1 : end, gap);
      if (ny !== null) return { size, place: { nx, ny, ...size } };
    }
    const rows = taken.filter((b) => !beside(b, nx, size.nw)).sort((a, b) => a.ny - b.ny);
    let from = top, best = { ny: 0, nh: 0 };
    for (const [low, high] of [...rows.map((b) => [b.ny - gap, b.ny + b.nh + gap]), [end, end]]) {
      if (low - from > best.nh) best = { ny: from, nh: low - from };
      from = Math.max(from, high);
    }
    const share = Math.min(1, best.nh / size.nh);
    const smaller = best.nh * page.height >= 48 && size.nw * share * page.width >= 24 ? { nx, ny: best.ny, nw: size.nw * share, nh: size.nh * share } : null;
    return { size, place: null, smaller };
  }

  async function putPictures(files, at, name) {
    if (host.settleForDrawing && !await host.settleForDrawing()) return;
    const pictures = [];
    for (const file of files) {
      try {
        pictures.push(await readPicture(file));
      } catch (_) {
        host.toast(file.name && name !== "貼上" ? `無法讀取圖片「${file.name}」。` : "無法讀取剪貼簿裡的圖片。", "error");
      }
    }
    let entry = at ? entryAt(at.pageIndex) : getActivePageEntry();
    if (!entry || !pictures.length) return;
    if (ed.mode) setMode(null);
    const group = uidShort(), begun = new Set();
    let item = null, onward = false, added = false;
    for (const [n, picture] of pictures.entries()) {
      let found = placeForPicture(picture, entry), { place } = found;
      if (at && !n) {
        // Where it was let go, or where the menu was opened, also on top of something
        const { nw, nh } = found.size;
        place = { nw, nh, nx: Math.max(0, Math.min(1 - nw, at.nx - nw / 2)), ny: Math.max(0, Math.min(1 - nh, at.ny - nh / 2)) };
        while (ed.drafts.some((d) => d.page_index === entry.pageIndex && Math.abs(d.nx - place.nx) < 0.002 && Math.abs(d.ny - place.ny) < 0.002)) {
          const next = shiftedObject(place, 14 / entry.pageInfo.width, 14 / entry.pageInfo.height);
          if (next.nx === place.nx && next.ny === place.ny) break;
          Object.assign(place, next);
        }
      }
      if (!place) {
        // There is no room for it. Nothing is covered unasked, and what is there stays where it is.
        const after = getDocPages()[entry.pageIndex + 1]?.is_blank && entryAt(entry.pageIndex + 1), free = after && placeForPicture(picture, after).place;
        const answer = onward || await window.foldpdfConfirm(`第 ${entry.pageIndex + 1} 頁剩下的空間放不下這張圖片。`, {
          title: "這一頁放不下", okText: free ? `${name}到下一頁` : `新增下一頁並${name}`, altText: found.smaller ? "縮小放入剩餘空間" : "" });
        if (!answer) break;
        if (answer === "alt") place = found.smaller;
        else {
          onward = true;  // Also for the others that were let go together with it
          if (free) entry = after;
          else {
            const uid = await host.addPageAfter(entry.pageIndex);
            for (let left = 100; uid && left && !ed.pageElements.has(uid); left--) await new Promise((done) => setTimeout(done, 20));
            entry = uid && ed.pageElements.get(uid);
            if (!entry) break;
            added = true;
          }
          host.showPage(entry.pageInfo.uid);
          place = placeForPicture(picture, entry).place;
          if (!place) break;
        }
      }
      if (!begun.has(entry.pageIndex)) {
        begun.add(entry.pageIndex);
        checkpoint(name + "圖片", "第 " + (entry.pageIndex + 1) + " 頁" + (pictures.length > 1 ? ` · 共 ${pictures.length} 張` : ""));
        Object.assign(undo.at(-1), { group, ...(added && { newPage: true }) });
        added = false;
      }
      item = { id: uidShort(), type: "image", page_index: entry.pageIndex, image_base64: picture.dataUrl, opacity: 1, summaryLabel: name === "貼上" ? "貼上的圖片" : "圖片", ...place };
      ed.drafts.push(item);
    }
    if (!item) return;
    selectObject(item.id);
    entryAt(item.page_index)?.layer.querySelector(`[data-id="${item.id}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  // Picture files that were let go over a page. False when there is no page under them.
  function dropPictures(files, clientX, clientY) {
    const inside = (box) => clientX >= box.left && clientX <= box.right && clientY >= box.top && clientY <= box.bottom;
    if (!hasDoc() || !files.length || !files.every((file) => PICTURES.test(file.type)) || !inside($("reader-scroll").getBoundingClientRect())) return false;
    const entry = [...ed.pageElements.values()].find(({ layer }) => layer.isConnected && inside(layer.getBoundingClientRect()));
    if (!entry) return false;
    finishInline();
    const box = entry.layer.getBoundingClientRect();
    placePictures(files, { pageIndex: entry.pageIndex, nx: (clientX - box.left) / box.width, ny: (clientY - box.top) / box.height }, "插入");
    return true;
  }

  let nudged = { id: "", at: 0 };
  function nudgeObject(item, x, y) {
    const entry = [...ed.pageElements.values()].find((e) => e.pageIndex === item.page_index);
    if (!entry) return;
    // Several presses in a row are one step to undo.
    if (nudged.id !== item.id || Date.now() - nudged.at > 900) checkpoint("移動物件");
    nudged = { id: item.id, at: Date.now() };
    const { width, height } = pageFor(entry.pageInfo.uid, item.turn).pageInfo, [dx, dy] = along(item.turn, x, y);
    Object.assign(item, shiftedObject(item, dx / width, dy / height));
    updateFloatingBar();
    renderOverlayForPage(entry.pageInfo.uid);
  }

  // --- Several objects of one page at once ---
  const layout = window.objectLayout;
  const shownBounds = (item) => shownBox(objectBounds(item), item.turn);
  const chosenObjects = () => (ed.chosen.size ? live(ed.drafts).filter((d) => ed.chosen.has(d.id)) : [selectedObject()].filter(Boolean));
  const free = (items) => items.filter((item) => !item.locked);
  const tellLocked = () => host.toast("物件已鎖定。請先按物件上的鎖頭，或按右鍵選「解除鎖定」。", "info");
  const objectAt = (el) => el?.closest?.(".overlay-draft-item[data-id], .shape-hit[data-id], .shape-frame[data-id]");

  // One of them is an ordinary selection. Those that are gone are left out.
  function chooseOnly(ids) {
    const items = live(ed.drafts).filter((d) => ids.includes(d.id) && !d.sourceBlockKey);
    ed.selectedId = items.length === 1 ? items[0].id : null;
    if (items.length > 1) ed.chosen = new Set(items.map((d) => d.id));
  }

  function chooseObjects(ids) {
    chooseOnly(ids);
    selectObject(ed.chosen.size ? KEEP : ed.selectedId);
  }

  // With Shift: one more, or one less. Only on one page, so another page begins anew.
  function toggleChosen(item) {
    const before = chosenObjects().filter((d) => d.page_index === item.page_index && !onWords(d)).map((d) => d.id);
    chooseObjects(before.includes(item.id) ? before.filter((id) => id !== item.id) : [...before, item.id]);
  }

  // Moved by a share of the page as it is shown, also when the object lies on it another way
  function movedOnPage(item, dx, dy, page, keep = true) {
    const [x, y] = along(item.turn || 0, dx * page.width, dy * page.height), [w, h] = item.turn % 180 ? [page.height, page.width] : [page.width, page.height];
    if (keep) return { ...item, ...shiftedObject(item, x / w, y / h) };
    const by = ([px, py]) => [px + x / w, py + y / h];
    return item.points ? { ...item, points: item.points.map(by), ...(item.bend && { bend: by(item.bend) }) } : { ...item, nx: item.nx + x / w, ny: item.ny + y / h };
  }

  function shift(items, dx, dy, page) {
    for (const item of items) Object.assign(item, movedOnPage(item, dx, dy, page));
  }

  function removeObjects(items, how = "刪除") {
    const gone = free(items);
    if (!gone.length) return tellLocked();
    const { page_index } = gone[0];
    checkpoint(gone.length > 1 ? `${how} ${gone.length} 個物件` : how + objectName(gone[0]), "第 " + (page_index + 1) + " 頁");
    ed.drafts = ed.drafts.filter((d) => !gone.includes(d));
    chooseObjects(items.filter((item) => item.locked).map((item) => item.id));
  }

  function nudgeObjects(items, x, y) {
    const entry = entryAt(items[0].page_index), moving = free(items), key = moving.map((item) => item.id).join();
    if (!entry) return;
    if (!moving.length) return tellLocked();
    if (nudged.id !== key || Date.now() - nudged.at > 900) checkpoint(`移動 ${moving.length} 個物件`, "第 " + (items[0].page_index + 1) + " 頁");
    nudged = { id: key, at: Date.now() };
    const page = entry.pageInfo;
    shift(moving, ...layout.onPage(moving.map(shownBounds), x / page.width, y / page.height), page);
    updateFloatingBar();
    renderOverlayForPage(page.uid);
  }

  // Pressed on one of several: all of them go along. A click alone selects just this one.
  function dragChosen(ev, item, uid) {
    if (ev.button !== 0) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    const entry = ed.pageElements.get(uid), page = entry.pageInfo, moving = free(chosenObjects());
    const { width, height } = entry.layer.getBoundingClientRect(), boxes = moving.map(shownBounds);
    const snap = moving.length && snapping(uid, moving, 0);
    let origins = null, waiting = 0;
    const onMove = (mv) => {
      if (!moving.length || (!origins && Math.hypot(mv.clientX - ev.clientX, mv.clientY - ev.clientY) < 3)) return;
      if (!origins) {
        origins = moving.map((d) => ({ ...d }));
        const copying = ev.ctrlKey || ev.metaKey;
        checkpoint(`${copying ? "複製" : "移動"} ${moving.length} 個物件`, "第 " + (entry.pageIndex + 1) + " 頁");
        if (copying) for (const d of moving) ed.drafts.splice(ed.drafts.indexOf(d), 0, { ...d, id: uidShort() });
        updateFloatingBar();
      }
      let way = layout.onPage(boxes, (mv.clientX - ev.clientX) / width, (mv.clientY - ev.clientY) / height);
      const area = layout.around(boxes), now = { ...area, nx: area.nx + way[0], ny: area.ny + way[1] }, at = { ...now, ...snap.move(now, mv.altKey) };
      way = layout.onPage(boxes, at.nx - area.nx, at.ny - area.ny);
      moving.forEach((d, i) => Object.assign(d, movedOnPage(origins[i], ...way, page)));
      // Many pictures are drawn once for each frame of the screen, not for every report of the mouse.
      waiting ||= requestAnimationFrame(() => {
        waiting = 0;
        renderOverlayForPage(uid);
        if (origins) snap.show(layout.around(moving.map(shownBounds)), "", mv.altKey);
      });
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      cancelAnimationFrame(waiting);
      const moved = origins;
      origins = null;
      snap?.done?.();
      if (moved) renderOverlayForPage(uid);
      else selectObject(item.id);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  // --- A frame around what is to be selected ---
  // Where words can be selected, dragging goes on selecting words. There it takes Shift, beside the words.
  function startsArea(ev, pageEl) {
    if (ed.mode || ev.button !== 0 || ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey || inlineBoxEdit) return false;
    if (objectAt(ev.target) || ev.target.closest(".reader-text span, .rseg, a, input, select, textarea, button, .shape-grip")) return false;
    const index = ed.pageElements.get(pageEl.querySelector(".page-overlay-layer")?.dataset.uid)?.pageIndex;
    if (!live(ed.drafts).some((d) => d.page_index === index && !isText(d) && !onWords(d))) return false;
    if (!pageEl.querySelector(".reader-text span")) return true;
    return ev.shiftKey && (window.getSelection()?.isCollapsed ?? true);
  }

  // locked: what was pressed on, if it lies there like the page. It is selected by a click.
  function dragArea(ev, uid, locked = null) {
    ev.preventDefault();
    if (document.activeElement?.matches?.("input, select, textarea, button")) document.activeElement.blur();
    const { layer, pageIndex } = ed.pageElements.get(uid), rect = layer.getBoundingClientRect(), adding = ev.shiftKey;
    const before = adding ? chosenObjects().filter((d) => d.page_index === pageIndex).map((d) => d.id) : [];
    let frame = null, area = null;
    const at = (mv) => [onPage((mv.clientX - rect.left) / rect.width), onPage((mv.clientY - rect.top) / rect.height)], from = at(ev);
    const onMove = (mv) => {
      if (!frame && Math.hypot(mv.clientX - ev.clientX, mv.clientY - ev.clientY) < 4) return;
      if (!frame) {
        frame = document.createElement("div");
        frame.className = "overlay-live-rubberband";
        layer.appendChild(frame);
      }
      const to = at(mv);
      area = { nx: Math.min(from[0], to[0]), ny: Math.min(from[1], to[1]), nw: Math.abs(from[0] - to[0]), nh: Math.abs(from[1] - to[1]) };
      Object.assign(frame.style, { left: area.nx * 100 + "%", top: area.ny * 100 + "%", width: area.nw * 100 + "%", height: area.nh * 100 + "%" });
    };
    const onUp = () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      frame?.remove();
      if (!area) return locked ? selectObject(locked.id) : undefined;
      const found = selectable(pageIndex).filter((d) => layout.inside(shownBounds(d), area)).map((d) => d.id);
      chooseObjects([...before, ...found]);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  }

  const selectable = (pageIndex) => live(ed.drafts).filter((d) => d.page_index === pageIndex && !isText(d) && !d.sourceBlockKey && !onWords(d) && !d.locked);

  // --- Lines to snap to ---
  // Everything near an edge or a middle of something else goes there. As near as so many pixels of the screen, at every zoom.
  const REACH = 6;
  function snapping(uid, moving, turn) {
    const entry = ed.pageElements.get(uid), sheet = pageFor(uid, turn), page = entry.pageInfo;
    const size = [entry.layer.clientWidth || 1, entry.layer.clientHeight || 1], reach = (turn % 180 ? [size[1], size[0]] : size).map((px) => REACH / px);
    const others = live(ed.drafts).filter((d) => d.page_index === entry.pageIndex && !isText(d) && !onWords(d) && !moving.includes(d)).map(shownBounds);
    const margin = page.is_blank ? Math.min(36, page.width * 0.06, page.height * 0.06) : 0, paper = sheet.pageInfo;
    const targets = layout.lines(others.map((b) => shownBox(b, (360 - turn) % 360)), margin && [margin / paper.width, margin / paper.height]);
    const off = (alt) => alt || !host.snaps();
    let shown = [];
    const done = () => {
      for (const line of shown) line.remove();
      shown = [];
    };
    const bounds = (item) => (item.points || item.type === "note" ? objectBounds(item) : item);
    return {
      done,
      // Moved objects: answers their new place
      move(item, alt) {
        const [dx, dy] = off(alt) ? [0, 0] : layout.snapMove(bounds(item), targets, reach);
        return dx || dy ? shiftedObject(item, dx, dy) : {};
      },
      size(origin, name, x, y, shape, paperSize, alt) {
        const next = withSize(origin, name, x, y, shape, paperSize);
        if (!next || off(alt) || next.points) return next;
        const way = [name.includes("e") ? 1 : name.includes("w") ? -1 : 0, name.includes("s") ? 1 : name.includes("n") ? -1 : 0];
        const by = [
          way[0] && layout.toLine([way[0] > 0 ? next.nx + next.nw : next.nx], targets.x, reach[0]),
          way[1] && layout.toLine([way[1] > 0 ? next.ny + next.nh : next.ny], targets.y, reach[1]),
        ];
        if (!by[0] && !by[1]) return next;
        if (!shape) return withSize(origin, name, x + by[0], y + by[1], false, paperSize);
        // The shape is kept, so one side decides: the one that is nearer to its line.
        const nearX = by[0] && (!by[1] || Math.abs(by[0] / reach[0]) <= Math.abs(by[1] / reach[1]));
        const factor = nearX ? (next.nw + way[0] * by[0]) / origin.nw : (next.nh + way[1] * by[1]) / origin.nh;
        return withSize(origin, name, way[0] * origin.nw * (factor - 1), way[1] * origin.nh * (factor - 1), true, paperSize);
      },
      show(item, name, alt) {
        done();
        if (off(alt)) return;
        const b = bounds(item);
        const places = !name ? undefined : {
          x: name.includes("e") ? [b.nx + b.nw] : name.includes("w") ? [b.nx] : [], y: name.includes("s") ? [b.ny + b.nh] : name.includes("n") ? [b.ny] : [] };
        for (const { axis, at, from, to } of layout.touched(b, targets, places)) {
          const place = shownBox(axis === "x" ? { nx: at, ny: from, nw: 0, nh: to - from } : { nx: from, ny: at, nw: to - from, nh: 0 }, turn);
          const line = document.createElement("div");
          line.className = "snap-line " + (place.nw > place.nh ? "is-flat" : "is-upright");
          Object.assign(line.style, { left: place.nx * 100 + "%", top: place.ny * 100 + "%", width: place.nw * 100 + "%", height: place.nh * 100 + "%" });
          ed.pageElements.get(uid).layer.appendChild(line);
          shown.push(line);
        }
      },
    };
  }

  // --- What can be done with one object or several ---
  const ALIGN = [["left", "靠左對齊", "⇤"], ["center", "水平置中", "↔"], ["right", "靠右對齊", "⇥"], ["top", "靠上對齊", "⤒"], ["middle", "垂直置中", "↕"], ["bottom", "靠下對齊", "⤓"]];
  const LAYERS = [["front", "移到最上層", "Ctrl+Shift+]", "⤒"], ["forward", "上移一層", "Ctrl+]", "↑"], ["backward", "下移一層", "Ctrl+[", "↓"], ["back", "移到最下層", "Ctrl+Shift+[", "⤓"]];

  function alignObjects(how) {
    const items = free(chosenObjects()), page = entryAt(items[0]?.page_index)?.pageInfo;
    if (!page) return tellLocked();
    // Several line up among themselves, also with one that is locked. It stays where it is.
    const all = chosenObjects(), ways = layout.lineUp(all.map(shownBounds), how), label = ALIGN.find(([id]) => id === how)[1];
    if (all.every((item, i) => item.locked || Math.hypot(...ways[i]) < 1e-6)) return;
    checkpoint(label, "第 " + (items[0].page_index + 1) + " 頁");
    all.forEach((item, i) => { if (!item.locked) shift([item], ...ways[i], page); });
    updateFloatingBar();
    renderOverlayForPage(page.uid);
  }

  // The order on the page is the order in the file. Changed words stay below, and what is to be blacked out on top.
  function layerObjects(how) {
    const items = chosenObjects().filter((d) => !isText(d)), ids = new Set(items.map((d) => d.id));
    if (!items.length) return;
    if (items.some((d) => d.locked)) return tellLocked();
    const { page_index } = items[0], here = (d) => d.page_index === page_index && !isText(d);
    const stack = ed.drafts.filter(here), order = layout.restack(stack.map((d) => ({ id: d.id, box: shownBounds(d) })), ids, how);
    if (order.every((id, i) => id === stack[i].id)) {
      return host.toast(["front", "forward"].includes(how) ? "上面沒有其他重疊的物件。" : "下面沒有其他重疊的物件。", "info");
    }
    checkpoint(LAYERS.find(([id]) => id === how)[1], "第 " + (page_index + 1) + " 頁");
    const known = new Map(stack.map((d) => [d.id, d])), sorted = order.map((id) => known.get(id));
    ed.drafts = ed.drafts.map((d) => (here(d) ? sorted.shift() : d));
    updateFloatingBar();
    refreshAllPageOverlays();
  }

  function lockObjects(on = chosenObjects().some((d) => !d.locked)) {
    const items = chosenObjects().filter((d) => Boolean(d.locked) !== on);
    if (!items.length) return;
    checkpoint(on ? "鎖定物件" : "解除鎖定", "第 " + (items[0].page_index + 1) + " 頁");
    for (const item of items) item.locked = on;
    chooseObjects(chosenObjects().map((d) => d.id));
    host.toast(on ? "已鎖定。按物件上的鎖頭可以解除。" : "已解除鎖定。", "info");
  }

  // Beside the original and in front of it. The next time the copy is copied, so the copies form a row.
  function duplicateObjects() {
    if (!host.allows("annotate")) return host.askUnlock(duplicateObjects);
    const items = chosenObjects(), page = entryAt(items[0]?.page_index)?.pageInfo;
    if (!page) return;
    const boxes = items.map(shownBounds), step = [14 / page.width, 14 / page.height];
    let way = layout.onPage(boxes, ...step);
    if (Math.abs(way[0]) < step[0] / 2 && Math.abs(way[1]) < step[1] / 2) way = layout.onPage(boxes, -step[0], -step[1]);  // In the corner there is only the way back.
    const copies = items.map(({ place, rot, locked, ...item }) => ({ ...movedOnPage(item, ...way, page), id: uidShort(), ...(item.type === "textmark" && { free: true }) }));
    checkpoint(items.length > 1 ? `快速複製 ${items.length} 個物件` : "快速複製" + objectName(items[0]), "第 " + (items[0].page_index + 1) + " 頁");
    ed.drafts.push(...copies);
    chooseObjects(copies.map((copy) => copy.id));
  }

  // Ctrl with a key. They count only while something is selected and nothing is being typed.
  function objectShortcut(ev) {
    const items = chosenObjects(), key = ev.key.toLowerCase();
    if (!items.length || ed.mode) return null;
    const once = (action) => () => { if (!ev.repeat) action(); };
    if (key === "d" && !ev.shiftKey) return () => duplicateObjects();
    if (key === "a" && !ev.shiftKey) return once(() => chooseObjects(selectable(items[0].page_index).map((d) => d.id)));
    if (ev.code === "BracketRight") return () => layerObjects(ev.shiftKey ? "front" : "forward");
    if (ev.code === "BracketLeft") return () => layerObjects(ev.shiftKey ? "back" : "backward");
    return null;
  }

  const layerEntries = () => LAYERS.map(([id, label, key, ico]) => ({ ico, label, key, action: () => layerObjects(id) }));
  const alignEntries = () => ALIGN.map(([id, label, ico]) => ({ ico, label, action: () => alignObjects(id) }));

  // The menu of the object under the pointer: [title, entries], or null on the free page
  function objectMenu(ev, paste) {
    if (ed.mode || inlineBoxEdit) return null;
    const id = objectAt(ev.target)?.dataset.id, item = id && ed.drafts.find((d) => d.id === id && !d.sourceBlockKey);
    if (!item || onWords(item)) return null;
    if (!ed.chosen.has(id) && ed.selectedId !== id) selectObject(id);
    return menuFor(paste);
  }

  function menuFor(paste = null) {
    const items = chosenObjects(), several = items.length > 1, locked = items.every((d) => d.locked);
    const command = (name) => () => document.execCommand(name);
    return [several ? `已選取 ${items.length} 個物件` : objectName(items[0]), [
      { ico: "✂", label: "剪下", key: "Ctrl+X", disabled: locked, action: command("cut") },
      { ico: "⎘", label: "複製", key: "Ctrl+C", action: command("copy") },
      ...(paste ? [{ ico: "▣", label: "貼上", key: "Ctrl+V", action: paste }] : []),
      { ico: "⧉", label: "快速複製一份", key: "Ctrl+D", action: duplicateObjects },
      { sep: true },
      { ico: "▤", label: "圖層順序", disabled: locked, items: layerEntries() },
      { ico: "⇤", label: several ? "對齊物件" : "對齊頁面", disabled: locked, items: alignEntries() },
      { ico: locked ? "🔓" : "🔒", label: locked ? "解除鎖定" : "鎖定", action: () => lockObjects(!locked) },
      { sep: true },
      { ico: "✕", label: "刪除", key: "Delete", danger: true, disabled: locked, action: () => removeObjects(chosenObjects()) },
    ]];
  }

  // Beside the button to delete: everything else, for those who do not think of the right button of the mouse
  function moreButton(item) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "draft-more-btn";
    button.title = "圖層、對齊、鎖定、複製";
    button.setAttribute("aria-label", button.title);
    button.textContent = "⋯";
    button.addEventListener("mousedown", (ev) => ev.stopPropagation());
    button.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (ed.selectedId !== item.id) selectObject(item.id);
      openMenuAt(ev.clientX, ev.clientY + 6);
    });
    return button;
  }

  const openMenuAt = (clientX, clientY) => host.showMenu({ clientX, clientY, target: document.body }, ...menuFor());

  function dropGroupFrames() {
    document.querySelectorAll(".group-frame, .chosen-frame").forEach((node) => node.remove());
    document.querySelectorAll(".has-group").forEach((node) => node.classList.remove("has-group"));
    $("object-bar").classList.add("hidden");
  }

  // Around each of several, and around all of them. A lock can be seen without selecting anything.
  function showGroup(layer, pageIndex) {
    const add = (kind, box, id) => {
      const el = document.createElement("div");
      el.className = kind;
      if (id) el.dataset.for = id;
      Object.assign(el.style, { left: box.nx * 100 + "%", top: box.ny * 100 + "%", width: box.nw * 100 + "%", height: box.nh * 100 + "%" });
      layer.appendChild(el);
      return el;
    };
    for (const item of live(ed.drafts).filter((d) => d.locked && d.page_index === pageIndex)) {
      const mark = add("lock-mark" + (ed.selectedId === item.id || ed.chosen.has(item.id) ? " selected" : ""), shownBounds(item), item.id);
      const button = document.createElement("button");
      button.type = "button";
      button.title = "已鎖定，按一下解除鎖定";
      button.setAttribute("aria-label", button.title);
      button.innerHTML = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M5 7V5a3 3 0 016 0v2" fill="none" stroke="currentColor" stroke-width="1.6"/><rect x="3.2" y="7" width="9.6" height="6.6" rx="1.4" fill="currentColor"/></svg>';
      button.addEventListener("mousedown", (ev) => ev.stopPropagation());
      button.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (!ed.chosen.has(item.id)) selectObject(item.id);
        lockObjects(false);
      });
      mark.appendChild(button);
    }
    const items = ed.chosen.size ? chosenObjects().filter((d) => d.page_index === pageIndex) : [];
    if (!items.length) return;
    for (const item of items) add("chosen-frame", shownBounds(item), item.id);
    add("group-frame", layout.around(items.map(shownBounds)));
  }

  function showGroupBar() {
    const bar = $("object-bar"), items = ed.mode ? [] : ed.chosen.size ? chosenObjects() : [];
    bar.classList.toggle("hidden", !items.length);
    if (!items.length) return;
    $("object-count").textContent = `已選取 ${items.length} 個`;
    const locked = items.every((d) => d.locked);
    for (const button of bar.querySelectorAll("[data-align], [data-object=layers], [data-object=delete]")) button.disabled = locked;
    bar.querySelector("[data-object=lock]").textContent = locked ? "解除鎖定" : "鎖定";
    const layer = entryAt(items[0].page_index)?.layer, view = $("reader-scroll").getBoundingClientRect(), box = layer?.getBoundingClientRect();
    if (!box) return;
    const area = layout.around(items.map(shownBounds)), top = box.top + area.ny * box.height;
    bar.classList.toggle("at-bottom", top < view.top + 64 && top + area.nh * box.height > view.top);
  }

  function bindGroupBar() {
    $("object-bar").addEventListener("click", (ev) => {
      const button = ev.target.closest("button");
      if (!button) return;
      const { align, object } = button.dataset, box = button.getBoundingClientRect();
      if (align) alignObjects(align);
      else if (object === "layers") {
        ev.stopPropagation();
        host.showMenu({ clientX: box.left, clientY: box.bottom + 4, target: document.body }, "圖層順序", layerEntries());
      } else ({ lock: () => lockObjects(), copy: duplicateObjects, delete: () => removeObjects(chosenObjects()) })[object]();
      button.blur();
    });
  }

  // Two clicks on a free place of an empty sheet: write there. Nothing remains when nothing is written.
  async function writeHere(ev, uid) {
    const entry = ed.pageElements.get(uid);
    if (ed.mode || ev.button || !entry?.pageInfo.is_blank || inlineBoxEdit || objectAt(ev.target) || ev.target.closest(".reader-text span, input, select, textarea, button, a")) return;
    ev.preventDefault();
    window.getSelection()?.removeAllRanges();
    if (!host.allows("annotate")) return host.askUnlock();
    if (host.settleForDrawing && !await host.settleForDrawing()) return;
    const rect = entry.layer.getBoundingClientRect(), page = entry.pageInfo;
    const x = onPage((ev.clientX - rect.left) / rect.width - 4 / page.width);  // The first letter comes to the pointer.
    newTextbox(uid, x, onPage((ev.clientY - rect.top) / rect.height - 12 / page.height), Math.max(0.28, Math.min(0.6, 0.94 - x)), 0);
  }

  // The keys for the selected object. Null when the key is for something else.
  function objectsReady(el) {
    if (inlineEdit || inlinePara || inlineBoxEdit || !hasDoc() || !$("stage-reader").classList.contains("active")) return false;
    return !(el.isContentEditable || ["TEXTAREA", "SELECT"].includes(el.tagName) || el.closest?.("dialog, [role=menu]") ||
      (el.tagName === "INPUT" && !["color", "range", "checkbox", "radio"].includes(el.type)));
  }

  // Copying and pasting come as events of the clipboard, see clipboardEvent.
  function objectAction(ev, el = ev.target) {
    if (ev.isComposing || ev.altKey || !objectsReady(el)) return null;
    if (ev.ctrlKey || ev.metaKey) return objectShortcut(ev);
    if (ed.chosen.size) {
      const items = chosenObjects(), way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key];
      if (ev.key === "Escape") return () => selectObject(null);
      if (ev.key === "Delete" && !ev.shiftKey) return () => { if (!ev.repeat) removeObjects(items); };
      return way && el.type !== "range" ? () => nudgeObjects(items, way[0] * (ev.shiftKey ? 10 : 1), way[1] * (ev.shiftKey ? 10 : 1)) : null;
    }
    if (ed.mode === "capture") {
      if (ev.key === "Escape") return () => setMode(null);
      if (ev.key === "Enter" && capture && el.tagName !== "BUTTON") return () => { if (!ev.repeat) takeCapture("copy"); };
    }
    const item = selectedObject();
    const once = (action) => () => { if (!ev.repeat) action(); };
    const redaction = ed.redactions.find((d) => d.id === ed.selectedId);
    if (ev.key === "Delete" && !ev.shiftKey) return item ? once(() => (item.locked ? tellLocked() : removeDraftById(item.id))) : redaction ? once(() => removeRedactionById(redaction.id)) : null;
    if (!item && ev.key === "Escape" && [...DRAWING_MODES, "eraser", "textbox", "note", "stamp", "signature", "image"].includes(ed.mode)) {
      return () => setMode(null);
    }
    if (!item) return null;
    // With a tool in hand Esc puts it down, and what was just drawn can be moved and resized.
    if (ev.key === "Escape") {
      return () => {
        const drawing = Boolean(ed.mode);
        if (drawing) setMode(null);
        selectObject(drawing ? item.id : null);
      };
    }
    const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key];
    if (!way || el.type === "range" || onWords(item)) return null;
    if (item.locked) return once(tellLocked);
    const step = ev.shiftKey ? 10 : 1;
    return () => nudgeObject(item, way[0] * step, way[1] * step);
  }

  function rectsOverlap(a, b) {
    return a.nx < b.nx + b.nw && a.nx + a.nw > b.nx && a.ny < b.ny + b.nh && a.ny + a.nh > b.ny;
  }

  // A stroke has the same normalized points in the live layer and the PDF.
  // The SVG is in PDF points, so neither zoom nor page shape changes its width.
  function drawingStyle() {
    return {
      color: $("ann-color").value,
      stroke_width: Math.max(0.8, Math.min(18, Number($("brush-width").value) || 2)),
      opacity: Number($("brush-opacity").value) / 100 || 1,
      dashed: $("brush-pattern").value === "dash",
    };
  }

  function strokeStyle(shape, item) {
    shape.setAttribute("stroke-width", item.stroke_width);
    shape.setAttribute("stroke-opacity", item.opacity ?? 1);
    if (item.dashed) shape.setAttribute("stroke-dasharray", [4 * item.stroke_width, 3 * item.stroke_width].join(" "));
  }

  function strokeElement(svg, item, page) {
    const line = document.createElementNS(svg.namespaceURI, "polyline");
    line.setAttribute("fill", "none");
    line.setAttribute("stroke", item.color);
    strokeStyle(line, item);
    line.setAttribute("stroke-linecap", "round");
    line.setAttribute("stroke-linejoin", "round");
    svg.appendChild(line);
    const update = () => line.setAttribute("points", item.points.map(
      ([x, y]) => x * page.width + "," + y * page.height
    ).join(" "));
    update();
    return update;
  }

  function arrowPoints(start, end, strokeWidth, { width, height }) {
    const dx = (end[0] - start[0]) * width, dy = (end[1] - start[1]) * height;
    const angle = Math.atan2(dy, dx);
    const len = Math.min(Math.hypot(dx, dy) * 0.5, Math.max(9, 4 * strokeWidth));
    const wing = (a) => [end[0] - len * Math.cos(a) / width, end[1] - len * Math.sin(a) / height];
    return [start, end, wing(angle + 0.48), end, wing(angle - 0.48)];
  }

  // Takes away whatever its circle touches, so that a thin line need not be hit exactly.
  const ERASER = 14;  // Radius on the screen, as large as the circle of the cursor in styles.css
  function erasedAt(uid, clientX, clientY) {
    const { layer, pageIndex } = ed.pageElements.get(uid) || {};
    if (!layer) return [];
    let x, y, box;
    const near = (points, reach) => points.some(([bx, by], i) => {
      if (!i) return false;
      const [ax, ay] = points[i - 1], dx = bx - ax, dy = by - ay, length = dx * dx + dy * dy;
      const t = length ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / length)) : 0;
      return Math.hypot(x - ax - t * dx, y - ay - t * dy) <= reach;
    });
    return ed.drafts.filter((d) => {
      if (d.locked || d.page_index !== pageIndex || !["highlight", "rect", "ellipse", "ink", "textmark"].includes(d.type)) return false;
      ({ x, y, ...box } = pointOn(uid, d.turn, clientX, clientY));
      if (d.type === "textmark") {
        return markParts(d).some(([mx, my, mw, mh]) => x >= mx * box.width - ERASER && x <= (mx + mw) * box.width + ERASER &&
          y >= my * box.height - ERASER && y <= (my + mh) * box.height + ERASER);
      }
      const reach = ERASER + (d.stroke_width || 0) * box.width / box.page.width / 2;
      if (d.points) return near(d.points.map(([px, py]) => [px * box.width, py * box.height]), reach);
      const left = d.nx * box.width, top = d.ny * box.height, w = d.nw * box.width, h = d.nh * box.height;
      if (d.type === "highlight") return x >= left - ERASER && x <= left + w + ERASER && y >= top - ERASER && y <= top + h + ERASER;
      // A frame is its line. What stands inside it can be erased without it.
      if (d.type === "rect") return near([[left, top], [left + w, top], [left + w, top + h], [left, top + h], [left, top]], reach);
      return near(Array.from({ length: 49 }, (_, i) => {
        const a = i / 24 * Math.PI;
        return [left + w / 2 * (1 + Math.cos(a)), top + h / 2 * (1 + Math.sin(a))];
      }), reach);
    }).map((d) => d.id);
  }

  // A placed picture goes with a click on it, and only where nothing is drawn: erasing a line on a screenshot
  // or sweeping across it leaves the screenshot.
  function pictureAt(uid, clientX, clientY) {
    const { layer, pageIndex } = ed.pageElements.get(uid) || {};
    if (!layer) return [];
    return ed.drafts.filter((d) => {
      if (d.locked || d.page_index !== pageIndex || !["image", "stamp", "signature"].includes(d.type)) return false;
      const at = pointOn(uid, d.turn, clientX, clientY), x = at.x / at.width, y = at.y / at.height;
      return x >= d.nx && x <= d.nx + d.nw && y >= d.ny && y <= d.ny + d.nh;
    }).slice(-1).map((d) => d.id);
  }

  function bindEraser(layer, uid) {
    const mark = (ids) => layer.querySelectorAll("[data-id]").forEach((el) => el.classList.toggle("to-erase", ids.includes(el.dataset.id)));
    layer.addEventListener("pointermove", (ev) => {
      if (ed.mode !== "eraser" || ev.buttons) return;
      const drawn = erasedAt(uid, ev.clientX, ev.clientY);
      mark(drawn.length ? drawn : pictureAt(uid, ev.clientX, ev.clientY));
    });
    layer.addEventListener("pointerleave", () => { if (ed.mode === "eraser") mark([]); });
    layer.addEventListener("pointerdown", (ev) => {
      if (ed.mode !== "eraser" || !ev.isPrimary || ev.button !== 0) return;
      ev.preventDefault();
      let erased = false, swept = false, last = [ev.clientX, ev.clientY];
      const erase = (x, y, ids = erasedAt(uid, x, y)) => {
        if (!ids.length) return;
        // One sweep is one step to undo.
        if (!erased) checkpoint("橡皮擦", "第 " + ((ed.pageElements.get(uid)?.pageIndex ?? 0) + 1) + " 頁");
        erased = true;
        ed.drafts = ed.drafts.filter((d) => !ids.includes(d.id));
        if (ids.includes(ed.selectedId)) ed.selectedId = null;
        layer.querySelectorAll("[data-id]").forEach((el) => { if (ids.includes(el.dataset.id)) el.remove(); });
      };
      const onMove = (mv) => {
        // A quick hand moves far between two events.
        swept ||= Math.hypot(mv.clientX - ev.clientX, mv.clientY - ev.clientY) > 5;
        const [x, y] = last, steps = Math.max(1, Math.ceil(Math.hypot(mv.clientX - x, mv.clientY - y) / ERASER));
        for (let i = 1; i <= steps; i++) erase(x + (mv.clientX - x) * i / steps, y + (mv.clientY - y) * i / steps);
        last = [mv.clientX, mv.clientY];
      };
      const onUp = (up) => {
        window.removeEventListener("pointermove", onMove);
        window.removeEventListener("pointerup", onUp);
        window.removeEventListener("pointercancel", onUp);
        if (!erased && !swept && up.type === "pointerup") erase(...last, pictureAt(uid, ...last));
        if (!erased) return;
        updateFloatingBar();
        refreshAllPageOverlays();
      };
      window.addEventListener("pointermove", onMove);
      window.addEventListener("pointerup", onUp);
      window.addEventListener("pointercancel", onUp);
      erase(...last);
    });
  }

  function bindBrush(layer, uid) {
    layer.addEventListener("pointerdown", (ev) => {
      if (!ev.isPrimary || ev.button !== 0 || !["underline", "ink", "line", "arrow"].includes(ed.mode) ||
        ev.target?.closest?.(".shape-grip")) return;
      const entry = ed.pageElements.get(uid);
      const svg = layer.querySelector(".page-overlay-svg.live");
      if (!entry || !svg) return;
      ev.preventDefault();
      const mode = ed.mode;
      const horizontal = mode === "underline";
      const point = (e) => {
        const box = layer.getBoundingClientRect();
        const clamp = (v) => Math.max(0, Math.min(1, v));
        return [clamp((e.clientX - box.left) / box.width), clamp((e.clientY - box.top) / box.height)];
      };
      const start = point(ev);
      const straight = horizontal || ev.shiftKey;
      const item = {
        id: uidShort(), type: "ink", page_index: entry.pageIndex, points: [start, start],
        ...drawingStyle(),
        summaryLabel: MODE_META[mode].pill,
      };
      const render = strokeElement(svg, item, entry.pageInfo);
      const move = (e) => {
        if (e.pointerId !== ev.pointerId) return;
        const end = point(e);
        if (mode === "line" || mode === "arrow") {
          if (straight || e.shiftKey) end[1] = start[1];
          item.points = [start, end];
          if (mode === "arrow") {
            item.points = arrowPoints(start, end, item.stroke_width, entry.pageInfo);
          }
        } else if (straight || e.shiftKey) {
          item.points = [start, [end[0], start[1]]];
        } else {
          const last = item.points[item.points.length - 1];
          if (last[0] === end[0] && last[1] === end[1]) return;
          item.points.push(end);
        }
        render();
      };
      const finish = (e) => {
        if (e.pointerId !== ev.pointerId) return;
        layer.removeEventListener("pointermove", move);
        for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
          layer.removeEventListener(event, finish);
        }
        if (e.type === "pointerup" && ed.pageElements.get(uid) === entry && ed.mode === mode) {
          move(e);
          if (mode === "ink" || item.points[1].some((v, i) => v !== start[i])) {
            checkpoint(item.summaryLabel, "第 " + (entry.pageIndex + 1) + " 頁");
            ed.drafts.push(item);
            ed.selectedId = item.id;  // So that Ctrl+C right after drawing copies it
          }
          updateFloatingBar();
        }
        renderOverlayForPage(uid);
      };
      layer.setPointerCapture(ev.pointerId);
      layer.addEventListener("pointermove", move);
      for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
        layer.addEventListener(event, finish);
      }
    });
  }

  // An empty text box that is written in at once. Without a height it is as high as its text.
  function newTextbox(uid, x, y, nw, nh) {
    const entry = ed.pageElements.get(uid), height = nh || 0.065;
    const preSnapshot = snapshot(), font = fontForNewText(uid);
    const item = {
      id: uidShort(),
      type: "textbox",
      page_index: entry.pageIndex,
      nx: Math.max(0, Math.min(1 - nw, x)),
      ny: Math.max(0, Math.min(1 - height, y)),
      nw,
      nh: height,
      text: "",
      font_size: ed.fmt.font_size ? Number(ed.fmt.font_size) : 13,
      font_id: font,
      bold: Boolean(ed.fmt.bold),
      italic: Boolean(ed.fmt.italic),
      underline: Boolean(ed.fmt.underline),
      align: ed.fmt.align || "left",
      line_spacing: ed.fmt.line_spacing,
      min_nh: nh,
      color: ed.fmt.color || "#202124",
      bg_color: "#FFFFFF",
      border_color: "transparent",
      summaryLabel: `文字方塊 (${getFontLabel(font)})`,
    };
    ed.drafts.push(item);
    ed.selectedId = item.id;
    renderOverlayForPage(uid);
    openInlineTextBoxEditor(item, uid, { isNew: true, preSnapshot });
    followPageFont(item, uid);
  }

  function bindLayerPointerEvents(layer, uid) {
    // Back on the page the keys are for the page again, not for the number typed last in the settings.
    layer.addEventListener("pointerdown", () => {
      if (document.activeElement?.closest?.("#editor-floating-bar")) document.activeElement.blur();
    }, true);
    for (const type of ["pointerdown", "mousedown", "click", "dblclick"]) {
      layer.addEventListener(type, (ev) => {
        if (!ed.mode || !forbidden(ed.mode)) return;
        ev.preventDefault();
        ev.stopImmediatePropagation();
        if (type === "click") host.askUnlock();
      }, true);
    }
    bindObjectCopy(layer, uid);
    bindBrush(layer, uid);
    bindEraser(layer, uid);
    layer.addEventListener("mousedown", (ev) => {
      if (ev.button !== 0 || !ed.mode) return;
      const entry = ed.pageElements.get(uid);
      if (!entry) return;
      const { pageIndex, pageInfo } = entry;
      const rect = layer.getBoundingClientRect();
      if (rect.width < 10 || rect.height < 10) return;

      const startNx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
      const startNy = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));

      if (ed.mode === "capture") {
        ev.preventDefault();
        ev.stopPropagation();
        const old = capture && [...ed.pageElements.values()].find((e) => e.pageIndex === capture.pageIndex)?.pageInfo.uid;
        capture = { pageIndex, nx: startNx, ny: startNy, nw: 0, nh: 0, drawing: true };
        if (old && old !== uid) renderOverlayForPage(old);
        renderOverlayForPage(uid);
        dragCapture(ev, layer, "se");
        return;
      }

      if (ed.mode === "stamp" || ed.mode === "signature" || ed.mode === "image") {
        let dataUrl = ed.pendingImageDataUrl, aspect = ed.pendingImageAspect, label = ed.pendingImageLabel;
        // Resolve the date per placement, even after a date change or midnight.
        if (ed.mode === "stamp" && ed.pendingStamp) {
          const date = stampDate();
          if (date === null) return;
          ({ dataUrl, aspect } = generateStampPng(ed.pendingStamp, date));
          if (date) label += " " + date;
        }
        if (!dataUrl) {
          host.toast("請先於右側產生印章、繪製簽名或選擇圖片。", "error");
          return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        const defaultW = ed.mode === "stamp" ? 0.22 : ed.mode === "signature" ? 0.24 : 0.28;
        const pageAspect = (pageInfo.width || 595) / Math.max(1, pageInfo.height || 842);
        const most = Math.min(1, 0.45 * aspect / (defaultW * pageAspect));  // A tall picture gets narrower, not flatter.
        const wide = defaultW * most, defaultH = wide * pageAspect / aspect;
        const nx = Math.max(0, Math.min(1 - wide, startNx - wide * 0.5));
        const ny = Math.max(0, Math.min(1 - defaultH, startNy - defaultH * 0.5));
        const newItem = {
          id: uidShort(),
          type: ed.mode,
          page_index: pageIndex,
          nx,
          ny,
          nw: wide,
          nh: defaultH,
          image_base64: dataUrl,
          opacity: ed.mode === "stamp" ? 0.9 : 1.0,
          summaryLabel: label,
        };
        checkpoint();
        ed.drafts.push(newItem);
        ed.selectedId = newItem.id;
        updateFloatingBar();
        renderOverlayForPage(uid);
        return;
      }

      if (ed.mode === "note") {
        ev.preventDefault();
        ev.stopPropagation();
        const offered = noteFont(uid);
        openTextModal({
          title: "新增便利貼",
          text: "",
          fontSize: noteLook().font_size,
          fontId: noteFont(uid),
          bold: false,
          italic: false,
          underline: false,
          align: "left",
          color: noteLook().text_color,
          bgColor: $("ann-color").value || "#FEF08A",
          bgOpacity: noteLook().bg_opacity,
          showBg: true,
          showFontControls: false,
          noteBox: { nw: 0.24, nh: 0.11, font_id: fontForNewText(uid), scale: layer.clientHeight / pageInfo.height, page: pageInfo },
          onConfirm: ({ text, fontSize, fontId, color, bgColor, bgOpacity, size, plainFont }) => {
            if (!text.trim()) return;
            $("ann-color").value = bgColor;  // Also for the next one
            rememberNote({ fontId, fontSize, color, bgColor, bgOpacity, plainFont }, offered);
            const { nw, nh } = { nw: 0.24, nh: 0.11, ...size };
            checkpoint();
            ed.selectedId = uidShort();
            ed.drafts.push({
              id: ed.selectedId,
              type: "note",
              page_index: pageIndex,
              nx: Math.max(0, Math.min(1 - nw, startNx)),
              ny: Math.max(0, Math.min(1 - nh, startNy)),
              nw,
              nh,
              text,
              font_size: fontSize,
              font_id: fontId,
              bold: false,
              italic: false,
              underline: false,
              align: "left",
              color: bgColor,
              text_color: color,
              bg_opacity: bgOpacity,
              border_color: darker(bgColor),
              summaryLabel: "便利貼",
            });
            fitTextbox(ed.drafts.at(-1), pageInfo);
            syncSelectionStyle();
            updateFloatingBar();
            renderOverlayForPage(uid);
          },
        });
        return;
      }

      if (["highlight", "rect", "ellipse", "redact", "text_edit", "text_cover", "textbox"].includes(ed.mode)) {
        if (ed.mode === "textbox" && suppressNextTextboxDraw) return;
        const wasDeselectClick = deselectedTextboxOnDown;
        deselectedTextboxOnDown = false;
        ev.preventDefault();
        ev.stopPropagation();
        const mode = ed.mode;
        const additive = ev.ctrlKey || ev.metaKey || ev.shiftKey;
        const rubber = document.createElement("div");
        rubber.className = "overlay-live-rubberband" + (ed.mode === "redact" ? " redact" : ed.mode === "textbox" ? " textbox" : "");
        if (ed.mode === "ellipse") rubber.style.borderRadius = "50%";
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
          if (ed.mode !== mode || ed.pageElements.get(uid) !== entry) return;
          const nx = Math.min(startNx, curX);
          const ny = Math.min(startNy, curY);
          const nw = Math.abs(curX - startNx);
          const nh = Math.abs(curY - startNy);

          if (mode === "textbox") {
            const isClick = nw < 0.008 && nh < 0.008;
            if (isClick && wasDeselectClick) return;
            if (isClick) newTextbox(uid, startNx, startNy, 0.28, 0);
            else newTextbox(uid, nx, ny, Math.max(0.06, nw), Math.max(0.032, nh));
            return;
          }

          if (nw < 0.008 && nh < 0.008) {
            if (ed.mode === "text_edit" && !additive) {
              clearSelectedBlocks();
            }
            return;
          }

          if (ed.mode === "redact") {
            checkpoint();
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
            selectionRequest++;
            if (!ed.textBlocksByUid.has(uid)) {
              fetchTextBlocksForUid(uid);
              host.toast("正在讀取本頁文字，請稍後再框選。");
              return;
            }
            const dragRect = { nx, ny, nw, nh };
            const blocks = ed.textBlocksByUid.get(uid) || [];
            const turn = blocks[0]?.turn, over = turn ? shownBox(dragRect, 360 - turn) : dragRect;
            const hitBlocks = blocks.filter((b) => rectsOverlap(over, b));
            if (hitBlocks.length > 0) {
              if (!additive) ed.selectedBlocks.clear();
              hitBlocks.forEach((b) => {
                ed.selectedBlocks.set(`${uid}::${b.id}`, { uid, pageIndex, block: b });
              });
              updateSelectedBlockButtons();
              refreshAllPageOverlays();
              syncSelectionStyle();
              return;
            }
            if (!additive) clearSelectedBlocks();
            host.toast(blocks.length ? "框選範圍沒有文字。請單擊文字行，或使用「區域遮蓋」。" :
              "此頁沒有可直接編輯的文字，請先使用「辨識本頁文字」。");
          } else if (mode === "text_cover") {
            if (nw < 0.008 || nh < 0.008) return;
            setMode("text_edit");
            const estFs = ed.fmt.font_size
              ? Number(ed.fmt.font_size)
              : Math.max(8, Math.min(36, Math.round(nh * (pageInfo.height || 842) * 0.72)));
            openTextModal({
              title: "區域遮蓋（底色將覆蓋整個選取範圍）",
              text: "",
              fontSize: estFs,
              fontId: fontForNewText(uid),
              bold: ed.fmt.bold,
              italic: ed.fmt.italic,
              underline: ed.fmt.underline,
              align: ed.fmt.align,
              color: ed.fmt.color,
              bgColor: ed.fmt.bg_color,
              showBg: true,
              showFontControls: true,
              onConfirm: ({ text, fontSize, fontId, bold, italic, underline, align, color, bgColor }) => {
                checkpoint();
                ed.drafts.push({
                  id: uidShort(),
                  type: "text_edit",
                  page_index: pageIndex,
                  nx,
                  ny,
                  nw, nh,
                  text,
                  font_size: fontSize,
                  font_id: fontId,
                  bold,
                  italic,
                  underline,
                  align,
                  color,
                  bg_color: bgColor,
                  summaryLabel: `自訂改字 (${getFontLabel(fontId)})`,
                });
                updateFloatingBar();
                renderOverlayForPage(uid);
              },
            });
          } else {
            checkpoint(TYPE_LABELS[ed.mode], "第 " + (pageIndex + 1) + " 頁");
            ed.selectedId = uidShort();
            ed.drafts.push({
              id: ed.selectedId,
              type: ed.mode,
              page_index: pageIndex,
              nx,
              ny,
              nw: Math.max(0.015, nw),
              nh: Math.max(0.01, nh),
              ...drawingStyle(),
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

  // Save sends edits alongside the document, so cancelling the native dialog
  // leaves the editable objects and their individual undo steps intact.
  const asPayload = (drafts, order = track.order) => live(drafts).map(({ id, sourceBlockKey, summaryLabel, rot, locked, ...item }) => {
    const page = item.type === "textbox" && order?.[item.page_index];
    if (page) item.lines = textboxLines(item, item.turn % 180 ? { width: page.height, height: page.width } : page);
    return item;
  });

  function annotationPayload(tab = activeTab) {
    if (tab === activeTab) finishInline();
    const { drafts } = recoverySnapshot(tab);
    if (tab === activeTab) settle(drafts);
    return asPayload(drafts, tab === activeTab ? track.order : tabDrafts.get(tab)?.track?.order);
  }

  // The same with marks as they were saved last, on the pages as they are now. Changes to the text of the document are
  // in both. null when there is nothing to leave out, or no telling what: then all that is seen is what counts.
  function savedPayload() {
    finishInline();
    const { written, savedAt, step } = track;
    // The document was taken back to before marks that are in the file became part of it.
    if (track.astray || written.some((one) => one > step && one <= savedAt)) return null;
    // What has become part of the document since then is there already, or was blacked out for good. It must not come back.
    const inside = written.some((one) => one > savedAt && one <= step);
    const now = live(settle(ed.drafts)), marks = now.filter((d) => !isText(d)), before = inside ? [] : live(track.saved).filter((d) => !isText(d));
    if (marks.length === before.length && marks.every((d, i) => alike(d, before[i]))) return null;
    return asPayload([...now.filter(isText), ...before]);
  }

  // What is on each page, by its number from 0, without ending what is being typed
  function drawnByPage() {
    const found = new Map();
    for (const item of asPayload(settle(ed.drafts))) {
      if (!found.has(item.page_index)) found.set(item.page_index, []);
      found.get(item.page_index).push(item);
    }
    return found;
  }

  function clearEdits() {
    undo = [];
    redo = [];
    track.saved = [];
    historyOffset = 0;
    ed.drafts = [];
    ed.selectedId = null;
    ed.selectedBlocks.clear();
    ed.textBlocksByUid.clear();
  }

  // --- Commit Annotations / Light Text Edits ---
  // Edits of the text on the page. They look for that text where it was.
  const changesText = () => ed.drafts.some((d) => d.type === "text_edit");

  async function commitAnnotations({ settle = true } = {}) {
    if (!ed.drafts.length) return true;
    if (settle && host.settle && !await host.settle()) return false;
    const tab = activeTab;
    if (!await fitsPages() || tab !== activeTab) return false;
    host.setLoading(true, `正在寫入 ${ed.drafts.length} 項編輯…`);
    try {
      const payload = annotationPayload();
      const res = await host.apiPost("/api/tools/annotate", {
        expected_tab_id: tab,
        annotations: payload,
        preview_only: true,
      });
      if (tab !== activeTab || !res.document) return false;
      // Undoing this step of the document brings the edits back as they were.
      undo.push({ before: snapshot(), label: "寫入批註與改字", detail: `共 ${payload.length} 項`, time: new Date().toTimeString().slice(0, 8), at: res.document.step, burnt: true });
      while (undo.length > maxDraftHistory) {
        undo.shift();
        historyOffset++;
      }
      ed.drafts = [];
      ed.selectedId = null;
      ed.selectedBlocks.clear();
      host.applyDocState(res.document);
      track.written.push(res.document.step);
      updateFloatingBar();
      return true;
    } catch (err) {
      host.toast(err.message, "error");
      return false;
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
    if (!host.allows("modify")) return host.askUnlock(searchAndMarkRedactions);
    const tab = activeTab;
    const q = ($("redact-search-input").value || "").trim();
    if (!q) {
      host.toast("請輸入要搜尋並塗黑的敏感關鍵字。", "error");
      return;
    }
    host.setLoading(true, `正在全文件搜尋「${q}」…`);
    try {
      const res = await host.apiPost("/api/tools/redact_search", { query: q, case_sensitive: false });
      if (tab !== activeTab) return;
      const matches = res.matches || [];
      if (!matches.length) {
        host.toast(`文件中找不到「${q}」。`, "error");
        return;
      }
      const color = $("redact-color").value || "#000000";
      const label = $("redact-label").value.trim();
      checkpoint();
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
    const ok = await window.foldpdfConfirm(
      "確定永久塗黑 " + ed.redactions.length + " 處？這些區域的底層文字將會移除。",
      { title: "確認永久塗黑", okText: "確定塗黑", danger: true },
    );
    if (!ok) return;
    if (ed.drafts.length && !await commitAnnotations()) return;
    const tab = activeTab;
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
        expected_tab_id: tab,
        redactions: payload,
        dpi: 220,
        preview_only: true,
      });
      if (tab !== activeTab || !res.document) return;
      undo = [];
      redo = [];
      historyOffset = 0;
      ed.redactions = [];
      ed.selectedId = null;
      ed.selectedBlocks.clear();
      ed.textBlocksByUid.clear();
      ed.mode = null;
      if (res.document) {
        host.applyDocState(res.document, { switchToReader: true });
        track.written.push(res.document.step);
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
  // What was filled in and not applied yet stays with its document while another one is on the screen.
  const formTyped = new Map();
  let formTab = null;

  function keepFormTyped() {
    if (!formTab) return;
    const typed = {};
    document.querySelectorAll("#forms-fields-list [data-form-name]").forEach((el) => {
      const now = el.type === "checkbox" ? el.checked : el.value;
      if (now !== el.valueInDocument) typed[el.dataset.formName] = now;
    });
    formTyped.delete(formTab);
    if (Object.keys(typed).length) formTyped.set(formTab, typed);
  }

  const formsShown = () => $("drawer-forms")?.classList.contains("active") && !$("right-drawer-view").classList.contains("hidden");

  async function loadFormFields(keep) {
    const listEl = $("forms-fields-list");
    const applyCard = $("forms-apply-card");
    if (!listEl) return;
    const tab = activeTab;
    if (formTab !== tab || keep === true) keepFormTyped();
    else formTyped.delete(tab);
    formTab = null;
    ed.formFields = [];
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
      if (tab !== activeTab) return;  // Another document has come up meanwhile, with its own fields.
      ed.formFields = res.fields || [];
      renderFormFieldsDrawer();
      formTab = tab;
    } catch (err) {
      if (tab !== activeTab) return;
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
          可用文字框填寫，或從左側工具列選擇「簽名」。
          <button type="button" class="btn btn-secondary btn-block" id="btn-forms-fallback-ann" style="margin-top:10px;">使用文字框填寫</button>
        </div>
      `;
      if (applyCard) applyCard.classList.add("hidden");
      const fb = $("btn-forms-fallback-ann");
      if (fb) fb.addEventListener("click", () => {
        host.openRightDrawer(null);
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
        const box = ctrl.type === "checkbox", typed = formTyped.get(activeTab)?.[f.name];
        ctrl.valueInDocument = box ? ctrl.checked : ctrl.value;
        if (typed !== undefined) ctrl[box ? "checked" : "value"] = typed;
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
      document.querySelectorAll("#forms-fields-list [data-form-name]").forEach((el) => {
        el.valueInDocument = el.type === "checkbox" ? el.checked : el.value;
      });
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
  function showOcrResult(result = null) {
    ed.ocrResult = result;
    $("ocr-result-box").classList.toggle("hidden", !result);
    $("ocr-result-summary").textContent = result?.summary || "";
    $("ocr-text-output").value = result?.text || "";
  }

  async function runOfflineOcr() {
    if (!hasDoc()) {
      host.toast("請先開啟一份掃描 PDF 文件。", "error");
      return;
    }
    host.setLoading(true, "正在本機離線執行 OCR 文字辨識（首次載入模型需數秒，請稍候）…");
    const progressId = crypto.randomUUID(), stopProgress = host.followProgress(progressId);
    try {
      const res = await host.apiPost("/api/tools/ocr", {
        ranges: ($("ocr-ranges").value || "").trim(),
        dpi: Number($("ocr-dpi").value || 180),
        skip_existing_text: Boolean($("ocr-skip-existing").checked),
        preview_only: true,
        progress_id: progressId,
      });
      stopProgress();
      const s = res.summary || {};
      if (res.document) host.openOcrPreview(res.document);
      const skipped = s.skipped_pages?.length ? `（略過已有文字 ${s.skipped_pages.length} 頁）` : "";
      showOcrResult({
        summary: `離線 OCR 完成，辨識 ${s.ocr_pages || 0} 頁，共偵測 ${s.total_lines || 0} 行文字${skipped}。已嵌入透明可搜尋／可複製文字層。`,
        text: s.full_text || "（未辨識到文字）",
      });
      host.showPreviewBanner(
        `已在新分頁開啟 OCR 結果（共 ${s.total_lines || 0} 行）。請另存新檔，原分頁已保留。`,
        "save",
        `OCR 完成（${s.total_lines || 0} 行）`
      );
    } catch (err) {
      host.toast(err.message, err.code === "CANCELLED" ? "info" : "error");
    } finally {
      stopProgress();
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

    $("btn-open-sig-modal").addEventListener("click", () => { $("chk-sig-save-local").checked = false; });
    $("btn-sig-cancel").addEventListener("click", () => $("signature-modal").classList.add("hidden"));
    $("signature-modal").addEventListener("click", (ev) => {
      if (ev.target.id === "signature-modal") $("signature-modal").classList.add("hidden");
    });

    $("btn-sig-use").addEventListener("click", () => {
      if (!ed.sigHasInk) {
        host.toast("請先在簽名板中手寫簽名。", "error");
        return;
      }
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
        renderSavedSignatures({ action: "add", dataUrl, aspect });
        $("chk-sig-save-local").checked = false;
      }
      $("signature-modal").classList.add("hidden");
      armImagePlacement("signature", dataUrl, aspect, "手寫簽名");
    });
  }

  // --- Bind Word Toolbar, Drawer & Modal Controls ---
  function bindControls() {
    initFontPreview();
    initMoreFormats();
    bindGroupBar();
    $("btn-format-painter").addEventListener("click", togglePainter);
    document.addEventListener("keydown", ev => {
      if (painter && ev.key === "Escape") {
        ev.stopImmediatePropagation();
        ev.preventDefault();
        setPainter(null);
      }
    }, true);
    document.addEventListener("pointerdown", ev => {
      if (inlineEdit && ev.target.closest("#btn-line-ocr, #line-ocr-result")) {
        // The suggestion belongs to the active input. Do not commit on a pointer click.
        ev.preventDefault();
        return;
      }
      if ((inlineEdit && !inlineEdit.frame.contains(ev.target)) || (inlinePara && !inlinePara.frame.contains(ev.target))) finishInline();
      if (inlineBoxEdit && !inlineBoxEdit.boxEl.contains(ev.target) && !ev.target.closest("#word-format-bar, #font-preview-menu")) {
        const clickedOtherDraft = Boolean(ev.target.closest(".overlay-draft-item"));
        finishInlineTextBox(false);
        if (!clickedOtherDraft) {
          ed.selectedId = null;
          document.querySelectorAll(".overlay-draft-item.selected").forEach(node => node.classList.remove("selected"));
          updateFloatingBar();
          if (ev.target.closest(".page-overlay-layer")) {
            suppressNextTextboxDraw = true;
            setTimeout(() => { suppressNextTextboxDraw = false; }, 0);
          }
        }
      } else if (ed.chosen.size && !ev.shiftKey && ev.button === 0 && ev.target.closest("#reader-scroll") && !objectAt(ev.target)) {
        selectObject(null);
      } else if (!inlineBoxEdit && !ed.mode && selectedObject() && !ev.shiftKey && selectedObject().type !== "textbox" &&
          ev.target.closest("#reader-scroll") && !ev.target.closest(".overlay-draft-item, .shape-frame, .shape-hit")) {
        ed.selectedId = null;
        document.querySelectorAll(".overlay-draft-item.selected").forEach(node => node.classList.remove("selected"));
        document.querySelectorAll(".shape-frame").forEach(node => node.remove());
        document.querySelectorAll(".lock-mark.selected").forEach(node => node.classList.remove("selected"));
        updateFloatingBar();
      } else if (!inlineBoxEdit && ed.selectedId && !ev.shiftKey && !ev.target.closest(".overlay-draft-item, #word-format-bar, #font-preview-menu")) {
        const sel = ed.drafts.find(d => d.id === ed.selectedId);
        if (sel?.type === "textbox" && ev.target.closest(".reader-page-card, .page-overlay-layer, #reader-scroll")) {
          ed.selectedId = null;
          document.querySelectorAll(".overlay-draft-item.selected").forEach(node => node.classList.remove("selected"));
          updateFloatingBar();
          deselectedTextboxOnDown = true;
          setTimeout(() => { deselectedTextboxOnDown = false; }, 0);
        }
      }
    }, true);
    $("btn-line-ocr").addEventListener("click", retryLineOcr);
    $("line-ocr-dismiss").addEventListener("click", clearLineSuggestion);
    $("line-ocr-apply").addEventListener("click", () => {
      if (!inlineEdit || $("line-ocr-result").hidden) return;
      const { input } = inlineEdit;
      input.value = $("line-ocr-text").textContent;
      inlineEdit.fit();
      clearLineSuggestion();
      input.focus({ preventScroll: true });
      input.select();
    });
    const format = (key, value, continuing = false) => {
      ed.fmt[key] = value;
      if (key === "font_id" && (ed.mode === "textbox" || ed.drafts.some((d) => d.id === ed.selectedId && d.type === "textbox"))) {
        pickedFonts.set(activeTab, value);
      }
      syncFontFormatUI();
      applyFormatToSelectedBlocks(key, continuing);
    };
    $("fmt-font-select").addEventListener("change", ev => format("font_id", ev.target.value));
    $("fmt-font-size").addEventListener("change", ev => format("font_size", ev.target.value));
    $("fmt-line-spacing").addEventListener("change", (ev) => format("line_spacing", Number(ev.target.value)));
    for (const key of ["bold", "italic", "underline"]) {
      $("btn-fmt-" + key).addEventListener("click", () => format(key, !ed.fmt[key]));
    }
    document.querySelectorAll("[data-fmt-align]").forEach(btn => {
      btn.addEventListener("click", () => format("align", btn.dataset.fmtAlign));
    });
    for (const [id, key] of [["fmt-fg-color", "color"], ["fmt-bg-color", "bg_color"]]) {
      const picker = $(id);
      picker.addEventListener("input", () => {
        format(key, picker.value, colorGesture === key);
        colorGesture = key;
      });
      for (const event of ["change", "blur", "pointerdown"]) {
        picker.addEventListener(event, () => { colorGesture = null; });
      }
    }
    $("btn-te-select-page").addEventListener("click", selectAllCurrentPageBlocks);
    $("btn-te-clear-sel").addEventListener("click", clearSelectedBlocks);
    $("btn-te-ocr").addEventListener("click", async () => {
      const uid = host.getCurrentUid();
      if (ed.mode !== "text_edit" || ed.textBlocksByUid.get(uid)?.length !== 0) return;
      host.setLoading(true, "正在離線辨識本頁文字…");
      try {
        const blocks = await fetchTextBlocksForUid(uid, true);
        if (blocks && ed.mode === "text_edit" && host.getCurrentUid() === uid) {
          host.toast(blocks.length ? "已辨識 " + blocks.length + " 行。單擊即可修改，請先核對辨識結果。" :
            "未辨識出文字。需要手動替換時，請使用「區域遮蓋」。");
        }
      } finally { host.setLoading(false); }
    });
    $("toggle-bounds").addEventListener("click", ev => {
      const show = $("reader-pages-stack").classList.toggle("show-bounds");
      ev.currentTarget.setAttribute("aria-pressed", String(show));
      ev.currentTarget.classList.toggle("active", show);
    });
    $("btn-refresh-sys-fonts").addEventListener("click", () => loadFontCatalog(true));
    $("quick-sign").addEventListener("click", () => $("btn-open-sig-modal").click());
    $("brush-opacity").addEventListener("input", ev => {
      $("opacity-value").value = ev.target.value + "%";
    });

    // Ctrl+A selects all detected paragraphs on current page when in text_edit mode
    document.addEventListener("keydown", (ev) => {
      if (document.querySelector("dialog[open]") || ed.mode !== "text_edit" || !$("stage-reader").classList.contains("active")) return;
      if (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA" || ev.target.tagName === "SELECT") return;
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "a") {
        ev.preventDefault();
        selectAllCurrentPageBlocks();
      }
    });

    document.querySelectorAll("[data-canvas-tool]").forEach(btn => {
      btn.addEventListener("click", () => {
        const next = ed.mode === btn.dataset.canvasTool ? null : btn.dataset.canvasTool;
        if (!ed.mode && ["highlight", "underline", "text_edit"].includes(next) && host.markSelection?.(next)) return;
        setMode(next);
      });
    });

    const triggerImgPick = (kind) => {
      if (!hasDoc()) {
        host.toast("請先開啟一份 PDF 文件。", "error");
        return;
      }
      const inp = $("input-overlay-image");
      inp.dataset.kind = kind;
      inp.value = "";
      inp.click();
    };
    $("btn-ann-insert-img").addEventListener("click", () => triggerImgPick("image"));
    $("btn-upload-stamp-img").addEventListener("click", () => triggerImgPick("stamp"));
    $("input-overlay-image").addEventListener("change", (ev) => {
      const f = ev.target.files[0];
      if (!f) return;
      const kind = ev.target.dataset.kind || "image";
      const tab = activeTab;
      const reader = new FileReader();
      reader.onload = () => {
        const dataUrl = String(reader.result || "");
        const probe = new Image();
        probe.onload = () => {
          if (activeTab !== tab) return;
          const aspect = probe.naturalWidth / Math.max(1, probe.naturalHeight);
          armImagePlacement(kind, dataUrl, aspect, f.name);
        };
        probe.src = dataUrl;
      };
      reader.readAsDataURL(f);
    });

    $("stamp-date-mode").addEventListener("change", () => {
      const field = $("stamp-date");
      field.hidden = $("stamp-date-mode").value !== "custom";
      $("stamp-date-format").disabled = $("stamp-date-mode").value === "none";
      if (!field.hidden && !field.value) field.value = localStampDate();
      updateStampHint();
    });
    $("stamp-date").addEventListener("input", updateStampHint);
    $("stamp-date-format").addEventListener("change", updateStampHint);
    const list = $("stamp-presets");
    let presets = [];
    async function updatePresets(action = {}) {
      $("stamp-save").disabled = $("stamp-delete").disabled = $("stamp-use").disabled = true;
      try {
        const result = await host.apiPost("/api/workspace/stamps", action);
        presets = result.stamps;
        list.replaceChildren();
        for (const s of presets) {
          const date = s.mode === "none" ? "無日期" : s.mode === "today" ?
            "今天 " + formatStampDate(localStampDate(), s.format) : formatStampDate(s.date, s.format);
          list.add(new Option(s.text + " · " + (s.shape === "rect" ? "方章" : "圓章") + " · " + date + " · " + s.color, s.id));
        }
        if (!presets.length) list.add(new Option("尚無常用章", ""));
        if (action.action === "add") host.toast("已儲存常用章。", "success");
      } catch (err) {
        host.toast(err.message, "error");
      } finally {
        $("stamp-save").disabled = false;
        list.disabled = $("stamp-delete").disabled = $("stamp-use").disabled = !presets.length;
      }
    }
    updatePresets();
    $("stamp-save").onclick = () => {
      if (stampDate() === null) return;
      updatePresets({ action: "add", ...stampForm() });
    };
    $("stamp-use").onclick = () => {
      const stamp = presets.find(s => s.id === list.value);
      if (!stamp) return;
      loadStampForm(stamp);
      prepareStamp(stamp.text, stamp.color, stamp.shape);
    };
    $("stamp-delete").onclick = async () => {
      if (await window.foldpdfConfirm("從本機刪除這個常用章？", { title: "刪除常用章", okText: "確定刪除", danger: true })) {
        updatePresets({ action: "delete", id: list.value });
      }
    };
    function prepareStamp(text, color, shape) {
      if (stampDate() === null) return;
      armImagePlacement("stamp", null, 1, text + "章", { text, color, shape });
    }
    document.querySelectorAll("[data-quick-stamp]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [text, color, shape] = btn.dataset.quickStamp.split("|");
        loadStampForm({ ...stampForm(), text, color, shape });
        prepareStamp(text, color, shape);
      });
    });
    $("btn-place-custom-stamp").addEventListener("click", () => {
      const txt = $("stamp-custom-text").value.trim() || "已核准";
      const col = $("stamp-color").value || "#C81E1E";
      const shape = $("stamp-shape").value || "rect";
      prepareStamp(txt, col, shape);
    });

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

    $("btn-reload-forms").addEventListener("click", loadFormFields);
    $("btn-apply-forms").addEventListener("click", applyFormFields);

    $("btn-start-redact-draw").addEventListener("click", () => setMode("redact"));
    $("btn-redact-search").addEventListener("click", searchAndMarkRedactions);
    $("redact-search-input").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") searchAndMarkRedactions();
    });
    $("btn-apply-redactions").addEventListener("click", commitRedactions);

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

    $("btn-canvas-commit").addEventListener("click", commitRedactions);
    bindObjectStyle();
    bindCapture();
    $("btn-canvas-exit").addEventListener("click", () => setMode(ed.mode === "text_cover" ? "text_edit" : null));

    $("btn-te-modal-cancel").addEventListener("click", closeTextModal);
    for (const id of ["te-modal-fg", "te-modal-bg", "te-modal-opacity", "te-modal-size", "te-modal-text", "te-modal-font"]) $(id).addEventListener("input", previewNote);
    $("text-edit-modal").addEventListener("click", (ev) => {
      if (ev.target.id === "text-edit-modal") closeTextModal();
    });
    $("btn-te-modal-reset").addEventListener("click", resetNoteLook);
    $("btn-te-modal-ok").addEventListener("click", () => {
      const cb = ed.textModalCallback;
      const payload = {
        text: $("te-modal-text").value,
        fontSize: Number($("te-modal-size").value || 12),
        fontId: ($("te-modal-font") && $("te-modal-font").value) || ed.fmt.font_id,
        bold: Boolean($("te-modal-bold") && $("te-modal-bold").checked),
        italic: Boolean($("te-modal-italic") && $("te-modal-italic").checked),
        underline: Boolean($("te-modal-underline") && $("te-modal-underline").checked),
        align: ($("te-modal-align") && $("te-modal-align").value) || "left",
        color: $("te-modal-fg").value || "#202124",
        bgColor: $("te-modal-bg").value || "#FFFFFF",
        bgOpacity: Number($("te-modal-opacity").value) / 100,
        size: draggedNoteSize(),
        plainFont: fieldNote?.plainFont,
      };
      closeTextModal();
      if (cb) cb(payload);
    });

    initSignaturePad();
    renderSavedSignatures();
  }

  function onDocumentChanged() {
    finishInline();
    ed.pageObserver?.disconnect();
    ed.pageElements.clear();
    // Resizing the drawer or zooming rebuilds DOM nodes without changing
    // the PDF. Preserve in-flight requests and selection across that redraw.
    const revision = activeTab + ":" + getDocPages().map(p => p.uid + "/" + p.rotation).join(",");
    if (pageRevision !== revision) {
      if (painter) setPainter(null);
      // The lines of a page that was neither changed nor turned are still the same, also those that were recognized.
      const before = new Set(pageRevision.startsWith(activeTab + ":") ? pageRevision.slice(activeTab.length + 1).split(",") : []);
      const kept = new Set(getDocPages().filter((p) => before.has(p.uid + "/" + p.rotation)).map((p) => p.uid));
      pageRevision = revision;
      selectionRequest++;
      for (const uid of ed.textBlocksByUid.keys()) if (!kept.has(uid)) ed.textBlocksByUid.delete(uid);
      ed.loadingTextUids.clear();
      ed.selectedBlocks.clear();
      ed.activeFormHighlight = null;
      // The pages have been turned or moved, and the fields with them. What is typed in stays.
      if (formTab === activeTab && formsShown()) loadFormFields(true);
    }
    updateFloatingBar();
  }

  function onDrawerOpened(drawerName) {
    if (drawerName === "history") {
      renderHistory();
    } else if (drawerName === "forms") {
      loadFormFields();
    } else if (drawerName === "redact" && hasDoc()) {
      setMode("redact");
    } else if (drawerName === "annotate") {
      renderSavedSignatures();
    }
  }

  function closeEditorModals() {
    if (ed.mode === "text_cover") setMode("text_edit");
    closeTextModal();
    const sig = $("signature-modal");
    if (sig) sig.classList.add("hidden");
  }

  // A copy for another window. Every undo step names the same pictures again, so each picture is kept once.
  function packWork(value) {
    const pool = [], known = new Map();
    const data = JSON.stringify(value, (_key, part) => {
      if (typeof part !== "string" || part.length < 500) return part;
      if (!known.has(part)) known.set(part, pool.push(part) - 1);
      return { pooled: known.get(part) };
    });
    return { data, pool };
  }

  const unpackWork = ({ data, pool }) => JSON.parse(data, (_key, part) => (part && part.pooled !== undefined ? pool[part.pooled] : part));

  // The edits of a tab that are not in the document yet, with the steps to undo them
  function exportTabDraft(tab = activeTab) {
    if (!tab) return null;
    if (tab === activeTab) finishInline();
    if (tab === activeTab) settle(ed.drafts);
    const steps = tab === activeTab ? { undo, redo, historyOffset, track } : tabDrafts.get(tab);
    const work = { ...recoverySnapshot(tab), undo: steps?.undo || [], redo: steps?.redo || [], historyOffset: steps?.historyOffset || 0, track: steps?.track };
    return hasWork(work) ? unpackWork(packWork(work)) : null;
  }

  const hasWork = (work) => ["drafts", "redactions", "undo", "redo"].some((key) => work?.[key]?.length) || Boolean(work?.track?.saved?.length);

  function importTabDraft(tab, snap) {
    if (!tab) return;
    const { drafts = [], redactions = [], ...steps } = hasWork(snap) ? unpackWork(packWork(snap)) : {};
    if (tab === activeTab) {
      ed.drafts = drafts;
      ed.redactions = redactions;
      if (steps.undo) ({ undo, redo, historyOffset } = steps);
      track = { ...newTrack(), ...steps.track };
      follow(host?.getDoc?.());
      ed.selectedId = null;
      ed.selectedBlocks.clear();
      ed.pageElements.forEach((_entry, uid) => renderOverlayForPage(uid));
      updateFloatingBar();
      host?.draftsChanged?.();
      return;
    }
    const existing = tabDrafts.get(tab) || {};
    if (hasWork(snap)) {
      tabDrafts.set(tab, { ...existing, drafts, redactions, ...steps });
    } else {
      tabDrafts.delete(tab);
    }
  }

  window.FoldPDFEditor = {
    init(ctx) {
      host = ctx;
      bindControls();
      loadFontCatalog(false);
    },
    getCssFontFamily, editedLines, lineEdges, replaceLines, setHistoryLimit,
    objectAction, objectMenu,
    clipboardEvent,
    pasteAt, dropPictures, markText, markAt, editWords, framedLines, removeObject: removeDraftById,
    activateTab, follow, unsaved, editComesFirst, nextStep, staysOnPages, drawnOn, drawnByPage, pictureId, pictureIdsOf, savePoint, markSaved, recoverySnapshot, exportTabDraft, importTabDraft, packWork, unpackWork, finishInline, annotationPayload, savedPayload, asPayload, changesText, clearEdits, pending, takeStep, tooLong, fitsPages, historyState, commitAnnotations,
    attachToPageElement,
    onDocumentChanged, updateTextHint,
    onDrawerOpened,
    setMode,
    mirrorMode,
    placement,
    setPaneTools,
    closeToolMenus,
    getMode() {
      return ed.mode || "";
    },
    closeEditorModals,
    loadFontCatalog,
    isActive() {
      return Boolean(ed.mode);
    },
  };
})();
