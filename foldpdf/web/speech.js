/* Reads documents aloud with the voices of Windows. Nothing leaves the computer: online voices are not offered. */
window.createSpeech = function ({ state, BOOT, Editor, apiPost, toast, savePrefs, setCenterView, setActivePageIndicator,
  pageText, parsePages, quietOthers = () => {} }) {
  const $ = (id) => document.getElementById(id);
  const engine = window.speechSynthesis;
  const bar = $("speech-bar"), stack = $("reader-pages-stack"), prefs = BOOT.preferences || {};
  const scope = $("speech-scope"), range = $("speech-range"), voiceBox = $("speech-voice"), rate = $("speech-rate");
  const cache = new Map();  // Page id -> its lines and how the page is turned
  let shape = 1.4;  // Height of the page by its width
  let picked = null;  // Selected text: [{ uid, lines }]
  let run = null;  // What is being read: { uids, page, list, at, char, paused, utter }

  /* ---- From lines on a page to sentences ---- */

  const CJK = /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u30ff\uac00-\ud7af]/;
  const LETTER = /[\p{L}\p{N}]/u;
  const right = (l) => l.nx + l.nw, bottom = (l) => l.ny + l.nh;
  const middle = (list) => [...list].sort((a, b) => a - b)[list.length >> 1] || 0;

  function rowsOf(lines) {
    const rows = [];
    for (const line of [...lines].sort((a, b) => a.ny - b.ny || a.nx - b.nx)) {
      const row = rows.at(-1);
      const shared = row && Math.min(bottom(line), row.bottom) - Math.max(line.ny, row.top);
      if (row && shared > 0.5 * Math.min(line.nh, row.bottom - row.top)) {
        row.lines.push(line);
        row.bottom = Math.max(row.bottom, bottom(line));
      } else rows.push({ top: line.ny, bottom: bottom(line), lines: [line] });
    }
    rows.forEach((row) => row.lines.sort((a, b) => a.nx - b.nx));
    return rows;
  }

  // Where columns of running text are separated. Cells of a table are short and are read row by row instead.
  function gutter(lines) {
    let end = 0;
    const gaps = [];
    for (const line of [...lines].sort((a, b) => a.nx - b.nx)) {
      if (end && line.nx - end > 0.012) gaps.push((end + line.nx) / 2);
      end = Math.max(end, right(line));
    }
    return gaps.find((x) => [lines.filter((l) => l.nx < x), lines.filter((l) => l.nx >= x)].every((side) =>
      side.length > 2 && middle(side.map((l) => l.nw)) > 0.18 && middle(side.map((l) => l.text.length)) > 9));
  }

  // Blocks in the order in which a person reads them: what is above the columns, each column, what is below.
  function blocksOf(lines) {
    const rows = rowsOf(lines);
    let best = null;
    for (let from = 0; from < rows.length; from++) {
      const part = [];
      for (let to = from; to < rows.length; to++) {
        part.push(...rows[to].lines);
        if (to - from < 2 || (best && to - from <= best.to - best.from)) continue;
        const x = gutter(part);
        if (x) best = { from, to, x };
      }
      if (best && rows.length - from <= best.to - best.from) break;
    }
    if (!best) return rows.length ? [rows] : [];
    const pick = (a, b) => rows.slice(a, b).flatMap((row) => row.lines);
    const columns = pick(best.from, best.to + 1);
    return [pick(0, best.from), columns.filter((l) => l.nx < best.x), columns.filter((l) => l.nx >= best.x),
      pick(best.to + 1)].flatMap(blocksOf);
  }

  const BULLET = /^([•●○■□◆◇▪※★]|[(（]?([0-9]{1,2}|[一二三四五六七八九十]{1,3}|[a-zA-Z])[)）.、．](?=\D))/;

  function paragraphsOf(lines) {
    const done = [];
    for (const rows of blocksOf(lines)) {
      const all = rows.flatMap((row) => row.lines);
      const edgeLeft = Math.min(...all.map((l) => l.nx)), edgeRight = Math.max(...all.map(right));
      let now = null, last = null;
      for (const row of rows) for (const line of row.lines) {
        const em = line.nh * shape;  // Height counts in page heights, width in page widths.
        const sameRow = last && row.lines.includes(last);
        const starts = !last || (!sameRow && (
          line.ny - bottom(last) > 0.95 * Math.min(line.nh, last.nh)
          || Math.max(line.nh, last.nh) > 1.25 * Math.min(line.nh, last.nh)
          || (edgeRight - right(last) > Math.max(3 * em, 0.12 * (edgeRight - edgeLeft)) && !/^[a-z]/.test(line.text))
          || (line.nx - edgeLeft > 1.4 * em && last.nx - edgeLeft < em)
          || BULLET.test(line.text)));
        if (starts) done.push(now = { text: "", parts: [] });
        else if (sameRow && line.nx - right(last) > em) now.text += LETTER.test(now.text.at(-1)) ? "，" : "";
        const before = now.text.at(-1);
        if (/[A-Za-z][-\u00ad\u2010]$/.test(now.text) && /^[a-z]/.test(line.text)) now.text = now.text.slice(0, -1);
        else if (before && !/\s/.test(before) && !(CJK.test(before) || CJK.test(line.text[0]))) now.text += " ";
        now.parts.push({ line, at: now.text.length });
        now.text += line.text;
        last = line;
      }
    }
    return done;
  }

  function sentencesOf(lines) {
    const found = [];
    for (const { text, parts } of paragraphsOf(lines)) {
      let from = 0;
      const cut = (to) => {
        const piece = text.slice(from, to);
        if (LETTER.test(piece)) found.push({ text: piece, places: parts.flatMap(({ line, at }) => {
          const a = Math.max(from, at) - at, b = Math.min(to, at + line.text.length) - at;
          return b > a ? [{ line, a, b }] : [];
        }) });
        from = to;
      };
      for (let i = 0; i < text.length; i++) {
        const ch = text[i], size = i - from, wide = CJK.test(text.slice(from, i + 1));
        const point = ch === "." && /^(\s|$)/.test(text.slice(i + 1, i + 2)) && !/(^|\s)([A-Z]|\d{1,2}|Mr|Mrs|Ms|Dr|No|Fig|vs|e\.g|i\.e)$/.test(text.slice(from, i));
        if (point || /[。！？!?；;…]/.test(ch)) {
          while (/[。！？!?；;….」』”’"')）\]】]/.test(text[i + 1] || "")) i++;
          cut(i + 1);
        } else if (size > (wide ? 70 : 200) && /[，,、：: ]/.test(ch)) cut(i + 1);
        else if (size > (wide ? 110 : 320)) cut(i + 1);
      }
      cut(text.length);
    }
    return found;
  }

  const PAGE_NUMBER = /^[-–—~\s第共頁page]*(\d{1,4}|[ivxlc]{1,6})([-–—~\s/／,，第共頁of之]*\d{0,4})[-–—~\s頁]*$/i;
  const inMargin = (line) => bottom(line) < 0.1 || line.ny > 0.9;
  const pattern = (line) => line.text.replace(/\s+/g, "").replace(/\d+/g, "#");

  // Unsaved edits are read as they look now.
  function withEdits(uid, lines, onlyThese = false) {
    const index = state.doc.pages.findIndex((p) => p.uid === uid);
    const edits = Editor.editedLines().filter((d) => d.page_index === index && d.sourceBlockKey.startsWith(uid + "::"));
    if (!edits.length) return lines;
    const replaces = (d, line) => Math.abs(d.ny + d.nh / 2 - line.ny - line.nh / 2) < line.nh * 0.6
      && Math.min(d.nx + d.nw, right(line)) - Math.max(d.nx, line.nx) > 0.5 * Math.min(d.nw, line.nw);
    const rest = lines.filter((line) => !edits.some((d) => replaces(d, line)));
    return [...rest, ...edits.filter((d) => d.text?.trim() && (!onlyThese || lines.some((line) => replaces(d, line)))).map((d) => ({ text: d.text.trim(), nx: d.nx, ny: d.ny, nw: d.nw, nh: d.nh }))];
  }

  function dataOf(uid) {
    const key = uid + "/" + state.doc.revision;
    if (!cache.has(key)) cache.set(key, pageText(uid).then((data) => ({
      lines: (data.blocks || []).filter((b) => b.text?.trim()), turn: data.rotation || 0,
    })).catch(() => {
      cache.delete(key);
      return { lines: [], turn: 0 };
    }));
    return cache.get(key);
  }

  function setShape(page, turn) {
    const { width: w, height: h } = page || {};
    shape = (turn % 180 ? w / h : h / w) || 1.4;
  }

  async function sentencesOn(uid, alone) {
    const pages = state.doc.pages, index = pages.findIndex((p) => p.uid === uid);
    if (index < 0) return [];
    const { lines: saved, turn } = await dataOf(uid);
    setShape(pages[index], turn);
    let lines = withEdits(uid, saved);
    const margins = lines.filter(inMargin);
    if (margins.length && !alone) {
      // A line at the edge that comes back on a neighbouring page is a header or footer.
      const near = [index - 2, index - 1, index + 1, index + 2].filter((i) => pages[i]).map((i) => dataOf(pages[i].uid));
      const again = new Set((await Promise.all(near)).flatMap((d) => d.lines).filter(inMargin).map(pattern));
      lines = lines.filter((line) => !inMargin(line) || !(again.has(pattern(line)) || PAGE_NUMBER.test(line.text.trim())));
    }
    return sentencesOf(lines);
  }

  /* ---- Selected text ---- */

  // The part of a line from one letter to another, with its place on the page
  function clip(line, a, b) {
    const text = line.segs?.length ? line.segs.map(([part]) => part).join("") : line.text;
    const from = edge(line, a), to = edge(line, b), part = text.slice(a, b);
    return { ...line, text: part, nx: from, nw: to - from, segs: [[part, from, to - from]] };
  }

  function selection() {
    const chosen = window.getSelection();
    if (!chosen?.rangeCount || chosen.isCollapsed) return null;
    const area = chosen.getRangeAt(0), found = [];
    if (!area.intersectsNode(stack)) return null;
    const letters = (el, node, offset) => {
      const before = document.createRange();
      before.selectNodeContents(el);
      before.setEnd(node, offset);
      return before.toString().length;
    };
    for (const layer of stack.querySelectorAll(".reader-text")) {
      if (!area.intersectsNode(layer)) continue;
      const lines = [];
      for (const el of layer.children) {
        if (!el.line || !area.intersectsNode(el)) continue;
        const a = el.contains(area.startContainer) ? letters(el, area.startContainer, area.startOffset) : 0;
        const b = el.contains(area.endContainer) ? letters(el, area.endContainer, area.endOffset) : el.textContent.length;
        const line = b > a && clip(el.line, a, b);
        if (line && line.text.trim()) lines.push(line);
      }
      if (lines.length) found.push({ uid: layer.closest(".preview-canvas-wrap").dataset.uid, lines,
        width: layer.offsetWidth, height: layer.offsetHeight });
    }
    return found.length ? found : null;
  }

  // A press on the reading bar may end the selection on the screen. It is still what should be read.
  let onBar = false, noting = 0;
  function note() {
    clearTimeout(noting);
    noting = 0;
    const now = selection();
    if (!now && (onBar || !picked)) return;
    picked = now;
    const option = scope.querySelector('[value="picked"]');
    option.hidden = option.disabled = !picked;
    if (picked) {
      if (scope.value !== "picked") scope.dataset.before = scope.value;
      scope.value = "picked";
    } else if (scope.value === "picked") scope.value = scope.dataset.before || "on";
    showScope(false);
  }

  /* ---- Voices ---- */

  const voices = () => (engine?.getVoices() || []).filter((v) => v.localService);
  const LANGUAGES = { zh: ["zh-TW", "zh-CN", "zh"], ja: ["ja"], ko: ["ko"], en: ["en-US", "en"] };
  const best = (language) => {
    for (const tag of LANGUAGES[language]) {
      const voice = voices().find((v) => v.lang.replace("_", "-").startsWith(tag));
      if (voice) return voice;
    }
    return null;
  };

  function languageOf(text) {
    if (/[\u3040-\u30ff]/.test(text)) return "ja";
    if (/[\uac00-\ud7af]/.test(text)) return "ko";
    return CJK.test(text) ? "zh" : "en";
  }

  // The most natural voice of Windows for Taiwan. Where it is installed it reads everything, also English words.
  const yating = () => voices().find((v) => /yating/i.test(v.name));

  function voiceFor(text) {
    const favourite = yating();
    if (favourite) return (["ja", "ko"].includes(languageOf(text)) && best(languageOf(text))) || favourite;
    const chosen = voices().find((v) => v.voiceURI === voiceBox.value);
    if (chosen) return chosen;
    const language = languageOf(text);
    return best(language) || (language === "en" ? best("zh") || voices()[0] : null);
  }

  function fillVoices() {
    const wanted = prefs.speechVoice || "";
    const names = new Intl.DisplayNames(["zh-Hant"], { type: "language" });
    const order = (v) => ["zh-TW", "zh", "en"].findIndex((tag) => v.lang.replace("_", "-").startsWith(tag)) + 1 || 9;
    voiceBox.replaceChildren(new Option("自動選擇聲音", ""), ...voices().sort((a, b) => order(a) - order(b)).map((v) => {
      const name = v.name.replace(/^Microsoft /, "").replace(/ (Desktop|Mobile)?\s*-.*$/, "").replace(/ (Desktop|Mobile)$/, "");
      let language = v.lang;
      try { language = names.of(v.lang.replace("_", "-")); } catch { /* Shown as it is */ }
      return new Option(`${name}（${language}）`, v.voiceURI);
    }));
    voiceBox.classList.toggle("hidden", Boolean(yating()));
    voiceBox.value = [...voiceBox.options].some((o) => o.value === wanted) ? wanted : "";
    showHint();
  }

  function showHint(text = "") {
    const missing = !engine || !best("zh");
    $("speech-hint").classList.toggle("hidden", !text && !missing);
    $("speech-hint-text").textContent = text ||
      "這台電腦沒有中文語音。請到 Windows「設定」→「時間與語言」→「語音」新增「中文（台灣）」，再重新開啟 FoldPDF。";
    $("speech-settings").classList.toggle("hidden", Boolean(text) || !BOOT.nativeExit);
  }

  /* ---- Reading ---- */

  const sentence = () => run?.list[run.at];

  function silence() {
    if (!run?.utter) return;
    clearTimeout(run.timer);
    run.utter = null;  // Its end is no longer followed by the next sentence.
    engine.cancel();
  }

  function stop() {
    if (!run) return;
    silence();
    run = null;
    clearMarks();
    showState();
  }

  // Someone who has scrolled away to look at something else is left alone.
  function noteView() {
    const box = stack.querySelector(".speech-layer i")?.getBoundingClientRect();
    if (!box) return;
    const view = $("reader-scroll").getBoundingClientRect();
    run.away = box.bottom < view.top || box.top > view.bottom;
  }

  async function goTo(page, at) {
    const mine = run;
    noteView();
    silence();
    clearMarks();
    mine.busy = true;
    showState();
    for (; page >= 0 && page < mine.uids.length; at < 0 ? page-- : page++) {
      const list = mine.lists[page] ||= await sentencesOn(mine.uids[page], mine.alone);
      if (run !== mine) return;
      if (list.length) {
        Object.assign(mine, { page, list, at: at < 0 ? list.length - 1 : Math.min(at, list.length - 1), char: 0, busy: false, found: true });
        // The next page is ready when this one ends.
        const next = mine.uids[page + 1];
        if (next && !mine.lists[page + 1]) sentencesOn(next, mine.alone).then((found) => { mine.lists[page + 1] ||= found; });
        mark(true);
        if (mine.paused) return showState();
        return say();
      }
      if (at > 0) at = 0;
    }
    mine.busy = false;
    if (page < 0) return goTo(0, 0);
    const none = !mine.found;
    stop();
    if (none) showHint("這個範圍沒有可以朗讀的文字。掃描的頁面請先用「文字辨識」辨識文字。");
  }

  function say() {
    const { text } = sentence(), mine = run;
    const spoken = text.replace(/([.．·…⋯_\-─—=*~])\1{2,}/g, (dots) => "，" + " ".repeat(dots.length - 1)).slice(mine.char);
    const voice = voiceFor(text);
    if (!voice) {
      stop();
      return showHint(languageOf(text) === "zh" ? "" : "這台電腦沒有可以唸這段文字的語音。請到 Windows「設定」→「時間與語言」→「語音」新增。");
    }
    const utter = new SpeechSynthesisUtterance(spoken), offset = mine.char;
    Object.assign(utter, { voice, lang: voice.lang, rate: Number(rate.value) || 1 });
    const current = () => run === mine && mine.utter === utter;
    utter.onstart = () => clearTimeout(mine.timer);
    utter.onboundary = (ev) => { if (current()) mine.char = offset + ev.charIndex; };
    utter.onend = () => {
      if (!current()) return;
      clearTimeout(mine.timer);
      mine.utter = null;
      step(1);
    };
    utter.onerror = (ev) => {
      if (!current() || ["canceled", "interrupted"].includes(ev.error)) return;
      stop();
      showHint("無法播放聲音，請確認電腦的喇叭或耳機可以使用。");
    };
    mine.utter = utter;  // Kept, or the browser may forget it before it ends
    mine.timer = setTimeout(() => {
      if (!current()) return;
      stop();
      showHint("Windows 語音沒有回應，請重新開啟 FoldPDF 再試一次。");
    }, 15000);
    engine.speak(utter);
    showState();
  }

  function begin(uids, { at = 0, alone = false, lists = {}, selected = null } = {}) {
    if (!engine) return showHint();
    stop();
    quietOthers();
    show();
    if (best("zh")) $("speech-hint").classList.add("hidden");
    run = { uids, lists, alone, selected, page: 0, list: [], at: 0, char: 0, paused: false };
    return goTo(0, at);
  }

  function start() {
    const pages = state.doc.pages, here = Math.max(0, pages.findIndex((p) => p.uid === state.currentUid));
    let list = pages;
    if (scope.value === "picked" && picked) {
      const lists = {};
      picked.forEach(({ uid, lines, ...size }, i) => {
        setShape(size, 0);
        lists[i] = sentencesOf(withEdits(uid, lines, true));
      });
      return begin(picked.map((p) => p.uid), { alone: true, lists, selected: picked });
    }
    if (scope.value === "on") list = pages.slice(here);
    else if (scope.value === "page") list = [pages[here]];
    else if (scope.value === "custom") {
      list = parsePages(range.value, pages.length).map((n) => pages[n - 1]);
      if (!list.length) {
        range.focus();
        return toast("請輸入正確的頁碼，例如 1-3, 5。", "error");
      }
    }
    return begin(list.map((p) => p.uid));
  }

  function toggle() {
    if (noting) note();
    // Something else has been selected in the meantime.
    if (!run || (run.paused && picked && picked !== run.selected && scope.value === "picked")) return start();
    if (run.busy) return;
    run.paused = !run.paused;
    if (run.paused) {
      silence();
      showState();
    } else {
      quietOthers();
      // Go on with the word that was being read, or with the whole sentence when it had only begun.
      if (run.char < 8) run.char = 0;
      mark(true);
      say();
    }
  }

  function step(by) {
    if (!run || run.busy) return;
    const at = run.at + by;
    if (at < 0) return run.page ? goTo(run.page - 1, -1) : goTo(0, 0);
    return at < run.list.length ? goTo(run.page, at) : goTo(run.page + 1, 0);
  }

  // Another speed or voice is heard at once.
  function again() {
    if (!run?.utter) return;
    silence();
    say();
  }

  /* ---- On the screen ---- */

  const pageWrap = (uid) => stack.querySelector(`.preview-canvas-wrap[data-uid="${CSS.escape(uid)}"]`);
  const clearMarks = () => stack.querySelectorAll(".speech-layer").forEach((el) => el.remove());
  const ruler = document.createElement("canvas").getContext("2d");
  ruler.font = '100px "Noto Sans TC", "Microsoft JhengHei", "Segoe UI", Arial, sans-serif';

  // Where a letter of a line stands, from 0 to 1 of the page
  function edge(line, index) {
    let at = 0;
    for (const [text, x, w] of line.segs || []) {
      if (index <= at + text.length) {
        const total = ruler.measureText(text).width || 1;
        return x + w * ruler.measureText(text.slice(0, Math.max(0, index - at))).width / total;
      }
      at += text.length;
    }
    if (line.segs?.length) return right(line);
    return line.nx + line.nw * ruler.measureText(line.text.slice(0, index)).width / (ruler.measureText(line.text).width || 1);
  }

  function paint(wrap) {
    wrap.querySelector(".speech-layer")?.remove();
    const now = sentence();
    if (!now?.places.length || run.uids[run.page] !== wrap.dataset.uid) return null;
    const layer = document.createElement("div");
    layer.className = "speech-layer";
    // Text is counted on the page as it was before it was turned.
    const turn = run.turn || 0, w = parseFloat(wrap.style.width), h = parseFloat(wrap.style.height);
    Object.assign(layer.style, {
      width: (turn % 180 ? h : w) + "px", height: (turn % 180 ? w : h) + "px",
      left: turn === 90 || turn === 180 ? "100%" : "0", top: turn >= 180 ? "100%" : "0", transform: `rotate(${turn}deg)`,
    });
    for (const { line, a, b } of now.places) {
      const box = document.createElement("i"), x = edge(line, a);
      Object.assign(box.style, { left: x * 100 + "%", width: Math.max(0, edge(line, b) - x) * 100 + "%",
        top: line.ny * 100 + "%", height: line.nh * 100 + "%" });
      layer.append(box);
    }
    wrap.append(layer);
    return layer;
  }

  async function mark(follow) {
    const uid = run.uids[run.page], mine = run;
    noteView();
    clearMarks();
    if (!uid || !sentence()?.places.length || state.centerView !== "reader") return;
    mine.turn = (await dataOf(uid)).turn;
    if (run !== mine || uid !== run.uids[run.page]) return;
    const wrap = pageWrap(uid);
    if (!wrap) return;
    clearMarks();
    const box = paint(wrap)?.firstElementChild;
    if (!box || !follow || mine.away) return;
    const view = $("reader-scroll").getBoundingClientRect();
    const spot = box.getBoundingClientRect(), room = Math.min(60, view.height / 8);
    if (spot.top < view.top + room || spot.bottom > view.bottom - room * 2) {
      state.suppressScrollSyncUntil = Date.now() + 250;
      box.scrollIntoView({ block: "center", inline: "nearest" });
    }
    if (state.currentUid !== uid) setActivePageIndicator(uid);
  }

  function showState() {
    const reading = Boolean(run) && !run.paused;
    $("speech-play").classList.toggle("is-playing", reading);
    $("speech-play").title = reading ? "暫停" : run ? "繼續朗讀" : "開始朗讀";
    $("speech-play").setAttribute("aria-label", $("speech-play").title);
    for (const id of ["speech-stop", "speech-prev", "speech-next", "speech-where"]) $(id).disabled = !run;
    const uid = run?.uids[run.page], page = uid && state.doc.pages.find((p) => p.uid === uid);
    $("speech-where").textContent = page ? `第 ${page.page_number} 頁` : "";
    scope.disabled = range.disabled = Boolean(run);
    $("btn-speech").classList.toggle("active", !bar.classList.contains("hidden"));
  }

  function showScope(focus = true) {
    range.classList.toggle("hidden", scope.value !== "custom");
    if (focus && scope.value === "custom") range.focus();
  }

  function show() {
    if (state.centerView !== "reader") setCenterView("reader");
    if (!bar.classList.contains("hidden")) return;
    bar.classList.remove("hidden");
    fillVoices();
    showState();
  }

  function close() {
    stop();
    bar.classList.add("hidden");
    showState();
  }

  function readSelection() {
    note();
    if (!picked) return show();
    scope.value = "picked";
    return start();
  }

  // From the line at this place of the page to the end of the document
  async function readFrom(uid, x, y) {
    const pages = state.doc.pages, index = pages.findIndex((p) => p.uid === uid);
    const [{ turn }, list] = await Promise.all([dataOf(uid), sentencesOn(uid)]);
    const [px, py] = turn === 90 ? [y, 1 - x] : turn === 180 ? [1 - x, 1 - y] : turn === 270 ? [1 - y, x] : [x, y];
    let at = 0, nearest = Infinity;
    list.forEach((s, i) => s.places.forEach(({ line, a, b }) => {
      const left = edge(line, a), end = edge(line, b);
      const far = 4 * Math.max(line.ny - py, py - bottom(line), 0) + Math.max(left - px, px - end, 0);
      if (far < nearest) [nearest, at] = [far, i];
    }));
    return begin(pages.slice(index).map((p) => p.uid), { at, lists: list.length ? { 0: list } : {} });
  }

  let tab = "";
  function sync() {
    $("btn-speech").disabled = !state.doc.has_document;
    if (tab !== state.activeTabId || !state.doc.has_document) {
      tab = state.activeTabId;
      cache.clear();
      onBar = false;
      note();
      close();
    } else if (cache.size > 200) cache.clear();
  }

  function handleKey(ev) {
    if (ev.isComposing || !state.doc.has_document) return false;
    if ((ev.ctrlKey || ev.metaKey) && ev.shiftKey && !ev.altKey && ev.key.toLowerCase() === "u") {
      if (!ev.repeat) { show(); toggle(); }
    } else if (ev.key === "Escape" && bar.contains(document.activeElement) && document.activeElement !== document.body) close();
    else if (ev.key === "Enter" && ev.target === range) start();
    else return false;
    ev.preventDefault();
    return true;
  }

  engine?.addEventListener?.("voiceschanged", () => { if (!bar.classList.contains("hidden")) fillVoices(); });
  window.addEventListener("pagehide", stop);
  rate.value = prefs.speechRate || 1;
  const showRate = () => { $("speech-rate-label").textContent = Number(rate.value).toFixed(1) + "×"; };
  showRate();
  rate.oninput = showRate;
  rate.onchange = () => { savePrefs({ speechRate: Number(rate.value) }); again(); };
  voiceBox.onchange = () => { savePrefs({ speechVoice: voiceBox.value }); again(); };
  scope.onchange = () => showScope();
  document.addEventListener("selectionchange", () => {
    clearTimeout(noting);
    noting = setTimeout(note, 80);
  });
  window.addEventListener("pointerdown", (ev) => {
    if (noting) note();
    onBar = Boolean(ev.target.closest?.("#speech-bar, #btn-speech, #pdf-context-menu"));
  }, true);
  $("btn-speech").onclick = () => {
    if (noting) note();
    if (picked && !run) return readSelection();
    return bar.classList.contains("hidden") ? show() : close();
  };
  $("speech-play").onclick = toggle;
  $("speech-stop").onclick = stop;
  $("speech-prev").onclick = () => step(-1);
  $("speech-next").onclick = () => step(1);
  $("speech-close").onclick = close;
  $("speech-where").onclick = () => {
    if (!run) return;
    clearMarks();
    run.away = false;
    mark(true);
  };
  $("speech-settings").onclick = () => apiPost("/api/speech/settings").catch((err) => toast(err.message, "error"));
  return { sync, paint, handleKey, readSelection, readFrom, quiet: () => { if (run && !run.paused) toggle(); }, sentencesOf };
};
