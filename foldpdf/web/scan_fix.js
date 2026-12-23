/* Straighten scans and remove specks. The page on screen shows the result before anything is changed. */
window.createScanFix = function ({ state, IS_SPLIT_PANE, apiGet, apiPost, toast, toastFailure, setLoading, followProgress,
  applyDocState, showPreviewBanner, Editor, openBatch }) {
  const $ = (id) => document.getElementById(id);
  const section = $("drawer-scan");
  let timer = 0, serial = 0, shown = "", last = null;

  const manual = () => $("scan-angle-mode").value === "manual";
  const degrees = (value) => `${Math.abs(value).toFixed(1)}°`;

  function options() {
    return {
      straighten: $("scan-straighten").checked,
      // The slider turns the page; the tool asks how far it is tilted.
      angle: manual() ? -Number($("scan-angle").value) : null,
      clean: $("scan-clean").checked ? $("scan-level").value : "",
    };
  }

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
    const value = Number($("scan-angle").value);
    $("scan-angle-value").textContent = value ? `${value > 0 ? "順時針" : "逆時針"} ${degrees(value)}` : "0.0°";
    const count = state.selectedUids.size;
    const picked = $("scan-scope").querySelector('[value="selected"]');
    picked.textContent = count ? `勾選的 ${count} 頁` : "勾選的頁面（尚未勾選）";
    picked.disabled = !count;
    if (!count && $("scan-scope").value === "selected") $("scan-scope").value = "all";
    $("btn-run-scan").disabled = !straighten && !clean;
  }

  function clear() {
    clearTimeout(timer);
    serial++;
    shown = "";
    document.querySelectorAll("#reader-pages-stack .scan-preview").forEach((el) => el.remove());
  }

  const active = () => state.activeDrawer === "scan" && state.rightOpen && state.centerView === "reader" && state.doc.has_document;

  // Called whenever the panel, the page on screen or its size may have changed.
  function sync() {
    if (!active()) return clear();
    syncForm();
    const page = state.doc.pages.find((p) => p.uid === state.currentUid);
    const o = options();
    if (!page || !$("scan-show").checked || (!o.straighten && !o.clean)) {
      clear();
      $("scan-status").textContent = "";
      return;
    }
    const wanted = JSON.stringify([page.uid, o]);
    if (wanted === shown) return place(page.uid);
    clear();
    shown = wanted;
    $("scan-status").textContent = `正在分析第 ${page.page_number} 頁…`;
    const request = serial;
    timer = setTimeout(() => load(page, o, request), 180);
  }

  async function load(page, o, request) {
    try {
      const q = new URLSearchParams({ straighten: o.straighten ? 1 : 0, clean: o.clean });
      if (o.angle !== null) q.set("angle", o.angle);
      const res = await apiGet(`/api/doc/page/${encodeURIComponent(page.uid)}/scan_preview?${q}`);
      if (request !== serial) return;
      last = { uid: page.uid, image: res.image };
      $("scan-status").textContent = describe(page, o, res.found);
      place(page.uid);
    } catch (err) {
      if (request === serial) $("scan-status").textContent = err.message || "無法預覽這一頁。";
    }
  }

  function describe(page, o, found) {
    const parts = [];
    if (o.straighten && !manual()) {
      parts.push(found.angle ? `歪了 ${degrees(found.angle)}` : found.lean ? "表格線不垂直" : "沒有傾斜");
    }
    if (o.clean) parts.push(!found.scan ? "不是掃描頁，不清除黑點" : found.specks ? `清除 ${found.specks} 個黑點` : "沒有黑點");
    return `第 ${page.page_number} 頁：${parts.join("，") || "依設定的角度轉動"}`;
  }

  function place(uid) {
    if (last?.uid !== uid) return;
    const wrap = document.querySelector(`#reader-pages-stack .reader-page-item[data-uid="${CSS.escape(uid)}"] .preview-canvas-wrap`);
    if (!wrap || wrap.querySelector(".scan-preview")) return;
    const cover = document.createElement("div");
    cover.className = "scan-preview";
    const image = document.createElement("img");
    image.alt = "修正後的樣子";
    image.src = last.image;
    cover.append(image);
    cover.insertAdjacentHTML("beforeend", "<span>修正後預覽（尚未套用）</span>");
    cover.classList.toggle("with-lines", manual() && options().straighten);
    wrap.append(cover);
  }

  async function run() {
    if (!state.doc.has_document) return toast("請先開啟 PDF。");
    const pages = chosenPages(), o = options();
    if (!pages.length) return toast("請先勾選要修正的頁面。");
    if (manual() && !o.angle && !o.clean) return toast("請先拉動角度，或改用自動偵測。");
    setLoading(true, `正在修正掃描頁（共 ${pages.length} 頁）…`);
    const progressId = crypto.randomUUID(), stop = followProgress(progressId);
    try {
      const res = await apiPost("/api/tools/scan_fix", { ...o, uids: pages.map((p) => p.uid), progress_id: progressId });
      stop();
      const s = res.summary;
      const parts = [];
      if (s.straightened) parts.push(`轉正 ${s.straightened} 頁`);
      if (s.specks) parts.push(`清除 ${s.specks} 個黑點`);
      const box = $("scan-result-box");
      box.classList.remove("hidden");
      if (!parts.length) {
        box.textContent = `檢查了 ${s.pages} 頁，沒有需要修正的地方，文件沒有變更。`;
        return toast("沒有需要修正的地方。");
      }
      box.textContent = `已${parts.join("、")}。` + (o.clean && s.not_scans ? `${s.not_scans} 頁不是掃描頁，沒有清除黑點。` : "");
      $("scan-angle").value = 0;
      $("scan-show").checked = false;  // The document itself shows the result now.
      clear();
      applyDocState(res.document, { switchToReader: true });
      showPreviewBanner(`已${parts.join("、")}，可按 Ctrl+Z 復原。`, "save", "掃描檔已修正");
    } catch (err) {
      toastFailure(err);
    } finally {
      stop();
      setLoading(false);
    }
  }

  section.addEventListener("input", (ev) => {
    if (ev.target === $("scan-angle-mode") && manual()) $("scan-scope").value = "current";  // Every page is tilted differently.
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
    (IS_SPLIT_PANE ? window.parent.__foldpdfSplitHost.openBatchFor : openBatch)("scan");
  });
  return { sync, opened() { $("scan-show").checked = true; $("scan-result-box").classList.add("hidden"); sync(); } };
};
