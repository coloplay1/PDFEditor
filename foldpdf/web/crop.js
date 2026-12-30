/* The margins to cut off, seen on the page: a frame that can be pulled, a grid in millimetres and the place of the pointer. */
window.createCropTool = function ({ state, apiPost, toast, setLoading, followProgress, Editor, tabId, ranges, choice }) {
  const $ = (id) => document.getElementById(id);
  const SIDES = ["top", "right", "bottom", "left"];
  const NAMES = { top: "上", right: "右", bottom: "下", left: "左" };
  const LEAST = 13;  // Millimetres that have to remain, as the server asks for
  const input = (side) => $(`cr-${side}-mm`);
  const mm = (points) => points * 25.4 / 72;
  const tidy = (value) => String(Math.round(value * 10) / 10);
  const read = () => Object.fromEntries(SIDES.map((side) => [side, Math.max(0, Number(input(side).value) || 0)]));

  const layers = new Map();  // Page element -> { layer, page }
  const kept = new Map();  // What was set for a document while another one is on the screen
  let of = null, watch = null;
  const none = () => ({ top: 0, right: 0, bottom: 0, left: 0 });

  // Either all pages have the margins in the boxes, or each its own: [{ uid, width, height, margins }] in their order.
  // The boxes then show those of the page in use.
  let own = null, seen = null, inHand = "";

  const pageInUse = () => state.doc.pages.find((p) => p.uid === (inHand || state.currentUid)) || state.doc.pages[0];
  const marginsOf = (page) => (own ? own.find((row) => row.uid === page.uid)?.margins || none() : read());

  function fill(margins) {
    for (const side of SIDES) input(side).value = tidy(margins[side]);
  }

  // The same for all pages
  function setAll(margins) {
    own = null;
    fill(margins);
    place();
  }

  const reset = () => { seen = null; $("cr-crop-note").textContent = ""; setAll(none()); };

  // Pages that were moved, put in or taken out keep their own margins. Writing into the PDF gives all pages new names.
  function followPages() {
    if (!own) return;
    const pages = state.doc.pages, known = new Map(own.map((row) => [row.uid, row.margins]));
    const like = (row, page) => row && Math.abs(row.width - page.width) < 1 && Math.abs(row.height - page.height) < 1;
    const renamed = pages.length === own.length && !pages.some((page) => known.has(page.uid)) && pages.every((page, i) => like(own[i], page));
    if (!renamed && !pages.some((page) => known.has(page.uid))) return reset();
    own = pages.map((page, i) => ({ uid: page.uid, width: page.width, height: page.height, margins: (renamed ? own[i].margins : known.get(page.uid)) || none() }));
  }

  // The panel belongs to one document at a time.
  function followDocument() {
    const id = tabId() || "";
    if (id === of) return followPages();
    if (of !== null) kept.set(of, { margins: read(), own, seen, note: $("cr-crop-note").textContent });
    for (const other of kept.keys()) if (other && !state.tabs.some((tab) => tab.tab_id === other)) kept.delete(other);
    const changed = of !== null, before = kept.get(id);
    of = id;
    fill(before?.margins || none());
    own = before?.own || null;
    seen = before?.seen || null;
    $("cr-crop-note").textContent = before?.note || "";
    if (changed) $("cr-result-box").classList.add("hidden");
    followPages();
  }

  const shown = () => state.centerView === "reader" && state.doc.has_document && Boolean($("cr-crop-panel").offsetParent);

  // The pages the margins are for. Null while the page numbers make no sense yet.
  function chosen() {
    const scope = $("cr-crop-scope").value, total = state.doc.pages.length;
    if (scope === "all") return () => true;
    if (scope === "current") return (page) => page.uid === state.currentUid;
    const wanted = new Set();
    for (const part of $("cr-crop-ranges").value.split(/[,，、\s]+/).filter(Boolean)) {
      const [, from, to] = part.match(/^(\d+)(?:[-–~](\d+))?$/) || [];
      if (!from) return () => false;
      for (let n = Number(from); n <= Math.min(total, Number(to || from)); n++) wanted.add(n);
    }
    return (page) => wanted.has(page.page_number);
  }

  // Both sides of a split are cropped with the same tool, so it looks the same on either.
  function followChoice() {
    for (const [id, value] of Object.entries(choice)) {
      if (id === "mode") {
        const radio = document.querySelector(`input[name="cr-mode"][value="${value}"]`);
        if (radio.checked) continue;
        radio.checked = true;
        radio.dispatchEvent(new Event("change", { bubbles: true }));
      } else if (id === "cr-lines") $(id).checked = value;
      else $(id).value = value;
    }
  }

  function sync() {
    followChoice();
    followDocument();
    watch?.disconnect();
    watch = null;
    const on = shown();
    document.body.classList.toggle("is-cropping", on);
    for (const [wrap, { layer }] of layers) {
      if (!on || !wrap.isConnected) {
        layer.remove();
        layers.delete(wrap);
      }
    }
    if (!on) return point(null);
    // Long documents get what belongs to a page when it comes near.
    watch = new IntersectionObserver((entries) => {
      for (const { isIntersecting, target } of entries) if (isIntersecting) cover(target);
      place();
    }, { root: $("reader-scroll"), rootMargin: "800px" });
    for (const wrap of $("reader-pages-stack").querySelectorAll(".preview-canvas-wrap")) watch.observe(wrap);
    place();
  }

  const el = (name, className, text = "") => Object.assign(document.createElement(name), { className, textContent: text });

  function cover(wrap) {
    if (layers.has(wrap)) return;
    const page = state.doc.pages.find((p) => p.uid === wrap.dataset.uid);
    if (!page) return;
    const layer = el("div", "crop-layer"), width = mm(page.width), height = mm(page.height);
    const grid = el("div", "crop-lines");
    grid.style.backgroundSize = [50, 50, 10, 10].map((step, i) => (i % 2 ? `100% ${step / height * 100}%` : `${step / width * 100}% 100%`)).join(", ");
    for (let at = 20; at < width - 5; at += 20) grid.append(Object.assign(el("span", "crop-mark is-across", String(at)), { style: `left:${at / width * 100}%` }));
    for (let at = 20; at < height - 5; at += 20) grid.append(Object.assign(el("span", "crop-mark is-down", String(at)), { style: `top:${at / height * 100}%` }));
    const shade = el("div", "crop-shade"), frame = el("div", "crop-frame");
    shade.append(el("i", ""));
    for (const grip of ["n", "e", "s", "w", "nw", "ne", "sw", "se"]) {
      const handle = el("div", "crop-grip");
      handle.dataset.grip = grip;
      handle.addEventListener("pointerdown", (ev) => pull(ev, wrap, page, grip));
      frame.append(handle);
    }
    for (const side of SIDES) {
      const label = el("span", "crop-size");
      label.dataset.side = side;
      frame.append(label);
    }
    layer.append(grid, shade, frame);
    wrap.append(layer);
    layers.set(wrap, { layer, page });
  }

  function place() {
    const wanted = chosen(), using = pageInUse();
    if (own && using && !SIDES.some((side) => input(side) === document.activeElement)) fill(marginsOf(using));
    $("cr-whose").textContent = own && using ? `第 ${using.page_number} 頁的邊距` : "";
    $("cr-own").hidden = !own;
    for (const [wrap, { layer, page }] of layers) {
      const margins = marginsOf(page);
      const width = mm(page.width), height = mm(page.height), used = wanted(page);
      layer.classList.toggle("is-left-out", !used);
      if (!used) continue;
      const wide = Math.max(0, width - margins.left - margins.right), tall = Math.max(0, height - margins.top - margins.bottom);
      layer.classList.toggle("is-too-much", wide < LEAST || tall < LEAST);
      const box = { left: `${margins.left / width * 100}%`, top: `${margins.top / height * 100}%`, width: `${wide / width * 100}%`, height: `${tall / height * 100}%` };
      for (const part of layer.querySelectorAll(".crop-frame, .crop-shade i")) Object.assign(part.style, box);
      for (const label of layer.querySelectorAll(".crop-size")) {
        const side = label.dataset.side, value = margins[side], across = side === "left" || side === "right";
        // Beside the frame, where it hides nothing that stays, as soon as there is room.
        label.classList.toggle("is-outside", across ? value / width * wrap.clientWidth > 92 : value / height * wrap.clientHeight > 28);
        label.textContent = value ? `${NAMES[label.dataset.side]} ${tidy(value)} mm` : "";
      }
    }
    document.body.classList.toggle("has-crop-lines", $("cr-lines").checked);
  }

  function pull(ev, wrap, page, grip) {
    if (ev.button !== 0) return;
    ev.preventDefault();
    ev.stopPropagation();
    const handle = ev.currentTarget, box = wrap.getBoundingClientRect(), from = marginsOf(page);
    inHand = page.uid;
    // The smallest of the pages sets the limit when all of them get the same margins.
    const wanted = chosen(), pages = own ? [page] : state.doc.pages.filter(wanted);
    const least = { width: Math.min(...pages.map((p) => mm(p.width))), height: Math.min(...pages.map((p) => mm(p.height))) };
    const perX = mm(page.width) / box.width, perY = mm(page.height) / box.height;
    handle.setPointerCapture(ev.pointerId);
    document.body.classList.add("is-crop-pulling");
    const move = (mv) => {
      const dx = (mv.clientX - ev.clientX) * perX, dy = (mv.clientY - ev.clientY) * perY, next = { ...from };
      const set = (side, value, room) => { next[side] = Math.round(Math.max(0, Math.min(room - LEAST, value)) * 2) / 2; };
      if (grip.includes("n")) set("top", from.top + dy, least.height - from.bottom);
      if (grip.includes("s")) set("bottom", from.bottom - dy, least.height - from.top);
      if (grip.includes("w")) set("left", from.left + dx, least.width - from.right);
      if (grip.includes("e")) set("right", from.right - dx, least.width - from.left);
      if (own) own.find((row) => row.uid === page.uid).margins = next;
      else fill(next);
      place();
      point(mv);
    };
    const stop = () => {
      document.body.classList.remove("is-crop-pulling");
      handle.removeEventListener("pointermove", move);
      for (const name of ["pointerup", "pointercancel"]) handle.removeEventListener(name, stop);
      state.currentUid = page.uid;  // The one that was pulled stays in the boxes.
      inHand = "";
      place();
    };
    handle.addEventListener("pointermove", move);
    for (const name of ["pointerup", "pointercancel"]) handle.addEventListener(name, stop);
  }

  // How far the pointer is from each side of the page, in the lower left corner
  function point(ev) {
    const wrap = ev && [...layers.keys()].find((other) => {
      const box = other.getBoundingClientRect();
      return ev.clientX >= box.left && ev.clientX <= box.right && ev.clientY >= box.top && ev.clientY <= box.bottom;
    });
    const line = $("status-pointer");
    line.textContent = "";
    if (!wrap) return;
    const box = wrap.getBoundingClientRect(), { page } = layers.get(wrap);
    const x = (ev.clientX - box.left) / box.width * mm(page.width), y = (ev.clientY - box.top) / box.height * mm(page.height);
    line.textContent = `滑鼠距離：上 ${y.toFixed(1)}　下 ${(mm(page.height) - y).toFixed(1)}　左 ${x.toFixed(1)}　右 ${(mm(page.width) - x).toFixed(1)} mm`;
  }

  // What was found, for each page or for all of them together
  function show() {
    const found = seen, apart = $("cr-fit").value === "each" && found.each.length > 1;
    if (apart) {
      const by = new Map(found.each.map((row) => [row.page, row]));
      own = state.doc.pages.map((page) => ({ uid: page.uid, width: page.width, height: page.height,
        margins: Object.fromEntries(SIDES.map((side) => [side, by.get(page.page_number)?.[side] || 0])) }));
      place();
    } else setAll(found);
    const nothing = (apart ? found.each : [found]).every((row) => SIDES.every((side) => !row[side]));
    $("cr-crop-note").textContent = nothing ? "內容已經貼近頁面邊緣，沒有可以裁掉的空白。"
      : `已檢查 ${found.pages} 頁${found.blank ? `（${found.blank} 頁空白，不裁切）` : ""}${found.bars ? "，掃描黑邊會一併裁掉" : ""}。${apart ? "裁切後各頁大小可能不同，拉動框線只會調整那一頁。" : `${nearest(found)}可以拉動頁面上的框線調整。`}`;
  }

  // All pages get the same margins, so one page can leave paper on the others. This says which.
  function nearest(found) {
    if (found.pages - found.blank < 2) return "";
    const by = new Map();
    for (const side of SIDES) by.set(found.nearest[side], [...(by.get(found.nearest[side]) || []), NAMES[side]]);
    return `每頁裁切相同，${[...by].map(([number, sides]) => `${sides.join("、")}以第 ${number} 頁`).join("，")}的內容為準。`;
  }

  async function detect() {
    if (!state.doc.has_document) return toast("請先開啟一份 PDF 文件。", "error");
    let wanted;
    try {
      wanted = ranges();
    } catch (err) {
      return toast(err.message, "error");
    }
    const tab = tabId(), id = crypto.randomUUID();
    setLoading(true, "正在偵測頁面的空白邊距…");
    const stop = followProgress(id, (done, pages) => `正在檢查第 ${Math.min(pages, Math.floor(done * pages) + 1)} / ${pages} 頁`, "取消偵測");
    try {
      const found = await apiPost("/api/doc/crop_margins", { ranges: wanted, keep_mm: Number($("cr-keep-mm").value) || 0, annotations: Editor.annotationPayload(), progress_id: id });
      if (tab !== tabId()) return;
      seen = found;
      show();
    } catch (err) {
      if (err.code === "CANCELLED") toast("已取消偵測。", "info");
      else toast(err.message || "偵測邊距失敗。", "error");
    } finally {
      stop();
      setLoading(false);
    }
  }

  $("btn-cr-detect").addEventListener("click", detect);
  $("cr-fit").addEventListener("change", () => {
    choice["cr-fit"] = $("cr-fit").value;
    try { localStorage.setItem("foldpdf.cropFit", $("cr-fit").value); } catch {}
    if (seen) show();
  });
  try { $("cr-fit").value = localStorage.getItem("foldpdf.cropFit") || "each"; } catch {}
  $("btn-cr-for-all").addEventListener("click", () => setAll(marginsOf(pageInUse())));
  for (const side of SIDES) {
    input(side).addEventListener("input", () => {
      const row = own?.find((other) => other.uid === pageInUse()?.uid);
      if (row) row.margins = read();
      place();
    });
  }
  for (const id of ["cr-crop-scope", "cr-crop-ranges"]) for (const name of ["input", "change"]) $(id).addEventListener(name, () => place());
  $("cr-keep-mm").addEventListener("change", (ev) => { choice["cr-keep-mm"] = ev.target.value; });
  document.querySelectorAll('input[name="cr-mode"]').forEach((radio) => radio.addEventListener("change", () => {
    choice.mode = radio.value;
    setTimeout(sync);
  }));  // Once the panel has changed
  try { $("cr-lines").checked = localStorage.getItem("foldpdf.cropLines") !== "off"; } catch {}
  $("cr-lines").addEventListener("change", (ev) => {
    choice["cr-lines"] = ev.target.checked;
    try { localStorage.setItem("foldpdf.cropLines", ev.target.checked ? "on" : "off"); } catch {}
    place();
  });
  $("reader-scroll").addEventListener("pointermove", (ev) => { if (layers.size) point(ev); });
  $("reader-scroll").addEventListener("pointerleave", () => point(null));

  // What to cut off, for the server
  function margins() {
    if (!own) return Object.fromEntries(SIDES.map((side) => [`${side}_mm`, read()[side]]));
    return { each: state.doc.pages.map((page) => ({ page: page.page_number, ...marginsOf(page) })).filter((row) => SIDES.some((side) => row[side])) };
  }

  return { sync, place, reset, setAll, margins };
};
