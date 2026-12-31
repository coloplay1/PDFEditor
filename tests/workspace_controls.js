// Test the real exit controller with a cancelled second save and pending drafts.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const src = fs.readFileSync(require("node:path").join(__dirname, "../foldpdf/web/workspace.js"), "utf8");
const controls = new Map();
function element() {
  return {
    classList: {toggle() {}}, querySelectorAll: () => [], children: [],
    replaceChildren(...children) { this.children = children; },
    close() { this.open = false; },
    showModal() { this.open = true; },
  };
}
const $ = key => {
  if (!controls.has(key)) controls.set(key, element());
  return controls.get(key);
};
const windowStub = {addEventListener() {}};
let backup;
new Function("window", "document", "setInterval", src)(windowStub,
  {getElementById: $, createElement: element}, fn => { backup = fn; });
const state = {
  activeTabId: "B", centerView: "reader",
  tabs: [{tab_id:"A", doc_name:"A.pdf", dirty:true, revision:1},
    {tab_id:"B", doc_name:"B.pdf", dirty:false, revision:2}],
};
const exits = [], saves = [], snapshots = [];
let cancelled = true;
const drafts = new Map([["B", [{text:"abc"}]]]);
const workspace = windowStub.createWorkspace({
  state, prefs:{}, isBusy: () => false, filterToolRail() {},
  Editor: {
    pending: id => ({total: drafts.get(id)?.length || 0}),
    unsaved: id => drafts.get(id)?.length || 0,
    pictureIdsOf: () => [],
    finishInline() {},
    recoverySnapshot: id => ({drafts: drafts.get(id) || [], redactions: []}),
  },
  async apiPost(path, data) {
    if (path.endsWith("/exit") && !data.cancel) exits.push(data);
    if (path.endsWith("/checkpoint")) snapshots.push(data);
    return {recent:[],recoveries:[],status:"saved"};
  },
  async switchDocTab(id) { state.activeTabId = id; },
  async saveCurrentDocument() {
    const id = state.activeTabId;
    saves.push(id);
    if (id === "B" && cancelled) return false;
    state.tabs.find(t => t.tab_id === id).dirty = false;
    drafts.delete(id);
    return true;
  },
  toast(message) { throw Error(message); },
});
async function test() {
  await backup();
  await backup();
  assert.equal(snapshots.length, 2);
  assert.equal(snapshots[0].drafts.length, 0);
  assert.equal(snapshots[1].drafts[0].text, "abc");
  await workspace.requestExit();
  assert.deepEqual($("exit-list").children.map(row => row.textContent), ["A.pdf", "B.pdf"]);
  $("exit-cancel").onclick();
  assert.equal(exits.length, 0);
  await workspace.requestExit();
  await $("exit-save").onclick();
  assert.deepEqual(saves, ["A", "B"]);
  assert.equal(exits.length, 0);
  assert.equal(workspace.dirtyTabs()[0].tab_id, "B");
  cancelled = false;
  await workspace.requestExit();
  await $("exit-save").onclick();
  assert.deepEqual(saves, ["A", "B", "B"]);
  assert.equal(exits.length, 1);
  assert.equal(exits[0].discard, false);
  console.log("Workspace exit and recovery checks passed");
}
test().catch(err => { console.error(err); process.exitCode = 1; });
