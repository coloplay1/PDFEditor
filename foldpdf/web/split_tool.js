/* Split & extract. The panel says which files a split makes before anything is written. */
window.createSplitTool = function ({ state, BOOT, apiPost, toast, showSaved, setLoading, formatBytes, triggerDownload, saveExportById, saveExtractedPages, showBookmarks, showFeedback }) {
  const $ = (id) => document.getElementById(id);
  const shown = 100;  // Names listed in the panel
  let timer = 0, serial = 0, resultFor = "";

  function options() {
    const mode = $("split-mode").value;
    return {
      mode,
      every_n: Number($("split-every-n").value) || 0,
      ranges: mode === "every" ? $("split-ranges").value : mode === "ranges" ? $("split-own-ranges").value : "",
      every_level: $("split-level").value === "all",
      naming: $("split-naming").value,
    };
  }

  function syncForm() {
    const { mode } = options(), marks = state.doc.bookmarks || [], task = $("split-task").value;
    // Only what belongs to the choice above is on the panel.
    const wanted = task === "split" ? ["split", mode] : ["extract"];
    for (const part of document.querySelectorAll("#drawer-split [data-split-for]")) {
      part.classList.toggle("hidden", !part.dataset.splitFor.split(" ").some((name) => wanted.includes(name)));
    }
    $("split-marks-info").textContent = marks.length ? `有 ${marks.length} 個書籤`
      : "這份文件還沒有書籤。請在每一份的第一頁加上書籤並取名，這裡就會照著拆。";
    $("btn-split-marks").textContent = marks.length ? "查看或新增書籤" : "到左側新增書籤";
    $("btn-split-marks").disabled = !state.doc.has_document;
    syncPages(task === "extract");
    $("split-level-field").classList.toggle("hidden", new Set(marks.map((mark) => mark.level)).size < 2);
    $("split-naming").querySelector('[value="title"]').closest("label").classList.toggle("hidden", mode !== "bookmarks");
    if (mode !== "bookmarks" && $("split-naming").value === "title") $("split-naming").value = "pages";
    $("split-folder-field").classList.toggle("hidden", !$("split-new-folder").checked);
  }

  // The pages of "1-3, 5", or null when it cannot be read or a page does not exist.
  function pagesOf(text, count) {
    const pages = new Set();
    for (const piece of text.split(/[,，;\s]+/).filter(Boolean)) {
      const [, from, to = from] = piece.match(/^(\d+)(?:-(\d+))?$/) || [];
      if (!from || [from, to].some((n) => Number(n) < 1 || Number(n) > count)) return null;
      for (let n = Math.min(from, to); n <= Math.max(from, to); n++) pages.add(n);
    }
    return pages;
  }

  function syncPages(extracting) {
    const count = state.doc.pages.length, pages = pagesOf($("split-ranges").value, count);
    const all = count > 0 && pages?.size === count;
    $("btn-split-all").textContent = all ? "取消全選" : "全選";
    $("btn-split-all").disabled = !count;
    $("split-pages-hint").textContent = !count ? "" : !pages ? `請檢查頁碼，這份文件是第 1 到 ${count} 頁。`
      : all ? `已全選，共 ${count} 頁。` : pages.size ? `已選 ${pages.size} 頁，共 ${count} 頁。`
        : extracting ? `尚未選擇頁面，共 ${count} 頁。` : `沒有填寫時，會拆分全部 ${count} 頁。`;
    for (const id of ["btn-run-extract", "btn-save-extract"]) $(id).disabled = !pages?.size;
  }

  const buttons = (ready) => { for (const id of ["btn-run-split-files", "btn-run-split-n"]) $(id).disabled = !ready; };

  function say(text, files = []) {
    const list = $("split-plan-files");
    $("split-plan").textContent = text;
    list.replaceChildren(...files.slice(0, shown).map((file) => {
      const row = document.createElement("li"), pages = document.createElement("span");
      row.textContent = file.name;
      row.title = `${file.name}（第 ${file.range} 頁）`;
      pages.textContent = $("split-naming").value === "pages" ? `${file.pages} 頁` : `第 ${file.range.replaceAll("+", ", ")} 頁`;
      row.append(pages);
      return row;
    }));
    if (files.length > shown) list.append(Object.assign(document.createElement("li"), { textContent: `還有 ${files.length - shown} 份…` }));
    list.classList.toggle("hidden", !files.length);
  }

  // Called whenever the panel, its options or the document may have changed.
  function sync() {
    if (state.activeDrawer !== "split") return;
    syncForm();
    // What was done with another document or other options is not the result of what is chosen now.
    if (resultFor !== resultKey()) $("split-result-box").classList.add("hidden");
    clearTimeout(timer);
    const request = ++serial;
    if (!state.doc.has_document) {
      buttons(false);
      return say("開啟 PDF 後，這裡會列出拆分的結果。");
    }
    if (options().mode === "bookmarks" && !state.doc.bookmarks?.length) {
      buttons(false);
      return say("加上書籤後，這裡會列出拆分的結果。");
    }
    timer = setTimeout(async () => {
      const wanted = options();
      if (wanted.mode === "ranges" && !wanted.ranges.trim()) {
        buttons(false);
        return say("輸入每一份的頁碼後，這裡會列出拆分的結果。");
      }
      let plan;
      try {
        plan = await apiPost("/api/doc/split_plan", wanted);
      } catch (err) {
        if (request !== serial) return;
        buttons(false);
        return say(err.message);
      }
      if (request !== serial) return;
      const last = plan.files.at(-1).pages, uneven = wanted.mode === "every" && plan.count > 1 && last !== plan.files[0].pages;
      buttons(true);
      say(`會拆成 ${plan.count} 份` + (uneven ? `，最後一份 ${last} 頁` : "") + "。" +
        (plan.left_out ? `第 ${plan.left_out.replaceAll("+", ", ")} 頁不會包含在內。` : ""), plan.files);
    }, 200);
  }

  const resultKey = () => JSON.stringify([state.activeTabId, state.doc.doc_name, $("split-task").value, options()]);

  function showResult(text, action) {
    resultFor = resultKey();
    const box = $("split-result-box"), line = document.createElement("div");
    line.textContent = text;
    box.replaceChildren(line, ...(action ? [action] : []));
    box.classList.remove("hidden");
  }

  function button(id, text, kind, click) {
    const made = Object.assign(document.createElement("button"), { type: "button", id, textContent: text, className: `btn ${kind} btn-block` });
    made.addEventListener("click", click);
    return made;
  }

  async function run(message, work) {
    setLoading(true, message);
    try {
      await work();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setLoading(false);
    }
  }

  $("btn-run-split-files").addEventListener("click", () => run(BOOT.hasNativeDialogs ? "請選擇存放位置，接著會開始拆分…" : "正在拆分…", async () => {
    const res = await apiPost("/api/tools/split", {
      ...options(), separate: true, new_folder: $("split-new-folder").checked, folder_name: $("split-folder-name").value,
    });
    if (res.cancelled) return;
    const text = `已拆分為 ${res.summary.count} 份 PDF` + (res.saved_path ? `，存到：${res.saved_path}` : "，已開始下載。");
    showResult(text, res.saved_path && button("btn-open-split-folder", "開啟資料夾", "btn-secondary", () =>
      apiPost("/api/batch/open_output_dir", { output_dir: res.saved_path }).catch((err) => toast(err.message, "error"))));
    showFeedback(`已拆分為 ${res.summary.count} 份 PDF`);
    if (res.saved_path) showSaved(res.saved_path, `已拆分為 ${res.summary.count} 份 PDF`);
    else toast(text, "success");
    for (const file of res.downloads || []) {
      triggerDownload(file.download_url, file.filename);
      await new Promise((resolve) => setTimeout(resolve, 250));  // A browser drops downloads that start at once
    }
  }));

  $("btn-run-split-n").addEventListener("click", () => run("正在拆分並打包 ZIP…", async () => {
    const res = await apiPost("/api/tools/split", { ...options(), preview_only: true });
    showFeedback(`已拆分為 ${res.summary.count} 份 PDF`);
    showResult(`已拆分為 ${res.summary.count} 份 PDF（${formatBytes(res.size_bytes)}）`,
      button("btn-save-split-zip", `另存 ${res.filename}`, "btn-primary", () => saveExportById(res.download_id, res.download_url, res.filename)));
  }));

  $("btn-save-extract").addEventListener("click", () => saveExtractedPages($("split-ranges").value.trim()));
  $("btn-split-marks").addEventListener("click", showBookmarks);
  $("btn-split-all").addEventListener("click", () => {
    const count = state.doc.pages.length, all = pagesOf($("split-ranges").value, count)?.size === count;
    $("split-ranges").value = all ? "" : count > 1 ? `1-${count}` : "1";
    sync();
  });

  $("split-mode").addEventListener("change", () => {
    // The names of the sections are why one splits by them.
    $("split-naming").value = $("split-mode").value === "bookmarks" ? "title" : "pages";
  });
  $("drawer-split").addEventListener("input", sync);
  $("drawer-split").addEventListener("change", sync);
  // A browser saves downloads where it always does.
  $("split-folder-options").classList.toggle("hidden", !BOOT.hasNativeDialogs);

  return { sync, opened() { $("split-result-box").classList.add("hidden"); sync(); } };
};
