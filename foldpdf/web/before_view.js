/* FoldPDF – how the pages looked before a step, such as a compression: in place of the pages, or beside them.
   Only pictures are shown. The document, its history, saving and printing stay as they are. */
"use strict";

window.createBeforeView = function createBeforeView({ state, inSplit, tabId, pageUrl, toast, setZoom, onEnd }) {
  const $ = (id) => document.getElementById(id);
  const body = $("reader-split-body"), pane = $("before-pane"), list = $("before-scroll"), reader = $("reader-scroll");
  let shown = null;  // { tab, step, look: "cover" or "beside", drawer, before, after }
  let watch = null;

  // The step before is known, and nothing else was done since.
  const possible = (step) => state.doc.has_document && state.doc.step === step &&
    (state.doc.history || []).some((entry) => entry.step === step && entry.index > 0);
  // Beside the pages it has its own button to end it, so the panel may be closed for more room.
  const fits = () => shown.tab === tabId() && possible(shown.step) && state.centerView === "reader" &&
    (shown.look === "beside" ? !inSplit() : state.activeDrawer === shown.drawer);

  function end({ redraw = true } = {}) {
    if (!shown) return;
    const { look } = shown;
    shown = null;
    watch?.disconnect();
    watch = null;
    document.querySelectorAll(".before-view").forEach((el) => el.remove());
    list.replaceChildren();
    body.classList.remove("is-beside");
    pane.hidden = $("beside-bar").hidden = true;
    onEnd(look === "beside" && redraw);
  }

  function start(step, look, { before, after, size = "" }) {
    end({ redraw: false });
    if (!possible(step) || (look === "beside" && inSplit())) return false;
    shown = { tab: tabId(), step, look, drawer: state.activeDrawer, before, after };
    if (look === "beside") {
      body.classList.add("is-beside");
      pane.hidden = $("beside-bar").hidden = false;
      list.style.marginTop = "";
      $("before-name").textContent = before;
      $("before-size").textContent = size && `檔案大小 ${size}`;
      $("beside-name").textContent = after;
    } else sync();
    return Boolean(shown);
  }

  function failed() {
    if (!shown) return;
    toast(`無法顯示${shown.before}的內容。`, "error");
    end();
  }

  // Called whenever the pages on screen, their size, the document or the panel may have changed.
  function sync() {
    if (!shown) return;
    if (!fits()) return end({ redraw: state.centerView === "reader" });
    if (shown.look === "beside") drawBeside();
    else drawCovers();
  }

  function drawCovers() {
    const pages = new Map(state.doc.pages.map((page) => [page.uid, page]));
    for (const item of document.querySelectorAll("#reader-pages-stack .reader-page-item")) {
      const page = pages.get(item.dataset.uid), wrap = item.querySelector(".preview-canvas-wrap");
      if (!page || !wrap) continue;
      const scale = Math.min(3, Math.max(0.5, Math.ceil((wrap.clientWidth * window.devicePixelRatio / page.width) * 4) / 4));
      const source = `${pageUrl(page.uid, scale, page.rotation)}&before=${shown.step}`;
      let cover = wrap.querySelector(".before-view");
      if (cover?.dataset.source === source) continue;
      if (!cover) {
        cover = document.createElement("div");
        cover.className = "scan-preview before-view";
        cover.append(new Image(), document.createElement("span"));
        cover.firstChild.loading = "lazy";  // Long documents
        cover.firstChild.alt = cover.lastChild.textContent = shown.before;
        cover.firstChild.onerror = () => { if (cover.isConnected) failed(); };
        wrap.append(cover);
      }
      cover.dataset.source = source;
      cover.firstChild.src = source;
    }
  }

  // The same sheets in the same sizes, so both lists scroll alike.
  function drawBeside() {
    const pages = $("reader-pages-stack"), items = [...pages.querySelectorAll(".reader-page-item")];
    const wanted = items.map((item) => {
      const wrap = item.querySelector(".preview-canvas-wrap");
      return { width: wrap.style.width, height: wrap.style.height, text: item.querySelector(".reader-page-caption").textContent,
        source: `${wrap.querySelector("img").dataset.src}&before=${shown.step}` };
    });
    const key = pages.className + JSON.stringify(wanted);
    if (list.firstChild?.dataset.key !== key) {
      const stack = document.createElement("div");
      stack.className = pages.className;
      stack.dataset.key = key;
      watch?.disconnect();
      watch = new IntersectionObserver((entries) => {
        for (const { target, isIntersecting } of entries) {
          const image = target.querySelector("img");
          if (!isIntersecting) image.removeAttribute("src");  // Long documents
          else if (!image.getAttribute("src")) image.src = image.dataset.src;
        }
      }, { root: list, rootMargin: "600px 0px" });
      for (const { width, height, text, source } of wanted) {
        const item = document.createElement("div"), sheet = document.createElement("div"), image = new Image(), caption = document.createElement("div");
        item.className = "before-item";
        sheet.className = "before-sheet";
        Object.assign(sheet.style, { width, height });
        image.alt = `${shown.before}，${text}`;
        image.dataset.src = source;
        image.onerror = () => { if (image.isConnected && image.getAttribute("src")) failed(); };
        caption.className = "reader-page-caption";
        caption.textContent = text;
        sheet.append(image);
        item.append(sheet, caption);
        stack.append(item);
        watch.observe(item);
      }
      list.replaceChildren(stack);
    }
    follow(reader, list);
  }

  // Rows that come and go above the pages, such as the tools of a narrow half, leave the same room here.
  new ResizeObserver(() => {
    if (shown?.look !== "beside") return;
    list.style.marginTop = `${Math.max(0, reader.offsetTop - $("beside-bar").offsetHeight)}px`;
    follow(reader, list);
  }).observe(reader);

  // Each of the two follows the other. What is there already does not move again, so they do not chase each other.
  function follow(from, to) {
    if (shown?.look !== "beside") return;
    for (const at of ["scrollTop", "scrollLeft"]) if (Math.abs(to[at] - from[at]) >= 1) to[at] = from[at];
  }
  let ledAt = 0;  // The pages of the document lead, except for the moments in which the other list is scrolled by hand.
  const listLeads = () => performance.now() - ledAt < 400;
  for (const type of ["wheel", "pointerdown", "keydown"]) list.addEventListener(type, () => { ledAt = performance.now(); }, { passive: true });
  list.addEventListener("scroll", () => {
    if (!listLeads()) return;
    ledAt = performance.now();
    follow(list, reader);
  }, { passive: true });
  for (const type of ["wheel", "pointerdown", "keydown"]) reader.addEventListener(type, () => { ledAt = 0; }, { passive: true, capture: true });
  reader.addEventListener("scroll", () => { if (!listLeads()) follow(reader, list); }, { passive: true });
  list.addEventListener("wheel", (ev) => {
    if (!ev.ctrlKey) return;
    ev.preventDefault();
    ledAt = 0;
    setZoom(ev.deltaY < 0 ? "in" : "out");
  }, { passive: false });
  $("btn-beside-end").addEventListener("click", () => end());

  return { start, end, sync, possible, look: () => shown?.look || "", step: () => shown?.step };
};
