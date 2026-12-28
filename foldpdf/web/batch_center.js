/* FoldPDF Multi-File & Folder Batch Processing Center */

// A dropped folder arrives as one nameless item. Its files have to be collected from the entries,
// which are only available while the drop event itself is being handled.
window.collectDroppedFiles = async function (transfer, { recursive = false } = {}) {
  const plain = [...(transfer.files || [])];
  const entries = [...(transfer.items || [])].filter((item) => item.kind === "file")
    .map((item) => item.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.some((entry) => entry.isDirectory)) return { files: plain, fromFolder: false, deeper: false };
  const files = [];
  let deeper = false;
  const byName = (a, b) => a.name.localeCompare(b.name, "zh-Hant", { numeric: true });
  const open = async (entry, folder, inner) => {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      file.droppedFrom = folder;
      file.droppedInto = inner;
      files.push(file);
      return;
    }
    const reader = entry.createReader(), found = [];
    for (;;) {
      const part = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!part.length) break;
      found.push(...part);
    }
    for (const child of found.sort(byName)) {
      // The dropped folder itself is the top level. Everything below it keeps its path.
      if (child.isFile || recursive) await open(child, entry.name, folder ? [inner, entry.name].filter(Boolean).join("/") : "");
      else deeper = true;
    }
  };
  for (const entry of entries) await open(entry, "", "");
  return { files, fromFolder: true, deeper };
};
window.createBatchCenter = function ({ BOOT, apiGet, apiPost, toast, showSaved, setCenterView, openRightDrawer, state, appendWatermarkLayer, scanStart }) {
  const $ = (id) => document.getElementById(id);

  const PIPELINE_ORDER = ["unlock", "scan", "resize", "watermark", "header_footer", "mono", "compress", "protect", "to_images"];

  const OP_SUFFIX = {
    unlock: "_解密",
    scan: "_修正",
    watermark: "_浮水印",
    header_footer: "_頁碼",
    compress: "_壓縮",
    protect: "_加密",
    resize: "_統一尺寸",
    to_images: "_圖片",
  };

  const monoMode = () => document.querySelector('input[name="batch-mono-mode"]:checked')?.value || "gray";
  const suffixFor = (op) => (op === "mono" ? (monoMode() === "gray" ? "_灰階" : "_黑白") : OP_SUFFIX[op]);

  const OP_SHORT = {
    unlock: "解除密碼",
    scan: "掃描檔修正",
    resize: "統一尺寸",
    watermark: "浮水印",
    header_footer: "頁碼頁首尾",
    mono: "灰階／黑白",
    compress: "壓縮",
    protect: "密碼保護",
    to_images: "轉存圖片",
  };

  const SIZE_SHORT = {
    a4: "A4",
    a3: "A3",
    letter: "Letter",
    b5: "B5",
    "16x9": "16:9",
  };

  const ORIENT_SHORT = {
    auto: "自動",
    portrait: "直向",
    landscape: "橫向",
  };

  const CMP_SHORT = {
    lossless: "無損",
    balanced: "辦公均衡",
    email: "Email 精簡",
    extreme: "極致瘦身",
  };

  const bState = {
    queue: [],
    skipped: new Set(),
    job: null,
    pollTimer: null,
    enabledOps: new Set(),
    expandedOp: "",
    outputDir: "",
    saved: null,
    stopping: "",
    suffixTouched: false,
    wmImageBase64: "",
    wmImageUrl: "",
    wmImageName: "",
    imagePosition: null,
    wmPosX: 0.5,
    wmPosY: 0.5,
    presets: [],
    bound: false,
  };

  const isBatchFile = (name) => /\.(pdf|png|jpe?g|bmp|tiff?|webp)$/i.test(name);

  // New files take part by default. Only what someone unchecked is left out.
  function chosenItems() {
    return bState.queue.filter((item) => !bState.skipped.has(item.id));
  }

  function getEnabledOperations() {
    return PIPELINE_ORDER.filter((op) => bState.enabledOps.has(op));
  }

  const preview = window.createBatchPreview({ BOOT, state, bState, collectOperationOptions,
    getEnabledOperations, appendWatermarkLayer, syncBatchWatermarkReadouts });

  function fmtSize(bytes) {
    let val = Math.max(0, Number(bytes) || 0);
    for (const unit of ["B", "KB", "MB", "GB"]) {
      if (val < 1024 || unit === "GB") {
        return unit === "B" ? `${Math.round(val)} ${unit}` : `${val.toFixed(1)} ${unit}`;
      }
      val /= 1024;
    }
    return `${val.toFixed(1)} GB`;
  }

  function clipText(str, maxLen) {
    const s = String(str || "").trim();
    return s.length > maxLen ? `${s.slice(0, maxLen)}…` : s;
  }

  function fileToBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const s = String(reader.result || "");
        const idx = s.indexOf(",");
        resolve(idx >= 0 ? s.slice(idx + 1) : s);
      };
      reader.onerror = () => reject(new Error(`無法讀取檔案：${file.name}`));
      reader.readAsDataURL(file);
    });
  }

  function syncQueueBadge() {
    const badge = $("batch-count-badge");
    if (badge) {
      badge.textContent = String(bState.queue.length);
      badge.classList.toggle("hidden", bState.queue.length === 0);
    }
    const meta = $("batch-stage-meta");
    if (meta) {
      if (!bState.queue.length) {
        meta.textContent = "尚未加入檔案";
      } else {
        const totalBytes = bState.queue.reduce((acc, it) => acc + (Number(it.size_bytes) || 0), 0);
        const totalPages = bState.queue.reduce((acc, it) => acc + (Number(it.page_count) || 0), 0);
        meta.textContent = `共 ${bState.queue.length} 份檔案 · 約 ${totalPages} 頁 · ${fmtSize(totalBytes)}`;
      }
    }
    const chosen = chosenItems().length;
    const all = $("batch-check-all");
    all.checked = chosen > 0 && chosen === bState.queue.length;
    all.indeterminate = chosen > 0 && chosen < bState.queue.length;
    all.disabled = bState.job?.status === "running" || !bState.queue.length;
    $("batch-check-label").textContent = all.checked ? "取消全選" : "全選";
    $("batch-check-count").textContent = bState.queue.length ? `已勾選 ${chosen} / ${bState.queue.length}` : "";
    const runBtn = $("btn-batch-run");
    if (runBtn) {
      const running = bState.job?.status === "running";
      const ops = getEnabledOperations();
      syncPictureNote(ops);
      runBtn.disabled = running || chosen === 0 || ops.length === 0;
      if (running) {
        runBtn.textContent = `批次處理中（${bState.job.completed} / ${bState.job.total}）…`;
      } else if (bState.queue.length && !chosen) {
        runBtn.textContent = "請先勾選要處理的檔案";
      } else if (ops.length === 0) {
        runBtn.textContent = "請先勾選至少一項批次作業";
      } else if (ops.length >= 2) {
        runBtn.textContent = `開始批次串接（${ops.length} 項 · 共 ${chosen} 份）`;
      } else {
        runBtn.textContent = `開始批次處理（共 ${chosen} 份）`;
      }
    }
    const clearBtn = $("btn-batch-clear-queue");
    if (clearBtn) {
      clearBtn.disabled = bState.job?.status === "running" || bState.queue.length === 0;
    }
  }

  function renderTable() {
    const emptyEl = $("batch-empty-state");
    const tableWrap = $("batch-table-wrap");
    const tbody = $("batch-file-tbody");
    if (!tbody || state.centerView !== "batch") return;

    const jobItemsById = new Map();
    if (bState.job && Array.isArray(bState.job.items)) {
      bState.job.items.forEach((it) => jobItemsById.set(it.id, it));
    }

    const hasItems = bState.queue.length > 0;
    if (emptyEl) emptyEl.classList.toggle("hidden", hasItems);
    if (tableWrap) tableWrap.classList.toggle("hidden", !hasItems);

    const rebuild = tbody.rows.length !== bState.queue.length ||
      bState.queue.some((item, i) => tbody.rows[i].dataset.id !== item.id);
    if (rebuild) {
      preview.thumbnails.disconnect();
      tbody.replaceChildren();
    }
    const isRunning = bState.job?.status === "running";

    bState.queue.forEach((item, idx) => {
      const jItem = jobItemsById.get(item.id);
      const status = jItem ? jItem.status : "queued";
      const statusLabel = {
        queued: "待處理",
        running: "處理中…",
        done: "已完成",
        error: "失敗",
        cancelled: "已中止",
      }[status] || "待處理";

      if (rebuild) {
        const tr = tbody.insertRow();
        tr.dataset.id = item.id;
        const check = document.createElement("input");
        check.type = "checkbox";
        check.setAttribute("aria-label", "處理 " + item.name);
        check.onchange = () => {
          if (check.checked) bState.skipped.delete(item.id);
          else bState.skipped.add(item.id);
          renderTable();
        };
        const checkCell = tr.insertCell();
        checkCell.className = "batch-col-check";
        checkCell.append(check);
        const choose = document.createElement("button");
        choose.type = "button";
        choose.className = "batch-file-select";
        choose.title = (item.subfolder ? item.subfolder + "/" : "") + item.name + " · " + item.source_dir;
        choose.onclick = () => preview.select(item);
        choose.innerHTML = '<span class="batch-thumb"></span><span class="batch-meta">' +
          '<span class="batch-file-title"></span><small class="muted"></small>' +
          '<span class="batch-status-pill"></span><span class="batch-detail muted"></span></span>';
        const thumb = choose.querySelector(".batch-thumb");
        if (item.page_count) {
          const img = document.createElement("img");
          img.alt = "";
          img.dataset.id = item.id;
          thumb.append(img);
          preview.thumbnails.observe(img);
        } else thumb.textContent = item.encrypted ? "加密" : item.kind === "image" ? "圖片" : "PDF";
        choose.querySelector(".batch-file-title").textContent = item.name;
        choose.querySelector("small").textContent = (item.kind === "image" && item.page_count === 1 ? "圖片" : item.page_count ? item.page_count + " 頁" :
          item.encrypted ? "受密碼保護" : "無法讀取") + " · " + fmtSize(item.size_bytes) +
          (item.subfolder ? " · " + item.subfolder : "");
        tr.insertCell().append(choose);
        const action = tr.insertCell();
        action.className = "batch-col-act";
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "btn btn-ghost btn-xs";
        remove.title = "移除 " + item.name;
        remove.setAttribute("aria-label", remove.title);
        remove.textContent = "✕";
        remove.onclick = () => removeQueueItem(item.id);
        action.append(remove);
      }
      const row = tbody.rows[idx];
      const taken = !bState.skipped.has(item.id);
      row.classList.toggle("is-unchecked", !taken);
      row.querySelector(".batch-col-check input").checked = taken;
      row.querySelector(".batch-col-check input").disabled = isRunning;
      const pill = row.querySelector(".batch-status-pill");
      pill.className = `batch-status-pill is-${status}`;
      pill.textContent = statusLabel;
      const detail = row.querySelector(".batch-detail");
      detail.textContent = jItem?.detail || "";
      detail.title = jItem?.output_name || "";
      row.querySelector(".batch-col-act button").disabled = isRunning;
    });
    preview.sync();
    syncQueueBadge();
  }

  // Where the results of this job were stored after it had finished.
  function savedFolder(job) {
    return bState.saved?.job === job.job_id ? bState.saved.folder : "";
  }

  function renderJobProgress() {
    const card = $("batch-progress-card");
    if (!card) return;
    const job = bState.job;
    if (!job) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    const running = job.status === "running";
    const titleEl = $("batch-progress-title");
    const metaEl = $("batch-progress-meta");
    const fillEl = $("batch-progress-fill");
    const stopBtn = $("btn-batch-cancel-job");
    const openDirBtn = $("btn-batch-open-out");
    const dlZipBtn = $("btn-batch-download-zip");

    if (fillEl) fillEl.style.width = `${Math.max(0, Math.min(100, Number(job.percent) || 0))}%`;
    if (stopBtn) {
      const stopping = bState.stopping === job.job_id;
      stopBtn.classList.toggle("hidden", !running);
      stopBtn.disabled = stopping || job.packing;
      stopBtn.textContent = stopping ? "正在中止…" : "中止";
    }

    if (running) {
      if (titleEl) titleEl.textContent = `${job.operation_label} 執行中（${job.completed} / ${job.total}）`;
      const page = job.current_pages ? `（第 ${job.current_page} / ${job.current_pages} 頁）` : "";
      if (metaEl) metaEl.textContent = job.packing ? "正在整理結果…" : job.current_file ? `正在處理：${job.current_file}${page}` : "準備中…";
    } else if (job.status === "cancelled") {
      if (titleEl) titleEl.textContent = `${job.operation_label} 已中止`;
      if (metaEl) metaEl.textContent = `已完成 ${job.succeeded} 份、失敗 ${job.failed} 份、未完成 ${job.cancelled_count} 份。${job.succeeded ? "已完成的檔案仍可存檔。" : ""}`;
    } else if (job.status === "failed") {
      if (titleEl) titleEl.textContent = `${job.operation_label} 未能完成`;
      if (metaEl) metaEl.textContent = job.error || `共 ${job.failed} 份檔案處理失敗，請檢查各列錯誤訊息。`;
    } else {
      if (titleEl) titleEl.textContent = `${job.operation_label} 完成！`;
      let extra = "";
      const hasCompress = ["compress", "mono"].some((name) => job.operation === name || job.operations?.includes(name));
      if (hasCompress && job.total_input_bytes > 0 && job.total_output_bytes > 0) {
        const saved = job.total_input_bytes - job.total_output_bytes;
        const pct = ((saved / job.total_input_bytes) * 100).toFixed(1);
        extra = saved > 0
          ? ` · 總體積 ${fmtSize(job.total_input_bytes)} → ${fmtSize(job.total_output_bytes)}（共省 ${pct}%）`
          : ` · 總體積 ${fmtSize(job.total_output_bytes)}`;
      }
      const place = job.output_dir || savedFolder(job);
      const destText = place ? ` · 已輸出至：${place}` : BOOT.hasNativeDialogs ? " · 請選擇存放位置" : " · 已打包為 ZIP 壓縮檔";
      if (metaEl) metaEl.textContent = `成功 ${job.succeeded} 份${job.failed ? `、失敗 ${job.failed} 份` : ""}${extra}${destText}`;
    }

    const unsaved = running || !job.download_url || job.succeeded === 0;
    if (openDirBtn) openDirBtn.classList.toggle("hidden", running || !(job.output_dir || savedFolder(job)) || job.succeeded === 0);
    if (dlZipBtn) dlZipBtn.classList.toggle("hidden", unsaved);
    $("btn-batch-save-folder")?.classList.toggle("hidden", unsaved || !BOOT.hasNativeDialogs);
  }

  // Without a choice of its own, a file gets the first font of the list, so the list says so.
  function chooseWatermarkFont(id) {
    const select = $("batch-wm-font-id");
    if (!select) return;
    select.value = id;
    if (select.selectedIndex < 0) select.selectedIndex = 0;
  }

  function resetBatchWatermark() {
    if ($("batch-wm-text")) $("batch-wm-text").value = "";
    if ($("input-batch-wm-image")) $("input-batch-wm-image").value = "";
    if ($("batch-wm-img-label")) $("batch-wm-img-label").textContent = "尚未選擇圖片";
    chooseWatermarkFont("");
    if ($("batch-wm-color")) $("batch-wm-color").value = "#00695F";
    if ($("batch-wm-fontsize")) $("batch-wm-fontsize").value = "36";
    if ($("batch-wm-img-scale")) $("batch-wm-img-scale").value = "0.35";
    if ($("batch-wm-opacity")) $("batch-wm-opacity").value = "0.25";
    if ($("batch-wm-angle")) $("batch-wm-angle").value = "0";
    if ($("batch-wm-tiled")) $("batch-wm-tiled").checked = false;
    bState.wmImageBase64 = bState.wmImageUrl = bState.wmImageName = "";
    bState.wmPosX = bState.wmPosY = 0.5;
    bState.imagePosition = null;
    if ($("batch-wm-image-position")) $("batch-wm-image-position").value = "0.18,0.16";
    syncBatchWatermarkReadouts();
    const textMode = document.querySelector('input[name="batch-wm-type"][value="text"]');
    if (textMode) {
      textMode.checked = true;
      textMode.dispatchEvent(new Event("change"));
    }
  }

  function fillMono({ mode = "gray", level = "normal", dots = false, enhance = false }) {
    const wanted = mode === "bw" ? "bw" : "gray";
    document.querySelector(`input[name="batch-mono-mode"][value="${wanted}"]`).checked = true;
    $("batch-mono-level").value = ["light", "normal", "dark"].includes(level) ? level : "normal";
    $("batch-mono-dots").checked = Boolean(dots);
    $("batch-mono-enhance").checked = Boolean(enhance);
    syncMonoFields();
  }

  // The same options as the tool for one document.
  function fillScan({ straighten = false, angle = null, clean = "", edges = false, white = false }) {
    $("batch-scan-straighten").checked = Boolean(straighten);
    $("batch-scan-angle-mode").value = angle === null ? "auto" : "manual";
    $("batch-scan-angle").value = -(angle || 0);
    $("batch-scan-clean").checked = Boolean(clean);
    $("batch-scan-edges").checked = Boolean(edges);
    $("batch-scan-white").checked = Boolean(white);
    $("batch-scan-level").value = ["light", "normal", "strong"].includes(clean) ? clean : "normal";
    syncScanFields();
  }

  const scanBoxes = ["straighten", "edges", "white", "clean"].map((name) => $(`batch-scan-${name}`));

  // It also starts like that tool.
  function resetScan() {
    const { straighten, clean, level, edges, white } = scanStart.get();
    fillScan({ straighten, edges, white, clean: level });
    $("batch-scan-clean").checked = clean;
    syncScanFields();
  }

  $("btn-batch-scan-all").addEventListener("click", () => {
    const all = !scanBoxes.every((el) => el.checked);
    scanBoxes.forEach((el) => { el.checked = all; });
    scanBoxes[0].dispatchEvent(new Event("change", { bubbles: true }));
  });

  function syncScanFields() {
    $("btn-batch-scan-all").textContent = scanBoxes.every((el) => el.checked) ? "取消全選" : "全選";
    $("batch-scan-angle-box").classList.toggle("hidden", !$("batch-scan-straighten").checked);
    $("batch-scan-manual").classList.toggle("hidden", $("batch-scan-angle-mode").value !== "manual");
    $("batch-scan-level-box").classList.toggle("hidden", !$("batch-scan-clean").checked);
    $("batch-scan-angle-value").textContent = window.scanAngleText(Number($("batch-scan-angle").value));
  }

  for (const [id, step] of [["btn-batch-scan-angle-less", -0.1], ["btn-batch-scan-angle-more", 0.1]]) {
    $(id).addEventListener("click", () => {
      $("batch-scan-angle").value = (Number($("batch-scan-angle").value) + step).toFixed(1);
      $("batch-scan-angle").dispatchEvent(new Event("input", { bubbles: true }));
    });
  }

  function syncMonoFields() {
    $("batch-mono-gray-options").classList.toggle("hidden", monoMode() !== "gray");
    $("batch-mono-bw-options").classList.toggle("hidden", monoMode() !== "bw");
  }

  function resetOperationFields(op) {
    if (op === "unlock") {
      if ($("batch-unlock-pw")) $("batch-unlock-pw").value = "";
    } else if (op === "watermark") {
      resetBatchWatermark();
    } else if (op === "header_footer") {
      ["batch-hf-hl", "batch-hf-hc", "batch-hf-hr", "batch-hf-fl", "batch-hf-fc", "batch-hf-fr"].forEach((id) => {
        if ($(id)) $(id).value = "";
      });
      if ($("batch-hf-font-id")) $("batch-hf-font-id").value = "";
      if ($("batch-hf-start")) $("batch-hf-start").value = "1";
      if ($("batch-hf-size")) $("batch-hf-size").value = "10";
      if ($("batch-hf-margin")) $("batch-hf-margin").value = "28";
      if ($("batch-hf-color")) $("batch-hf-color").value = "#202124";
    } else if (op === "scan") {
      resetScan();
    } else if (op === "mono") {
      fillMono({});
    } else if (op === "compress") {
      if ($("batch-cmp-level")) $("batch-cmp-level").value = "balanced";
    } else if (op === "protect") {
      if ($("batch-sec-user-pw")) $("batch-sec-user-pw").value = "";
      if ($("batch-sec-owner-pw")) $("batch-sec-owner-pw").value = "";
      if ($("batch-sec-allow-print")) $("batch-sec-allow-print").checked = true;
      if ($("batch-sec-allow-copy")) $("batch-sec-allow-copy").checked = true;
      if ($("batch-sec-allow-modify")) $("batch-sec-allow-modify").checked = false;
    } else if (op === "resize") {
      if ($("batch-rs-size")) $("batch-rs-size").value = "a4";
      if ($("batch-rs-orient")) $("batch-rs-orient").value = "auto";
      if ($("batch-rs-margin")) $("batch-rs-margin").value = "0";
    } else if (op === "to_images") {
      if ($("batch-img-format")) $("batch-img-format").value = "png";
      if ($("batch-img-dpi")) $("batch-img-dpi").value = "150";
    }
  }

  function resetAllOperations() {
    PIPELINE_ORDER.forEach((op) => resetOperationFields(op));
    if ($("batch-hf-fc")) $("batch-hf-fc").value = "第 {n} 頁 / 共 {total} 頁";
    bState.enabledOps.clear();
    bState.expandedOp = "";
    bState.suffixTouched = false;
  }

  function summarizeOperation(op) {
    const opts = collectOperationOptions(op);
    if (op === "unlock") {
      return opts.password ? { text: "已輸入密碼", incomplete: false } : { text: "尚未輸入密碼", incomplete: true };
    }
    if (op === "resize") {
      const sz = SIZE_SHORT[opts.target_size] || String(opts.target_size || "A4").toUpperCase();
      const ori = ORIENT_SHORT[opts.orientation] || "自動";
      const extra = opts.margin_mm > 0 ? ` · ${opts.margin_mm}mm` : "";
      return { text: `${sz} · ${ori}${extra}`, incomplete: false };
    }
    if (op === "watermark") {
      const text = String(opts.text || "").trim();
      const hasImg = Boolean(opts.image_base64);
      const pct = `${Math.round((Number(opts.image_scale) || 0.35) * 100)}%`;
      if (opts.wm_type === "image") {
        return hasImg ? { text: `圖片 ${pct}`, incomplete: false } : { text: "尚未選圖片", incomplete: true };
      }
      if (opts.wm_type === "both") {
        if (!text) return { text: "尚未輸入文字", incomplete: true };
        if (!hasImg) return { text: "尚未選圖片", incomplete: true };
        return { text: `圖文 · ${pct}`, incomplete: false };
      }
      return text ? { text: `文字「${clipText(text, 6)}」`, incomplete: false } : { text: "尚未輸入文字", incomplete: true };
    }
    if (op === "header_footer") {
      const fields = [opts.header_left, opts.header_center, opts.header_right, opts.footer_left, opts.footer_center, opts.footer_right];
      const first = fields.find((f) => String(f || "").trim());
      return first ? { text: clipText(first, 10), incomplete: false } : { text: "尚未填寫", incomplete: true };
    }
    if (op === "scan") {
      const parts = [opts.straighten && "轉正", opts.edges && "去黑邊", opts.white && "變白", opts.clean && "去黑點"].filter(Boolean);
      return parts.length ? { text: parts.join(" · "), incomplete: false } : { text: "尚未勾選項目", incomplete: true };
    }
    if (op === "mono") {
      if (opts.mode === "gray") return { text: opts.enhance ? "灰階 · 加深文字" : "灰階", incomplete: false };
      return { text: opts.dots ? "黑白 · 網點" : "黑白", incomplete: false };
    }
    if (op === "compress") {
      return { text: CMP_SHORT[opts.level] || "辦公均衡", incomplete: false };
    }
    if (op === "protect") {
      const hasPw = Boolean(opts.user_password || opts.owner_password);
      return hasPw ? { text: "已設密碼", incomplete: false } : { text: "尚未設密碼", incomplete: true };
    }
    if (op === "to_images") {
      return { text: `${String(opts.format || "png").toUpperCase()} · ${opts.dpi || 150} DPI`, incomplete: false };
    }
    return { text: "", incomplete: false };
  }

  function syncAccordionUI() {
    document.querySelectorAll('#batch-pipeline-list .batch-step-card[data-batch-card]').forEach((card) => {
      const op = card.dataset.batchCard;
      const checked = bState.enabledOps.has(op);
      const expanded = bState.expandedOp === op;
      card.classList.toggle("is-checked", checked);
      card.classList.toggle("is-expanded", expanded);
      const chk = card.querySelector('input[data-batch-pipe]');
      if (chk) chk.checked = checked;
      const toggle = card.querySelector('[data-batch-toggle]');
      if (toggle) toggle.setAttribute("aria-expanded", String(expanded));
      const panel = card.querySelector('.batch-op-panel');
      if (panel) panel.classList.toggle("hidden", !expanded);
      const sumEl = card.querySelector('[data-batch-summary]');
      if (sumEl) {
        if (checked) {
          const info = summarizeOperation(op);
          sumEl.textContent = info.text;
          sumEl.classList.toggle("is-incomplete", Boolean(info.incomplete));
        } else {
          sumEl.textContent = "";
          sumEl.classList.remove("is-incomplete");
        }
      }
    });

    const ops = getEnabledOperations();
    const clearOpsBtn = $("btn-batch-clear-ops");
    if (clearOpsBtn) clearOpsBtn.classList.toggle("hidden", ops.length === 0);

    const summary = $("batch-pipeline-summary");
    if (summary) {
      summary.textContent = ops.length >= 2 ? `串接順序（${ops.length} 項）：${ops.map((o) => OP_SHORT[o] || o).join(" → ")}` : "";
      summary.classList.toggle("hidden", ops.length < 2);
    }

    const suffixInp = $("batch-suffix");
    if (suffixInp && !bState.suffixTouched) {
      if (ops.length === 1) suffixInp.value = suffixFor(ops[0]) || "_已處理";
      else if (ops.length >= 2) suffixInp.value = "_批次處理";
      else suffixInp.value = "_已處理";
    }
    syncQueueBadge();
  }

  // Pictures stay pictures while no step needs a page.
  function syncPictureNote(ops = getEnabledOperations()) {
    const note = $("batch-picture-note");
    const pictures = chosenItems().filter((item) => item.kind === "image").length;
    note.classList.toggle("hidden", !pictures || !ops.length);
    note.textContent = ops.every((op) => op === "mono" || op === "scan") ? `${pictures} 張圖片處理後仍是圖片。`
      : ops.includes("to_images") ? `${pictures} 張圖片處理後會輸出成圖片。`
        : `${pictures} 張圖片會輸出成 PDF。只勾選「掃描檔修正」或「轉灰階／黑白」時才會保留圖片格式。`;
  }

  function enableOperationWithGuard(op) {
    if (op === "protect" && bState.enabledOps.has("to_images")) {
      bState.enabledOps.delete("to_images");
      if (bState.expandedOp === "to_images") bState.expandedOp = "";
      toast("「密碼保護」與「轉存圖片」無法同時執行，已自動取消「轉存圖片」。", "info");
    } else if (op === "to_images" && bState.enabledOps.has("protect")) {
      bState.enabledOps.delete("protect");
      if (bState.expandedOp === "protect") bState.expandedOp = "";
      toast("「轉存圖片」與「密碼保護」無法同時執行，已自動取消「密碼保護」。", "info");
    }
    bState.enabledOps.add(op);
  }

  function resetOperation(op) {
    resetOperationFields(op);
    bState.enabledOps.delete(op);
    if (bState.expandedOp === op) bState.expandedOp = "";
    syncAccordionUI();
    preview.update();
    toast(`已清空並取消「${OP_SHORT[op] || op}」設定。`, "info");
  }

  function syncOutputDirUI() {
    const label = $("batch-out-dir-label");
    const clearBtn = $("btn-batch-clear-out");
    if (label) {
      label.textContent = bState.outputDir || "未指定時，完成後可存到資料夾或下載 ZIP（不覆蓋原檔）";
      label.title = bState.outputDir || "";
    }
    if (clearBtn) {
      clearBtn.classList.toggle("hidden", !bState.outputDir);
    }
  }

  function syncBatchWatermarkReadouts() {
    const opVal = $("batch-wm-opacity-val");
    if (opVal) opVal.textContent = `${Math.round(Number($("batch-wm-opacity")?.value || 0.25) * 100)}%`;
    const fsVal = $("batch-wm-fontsize-val");
    if (fsVal) fsVal.textContent = `${Math.round(Number($("batch-wm-fontsize")?.value || 36))} pt`;
    const angVal = $("batch-wm-angle-val");
    if (angVal) {
      const rawAng = $("batch-wm-angle")?.value;
      const angNum = rawAng === "" || rawAng === undefined ? 0 : Number(rawAng);
      angVal.textContent = `${Math.round(Number.isFinite(angNum) ? angNum : 0)}°`;
    }
    const scVal = $("batch-wm-img-scale-val");
    if (scVal) scVal.textContent = `${Math.round(Number($("batch-wm-img-scale")?.value || 0.35) * 100)}%`;
    document.querySelectorAll("#batch-wm-pos-grid .wm-pos-btn").forEach((btn) => {
      const [gx, gy] = String(btn.dataset.wmPos || "").split(",").map(Number);
      const match = Math.abs(gx - bState.wmPosX) < 0.005 && Math.abs(gy - bState.wmPosY) < 0.005;
      btn.classList.toggle("active", match);
    });
  }

  async function refreshQueue() {
    try {
      // A slow initial fetch must not disable Run after an upload has completed.
      const before = bState.queue;
      const res = await apiGet("/api/batch/queue");
      if (before !== bState.queue) return;
      bState.queue = res.queue || [];
      if (res.active_job && (!bState.job || bState.job.job_id === res.active_job.job_id)) {
        bState.job = res.active_job;
      }
      renderTable();
      renderJobProgress();
      if (bState.job?.status === "running") startPolling(bState.job.job_id);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function dropFiles(transfer) {
    const recursive = Boolean($("chk-batch-recursive")?.checked);
    try {
      const { files, fromFolder, deeper } = await window.collectDroppedFiles(transfer, { recursive });
      if (fromFolder && !files.some((f) => isBatchFile(f.name))) {
        toast(deeper ? "這個資料夾的第一層沒有 PDF 或圖片。要加入子資料夾的檔案，請先勾選「包含子資料夾」再拖曳。"
          : "這個資料夾沒有 PDF 或圖片。", "info");
        return;
      }
      await uploadFiles(files);
    } catch {
      toast("無法讀取拖曳的資料夾，請改用「＋ 選擇資料夾」。", "error");
    }
  }

  async function uploadFiles(fileList) {
    const accepted = Array.from(fileList || []).filter((f) => f && isBatchFile(f.name));
    // A chosen folder adds its pictures on request, or when it holds nothing else.
    const fromFolder = accepted.some((f) => f.webkitRelativePath || f.droppedFrom);
    const pdfOnly = accepted.filter((f) => /\.pdf$/i.test(f.name));
    const pdfFiles = fromFolder && pdfOnly.length && !$("chk-batch-images").checked ? pdfOnly : accepted;
    if (!pdfFiles.length) {
      toast("批次處理支援 PDF 與圖片（PNG、JPG、TIFF、BMP、WebP）。", "error");
      return;
    }
    try {
      let payload = [], bytes = 0, added = 0;
      // Large folders are sent in parts, so they never have to fit into one request.
      const send = async () => {
        const res = await apiPost("/api/batch/queue/upload", { files: payload });
        bState.queue = res.queue || [];
        added += res.added;
        payload = [];
        bytes = 0;
        if (bState.job && bState.job.status !== "running") bState.job = null;
        renderTable();
        renderJobProgress();
      };
      for (const f of pdfFiles) {
        if (payload.length && bytes + f.size > 24 * 1024 * 1024) await send();
        bytes += f.size;
        const rel = f.webkitRelativePath || "";
        const sourceDir = f.droppedFrom || (rel && rel.includes("/") ? rel.split("/")[0] : "本機檔案");
        payload.push({
          name: f.name,
          source_dir: sourceDir,
          subfolder: f.droppedFrom ? f.droppedInto : rel.split("/").slice(1, -1).join("/"),
          base64: await fileToBase64(f),
        });
      }
      await send();
      toast(`已加入 ${added} 份檔案至批次處理清單。`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function removeQueueItem(id) {
    try {
      const res = await apiPost("/api/batch/queue/remove", { id });
      bState.queue = res.queue || [];
      renderTable();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function clearQueue() {
    try {
      const res = await apiPost("/api/batch/queue/clear", {});
      bState.queue = res.queue || [];
      bState.job = null;
      stopPolling();
      renderTable();
      renderJobProgress();
      toast("已清空批次處理清單。", "info");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function collectOperationOptions(targetOp) {
    const op = targetOp || bState.expandedOp || getEnabledOperations()[0] || "";
    if (op === "unlock") {
      return {
        password: $("batch-unlock-pw")?.value || "",
      };
    }
    if (op === "watermark") {
      const wmType = document.querySelector('input[name="batch-wm-type"]:checked')?.value || "text";
      const [ix, iy] = bState.imagePosition ? [bState.imagePosition.x, bState.imagePosition.y]
        : $("batch-wm-image-position").value.split(",").map(Number);
      const rawAng = $("batch-wm-angle")?.value;
      const angNum = rawAng === "" || rawAng === undefined ? 0 : Number(rawAng);
      return {
        wm_type: wmType,
        text: wmType === "image" ? "" : $("batch-wm-text").value,
        image_base64: wmType === "text" ? "" : bState.wmImageBase64,
        image_pos_x: wmType === "both" ? ix : undefined,
        image_pos_y: wmType === "both" ? iy : undefined,
        font_id: $("batch-wm-font-id")?.value || "",
        color: $("batch-wm-color")?.value || "#00695F",
        font_size: Number($("batch-wm-fontsize")?.value || 36),
        angle: Number.isFinite(angNum) ? angNum : 0,
        image_scale: Number($("batch-wm-img-scale")?.value || 0.35),
        opacity: Number($("batch-wm-opacity")?.value || 0.25),
        pos_x: bState.wmPosX,
        pos_y: bState.wmPosY,
        tiled: Boolean($("batch-wm-tiled")?.checked),
      };
    }
    if (op === "header_footer") {
      return {
        header_left: $("batch-hf-hl")?.value || "",
        header_center: $("batch-hf-hc")?.value || "",
        header_right: $("batch-hf-hr")?.value || "",
        footer_left: $("batch-hf-fl")?.value || "",
        footer_center: $("batch-hf-fc")?.value || "",
        footer_right: $("batch-hf-fr")?.value || "",
        font_id: $("batch-hf-font-id")?.value || "",
        start_number: Number($("batch-hf-start")?.value || 1),
        font_size: Number($("batch-hf-size")?.value || 10),
        margin_pt: Number($("batch-hf-margin")?.value || 28),
        color: $("batch-hf-color")?.value || "#202124",
      };
    }
    if (op === "scan") {
      return {
        straighten: $("batch-scan-straighten").checked,
        angle: $("batch-scan-angle-mode").value === "manual" ? -Number($("batch-scan-angle").value) : null,
        clean: $("batch-scan-clean").checked ? $("batch-scan-level").value : "",
        edges: $("batch-scan-edges").checked,
        white: $("batch-scan-white").checked,
      };
    }
    if (op === "mono") {
      return {
        mode: monoMode(),
        level: $("batch-mono-level").value,
        dots: $("batch-mono-dots").checked,
        enhance: $("batch-mono-enhance").checked,
      };
    }
    if (op === "compress") {
      return {
        level: $("batch-cmp-level")?.value || "balanced",
      };
    }
    if (op === "protect") {
      return {
        user_password: $("batch-sec-user-pw")?.value || "",
        owner_password: $("batch-sec-owner-pw")?.value || "",
        allow_print: Boolean($("batch-sec-allow-print")?.checked),
        allow_copy: Boolean($("batch-sec-allow-copy")?.checked),
        allow_modify: Boolean($("batch-sec-allow-modify")?.checked),
      };
    }
    if (op === "resize") {
      return {
        target_size: $("batch-rs-size")?.value || "a4",
        orientation: $("batch-rs-orient")?.value || "auto",
        margin_mm: Number($("batch-rs-margin")?.value || 0),
      };
    }
    if (op === "to_images") {
      return {
        format: $("batch-img-format")?.value || "png",
        dpi: Number($("batch-img-dpi")?.value || 150),
      };
    }
    return {};
  }

  function renderPresets(selectedId) {
    const sel = $("batch-preset-select");
    if (!sel) return;
    const prev = selectedId !== undefined ? selectedId : sel.value;
    sel.replaceChildren();
    const emptyOpt = document.createElement("option");
    emptyOpt.value = "";
    emptyOpt.textContent = bState.presets.length ? `選擇常用範本（共 ${bState.presets.length} 組）` : "常用範本（尚未儲存）";
    sel.append(emptyOpt);
    bState.presets.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.id;
      const stepsLabel = (p.steps || []).map((s) => OP_SHORT[s.operation] || s.operation).join("＋");
      opt.textContent = stepsLabel ? `${p.name}（${stepsLabel}）` : p.name;
      sel.append(opt);
    });
    if (prev && bState.presets.some((p) => p.id === prev)) {
      sel.value = prev;
    } else {
      sel.value = "";
    }
    syncPresetButtons();
  }

  function syncPresetButtons() {
    const hasSel = Boolean($("batch-preset-select")?.value);
    const applyBtn = $("btn-batch-preset-apply");
    const delBtn = $("btn-batch-preset-del");
    if (applyBtn) applyBtn.disabled = !hasSel;
    if (delBtn) delBtn.classList.toggle("hidden", !hasSel);
  }

  async function loadPresets(selectedId) {
    try {
      const res = await apiGet("/api/batch/presets");
      bState.presets = Array.isArray(res.presets) ? res.presets : [];
      renderPresets(selectedId);
    } catch {
      // Non-fatal: presets stay empty until server responds
    }
  }

  function applyPreset(presetId) {
    const preset = bState.presets.find((p) => p.id === presetId);
    if (!preset) return;
    resetAllOperations();
    let hasPasswordStep = false;
    (preset.steps || []).forEach((step) => {
      const op = step.operation;
      const opts = step.options || {};
      if (!PIPELINE_ORDER.includes(op)) return;
      if (op === "unlock") {
        hasPasswordStep = true;
        if ($("batch-unlock-pw")) $("batch-unlock-pw").value = "";
      } else if (op === "resize") {
        if ($("batch-rs-size") && opts.target_size) $("batch-rs-size").value = String(opts.target_size);
        if ($("batch-rs-orient") && opts.orientation) $("batch-rs-orient").value = String(opts.orientation);
        if ($("batch-rs-margin") && opts.margin_mm !== undefined) $("batch-rs-margin").value = String(opts.margin_mm);
      } else if (op === "watermark") {
        const wmType = ["text", "image", "both"].includes(opts.wm_type) ? opts.wm_type : "text";
        const radio = document.querySelector(`input[name="batch-wm-type"][value="${wmType}"]`);
        if (radio) {
          radio.checked = true;
          radio.dispatchEvent(new Event("change"));
        }
        if ($("batch-wm-text")) $("batch-wm-text").value = String(opts.text || "");
        chooseWatermarkFont(String(opts.font_id || ""));
        if ($("batch-wm-color") && opts.color) $("batch-wm-color").value = String(opts.color);
        if ($("batch-wm-fontsize") && opts.font_size !== undefined) $("batch-wm-fontsize").value = String(opts.font_size);
        if ($("batch-wm-angle") && opts.angle !== undefined) $("batch-wm-angle").value = String(opts.angle);
        if ($("batch-wm-img-scale") && opts.image_scale !== undefined) $("batch-wm-img-scale").value = String(opts.image_scale);
        if ($("batch-wm-opacity") && opts.opacity !== undefined) $("batch-wm-opacity").value = String(opts.opacity);
        if ($("batch-wm-tiled")) $("batch-wm-tiled").checked = Boolean(opts.tiled);
        if (Number.isFinite(Number(opts.pos_x))) bState.wmPosX = Number(opts.pos_x);
        if (Number.isFinite(Number(opts.pos_y))) bState.wmPosY = Number(opts.pos_y);
        if (Number.isFinite(Number(opts.image_pos_x)) && Number.isFinite(Number(opts.image_pos_y))) {
          bState.imagePosition = { x: Number(opts.image_pos_x), y: Number(opts.image_pos_y) };
        }
        if (opts.image_base64) {
          bState.wmImageBase64 = String(opts.image_base64);
          bState.wmImageUrl = `data:image/png;base64,${bState.wmImageBase64}`;
          bState.wmImageName = preset.wm_image_name || "範本已儲存圖片";
          if ($("batch-wm-img-label")) $("batch-wm-img-label").textContent = bState.wmImageName;
        }
      } else if (op === "header_footer") {
        if ($("batch-hf-hl")) $("batch-hf-hl").value = String(opts.header_left || "");
        if ($("batch-hf-hc")) $("batch-hf-hc").value = String(opts.header_center || "");
        if ($("batch-hf-hr")) $("batch-hf-hr").value = String(opts.header_right || "");
        if ($("batch-hf-fl")) $("batch-hf-fl").value = String(opts.footer_left || "");
        if ($("batch-hf-fc")) $("batch-hf-fc").value = String(opts.footer_center || "");
        if ($("batch-hf-fr")) $("batch-hf-fr").value = String(opts.footer_right || "");
        if ($("batch-hf-font-id")) $("batch-hf-font-id").value = String(opts.font_id || "");
        if ($("batch-hf-start") && opts.start_number !== undefined) $("batch-hf-start").value = String(opts.start_number);
        if ($("batch-hf-size") && opts.font_size !== undefined) $("batch-hf-size").value = String(opts.font_size);
        if ($("batch-hf-margin") && opts.margin_pt !== undefined) $("batch-hf-margin").value = String(opts.margin_pt);
        if ($("batch-hf-color") && opts.color) $("batch-hf-color").value = String(opts.color);
      } else if (op === "scan") {
        fillScan(opts);
      } else if (op === "mono") {
        fillMono(opts);
      } else if (op === "compress") {
        if ($("batch-cmp-level") && opts.level) $("batch-cmp-level").value = String(opts.level);
      } else if (op === "protect") {
        hasPasswordStep = true;
        if ($("batch-sec-user-pw")) $("batch-sec-user-pw").value = "";
        if ($("batch-sec-owner-pw")) $("batch-sec-owner-pw").value = "";
        if ($("batch-sec-allow-print") && opts.allow_print !== undefined) $("batch-sec-allow-print").checked = Boolean(opts.allow_print);
        if ($("batch-sec-allow-copy") && opts.allow_copy !== undefined) $("batch-sec-allow-copy").checked = Boolean(opts.allow_copy);
        if ($("batch-sec-allow-modify") && opts.allow_modify !== undefined) $("batch-sec-allow-modify").checked = Boolean(opts.allow_modify);
      } else if (op === "to_images") {
        if ($("batch-img-format") && opts.format) $("batch-img-format").value = String(opts.format);
        if ($("batch-img-dpi") && opts.dpi !== undefined) $("batch-img-dpi").value = String(opts.dpi);
      }
      bState.enabledOps.add(op);
    });
    const enabled = getEnabledOperations();
    bState.expandedOp = enabled[0] || "";
    if ($("batch-suffix") && preset.suffix) {
      $("batch-suffix").value = preset.suffix;
      bState.suffixTouched = true;
    }
    syncBatchWatermarkReadouts();
    syncAccordionUI();
    preview.update();
    const note = hasPasswordStep ? "（基於安全考量，密碼欄位需手動輸入）" : "";
    toast(`已套用範本「${preset.name}」${note}。`, "success");
  }

  async function saveCurrentPreset() {
    const ops = getEnabledOperations();
    if (!ops.length) {
      toast("請先勾選至少一項批次處理項目再儲存範本。", "error");
      return;
    }
    const nameInp = $("batch-preset-name");
    const name = String(nameInp?.value || "").trim();
    if (!name) {
      toast("請輸入範本名稱。", "error");
      nameInp?.focus();
      return;
    }
    const steps = ops.map((op) => ({ operation: op, options: collectOperationOptions(op) }));
    const hasSecret = ops.includes("unlock") || ops.includes("protect");
    try {
      const res = await apiPost("/api/batch/presets", {
        action: "save",
        name,
        steps,
        suffix: $("batch-suffix")?.value || "",
        wm_image_name: bState.wmImageName || "",
      });
      bState.presets = Array.isArray(res.presets) ? res.presets : [];
      const saved = bState.presets.find((p) => p.name === name);
      renderPresets(saved ? saved.id : "");
      if ($("batch-preset-save-row")) $("batch-preset-save-row").classList.add("hidden");
      if (nameInp) nameInp.value = "";
      const secNote = hasSecret ? "（已自動略過密碼欄位）" : "";
      toast(`已儲存批次範本「${name}」${secNote}。`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function deleteSelectedPreset() {
    const id = $("batch-preset-select")?.value;
    if (!id) return;
    const target = bState.presets.find((p) => p.id === id);
    try {
      const res = await apiPost("/api/batch/presets", { action: "delete", id });
      bState.presets = Array.isArray(res.presets) ? res.presets : [];
      renderPresets("");
      toast(`已刪除範本${target ? `「${target.name}」` : ""}。`, "info");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function stopPolling() {
    if (bState.pollTimer) {
      clearTimeout(bState.pollTimer);
      bState.pollTimer = null;
    }
  }

  function startPolling(jobId) {
    stopPolling();
    const tick = async () => {
      try {
        const res = await apiGet(`/api/batch/jobs/${encodeURIComponent(jobId)}`);
        bState.job = res.job;
        renderTable();
        renderJobProgress();
        if (bState.job?.status === "running") {
          bState.pollTimer = setTimeout(tick, 280);
        } else {
          stopPolling();
          if (bState.job?.status === "completed") {
            toast(`${bState.job.operation_label}完成（成功 ${bState.job.succeeded} 份${bState.job.failed ? `，失敗 ${bState.job.failed} 份` : ""}）`, "success");
          } else if (bState.job?.status === "cancelled") {
            toast("已中止批次處理作業。", "info");
          } else if (bState.job?.status === "failed") {
            toast("批次處理未能完成，請查看各檔案錯誤訊息。", "error");
          }
        }
      } catch {
        stopPolling();
      }
    };
    bState.pollTimer = setTimeout(tick, 180);
  }

  async function runBatchJob() {
    if (!bState.queue.length) {
      toast("請先加入要處理的 PDF、圖片或資料夾。", "error");
      return;
    }
    const itemIds = chosenItems().map((item) => item.id);
    if (!itemIds.length) {
      toast("請先勾選要處理的檔案。", "error");
      return;
    }
    const ops = getEnabledOperations();
    if (!ops.length) {
      toast("請先勾選至少一項批次處理項目。", "error");
      return;
    }
    try {
      const payload = ops.length === 1
        ? {
            operation: ops[0],
            options: collectOperationOptions(ops[0]),
            item_ids: itemIds,
            output_dir: bState.outputDir,
            suffix: $("batch-suffix")?.value ?? "",
          }
        : {
            operation: "pipeline",
            steps: ops.map((op) => ({ operation: op, options: collectOperationOptions(op) })),
            item_ids: itemIds,
            output_dir: bState.outputDir,
            suffix: $("batch-suffix")?.value ?? "",
          };
      const res = await apiPost("/api/batch/start", payload);
      if (ops.includes("scan")) {
        const { straighten, clean, edges, white } = collectOperationOptions("scan");
        scanStart.set({ straighten, clean: Boolean(clean), edges, white, level: $("batch-scan-level").value });
      }
      bState.job = res.job;
      renderTable();
      renderJobProgress();
      startPolling(res.job.job_id);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function bindEvents() {
    if (bState.bound) return;
    bState.bound = true;

    $("btn-batch-add-files")?.addEventListener("click", async () => {
      if (BOOT.hasNativeDialogs) {
        try {
          const res = await apiPost("/api/dialogs/pick_batch_files", {});
          if (res.cancelled) return;
          bState.queue = res.queue || [];
          if (bState.job && bState.job.status !== "running") bState.job = null;
          renderTable();
          renderJobProgress();
          toast(res.added ? `已加入 ${res.added} 份檔案。` : "所選檔案皆已在清單中。", res.added ? "success" : "info");
        } catch (err) {
          toast(err.message, "error");
        }
      } else {
        const inp = $("input-batch-files");
        if (inp) { inp.value = ""; inp.click(); }
      }
    });

    $("btn-batch-add-folder")?.addEventListener("click", async () => {
      const recursive = Boolean($("chk-batch-recursive")?.checked);
      if (BOOT.hasNativeDialogs) {
        try {
          const res = await apiPost("/api/dialogs/pick_batch_folder", { recursive, images: $("chk-batch-images").checked });
          if (res.cancelled) return;
          bState.queue = res.queue || [];
          if (bState.job && bState.job.status !== "running") bState.job = null;
          renderTable();
          renderJobProgress();
          toast(
            res.added ? `已從資料夾掃描並加入 ${res.added} 份檔案。` : "此資料夾中找不到新的 PDF 或圖片。",
            res.added ? "success" : "info",
          );
        } catch (err) {
          toast(err.message, "error");
        }
      } else {
        const inp = $("input-batch-folder");
        if (inp) { inp.value = ""; inp.click(); }
      }
    });

    $("input-batch-files")?.addEventListener("change", (ev) => {
      if (ev.target.files?.length) uploadFiles(ev.target.files);
    });
    $("input-batch-folder")?.addEventListener("change", (ev) => {
      if (ev.target.files?.length) uploadFiles(ev.target.files);
    });

    $("btn-batch-clear-queue")?.addEventListener("click", clearQueue);
    $("batch-check-all").addEventListener("change", (ev) => {
      bState.skipped = new Set(ev.target.checked ? [] : bState.queue.map((item) => item.id));
      renderTable();
    });
    $("btn-batch-exit")?.addEventListener("click", () => openRightDrawer(null));

    // Dropzone inside Batch Center
    const dz = $("batch-dropzone");
    if (dz) {
      ["dragenter", "dragover"].forEach((evt) => {
        dz.addEventListener(evt, (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          dz.classList.add("drag-over");
        });
      });
      ["dragleave", "drop"].forEach((evt) => {
        dz.addEventListener(evt, (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          dz.classList.remove("drag-over");
        });
      });
      dz.addEventListener("drop", (ev) => {
        if (ev.dataTransfer?.files?.length) dropFiles(ev.dataTransfer);
      });
    }

    // Unified collapsible accordion checklist
    $("batch-suffix")?.addEventListener("input", () => { bState.suffixTouched = true; });
    const listEl = $("batch-pipeline-list");
    listEl?.addEventListener("change", (ev) => {
      const pipeInp = ev.target.closest("input[data-batch-pipe]");
      if (pipeInp) {
        const op = pipeInp.dataset.batchPipe;
        if (pipeInp.checked) {
          enableOperationWithGuard(op);
          bState.expandedOp = op;
        } else {
          bState.enabledOps.delete(op);
          if (bState.expandedOp === op) bState.expandedOp = "";
        }
        syncAccordionUI();
        preview.update();
        return;
      }
      if (ev.target.closest(".batch-op-panel")) {
        syncMonoFields();
        syncScanFields();
        syncAccordionUI();
        if (ev.target.closest('[data-batch-op="mono"], [data-batch-op="scan"]')) preview.update();
      }
    });
    listEl?.addEventListener("input", (ev) => {
      if (ev.target.closest(".batch-op-panel")) {
        syncScanFields();
        syncAccordionUI();
      }
    });
    listEl?.addEventListener("click", (ev) => {
      const toggleBtn = ev.target.closest("button[data-batch-toggle]");
      if (toggleBtn) {
        const op = toggleBtn.dataset.batchToggle;
        if (!bState.enabledOps.has(op)) {
          enableOperationWithGuard(op);
          bState.expandedOp = op;
        } else {
          bState.expandedOp = bState.expandedOp === op ? "" : op;
        }
        syncAccordionUI();
        preview.update();
        return;
      }
      const resetBtn = ev.target.closest("button[data-batch-reset]");
      if (resetBtn) {
        resetOperation(resetBtn.dataset.batchReset);
      }
    });
    $("btn-batch-clear-ops")?.addEventListener("click", () => {
      resetAllOperations();
      syncAccordionUI();
      preview.update();
      toast("已取消全部批次項目（保留檔案清單）。", "info");
    });

    $("batch-wm-image-position").addEventListener("change", () => { bState.imagePosition = null; });

    // Batch Watermark controls
    document.querySelectorAll('input[name="batch-wm-type"]').forEach((r) => {
      r.addEventListener("change", () => {
        $("batch-wm-text-fields").classList.toggle("hidden", r.value === "image");
        $("batch-wm-image-fields").classList.toggle("hidden", r.value === "text");
        $("batch-wm-both-position").classList.toggle("hidden", r.value !== "both");
        syncAccordionUI();
      });
    });
    $("btn-batch-pick-wm-img")?.addEventListener("click", () => {
      const inp = $("input-batch-wm-image");
      if (inp) { inp.value = ""; inp.click(); }
    });
    $("input-batch-wm-image")?.addEventListener("change", async (ev) => {
      const f = ev.target.files?.[0];
      if (!f) return;
      const encoded = await fileToBase64(f);
      if (ev.target.files[0] !== f) return;
      bState.wmImageBase64 = encoded;
      bState.wmImageUrl = `data:${f.type || "image/png"};base64,${encoded}`;
      bState.wmImageName = f.name;
      if (!bState.enabledOps.has("watermark")) {
        enableOperationWithGuard("watermark");
      }
      syncAccordionUI();
      preview.update();
      if ($("batch-wm-img-label")) $("batch-wm-img-label").textContent = f.name;
    });
    ["batch-wm-opacity", "batch-wm-fontsize", "batch-wm-angle", "batch-wm-img-scale"].forEach((id) => {
      $(id)?.addEventListener("input", () => {
        syncBatchWatermarkReadouts();
        syncAccordionUI();
      });
    });
    document.querySelectorAll("#batch-wm-pos-grid .wm-pos-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [gx, gy] = String(btn.dataset.wmPos || "0.5,0.5").split(",").map(Number);
        bState.wmPosX = gx;
        bState.wmPosY = gy;
        preview.update();
        syncBatchWatermarkReadouts();
      });
    });

    // Batch Header/Footer quick presets
    document.querySelectorAll("[data-batch-hf-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if ($("batch-hf-fc")) $("batch-hf-fc").value = btn.dataset.batchHfPreset || "";
        if (!bState.enabledOps.has("header_footer")) {
          enableOperationWithGuard("header_footer");
        }
        syncAccordionUI();
        preview.update();
      });
    });

    // Reusable Batch Presets
    $("batch-preset-select")?.addEventListener("change", syncPresetButtons);
    $("btn-batch-preset-apply")?.addEventListener("click", () => {
      const id = $("batch-preset-select")?.value;
      if (id) applyPreset(id);
    });
    $("btn-batch-preset-save-toggle")?.addEventListener("click", () => {
      const ops = getEnabledOperations();
      if (!ops.length) {
        toast("請先勾選至少一項批次處理項目再儲存範本。", "error");
        return;
      }
      const row = $("batch-preset-save-row");
      if (!row) return;
      const willShow = row.classList.contains("hidden");
      row.classList.toggle("hidden", !willShow);
      if (willShow) {
        const inp = $("batch-preset-name");
        if (inp) {
          if (!inp.value.trim()) inp.value = ops.map((o) => OP_SHORT[o] || o).join("＋");
          inp.focus();
          inp.select();
        }
      }
    });
    $("btn-batch-preset-cancel")?.addEventListener("click", () => {
      if ($("batch-preset-save-row")) $("batch-preset-save-row").classList.add("hidden");
    });
    $("btn-batch-preset-save")?.addEventListener("click", saveCurrentPreset);
    $("batch-preset-name")?.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        saveCurrentPreset();
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        if ($("batch-preset-save-row")) $("batch-preset-save-row").classList.add("hidden");
      }
    });
    $("btn-batch-preset-del")?.addEventListener("click", deleteSelectedPreset);

    // Output directory controls
    $("btn-batch-pick-out")?.addEventListener("click", async () => {
      if (!BOOT.hasNativeDialogs) {
        toast("網頁模式會自動打包為 ZIP 供下載；Windows 桌面版可直接指定本機輸出資料夾。", "info");
        return;
      }
      try {
        const res = await apiPost("/api/dialogs/pick_batch_output_dir", {});
        if (res.cancelled) return;
        bState.outputDir = res.output_dir || "";
        syncOutputDirUI();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    $("btn-batch-clear-out")?.addEventListener("click", () => {
      bState.outputDir = "";
      syncOutputDirUI();
    });

    // Run / Cancel / Open Output / Download ZIP
    $("btn-batch-run")?.addEventListener("click", runBatchJob);
    $("btn-batch-cancel-job")?.addEventListener("click", async () => {
      if (!bState.job?.job_id) return;
      bState.stopping = bState.job.job_id;
      renderJobProgress();
      try {
        const res = await apiPost(`/api/batch/jobs/${encodeURIComponent(bState.job.job_id)}/cancel`, {});
        bState.job = res.job;
        renderJobProgress();
      } catch (err) {
        bState.stopping = "";
        toast(err.message, "error");
      }
    });
    $("btn-batch-open-out")?.addEventListener("click", async () => {
      const folder = bState.job && (bState.job.output_dir || savedFolder(bState.job));
      if (!folder) return;
      try {
        await apiPost("/api/batch/open_output_dir", { output_dir: folder });
      } catch (err) {
        toast(err.message, "error");
      }
    });
    $("btn-batch-save-folder")?.addEventListener("click", async (ev) => {
      const job = bState.job?.job_id, button = ev.currentTarget;
      if (!job) return;
      button.disabled = true;
      try {
        const res = await apiPost("/api/batch/save_folder", { job_id: job });
        if (res.cancelled) return;
        bState.saved = { job, folder: res.saved_path };
        renderJobProgress();
        showSaved(res.saved_path, "已存到資料夾");
      } catch (err) {
        toast(err.message, "error");
      } finally {
        button.disabled = false;
      }
    });
    $("btn-batch-download-zip")?.addEventListener("click", async () => {
      if (!bState.job?.job_id) return;
      if (BOOT.hasNativeDialogs) {
        try {
          const res = await apiPost("/api/batch/save_zip", { job_id: bState.job.job_id, use_dialog: true });
          if (res.cancelled) return;
          if (res.saved_path) {
            showSaved(res.saved_path, "已儲存批次結果");
            return;
          }
        } catch (err) {
          toast(err.message, "error");
          return;
        }
      }
      if (bState.job.download_url) {
        const a = document.createElement("a");
        a.href = bState.job.download_url;
        a.download = bState.job.zip_filename || "FoldPDF_批次結果.zip";
        document.body.appendChild(a);
        a.click();
        a.remove();
      }
    });

    syncAccordionUI();
    syncOutputDirUI();
    syncBatchWatermarkReadouts();
    syncPresetButtons();
  }

  return {
    init() {
      bindEvents();
    },
    onClosed() {
      preview.close();
      resetAllOperations();
      if ($("batch-preset-save-row")) $("batch-preset-save-row").classList.add("hidden");
      syncAccordionUI();
    },
    onOpened() {
      bindEvents();
      resetAllOperations();
      if ($("batch-preset-save-row")) $("batch-preset-save-row").classList.add("hidden");
      syncAccordionUI();
      setCenterView("batch");
      renderTable();
      refreshQueue();
      loadPresets();
    },
    uploadFiles,
    dropFiles,
    refreshQueue,
    // A document that is already open: its file on disk, or the dropped file itself.
    async addSource({ path, file }) {
      if (file) return uploadFiles([file]);
      try {
        const res = await apiPost("/api/batch/queue/add_paths", { paths: [path] });
        bState.queue = res.queue || [];
        if (bState.job && bState.job.status !== "running") bState.job = null;
        renderTable();
        renderJobProgress();
      } catch (err) {
        toast(err.message, "error");
      }
    },
    enable(op, options = null) {
      if (op === "scan" && options) fillScan(options);
      enableOperationWithGuard(op);
      bState.expandedOp = op;
      syncAccordionUI();
      preview.update();
    },
  };
};
