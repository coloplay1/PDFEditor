// Runs with Node: how the words of a paragraph are spread over its lines
const assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path");
global.window = {};
new Function("window", fs.readFileSync(path.join(__dirname, "../foldpdf/web/paragraph.js"), "utf8"))(window);
const { pieces, join, spread, lay } = window.paragraphFlow;
const width = (ch) => (ch.codePointAt(0) >= 0x2e80 ? 10 : 5), of = (room, ...texts) => texts.map((text) => ({ text, room }));
const texts = (found) => found.lines.map((line) => line.text);

assert.deepEqual(pieces("他說（好）。OK then"), ["他", "說", "（好）。", "OK ", "then"]);
assert.equal(join(of(0, "one two", "three")).text, "one two three");
assert.equal(join(of(0, "第一行", "第二行")).text, "第一行第二行");

// Ten letters a line. A corrected letter changes one line only.
const lines = of(100, "一二三四五六七八九十", "甲乙丙丁戊己庚辛壬癸", "子丑寅卯");
assert.deepEqual(texts(spread(lines, "一二三四五六七八九十甲乙丙字戊己庚辛壬癸子丑寅卯", width, 10)), ["一二三四五六七八九十", "甲乙丙字戊己庚辛壬癸", "子丑寅卯"]);
// New words push the others on to the end of the paragraph.
assert.deepEqual(texts(spread(lines, "一二三新字四五六七八九十甲乙丙丁戊己庚辛壬癸子丑寅卯", width, 10)), ["一二三新字四五六七八", "九十甲乙丙丁戊己庚辛", "壬癸子丑寅卯"]);
// Only from the line that changed
assert.deepEqual(texts(spread(lines, "一二三四五六七八九十甲乙丙丁新字戊己庚辛壬癸子丑寅卯", width, 10)), ["一二三四五六七八九十", "甲乙丙丁新字戊己庚辛", "壬癸子丑寅卯"]);
// Taken out words pull them back, and lines can become empty.
assert.deepEqual(texts(spread(lines, "一二三四五六七八九十壬癸子丑寅卯", width, 10)), ["一二三四五六七八九十", "壬癸子丑寅卯", ""]);
assert.deepEqual(texts(spread(lines, "一二三四五甲乙丙丁戊己庚辛壬癸子丑寅卯", width, 10)), ["一二三四五甲乙丙丁戊", "己庚辛壬癸子丑寅卯", ""]);
assert.deepEqual(texts(spread(lines, "", width, 10)), ["", "", ""]);
// One letter less is no reason to move everything.
assert.deepEqual(texts(spread(lines, "一二三四六七八九十甲乙丙丁戊己庚辛壬癸子丑寅卯", width, 10)), ["一二三四六七八九十", "甲乙丙丁戊己庚辛壬癸", "子丑寅卯"]);
// Marks do not start a line, words are not broken.
assert.deepEqual(texts(spread(of(100, "一二三四五六七八九十", ""), "一二三四五六七八九十，十一", width, 10)), ["一二三四五六七八九", "十，十一"]);
assert.deepEqual(texts(spread(of(50, "one two", "three"), "one two extra three", width, 10)), ["one two", "extra three".slice(0, 5)]);
assert.equal(spread(of(50, "one two", "three"), "one two extra three", width, 10).rest, "three");
assert.equal(texts(spread(of(50, "短"), "https://a.very.long/address", width, 10))[0], "https://");
// A line ended by hand stays ended.
let ended = spread(lines, "一二三\n四五六七八九十甲乙丙丁戊己庚辛壬癸子丑寅卯", width, 10);
assert.deepEqual(texts(ended).slice(0, 2), ["一二三", "四五六七八九十甲乙丙"]);
assert.equal(ended.lines[0].ended, true);
const again = join([...ended.lines, { text: ended.rest }]).text;
assert.equal(again, "一二三\n四五六七八九十甲乙丙丁戊己庚辛壬癸子丑寅卯");
// Nothing is lost, whatever is typed.
let seed = 7;
const random = (n) => (seed = (seed * 16807) % 2147483647) % n;
for (let round = 0; round < 3000; round++) {
  const now = join(lines).text, from = random(now.length), to = from + random(now.length - from + 1);
  const typed = Array.from({ length: random(30) }, () => "新增，（字）a b-1。\n"[random(14)] || "x").join("");
  const after = now.slice(0, from) + typed + now.slice(to), found = spread(lines, after, width, 10);
  const all = join([...found.lines, { text: found.rest }]).text;
  assert.equal(all.replace(/\s/g, ""), after.replace(/\s/g, ""), JSON.stringify([after, found]));
  for (const line of found.lines) if (!lines.some((l) => l.text === line.text)) assert.ok([...line.text].reduce((s, c) => s + width(c), 0) <= 100 / 0.97 + 25, line.text);
}
// Room below, and none
const more = "一二三四五六七八九十甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥";
assert.deepEqual(lay(lines, more, { width, wide: 10, restRoom: 100, rows: 2 }), { ...spread(lines, more, width, 10), need: 1, full: false });
const full = lay(lines, more, { width, wide: 10, restRoom: 100, rows: 0 });
assert.ok(full.full && !full.rest && full.lines[2].text === "子丑寅卯辰巳午未申酉戌亥");
console.log("Paragraph checks passed");
