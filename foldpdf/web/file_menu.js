/* Desktop File menu and snapshot-based print preview. */
window.createFileMenu = function ({ state, BOOT, Editor, apiGet, apiPost, toast, showSaved, workspace, prefs, applyDocState, inTurn,
  openNativeOrBrowserFile, openRecent, openRightDrawer, openAdvancedDialog, requestCloseDocTab,
  reopenTab, canReopen, rightPaneCommands, saveCurrentDocument, printCurrentDocument, formatBytes, hidePreviewBanner, triggerDownload, warnRedactions, settleScan = async () => true, showContextMenu = () => {} }) {
  const $ = id => document.getElementById(id);
  const trigger = $("file-button"), menu = $("file-menu"), sub = $("file-sub");
  const hasDoc = () => state.doc.has_document;
  const canReveal = () => BOOT.canReveal && !!state.doc.origin_path;
  const reveal = () => apiPost("/api/doc/reveal", { expected_tab_id: state.activeTabId });

  async function newDocument(paper = null) {
    const button = $("btn-new-tab");
    if (button.disabled) return;
    button.disabled = true;
    try {
      await inTurn(async () => {
        const result = await apiPost("/api/doc/new", paper || {});
        state.currentUid = null;
        state.selectedUids.clear();
        state.docFromMerge = false;
        hidePreviewBanner();
        applyDocState(result.document, { switchToReader: true, showTools: !hasDoc() });
      });
    } finally {
      button.disabled = false;
    }
  }

  // The plus button makes an A4 sheet at once. Its menu has the other sizes.
  const SIZES = [["a4", "A4", 210, 297], ["a3", "A3", 297, 420], ["a5", "A5", 148, 210], ["b5", "B5", 176, 250], ["letter", "Letter", 215.9, 279.4]];
  const mm = (value) => String(Math.round(value * 10) / 10);

  function paperMenu(ev) {
    ev.preventDefault();
    const ways = ([size, name, wide, high]) => ({ ico: "▯", label: `${name}（${mm(wide)} × ${mm(high)} mm）`, items: [
      { ico: "▯", label: "直式", action: () => newDocument({ size, orientation: "portrait" }) },
      { ico: "▭", label: "橫式", action: () => newDocument({ size, orientation: "landscape" }) },
    ] });
    const box = $("btn-new-tab").getBoundingClientRect();
    showContextMenu({ target: ev.target, clientX: box.left, clientY: box.bottom + 2 }, "新增空白 PDF", [
      ...SIZES.map(ways), { sep: true }, { ico: "✎", label: "自訂尺寸…", action: askPaper }]);
  }

  function askPaper() {
    const box = $("paper-dialog"), wide = $("paper-width"), high = $("paper-height");
    let last = {};
    try { last = JSON.parse(localStorage.getItem("foldpdf.paper")) || {}; } catch {}
    wide.value = last.width || 210;
    high.value = last.height || 297;
    box.returnValue = "";
    box.showModal();
    wide.select();
  }
  $("paper-swap").onclick = () => { [$("paper-width").value, $("paper-height").value] = [$("paper-height").value, $("paper-width").value]; };
  $("paper-cancel").onclick = () => $("paper-dialog").close();
  $("paper-form").onsubmit = (ev) => {
    ev.preventDefault();
    const size = { width: Number($("paper-width").value), height: Number($("paper-height").value) };
    try { localStorage.setItem("foldpdf.paper", JSON.stringify(size)); } catch {}
    $("paper-dialog").close();
    newDocument({ width_mm: size.width, height_mm: size.height });
  };

  function fillMetadataForm(data) {
    const m = data?.metadata || {};
    if ($("meta-title")) $("meta-title").value = m.title || "";
    if ($("meta-author")) $("meta-author").value = m.author || "";
    if ($("meta-subject")) $("meta-subject").value = m.subject || "";
    if ($("meta-keywords")) $("meta-keywords").value = m.keywords || "";
    if ($("meta-creator")) $("meta-creator").value = m.creator || "";
    if ($("meta-producer")) $("meta-producer").value = m.producer || "";
    const badge = $("meta-xmp-badge");
    if (badge) {
      const hasXmp = Boolean(data?.has_xmp);
      const extraCount = Array.isArray(data?.extra_keys) ? data.extra_keys.length : 0;
      const hasAnyInfo = Boolean(m.title || m.author || m.subject || m.keywords || m.creator || m.producer || extraCount);
      if (hasXmp) {
        badge.textContent = "含隱藏 XMP 中繼資料";
        badge.className = "doc-meta-badge is-warn";
      } else if (hasAnyInfo) {
        badge.textContent = "含文件屬性欄位";
        badge.className = "doc-meta-badge";
      } else {
        badge.textContent = "已清空個資與中繼資料";
        badge.className = "doc-meta-badge is-clean";
      }
    }
  }

  let metaBound = false;
  function bindMetadataButtons() {
    if (metaBound) return;
    metaBound = true;
    const submitMeta = async (stripAll) => {
      const saveBtn = $("btn-meta-save");
      const stripBtn = $("btn-meta-strip");
      if (saveBtn) saveBtn.disabled = true;
      if (stripBtn) stripBtn.disabled = true;
      try {
        const res = await apiPost("/api/doc/metadata", {
          strip_all: stripAll,
          title: $("meta-title")?.value || "",
          author: $("meta-author")?.value || "",
          subject: $("meta-subject")?.value || "",
          keywords: $("meta-keywords")?.value || "",
          creator: $("meta-creator")?.value || "",
          producer: $("meta-producer")?.value || "",
        });
        if (res.document) applyDocState(res.document, { switchToReader: false, showTools: false });
        fillMetadataForm(res);
        toast(stripAll ? "已一鍵清除全部 PDF 個資與隱藏中繼資料（記得存檔）。" : "已套用 PDF 文件屬性變更（記得存檔）。", "success");
      } catch (err) {
        toast(err.message || "無法更新文件屬性。", "error");
      } finally {
        if (saveBtn) saveBtn.disabled = false;
        if (stripBtn) stripBtn.disabled = false;
      }
    };
    $("btn-meta-save")?.addEventListener("click", () => submitMeta(false));
    $("btn-meta-strip")?.addEventListener("click", () => submitMeta(true));
  }

  function properties() {
    bindMetadataButtons();
    const doc = state.doc;
    const page = doc.pages.find(p => p.uid === state.currentUid) || doc.pages[0];
    const mm = pt => Math.round(pt * 25.4 / 72);
    const fields = [
      ["檔案名稱", doc.doc_name], ["檔案位置", doc.origin_path || "尚無本機路徑"],
      ["頁數", doc.page_count], ["目前頁面", "第 " + page.page_number + " 頁"],
      ["頁面尺寸", mm(page.width) + " × " + mm(page.height) + " mm"],
      ["來源大小", "約 " + formatBytes(doc.size_bytes)],
      ["編輯狀態", doc.dirty || Editor.unsaved() ? "尚未儲存" : doc.untitled ? "空白文件" : "已儲存"],
    ];
    const list = $("info-fields");
    list.replaceChildren();
    for (const [label, value] of fields) {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = label;
      dd.textContent = value;
      list.append(dt, dd);
    }
    if ($("meta-xmp-badge")) {
      $("meta-xmp-badge").textContent = "讀取中…";
      $("meta-xmp-badge").className = "doc-meta-badge";
    }
    $("doc-info").showModal();
    if (typeof apiGet === "function") {
      apiGet("/api/doc/metadata").then(fillMetadataForm).catch(() => {
        if ($("meta-xmp-badge")) $("meta-xmp-badge").textContent = "無法讀取屬性";
      });
    }
  }

  // Labels, accelerators, callbacks and enabled conditions share a single source.
  const entries = [
    ["new", "新增空白 PDF", "Ctrl+N", () => newDocument()],
    ["new-size", "新增其他尺寸…", "", askPaper],
    ...(BOOT.moreWindows ? [["window", "開新視窗", "Ctrl+Shift+N", () => apiPost("/api/window/new")]] : []),
    ["open", "開啟檔案…", "Ctrl+O", openNativeOrBrowserFile],
    ["recent", "最近開啟", "›"],
    null,
    ["save", "儲存", "Ctrl+S", () => saveCurrentDocument(), hasDoc],
    ["save-as", "另存新檔…", "Ctrl+Shift+S", () => saveCurrentDocument(true), hasDoc],
    ["save-all", "儲存所有文件", "Ctrl+Alt+S", () => workspace.saveAll(), hasDoc],
    ["export", "匯出為", "›", null, hasDoc],
    null,
    ["print", "列印…", "Ctrl+P", printCurrentDocument, hasDoc],
    ["info", "文件資訊", "Ctrl+D", properties, hasDoc],
    ["reveal", "開啟檔案所在位置", "", reveal, canReveal],
    null,
    ["compare", "比對兩份 PDF…", "", () => openRightDrawer("compare")],
    ["batch", "多檔批次處理中心…", "", () => openRightDrawer("batch")],
    ["advanced", "進階…", "", () => openAdvancedDialog?.()],
    null,
    ["reopen", "重新開啟已關閉分頁", "Ctrl+Shift+T", reopenTab, canReopen],
    ["close", "關閉目前文件", "Ctrl+W", () => requestCloseDocTab(state.activeTabId), hasDoc],
    ["close-all", "關閉所有文件", "Ctrl+Shift+W", () => workspace.requestExit(true), hasDoc],
    ["exit", "關閉視窗", "Alt+F4", () => workspace.requestExit(), () => BOOT.nativeExit],
  ];
  const wordEntry = ["word", "Word 文件（.docx）", "", async () => { if (await settleScan()) openWord(); }, hasDoc];
  const documentCommands = new Set(["save", "save-as", "print", "info", "reveal", "word", "close"]);
  // In split view a focused right pane receives document commands. Everything else stays with this window.
  function resolve(entry) {
    const right = rightPaneCommands?.();
    if (!right) return entry;
    const [id, title, shortcut] = entry;
    if (id === "export") return [id, title, shortcut, null, () => right.can("word")];
    if (!documentCommands.has(id)) return entry;
    return [id, title, shortcut, () => right.run(id), () => right.can(id)];
  }
  const commandById = id => id === "word" ? wordEntry : entries.find(row => row?.[0] === id);
  let parentItem = null;
  function hideSub() {
    sub.hidden = true;
    parentItem?.setAttribute("aria-expanded", "false");
    parentItem = null;
  }
  function dismiss(restore = false) {
    hideSub();
    menu.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    if (restore) trigger.focus();
  }
  function run(command) {
    const entry = resolve(command);
    dismiss(true);
    Editor.finishInline();
    if (entry[4] && !entry[4]()) return;
    Promise.resolve(entry[3]()).catch(err => toast(err.message, "error"));
  }
  function item(entry) {
    const [id, title, shortcut, handler, enabled] = resolve(entry);
    const button = document.createElement("button");
    button.id = "file-" + id;
    button.setAttribute("role", "menuitem");
    button.disabled = enabled ? !enabled() : false;
    const label = document.createElement("span"), key = document.createElement("kbd");
    label.textContent = title;
    key.textContent = shortcut;
    button.append(label, key);
    if (!handler) {
      button.setAttribute("aria-haspopup", "menu");
      button.setAttribute("aria-expanded", "false");
      button.onclick = () => parentItem === button ? hideSub() : expand(button, id);
    } else button.onclick = () => run(entry);
    return button;
  }
  async function expand(button, id) {
    hideSub();
    parentItem = button;
    button.setAttribute("aria-expanded", "true");
    sub.setAttribute("aria-label", button.firstChild.textContent);
    sub.replaceChildren();
    if (id === "recent") {
      try {
        const { recent } = await apiPost("/api/workspace/recent");
        if (parentItem !== button) return;
        for (const row of recent) {
          const name = row.path.split(/[\\/]/).pop();
          const link = item([row.id, name, row.pinned ? "已釘選" : "", () => openRecent(row.path)]);
          link.title = row.path;
          sub.append(link);
        }
        if (!recent.length) sub.append(item(["empty", "尚無開啟紀錄", "", () => {}, () => false]));
      } catch (err) { dismiss(); toast(err.message, "error"); return; }
    } else {
      sub.append(item(wordEntry));
      const right = rightPaneCommands?.();
      for (const [drawer, label] of [["to-images", "圖片（PNG／JPG）"], ["ocr", "可搜尋 PDF（OCR）"],
        ["compress", "壓縮 PDF"], ["split", "擷取指定頁面為 PDF"]]) {
        sub.append(item([drawer, label, "", () => openRightDrawer(drawer), () => right ? right.can("word") : hasDoc()]));
      }
    }
    const pos = button.getBoundingClientRect();
    sub.hidden = false;
    sub.style.left = Math.min(menu.getBoundingClientRect().right + 3, innerWidth - sub.offsetWidth - 6) + "px";
    sub.style.top = Math.max(6, Math.min(pos.top - 5, innerHeight - sub.offsetHeight - 6)) + "px";
    sub.querySelector("button:enabled")?.focus();
  }
  function toggle() {
    if (!menu.hidden) return dismiss(true);
    Editor.finishInline();
    menu.replaceChildren();
    for (const entry of entries) {
      const button = entry ? item(entry) : document.createElement("hr");
      menu.append(button);
    }
    const rect = trigger.getBoundingClientRect();
    menu.style.left = rect.left + "px";
    menu.style.top = rect.bottom + "px";
    menu.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    menu.querySelector("button").focus();
  }
  trigger.onclick = toggle;
  const newEntry = entries.find(row => row?.[0] === "new");
  $("btn-new-tab").onclick = () => run(newEntry);
  $("btn-new-tab").oncontextmenu = paperMenu;
  trigger.onkeydown = ev => {
    if (ev.key === "ArrowDown") { ev.preventDefault(); toggle(); }
  };
  document.addEventListener("pointerdown", ev => {
    if (!menu.hidden && !ev.target.closest("#file-button, .file-popup")) dismiss();
  });
  window.addEventListener("resize", () => dismiss());
  // Keep the clicked submenu open when the pointer crosses another row diagonally.
  menu.onscroll = hideSub;
  function handleKey(ev) {
    if (ev.isComposing) return false;
    if (!menu.hidden) {
      const box = sub.contains(ev.target) ? sub : menu;
      const items = [...box.querySelectorAll("button:enabled")];
      const i = items.indexOf(ev.target);
      if (ev.key === "ArrowUp" || ev.key === "ArrowDown") {
        items[(i + (ev.key === "ArrowUp" ? -1 : 1) + items.length) % items.length]?.focus();
      } else if (ev.key === "ArrowRight" && ev.target.hasAttribute("aria-haspopup")) ev.target.click();
      else if (ev.key === "ArrowLeft" || ev.key === "Escape") {
        if (parentItem) { parentItem.focus(); hideSub(); }
        else dismiss(true);
      } else if (ev.key === "Tab") { dismiss(true); return true; }
      else if (!(ev.ctrlKey || ev.metaKey || ev.altKey)) return true;
      else dismiss();
      if (!ev.ctrlKey && !ev.metaKey && !ev.altKey) { ev.preventDefault(); return true; }
    }
    if (ev.altKey && ev.key.toLowerCase() === "f") { ev.preventDefault(); toggle(); return true; }
    if (!ev.ctrlKey && !ev.metaKey) return false;
    const shortcut = "Ctrl+" + (ev.altKey ? "Alt+" : "") + (ev.shiftKey ? "Shift+" : "") + ev.key.toUpperCase();
    const entry = shortcut === "Ctrl+T" ? newEntry : entries.find(row => row?.[2] === shortcut);
    if (!entry) return false;
    ev.preventDefault();
    if (!ev.repeat) run(entry);
    return true;
  }

  const dialog = $("print-dialog"), frame = $("print-frame"), picture = $("print-picture");
  const scopes = [...document.getElementsByName("print-scope")], scope = () => scopes.find((one) => one.checked).value;
  const chooseScope = (value) => { for (const one of scopes) one.checked = one.value === value; };
  const range = $("print-range"), marks = $("print-marks");
  const message = $("print-message"), go = $("print-go"), printer = $("print-printer");
  let snapshot, source, selected, current, edits, kept, tab, pages, index, serial = 0, printing = false, refused = "";
  // The printers of this computer and what the chosen one can do. Without any, the print window of the system is used.
  let direct = false, ability = null, sending = "", asked = 0;
  function release(job) {
    if (job) apiPost("/api/doc/print_release", { job: job.id }).catch(() => {});
  }
  function url(endpoint, params) {
    return "/api/doc/print_" + endpoint + "?" +
      new URLSearchParams({ token: BOOT.token, job: snapshot.id, ...params });
  }
  function parsePages(value, count) {
    const numbers = new Set();
    for (const part of value.trim().replace(/\s*-\s*/g, "-").split(/[,，;\s]+/)) {
      if (!/^\d+(-\d+)?$/.test(part)) return [];
      const [a, b = a] = part.split("-").map(Number);
      if (Math.min(a, b) < 1 || Math.max(a, b) > count) return [];
      for (let n = a; ; n += a < b ? 1 : -1) {
        numbers.add(n);
        if (n === b) break;
      }
    }
    return [...numbers];
  }
  const word = $("word-dialog"), wordScope = $("word-scope"), wordRange = $("word-range");
  const wordGo = $("word-go"), wordCancel = $("word-cancel"), wordStatus = $("word-status");
  const progress = $("word-progress");
  let input, job, stopping = false;
  const picker = $("word-picker"), pageButtons = $("word-pages");
  function renderWordPicker() {
    const fragment = document.createDocumentFragment();
    for (let n = 1; n <= input.count; n++) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = n;
      button.setAttribute("aria-label", "第 " + n + " 頁");
      button.setAttribute("aria-pressed", input.selected.has(n));
      button.onclick = () => {
        if (!input.selected.delete(n)) input.selected.add(n);
        button.setAttribute("aria-pressed", input.selected.has(n));
        refreshWord();
      };
      fragment.append(button);
    }
    pageButtons.replaceChildren(fragment);
  }
  function wordPages() {
    if (wordScope.value === "custom") return parsePages(wordRange.value, input.count);
    if (wordScope.value === "selected") return [...input.selected].sort((a, b) => a - b);
    if (wordScope.value === "current") return [input.current];
    return Array.from({length: input.count}, (_, i) => i + 1);
  }
  function refreshWord() {
    const choosing = wordScope.value === "selected";
    const count = choosing ? input.selected.size : wordPages().length;
    wordScope.options[2].textContent = "已選取頁面（" + input.selected.size + " 頁）";
    picker.hidden = !choosing;
    if (choosing && !pageButtons.childElementCount) renderWordPicker();
    wordRange.hidden = wordScope.value !== "custom";
    const ocrEnabled = state.advanced?.ocrEnabled !== false;
    $("word-scan").hidden = $("word-layout").checked;
    const wordOcr = $("word-ocr");
    if (wordOcr) {
      wordOcr.disabled = !ocrEnabled;
      if (!ocrEnabled) wordOcr.checked = false;
    }
    $("word-hint").textContent = $("word-layout").checked
      ? "包含目前的文字修改、批註和簽名。全程在本機轉換。"
      : "保留文字修改。無法辨識或有未儲存圖形批註、簽名的頁面會以圖片保留。原 PDF 的隱藏文字可能被擷取，分享前請核對。"
        + (ocrEnabled ? "" : "（離線 OCR 已在「檔案 → 進階」中停用）");
    $("word-count").textContent = "共 " + count + " 頁";
    wordStatus.textContent = count ? "" : choosing ? "請至少選取一頁。" : "請輸入有效頁碼（1–" + input.count + "）。";
    wordGo.disabled = !count;
  }
  async function openWord() {
    const pending = Editor.pending();
    if (pending.redactions) return warnRedactions(pending.redactions);
    if (!await Editor.fitsPages()) return;
    const doc = state.doc;
    input = {
      tab: state.activeTabId, revision: doc.revision, count: doc.page_count,
      current: doc.pages.find(p => p.uid === state.currentUid)?.page_number || 1,
      selected: new Set(doc.pages.filter(p => state.selectedUids.has(p.uid)).map(p => p.page_number)),
      annotations: Editor.annotationPayload(),
    };
    $("word-filename").textContent = doc.doc_name;
    wordScope.options[0].textContent = "全部頁面（" + input.count + " 頁）";
    wordScope.options[1].textContent = "目前頁面（第 " + input.current + " 頁）";
    wordScope.value = input.selected.size ? "selected" : "all";
    wordRange.value = "";
    wordGo.hidden = false;
    wordCancel.textContent = "取消";
    $("word-options").hidden = false;
    refreshWord();
    word.showModal();
  }
  word.onclose = () => { input = null; pageButtons.replaceChildren(); };
  wordScope.onchange = wordRange.oninput = $("word-layout").onchange = $("word-editable").onchange = refreshWord;
  async function checkWord(request) {
    if (job !== request) return;
    try {
      const status = await apiPost("/api/doc/word_status", {job, cancel: stopping});
      if (job !== request) return;
      if (status.total && !stopping) {
        progress.value = status.done;
        wordStatus.textContent = status.done === status.total ? "正在寫入 DOCX…" :
          "已處理 " + status.done + " / " + status.total + " 頁";
      }
    } catch { /* The export request reports any terminal error. */ }
    if (job === request) setTimeout(() => checkWord(request), 500);
  }
  wordCancel.onclick = () => {
    if (!job) return word.close();
    stopping = true;
    wordCancel.disabled = true;
    wordStatus.textContent = "正在停止，請稍候…";
    apiPost("/api/doc/word_status", {job, cancel: true}).catch(() => {});
  };
  word.oncancel = ev => {
    if (job) { ev.preventDefault(); wordCancel.click(); }
  };
  wordGo.onclick = async () => {
    const pages = wordPages();
    if (job || !pages.length) return;
    job = crypto.randomUUID();
    stopping = false;
    wordGo.disabled = true;
    $("word-options").inert = true;
    progress.hidden = false;
    progress.max = pages.length;
    progress.value = 0;
    wordStatus.textContent = "正在準備文件…";
    const request = job;
    setTimeout(() => checkWord(request), 500);
    try {
      const res = await apiPost("/api/doc/word", {
        job, revision: input.revision, expected_tab_id: input.tab,
        pages: pages.join(","), mode: $("word-layout").checked ? "layout" : "editable",
        annotations: input.annotations, ocr: $("word-ocr").checked, use_dialog: BOOT.hasNativeDialogs,
      });
      if (res.cancelled) { wordStatus.textContent = "已取消匯出。"; return; }
      if (res.download_url) triggerDownload(res.download_url, res.filename);
      const s = res.summary;
      const details = ["已轉換 " + s.pages + " 頁"];
      if (s.tables) details.push(s.tables + " 個表格");
      if (s.merged_cells) details.push(s.merged_cells + " 個合併儲存格");
      if (s.columns) details.push(s.columns + " 區雙欄文字");
      if (s.ocr_pages.length) details.push("OCR 辨識 " + s.ocr_pages.length + " 頁，請核對文字");
      if (s.image_pages.length) details.push("圖片頁 " + s.image_pages.length + " 頁" +
        (s.image_pages.length < s.pages ? "（第 " + s.image_pages.join("、") + " 頁）" : ""));
      if (s.ocr_failed.length) details.push("OCR 失敗的頁面已改用圖片");
      $("word-options").hidden = true;
      wordGo.hidden = true;
      wordCancel.textContent = "完成";
      wordStatus.textContent = details.join(" · ") + "\n" +
        (res.saved_path ? "已儲存至 " + res.saved_path : "已送出下載請求 · " + res.filename);
      // The dialog covers the window until it is closed.
      if (res.saved_path) word.addEventListener("close", () => showSaved(res.saved_path, "已儲存 Word 檔"), { once: true });
    } catch (err) {
      wordStatus.textContent = err.message;
    } finally {
      job = null;
      progress.hidden = true;
      $("word-options").inert = false;
      wordGo.disabled = wordCancel.disabled = false;
      wordCancel.focus();
    }
  };

  // What the buttons wait for, each on its own: the preview, an answer of the printer, and a number of copies that can be printed
  let shown = false, asking = false, settingUp = false, pageNote = "", away = "", lost = "", cut = "";
  // What was chosen for this print, apart from what a printer begins with. It goes along to another printer that can do it.
  let wish = {}, shownFor = "", turn = 0;  // turn: a window of Windows answers for the print window that opened it, and for no later one
  const wrongCopies = () => {
    const text = $("print-copies").value.trim();
    return ability && !ability.file && !(/^\d{1,4}$/.test(text) && Number(text) >= 1 && Number(text) <= 999) ? "份數請輸入 1 到 999 的整數。" : "";
  };
  function ready(on = shown) {
    shown = on;
    const wrong = wrongCopies(), wait = printing || !shown || asking || settingUp;
    $("print-copies").setAttribute("aria-invalid", String(Boolean(wrong)));
    go.disabled = Boolean(wait || wrong || (direct && !ability));
    $("print-system").disabled = Boolean(wait || wrong);  // Also for a printer that does not answer
    $("print-setup").disabled = Boolean(printing || asking || settingUp || wrong || !ability);
    if (!go.disabled && [document.body, dialog, $("print-close")].includes(document.activeElement)) go.focus();
  }
  const say = () => { message.textContent = pageNote || wrongCopies() || (asking ? "正在詢問印表機…" : away || lost || cut); };
  function tellCount() {
    const many = ability && !ability.file && !wrongCopies() ? copies() : 1;
    $("print-count").textContent = "共 " + pages.length + " 頁" + (many > 1 ? " × " + many + " 份" : "");
  }
  // Enter and Ctrl+P. What is wrong is what has to be changed first.
  function press() {
    if (!wrongCopies()) return go.click();
    $("print-copies").focus();
    $("print-copies").select();
  }
  // The sheet in points, turned the way the page lies
  function sheetFor(w, h) {
    const size = $("print-size").value;
    if (!direct && size === "actual") return { width: w, height: h };
    let [width, height] = size === "letter" ? [612, 792] : [595.28, 841.89];
    if (direct) {
      const paper = ability?.papers.find((one) => String(one.id) === $("print-sheet").value);
      if (paper) [width, height] = [paper.width, paper.height].map((mm) => mm / 25.4 * 72);
    }
    if (width > height) [width, height] = [height, width];
    const layout = $("print-layout").value;
    return { ...((layout === "auto" ? w > h : layout === "landscape") ? { width: height, height: width } : { width, height }), actual: direct && $("print-fit").value === "actual" };
  }
  const options = (select, entries, value) => {
    select.replaceChildren(...entries.map(([id, name]) => new Option(name, id)));
    if (entries.some(([id]) => String(id) === String(value))) select.value = value;
  };
  async function loadPrinters() {
    const request = ++asked;
    asking = true;
    ready();
    try {
      const found = await apiPost("/api/print/printers");
      if (request !== asked || !dialog.open) return;
      direct = Boolean(found.available && found.printers.length);
      showDirect();
      if (!direct) {
        asking = false;
        return showPage(index);
      }
      const last = prefs.printer && found.printers.includes(prefs.printer) ? prefs.printer : found.default;
      options(printer, found.printers.map((name) => [name, name]), last);
      await loadAbility();
    } catch (err) {
      if (request !== asked) return;
      direct = asking = false;
      showDirect();
      showPage(index);
    }
  }
  // A sheet as large as the page itself lies as the page does.
  const copies = () => (ability?.file || wrongCopies() ? 1 : Number($("print-copies").value));
  // What the windows of Windows begin with. They know no sheets that lie as their page does: the first one counts.
  function choices() {
    const first = snapshot?.pages[(pages?.[0] || 1) - 1], sheet = first && sheetFor(first.width, first.height);
    return { printer: printer.value, copies: copies(), gray: $("print-color").value === "gray", duplex: $("print-duplex").value,
      paper: Number($("print-sheet").value) || 0, layout: $("print-layout").value, wish: Object.fromEntries(["gray", "paper", "duplex"].filter((what) => what in wish).map((what) => [what, wish[what]])),
      lying: Boolean(first && first.width > first.height), landscape: sheet ? sheet.width > sheet.height : $("print-layout").value === "landscape" };
  }
  // Those windows do not show all of it at once.
  function taken() {
    const now = choices(), paper = $("print-sheet").selectedOptions[0]?.textContent;
    return "已帶入：" + [now.landscape ? "橫向" : "直向", now.gray ? "黑白" : "彩色", paper, ability.duplex && (now.duplex === "off" ? "單面" : "雙面"), !ability.file && now.copies + " 份"]
      .filter(Boolean).join("、") + "。";
  }
  const layoutCounts = () => { $("print-layout").disabled = !direct && $("print-size").value === "actual"; };
  // Folded, the other settings are still seen in short.
  const more = $("print-more");
  function inShort() {
    const name = (id) => $(id).selectedOptions[0]?.textContent || "";
    const parts = direct ? [name("print-sheet")] : [$("print-size").value === "actual" ? "原始紙張" : $("print-size").value === "a4" ? "A4" : "Letter"];
    if (direct && $("print-fit").value === "actual") parts.push("實際大小");
    if (!$("print-duplex-row").hidden) parts.push($("print-duplex").value === "off" ? "單面" : "雙面");
    if ($("print-filter").value !== "all") parts.push(name("print-filter"));
    if (!marks.checked) parts.push("不含未儲存的圖片與批註");
    $("print-more-now").textContent = parts.filter(Boolean).join("、");
  }
  more.ontoggle = () => { if (dialog.open && more.open !== Boolean(prefs.printMore)) workspace.savePrefs({ printMore: more.open }); };
  function showDirect() {
    for (const el of dialog.querySelectorAll(".print-direct")) el.hidden = !direct;
    $("print-size-row").hidden = direct;
    $("print-duplex-row").hidden = !direct || !ability?.duplex;
    layoutCounts();
    $("print-copies-row").hidden = !direct || Boolean(ability?.file);  // One file is enough.
    inShort();
    go.textContent = direct ? "列印" : "列印…";
  }
  // One in the network may take a moment, or not answer. Another one can be chosen meanwhile.
  // given: the answer of a window of Windows. What was changed there counts as chosen. The print window (whole) shows all of
  // the settings, and what it showed last is what is printed. The answer is true when something chosen here was lost on the way.
  async function loadAbility(given = null) {
    const name = printer.value, request = ++asked, here = given && choices(), same = shownFor === name;
    ability = null;
    asking = true;
    away = lost = "";
    ready();
    say();
    try {
      const about = given || await apiPost("/api/print/about", { printer: name });
      if (given) await apiPost("/api/print/keep", { settings: given.settings });
      if (request !== asked || !dialog.open) return;
      const sheets = about.papers, named = (id) => sheets.find((paper) => paper.id === id)?.name, now = { ...about.now };
      if (given?.changed.includes("layout")) $("print-layout").value = now.layout;
      if (given?.changed.includes("landscape")) $("print-layout").value = now.landscape ? "landscape" : "portrait";
      for (const what of ["copies", "gray", "duplex", "paper"]) {
        if (given?.changed.includes(what)) choose(what, now[what], named(now.paper));
        else if (given?.whole) continue;
        else if (what in wish) now[what] = wish[what];
        else if (here && same) now[what] = here[what];
      }
      const missing = [wish.gray === false && !about.color && "彩色", wish.duplex && wish.duplex !== "off" && !about.duplex && "雙面",
        wish.paper && !named(wish.paper) && wish.paperName].filter(Boolean);
      if (missing.length) lost = `「${name}」不支援${missing.join("、")}，已改用它的設定。`;
      const gone = given?.whole && ["gray", "duplex", "paper"].some((what) => what in wish && now[what] !== wish[what] && now[what] !== here[what]);
      ability = { ...about, printer: name };
      shownFor = name;
      asking = false;
      $("print-copies").value = now.copies;
      options($("print-color"), about.color ? [["color", "彩色"], ["gray", "黑白"]] : [["gray", "黑白"]], now.gray ? "gray" : "color");
      $("print-duplex-row").hidden = !about.duplex;
      $("print-copies-row").hidden = Boolean(about.file);
      $("print-duplex").value = about.duplex ? now.duplex : "off";
      // The paper that lies in the printer, and not one that has to be put in first
      options($("print-sheet"), sheets.map((paper) => [paper.id, paper.name]), named(now.paper) ? now.paper : about.now.paper);
      showPage(index);
      return Boolean(gone);
    } catch (err) {
      if (request !== asked) return;
      asking = false;
      away = err.message + "請選擇其他印表機，或使用系統列印視窗，並在該視窗選擇份數與紙張。";
      more.open = true;  // That is where it is.
      ready();
      say();
    }
  }
  function choose(what, value, paperName = "") {
    wish[what] = value;
    if (what === "paper") wish.paperName = paperName;
  }
  function printPages() {
    let list = source.pages.map(p => p.page_number);
    if (scope() === "current") list = [current];
    if (scope() === "selected") list = selected;
    if (scope() === "custom") list = parsePages(range.value, source.page_count);
    const filter = $("print-filter").value;
    return list.filter(n => filter === "all" || (n % 2 === 1) === (filter === "odd"));
  }
  function showPage(offset = 0) {
    index = offset;
    inShort();
    pages = printPages();
    tellCount();
    $("print-prev").disabled = !index;
    $("print-next").disabled = index + 1 >= pages.length;
    const number = pages[index];
    $("print-position").textContent = number ? "第 " + number + " 頁　·　" + (index + 1) + " / " + pages.length : "未選取頁面";
    ready(false);
    if (!snapshot || !number) {
      picture.removeAttribute("src");
      pageNote = number ? refused || "準備預覽中…" : scope() === "custom" && !range.value.trim() ? "請輸入頁碼，例如 1-5, 8（共 " + source.page_count + " 頁）。"
        : "沒有符合的頁面，請檢查頁碼與奇偶數頁（1–" + source.page_count + "）。";
      say();
      return;
    }
    const {width:w, height:h} = snapshot.pages[number - 1], sheet = sheetFor(w, h), box = $("print-paper");
    box.style.aspectRatio = String(sheet.width / sheet.height);
    box.style.width = "min(100%, " + box.parentElement.clientHeight * 0.86 * sheet.width / sheet.height + "px)";
    // As in win_print.placement: in the middle, as large as the sheet or as it is
    let scale = Math.min(sheet.width / w, sheet.height / h);
    if (sheet.actual || (scale > 0.997 && scale < 1.012)) scale = 1;
    Object.assign(picture.style, { width: w * scale / sheet.width * 100 + "%", height: h * scale / sheet.height * 100 + "%",
      left: (1 - w * scale / sheet.width) * 50 + "%", top: (1 - h * scale / sheet.height) * 50 + "%" });
    picture.classList.toggle("is-gray", direct && $("print-color").value === "gray");
    pageNote = "";
    cut = sheet.actual && pages.some((n) => {
      const one = snapshot.pages[n - 1], on = sheetFor(one.width, one.height);
      return one.width > on.width * 1.012 || one.height > on.height * 1.012;
    }) ? "實際大小比紙張大，超出紙張的部分不會印出。" : "";
    say();
    picture.onload = () => { if (!printing && snapshot && pages.length) ready(true); };
    picture.onerror = () => { if (!picture.hasAttribute("src")) return;
      pageNote = "無法顯示預覽，請重新開啟。";
      say();
    };
    // The same picture on another sheet is not fetched again.
    const place = url("image", { page: number, preview: 1 });
    if (picture.getAttribute("src") !== place) picture.src = place;
    else if (picture.complete && picture.naturalWidth) picture.onload();
  }
  async function prepare() {
    const request = ++serial;
    release(snapshot);
    snapshot = null;
    refused = "";
    showPage();
    try {
      const job = await apiPost("/api/doc/print_preview", {
        expected_tab_id: tab, revision: source.revision, annotations: marks.checked ? edits : kept,
      });
      if (request !== serial) return release(job);
      snapshot = job;
      showPage();
    } catch (err) { if (request !== serial) return;
      refused = err.message;
      showPage(index);
    }
  }
  function openPrint() {
    if (dialog.open || !state.doc.has_document) return;
    tab = state.activeTabId;
    source = state.doc;
    edits = Editor.annotationPayload();
    kept = Editor.savedPayload();
    current = source.pages.find(p => p.uid === state.currentUid)?.page_number || 1;
    selected = source.pages.filter(p => state.selectedUids.has(p.uid)).map(p => p.page_number);
    $("print-name").textContent = source.doc_name;
    const names = ["全部頁面（" + source.page_count + " 頁）", "目前頁面（第 " + current + " 頁）", "已選取頁面（" + selected.length + " 頁）"];
    names.forEach((name, i) => { scopes[i].nextElementSibling.textContent = name; });
    scopes[2].parentElement.hidden = !selected.length;
    chooseScope(selected.length && state.centerView === "organize" ? "selected" : "all");
    $("print-filter").value = "all";
    $("print-layout").value = "auto";
    range.value = "";
    $("print-fit").value = "fit";
    wish = {};
    shownFor = away = lost = cut = "";
    turn++;
    settingUp = false;
    marks.checked = true;
    marks.disabled = !kept;  // All of it is saved.
    index = 0;
    ability = null;
    more.open = Boolean(prefs.printMore);
    dialog.showModal();
    showDirect();
    prepare();
    loadPrinters();
  }
  for (const el of [...scopes, $("print-filter")]) el.onchange = () => showPage();
  for (const el of ["size", "layout", "sheet", "fit", "color"].map((name) => $("print-" + name))) {
    el.onchange = () => {
      const paper = Number($("print-sheet").value);
      if (el.id === "print-color") choose("gray", el.value === "gray");
      if (el.id === "print-sheet") paper ? choose("paper", paper, el.selectedOptions[0].textContent) : delete wish.paper;
      lost = "";
      layoutCounts();
      showPage(index);
    };
  }
  // Writing page numbers chooses them. Passing by with the Tab key does not.
  const own = () => {
    chooseScope("custom");
    showPage();
  };
  range.oninput = own;
  range.onclick = () => { if (scope() !== "custom") own(); };
  range.onkeydown = $("print-copies").onkeydown = (ev) => {
    if (ev.key !== "Enter" || ev.isComposing) return;
    ev.preventDefault();
    press();
  };
  scopes[3].onchange = () => { own(); range.focus(); };
  marks.onchange = prepare;
  $("print-copies").oninput = () => {
    choose("copies", $("print-copies").value);
    tellCount();
    ready();
    say();
  };
  $("print-duplex").onchange = () => {
    choose("duplex", $("print-duplex").value);
    inShort();
  };
  printer.onchange = () => {
    turn++;
    settingUp = false;
    workspace.savePrefs({ printer: printer.value });
    loadAbility();
  };
  $("print-setup").onclick = async () => {
    if (!ability) return;
    const mine = ++turn;
    settingUp = true;
    ready();
    message.textContent = "印表機的設定視窗已開啟，" + taken();
    try {
      const told = await apiPost("/api/print/setup", choices());
      if (mine !== turn) return;
      settingUp = false;
      if (told.chosen) return await loadAbility(told);
      ready();
      say();
    } catch (err) {
      if (mine !== turn) return;
      settingUp = false;
      ready();
      message.textContent = err.message;
    }
  };
  $("print-prev").onclick = () => showPage(index - 1);
  $("print-next").onclick = () => showPage(index + 1);
  // While pages are on their way to the printer this takes back the rest.
  const leave = () => {
    if (!sending) return shut();
    message.textContent = "正在停止列印…";
    apiPost("/api/tool_cancel", { id: sending }).catch(() => {});
  };
  $("print-cancel").onclick = $("print-close").onclick = leave;
  dialog.oncancel = (ev) => { ev.preventDefault(); leave(); };
  dialog.addEventListener("keydown", ev => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "p") {
      ev.preventDefault();
      if (!ev.repeat) press();
    }
  });
  function setPrinting(value) {
    printing = value;
    dialog.querySelector(".print-body").inert = value;
    ready();
    $("print-cancel").textContent = value && sending ? "停止列印" : "取消";
  }
  // At once, and not with the event that follows later: the window may be open again by then.
  function shut() {
    if (dialog.open) dialog.close();
    if (!source) return;
    serial++;
    turn++;
    asked++;
    frame.src = "about:blank";
    setPrinting(false);
    if (snapshot) release(snapshot);
    else apiPost("/api/doc/print_release", {}).catch(() => {});
    snapshot = source = edits = kept = null;
    picture.removeAttribute("src");
  }
  // Pressed twice, Esc closes a window whatever it says. While pages are on their way it comes back.
  dialog.onclose = () => {
    if (dialog.open) return;
    if (sending) dialog.showModal();
    else shut();
  };
  const MANY = 300;  // Pages on paper. So many copies are asked for once more: a wrong number wastes a lot of it.
  async function sendToPrinter() {
    if (wrongCopies()) {  // Also from the window of Windows
      say();
      return press();
    }
    const all = pages.length * copies();
    if (copies() > 1 && all >= MANY) {
      const at = serial, now = choices();
      const how = [now.gray ? "黑白" : "彩色", ability.duplex && (now.duplex === "off" ? "單面" : "雙面")].filter(Boolean).join("、");
      const yes = await window.foldpdfConfirm(`即將在「${printer.value}」列印 ${pages.length} 頁 × ${copies()} 份，共 ${all} 頁（${how}）。`, { title: "要印這麼多嗎？", okText: "列印" });
      if (!yes || at !== serial || !dialog.open || printing || !ability) return;
    }
    const id = sending = crypto.randomUUID(), chosen = choices();
    let timer = 0;
    setPrinting(true);
    message.textContent = "正在送出到印表機…";
    const ask = async () => {
      try {
        const { done, pages: all } = await apiGet(`/api/tool_progress?id=${id}`);
        if (sending === id && all && !message.textContent.includes("停止")) message.textContent = `正在送出第 ${Math.min(all, Math.floor(done * all) + 1)} / ${all} 頁`;
      } catch { /* The printing itself reports errors. */ }
      if (sending === id) timer = setTimeout(ask, 300);
    };
    timer = setTimeout(ask, 300);
    try {
      const res = await apiPost("/api/print/send", { job: snapshot.id, progress_id: id, ...chosen, pages, fit: $("print-fit").value, layout: $("print-layout").value });
      sending = "";
      if (res.cancelled) {
        setPrinting(false);
        return say();
      }
      shut();
      if (res.saved_path) showSaved(res.saved_path, "已列印成 PDF");
      else toast(`已送出 ${pages.length * chosen.copies} 頁到「${res.printer}」。`, "success");
    } catch (err) {
      sending = "";
      setPrinting(false);
      message.textContent = err.code === "CANCELLED" ? "已停止列印。" : err.message;
    } finally {
      sending = "";
      clearTimeout(timer);
    }
  }
  function throughSystem(paper) {
    if (!snapshot || !pages.length || printing) return;
    setPrinting(true);
    message.textContent = "正在準備系統列印視窗…";
    frame.src = url("view", { pages: pages.join(","), paper, layout: $("print-layout").value, ...(direct && $("print-color").value === "gray" && { gray: 1 }) });
  }
  go.onclick = () => {
    if (!snapshot || !pages.length || printing || wrongCopies()) return;
    if (direct) sendToPrinter();
    else throughSystem($("print-size").value);
  };
  // The print window of Windows begins with what was chosen here. What is changed there comes back, and is printed.
  async function inWindows() {
    if (!snapshot || !pages.length || printing) return;
    const at = serial, last = source.page_count, span = pages.every((n, i) => n === pages[0] + i) ? [pages[0], pages[pages.length - 1]] : null;
    setPrinting(true);
    message.textContent = "系統列印視窗已開啟，" + taken();
    let told = null, failed = "";
    try {
      told = await apiPost("/api/print/system", { ...choices(), span, last });
    } catch (err) { failed = err.message; }
    if (at !== serial || !dialog.open) return;
    setPrinting(false);
    if (!told?.chosen) {
      say();
      if (failed) message.textContent = failed;
      return;
    }
    if (told.printer !== printer.value) {
      if (![...printer.options].some((one) => one.value === told.printer)) printer.add(new Option(told.printer, told.printer));
      printer.value = told.printer;
      workspace.savePrefs({ printer: told.printer });
    }
    if (told.span && String(told.span) !== String(span)) {
      const [from, to] = told.span, all = from === 1 && to === last;
      chooseScope(all ? "all" : "custom");
      if (!all) range.value = from === to ? String(from) : from + "-" + to;
      $("print-filter").value = "all";
      index = 0;
    }
    const wasCut = cut, gone = await loadAbility(told);
    if (at !== serial || !dialog.open || !ability) return;
    if (gone) {  // Not what was asked for
      message.textContent = (lost || "印表機的設定與原本選擇的不同。") + "請確認後再按「列印」。";
      return;
    }
    if (cut && !wasCut) {
      const answer = await window.foldpdfConfirm("選擇的紙張比頁面小，照實際大小列印時，超出紙張的部分不會印出。",
        { title: "頁面放不進紙張", okText: "縮小到符合紙張", altText: "照實際大小列印" });
      if (!answer || at !== serial || !dialog.open || !ability) return;
      if (answer === true) {
        $("print-fit").value = "fit";
        showPage(index);
      }
    }
    sendToPrinter();
  }
  $("print-system").onclick = () => (ability ? inWindows() : throughSystem("auto"));
  window.addEventListener("message", ev => {
    if (ev.source !== frame.contentWindow || ev.origin !== location.origin) return;
    if (!snapshot || ev.data?.job !== snapshot.id) return;
    if (ev.data.status === "done") shut();
    if (ev.data.status === "failed") {
      setPrinting(false);
      apiPost("/api/doc/print_release", {}).catch(() => {});
      message.textContent = "部分頁面載入失敗，已停止列印。";
    }
  });
  const canRun = id => {
    const entry = commandById(id);
    return Boolean(entry && (!entry[4] || entry[4]()));
  };
  const runById = id => run(commandById(id));
  return { parsePages, handleKey, canRun, runById, openPrint, isPrinting: () => printing };
};
