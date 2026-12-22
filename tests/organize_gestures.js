// Exercise production handlers with delayed responses, without a browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const src = fs.readFileSync(require("node:path").join(__dirname, "../foldpdf/web/app.js"), "utf8");
const controls = new Map();
const document = {
  getElementById(id) {
    if (!controls.has(id)) controls.set(id, {
      showModal() {}, select() {}, remove() {}, validity: {valid: true},
      get valueAsNumber() { return Number(this.value); },
    });
    return controls.get(id);
  },
};
const requests = [];
// app.js reads the page address and saved view settings while it loads.
globalThis.localStorage = {getItem: () => null, setItem() {}, removeItem() {}};
const app = new Function("document", "window", "requests", "return " +
  src.slice(0, src.lastIndexOf("  if (Editor) {")) + `
  state.doc = {has_document:true, page_count:174, pages:Array.from({length:174},
    (_,i) => ({uid:'u'+(i+1), page_number:i+1, rotation:0}))};
  state.currentUid = 'u2';
  state.activeTabId = 'A';
  state.centerView = 'organize';
  let active = 0;
  apiPost = async(path, body) => {
    if (++active !== 1) throw Error("simultaneous rotations");
    requests.push({path, body});
    await new Promise(resolve => setTimeout(resolve, 5));
    --active;
    return {document:{...state.doc, pages:state.doc.pages.map(p =>
      body.uids.includes(p.uid) ? {...p, rotation:(p.rotation + body.delta) % 360} : p)}};
  };
  syncGridSelection = uid => { state.currentUid = uid; };
  applyDocState = doc => { state.doc = doc; };
  showPreviewBanner = () => {};
  toast = msg => { throw Error(msg); };
  return {selectCard, chooseInsertion, insertionIndex, runRotate, state};
})();`)(document, {addEventListener() {}, location: {search: ""}}, requests);

async function checks() {
  const {selectCard, chooseInsertion, insertionIndex, runRotate, state} = app;
  await runRotate(90);
  assert.equal(requests.length, 0);
  state.selectedUids.add("u147");
  chooseInsertion(false);
  assert.equal(insertionIndex(), 147);
  controls.get("insert-side").value = "before";
  assert.equal(insertionIndex(), 146);
  controls.get("insert-page").value = 1;
  assert.equal(insertionIndex(), 0);
  selectCard("u147");
  selectCard("u148", true);
  chooseInsertion(true);
  assert.equal(insertionIndex(), 148);
  controls.get("insert-page").value = 174;
  assert.equal(insertionIndex(), 174);
  await Promise.all([runRotate(90), runRotate(90)]);
  assert.equal(requests.length, 2);
  assert.equal(state.doc.pages[146].rotation, 180);
  assert.equal(state.doc.pages[147].rotation, 180);
  assert.equal(state.doc.pages[1].rotation, 0);
  await Promise.all([runRotate(270), runRotate(270)]);
  assert.equal(state.doc.pages[146].rotation, 0);
  assert.equal(state.selectedUids.size, 2);
  selectCard("u147", true);
  await runRotate(90);
  assert.deepEqual(requests.at(-1).body.uids, ["u148"]);
  const stale = runRotate(90);
  state.activeTabId = "B";
  await stale;
  assert.equal(requests.length, 5);
  console.log("Organizer gesture checks passed");
}
checks().catch(err => { console.error(err); process.exitCode = 1; });
