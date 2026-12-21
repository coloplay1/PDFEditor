/* Local workspace controls. Server-owned data persists across loopback ports. */
window.createWorkspace = function ({ state, Editor, prefs, apiPost, toast, openRecent,
  applyDocState, filterToolRail, saveCurrentDocument, switchDocTab, isBusy }) {
  const $ = id => document.getElementById(id);
  const send = (name, payload) => apiPost("/api/workspace/" + name, payload);
  const report = err => toast(err.message, "error");
  let writes = Promise.resolve();
  function savePrefs(change) {
    Object.assign(prefs, change);
    writes = writes.then(() => send("settings", change)).catch(report);
    return writes;
  }

  function action(text, title, click) {
    const button = document.createElement("button");
    button.className = "btn btn-xs btn-ghost";
    button.textContent = text;
    button.title = title;
    button.setAttribute("aria-label", title);
    button.onclick = click;
    return button;
  }

  // Reuse the original buttons so all existing handlers, labels and badges survive.
  const railList = $("tool-rail-list");
  const tools = new Map(Array.from(railList.querySelectorAll(".rail-item"),
    btn => [btn.dataset.openDrawer || btn.dataset.action, btn]));
  const defaults = [...tools.keys()];
  const ordered = order => [...new Set([...(order || []), ...defaults])].filter(key => tools.has(key));
  function visualOrder() {
    const stars = new Set(prefs.favorites);
    return ordered(prefs.order).sort((a, b) => Number(stars.has(b)) - Number(stars.has(a)));
  }
  function layout() {
    const stars = new Set(prefs.favorites);
    for (const key of visualOrder()) {
      const item = tools.get(key);
      item.classList.toggle("favorite", stars.has(key));
      item.dataset.excluded = String(!!prefs.hidden?.includes(key));
      railList.append(item);
    }
    filterToolRail();
  }

  // Long-press on any right-rail tool to drag it up or down directly (works in compact and expanded modes).
  if (railList?.addEventListener) {
    let railDrag = null;
    let suppressRailClickUntil = 0;

    const clearDropIndicators = () => {
      railList.querySelectorAll(".rail-drop-before, .rail-drop-after").forEach(el => {
        el.classList.remove("rail-drop-before", "rail-drop-after");
      });
    };

    const endRailDrag = (commit) => {
      if (!railDrag) return;
      const d = railDrag;
      railDrag = null;
      if (d.timer) clearTimeout(d.timer);
      clearDropIndicators();
      d.item.classList.remove("rail-dragging");
      railList.classList.remove("rail-reordering");
      try {
        if (d.active && d.item.hasPointerCapture?.(d.pointerId)) {
          d.item.releasePointerCapture(d.pointerId);
        }
      } catch (_e) {}
      if (!d.active) return;
      suppressRailClickUntil = Date.now() + 400;
      if (!commit || !d.targetKey || d.targetKey === d.key) return;
      const order = visualOrder();
      const stars = new Set(prefs.favorites);
      const fromIdx = order.indexOf(d.key);
      if (fromIdx === -1) return;
      order.splice(fromIdx, 1);
      const targetIdx = order.indexOf(d.targetKey);
      if (targetIdx === -1) return;
      const insertIdx = targetIdx + (d.placeAfter ? 1 : 0);
      order.splice(insertIdx, 0, d.key);
      if (stars.size) {
        const prev = order[insertIdx - 1];
        const next = order[insertIdx + 1];
        if (!stars.has(d.key) && next && stars.has(next)) stars.add(d.key);
        else if (stars.has(d.key) && prev && !stars.has(prev)) stars.delete(d.key);
      }
      savePrefs({ order, favorites: [...stars] });
      layout();
    };

    const updateRailDropTarget = (clientY) => {
      if (!railDrag?.active) return;
      const listRect = railList.getBoundingClientRect();
      if (clientY < listRect.top + 28) railList.scrollTop -= 10;
      else if (clientY > listRect.bottom - 28) railList.scrollTop += 10;
      const visible = Array.from(railList.querySelectorAll(".rail-item")).filter(
        el => el.dataset.excluded !== "true" && !el.classList.contains("hidden") && el.offsetParent !== null
      );
      if (!visible.length) return;
      let target = visible[visible.length - 1];
      let placeAfter = true;
      for (const el of visible) {
        const r = el.getBoundingClientRect();
        if (clientY < r.top + r.height / 2) {
          target = el;
          placeAfter = false;
          break;
        }
        if (clientY <= r.bottom) {
          target = el;
          placeAfter = true;
          break;
        }
      }
      const targetKey = target.dataset.openDrawer || target.dataset.action;
      railDrag.targetKey = targetKey;
      railDrag.placeAfter = placeAfter;
      clearDropIndicators();
      if (targetKey && targetKey !== railDrag.key) {
        target.classList.add(placeAfter ? "rail-drop-after" : "rail-drop-before");
      }
    };

    railList.addEventListener("pointerdown", ev => {
      if (ev.button !== 0) return;
      if ($("tool-search-input")?.value?.trim()) return;
      const item = ev.target?.closest?.(".rail-item");
      if (!item || !railList.contains(item)) return;
      const key = item.dataset.openDrawer || item.dataset.action;
      if (!key || !tools.has(key)) return;
      endRailDrag(false);
      const d = {
        key, item, pointerId: ev.pointerId,
        startX: ev.clientX, startY: ev.clientY, lastY: ev.clientY,
        active: false, targetKey: null, placeAfter: false, timer: null,
      };
      d.timer = setTimeout(() => {
        if (railDrag !== d) return;
        d.timer = null;
        d.active = true;
        item.classList.add("rail-dragging");
        railList.classList.add("rail-reordering");
        try { item.setPointerCapture?.(d.pointerId); } catch (_e) {}
        updateRailDropTarget(d.lastY);
      }, 240);
      railDrag = d;
    });

    railList.addEventListener("pointermove", ev => {
      if (!railDrag || ev.pointerId !== railDrag.pointerId) return;
      railDrag.lastY = ev.clientY;
      if (!railDrag.active) {
        if (Math.hypot(ev.clientX - railDrag.startX, ev.clientY - railDrag.startY) > 8) {
          endRailDrag(false);
        }
        return;
      }
      ev.preventDefault();
      updateRailDropTarget(ev.clientY);
    });

    railList.addEventListener("pointerup", ev => {
      if (!railDrag || ev.pointerId !== railDrag.pointerId) return;
      endRailDrag(true);
    });

    railList.addEventListener("pointercancel", ev => {
      if (!railDrag || ev.pointerId !== railDrag.pointerId) return;
      endRailDrag(false);
    });

    railList.addEventListener("click", ev => {
      if (Date.now() < suppressRailClickUntil) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
      }
    }, true);

    window.addEventListener?.("keydown", ev => {
      if (ev.key === "Escape" && railDrag?.active) {
        ev.preventDefault();
        endRailDrag(false);
      }
    });
  }

  // Long-press drag-to-reorder on the "所有工具" Tools Hub cards, persisted locally per PC.
  const hubGrid = $("tools-hub-grid");
  const hubResetBtn = $("btn-reset-tools-hub");
  if (hubGrid?.querySelectorAll) {
    const hubCards = new Map(
      Array.from(hubGrid.querySelectorAll(".quick-card"), card => [
        card.dataset.openDrawer || card.dataset.action,
        card,
      ]).filter(([k]) => Boolean(k))
    );
    const hubDefaults = [...hubCards.keys()];
    const hubOrdered = order =>
      [...new Set([...(order || []), ...hubDefaults])].filter(key => hubCards.has(key));

    const isCustomHubOrder = () => {
      const cur = hubOrdered(prefs.hubOrder);
      return cur.some((k, i) => k !== hubDefaults[i]);
    };

    const layoutHub = () => {
      for (const key of hubOrdered(prefs.hubOrder)) {
        const card = hubCards.get(key);
        if (card) hubGrid.append(card);
      }
      if (hubResetBtn) hubResetBtn.classList.toggle("hidden", !isCustomHubOrder());
    };
    layoutHub();

    if (hubResetBtn?.addEventListener) {
      hubResetBtn.addEventListener("click", () => {
        savePrefs({ hubOrder: [] });
        layoutHub();
        toast("已還原所有工具預設順序。", "info");
      });
    }

    if (hubGrid.addEventListener) {
      let hubDrag = null;
      let suppressHubClickUntil = 0;

      const clearHubDrop = () => {
        hubGrid.querySelectorAll(".hub-drop-before, .hub-drop-after").forEach(el => {
          el.classList.remove("hub-drop-before", "hub-drop-after");
        });
      };

      const updateHubDropTarget = (clientX, clientY) => {
        if (!hubDrag || !hubDrag.active) return;
        clearHubDrop();
        const others = Array.from(hubGrid.querySelectorAll(".quick-card")).filter(el => el !== hubDrag.card);
        if (!others.length) return;
        let target = null;
        let bestDist = Infinity;
        for (const el of others) {
          const r = el.getBoundingClientRect();
          if (clientX >= r.left && clientX <= r.right && clientY >= r.top && clientY <= r.bottom) {
            target = el;
            bestDist = 0;
            break;
          }
          const cx = Math.max(r.left, Math.min(clientX, r.right));
          const cy = Math.max(r.top, Math.min(clientY, r.bottom));
          const dist = Math.hypot(clientX - cx, clientY - cy);
          if (dist < bestDist) {
            bestDist = dist;
            target = el;
          }
        }
        if (!target) return;
        const rect = target.getBoundingClientRect();
        const after = clientX >= rect.left + rect.width / 2;
        target.classList.add(after ? "hub-drop-after" : "hub-drop-before");
        hubDrag.targetKey = target.dataset.openDrawer || target.dataset.action;
        hubDrag.placeAfter = after;
      };

      const endHubDrag = (commit) => {
        if (!hubDrag) return;
        const d = hubDrag;
        hubDrag = null;
        if (d.timer) clearTimeout(d.timer);
        clearHubDrop();
        d.card.classList.remove("hub-card-dragging");
        hubGrid.classList.remove("hub-reordering");
        try {
          if (d.active && d.card.hasPointerCapture?.(d.pointerId)) {
            d.card.releasePointerCapture(d.pointerId);
          }
        } catch (_e) {}
        if (!d.active) return;
        suppressHubClickUntil = Date.now() + 450;
        if (!commit || !d.targetKey || d.targetKey === d.key) return;
        const nextOrder = hubOrdered(prefs.hubOrder).filter(k => k !== d.key);
        let insertAt = nextOrder.indexOf(d.targetKey);
        if (insertAt < 0) return;
        if (d.placeAfter) insertAt += 1;
        nextOrder.splice(insertAt, 0, d.key);
        savePrefs({ hubOrder: nextOrder });
        layoutHub();
        toast("已儲存工具排列順序。", "info");
      };

      hubGrid.addEventListener("pointerdown", ev => {
        if (ev.button !== 0 || ev.isPrimary === false) return;
        const card = ev.target?.closest?.(".quick-card");
        if (!card || !hubGrid.contains(card)) return;
        const key = card.dataset.openDrawer || card.dataset.action;
        if (!key || !hubCards.has(key)) return;
        const d = {
          card,
          key,
          pointerId: ev.pointerId,
          startX: ev.clientX,
          startY: ev.clientY,
          lastX: ev.clientX,
          lastY: ev.clientY,
          active: false,
          targetKey: null,
          placeAfter: false,
          timer: null,
        };
        d.timer = setTimeout(() => {
          if (hubDrag !== d) return;
          d.active = true;
          card.classList.add("hub-card-dragging");
          hubGrid.classList.add("hub-reordering");
          try { card.setPointerCapture?.(d.pointerId); } catch (_e) {}
          updateHubDropTarget(d.lastX, d.lastY);
        }, 220);
        hubDrag = d;
      });

      hubGrid.addEventListener("pointermove", ev => {
        if (!hubDrag || ev.pointerId !== hubDrag.pointerId) return;
        hubDrag.lastX = ev.clientX;
        hubDrag.lastY = ev.clientY;
        if (!hubDrag.active) {
          if (Math.hypot(ev.clientX - hubDrag.startX, ev.clientY - hubDrag.startY) > 10) {
            endHubDrag(false);
          }
          return;
        }
        ev.preventDefault();
        updateHubDropTarget(ev.clientX, ev.clientY);
      });

      hubGrid.addEventListener("pointerup", ev => {
        if (!hubDrag || ev.pointerId !== hubDrag.pointerId) return;
        endHubDrag(true);
      });

      hubGrid.addEventListener("pointercancel", ev => {
        if (!hubDrag || ev.pointerId !== hubDrag.pointerId) return;
        endHubDrag(false);
      });

      hubGrid.addEventListener("click", ev => {
        if (Date.now() < suppressHubClickUntil) {
          ev.preventDefault();
          ev.stopImmediatePropagation();
        }
      }, true);

      window.addEventListener?.("keydown", ev => {
        if (ev.key === "Escape" && hubDrag?.active) {
          ev.preventDefault();
          endHubDrag(false);
        }
      });
    }
  }

  // Edit tool bar position: sleek horizontal top bar (default) or classic left vertical rail.
  const editRailEl = $("edit-rail");
  const editRailPosSel = $("select-edit-rail-pos");
  const applyEditRailPosition = (pos) => {
    const mode = pos === "left" ? "left" : "top";
    if (editRailPosSel) editRailPosSel.value = mode;
    if (!editRailEl) return;
    const workspaceEl = document.querySelector?.(".workspace");
    if (!workspaceEl) return;
    if (mode === "left") {
      editRailEl.classList.remove("edit-rail-top");
      if (editRailEl.parentElement !== workspaceEl) {
        workspaceEl.prepend(editRailEl);
      }
    } else {
      editRailEl.classList.add("edit-rail-top");
      if (workspaceEl.parentElement && editRailEl.parentElement !== workspaceEl.parentElement) {
        workspaceEl.parentElement.insertBefore(editRailEl, workspaceEl);
      }
    }
  };
  applyEditRailPosition(prefs.editRailPosition || "top");
  if (editRailPosSel?.addEventListener) {
    editRailPosSel.addEventListener("change", () => {
      const mode = editRailPosSel.value === "left" ? "left" : "top";
      applyEditRailPosition(mode);
      savePrefs({ editRailPosition: mode });
      toast(mode === "top" ? "編輯工具列已移至上方精簡列。" : "編輯工具列已切回左側直排。", "info");
    });
  }

  let config;
  function renderTools(focus) {
    const box = $("custom-tools-list");
    box.replaceChildren();
    const move = (key, index) => {
      config.order.splice(config.order.indexOf(key), 1);
      config.order.splice(index, 0, key);
      renderTools(key);
    };
    config.order.forEach((key, index) => {
      const row = document.createElement("div");
      row.className = "work-row";
      row.draggable = true;
      row.ondragstart = e => e.dataTransfer.setData("application/x-foldpdf-tool", key);
      row.ondragover = e => e.preventDefault();
      row.ondrop = e => {
        e.preventDefault();
        const source = e.dataTransfer.getData("application/x-foldpdf-tool");
        if (source !== key && tools.has(source)) move(source, index);
      };
      const title = tools.get(key).title;
      const label = document.createElement("label");
      const visible = document.createElement("input");
      visible.type = "checkbox";
      visible.checked = !config.hidden.has(key);
      visible.onchange = () => {
        if (visible.checked) config.hidden.delete(key);
        else {
          config.hidden.add(key);
          config.stars.delete(key);
        }
        renderTools();
      };
      label.append(visible, title);
      const star = action(config.stars.has(key) ? "★" : "☆", title + " 加入或移除最愛", () => {
        if (config.stars.has(key)) config.stars.delete(key);
        else {
          config.stars.add(key);
          config.hidden.delete(key);
        }
        renderTools();
      });
      star.setAttribute("aria-pressed", String(config.stars.has(key)));
      const up = action("↑", "上移" + title, () => move(key, index - 1));
      const down = action("↓", "下移" + title, () => move(key, index + 1));
      up.disabled = !index;
      down.disabled = index === defaults.length - 1;
      row.append("⠿", label, star, up, down);
      box.append(row);
      if (key === focus) row.scrollIntoView({ block: "nearest" });
    });
    $("tools-save").disabled = config.order.every(k => config.hidden.has(k));
  }

  $("customize-tools").onclick = () => {
    config = { order: ordered(prefs.order), hidden: new Set(prefs.hidden), stars: new Set(prefs.favorites) };
    renderTools();
    $("tools-dialog").showModal();
  };
  $("tools-default").onclick = () => {
    config = { order: [...defaults], hidden: new Set(), stars: new Set() };
    renderTools();
  };
  $("tools-cancel").onclick = () => $("tools-dialog").close();
  $("tools-save").onclick = () => {
    savePrefs({ order: config.order, hidden: [...config.hidden], favorites: [...config.stars] });
    layout();
    $("tools-dialog").close();
  };

  let homeRecentCache = [];
  let homeFilter = "recent"; // "recent" | "pinned"

  function formatHomeSize(bytes) {
    if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "—";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function formatHomeTime(epochSec) {
    if (!epochSec) return "—";
    const d = new Date(epochSec * 1000);
    if (Number.isNaN(d.getTime())) return "—";
    const now = new Date();
    const pad = n => String(n).padStart(2, "0");
    if (d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate()) {
      return `今天 ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    }
    if (d.getFullYear() === now.getFullYear()) {
      return `${d.getMonth() + 1}月${d.getDate()}日`;
    }
    return `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())}`;
  }

  function renderHomeRecentTable() {
    const rows = Array.isArray(homeRecentCache) ? homeRecentCache : [];
    const rememberOn = prefs.remember !== false;
    const pinnedCount = rows.filter(r => r.pinned).length;
    if ($("home-recent-count")) $("home-recent-count").textContent = String(rememberOn ? rows.length : 0);
    if ($("home-pinned-count")) $("home-pinned-count").textContent = String(rememberOn ? pinnedCount : 0);
    if ($("home-recent-title")) {
      $("home-recent-title").textContent = homeFilter === "pinned" ? "已加星號（釘選）" : "最近開啟";
    }
    document.querySelectorAll?.("[data-home-filter]").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.homeFilter === homeFilter);
    });

    const query = ($("home-recent-search")?.value || "").trim().toLowerCase();
    const visible = rememberOn
      ? rows.filter(r => {
          if (homeFilter === "pinned" && !r.pinned) return false;
          if (!query) return true;
          const name = String(r.path || "").split(/[\\/]/).pop().toLowerCase();
          return name.includes(query);
        })
      : [];

    const section = $("recent-section");
    const list = $("recent-list");
    const cols = $("home-recent-cols");
    const emptyBox = $("home-recent-empty");
    const emptyMsg = $("home-recent-empty-msg");
    const clearBtn = $("clear-recent");
    // For minimal test harnesses without the redesigned home table elements, keep legacy toggle behavior.
    if (!emptyBox) {
      section?.classList.toggle("hidden", !rows.length || !rememberOn);
    } else {
      section?.classList.toggle("hidden", false);
      cols?.classList.toggle("hidden", !visible.length);
      emptyBox.classList.toggle("hidden", visible.length > 0);
      if (clearBtn) clearBtn.disabled = !rows.length;
      if (emptyMsg) {
        if (!rememberOn) {
          emptyMsg.textContent = "已停用「記住最近開啟的本機檔案」（可於右上角設定重新啟用）。仍可直接拖曳檔案至此開啟。";
        } else if (homeFilter === "pinned" && !pinnedCount) {
          emptyMsg.textContent = "尚未釘選任何檔案。點選最近開啟清單右側的星號即可加入常用釘選。";
        } else if (query) {
          emptyMsg.textContent = `找不到名稱包含「${query}」的最近開啟檔案。`;
        } else {
          emptyMsg.textContent = "尚無最近開啟的檔案。可直接將 PDF、圖片或 Office 檔案拖曳至此，或點下方按鈕開啟。";
        }
      }
    }

    if (!list) return;
    list.replaceChildren();
    visible.forEach(({ id, path, pinned, opened_at, size_bytes }) => {
      const fileName = String(path || "").split(/[\\/]/).pop() || path;
      if (!emptyBox) {
        const row = document.createElement("div");
        row.className = "work-row";
        const file = action(fileName, path, () => openRecent(path));
        file.classList.toggle("work-file", true);
        row.append(file, action(pinned ? "取消釘選" : "釘選", pinned ? "取消釘選" : "釘選",
          () => recent("pin", id)), action("移除", "從清單移除", () => recent("remove", id)));
        list.append(row);
        return;
      }

      const row = document.createElement("div");
      row.className = "home-recent-row";

      const nameCell = document.createElement("div");
      nameCell.className = "home-recent-name-cell";
      const badge = document.createElement("span");
      badge.className = "home-pdf-badge";
      const ext = (fileName.match(/\.([^.]+)$/)?.[1] || "PDF").toUpperCase().slice(0, 4);
      badge.textContent = ext;

      const meta = document.createElement("div");
      meta.className = "home-recent-name-meta";
      const fileBtn = action(fileName, path, () => openRecent(path));
      fileBtn.classList.toggle("work-file", true);
      const sub = document.createElement("span");
      sub.className = "home-recent-sub";
      sub.title = path;
      sub.textContent = path;
      meta.append(fileBtn, sub);
      nameCell.append(badge, meta);

      const timeCell = document.createElement("span");
      timeCell.className = "home-recent-time";
      timeCell.textContent = formatHomeTime(opened_at);

      const sizeCell = document.createElement("span");
      sizeCell.className = "home-recent-size";
      sizeCell.textContent = formatHomeSize(size_bytes);

      const actCell = document.createElement("div");
      actCell.className = "home-recent-actions";
      const pinBtn = action(pinned ? "★ 已釘選" : "☆ 釘選", pinned ? "取消釘選" : "釘選到已加星號", () => recent("pin", id));
      pinBtn.classList.toggle("home-pin-btn", true);
      pinBtn.classList.toggle("is-pinned", !!pinned);
      const rmBtn = action("移除", "從清單移除", () => recent("remove", id));
      actCell.append(pinBtn, rmBtn);

      row.append(nameCell, timeCell, sizeCell, actCell);
      list.append(row);
    });
  }

  function recentList(rows) {
    homeRecentCache = Array.isArray(rows) ? rows : [];
    renderHomeRecentTable();
  }

  document.querySelectorAll?.("[data-home-filter]").forEach(btn => {
    btn.addEventListener?.("click", () => {
      homeFilter = btn.dataset.homeFilter === "pinned" ? "pinned" : "recent";
      renderHomeRecentTable();
    });
  });
  const homeSearchEl = $("home-recent-search");
  if (homeSearchEl?.addEventListener) {
    homeSearchEl.addEventListener("input", () => renderHomeRecentTable());
  }

  async function recent(action, id) {
    try {
      const result = await send("recent", action ? { action, id } : {});
      recentList(result.recent);
    } catch (err) { report(err); }
  }
  $("clear-recent").onclick = () => {
    if (confirm("清除所有開啟紀錄，包含釘選項目？原始檔案會保留。")) recent("clear");
  };

  async function recover(id, discard) {
    if (discard && !confirm("確定永久刪除這份復原草稿？")) return;
    try {
      const res = await send("recover", { id, discard });
      if (!discard) {
        state.selectedUids.clear();
        state.currentUid = res.edits.current;
        applyDocState(res.document, { switchToReader: true, restored: res.edits });
        toast("草稿已復原，請另存 PDF。", "success");
      }
      recoveries();
    } catch (err) { report(err); }
  }

  async function recoveries() {
    try {
      const { recoveries: rows } = await send("recoveries");
      $("recover-section").classList.toggle("hidden", !rows.length);
      $("recover-list").replaceChildren();
      for (const { id, name, time } of rows) {
        const row = document.createElement("div");
        row.className = "work-row";
        const file = document.createElement("span");
        file.className = "work-file";
        file.textContent = name;
        row.append(file, new Date(time * 1000).toLocaleString("zh-TW"),
          action("復原", "復原草稿", () => recover(id, false)),
          action("刪除", "刪除草稿", () => recover(id, true)));
        $("recover-list").append(row);
      }
      if (rows.length && state.centerView !== "home") toast("首頁有可復原的編輯草稿。");
    } catch (err) { report(err); }
  }

  // Keep one in-flight snapshot per workspace. Revisions stop a delayed request
  // from overwriting a saved, reordered or closed document with stale overlays.
  const sent = new Map();
  let backingUp = false, backupFailed = false, exiting = false;
  async function checkpoint() {
    if (backingUp || exiting || prefs.recovery === false || isBusy()) return;
    backingUp = true;
    try {
      for (const tab of state.tabs) {
        const id = tab.tab_id;
        const edits = Editor.recoverySnapshot(id);
        const dirty = tab.dirty || edits.drafts.length || edits.redactions.length;
        if (!dirty && !sent.has(id)) continue;
        const data = { tab_id: id, revision: tab.revision, ...edits };
        const key = JSON.stringify(data);
        if (sent.get(id) === key) continue;
        const res = await send("checkpoint", { ...data, current: id === state.activeTabId ? state.currentUid : null });
        if (res.status === "stale") continue;
        if (res.status === "private" && !sent.has(id)) toast("受保護的文件不建立復原草稿，請記得儲存。");
        if (dirty) sent.set(id, key);
        else sent.delete(id);
      }
      for (const id of sent.keys()) if (!state.tabs.some(t => t.tab_id === id)) sent.delete(id);
      backupFailed = false;
    } catch {
      if (!backupFailed) toast("本機草稿備份失敗，請立即另存 PDF。", "error");
      backupFailed = true;
    } finally { backingUp = false; }
  }
  setInterval(checkpoint, 1800);
  for (const [id, key] of [["pref-recent", "remember"], ["pref-recovery", "recovery"]]) {
    const box = $(id);
    box.checked = prefs[key] !== false;
    box.onchange = async () => {
      if (!box.checked && !confirm(key === "remember" ? "關閉並清除開啟紀錄與釘選？" :
        "關閉並移除目前分頁的復原備份？意外退出時將無法復原。")) {
        box.checked = true;
        return;
      }
      await savePrefs({ [key]: box.checked });
      if (key === "remember") recent();
      else sent.clear();
    };
  }

  const dirtyTabs = () => state.tabs.filter(t => t.dirty || Editor.pending(t.tab_id).total);
  const dialog = $("exit-dialog");
  let showing = false, closingTabs = false, bulkSaving = false;
  const normalHint = $("exit-hint").textContent;
  let confirmedTabs = [], pendingUpdate = null, discardSnapshot, keepTabId = null;
  const closingDirty = () => dirtyTabs().filter(t => t.tab_id !== keepTabId);

  async function saveAll(except = null) {
    if (bulkSaving || isBusy()) return false;
    Editor.finishInline();
    const original = state.activeTabId;
    const changed = dirtyTabs().filter(t => t.tab_id !== except);
    bulkSaving = true;
    try {
      for (const { tab_id: id } of changed) {
        if (state.activeTabId !== id) await switchDocTab(id);
        if (state.activeTabId !== id || !await saveCurrentDocument()) return false;
      }
      if (state.activeTabId !== original && state.tabs.some(t => t.tab_id === original)) {
        await switchDocTab(original);
      }
      if (!showing) toast(changed.length ? "已儲存 " + changed.length + " 份文件。" : "沒有待儲存的變更。");
      return true;
    } finally { bulkSaving = false; }
  }
  async function finishExit(discard = false) {
    if (!discard && closingDirty().length) throw new Error("還有未儲存的文件。");
    if (confirmedTabs.join() !== state.tabs.map(t => t.tab_id).join()) {
      throw new Error("分頁已變更，請重新確認。");
    }
    if (closingTabs) {
      const res = await apiPost("/api/tabs/close_all", {
        tabs: discard ? discardSnapshot : state.tabs, discard, keep_tab_id: keepTabId,
      });
      state.selectedUids.clear();
      state.currentUid = null;
      applyDocState(res.document, { switchToReader: !!keepTabId });
      return;
    }
    await writes;
    // A new document or revision must be confirmed again before discarding.
    const tabs = discard ? discardSnapshot : state.tabs;
    if (discard && JSON.stringify(tabs) !== JSON.stringify(state.tabs)) {
      throw new Error("文件狀態已變更，請重新確認。");
    }
    exiting = true;
    try { await send("exit", { tabs, discard, update: pendingUpdate }); }
    catch (err) { exiting = false; throw err; }
  }
  async function requestExit(tabsOnly = false, update = null, keep = null) {
    if (exiting || showing || bulkSaving || isBusy()) return;
    keepTabId = tabsOnly ? keep : null;
    pendingUpdate = update;
    dialog.classList.toggle("updating", !!update);
    $("exit-discard").textContent = update ? "不儲存並更新" : "全部放棄";
    $("exit-hint").textContent = update
      ? "選「不儲存並更新」會放棄上列文件未儲存的變更，並移除其復原草稿。若選擇全部儲存，取消任一存檔就會停止更新。"
      : normalHint;
    $("exit-save").textContent = update ? "全部儲存並更新" : "全部儲存";
    closingTabs = tabsOnly;
    confirmedTabs = state.tabs.map(t => t.tab_id);
    $("exit-title").textContent = keepTabId ? "關閉其他分頁前要儲存變更嗎？" : update ? "重新啟動並更新前，要儲存變更嗎？" : tabsOnly ? "關閉所有分頁前要儲存變更嗎？" : "要在離開 FoldPDF 前儲存變更嗎？";
    showing = true;
    try {
      if (!tabsOnly) await send("exit", { cancel: true });
      Editor.finishInline();
      const tabs = closingDirty();
      if (!tabs.length) return await finishExit();
      discardSnapshot = state.tabs.map(t => ({ ...t }));
      $("exit-list").replaceChildren(...tabs.map(t => {
        const li = document.createElement("li");
        const marks = Editor.pending(t.tab_id).redactions;
        li.textContent = t.doc_name + (marks ? "（需先確認塗黑）" : "");
        return li;
      }));
      dialog.showModal();
    } catch (err) { report(err); }
    finally { if (!dialog.open) showing = false; }
  }
  dialog.oncancel = () => { showing = false; };
  $("exit-cancel").onclick = () => { dialog.close(); showing = false; };
  $("exit-discard").onclick = async () => {
    dialog.close();
    try { await finishExit(true); }
    catch (err) { report(err); }
    finally { showing = false; }
  };
  $("exit-save").onclick = async () => {
    dialog.close();
    try {
      if (!await saveAll(keepTabId)) return;
      await finishExit();
    } catch (err) { report(err); }
    finally { showing = false; }
  };
  layout();
  recent();
  recoveries();
  return { recent, saveAll, savePrefs, requestExit, dirtyTabs, isExiting: () => exiting };
};
