/* Batch preview owns no editor tabs. Only the selected page is kept at full resolution. */
window.createBatchPreview = function ({ BOOT, state, bState, collectOperationOptions, getEnabledOperations, appendWatermarkLayer, syncBatchWatermarkReadouts }) {
  const $ = id => document.getElementById(id);
  const viewport = $("batch-viewport"), sheet = $("batch-sheet"), image = $("batch-page-image");
  const layers = $("batch-layers"), message = $("batch-message"), hint = $("batch-hint");
  const resultButton = document.querySelector('[data-batch-mode="result"]');
  const pages = new Map();
  let item = null, page = 1, zoom = 1, mode = "preview", size = null;
  let request = null, url = "", resultJob = "", frame = 0;

  const thumbnails = new IntersectionObserver(entries => {
    for (const entry of entries) {
      const img = entry.target;
      if (entry.isIntersecting && img.isConnected && state.centerView === "batch") {
        img.src = "/api/batch/preview?" + new URLSearchParams({ id: img.dataset.id, thumb: 1, token: BOOT.token });
      } else img.removeAttribute("src");
    }
  }, { root: $("batch-file-scroll"), rootMargin: "80px" });

  function release() {
    request?.abort();
    request = null;
    if (url) URL.revokeObjectURL(url);
    url = "";
    size = null;
    sheet.classList.add("hidden");
    image.removeAttribute("src");
    layers.replaceChildren();
    hint.textContent = "";
  }

  // The bar shows the document as if its pages stood below each other. Dragging it turns to the page at that place.
  const bar = $("batch-scroll");
  let barAt = 0, barMoved = 0, dragTimer = 0, tall = 1, wantedTop = null;

  function syncBar() {
    const seen = viewport.clientHeight;
    // While a page loads, the next one is expected to be as tall as the last.
    if (size) tall = Math.max(1, viewport.scrollHeight / Math.max(1, seen));
    const one = seen * tall, count = item?.page_count || 0;
    bar.firstElementChild.style.height = Math.round(count ? one * count : 0) + "px";
    if (performance.now() - barMoved < 400) return;  // It is being dragged and must not jump back.
    barAt = Math.round((page - 1) * one + (size ? viewport.scrollTop : 0));
    bar.scrollTop = barAt;
  }

  bar.addEventListener("scroll", () => {
    if (!item?.page_count || Math.abs(bar.scrollTop - barAt) < 2) return;
    barAt = bar.scrollTop;
    barMoved = performance.now();
    const seen = viewport.clientHeight, one = seen * tall, inner = one - seen;
    let target = Math.min(item.page_count, Math.floor(barAt / one) + 1), top = barAt - (target - 1) * one;
    // Between two pages the nearer one is shown.
    if (top - inner > seen / 2 && target < item.page_count) [target, top] = [target + 1, 0];
    top = Math.min(top, inner);
    if (target === page && size) {
      viewport.scrollTop = top;
      return;
    }
    wantedTop = top;
    if (target !== page) go(target, false, 90);
    clearTimeout(dragTimer);
    dragTimer = setTimeout(syncBar, 450);
  }, { passive: true });
  viewport.addEventListener("scroll", syncBar, { passive: true });

  let typing = false;  // A page that arrives meanwhile leaves the number being typed alone.
  function controls() {
    syncBar();
    if (!typing) $("batch-page").value = page;
    $("batch-total").textContent = "/ " + (item?.page_count || "—");
    $("batch-prev").disabled = page <= 1;
    $("batch-next").disabled = page >= (item?.page_count || 0);
    $("batch-page").disabled = !item?.page_count;
    $("batch-fit").textContent = zoom === 1 ? "整頁" : Math.round(zoom * 100) + "%";
    $("batch-minus").disabled = !size || zoom <= 0.5;
    $("batch-plus").disabled = !size || zoom >= 4;
    resultButton.classList.toggle("hidden", !resultJob);
    document.querySelectorAll("[data-batch-mode]").forEach(btn => {
      btn.setAttribute("aria-pressed", String(btn.dataset.batchMode === mode));
    });
  }

  function watermark(opts, pageDim) {
    const dim = pageDim || size;
    const text = opts.text.trim();
    const hasImage = Boolean(opts.image_base64);
    const common = {
      opacity: opts.opacity, angle: opts.angle, tiled: opts.tiled, color: opts.color,
      fontSize: opts.font_size, imgScale: opts.image_scale, wmText: text,
      fontFamily: window.FoldPDFEditor.getCssFontFamily(opts.font_id), imageUrl: bState.wmImageUrl,
    };
    function draw(type, separate) {
      const layer = separate ? { x: opts.image_pos_x, y: opts.image_pos_y } : { x: opts.pos_x, y: opts.pos_y };
      appendWatermarkLayer(layers, dim, { ...common, type, layer, onMove(pos) {
        if (separate) {
          bState.imagePosition = { ...pos };
          $("batch-wm-image-position").value = "custom";
        } else {
          bState.wmPosX = pos.x;
          bState.wmPosY = pos.y;
          syncBatchWatermarkReadouts();
        }
      }});
    }
    if (hasImage) draw("image", opts.wm_type === "both");
    if (text) draw("text", false);
    if (opts.wm_type !== "image" && !text) return "輸入文字即可預覽";
    if (opts.wm_type !== "text" && !hasImage) return "選擇圖片即可預覽";
    return opts.tiled ? "全頁平鋪" : "可拖曳浮水印調整位置";
  }

  function headerFooter(opts, pageDim) {
    const { width, height } = pageDim || size;
    const margin = Math.max(8, Math.min(opts.margin_pt, Math.min(width, height) * 0.35));
    const font = Math.max(6, Math.min(opts.font_size, 48));
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", [0, 0, width, height].join(" "));
    svg.style.fontFamily = window.FoldPDFEditor.getCssFontFamily(opts.font_id);
    svg.style.fontSize = font + "px";
    svg.setAttribute("fill", opts.color);
    for (const [side, y] of [["header", margin + font * 0.72], ["footer", height - margin]]) {
      for (const [field, anchor, x] of [["left", "start", margin], ["center", "middle", width/2], ["right", "end", width-margin]]) {
        const value = opts[side + "_" + field];
        if (!value) continue;
        const label = document.createElementNS(ns, "text");
        label.setAttribute("x", x);
        label.setAttribute("y", y);
        label.setAttribute("text-anchor", anchor);
        label.textContent = value.replaceAll("{n}", opts.start_number + page - 1).replaceAll("{total}", item.page_count);
        svg.append(label);
      }
    }
    layers.append(svg);
    return "每份文件獨立編頁";
  }

  function paint() {
    if (!size || !item || !viewport.clientWidth) return;
    const ops = mode === "preview"
      ? (typeof getEnabledOperations === "function" ? getEnabledOperations() : (bState.operation ? [bState.operation] : []))
      : [];
    let { width, height } = size;
    layers.replaceChildren();
    layers.style.filter = "";
    image.removeAttribute("style");
    const hints = [];
    if (mode === "result") {
      hints.push("已輸出的檔案");
    } else if (mode === "original") {
      hints.push("原稿");
    } else if (!ops.length) {
      hints.push("原稿 · 請在右側勾選批次項目");
    } else if (ops.includes("resize")) {
      const rOpts = collectOperationOptions("resize");
      const [a, b] = BOOT.paperSizes[rOpts.target_size];
      const wide = rOpts.orientation === "landscape" || (rOpts.orientation === "auto" && width > height);
      width = wide ? Math.max(a,b) : Math.min(a,b);
      height = wide ? Math.min(a,b) : Math.max(a,b);
      const margin = Math.max(0, rOpts.margin_mm) * 72 / 25.4;
      const scale = Math.min((width-2*margin)/size.width, (height-2*margin)/size.height);
      if (scale <= 0) {
        image.style.visibility = "hidden";
        hints.push("留白超出紙張範圍");
      } else {
        image.style.width = 100 * size.width * scale / width + "%";
        image.style.height = 100 * size.height * scale / height + "%";
        image.style.margin = "auto";
        hints.push($("batch-rs-size").selectedOptions[0].textContent);
      }
    }
    // The outer size, which scroll bars do not change. Otherwise they could switch each other on and off forever.
    const fit = Math.max(0.01, Math.min((viewport.offsetWidth - 32)/width, (viewport.offsetHeight - 32)/height));
    sheet.style.width = width * fit * zoom + "px";
    sheet.style.height = height * fit * zoom + "px";
    const effDim = { width, height };
    if (ops.includes("unlock")) hints.push(ops.length === 1 ? "解除密碼 · 處理完成後可查看成品" : "解除密碼");
    if (ops.includes("watermark")) hints.push(watermark(collectOperationOptions("watermark"), effDim));
    if (ops.includes("header_footer")) hints.push(headerFooter(collectOperationOptions("header_footer"), effDim));
    if (ops.includes("scan")) hints.push("掃描檔修正");
    if (ops.includes("mono")) {
      layers.style.filter = "grayscale(1)";
      hints.push(collectOperationOptions("mono").mode === "gray" ? "灰階" : "黑白");
    }
    if (ops.includes("compress")) hints.push(ops.length === 1 ? "原稿 · 處理完成後可查看成品" : "壓縮最佳化");
    if (ops.includes("to_images")) {
      const iOpts = collectOperationOptions("to_images");
      hints.push(iOpts.format.toUpperCase() + " · " + iOpts.dpi + " DPI · 約 " +
        Math.round(width*iOpts.dpi/72) + " × " + Math.round(height*iOpts.dpi/72) + " px");
    }
    if (ops.includes("protect")) {
      const pOpts = collectOperationOptions("protect");
      const allow = ["列印", "複製", "修改"].filter((_, i) => [pOpts.allow_print, pOpts.allow_copy, pOpts.allow_modify][i]);
      hints.push((ops.length === 1 ? "原稿 · " : "加密 · ") + (allow.length ? "允許" + allow.join("、") : "限制列印、複製及修改"));
    }
    hint.textContent = hints.filter(Boolean).join(" ｜ ");
    syncBar();
  }

  function schedule() {
    if (frame) return;
    frame = requestAnimationFrame(() => { frame = 0; paint(); });
  }

  // The preview of these steps is the converted page itself, not an imitation of it.
  function monoQuery() {
    if (mode !== "preview") return "";
    const query = {}, ops = getEnabledOperations();
    if (ops.includes("scan")) {
      const o = collectOperationOptions("scan");
      if (o.straighten || o.clean || o.edges || o.white) {
        Object.assign(query, { scan: 1, straighten: o.straighten ? 1 : 0, clean: o.clean, edges: o.edges ? 1 : 0, white: o.white ? 1 : 0, ...(o.angle !== null && { angle: o.angle }) });
      }
    }
    if (ops.includes("mono")) {
      const o = collectOperationOptions("mono");
      Object.assign(query, { mono: o.mode, level: o.level, dots: o.dots ? 1 : 0, enhance: o.enhance ? 1 : 0 });
    }
    return new URLSearchParams(query).toString();
  }

  let shownMono = "", reloadTimer = 0;
  async function load(fromBelow = false) {
    clearTimeout(reloadTimer);
    shownMono = monoQuery();
    release();
    controls();
    if (!item) return;
    message.classList.remove("hidden");
    if (!item.page_count && !(mode === "result" && resultJob)) {
      message.textContent = item.encrypted ? "這份 PDF 受密碼保護，請勾選「1 解除密碼」處理，或先解鎖再加入。" : "無法讀取這份 PDF，請檢查檔案。";
      return;
    }
    message.textContent = shownMono ? "正在轉換這一頁…" : "載入預覽中…";
    $("batch-scan-status").textContent = /scan=1/.test(shownMono) ? `正在分析第 ${page} 頁…` : "勾選要修正的項目後，預覽會顯示修正後的樣子。";
    const controller = request = new AbortController();
    const q = new URLSearchParams({ id: item.id, page });
    if (mode === "result") q.set("job", resultJob);
    for (const [key, value] of new URLSearchParams(shownMono)) q.set(key, value);
    let next = "";
    try {
      const res = await fetch("/api/batch/preview?" + q, {
        signal: controller.signal, headers: { "X-FoldPDF-Token": BOOT.token },
      });
      if (!res.ok) throw new Error((await res.json()).error);
      const found = JSON.parse(res.headers.get("X-Scan-Found") || "null");
      const dimensions = { width: Number(res.headers.get("X-Page-Width")), height: Number(res.headers.get("X-Page-Height")) };
      next = URL.createObjectURL(await res.blob());
      const decoded = new Image();
      decoded.src = next;
      await decoded.decode();
      if (controller !== request) return;
      url = next;
      image.src = url;
      size = dimensions;
      const scanning = found && collectOperationOptions("scan");
      $("batch-scan-status").textContent = found ? `第 ${page} 頁：${window.describeScan(found, scanning)}` : "";
      sheet.classList.toggle("with-lines", Boolean(found && scanning.straighten && scanning.angle !== null));
      message.classList.add("hidden");
      sheet.classList.remove("hidden");
      controls();
      paint();
      viewport.scrollTo(0, wantedTop ?? (fromBelow ? viewport.scrollHeight : 0));
      wantedTop = null;
      syncBar();
    } catch (err) {
      if (controller === request) message.textContent = err.message || "無法載入預覽";
    } finally {
      if (next && next !== url) URL.revokeObjectURL(next);
    }
  }

  function select(selected) {
    const changed = selected?.id !== item?.id;
    item = selected;
    if (changed) {
      page = pages.get(item?.id) || 1;
      zoom = 1;
    }
    $("batch-current").textContent = item?.name || "";
    for (const row of $("batch-file-tbody").rows) {
      const active = row.dataset.id === item?.id;
      row.classList.toggle("selected", active);
      row.querySelector(".batch-file-select").setAttribute("aria-pressed", String(active));
    }
    const job = bState.job, previous = resultJob;
    const hasPdfResult = job && (job.has_pdf_result ?? !["protect", "to_images"].includes(job.operation));
    resultJob = job && job.status !== "running" && hasPdfResult &&
      job.items.some(row => row.id === item?.id && row.status === "done") ? job.job_id : "";
    if (mode === "result" && !resultJob) mode = "preview";
    if (changed || (previous !== resultJob && (mode === "result" || !resultJob))) load();
    else controls();
  }

  function sync() {
    if (state.centerView !== "batch") return;
    const ids = new Set(bState.queue.map(row => row.id));
    for (const id of pages.keys()) if (!ids.has(id)) pages.delete(id);
    if (!ids.size) mode = "preview";
    $("batch-preview").classList.toggle("hidden", !ids.size);
    select(bState.queue.find(row => row.id === item?.id) || bState.queue[0]);
  }

  function setMode(next) {
    if (mode === next) return;
    const reload = mode === "result" || next === "result";
    mode = next;
    if (reload || monoQuery() !== shownMono) load();
    else { controls(); schedule(); }
  }

  function go(n, fromBelow = false, wait = 0) {
    if (!item?.page_count) return;
    n = Math.max(1, Math.min(item.page_count, Math.trunc(n) || page));
    typing = false;
    $("batch-page").value = n;
    if (n === page) return;
    page = n;
    pages.set(item.id, n);
    if (!wait) {
      wantedTop = null;
      return load(fromBelow);
    }
    // Pages that are only passed while dragging are not drawn. Their numbers count along.
    controls();
    clearTimeout(reloadTimer);
    reloadTimer = setTimeout(() => load(), wait);
  }

  function magnify(factor) {
    zoom = factor ? Math.max(0.5, Math.min(4, zoom * factor)) : 1;
    controls();
    paint();
  }

  // The wheel moves within an enlarged page first. At its edge it turns to the next one, as in the reader.
  let turned = 0, pushed = 0, lastWheel = 0;
  viewport.addEventListener("wheel", ev => {
    if (!item?.page_count || !ev.deltaY) return;
    if (ev.ctrlKey) {
      ev.preventDefault();
      if (size) magnify(ev.deltaY < 0 ? 1.25 : 0.8);
      return;
    }
    if (ev.shiftKey) return;
    const down = ev.deltaY > 0, now = performance.now();
    const room = down ? viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop : viewport.scrollTop;
    if (size && room > 1) {
      pushed = 0;
      turned = now;  // Reaching the edge does not turn the page with the same push.
      return;
    }
    ev.preventDefault();
    if (now - lastWheel > 250 || (pushed > 0) !== down) pushed = 0;
    lastWheel = now;
    // One notch turns one page. A touchpad sends many small steps instead.
    pushed += ev.deltaY * (ev.deltaMode === 1 ? 34 : ev.deltaMode === 2 ? 100 : 1);
    if (Math.abs(pushed) < 60 || now - turned < 160) return;
    pushed = 0;
    turned = now;
    go(page + (down ? 1 : -1), !down);
  }, { passive: false });
  // Arrow keys move within an enlarged page and turn to the next one at its edge. Other keys always turn pages.
  document.addEventListener("keydown", ev => {
    if (state.centerView !== "batch" || !item?.page_count || ev.defaultPrevented || ev.ctrlKey || ev.altKey || ev.metaKey || ev.shiftKey) return;
    if (ev.target.closest?.("input:not([type=checkbox]), select, textarea, [contenteditable], dialog, [role=menu]") || document.querySelector("dialog[open]")) return;
    const step = { ArrowUp: -1, ArrowDown: 1, PageUp: -1, PageDown: 1 }[ev.key];
    const side = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
    if (side) {
      if (viewport.scrollWidth <= viewport.clientWidth) return;
      viewport.scrollLeft += side * 80;
    } else if (ev.key === "Home" || ev.key === "End") go(ev.key === "Home" ? 1 : item.page_count);
    else if (step) {
      const room = step > 0 ? viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop : viewport.scrollTop;
      if (ev.key.startsWith("Arrow") && size && room > 1) {
        viewport.scrollTop += step * 80;
        turned = performance.now();
      } else if (!ev.repeat || performance.now() - turned > 160) {
        turned = performance.now();
        go(page + step, step < 0 && ev.key === "ArrowUp");
      }
    } else return;
    ev.preventDefault();
  });
  $("batch-prev").onclick = () => go(page - 1);
  $("batch-next").onclick = () => go(page + 1);
  $("batch-page").oninput = () => { typing = true; };
  $("batch-page").onblur = () => { typing = false; $("batch-page").value = page; };
  $("batch-page").onchange = ev => go(Number(ev.target.value));
  $("batch-page").onkeydown = ev => { if (ev.key === "Enter") ev.target.blur(); };
  $("batch-plus").onclick = () => magnify(1.25);
  $("batch-minus").onclick = () => magnify(0.8);
  $("batch-fit").onclick = () => magnify(0);
  document.querySelectorAll("[data-batch-mode]").forEach(btn => {
    btn.onclick = () => setMode(btn.dataset.batchMode);
  });
  const update = () => {
    if (mode !== "preview") return setMode("preview");
    schedule();
    clearTimeout(reloadTimer);
    if (item && monoQuery() !== shownMono) reloadTimer = setTimeout(() => load(), 120);
  };
  $("drawer-batch").addEventListener("input", ev => {
    if (ev.target.closest(".batch-op-panel")) update();
  });
  $("drawer-batch").addEventListener("change", ev => {
    if (ev.target.closest(".batch-op-panel") || ev.target.closest("#batch-pipeline-list")) update();
  });
  new ResizeObserver(schedule).observe(viewport);
  return {
    sync, select, update, thumbnails,
    close() {
      release();
      pages.clear();
      thumbnails.disconnect();
      item = null;
      mode = "preview";
      resultJob = "";
      $("batch-file-tbody").replaceChildren();
    },
  };
};
