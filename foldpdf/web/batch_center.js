/* FoldPDF Multi-File & Folder Batch Processing Center */
window.createBatchCenter = function ({ BOOT, apiGet, apiPost, toast, setCenterView, openRightDrawer, state, appendWatermarkLayer }) {
  const $ = (id) => document.getElementById(id);

  const OP_SUFFIX = {
    watermark: "_浮水印",
    header_footer: "_頁碼",
    compress: "_壓縮",
    protect: "_加密",
    resize: "_統一尺寸",
    to_images: "_圖片",
  };

  const bState = {
    queue: [],
    job: null,
    pollTimer: null,
    operation: "watermark",
    outputDir: "",
    suffixTouched: false,
    wmImageBase64: "",
    wmImageUrl: "",
    imagePosition: null,
    wmPosX: 0.5,
    wmPosY: 0.5,
    bound: false,
  };

  const preview = window.createBatchPreview({ BOOT, state, bState, collectOperationOptions,
    appendWatermarkLayer, syncBatchWatermarkReadouts });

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
        meta.textContent = `共 ${bState.queue.length} 份 PDF · 約 ${totalPages} 頁 · ${fmtSize(totalBytes)}`;
      }
    }
    const runBtn = $("btn-batch-run");
    if (runBtn) {
      const running = bState.job?.status === "running";
      runBtn.disabled = running || bState.queue.length === 0;
      runBtn.textContent = running
        ? `批次處理中（${bState.job.completed} / ${bState.job.total}）…`
        : `開始批次處理（共 ${bState.queue.length} 份）`;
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
        const choose = document.createElement("button");
        choose.type = "button";
        choose.className = "batch-file-select";
        choose.title = item.name + " · " + item.source_dir;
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
        } else thumb.textContent = item.encrypted ? "加密" : "PDF";
        choose.querySelector(".batch-file-title").textContent = item.name;
        choose.querySelector("small").textContent = (item.page_count ? item.page_count + " 頁" :
          item.encrypted ? "受密碼保護" : "無法讀取") + " · " + fmtSize(item.size_bytes);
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
    if (stopBtn) stopBtn.classList.toggle("hidden", !running);

    if (running) {
      if (titleEl) titleEl.textContent = `${job.operation_label} 執行中（${job.completed} / ${job.total}）`;
      if (metaEl) metaEl.textContent = job.current_file ? `正在處理：${job.current_file}` : "準備中…";
    } else if (job.status === "cancelled") {
      if (titleEl) titleEl.textContent = `${job.operation_label} 已中止`;
      if (metaEl) metaEl.textContent = `已完成 ${job.succeeded} 份、失敗 ${job.failed} 份、未執行 ${job.cancelled_count} 份。`;
    } else if (job.status === "failed") {
      if (titleEl) titleEl.textContent = `${job.operation_label} 未能完成`;
      if (metaEl) metaEl.textContent = job.error || `共 ${job.failed} 份檔案處理失敗，請檢查各列錯誤訊息。`;
    } else {
      if (titleEl) titleEl.textContent = `${job.operation_label} 完成！`;
      let extra = "";
      if (job.operation === "compress" && job.total_input_bytes > 0 && job.total_output_bytes > 0) {
        const saved = job.total_input_bytes - job.total_output_bytes;
        const pct = ((saved / job.total_input_bytes) * 100).toFixed(1);
        extra = saved > 0
          ? ` · 總體積 ${fmtSize(job.total_input_bytes)} → ${fmtSize(job.total_output_bytes)}（共省 ${pct}%）`
          : ` · 總體積 ${fmtSize(job.total_output_bytes)}`;
      }
      const destText = job.output_dir ? ` · 已輸出至：${job.output_dir}` : " · 已打包為 ZIP 壓縮檔";
      if (metaEl) metaEl.textContent = `成功 ${job.succeeded} 份${job.failed ? `、失敗 ${job.failed} 份` : ""}${extra}${destText}`;
    }

    if (openDirBtn) openDirBtn.classList.toggle("hidden", running || !job.output_dir || job.succeeded === 0);
    if (dlZipBtn) dlZipBtn.classList.toggle("hidden", running || !job.download_url || job.succeeded === 0);
  }

  function resetBatchWatermark() {
    $("batch-wm-text").value = "";
    $("input-batch-wm-image").value = "";
    $("batch-wm-img-label").textContent = "尚未選擇圖片";
    bState.wmImageBase64 = bState.wmImageUrl = "";
    bState.wmPosX = bState.wmPosY = 0.5;
    bState.imagePosition = null;
    $("batch-wm-image-position").value = "0.18,0.16";
    syncBatchWatermarkReadouts();
    const textMode = document.querySelector('input[name="batch-wm-type"][value="text"]');
    textMode.checked = true;
    textMode.dispatchEvent(new Event("change"));
  }

  function syncOperationUI() {
    const op = $("batch-op-select")?.value || "watermark";
    if (op === "watermark" && bState.operation !== op) resetBatchWatermark();
    bState.operation = op;
    document.querySelectorAll(".batch-op-panel").forEach((el) => {
      el.classList.toggle("hidden", el.dataset.batchOp !== op);
    });
    const suffixInp = $("batch-suffix");
    if (suffixInp && !bState.suffixTouched) {
      suffixInp.value = OP_SUFFIX[op] || "_已處理";
    }
  }

  function syncOutputDirUI() {
    const label = $("batch-out-dir-label");
    const clearBtn = $("btn-batch-clear-out");
    if (label) {
      label.textContent = bState.outputDir || "預設打包為單一 ZIP 壓縮檔下載（不覆蓋原檔）";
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
    if (angVal) angVal.textContent = `${Math.round(Number($("batch-wm-angle")?.value || 35))}°`;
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

  async function uploadFiles(fileList) {
    const pdfFiles = Array.from(fileList || []).filter((f) => f && f.name.toLowerCase().endsWith(".pdf"));
    if (!pdfFiles.length) {
      toast("批次處理中心目前僅接受 PDF 檔案。", "error");
      return;
    }
    try {
      const payload = [];
      for (const f of pdfFiles) {
        const rel = f.webkitRelativePath || "";
        const sourceDir = rel && rel.includes("/") ? rel.split("/")[0] : "本機檔案";
        payload.push({
          name: f.name,
          source_dir: sourceDir,
          base64: await fileToBase64(f),
        });
      }
      const res = await apiPost("/api/batch/queue/upload", { files: payload });
      bState.queue = res.queue || [];
      if (bState.job && bState.job.status !== "running") bState.job = null;
      renderTable();
      renderJobProgress();
      toast(`已加入 ${res.added} 份 PDF 至批次處理清單。`, "success");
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

  function collectOperationOptions() {
    const op = bState.operation;
    if (op === "watermark") {
      const wmType = document.querySelector('input[name="batch-wm-type"]:checked')?.value || "text";
      const [ix, iy] = bState.imagePosition ? [bState.imagePosition.x, bState.imagePosition.y]
        : $("batch-wm-image-position").value.split(",").map(Number);
      return {
        wm_type: wmType,
        text: wmType === "image" ? "" : $("batch-wm-text").value,
        image_base64: wmType === "text" ? "" : bState.wmImageBase64,
        image_pos_x: wmType === "both" ? ix : undefined,
        image_pos_y: wmType === "both" ? iy : undefined,
        font_id: $("batch-wm-font-id")?.value || "",
        color: $("batch-wm-color")?.value || "#00695F",
        font_size: Number($("batch-wm-fontsize")?.value || 36),
        angle: Number($("batch-wm-angle")?.value || 35),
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
      toast("請先加入要處理的 PDF 檔案或資料夾。", "error");
      return;
    }
    try {
      const res = await apiPost("/api/batch/start", {
        operation: bState.operation,
        options: collectOperationOptions(),
        output_dir: bState.outputDir,
        suffix: $("batch-suffix")?.value ?? "",
      });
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
          toast(res.added ? `已加入 ${res.added} 份 PDF。` : "所選檔案皆已在清單中。", res.added ? "success" : "info");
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
          const res = await apiPost("/api/dialogs/pick_batch_folder", { recursive });
          if (res.cancelled) return;
          bState.queue = res.queue || [];
          if (bState.job && bState.job.status !== "running") bState.job = null;
          renderTable();
          renderJobProgress();
          toast(
            res.added ? `已從資料夾掃描並加入 ${res.added} 份 PDF。` : "此資料夾中找不到新的 PDF 檔案。",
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
        if (ev.dataTransfer?.files?.length) uploadFiles(ev.dataTransfer.files);
      });
    }

    // Operation switcher & suffix
    $("batch-op-select")?.addEventListener("change", syncOperationUI);
    $("batch-suffix")?.addEventListener("input", () => { bState.suffixTouched = true; });

    $("batch-wm-image-position").addEventListener("change", () => { bState.imagePosition = null; });

    // Batch Watermark controls
    document.querySelectorAll('input[name="batch-wm-type"]').forEach((r) => {
      r.addEventListener("change", () => {
        $("batch-wm-text-fields").classList.toggle("hidden", r.value === "image");
        $("batch-wm-image-fields").classList.toggle("hidden", r.value === "text");
        $("batch-wm-both-position").classList.toggle("hidden", r.value !== "both");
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
      preview.update();
      if ($("batch-wm-img-label")) $("batch-wm-img-label").textContent = f.name;
    });
    ["batch-wm-opacity", "batch-wm-fontsize", "batch-wm-angle", "batch-wm-img-scale"].forEach((id) => {
      $(id)?.addEventListener("input", syncBatchWatermarkReadouts);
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
        preview.update();
      });
    });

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
      try {
        const res = await apiPost(`/api/batch/jobs/${encodeURIComponent(bState.job.job_id)}/cancel`, {});
        bState.job = res.job;
        renderJobProgress();
      } catch (err) {
        toast(err.message, "error");
      }
    });
    $("btn-batch-open-out")?.addEventListener("click", async () => {
      if (!bState.job?.output_dir) return;
      try {
        await apiPost("/api/batch/open_output_dir", { output_dir: bState.job.output_dir });
      } catch (err) {
        toast(err.message, "error");
      }
    });
    $("btn-batch-download-zip")?.addEventListener("click", async () => {
      if (!bState.job?.job_id) return;
      if (BOOT.hasNativeDialogs) {
        try {
          const res = await apiPost("/api/batch/save_zip", { job_id: bState.job.job_id, use_dialog: true });
          if (res.cancelled) return;
          if (res.saved_path) {
            toast(`已另存批次結果：${res.saved_path}`, "success");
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

    syncOperationUI();
    syncOutputDirUI();
    syncBatchWatermarkReadouts();
  }

  return {
    init() {
      bindEvents();
    },
    onClosed() {
      preview.close();
      resetBatchWatermark();
    },
    onOpened() {
      bindEvents();
      resetBatchWatermark();
      setCenterView("batch");
      renderTable();
      refreshQueue();
    },
    uploadFiles,
    refreshQueue,
  };
};
