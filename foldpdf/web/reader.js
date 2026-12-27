/* Read-only search and selection, with explicit, undoable replacements via the editor. */
window.createReaderTools = function ({ state, Editor, apiGet, apiPost, toast, setCenterView, setActivePageIndicator }) {
  const $ = id => document.getElementById(id);
  const bar = $("find-bar"), input = $("find-query"), stack = $("reader-pages-stack");
  const scans = new Map(), byPage = new Map();
  const panel = $("replace-panel"), value = $("replace-value"), preview = $("replace-preview");
  const replacing = () => !panel.classList.contains("hidden");
  let key, timer, truncated, serial = 0, hits = [], current = -1, busy = false;
  let result = null;  // The word that was just replaced, for as long as it is being looked at
  const percent = n => n * 100 + "%";

  // Letters differ in width. Where the PDF does not tell, as for recognised or edited text, a font does.
  const ruler = document.createElement("canvas").getContext("2d");
  function span(text, start, end, { bold, italic } = {}) {
    ruler.font = (italic ? "italic " : "") + (bold ? "bold " : "") + '100px "Noto Sans TC", "Microsoft JhengHei", "Segoe UI", Arial, sans-serif';
    const total = ruler.measureText(text).width || 1;
    return [start, end].map(i => ruler.measureText(text.slice(0, i)).width / total);
  }

  function textLayerEnabled() {
    return state.advanced?.readerTextLayer !== false;
  }

  function unload(wrap) {
    const layer = wrap.querySelector(".reader-text");
    if (layer && !window.getSelection()?.containsNode(layer, true)) layer.remove();
    wrap.querySelectorAll(".find-hit").forEach(el => el.remove());
  }

  function setTextLayerEnabled(enabled) {
    if (!enabled) {
      stack.querySelectorAll(".reader-text").forEach(el => el.remove());
      return;
    }
    stack.querySelectorAll(".preview-canvas-wrap").forEach(wrap => {
      const img = wrap.querySelector(":scope > img");
      if (img?.dataset.loaded && !wrap.querySelector(".reader-text")) {
        load(wrap);
      }
    });
  }

  async function load(wrap) {
    if (!textLayerEnabled()) return;
    const uid = wrap.dataset.uid;
    if (!uid || wrap.querySelector(".reader-text")) return;
    const layer = document.createElement("div");
    layer.className = "reader-text";
    wrap.append(layer);
    try {
      const data = scans.get(uid) || await apiGet("/api/doc/page/" + encodeURIComponent(uid) + "/reader_text");
      if (!layer.isConnected || !textLayerEnabled()) {
        layer.remove();
        return;
      }
      const w = parseFloat(wrap.style.width), h = parseFloat(wrap.style.height);
      const rotate = data.rotation;
      layer.source = data;
      const width = rotate % 180 ? h : w, height = rotate % 180 ? w : h;
      Object.assign(layer.style, {
        width: width + "px", height: height + "px", right: "auto", bottom: "auto",
        left: rotate === 90 || rotate === 180 ? "100%" : "0",
        top: rotate >= 180 ? "100%" : "0", transform: "rotate(" + rotate + "deg)",
      });
      const pageH = Number(data.page_height) || 0;
      const segRefs = [];
      const fallbackLines = [];
      // Text is selected in this order, so a selection stays within its block.
      const inOrder = window.readingOrder.blocks(data.blocks, data.boxes, height / width).flat().flatMap((row) => row.lines);
      inOrder.forEach(b => {
        const el = document.createElement("span");
        const boxH = b.nh * height;
        const trueFontPx = pageH > 0 && b.font_size > 0 ? (b.font_size / pageH) * height : boxH;
        const fontPx = Math.max(4, Math.min(boxH, trueFontPx));
        const lineH = Math.max(fontPx * 1.12, Math.min(boxH, fontPx * 1.2));
        let topPx = b.ny * height;
        if (typeof b.baseline === "number" && b.baseline > 0) {
          const baselinePx = (b.ny + b.baseline) * height;
          const idealTop = baselinePx - fontPx * 0.88;
          topPx = Math.max(b.ny * height, Math.min(idealTop, (b.ny + b.nh) * height - fontPx * 0.82));
        }
        const segs = Array.isArray(b.segs) && b.segs.length ? b.segs : null;
        if (segs) {
          el.className = "reader-line";
          Object.assign(el.style, {
            left: (b.nx * width) + "px",
            top: topPx + "px",
            width: (b.nw * width) + "px",
            height: lineH + "px",
            fontSize: fontPx + "px",
            lineHeight: lineH + "px",
          });
          segs.forEach(([segText, sx, sw]) => {
            const node = document.createElement("i");
            node.className = "rseg";
            node.textContent = segText;
            node.style.left = ((sx - b.nx) * width) + "px";
            el.append(node);
            segRefs.push({ node, targetW: Math.max(0.5, sw * width) });
          });
        } else {
          el.textContent = b.text;
          Object.assign(el.style, {
            left: (b.nx * width) + "px",
            top: topPx + "px",
            height: lineH + "px",
            fontSize: fontPx + "px",
            lineHeight: lineH + "px",
          });
          fallbackLines.push({ el, targetW: b.nw * width });
        }
        el.line = b;  // For reading a selection aloud
        layer.append(el);
      });
      const segWidths = segRefs.map(s => s.node.offsetWidth);
      segRefs.forEach((s, i) => {
        const w0 = segWidths[i] || 1;
        s.node.style.transform = `scaleX(${s.targetW / w0})`;
      });
      const fbWidths = fallbackLines.map(f => f.el.offsetWidth);
      fallbackLines.forEach((f, i) => {
        f.el.style.transform = `scaleX(${f.targetW / (fbWidths[i] || 1)})`;
      });
    } catch {
      // A damaged text layer or a tab change must not prevent viewing the image.
      layer.remove();
    }
  }

  // An edited line on the screen shows exactly where its letters are, with its own font, size and alignment.
  function placeOnEdit(wrap, mark, hit, drafts) {
    const id = drafts.get(hit.line?.key);
    const line = id && wrap.querySelector(`.source-edit[data-id="${CSS.escape(id)}"]:not(.as-saved) .line-preview`);
    const text = line?.firstChild;
    if (!text || text.data !== hit.line.before) return;
    const range = document.createRange(), page = wrap.getBoundingClientRect();
    range.setStart(text, hit.start);
    range.setEnd(text, hit.end);
    const box = range.getBoundingClientRect();
    if (!box.width || !page.width) return;
    const inner = page.width * wrap.clientWidth / (wrap.offsetWidth || 1);
    mark.style.left = percent((box.left - page.left - wrap.clientLeft) / inner);
    mark.style.width = percent(box.width / inner);
  }

  function paint(wrap) {
    wrap.querySelectorAll(".find-hit").forEach(el => el.remove());
    const marks = [];
    const mine = (byPage.get(wrap.dataset.uid) || []).map(i => [hits[i], !result && i === current ? " current" : ""]);
    if (result?.line.uid === wrap.dataset.uid && result.end > result.start) mine.push([result, " replace-done"]);
    const drafts = new Map(replacing() ? Editor.editedLines().map(d => [d.sourceBlockKey, d.id]) : []);
    for (const [hit, look] of mine) {
      const mark = document.createElement("div");
      mark.className = "find-hit" + (hit.line ? " replace-hit" : "") + look;
      Object.assign(mark.style, { left: percent(hit.nx), top: percent(hit.ny),
        width: percent(hit.nw), height: percent(hit.nh) });
      if (drafts.has(hit.line?.key)) marks.push([mark, hit]);
      wrap.append(mark);
    }
    if (!marks.length) return;
    // A long replacement is squeezed into its line one frame later, and again once its font has loaded.
    const place = () => marks.forEach(([mark, hit]) => mark.isConnected && placeOnEdit(wrap, mark, hit, drafts));
    place();
    requestAnimationFrame(() => requestAnimationFrame(place));
    document.fonts.ready.then(() => requestAnimationFrame(place));
  }

  function status(message) {
    $("find-count").textContent = message;
    $("replace-one").disabled = !hits.length;
    $("replace-one").textContent = result && hits.length ? "下一筆" : "取代這筆";
    $("replace-all").disabled = !hits.length || !!truncated;
    showPreview();
    $("find-prev").disabled = $("find-next").disabled = !hits.length;
    $("find-hint").textContent = replacing() ? "找不到可取代的文字。掃描頁請先辨識，旋轉頁請先轉正。" :
      "掃描頁請先用「改字 → 辨識本頁文字」或執行整份 OCR。";
    $("find-hint").classList.toggle("hidden", message !== "找不到文字");
  }

  function reset() {
    clearTimeout(timer);
    serial++;
    hits = [];
    result = null;
    byPage.clear();
    current = -1;
    stack.querySelectorAll(".find-hit").forEach(el => el.remove());
    status("");
  }

  function close() {
    reset();
    bar.classList.add("hidden");
    input.value = "";
    value.value = "";
    panel.classList.add("hidden");
    $("find-replace").setAttribute("aria-expanded", "false");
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
    if (result) {
      // The current match is already the one behind the word that was replaced.
      result = null;
      stack.querySelector(".find-hit.replace-done")?.remove();
      step = Math.min(step, 0);
    }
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
        // Lower case can have another length in a few languages.
        const shown = text.length === b.text.length ? b.text : text;
        for (let i = text.indexOf(needle); i >= 0; i = text.indexOf(needle, i + needle.length)) {
          const [from, to] = span(shown, i, i + needle.length, b);
          hits.push({ page_index, nx: b.nx + from * b.nw, ny: b.ny, nw: (to - from) * b.nw, nh: b.nh });
        }
      }
    });
    hits.sort((a, b) => a.page_index - b.page_index);
  }

  function setReplaceMode(open) {
    panel.classList.toggle("hidden", !open);
    $("find-replace").setAttribute("aria-expanded", String(open));
    reset();
    if (input.value.trim()) find();
  }

  function showPreview() {
    preview.replaceChildren();
    const hit = result || hits[current];
    if (!hit?.line) return;
    if (result) {
      const { before, page_index } = hit.line, now = document.createElement("strong");
      now.textContent = before.slice(hit.start, hit.end) || "（已清除）";
      preview.append("第 " + (page_index + 1) + " 頁　", before.slice(Math.max(0, hit.start - 15), hit.start),
        now, before.slice(hit.end, hit.end + 15));
      return;
    }
    const { before, page_index } = hit.line;
    const mark = document.createElement("mark"), replacement = document.createElement("strong");
    mark.textContent = before.slice(hit.start, hit.end);
    replacement.textContent = value.value || "（清除）";
    preview.append("第 " + (page_index + 1) + " 頁　", before.slice(Math.max(0, hit.start - 15), hit.start),
      mark, before.slice(hit.end, hit.end + 15), "  →  ", replacement);
  }

  function positionHit(hit) {
    const { block, before, key } = hit.line;
    const edges = Editor.lineEdges(key, before) || hit.line.edges;
    if (edges?.length === before.length && hit.end > hit.start) {
      hit.nx = edges[hit.start][0];
      hit.nw = edges[hit.end - 1][1] - hit.nx;
    } else {
      const width = block.line_width || block.nw;
      const [from, to] = span(before, hit.start, hit.end, block);
      hit.nx = block.nx + from * width;
      hit.nw = (to - from) * width;
    }
    hit.ny = block.ny;
    hit.nh = block.line_height || block.nh;
    return hit;
  }

  function editableHits(blocks, query) {
    const lines = new Map();
    function add({ edges, ...block }, page_index) {
      const uid = state.doc.pages[page_index].uid, key = uid + "::" + block.id;
      lines.set(key, { key, uid, block, edges, page_index, before: block.text });
    }
    for (const block of blocks) add(block, block.page_index);
    state.doc.pages.forEach((page, i) => {
      for (const block of scans.get(page.uid)?.blocks || []) add(block, i);
    });
    for (const draft of Editor.editedLines()) {
      const page = state.doc.pages[draft.page_index];
      if (!page || !draft.sourceBlockKey.startsWith(page.uid + "::")) continue;
      add({ ...draft, id: draft.sourceBlockKey.split("::")[1] }, draft.page_index);
    }
    const literal = query.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&");
    const pattern = new RegExp(literal, "giu");
    const results = [];
    const sorted = [...lines.values()].sort((a, b) =>
      a.page_index - b.page_index || a.block.ny - b.block.ny || a.block.nx - b.block.nx);
    for (const line of sorted) {
      for (const match of line.before.matchAll(pattern)) {
        if (results.length >= 10000) {
          truncated = true;
          return results;
        }
        results.push(positionHit({ line, page_index: line.page_index, start: match.index,
          end: match.index + match[0].length }));
      }
    }
    return results;
  }

  // stay: show the word that was replaced, before going on
  function displayHits(index, stay = false) {
    byPage.clear();
    stack.querySelectorAll(".find-hit").forEach(el => el.remove());
    hits.forEach((hit, i) => {
      const uid = state.doc.pages[hit.page_index].uid;
      if (!byPage.has(uid)) byPage.set(uid, []);
      byPage.get(uid).push(i);
    });
    current = index;
    stack.querySelectorAll("img[data-loaded]").forEach(img => paint(img.parentElement));
    if (stay) status(hits.length ? "已取代，剩 " + hits.length + " 筆" : "已取代 1 筆");
    else move(0);
  }

  async function replace(all) {
    if (!replacing() || !hits.length || (all && truncated)) return;
    if (result && !all) return move(1);
    const text = value.value, selected = all ? hits : [hits[current]];
    if (all || !text) {
      const ok = await window.foldpdfConfirm(
        "確定要" + (text ? "取代" : "清除") + "這 " + selected.length +
          " 筆文字嗎？可用 Ctrl+Z 復原。原文仍可能被搜尋或複製。",
        { title: text ? "確認取代文字" : "確認清除文字", okText: text ? "確定取代" : "確定清除" },
      );
      if (!ok) return;
    }
    const changes = new Map();
    let count = 0;
    // Walk backwards so multiple hits on one line keep their original offsets.
    for (let i = selected.length - 1; i >= 0; --i) {
      const { line, start, end } = selected[i];
      if (line.before.slice(start, end) === text) continue;
      const change = changes.get(line.key) || { ...line, after: line.before };
      change.after = change.after.slice(0, start) + text + change.after.slice(end);
      changes.set(line.key, change);
      count++;
    }
    if (!count) return toast("取代文字與原文相同。");
    try { Editor.replaceLines([...changes.values()], count); }
    catch (err) { toast(err.message, "error"); find(); return; }
    if (all) {
      reset();
      status("已取代 " + count + " 筆");
      return;
    }
    const [done] = hits.splice(current, 1);
    done.index = current;
    done.line.before = changes.get(done.line.key).after;
    done.line.edges = null;  // They belonged to the old text.
    const delta = text.length - (done.end - done.start);
    for (const hit of hits) {
      if (hit.line !== done.line) continue;
      if (hit.start >= done.end) { hit.start += delta; hit.end += delta; }
      positionHit(hit);
    }
    done.end = done.start + text.length;
    result = positionHit(done);
    displayHits(hits.length ? current % hits.length : -1, true);
  }

  // at: the match to go to, when it is not the first or the last
  async function find(backwards = false, at = 0) {
    reset();
    const query = input.value.trim(), request = serial;
    if (!query) return;
    status("搜尋中…");
    // Coalesce keystrokes while a long document is being searched.
    if (busy) {
      timer = setTimeout(() => find(backwards, at), 150);
      return;
    }
    busy = true;
    try {
      const found = await apiPost("/api/doc/find", {
        query, editable_lines: replacing(), expected_tab_id: state.activeTabId, revision: state.doc.revision,
      });
      if (request !== serial) return;
      truncated = found.truncated;
      if (replacing()) hits = editableHits(found.matches, query);
      else {
        hits = found.matches;
        addScanResults(query);
      }
      if (!hits.length) return status("找不到文字");
      displayHits(backwards ? hits.length - 1 : Math.max(0, Math.min(at, hits.length - 1)));
    } catch {
      if (request === serial) status("搜尋失敗，請重試");
    } finally {
      busy = false;
    }
  }

  function show(withReplace = false) {
    if (state.centerView !== "reader") setCenterView("reader");
    bar.classList.remove("hidden");
    if (replacing() !== withReplace) setReplaceMode(withReplace);
    input.focus();
    input.select();
  }

  function handleKey(ev) {
    if (ev.isComposing || !state.doc.has_document) return false;
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "h") show(true);
    else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "f") show();
    else if (ev.target === value && ev.key === "Enter") replace(false);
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

  // A changed line has its final letters now, so the marks of the other hits in it move there.
  stack.addEventListener("lines-shown", ({ target }) => {
    const wrap = target.closest(".preview-canvas-wrap");
    if (!wrap || !replacing()) return;
    for (const i of byPage.get(wrap.dataset.uid) || []) if (hits[i]?.line) positionHit(hits[i]);
    if (result?.line.uid === wrap.dataset.uid) positionHit(result);
    paint(wrap);
  });
  window.addEventListener("foldpdf-history", () => {
    // Undoing brings the same match back, not the first one of the document.
    if (replacing() && input.value.trim()) find(false, result ? result.index : current);
  });
  $("find-replace").onclick = () => {
    setReplaceMode(!replacing());
    (replacing() && input.value ? value : input).focus();
  };
  value.oninput = showPreview;
  $("replace-one").onclick = () => replace(false);
  $("replace-all").onclick = () => replace(true);
  $("btn-find").onclick = () => show();
  $("find-close").onclick = close;
  $("find-next").onclick = () => move(1);
  $("find-prev").onclick = () => move(-1);
  input.oninput = () => {
    reset();
    if (input.value.trim()) timer = setTimeout(() => find(), 300);
  };
  const pageText = async (uid) => scans.get(uid) || apiGet("/api/doc/page/" + encodeURIComponent(uid) + "/reader_text");
  // Whether the page shows a picture there. Yes when that is not known.
  function pictureAt(wrap, nx, ny) {
    const source = wrap.querySelector(".reader-text")?.source;
    if (!source?.pictures) return true;
    for (let turn = source.rotation; turn > 0; turn -= 90) [nx, ny] = [ny, 1 - nx];
    return source.pictures.some(([x0, y0, x1, y1]) => nx >= x0 && nx <= x1 && ny >= y0 && ny <= y1);
  }
  return { pageText, pictureAt, sync, load, unload, paint, handleKey, setTextLayerEnabled };
};
