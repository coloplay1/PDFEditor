/* Local workspace controls. Server-owned data persists across loopback ports. */
window.createWorkspace = function ({ state, Editor, prefs, apiPost, toast, openRecent,
  applyDocState, filterToolRail, saveCurrentDocument, switchDocTab, isBusy,
  saveTab = async id => {
    if (state.activeTabId !== id) await switchDocTab(id);
    return state.activeTabId === id && saveCurrentDocument();
  },
  rememberTabView = () => {
    const original = state.activeTabId;
    return async () => {
      if (state.activeTabId !== original && state.tabs.some(t => t.tab_id === original)) await switchDocTab(original);
    };
  },
  hasSplitChanges = () => false, hasUnapplied = () => false }) {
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
      clearInterval(d.scroll);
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
      const fromIdx = order.indexOf(d.key);
      if (fromIdx === -1) return;
      order.splice(fromIdx, 1);
      const targetIdx = order.indexOf(d.targetKey);
      if (targetIdx === -1) return;
      const insertIdx = targetIdx + (d.placeAfter ? 1 : 0);
      order.splice(insertIdx, 0, d.key);
      savePrefs({ order });
      layout();
    };

    const updateRailDropTarget = (clientY) => {
      if (!railDrag?.active) return;
      const listRect = railList.getBoundingClientRect();
      if (clientY < listRect.top + 28) railList.scrollTop -= 6;
      else if (clientY > listRect.bottom - 28) railList.scrollTop += 6;
      // Favorites change places among themselves, and so do the others. Only the star makes a favorite.
      const starred = railDrag.item.classList.contains("favorite");
      const visible = Array.from(railList.querySelectorAll(".rail-item")).filter(
        el => el.classList.contains("favorite") === starred && el.dataset.excluded !== "true" && !el.classList.contains("hidden") && el.offsetParent !== null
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
        // Holding it at the edge keeps the list going.
        d.scroll = setInterval(() => updateRailDropTarget(d.lastY), 16);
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
    window.addEventListener("foldpdf-settings", layoutHub);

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

      const moveHubGhost = (d, clientX, clientY) => {
        if (!d?.ghost) return;
        const x = Math.round(clientX - d.offsetX);
        const y = Math.round(clientY - d.offsetY);
        d.ghost.style.transform = `translate3d(${x}px, ${y}px, 0) scale(1.03)`;
      };

      const endHubDrag = (commit) => {
        if (!hubDrag) return;
        const d = hubDrag;
        hubDrag = null;
        if (d.timer) clearTimeout(d.timer);
        clearHubDrop();
        if (d.ghost) {
          d.ghost.remove();
          d.ghost = null;
        }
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
        const rect = card.getBoundingClientRect();
        const d = {
          card,
          key,
          pointerId: ev.pointerId,
          startX: ev.clientX,
          startY: ev.clientY,
          lastX: ev.clientX,
          lastY: ev.clientY,
          offsetX: ev.clientX - rect.left,
          offsetY: ev.clientY - rect.top,
          width: rect.width,
          height: rect.height,
          ghost: null,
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
          if (document.body && typeof card.cloneNode === "function") {
            const ghost = card.cloneNode(true);
            ghost.classList.remove("hub-card-dragging", "hub-drop-before", "hub-drop-after");
            ghost.classList.add("hub-drag-ghost");
            ghost.setAttribute("aria-hidden", "true");
            ghost.style.width = `${Math.round(d.width)}px`;
            ghost.style.height = `${Math.round(d.height)}px`;
            document.body.appendChild(ghost);
            d.ghost = ghost;
            moveHubGhost(d, d.lastX, d.lastY);
          }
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
        moveHubGhost(hubDrag, ev.clientX, ev.clientY);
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
  // Edit rail position (left default | right | top | bottom) + long-press/grip 4-edge drag-to-dock.
  const editRailEl = $("edit-rail");
  const editRailPosSel = $("select-edit-rail-pos");
  const editDockOverlay = $("edit-dock-overlay");
  const DOCK_LABELS = { left: "左側直排", right: "右側直排", top: "上方橫排", bottom: "下方橫排" };
  let currentEditDock = "left";

  const applyEditRailPosition = (pos) => {
    const mode = ["left", "right", "top", "bottom"].includes(pos) ? pos : "left";
    currentEditDock = mode;
    if (editRailPosSel) editRailPosSel.value = mode;
    if (!editRailEl) return;
    const workspaceEl = document.querySelector?.(".workspace");
    if (!workspaceEl) return;
    const shellEl = workspaceEl.parentElement;
    const isHorizontal = mode === "top" || mode === "bottom";
    editRailEl.classList.toggle("edit-rail-horizontal", isHorizontal);
    editRailEl.classList.toggle("edit-rail-top", mode === "top");
    editRailEl.classList.toggle("edit-rail-bottom", mode === "bottom");
    editRailEl.classList.toggle("edit-rail-right", mode === "right");
    if (mode === "left") {
      if (editRailEl.parentElement !== workspaceEl || workspaceEl.firstElementChild !== editRailEl) {
        workspaceEl.prepend(editRailEl);
      }
    } else if (mode === "right") {
      const rightToggle = $("btn-toggle-right");
      if (rightToggle && rightToggle.parentElement === workspaceEl) {
        workspaceEl.insertBefore(editRailEl, rightToggle);
      } else {
        workspaceEl.append(editRailEl);
      }
    } else if (mode === "top" && shellEl) {
      shellEl.insertBefore(editRailEl, workspaceEl);
    } else if (mode === "bottom" && shellEl) {
      if (editDockOverlay && editDockOverlay.parentElement === shellEl) {
        shellEl.insertBefore(editRailEl, editDockOverlay);
      } else {
        shellEl.append(editRailEl);
      }
    }
  };
  applyEditRailPosition(prefs.editRailPosition || "left");
  // Changed in another window
  window.addEventListener("foldpdf-settings", () => {
    layout();
    applyEditRailPosition(prefs.editRailPosition || "left");
  });

  const commitEditRailPosition = (mode) => {
    const clean = ["left", "right", "top", "bottom"].includes(mode) ? mode : "left";
    applyEditRailPosition(clean);
    savePrefs({ editRailPosition: clean });
    toast(`編輯工具列已停靠至${DOCK_LABELS[clean]}。`, "info");
  };

  if (editRailPosSel?.addEventListener) {
    editRailPosSel.addEventListener("change", () => {
      commitEditRailPosition(editRailPosSel.value);
    });
  }

  if (editRailEl?.addEventListener) {
    const DOCK_HOLD_MS = 240;
    let dockDrag = null;
    let suppressRailClickUntil = 0;

    const positionDockOverlay = () => {
      if (!editDockOverlay) return null;
      const ws = document.querySelector?.(".workspace");
      const actionBar = document.querySelector?.(".actionbar");
      if (!ws) return null;
      const wsRect = ws.getBoundingClientRect();
      const top = actionBar ? Math.round(actionBar.getBoundingClientRect().bottom) : Math.round(wsRect.top);
      const bottom = Math.round(window.innerHeight);
      const left = Math.round(wsRect.left);
      const width = Math.max(200, Math.round(wsRect.width));
      const height = Math.max(160, bottom - top);
      editDockOverlay.style.top = `${top}px`;
      editDockOverlay.style.left = `${left}px`;
      editDockOverlay.style.width = `${width}px`;
      editDockOverlay.style.height = `${height}px`;
      return { top, left, width, height };
    };

    const pickDockEdge = (clientX, clientY, box) => {
      if (!box) return currentEditDock;
      const nx = Math.max(0, Math.min(1, (clientX - box.left) / box.width));
      const ny = Math.max(0, Math.min(1, (clientY - box.top) / box.height));
      const dists = [
        ["left", nx],
        ["right", 1 - nx],
        ["top", ny],
        ["bottom", 1 - ny],
      ];
      dists.sort((a, b) => a[1] - b[1]);
      return dists[0][0];
    };

    const setHighlightedZone = (edge) => {
      if (!editDockOverlay) return;
      editDockOverlay.querySelectorAll(".edit-dock-zone").forEach((z) => {
        z.classList.toggle("is-target", z.dataset.dock === edge);
      });
    };

    const activateDockDrag = () => {
      if (!dockDrag || dockDrag.active) return;
      dockDrag.active = true;
      try { editRailEl.setPointerCapture?.(dockDrag.pointerId); } catch (_) {}
      dockDrag.box = positionDockOverlay();
      dockDrag.target = pickDockEdge(dockDrag.curX, dockDrag.curY, dockDrag.box);
      editRailEl.classList.toggle("edit-rail-dragging", true);
      editDockOverlay?.classList.toggle("hidden", false);
      setHighlightedZone(dockDrag.target);
    };

    const cleanupDockDrag = (commit) => {
      if (!dockDrag) return;
      const d = dockDrag;
      dockDrag = null;
      clearTimeout(d.timer);
      try {
        if (editRailEl.hasPointerCapture?.(d.pointerId)) {
          editRailEl.releasePointerCapture(d.pointerId);
        }
      } catch (_) {}
      editRailEl.classList.toggle("edit-rail-dragging", false);
      editDockOverlay?.classList.toggle("hidden", true);
      setHighlightedZone(null);
      if (d.active) {
        suppressRailClickUntil = Date.now() + 320;
        if (commit && d.target && d.target !== currentEditDock) {
          commitEditRailPosition(d.target);
        }
      }
    };

    editRailEl.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 || dockDrag) return;
      const onGrip = !!ev.target.closest?.(".edit-rail-grip");
      dockDrag = {
        pointerId: ev.pointerId,
        startX: ev.clientX,
        startY: ev.clientY,
        curX: ev.clientX,
        curY: ev.clientY,
        onGrip,
        active: false,
        box: null,
        target: currentEditDock,
        timer: null,
      };
      if (onGrip) {
        try { editRailEl.setPointerCapture?.(ev.pointerId); } catch (_) {}
      } else {
        dockDrag.timer = setTimeout(activateDockDrag, DOCK_HOLD_MS);
      }
    });

    editRailEl.addEventListener("pointermove", (ev) => {
      if (!dockDrag || ev.pointerId !== dockDrag.pointerId) return;
      dockDrag.curX = ev.clientX;
      dockDrag.curY = ev.clientY;
      const moved = Math.hypot(ev.clientX - dockDrag.startX, ev.clientY - dockDrag.startY);
      if (!dockDrag.active) {
        if (dockDrag.onGrip && moved >= 6) {
          activateDockDrag();
        } else if (!dockDrag.onGrip && moved >= 10) {
          cleanupDockDrag(false);
        }
        return;
      }
      ev.preventDefault();
      const edge = pickDockEdge(ev.clientX, ev.clientY, dockDrag.box);
      if (edge !== dockDrag.target) {
        dockDrag.target = edge;
        setHighlightedZone(edge);
      }
    });

    editRailEl.addEventListener("pointerup", (ev) => {
      if (!dockDrag || ev.pointerId !== dockDrag.pointerId) return;
      cleanupDockDrag(true);
    });

    editRailEl.addEventListener("pointercancel", (ev) => {
      if (!dockDrag || ev.pointerId !== dockDrag.pointerId) return;
      cleanupDockDrag(false);
    });

    editRailEl.addEventListener("click", (ev) => {
      if (Date.now() < suppressRailClickUntil) {
        ev.preventDefault();
        ev.stopPropagation();
      }
    }, true);

    window.addEventListener?.("keydown", (ev) => {
      if (ev.key === "Escape" && dockDrag?.active) {
        ev.preventDefault();
        cleanupDockDrag(false);
      }
    });
  }

  let config;
  let toolDrag = null;
  const toolBox = $("custom-tools-list");
  // As the tool list shows them: favorites first
  const groupOf = key => config.order.filter(k => config.stars.has(k) === config.stars.has(key));

  function moveTool(key, target, after) {
    if (key === target) return;
    config.order.splice(config.order.indexOf(key), 1);
    config.order.splice(config.order.indexOf(target) + (after ? 1 : 0), 0, key);
    renderTools(key);
  }

  function endToolDrag(commit) {
    const d = toolDrag;
    if (!d) return;
    toolDrag = null;
    clearInterval(d.timer);
    d.row.classList.remove("rail-dragging");
    d.target?.classList.remove("rail-drop-before", "rail-drop-after");
    if (d.active && commit && d.target) moveTool(d.key, d.target.dataset.key, d.after);
  }

  // Also runs while the pointer rests, so that holding a tool at the edge keeps the list going.
  function dragTool() {
    const d = toolDrag, box = toolBox.getBoundingClientRect(), edge = 44;
    const beyond = Math.max(box.top + edge - d.y, 0) * -1 || Math.max(d.y - box.bottom + edge, 0);
    if (beyond) toolBox.scrollTop += Math.sign(beyond) * Math.min(16, 3 + Math.abs(beyond) / 5);
    const y = Math.max(box.top + 1, Math.min(box.bottom - 1, d.y)), group = new Set(groupOf(d.key));
    const rows = [...toolBox.children].filter(row => group.has(row.dataset.key));
    const next = rows.find(row => { const r = row.getBoundingClientRect(); return y < r.top + r.height / 2; });
    d.target?.classList.remove("rail-drop-before", "rail-drop-after");
    d.target = next || rows[rows.length - 1];
    d.after = !next;
    if (d.target !== d.row) d.target.classList.add(d.after ? "rail-drop-after" : "rail-drop-before");
  }

  function startToolDrag(ev, key, row) {
    if (ev.button !== 0 || ev.target.closest("button:not(.tool-grip), input")) return;
    endToolDrag(false);
    toolDrag = { key, row, id: ev.pointerId, start: ev.clientY, y: ev.clientY, active: false };
  }
  if (toolBox?.addEventListener) {
    toolBox.addEventListener("pointermove", ev => {
      const d = toolDrag;
      if (!d || ev.pointerId !== d.id) return;
      d.y = ev.clientY;
      if (!d.active) {
        if (Math.abs(ev.clientY - d.start) < 4) return;
        d.active = true;
        d.row.classList.add("rail-dragging");
        try { toolBox.setPointerCapture(ev.pointerId); } catch { /* The pointer is gone */ }
        d.timer = setInterval(dragTool, 16);
      }
      dragTool();
    });
    toolBox.addEventListener("pointerup", () => endToolDrag(true));
    toolBox.addEventListener("pointercancel", () => endToolDrag(false));
    // Esc puts the tool back instead of closing the window.
    $("tools-dialog").addEventListener("cancel", ev => {
      if (!toolDrag?.active) return;
      ev.preventDefault();
      endToolDrag(false);
    });
    $("tools-dialog").addEventListener("close", () => endToolDrag(false));
  }

  function renderTools(focus) {
    const box = toolBox, top = box.scrollTop;
    let focused = null;
    box.replaceChildren();
    config.order.sort((a, b) => Number(config.stars.has(b)) - Number(config.stars.has(a)));
    config.order.forEach(key => {
      const row = document.createElement("div");
      row.className = "work-row";
      row.dataset.key = key;
      row.addEventListener("pointerdown", ev => startToolDrag(ev, key, row));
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
      // The icon is what the narrow tool list shows, so it is how a tool is known.
      const icon = tools.get(key).querySelector(".rail-ico")?.cloneNode(true);
      label.append(visible, ...(icon ? [icon] : []), title);
      const star = action(config.stars.has(key) ? "✦" : "✧", title + " 加入或移除最愛", () => {
        if (config.stars.has(key)) config.stars.delete(key);
        else {
          config.stars.add(key);
          config.hidden.delete(key);
        }
        renderTools();
      });
      star.setAttribute("aria-pressed", String(config.stars.has(key)));
      const grip = action("⠿", "移動" + title + "（拖曳，或按上下鍵）", () => {});
      grip.classList.add("tool-grip");
      grip.addEventListener("keydown", ev => {
        const step = { ArrowUp: -1, ArrowDown: 1 }[ev.key];
        if (!step) return;
        ev.preventDefault();
        const group = groupOf(key), target = group[group.indexOf(key) + step];
        if (target) moveTool(key, target, step > 0);
      });
      row.append(grip, label, star);
      box.append(row);
      if (key === focus) focused = row;
    });
    box.scrollTop = top;
    focused?.scrollIntoView({ block: "nearest" });
    focused?.querySelector(".tool-grip").focus({ preventScroll: true });
    $("tools-save").disabled = config.order.every(k => config.hidden.has(k));
  }

  $("btn-customize-rail").onclick = $("customize-tools").onclick = () => {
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

  // While there are no recent files, the start page shows what people do most. Each card presses the one among all tools.
  const COMMON = {
    merge: "把多份檔案合成一份 PDF", split: "取出幾頁，或拆成多份", create: "把圖片或 Office 檔轉成 PDF",
    compress: "縮小檔案，方便寄送", "text-edit": "直接修改 PDF 上的文字", annotate: "蓋章、加日期或手寫簽名",
    scan: "把歪斜、泛黃的掃描頁變整齊", batch: "一次處理很多份 PDF",
  };
  for (const [key, text] of Object.entries(hubGrid?.querySelector ? COMMON : {})) {
    const tool = hubGrid.querySelector(`[data-open-drawer="${key}"]`);
    if (!tool) continue;
    const card = tool.cloneNode(true);
    card.type = "button";
    card.removeAttribute("data-open-drawer");
    card.dataset.common = key;
    card.querySelector(".quick-card-desc").textContent = text;
    card.addEventListener("click", () => tool.click());
    $("home-common-grid").append(card);
  }
  $("btn-home-all-tools")?.addEventListener?.("click", () => $("tab-tools").click());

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
      $("home-common")?.classList.toggle("hidden", homeFilter === "pinned" || Boolean(query) || rememberOn && rows.length > 0);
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
      row.dataset.path = path;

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

  const normPathKey = (p) => String(p || "").trim().replace(/\//g, "\\").toLowerCase();

  function syncDocStarButton() {
    const btn = $("btn-doc-star");
    if (!btn || !btn.setAttribute) return;
    const hasDoc = Boolean(state.doc?.has_document);
    const origin = hasDoc && state.doc?.origin_path ? String(state.doc.origin_path) : "";
    if (!origin) {
      btn.disabled = true;
      btn.classList.toggle("is-starred", false);
      btn.setAttribute("aria-pressed", "false");
      btn.title = hasDoc ? "請先儲存為本機檔案後即可加入星號" : "請先開啟本機檔案後即可加入星號";
      return;
    }
    const key = normPathKey(origin);
    const starred = homeRecentCache.some((r) => r.pinned && normPathKey(r.path) === key);
    btn.disabled = false;
    btn.classList.toggle("is-starred", starred);
    btn.setAttribute("aria-pressed", starred ? "true" : "false");
    btn.title = starred ? "已加入星號（點此取消釘選）" : "加入星號（釘選至首頁「已加星號」）";
  }

  function recentList(rows) {
    homeRecentCache = Array.isArray(rows) ? rows : [];
    renderHomeRecentTable();
    syncDocStarButton();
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

  // Answers can come in another order than they were asked for. An older list never covers a newer one.
  let recentAsked = 0, recentShown = 0;
  async function askRecent(payload) {
    const turn = ++recentAsked, result = await send("recent", payload);
    if (turn > recentShown) {
      recentShown = turn;
      recentList(result.recent);
    }
    return result;
  }
  async function recent(action, id) {
    try {
      await askRecent(action ? { action, id } : {});
    } catch (err) { report(err); }
  }
  const docStarBtn = $("btn-doc-star");
  if (docStarBtn?.addEventListener) {
    docStarBtn.addEventListener("click", async () => {
      const origin = state.doc?.has_document && state.doc?.origin_path ? String(state.doc.origin_path) : "";
      if (!origin) return toast("請先儲存為本機檔案後即可加入星號。", "info");
      try {
        const result = await askRecent({ action: "pin_path", path: origin });
        toast(result.pinned ? "已加入星號，可於首頁「已加星號」快速開啟。" : "已取消此文件的星號釘選。", "success");
      } catch (err) { report(err); }
    });
  }
  $("clear-recent").onclick = async () => {
    if (await window.foldpdfConfirm("清除所有開啟紀錄，包含釘選項目？原始檔案會保留。", { title: "清除開啟紀錄", okText: "確定清除", danger: true })) {
      recent("clear");
    }
  };

  async function recover(id, discard) {
    if (discard && !await window.foldpdfConfirm("確定永久刪除這份復原草稿？", { title: "刪除復原草稿", okText: "永久刪除", danger: true })) return;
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
  const sent = new Map(), pictures = new Map();  // By tab the pictures the copy already has. They are sent once.
  let backingUp = false, backupFailed = false, exiting = false;
  async function checkpoint() {
    if (backingUp || exiting || prefs.recovery === false || isBusy()) return;
    backingUp = true;
    try {
      for (const tab of state.tabs) {
        const id = tab.tab_id;
        const edits = Editor.recoverySnapshot(id);
        const dirty = tab.dirty || Editor.unsaved(id);
        if (!dirty && !sent.has(id)) continue;
        if (!dirty) edits.drafts = edits.redactions = [];  // All of it is in the saved file.
        const known = pictures.get(id) || new Set(), fresh = {};
        const drafts = edits.drafts.map((item) => {
          if (!item.image_base64) return item;
          const { image_base64: content, ...rest } = item, picture = Editor.pictureId(content);
          if (!known.has(picture)) fresh[picture] = content;
          return { ...rest, picture };
        });
        const data = { tab_id: id, revision: tab.revision, ...edits, drafts };
        const key = JSON.stringify(data);
        if (sent.get(id) === key) continue;
        const keep = Editor.pictureIdsOf(id);
        const res = await send("checkpoint", { ...data, pictures: fresh, keep, current: id === state.activeTabId ? state.currentUid : null });
        // Saving removes the copy with its pictures.
        pictures.set(id, new Set(res.status === "saved" ? keep.filter((name) => known.has(name) || fresh[name]) : []));
        if (res.status === "missing") continue;
        if (res.status === "stale") continue;
        if (res.status === "private" && !sent.has(id)) toast("受保護的文件不建立復原草稿，請記得儲存。");
        if (dirty) sent.set(id, key);
        else sent.delete(id);
      }
      for (const list of [sent, pictures]) for (const id of list.keys()) if (!state.tabs.some(t => t.tab_id === id)) list.delete(id);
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
    window.addEventListener("foldpdf-settings", () => { box.checked = prefs[key] !== false; });
    box.onchange = async () => {
      if (!box.checked) {
        const msg = key === "remember"
          ? "關閉並清除開啟紀錄與釘選？"
          : "關閉並移除目前分頁的復原備份？意外退出時將無法復原。";
        const ok = await window.foldpdfConfirm(msg, {
          title: key === "remember" ? "停用最近開啟紀錄" : "停用自動復原草稿",
          okText: "確定關閉",
          danger: true,
        });
        if (!ok) {
          box.checked = true;
          return;
        }
      }
      await savePrefs({ [key]: box.checked });
      if (key === "remember") recent();
      else sent.clear();
    };
  }

  const dirtyTabs = () => state.tabs.filter(t => t.dirty || hasUnapplied(t.tab_id) || Editor.unsaved(t.tab_id) || hasSplitChanges(t.tab_id));
  const dialog = $("exit-dialog");
  let showing = false, closingTabs = false, bulkSaving = false;
  const normalHint = $("exit-hint").textContent;
  let confirmedTabs = [], pendingUpdate = null, discardSnapshot, keepTabId = null;
  const closingDirty = () => dirtyTabs().filter(t => t.tab_id !== keepTabId);

  async function saveAll(except = null) {
    if (bulkSaving || isBusy()) return false;
    Editor.finishInline();
    const restoreView = rememberTabView();
    const changed = dirtyTabs().filter(t => t.tab_id !== except);
    bulkSaving = true;
    try {
      for (const { tab_id: id } of changed) {
        if (!await saveTab(id)) return false;
      }
      await restoreView();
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
      if (!tabsOnly && (await send("exit", { cancel: true })).windows > 1) {
        $("exit-title").textContent = "關閉這個視窗前要儲存變更嗎？";
      }
      Editor.finishInline();
      window.__foldpdfSyncSplitDrafts?.();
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
  return { recent, saveAll, savePrefs, requestExit, dirtyTabs, isExiting: () => exiting, syncDocStarButton, isBusy };
};
