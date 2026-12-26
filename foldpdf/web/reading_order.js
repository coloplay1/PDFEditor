/* The order in which a person reads the lines of a page: block by block, and tables row by row.
   Used for reading aloud and for the order in which text is selected and copied. */
window.readingOrder = (() => {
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

  // Empty strips between the parts, across the whole area
  function gaps(parts, from, to) {
    const found = [];
    let end = null;
    for (const part of [...parts].sort((a, b) => from(a) - from(b))) {
      if (end !== null && from(part) > end) found.push({ at: (end + from(part)) / 2, size: from(part) - end });
      end = Math.max(end ?? 0, to(part));
    }
    return found;
  }
  const widest = (list) => list.reduce((a, b) => (b.size > a.size ? b : a), { size: 0 });

  // Short cells next to each other in most rows. Blocks with a heading of their own are no table.
  function isTable(lines, columns) {
    const rows = rowsOf(lines);
    if (rows.length < 2 || middle(lines.map((l) => l.text.length)) > (columns.length > 1 ? 14 : 10)) return false;
    const column = (l) => columns.filter((gap) => gap.at < l.nx).length;
    const shared = rows.filter((row) => new Set(row.lines.map(column)).size > 1);
    if (shared.length < 0.6 * rows.length) return false;
    const height = (row) => middle(row.lines.map((l) => l.nh));
    return !(height(rows[0]) > 1.15 * middle(rows.slice(1).map(height)));
  }

  /* Blocks of rows in reading order. `boxes` are frames and shaded areas on the page, `shape` its height by its width. */
  function blocks(lines, boxes = [], shape = 1.4) {
    if (!lines.length) return [];
    const inside = (box, l) => l.nx + l.nw / 2 > box[0] && l.nx + l.nw / 2 < box[2] && l.ny + l.nh / 2 > box[1] && l.ny + l.nh / 2 < box[3];

    // What stands together in a frame stays together.
    const frames = [];
    let free = lines;
    for (const box of [...boxes].sort((a, b) => (b[2] - b[0]) * (b[3] - b[1]) - (a[2] - a[0]) * (a[3] - a[1]))) {
      const own = free.filter((l) => inside(box, l));
      if (own.length === lines.length || rowsOf(own).length < 2) continue;
      // A frame that is crossed by other text only lies behind it.
      if (own.some((l) => l.nx < box[0] - 0.01 || right(l) > box[2] + 0.01)) continue;
      free = free.filter((l) => !own.includes(l));
      frames.push({ nx: box[0], ny: box[1], nw: box[2] - box[0], nh: box[3] - box[1], lines: own });
    }
    const inner = (frame) => boxes.filter((b) => b[0] >= frame.nx - 0.002 && b[2] <= right(frame) + 0.002
      && b[1] >= frame.ny - 0.002 && b[3] <= bottom(frame) + 0.002);

    function cut(parts) {
      if (parts.length === 1 && parts[0].lines) return blocks(parts[0].lines, inner(parts[0]), shape).map((b) => ({ ...b, framed: true }));
      const framed = parts.filter((p) => p.lines);
      const across = gaps(parts, (p) => p.nx, right).filter((g) => g.size > 0.012);
      const down = gaps(parts, (p) => p.ny, bottom).map((g) => ({ ...g, size: g.size * shape }));
      const side = widest(across), level = widest(down);
      const table = side.size && !framed.length && isTable(parts, across);
      const split = (before) => [parts.filter(before), parts.filter((p) => !before(p))].map(cut);
      if (side.size && !table && !(level.size && (framed.length > 1 || level.size >= side.size))) {
        return split((p) => p.nx < side.at).flat().map((b) => ({ ...b, framed: true }));
      }
      if (level.size && (side.size || framed.length || parts.length > 2)) {
        const [above, below] = split((p) => p.ny < level.at);
        // Lines that only follow each other are one block, so that a sentence can go on from one to the next.
        if (above.length === 1 && below.length === 1 && !above[0].framed && !below[0].framed) {
          return [{ rows: [...above[0].rows, ...below[0].rows] }];
        }
        const join = above.at(-1), next = below[0];
        if (!join.framed && !next.framed) return [...above.slice(0, -1), { rows: [...join.rows, ...next.rows] }, ...below.slice(1)];
        return [...above, ...below];
      }
      return [{ rows: rowsOf(parts.flatMap((p) => p.lines || [p])) }];
    }
    return cut([...frames, ...free]);
  }

  return { rowsOf, blocks: (...args) => blocks(...args).map((b) => b.rows) };
})();
