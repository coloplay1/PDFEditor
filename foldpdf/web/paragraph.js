/* Spreads the words of a paragraph over its lines again. Lengths are in points, places in shares of the page. */
window.paragraphFlow = (() => {
  // Marks that never start a line, and those that never end one
  const NOT_FIRST = new Set("，。、；：？！）」』】》〉〕］｝”’…‥・,.;:?!)]}%％");
  const NOT_LAST = new Set("（「『【《〈〔［｛“‘([{");
  const SQUEEZE = 0.97;  // A little is made up for by narrower letters, which nobody sees.
  const isWide = (ch) => ch.codePointAt(0) >= 0x2e80;

  // The parts between which a line may be broken. Spaces stay with the word before them.
  function pieces(text) {
    const parts = [];
    let last = "";
    for (const ch of text) {
      if (last && last !== "\n" && ch !== "\n" && (NOT_FIRST.has(ch) || ch === " " || NOT_LAST.has(last) ||
        (!isWide(ch) && !isWide(last) && !" -/".includes(last)))) parts[parts.length - 1] += ch;
      else parts.push(ch);
      last = ch;
    }
    return parts;
  }

  const lengthOf = (text, width) => [...text].reduce((sum, ch) => sum + width(ch), 0);

  // How much of the text goes on this line, counted in its characters. A new line in the text ends it.
  function fill(text, room, width) {
    let used = 0, taken = 0;
    for (const part of pieces(text)) {
      if (part === "\n") return { taken, next: taken + 1, ended: true };
      if (taken && used + lengthOf(part.trimEnd(), width) > room) break;
      if (!taken && lengthOf(part.trimEnd(), width) > room) {
        // A word that is longer than the line is broken where the line ends.
        for (const ch of part) {
          if (taken && used + width(ch) > room) break;
          used += width(ch);
          taken += ch.length;
        }
        break;
      }
      used += lengthOf(part, width);
      taken += part.length;
    }
    let next = taken;
    while (text[next] === " ") next++;
    if (text[next] === "\n" && next >= taken) return { taken, next: next + 1, ended: true };
    return { taken, next, ended: false };
  }

  // The lines as one text. starts: where each of them begins in it.
  function join(lines) {
    let text = "", ended = false;
    const starts = [];
    for (const line of lines) {
      if (text && line.text) {
        const last = text.at(-1);
        if (ended) text += "\n";
        else if (!isWide(last) && !isWide(line.text[0]) && !"-/".includes(last)) text += " ";
      }
      starts.push(text.length);
      text += line.text;
      if (line.text) ended = Boolean(line.ended);
    }
    return { text, starts };
  }

  // Where the lines begin in the changed text. Unknown inside the part that was written anew.
  function follow(before, starts, after) {
    const short = Math.min(before.length, after.length);
    let head = 0, tail = 0;
    while (head < short && before[head] === after[head]) head++;
    while (tail < short - head && before[before.length - 1 - tail] === after[after.length - 1 - tail]) tail++;
    return starts.map((at) => {
      if (at <= head) return at;
      if (at >= before.length - tail) return at + after.length - before.length;
      const near = before.slice(at, at + 6), found = near.length > 3 ? after.indexOf(near, head) : -1;
      return found >= 0 && after.indexOf(near, found + 1) < 0 ? found : null;
    });
  }

  // lines: { text, ended, room } as they are now, the last ones may be empty. Lines that need no change keep their words.
  // Those with letters of another size (resized) are filled anew.
  // Returns the new lines, and what does not fit any more as rest.
  function spread(lines, after, width, wide, squeeze = SQUEEZE) {
    const { text: before, starts } = join(lines);
    after = after.replace(/\r/g, "").replace(/\s+$/, "");
    const at = follow(before, starts, after), out = [];
    let pos = 0;
    lines.forEach((line, i) => {
      const room = line.room / squeeze, left = after.slice(pos);
      const stop = i + 1 < lines.length ? at[i + 1] : after.length;
      if (!left) return void out.push({ text: "", ended: false });
      if (stop !== null && stop > pos) {
        const raw = after.slice(pos, stop), ended = raw.endsWith("\n"), text = raw.trim();
        const size = lengthOf(text, width), same = text === line.text && !line.resized;
        const full = i === lines.length - 1 || ended || stop >= after.length || size >= line.room - 2.2 * wide ||
          (line.text && !line.resized && size >= lengthOf(line.text, width) - 0.5 * wide);
        const next = after[stop], fits = !NOT_FIRST.has(next) || next === lines[i + 1]?.text[0];
        if (text && fits && !text.includes("\n") && (same || (size <= room && full))) {
          pos = stop;
          return void out.push({ text, ended });
        }
      }
      const { taken, next, ended } = fill(left, room, width);
      out.push({ text: left.slice(0, taken).trimEnd(), ended });
      pos += next;
    });
    return { lines: out, rest: after.slice(pos) };
  }

  function rowsOf(text, room, width) {
    let rows = 0;
    while (text) {
      const { next } = fill(text, room, width);
      text = text.slice(Math.max(1, next));
      rows++;
    }
    return rows;
  }

  // The whole paragraph: like spread, and whether the rest finds room below. With too much text the letters get
  // narrower, and what still does not fit stays on the last line.
  function lay(lines, after, { width, wide, restRoom, rows }) {
    let found = spread(lines, after, width, wide);
    const need = rowsOf(found.rest, restRoom / SQUEEZE, width);
    if (need <= rows) return { ...found, need, full: false };
    const tight = spread(lines, after, width, wide, 0.92);
    if (!tight.rest) return { ...tight, need: 0, full: false };
    if (rows) return { ...found, need, full: true };
    const last = found.lines.at(-1);
    return { lines: [...found.lines.slice(0, -1), { text: join([last, { text: found.rest }]).text.replaceAll("\n", " "), ended: false }], rest: "", need, full: true };
  }

  return { pieces, fill, join, follow, spread, rowsOf, lay, SQUEEZE };
})();
