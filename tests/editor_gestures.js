// Exercise the production handlers with a synthetic pointer and no WebView.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const src = fs.readFileSync(path.join(__dirname, "../foldpdf/web/editor_tools.js"), "utf8");
const markup = fs.readFileSync(path.join(__dirname, "../foldpdf/web/index.html"), "utf8");
for (const id of ["font-preview-menu", "font-preview-trigger", "font-preview-list", "font-preview-search", "brush-width"]) {
  assert.ok(markup.includes('id="' + id + '"'));
}
const documentStub = {
  getElementById: id => ({value: id === "brush-width" ? "2" : "#123456"}),
  createElementNS: () => ({setAttribute(k, v) { this[k] = v; }}),
};
const host = {toast() {}, getDoc: () => ({has_document: true}), getCurrentUid: () => current};
let current = "a";
const api = new Function("document", "hostStub", "window", "return " +
  src.slice(src.indexOf("(function ()"), src.indexOf("  window.FoldPDFEditor =")) + `
  host = hostStub;
  renderOverlayForPage = syncFontFormatUI = updateFloatingBar = updateSelectedBlockButtons = () => {};
  return {ed, bindBrush, selectAllCurrentPageBlocks, applyFormatToSelectedBlocks,
    fetchTextBlocksForUid, upsertTextEditForBlock};
})();`)(documentStub, host, {});
const {ed} = api;
const layer = new EventTarget();
let poly;
layer.querySelector = () => ({appendChild: node => { poly = node; }});
layer.setPointerCapture = () => {};
const pageInfo = {uid: "a", width: 400, height: 600};
ed.pageElements.set("a", {pageInfo, layer, pageIndex: 0});
ed.pageElements.set("b", {pageInfo: {...pageInfo, uid: "b"}, pageIndex: 1});
api.bindBrush(layer, "a");
for (const zoom of [0.5, 1, 1.75]) {
  const rect = {left: 310, top: -75, width: zoom * 400, height: zoom * 600};
  layer.getBoundingClientRect = () => rect;
  const send = (kind, x, y) => layer.dispatchEvent(Object.assign(new Event("pointer" + kind), {
    pointerId: 1, button: 0, isPrimary: true,
    clientX: rect.left + x * rect.width, clientY: rect.top + y * rect.height,
  }));
  ed.mode = "underline";
  send("down", .75, .25);
  send("move", .5, .375);
  send("up", .125, .5);
  assert.equal(poly.points, "300,150 50,150");
  assert.deepEqual(ed.drafts.pop().points, [[.75, .25], [.125, .25]]);
  ed.mode = "ink";
  send("down", .125, .25);
  send("move", .375, .5);
  send("up", .75, .125);
  assert.deepEqual(ed.drafts.pop().points.slice(-2), [[.375, .5], [.75, .125]]);
  send("down", .125, .25);
  send("cancel", .375, .5);
  assert.equal(ed.drafts.length, 0);
}
async function checkSelection() {
  ed.mode = "text_edit";
  const block = {text: "1234", id: "0", nw: .013, nh: .012, font_size: 14};
  let requests = 0;
  host.apiGet = async () => { requests++; return {blocks: [block]}; };
  await Promise.all([api.fetchTextBlocksForUid("a"), api.selectAllCurrentPageBlocks()]);
  assert.equal(requests, 1);
  assert.equal(ed.selectedBlocks.size, 1);
  api.upsertTextEditForBlock("a", 0, block, {text: "9999"});
  api.applyFormatToSelectedBlocks();
  assert.equal(ed.drafts[0].text, "9999");
  assert.equal(ed.drafts[0].nw, block.nw);
  await api.selectAllCurrentPageBlocks();
  current = "b";
  await api.selectAllCurrentPageBlocks();
  assert.deepEqual([...ed.selectedBlocks.keys()], ["b::0"]);
}
checkSelection().catch(e => {console.error(e); process.exitCode = 1;});
