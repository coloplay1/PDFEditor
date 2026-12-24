/* Split & extract. The panel says which files a split makes before anything is written. */
window.createSplitTool = function ({ state, BOOT, apiPost, toast, setLoading, formatBytes, triggerDownload, saveExportById, saveExtractedPages, showFeedback }) {
  const $ = (id) => document.getElementById(id);
  const shown = 100;  // Names listed in the panel
  let timer = 0, serial = 0;

  function options() {
    const mode = $("split-mode").value;
    return {
      mode,
      every_n: Number($("split-every-n").value) || 0,
      ranges: mode === "every" ? $("split-n-ranges").value : mode === "ranges" ? $("split-own-ranges").value : "",
      every_level: $("split-level").value === "all",
      naming: $("split-naming").value,
    };
  }

  function syncForm() {
    const { mode } = options(), marks = state.doc.bookmarks || [];
    for (const name of ["every", "bookmarks", "ranges"]) $(`split-by-${name}`).classList.toggle("hidden", mode !== name);
    $("split-level-field").classList.toggle("hidden", new Set(marks.map((mark) => mark.level)).size < 2);
    $("split-naming").querySelector('[value="title"]').closest("label").classList.toggle("hidden", mode !== "bookmarks");
    if (mode !== "bookmarks" && $("split-naming").value === "title") $("split-naming").value = "pages";
    $("split-folder-field").classList.toggle("hidden", !$("split-new-folder").checked);
  }

  const buttons = (ready) => { for (const id of ["btn-run-split-files", "btn-run-split-n"]) $(id).disabled = !ready; };

  function say(text, files = []) {
    const list = $("split-plan-files");
    $("split-plan").textContent = text;
    list.replaceChildren(...files.slice(0, shown).map((file) => {
      const row = document.createElement("li"), pages = document.createElement("span");
      row.textContent = file.name;
      row.title = `${file.name}（第 ${file.range} 頁）`;
      pages.textContent = `${file.pages} 頁`;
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
    clearTimeout(timer);
    const request = ++serial;
    if (!state.doc.has_document) {
      buttons(false);
      return say("開啟 PDF 後，這裡會列出拆分的結果。");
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

  function showResult(text, action) {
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
    toast(text, "success");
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

  $("btn-save-extract").addEventListener("click", () => {
    const pages = $("split-ranges").value.trim();
    if (pages) return saveExtractedPages(pages);
    toast("請輸入要抽取的頁碼。", "error");
    $("split-ranges").focus();
  });

  document.querySelectorAll("[data-all-pages]").forEach((all) => all.addEventListener("click", () => {
    const count = state.doc.pages.length;
    if (!count) return toast("請先開啟 PDF。");
    $(all.dataset.allPages).value = count > 1 ? `1-${count}` : "1";
    sync();
  }));

  $("split-mode").addEventListener("change", () => {
    // The names of the sections are why one splits by them.
    $("split-naming").value = $("split-mode").value === "bookmarks" ? "title" : "pages";
  });
  $("split-parts-card").addEventListener("input", sync);
  $("split-parts-card").addEventListener("change", sync);
  // A browser saves downloads where it always does.
  $("split-folder-options").classList.toggle("hidden", !BOOT.hasNativeDialogs);

  return { sync, opened() { $("split-result-box").classList.add("hidden"); sync(); } };
};
