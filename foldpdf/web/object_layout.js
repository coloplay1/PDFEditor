// Where objects go in relation to each other: lines to snap to, lining up, and what lies on top.
// Only numbers go in and out. A box is { nx, ny, nw, nh } in shares of its page.
window.objectLayout = (() => {
  "use strict";
  const NEAR = 1e-6;

  function around(boxes) {
    const nx = Math.min(...boxes.map((b) => b.nx)), ny = Math.min(...boxes.map((b) => b.ny));
    return { nx, ny, nw: Math.max(...boxes.map((b) => b.nx + b.nw)) - nx, nh: Math.max(...boxes.map((b) => b.ny + b.nh)) - ny };
  }

  const inside = (box, area) => box.nx >= area.nx - NEAR && box.ny >= area.ny - NEAR &&
    box.nx + box.nw <= area.nx + area.nw + NEAR && box.ny + box.nh <= area.ny + area.nh + NEAR;

  const overlap = (a, b) => a.nx < b.nx + b.nw - NEAR && b.nx < a.nx + a.nw - NEAR && a.ny < b.ny + b.nh - NEAR && b.ny < a.ny + a.nh - NEAR;

  // As far as all of them can go without one leaving the page
  function onPage(boxes, dx, dy) {
    const { nx, ny, nw, nh } = around(boxes);
    return [Math.max(Math.min(0, -nx), Math.min(Math.max(0, 1 - nx - nw), dx)), Math.max(Math.min(0, -ny), Math.min(Math.max(0, 1 - ny - nh), dy))];
  }

  // Whether something can lie on the page as a whole
  const fits = (box) => box.nw <= 1.002 && box.nh <= 1.002;

  // How much smaller it has to be for the room [width, height] in the middle of the page
  const share = (box, room) => Math.min(1, room[0] / box.nw, room[1] / box.nh);

  // The way [dx, dy], or as much of it as leaves the box in that room
  function within(box, room, way = [0, 0]) {
    const one = (from, size, space, by) => Math.max((1 - space) / 2, Math.min((1 + space) / 2 - size, from + by)) - from;
    return [one(box.nx, box.nw, room[0], way[0]), one(box.ny, box.nh, room[1], way[1])];
  }

  // Edges and middles of the page and of what else is on it. margin: shares [x, y] of an empty sheet
  function lines(boxes, margin = null) {
    const whole = { from: 0, to: 1, page: true };
    const found = { x: [0, 0.5, 1].map((at) => ({ at, ...whole })), y: [0, 0.5, 1].map((at) => ({ at, ...whole })) };
    if (margin) {
      found.x.push({ at: margin[0], ...whole }, { at: 1 - margin[0], ...whole });
      found.y.push({ at: margin[1], ...whole }, { at: 1 - margin[1], ...whole });
    }
    for (const b of boxes) {
      for (const at of [b.nx, b.nx + b.nw / 2, b.nx + b.nw]) found.x.push({ at, from: b.ny, to: b.ny + b.nh });
      for (const at of [b.ny, b.ny + b.nh / 2, b.ny + b.nh]) found.y.push({ at, from: b.nx, to: b.nx + b.nw });
    }
    return found;
  }

  // How far to the nearest line. 0 when none is within reach.
  function toLine(places, targets, reach) {
    let best = 0, least = reach + NEAR;
    for (const place of places) for (const { at } of targets) {
      const way = at - place;
      if (Math.abs(way) < least - NEAR) [best, least] = [way, Math.abs(way)];
    }
    return best;
  }

  const placesOf = (box) => ({ x: [box.nx, box.nx + box.nw / 2, box.nx + box.nw], y: [box.ny, box.ny + box.nh / 2, box.ny + box.nh] });

  // reach: shares [x, y] that are as far as a few pixels on the screen
  function snapMove(box, targets, reach) {
    const places = placesOf(box);
    return [toLine(places.x, targets.x, reach[0]), toLine(places.y, targets.y, reach[1])];
  }

  // The lines that a box lies on, from the one end to the other of what is lined up
  function touched(box, targets, places = placesOf(box)) {
    const found = [];
    for (const [axis, low, high] of [["x", box.ny, box.ny + box.nh], ["y", box.nx, box.nx + box.nw]]) {
      for (const place of places[axis]) {
        const on = targets[axis].filter((line) => Math.abs(line.at - place) < 0.0004);
        if (!on.length || found.some((line) => line.axis === axis && Math.abs(line.at - on[0].at) < 0.0004)) continue;
        found.push({ axis, at: on[0].at, from: Math.min(low, ...on.map((l) => l.from)), to: Math.max(high, ...on.map((l) => l.to)) });
      }
    }
    return found;
  }

  // How far each box goes to line up with the others, or one alone with the page
  function lineUp(boxes, how) {
    const area = boxes.length > 1 ? around(boxes) : { nx: 0, ny: 0, nw: 1, nh: 1 };
    const way = {
      left: (b) => [area.nx - b.nx, 0], center: (b) => [area.nx + area.nw / 2 - b.nx - b.nw / 2, 0], right: (b) => [area.nx + area.nw - b.nx - b.nw, 0],
      top: (b) => [0, area.ny - b.ny], middle: (b) => [0, area.ny + area.nh / 2 - b.ny - b.nh / 2], bottom: (b) => [0, area.ny + area.nh - b.ny - b.nh],
    }[how];
    return boxes.map(way);
  }

  // items: { id, box } from the bottom to the top. Answers their ids in the new order.
  // One step goes past the next object that is really in the way, so that every step can be seen.
  function restack(items, chosen, how) {
    const mine = items.filter((item) => chosen.has(item.id)), others = items.filter((item) => !chosen.has(item.id));
    if (how === "front" || how === "back") return (how === "front" ? [...others, ...mine] : [...mine, ...others]).map((item) => item.id);
    const order = how === "forward" ? [...items] : [...items].reverse();
    const last = order.findLastIndex((item) => chosen.has(item.id)), first = order.findIndex((item) => chosen.has(item.id));
    let past = order.findIndex((item, i) => i > first && !chosen.has(item.id) &&
      mine.some((own) => order.indexOf(own) < i && overlap(own.box, item.box)));
    if (past < 0 && last - first >= mine.length) past = last;  // Nothing in the way, but they are not together yet.
    if (past < 0) return items.map((item) => item.id);
    const moved = order.slice(0, past + 1).filter((item) => chosen.has(item.id));
    const done = [...order.slice(0, past + 1).filter((item) => !chosen.has(item.id)), ...moved, ...order.slice(past + 1)];
    return (how === "forward" ? done : done.reverse()).map((item) => item.id);
  }

  // What is sent to the program. Copies of a picture share its data here, so it is sent once and the copies name it.
  function asBody(payload) {
    const pictures = [], known = new Map();
    const rest = JSON.stringify(payload, (key, part) => {
      if (key !== "image_base64" || typeof part !== "string" || part.length < 500) return part;
      if (!known.has(part)) known.set(part, pictures.push(part) - 1);
      return { shared: known.get(part) };
    });
    return pictures.length ? `{"shared_pictures":${JSON.stringify(pictures)},"body":${rest}}` : rest;
  }

  return { asBody, fits, share, within, around, inside, overlap, onPage, lines, toLine, snapMove, touched, lineUp, restack };
})();
