/* Read-only document search and text selection. No annotation or redaction state. */
window.createReaderTools = function ({ state, apiGet, apiPost, setCenterView, setActivePageIndicator }) {
  const $ = id => document.getElementById(id);
  const bar = $("find-bar"), input = $("find-query"), stack = $("reader-pages-stack");
  const scans = new Map(), byPage = new Map();
  let key, timer, truncated, serial = 0, hits = [], current = -1, busy = false;
  const percent = n => n * 100 + "%";

  function unload(wrap) {
    const layer = wrap.querySelector(".reader-text");
    if (layer && !window.getSelection()?.containsNode(layer, true)) layer.remove();
    wrap.querySelectorAll(".find-hit").forEach(el => el.remove());
  }

  async function load(wrap) {
    const uid = wrap.dataset.uid;
    if (!uid || wrap.querySelector(".reader-text")) return;
    const layer = document.createElement("div");
    layer.className = "reader-text";
    wrap.append(layer);
    try {
      const data = scans.get(uid) || await apiGet("/api/doc/page/" + encodeURIComponent(uid) + "/reader_text");
      if (!layer.isConnected) return;
      const w = parseFloat(wrap.style.width), h = parseFloat(wrap.style.height);
      const rotate = data.rotation;
      const width = rotate % 180 ? h : w, height = rotate % 180 ? w : h;
      Object.assign(layer.style, {
        width: width + "px", height: height + "px", right: "auto", bottom: "auto",
        left: rotate === 90 || rotate === 180 ? "100%" : "0",
        top: rotate >= 180 ? "100%" : "0", transform: "rotate(" + rotate + "deg)",
      });
      const lines = data.blocks.map(b => {
        const el = document.createElement("span");
        el.textContent = b.text;
        Object.assign(el.style, { left: percent(b.nx), top: percent(b.ny), fontSize: b.nh * height + "px" });
        layer.append(el);
        return el;
      });
      const widths = lines.map(el => el.offsetWidth);
      lines.forEach((el, i) => {
        el.style.transform = "scaleX(" + (data.blocks[i].nw * width / (widths[i] || 1)) + ")";
      });
    } catch {
      // A damaged text layer or a tab change must not prevent viewing the image.
      layer.remove();
    }
  }

  function paint(wrap) {
    wrap.querySelectorAll(".find-hit").forEach(el => el.remove());
    for (const i of byPage.get(wrap.dataset.uid) || []) {
      const hit = hits[i], mark = document.createElement("div");
      mark.className = "find-hit" + (i === current ? " current" : "");
      Object.assign(mark.style, { left: percent(hit.nx), top: percent(hit.ny),
        width: percent(hit.nw), height: percent(hit.nh) });
      wrap.append(mark);
    }
  }

  function status(message) {
    $("find-count").textContent = message;
    $("find-prev").disabled = $("find-next").disabled = !hits.length;
    $("find-hint").classList.toggle("hidden", message !== "找不到文字");
  }

  function reset() {
    clearTimeout(timer);
    serial++;
    hits = [];
    byPage.clear();
    current = -1;
    stack.querySelectorAll(".find-hit").forEach(el => el.remove());
    status("");
  }

  function close() {
    reset();
    bar.classList.add("hidden");
    input.value = "";
  }

  function sync() {
    const next = state.activeTabId + "/" + state.doc.revision;
    $("btn-find").disabled = !state.doc.has_document;
    if (key !== next) {
      close();
      scans.clear();
      key = next;
    }
  }

  function move(step) {
    if (!hits.length) return;
    current = (current + step + hits.length) % hits.length;
    status((current + 1) + " / " + hits.length + (truncated ? "+，請縮小搜尋範圍" : ""));
    const idx = hits[current].page_index;
    const wrap = stack.children[idx]?.querySelector(".preview-canvas-wrap");
    if (!wrap) return;
    stack.querySelector(".find-hit.current")?.classList.remove("current");
    paint(wrap);
    state.suppressScrollSyncUntil = Date.now() + 250;
    setActivePageIndicator(state.doc.pages[idx].uid);
    wrap.querySelector(".current")?.scrollIntoView({ block: "center", inline: "nearest" });
  }

  function addScanResults(query) {
    const needle = query.toLowerCase();
    state.doc.pages.forEach((page, page_index) => {
      for (const b of scans.get(page.uid)?.blocks || []) {
        const text = b.text.toLowerCase();
        for (let i = text.indexOf(needle); i >= 0; i = text.indexOf(needle, i + needle.length)) {
          hits.push({ page_index, nx: b.nx + i * b.nw / text.length, ny: b.ny,
            nw: b.nw * needle.length / text.length, nh: b.nh });
        }
      }
    });
    hits.sort((a, b) => a.page_index - b.page_index);
  }

  async function find(backwards = false) {
    reset();
    const query = input.value.trim(), request = serial;
    if (!query) return;
    status("搜尋中…");
    // Coalesce keystrokes while a long document is being searched.
    if (busy) {
      timer = setTimeout(() => find(backwards), 150);
      return;
    }
    busy = true;
    try {
      const result = await apiPost("/api/doc/find", {
        query, expected_tab_id: state.activeTabId, revision: state.doc.revision,
      });
      if (request !== serial) return;
      truncated = result.truncated;
      hits = result.matches;
      addScanResults(query);
      if (!hits.length) return status("找不到文字");
      hits.forEach((hit, i) => {
        const uid = state.doc.pages[hit.page_index].uid;
        if (!byPage.has(uid)) byPage.set(uid, []);
        byPage.get(uid).push(i);
      });
      stack.querySelectorAll("img[data-loaded]").forEach(img => paint(img.parentElement));
      if (backwards) current = 0;
      move(backwards ? -1 : 1);
    } catch {
      if (request === serial) status("搜尋失敗，請重試");
    } finally {
      busy = false;
    }
  }

  function show() {
    if (state.centerView !== "reader") setCenterView("reader");
    bar.classList.remove("hidden");
    input.focus();
    input.select();
  }

  function handleKey(ev) {
    if (ev.isComposing || !state.doc.has_document) return false;
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "f") show();
    else if (ev.key === "F3" && (bar.classList.contains("hidden") || state.centerView !== "reader")) show();
    else if (bar.classList.contains("hidden") || state.centerView !== "reader") return false;
    else if (ev.key === "Escape" && !document.querySelector(".modal-backdrop:not(.hidden)")) close();
    else if (ev.key === "F3" || (ev.target === input && ev.key === "Enter")) {
      if (hits.length) move(ev.shiftKey ? -1 : 1);
      else find(ev.shiftKey);
    } else return false;
    ev.preventDefault();
    return true;
  }

  window.addEventListener("foldpdf-ocr-lines", ({ detail: { uid, blocks } }) => {
    const idx = state.doc.pages.findIndex(p => p.uid === uid);
    if (idx < 0) return;
    scans.set(uid, { blocks, rotation: 0 });
    const wrap = stack.children[idx]?.querySelector(".preview-canvas-wrap");
    if (wrap?.querySelector("img[data-loaded]")) {
      wrap.querySelector(".reader-text")?.remove();
      load(wrap);
    }
    if (input.value) find();
  });

  $("btn-find").onclick = show;
  $("find-close").onclick = close;
  $("find-next").onclick = () => move(1);
  $("find-prev").onclick = () => move(-1);
  input.oninput = () => {
    reset();
    if (input.value.trim()) timer = setTimeout(find, 300);
  };
  return { sync, load, unload, paint, handleKey };
};
