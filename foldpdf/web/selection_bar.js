/* The icons beside selected words: copy, mark and read aloud. The menu of the page has them too when it is opened on the selection. */
window.createSelectionBar = function ({ Editor, speech, copy, closeMenu, shownByItself, spot, savePrefs }) {
  const bar = document.getElementById("selection-bar"), view = document.getElementById("reader-scroll");
  const hide = () => bar.classList.add("hidden");

  const actions = {
    copy: () => copy((window.getSelection()?.toString() || "").trim(), "選取文字"),
    speak: () => speech.readSelection(),
  };

  // Also for the tools at the left: with words selected they mark them instead of asking for a frame.
  function markSelection(style) {
    const pages = Editor.getMode() ? null : speech.selection();
    if (!pages || (style === "text_edit" && pages[0].rotation)) return false;
    hide();
    if (style === "text_edit") Editor.editWords(pages);  // As with the right button
    else Editor.markText(style, pages);
    return true;
  }

  // `spot.place` is where the person put the icons, as shares of the free room in the window. Empty: beside the words.
  const room = () => [window.innerWidth - bar.offsetWidth - 12, window.innerHeight - bar.offsetHeight - 12].map((v) => Math.max(v, 1));
  function putAt(place) {
    const [wide, tall] = room();
    bar.style.left = `${6 + place[0] * wide}px`;
    bar.style.top = `${6 + place[1] * tall}px`;
  }

  let shownAt = [0, 0], beside = null;
  function show(x, y, above) {
    beside = [x, y, above];
    shownAt = [view.scrollLeft, view.scrollTop];
    bar.classList.remove("hidden");
    if (spot.place.length) return putAt(spot.place);
    const box = view.getBoundingClientRect(), wide = bar.offsetWidth, tall = bar.offsetHeight;
    const low = Math.max(box.top, 0) + 6, high = Math.min(box.bottom, window.innerHeight) - tall - 6;
    bar.style.left = `${Math.max(6, Math.min(x - wide / 2, window.innerWidth - wide - 6))}px`;
    bar.style.top = `${Math.max(low, Math.min(above ? y - tall - 10 : y + 12, high))}px`;
  }

  // The pointer was let go: on the side of the words where it went, so that it covers none of them
  let from = null, waiting = 0;
  view.addEventListener("pointerdown", (ev) => {
    clearTimeout(waiting);
    hide();
    from = ev.button === 0 && shownByItself() && ev.target.closest(".reader-text, .preview-canvas-wrap") ? ev.clientY : null;
  }, true);
  window.addEventListener("pointerup", (ev) => {
    if (from === null || ev.button !== 0) return;
    const upward = ev.clientY < from - 4;
    from = null;
    // A click that ends a selection has done so only after this event.
    waiting = setTimeout(() => {
      if (Editor.getMode() || !speech.selection()) return;
      const rects = [...window.getSelection().getRangeAt(0).getClientRects()].filter((r) => r.width > 1);
      const near = rects.filter((r) => Math.abs((r.top + r.bottom) / 2 - ev.clientY) < Math.max(12, r.height));
      const y = near.length ? (upward ? Math.min(...near.map((r) => r.top)) : Math.max(...near.map((r) => r.bottom))) : ev.clientY;
      show(ev.clientX, y, upward);
    });
  }, true);

  function onSelection(ev, uid) {
    if (Editor.getMode() || !speech.selection()?.some((part) => part.uid === uid)) return false;
    const range = window.getSelection().getRangeAt(0), room = 4;
    return [...ev.target.closest(".preview-canvas-wrap").querySelectorAll(".reader-text span")].some((span) => {
      const box = range.intersectsNode(span) && span.getBoundingClientRect();
      return box && ev.clientX >= box.left - room && ev.clientX <= box.right + room &&
        ev.clientY >= box.top - room && ev.clientY <= box.bottom + room;
    });
  }

  function bind(row) {
    // The selection stays while a button is pressed.
    row.addEventListener("mousedown", (ev) => ev.preventDefault());
    row.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const button = ev.target.closest("button");
      if (!button) return;
      hide();
      closeMenu();
      if (button.dataset.mark) markSelection(button.dataset.mark);
      else actions[button.dataset.do]();
    });
    return row;
  }
  bind(bar);

  const grip = bar.querySelector(".grip");
  let held = null;
  grip.addEventListener("pointerdown", (ev) => {
    if (ev.button) return;
    held = { x: ev.clientX - bar.offsetLeft, y: ev.clientY - bar.offsetTop, from: [ev.clientX, ev.clientY], place: null };
    grip.setPointerCapture(ev.pointerId);
  });
  const follow = (ev) => {
    if (!held || !held.place && Math.hypot(ev.clientX - held.from[0], ev.clientY - held.from[1]) < 4) return;
    const share = (value, free) => Math.max(0, Math.min((value - 6) / free, 1)), [wide, tall] = room();
    held.place = [share(ev.clientX - held.x, wide), share(ev.clientY - held.y, tall)];
    bar.classList.add("moving");
    putAt(held.place);
  };
  grip.addEventListener("pointermove", follow);
  const letGo = () => {
    if (held?.place) keep(held.place);
    held = null;
    bar.classList.remove("moving");
  };
  // The last bit of the way may come only with the release.
  grip.addEventListener("pointerup", (ev) => { follow(ev); letGo(); });
  grip.addEventListener("lostpointercapture", letGo);
  grip.addEventListener("dblclick", () => {
    if (!spot.place.length) return;
    keep([]);
    if (beside) show(...beside);
  });
  function keep(place) {
    spot.place = place;
    savePrefs({ selectionBarPlace: place });
  }

  // The same icons for the top of the menu, or null when it was not opened on selected words
  function iconsFor(ev, uid) {
    if (!onSelection(ev, uid)) return null;
    const row = document.createElement("div");
    row.className = "selection-icons";
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", bar.getAttribute("aria-label"));
    row.append(...[...bar.children].filter((el) => el !== grip).map((el) => el.cloneNode(true)));
    return bind(row);
  }

  document.addEventListener("selectionchange", () => { if (window.getSelection()?.isCollapsed ?? true) hide(); });
  // The last bit of scrolling while selecting may come after the pointer was let go.
  // Where the person put them they stay as long as words are selected.
  view.addEventListener("scroll", () => {
    if (!spot.place.length && Math.hypot(view.scrollLeft - shownAt[0], view.scrollTop - shownAt[1]) > 24) hide();
  });
  window.addEventListener("resize", () => {
    if (spot.place.length) putAt(spot.place);
    else hide();
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || bar.classList.contains("hidden")) return;
    ev.preventDefault();
    ev.stopPropagation();
    hide();
    window.getSelection()?.removeAllRanges();
  }, true);
  return { iconsFor, markSelection, hide };
};
