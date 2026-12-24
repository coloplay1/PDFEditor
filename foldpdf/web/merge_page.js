/* The page where the files to merge are seen, put in order and taken out before anything is merged. */
window.createMergePage = function ({ state, BOOT, apiPost, toast, formatBytes, applyMergeQueue, showContextMenu, closeContextMenu }) {
  const $ = (id) => document.getElementById(id);
  const page = $("merge-prep-modal"), list = $("merge-prep-list"), viewer = $("merge-preview");
  const cards = new Map();  // By file, so that a thumbnail is drawn once, whatever happens to the order
  const selected = new Set();
  const broken = new Set();  // Could not be shown, so it most likely cannot be merged either
  const LEAST = 110, MOST = 320;
  let anchor = null, size = 170, asList = false, dragged = null, shown = null;
  try {
    size = Number(localStorage.getItem("foldpdf.mergeSize")) || size;
    asList = localStorage.getItem("foldpdf.mergeView") === "list";
  } catch { /* Not kept then */ }

  const items = () => state.mergeQueue.items || [];
  const isOpen = () => !page.classList.contains("hidden");
  const picture = (item, width, number = 1) =>
    `/api/merge/preview?id=${encodeURIComponent(item.id)}&page=${number}&w=${width}&token=${encodeURIComponent(BOOT.token)}`;
  const canShow = (item) => ["pdf", "image"].includes(item.kind) && !item.encrypted;

  async function change(path, body = {}) {
    try {
      applyMergeQueue((await apiPost(path, body)).merge_queue);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function about(item) {
    const pages = item.encrypted ? "有密碼，無法直接合併" : broken.has(item.id) ? "無法讀取，請移除或重新取得檔案" : item.pages != null ? `${item.pages} 頁` : item.kind === "office" ? "合併時轉成 PDF" : "自動偵測";
    return `${pages}・${formatBytes(item.size_bytes)}`;
  }

  function makeCard(item) {
    const card = document.createElement("div");
    card.className = "merge-card";
    card.dataset.id = item.id;
    card.draggable = true;
    card.tabIndex = -1;
    card.setAttribute("role", "option");
    const sheet = document.createElement("div");
    sheet.className = "merge-sheet";
    const placeholder = () => {
      const tag = document.createElement("span");
      tag.className = "merge-kind";
      tag.textContent = item.encrypted ? "🔒" : (item.ext || "").replace(".", "").toUpperCase() || "檔案";
      sheet.replaceChildren(tag);
    };
    if (canShow(item)) {
      const image = document.createElement("img");
      image.alt = "";
      image.loading = "lazy";
      image.draggable = false;
      image.addEventListener("error", () => {
        if (!cards.has(item.id)) return;  // Taken off the list meanwhile
        broken.add(item.id);
        card.classList.add("is-broken");
        placeholder();
        render();
      });
      image.src = picture(item, 360);
      sheet.append(image);
    } else placeholder();
    const text = document.createElement("div");
    text.className = "merge-card-text";
    text.innerHTML = '<div class="merge-name"></div><div class="merge-sub"></div>';
    const tools = document.createElement("div");
    tools.className = "merge-card-tools";
    for (const [name, title, path, action] of [
      ["zoom", "放大檢視", '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.5-4.5M8 11h6M11 8v6"/>', () => openViewer(item)],
      ["del", "移除", '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>', () => remove([item.id])],
    ]) {
      if (name === "zoom" && !canShow(item)) continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-ghost btn-icon btn-" + name;
      button.title = title;
      button.setAttribute("aria-label", title + "「" + item.name + "」");
      button.innerHTML = `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${path}</svg>`;
      button.addEventListener("click", (ev) => { ev.stopPropagation(); action(); });
      tools.append(button);
    }
    const number = document.createElement("span");
    number.className = "merge-number";
    card.append(number, sheet, text, tools);
    card.addEventListener("click", (ev) => choose(item.id, ev));
    card.addEventListener("dblclick", (ev) => { if (!ev.target.closest("button")) openViewer(item); });
    card.addEventListener("contextmenu", (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      if (!selected.has(item.id)) choose(item.id, {});
      openMenu(ev, item);
    });
    card.addEventListener("dragstart", (ev) => {
      if (!selected.has(item.id)) choose(item.id, {});
      dragged = items().map((x) => x.id).filter((id) => selected.has(id));
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("application/x-foldpdf-merge", item.id);
      list.classList.add("is-dragging");
    });
    card.addEventListener("dragend", endDrag);
    return card;
  }

  function render() {
    const now = items(), ids = new Set(now.map((item) => item.id));
    for (const [id, card] of cards) if (!ids.has(id)) { card.remove(); cards.delete(id); }
    for (const id of [...selected]) if (!ids.has(id)) selected.delete(id);
    if (!ids.has(anchor)) anchor = null;
    const mixed = now.some((item) => item.kept) && now.some((item) => !item.kept);
    now.forEach((item, index) => {
      let card = cards.get(item.id);
      if (!card) cards.set(item.id, card = makeCard(item));
      card.querySelector(".merge-number").textContent = index + 1;
      card.querySelector(".merge-name").textContent = item.name;
      card.title = item.name;
      card.querySelector(".merge-sub").textContent = (mixed && item.kept ? "上次保留・" : "") + about(item);
      if (list.children[index] !== card) list.insertBefore(card, list.children[index] || null);
    });
    $("merge-page-empty").classList.toggle("hidden", now.length > 0);
    const pages = now.reduce((sum, item) => sum + (item.pages || 0), 0), unsure = now.some((item) => item.pages == null);
    $("merge-prep-subtitle").textContent = now.length ? `${now.length} 個檔案` + (pages ? `，${unsure ? "至少" : "共"} ${pages} 頁` : "") : "";
    $("btn-prep-run").disabled = !now.length;
    $("btn-prep-undo").disabled = !state.mergeQueue.can_undo;
    showSelection();
  }

  function showSelection() {
    for (const [id, card] of cards) {
      card.classList.toggle("selected", selected.has(id));
      card.setAttribute("aria-selected", String(selected.has(id)));
    }
    $("btn-prep-remove").disabled = !selected.size;
    $("merge-page-hint").textContent = selected.size > 1 ? `已選 ${selected.size} 個檔案` : "拖曳可調整合併順序，點兩下放大檢視";
  }

  function choose(id, ev = {}) {
    const ids = items().map((item) => item.id);
    if (ev.shiftKey && anchor) {
      const [from, to] = [ids.indexOf(anchor), ids.indexOf(id)].sort((a, b) => a - b);
      if (!ev.ctrlKey) selected.clear();
      ids.slice(from, to + 1).forEach((one) => selected.add(one));
    } else if (ev.ctrlKey || ev.metaKey) {
      if (!selected.delete(id)) selected.add(id);
      anchor = id;
    } else {
      selected.clear();
      selected.add(id);
      anchor = id;
    }
    cards.get(id)?.focus({ preventScroll: true });
    showSelection();
  }

  const remove = (ids) => ids.length && change("/api/merge/remove", { ids });

  function place(moving, before) {
    const ids = items().map((item) => item.id), rest = ids.filter((id) => !moving.includes(id));
    // Among those that stay: in front of the first of them that comes at or after the place chosen
    const next = ids.slice(before).find((id) => !moving.includes(id));
    const at = next ? rest.indexOf(next) : rest.length;
    const order = [...rest.slice(0, at), ...moving, ...rest.slice(at)];
    if (order.some((id, i) => id !== ids[i])) change("/api/merge/reorder", { ordered_ids: order });
  }

  // --- Dragging ---
  function spot(ev) {
    const all = [...list.children];
    if (!all.length) return 0;
    for (const [i, card] of all.entries()) {
      const box = card.getBoundingClientRect();
      if (ev.clientY > box.bottom + 8) continue;
      if (asList ? ev.clientY < box.top + box.height / 2 : ev.clientY < box.top - 8 || ev.clientX < box.left + box.width / 2) return i;
    }
    return all.length;
  }
  function markSpot(at) {
    [...list.children].forEach((card, i) => {
      card.classList.toggle("drop-before", i === at);
      card.classList.toggle("drop-after", i === at - 1 && at === list.children.length);
    });
  }
  function endDrag() {
    dragged = null;
    list.classList.remove("is-dragging");
    markSpot(-1);
  }
  list.addEventListener("dragover", (ev) => {
    if (!dragged) return;  // Files from outside are taken by the window
    ev.preventDefault();
    ev.stopPropagation();
    ev.dataTransfer.dropEffect = "move";
    markSpot(spot(ev));
    const box = list.getBoundingClientRect(), edge = 40;
    if (ev.clientY < box.top + edge) list.scrollTop -= 14;
    else if (ev.clientY > box.bottom - edge) list.scrollTop += 14;
  });
  list.addEventListener("drop", (ev) => {
    if (!dragged) return;
    ev.preventDefault();
    ev.stopPropagation();
    const moving = dragged, at = spot(ev);
    endDrag();
    place(moving, at);
  });

  // --- Looking at one file ---
  function openViewer(item) {
    if (!canShow(item)) return toast(item.encrypted ? "有密碼的檔案無法預覽。" : "Office 檔案會在合併時轉成 PDF，合併後可以檢視。", "info");
    shown = { item, number: 1 };
    if (!viewer.open) viewer.showModal();
    drawViewer();
  }
  function drawViewer() {
    const { item, number } = shown, last = item.pages || 1;
    $("merge-preview-title").textContent = item.name;
    $("merge-preview-page").textContent = `${number} / ${last}`;
    $("merge-preview-prev").disabled = number <= 1;
    $("merge-preview-next").disabled = number >= last;
    $("merge-preview-image").src = picture(item, 1100, number);
    $("merge-preview-view").scrollTop = 0;
    $("merge-preview-view").focus();  // A button that was just disabled would lose the keys
  }
  function turn(step) {
    const next = shown.number + step;
    if (next < 1 || next > (shown.item.pages || 1)) return;
    shown.number = next;
    drawViewer();
  }
  $("merge-preview-prev").addEventListener("click", () => turn(-1));
  $("merge-preview-next").addEventListener("click", () => turn(1));
  $("merge-preview-close").addEventListener("click", () => viewer.close());
  viewer.addEventListener("click", (ev) => { if (ev.target === viewer) viewer.close(); });
  viewer.addEventListener("close", () => { $("merge-preview-image").removeAttribute("src"); });
  viewer.addEventListener("keydown", (ev) => {
    ev.stopPropagation();
    const step = { ArrowLeft: -1, PageUp: -1, ArrowRight: 1, PageDown: 1 }[ev.key];
    if (step) { ev.preventDefault(); turn(step); }
  });

  // --- Size and kind of view ---
  function applyView() {
    size = Math.max(LEAST, Math.min(MOST, size));
    list.style.setProperty("--merge-w", size + "px");
    list.classList.toggle("as-list", asList);
    $("merge-size").value = size;
    $("merge-size-row").classList.toggle("invisible", asList);
    $("btn-merge-as-grid").setAttribute("aria-pressed", String(!asList));
    $("btn-merge-as-list").setAttribute("aria-pressed", String(asList));
    try {
      localStorage.setItem("foldpdf.mergeSize", String(size));
      localStorage.setItem("foldpdf.mergeView", asList ? "list" : "grid");
    } catch { /* Not kept then */ }
  }
  const resize = (step) => { size += step; applyView(); };
  $("merge-size").addEventListener("input", (ev) => { size = Number(ev.target.value); applyView(); });
  $("btn-merge-smaller").addEventListener("click", () => resize(-30));
  $("btn-merge-larger").addEventListener("click", () => resize(30));
  $("btn-merge-as-grid").addEventListener("click", () => { asList = false; applyView(); });
  $("btn-merge-as-list").addEventListener("click", () => { asList = true; applyView(); });
  list.addEventListener("wheel", (ev) => {
    if (!ev.ctrlKey || asList) return;
    ev.preventDefault();
    resize(ev.deltaY < 0 ? 20 : -20);
  }, { passive: false });

  function openMenu(ev, item) {
    const ids = items().map((one) => one.id), chosen = ids.filter((id) => selected.has(id)), many = chosen.length > 1;
    showContextMenu(ev, many ? `已選 ${chosen.length} 個檔案` : item.name, [
      { ico: "🔍", label: "放大檢視", disabled: many || !canShow(item), action: () => openViewer(item) },
      { sep: true },
      { ico: "⇤", label: "移到最前面", action: () => place(chosen, 0) },
      { ico: "⇥", label: "移到最後面", action: () => place(chosen, ids.length) },
      { sep: true },
      { ico: "＋", label: "放大縮圖", disabled: asList || size >= MOST, action: () => resize(30) },
      { ico: "−", label: "縮小縮圖", disabled: asList || size <= LEAST, action: () => resize(-30) },
      { sep: true },
      { ico: "↶", label: "復原", disabled: !state.mergeQueue.can_undo, action: () => change("/api/merge/undo") },
      { ico: "✕", label: many ? "移除這些檔案" : "移除", danger: true, action: () => remove(chosen) },
    ]);
  }

  // --- Keys. The page behind does not get them ---
  function handleKey(ev) {
    if (!isOpen() || viewer.open || ev.isComposing || document.querySelector("dialog[open]")) return;
    const menuOpen = !$("pdf-context-menu").classList.contains("hidden");
    if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      if (menuOpen) return closeContextMenu();
      selected.clear();
      return showSelection();
    }
    if (/^(INPUT|SELECT|TEXTAREA)$/.test(ev.target.tagName) && ev.target.type !== "checkbox" && ev.target.type !== "range") return ev.stopPropagation();
    const ids = items().map((item) => item.id), ctrl = ev.ctrlKey || ev.metaKey, key = ev.key.toLowerCase();
    const chosen = ids.filter((id) => selected.has(id));
    let action = null;
    if (ctrl && key === "a") action = () => { ids.forEach((id) => selected.add(id)); showSelection(); };
    else if (ctrl && key === "z") action = () => state.mergeQueue.can_undo && change("/api/merge/undo");
    else if (ev.key === "Delete") action = () => remove(chosen);
    else if (ev.key === "Enter" && !ev.target.closest?.("button") && chosen.length === 1) action = () => openViewer(items().find((item) => item.id === chosen[0]));
    else if (/^Arrow/.test(ev.key) && ids.length && ev.target.type !== "range") {
      const across = asList ? 1 : Math.max(1, [...list.children].filter((card) => card.offsetTop === list.children[0].offsetTop).length);
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -across, ArrowDown: across }[ev.key];
      if (ev.altKey) action = () => {
        if (!chosen.length) return;
        const first = ids.indexOf(chosen[0]), last = ids.indexOf(chosen[chosen.length - 1]);
        place(chosen, step < 0 ? Math.max(0, first + step) : Math.min(ids.length, last + 1 + step));
      };
      else action = () => {
        const last = [...selected].pop(), at = last ? ids.indexOf(last) + step : 0;
        const id = ids[Math.max(0, Math.min(ids.length - 1, at))];
        choose(id, { shiftKey: ev.shiftKey });
        cards.get(id)?.scrollIntoView({ block: "nearest" });
      };
    }
    // Shortcuts of the documents would work on what cannot be seen now.
    if (action || ctrl) ev.preventDefault();
    if (ev.key !== "F1") ev.stopPropagation();
    action?.();
  }
  document.addEventListener("keydown", handleKey, true);
  list.addEventListener("click", (ev) => {
    if (ev.target === list) { selected.clear(); showSelection(); }
  });

  $("btn-prep-undo").addEventListener("click", () => change("/api/merge/undo"));
  $("btn-prep-remove").addEventListener("click", () => remove([...selected]));
  $("merge-sort").addEventListener("change", (ev) => {
    const [by, reverse] = ev.target.value.split(":");
    ev.target.value = "";
    if (by === "turn") return change("/api/merge/reorder", { ordered_ids: items().map((item) => item.id).reverse() });
    if (by) change("/api/merge/sort", { by, reverse: reverse === "down" });
  });
  applyView();

  return {
    render,
    isOpen,
    opened() {
      selected.clear();
      render();
      list.scrollTop = 0;
      $("btn-prep-run").focus({ preventScroll: true });
    },
  };
};
