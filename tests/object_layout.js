"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");

global.window = {};
require(path.join(__dirname, "..", "foldpdf", "web", "object_layout.js"));
const o = window.objectLayout;
const box = (nx, ny, nw, nh) => ({ nx, ny, nw, nh });
const near = (a, b) => a.forEach((v, i) => assert(Math.abs(v - b[i]) < 1e-9, `${a} is not ${b}`));

// All stay on the page, and keep their places to each other.
near(o.onPage([box(0.1, 0.1, 0.2, 0.2), box(0.6, 0.5, 0.3, 0.1)], 0.5, -0.5), [0.1, -0.1]);
near(o.onPage([box(0, 0, 0.5, 1.2)], 0, 0.2), [0, 0]);  // Taller than the page

// Edges, middles, and the nearest one wins.
const targets = o.lines([box(0.2, 0.2, 0.2, 0.1)]);
near(o.snapMove(box(0.205, 0.6, 0.1, 0.1), targets, [0.01, 0.01]), [-0.005, 0]);
near(o.snapMove(box(0.247, 0.6, 0.1, 0.1), targets, [0.01, 0.01]), [0.003, 0]);
near(o.snapMove(box(0.32, 0.72, 0.1, 0.1), targets, [0.01, 0.01]), [0, 0]);
near(o.snapMove(box(0.32, 0.904, 0.1, 0.1), targets, [0.01, 0.01]), [0, -0.004]);
assert.equal(o.lines([], [0.06, 0.04]).x.length, 5);
const [line] = o.touched(box(0.2, 0.6, 0.1, 0.1), targets);
assert.deepEqual([line.axis, line.at, line.from, line.to].map((v) => (typeof v === "number" ? Math.round(v * 1e6) / 1e6 : v)), ["x", 0.2, 0.2, 0.7]);

// Several line up with each other, one with the page.
const pair = [box(0.1, 0.1, 0.2, 0.1), box(0.5, 0.4, 0.4, 0.2)];
near(o.lineUp(pair, "left").flat(), [0, 0, -0.4, 0]);
near(o.lineUp(pair, "right").flat(), [0.6, 0, 0, 0]);
near(o.lineUp(pair, "middle").flat(), [0, 0.2, 0, -0.15]);
near(o.lineUp([pair[0]], "center").flat(), [0.3, 0]);

// What lies on top
const stack = [["a", 0], ["b", 0.05], ["c", 0.6], ["d", 0.1]].map(([id, nx]) => ({ id, box: box(nx, 0.1, 0.2, 0.2) }));
const after = (ids, how, items = stack) => o.restack(items, new Set(ids), how).join("");
assert.equal(after(["a"], "front"), "bcda");
assert.equal(after(["d", "b"], "back"), "bdac");
assert.equal(after(["a"], "forward"), "bacd");
assert.equal(after(["b"], "forward"), "acdb");  // Past c, which is somewhere else, and d, which is in the way
assert.equal(after(["c"], "forward"), "abcd");  // Nothing is in the way.
assert.equal(after(["d"], "backward"), "adbc");
assert.equal(after(["a", "b"], "forward"), "cdab");
assert.equal(after(["d"], "forward"), "abcd");
assert.equal(after(["a", "d"], "forward"), "bacd");
// Copies of a picture are sent once.
const picture = "x".repeat(600), sent = o.asBody({ uid: "p", annotations: [{ image_base64: picture }, { image_base64: picture }, { image_base64: "short" }, { text: picture }] });
assert.deepEqual(JSON.parse(sent), { shared_pictures: [picture],
  body: { uid: "p", annotations: [{ image_base64: { shared: 0 } }, { image_base64: { shared: 0 } }, { image_base64: "short" }, { text: picture }] } });
assert.equal(o.asBody({ a: 1 }), '{"a":1}');
console.log("Objects line up, snap and lie on top as wanted.");
