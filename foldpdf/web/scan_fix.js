/* Straighten scans and remove specks. The page on screen shows the result before anything is changed. */
// What the tool found on a page. The panel and the batch say it in the same words.
window.describeScan = function (found, o) {
  const parts = [];
  if (o.straighten && o.angle === null) {
    parts.push(found.done_before ? "已經轉正過" : found.angle ? `歪了 ${Math.abs(found.angle).toFixed(1)}°` : found.lean ? "表格線不垂直" : "沒有傾斜");
  }
  if ((o.clean || o.edges || o.white) && !found.scan) parts.push("不是掃描頁，只能校正傾斜");
  else {
    if (o.edges) parts.push(found.edges ? "清除黑邊" : "沒有黑邊");
    if (o.white) parts.push(found.white ? "紙張變白" : "紙張不需要變白");
    if (o.clean) parts.push(found.specks ? `清除 ${found.specks} 個黑點` : "沒有黑點");
  }
  return parts.join("，") || "依設定的角度轉動";
};

// A row of buttons with one value, read and set like a menu.
for (const group of document.querySelectorAll(".segmented")) {
  const inputs = [...group.querySelectorAll("input")], hint = document.getElementById(`${group.id}-hint`);
  const chosen = () => inputs.find((input) => input.checked);
  const explain = () => { if (hint) hint.textContent = chosen()?.dataset.hint || ""; };
  Object.defineProperty(group, "value", {
    get: () => chosen()?.value || "",
    set(value) {
      for (const input of inputs) input.checked = input.value === value;
      explain();
    },
  });
  group.addEventListener("change", explain);
}

window.scanAngleText = (value) => (value ? `${value > 0 ? "順時針" : "逆時針"} ${Math.abs(value).toFixed(1)}°` : "0.0°");

window.createScanFix = function ({ state, IS_SPLIT_PANE, apiGet, apiPost, toast, toastFailure, setLoading, followProgress,
  applyDocState, showPreviewBanner, showResult, Editor, openBatch, toolInUse, toolsAreMoving, tabId, choices, start, onUnapplied }) {
  const $ = (id) => document.getElementById(id);
  const section = $("drawer-scan");
  const scroller = $("reader-scroll");
  const ready = new Map();  // Finished previews by page and options, oldest first
  let timer = 0, serial = 0, loading = false;

  const hint = "勾選要修正的項目後，頁面上會顯示修正後的樣子。";
  const manual = () => $("scan-angle-mode").value === "manual";

  function options() {
    return {
      straighten: $("scan-straighten").checked,
      // The slider turns the page; the tool asks how far it is tilted.
      angle: manual() ? -Number($("scan-angle").value) : null,
      clean: $("scan-clean").checked ? $("scan-level").value : "",
      edges: $("scan-edges").checked,
      white: $("scan-white").checked,
    };
  }

  const nothing = (o) => !o.straighten && !o.clean && !o.edges && !o.white;

  function chosenPages() {
    const all = state.doc.pages;
    if ($("scan-scope").value === "current") return all.filter((p) => p.uid === state.currentUid);
    if ($("scan-scope").value === "selected") return all.filter((p) => state.selectedUids.has(p.uid));
    return all;
  }

  function syncForm() {
    const { straighten, clean } = options();
    $("scan-angle-box").classList.toggle("hidden", !straighten);
    $("scan-manual").classList.toggle("hidden", !manual());
    $("scan-level-box").classList.toggle("hidden", !clean);
    $("scan-angle-value").textContent = window.scanAngleText(Number($("scan-angle").value));
    const count = state.selectedUids.size;
    const picked = $("scan-scope").querySelector('[value="selected"]');
    picked.textContent = count ? `勾選的 ${count} 頁` : "勾選的頁面（尚未勾選）";
    picked.disabled = !count;
    if (!count && $("scan-scope").value === "selected") $("scan-scope").value = "all";
    $("btn-run-scan").disabled = nothing(options());
    $("btn-scan-all").textContent = boxes.every((el) => el.checked) ? "取消全選" : "全選";
  }

  // What is chosen belongs to one document and stays with it, also while another one is shown.
  // choices holds it by tab for both windows of a split: the form, and whether the page on screen differs from the document.
  let formFor = "";
  const fields = ["scan-straighten", "scan-angle-mode", "scan-angle", "scan-clean", "scan-level", "scan-edges", "scan-white"].map($);
  const readForm = () => fields.map((el) => (el.type === "checkbox" ? el.checked : el.value));
  const untouched = readForm();
  const boxes = ["scan-straighten", "scan-edges", "scan-white", "scan-clean"].map($);
  const startForm = () => {
    const { straighten, clean, level, edges, white } = start.get();
    return [straighten, "auto", "0", clean, level, edges, white];
  };

  // The next document starts with what was chosen here. Taking every choice back only means not this document.
  let touched = false;
  function keepAsStart() {
    if (!touched) return;
    touched = false;
    const { straighten, clean, edges, white } = options();
    if (!nothing(options())) start.set({ straighten, clean: Boolean(clean), edges, white, level: $("scan-level").value });
  }
  const fillForm = (values) => fields.forEach((el, i) => { el[el.type === "checkbox" ? "checked" : "value"] = values[i]; });
  // In a split the panel follows the side in use. The other side keeps its preview.
  const unapplied = (id = tabId()) => Boolean(choices.get(id)?.changes);
  // A side that the panel has not been open for is left alone.
  const openHere = () => state.activeDrawer === "scan";
  const active = () => ((toolInUse() === "scan" && (openHere() || choices.has(tabId()))) || unapplied()) && state.centerView === "reader" && state.doc.has_document;

  function loadForm() {
    if (formFor === tabId() && choices.has(formFor)) return;
    keepAsStart();
    formFor = tabId();
    fillForm(choices.get(formFor)?.form || (openHere() ? startForm() : untouched));
  }


  function remember(o) {
    const form = readForm(), before = choices.get(tabId());
    const same = before && JSON.stringify(before.form) === JSON.stringify(form);
    const differs = ({ found }) => found && Boolean(found.angle || found.lean || found.specks || found.edges || found.white);
    const changes = !nothing(o) && (Boolean(same && before.changes) ||
      state.doc.pages.some((p) => ready.has(keyOf(p, o)) && differs(ready.get(keyOf(p, o)))));
    choices.set(tabId(), { form, changes });
    if (changes !== Boolean(before?.changes)) onUnapplied();
  }
  const items = () => [...document.querySelectorAll("#reader-pages-stack .reader-page-item")];

  function clear() {
    clearTimeout(timer);
    serial++;
    items().forEach((el) => el.querySelector(".scan-preview")?.remove());
  }

  // Every page that can be seen, the one in use first.
  function pagesInView() {
    const view = scroller.getBoundingClientRect();
    const seen = new Set(items().filter((el) => {
      const box = el.getBoundingClientRect();
      return box.bottom > view.top && box.top < view.bottom;
    }).map((el) => el.dataset.uid));
    return state.doc.pages.filter((p) => seen.has(p.uid) || p.uid === state.currentUid)
      .sort((a, b) => (b.uid === state.currentUid) - (a.uid === state.currentUid));
  }

  const keyOf = (page, o) => JSON.stringify([page.uid, o]);

  // Called whenever the panel, its options, the pages on screen or their size may have changed.
  function sync() {
    if (toolsAreMoving()) return;
    if (!openHere()) keepAsStart();
    if (active()) loadForm();
    if (state.activeDrawer === "scan") {
      syncForm();
      $("scan-status").textContent = hint;
    }
    if (!active()) return clear();
    const o = options(), status = $("scan-status");
    remember(o);
    const page = state.doc.pages.find((p) => p.uid === state.currentUid);
    if (!page || nothing(o)) {
      clear();
      status.textContent = hint;
      return;
    }
    if (!$("scan-show").checked) {
      clear();
      status.textContent = "";
      return;
    }
    const known = ready.get(keyOf(page, o));
    status.textContent = known ? known.error || describe(page, o, known.found) : `正在分析第 ${page.page_number} 頁…`;
    const pages = new Map(state.doc.pages.map((p) => [p.uid, p]));
    for (const el of items()) {
      const own = pages.get(el.dataset.uid), result = own && ready.get(keyOf(own, o));
      if (result?.image) place(el, result.image, keyOf(own, o));
    }
    const next = pagesInView().find((p) => !ready.has(keyOf(p, o)));
    clearTimeout(timer);
    if (next && !loading) timer = setTimeout(() => load(next, o), 150);
  }

  async function load(page, o) {
    const request = serial;
    loading = true;
    let result;
    try {
      const q = new URLSearchParams({ straighten: o.straighten ? 1 : 0, clean: o.clean, edges: o.edges ? 1 : 0, white: o.white ? 1 : 0 });
      if (o.angle !== null) q.set("angle", o.angle);
      result = await apiGet(`/api/doc/page/${encodeURIComponent(page.uid)}/scan_preview?${q}`);
    } catch (err) {
      result = { error: err.message || "無法預覽這一頁。" };
    }
    loading = false;
    if (request === serial || !result.error) ready.set(keyOf(page, o), result);
    while (ready.size > 16) ready.delete(ready.keys().next().value);
    sync();
  }

  const describe = (page, o, found) => `第 ${page.page_number} 頁：${window.describeScan(found, o)}`;

  function place(item, source, key) {
    const wrap = item.querySelector(".preview-canvas-wrap");
    if (!wrap) return;
    let cover = wrap.querySelector(".scan-preview");
    if (cover?.dataset.key === key) return;
    if (!cover) {
      cover = document.createElement("div");
      cover.className = "scan-preview";
      cover.innerHTML = '<img alt="修正後的樣子"><span>修正後的樣子（儲存時套用）</span>';
      wrap.append(cover);
    }
    cover.dataset.key = key;
    cover.querySelector("img").src = source;
    cover.classList.toggle("with-lines", manual() && options().straighten);
  }

  let running = null;  // Saving and the start of an edit may both ask for it
  function run() {
    running ||= correct().finally(() => { running = null; });
    return running;
  }

  async function correct() {
    if (!state.doc.has_document) return toast("請先開啟 PDF。");
    loadForm();
    keepAsStart();
    const pages = chosenPages(), o = options();
    if (!pages.length) return toast("請先勾選要修正的頁面。");
    if (manual() && o.straighten && !o.angle && !o.clean && !o.edges && !o.white) return toast("請先拉動角度，或改用自動偵測。");
    setLoading(true, `正在修正掃描頁（共 ${pages.length} 頁）…`);
    const progressId = crypto.randomUUID(), stop = followProgress(progressId);
    try {
      const res = await apiPost("/api/tools/scan_fix", { ...o, uids: pages.map((p) => p.uid), progress_id: progressId });
      stop();
      const s = res.summary;
      const parts = [];
      if (s.straightened) parts.push(`轉正 ${s.straightened} 頁`);
      if (s.edged) parts.push(`清除 ${s.edged} 頁黑邊`);
      if (s.whitened) parts.push(`變白 ${s.whitened} 頁`);
      if (s.specks) parts.push(`清除 ${s.specks} 個黑點`);
      const box = $("scan-result-box");
      showResult("scan-result-box");
      if (!parts.length) {
        box.textContent = `檢查了 ${s.pages} 頁，沒有需要修正的地方，文件沒有變更。`;
        toast("沒有需要修正的地方。");
        return true;
      }
      box.textContent = `已${parts.join("、")}。` + ((o.clean || o.edges || o.white) && s.not_scans ? `${s.not_scans} 頁不是掃描頁，沒有清理畫面。` : "");
      // Done. What was chosen does not run a second time with the next choice.
      const level = $("scan-level").value;
      fillForm(untouched);
      $("scan-level").value = level;
      choices.set(tabId(), { form: readForm(), changes: false });
      clear();
      applyDocState(res.document, { switchToReader: state.centerView !== "organize" });
      showResult("scan-result-box", { step: res.document.step });
      showPreviewBanner(`已${parts.join("、")}，可按 Ctrl+Z 復原。`, "save", "掃描檔已修正");
      return true;
    } catch (err) {
      toastFailure(err);
    } finally {
      stop();
      setLoading(false);
    }
  }

  $("btn-scan-all").addEventListener("click", () => {
    const all = !boxes.every((el) => el.checked);
    boxes.forEach((el) => { el.checked = all; });
    boxes[0].dispatchEvent(new Event("input", { bubbles: true }));
  });
  section.addEventListener("input", (ev) => {
    if (boxes.includes(ev.target) || ev.target.name === "scan-level") touched = true;
    // From the tools page: the first choice also brings up the document it is for.
    if (!active() && $("drawer-target-select").value) {
      formFor = $("drawer-target-select").value;
      choices.set(formFor, { form: readForm(), changes: false });
    }
    if (!active() && !$("drawer-target").classList.contains("hidden") && $("drawer-target-select").value) $("btn-drawer-target").click();
    if (ev.target.name === "scan-angle-mode" && manual()) $("scan-scope").value = "current";  // Every page is tilted differently.
    if (ev.target.id !== "scan-scope" && ev.target.id !== "scan-show") $("scan-show").checked = true;
    sync();
  });
  $("btn-scan-angle-less").addEventListener("click", () => nudge(-0.1));
  $("btn-scan-angle-more").addEventListener("click", () => nudge(0.1));
  function nudge(step) {
    $("scan-angle").value = (Number($("scan-angle").value) + step).toFixed(1);
    $("scan-show").checked = true;
    sync();
  }
  $("btn-run-scan").addEventListener("click", run);
  $("btn-scan-batch").addEventListener("click", () => {
    const chosen = options();
    (IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost.openBatchFor : openBatch)("scan", nothing(chosen) ? null : chosen);
  });
  let scrolled = 0;
  scroller.addEventListener("scroll", () => {
    if (scrolled || !active()) return;
    scrolled = setTimeout(() => { scrolled = 0; sync(); }, 120);
  }, { passive: true });
  // The options whose result the pages show now, or null when they show the document itself.
  function shown() {
    if (!active()) return null;
    loadForm();
    const o = options();
    return $("scan-show").checked && !nothing(o) ? o : null;
  }

  // Whether something can be placed on the page as it is on screen, and the document corrected later.
  // With a choice of pages, those are corrected now: by the time of saving another choice may be in use.
  const canWait = () => Boolean(shown()) && $("scan-scope").value === "all";

  return { sync, unapplied, run, shown, canWait, opened() {
    // From the tools page, before a document is on screen
    if (!active()) {
      keepAsStart();
      formFor = "";
      fillForm(choices.get(tabId())?.form || startForm());
    }
    $("scan-show").checked = true; $("scan-result-box").classList.add("hidden"); sync(); } };
};
