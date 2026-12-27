/* The icons beside selected words: copy, mark and read aloud. The menu of the page has them too when it is opened on the selection. */
window.createSelectionBar = function ({ Editor, speech, copy, closeMenu, shownByItself }) {
  const bar = document.getElementById("selection-bar"), view = document.getElementById("reader-scroll");
  const hide = () => bar.classList.add("hidden");

  const actions = {
    copy: () => copy((window.getSelection()?.toString() || "").trim(), "選取文字"),
    speak: () => speech.readSelection(),
  };

  // Also for the tools at the left: with words selected they mark them instead of asking for a frame.
  function markSelection(style) {
    const pages = Editor.getMode() ? null : speech.selection();
    if (!pages) return false;
    hide();
    Editor.markText(style, pages);
    return true;
  }

  let shownAt = [0, 0];
  function show(x, y, above) {
    shownAt = [view.scrollLeft, view.scrollTop];
    bar.classList.remove("hidden");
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

  // The same icons for the top of the menu, or null when it was not opened on selected words
  function iconsFor(ev, uid) {
    if (!onSelection(ev, uid)) return null;
    const row = document.createElement("div");
    row.className = "selection-icons";
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", bar.getAttribute("aria-label"));
    row.append(...[...bar.children].map((el) => el.cloneNode(true)));
    return bind(row);
  }

  document.addEventListener("selectionchange", () => { if (window.getSelection()?.isCollapsed ?? true) hide(); });
  // The last bit of scrolling while selecting may come after the pointer was let go.
  view.addEventListener("scroll", () => {
    if (Math.hypot(view.scrollLeft - shownAt[0], view.scrollTop - shownAt[1]) > 24) hide();
  });
  window.addEventListener("resize", hide);
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || bar.classList.contains("hidden")) return;
    ev.preventDefault();
    ev.stopPropagation();
    hide();
    window.getSelection()?.removeAllRanges();
  }, true);
  return { iconsFor, markSelection, hide };
};
