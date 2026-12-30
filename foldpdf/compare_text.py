"""What is said in two versions of a page, however its lines are broken and its columns arranged

Lines are where a layout happens to end. Compared line by line, a sentence that wraps one word earlier counts as
taken out and put in again. So the words are compared here, and what comes out are sentences that say something else.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter, defaultdict
from typing import Any, NamedTuple, Optional, Sequence

import numpy as np

from .compare_shapes import Shifts

_WORD = re.compile(r"[A-Za-z0-9\u00c0-\u024f]+(?:[.,:/'’_-][A-Za-z0-9\u00c0-\u024f]+)*|\s+|.", re.S)
_TAILS = set("gjpqyQJ,;()[]{}|/_ç（），；")
_END = set("。！？!?；;")
LEAST = 4  # So many words in a row were moved. Fewer are found anywhere.
SHORT = 3  # Sentences with fewer words are in every table and say nothing about where they belong.


def set_running_apart(pages: Sequence[Sequence[dict[str, Any]]]) -> None:
    """Marks headers and footers, which stand at one height on many pages. Long text may run into them and is not one with them."""
    foot = lambda line: line["ny"] + line.get("baseline", line["nh"])
    heights = [{round(foot(line) * 400) for line in lines if not 0.07 < line["ny"] + line["nh"] / 2 < 0.93} for lines in pages]
    often = Counter(at for page in heights for at in page)
    for lines, own in zip(pages, heights):
        for line in lines:
            at = round(foot(line) * 400)
            line["running"] = bool(line.get("slanted")) or at in own and max(often[at - 1], often[at], often[at + 1]) >= max(2, 0.3 * len(pages))


class Word(NamedTuple):
    text: str
    line: int
    left: float
    right: float
    block: int
    sentence: int


class PageText:
    """The words of a page in the order they are read, with the place of each and the sentence it belongs to"""

    def __init__(self, lines: Sequence[dict[str, Any]], ignore_space: bool = True, wide: float = 0.7):
        """wide: width of the page as a share of its height, since the lines are measured in shares of both"""
        self.wide = wide
        self.lines = list(lines)
        self.words: list[Word] = []
        self.sentences: list[str] = []
        for number, block in enumerate(self._blocks()):
            self._read(number, block, ignore_space)
        self.keys = [word.text for word in self.words]
        # From which word to which every sentence goes
        self.spans: list[tuple[int, int]] = []
        for i, word in enumerate(self.words):
            if i and word.sentence == self.words[i - 1].sentence:
                self.spans[-1] = (self.spans[-1][0], i + 1)
            else:
                self.spans.append((i, i + 1))

    def reach(self, first: int, last: int) -> tuple[int, int]:
        """The words of some sentences in a row"""
        start = self.spans[first][0] if first < len(self.spans) else len(self.words)
        return start, max(start, self.spans[last - 1][1]) if last > first else start

    def _rows(self) -> list[dict[str, Any]]:
        """Pieces that stand on one line. Keys and links in the middle of a sentence are pieces of their own."""
        rows: list[dict[str, Any]] = []
        starts = Counter(round(line["nx"] * 500) for line in self.lines)
        # Where three lines begin, a column does, however little room there is between the cells.
        column = lambda line, gap: gap > 0.4 * line["nh"] and starts[round(line["nx"] * 500)] >= 3
        foot = lambda line: line["ny"] + line.get("baseline", line["nh"])
        for i, line in sorted(enumerate(self.lines), key=lambda row: (row[1]["nx"], row[1]["ny"])):
            tall = line["nh"]
            # The number of a step stands beside its text, and is read before or after it by a hair.
            apart = lambda r: line.get("slanted") or self.lines[r["at"][0]].get("slanted") or len(r["at"]) == 1 and self.lines[r["at"][0]]["text"].isdecimal() and (line["nx"] - r["nx"] - r["nw"]) * self.wide > 0.4 * tall
            row = next((r for r in rows if r["running"] == line.get("running", False) and not apart(r) and not column(line, (line["nx"] - r["nx"] - r["nw"]) * self.wide) and abs(r["foot"] - foot(line)) < 0.22 * min(tall, r["nh"])
                        and -0.5 * tall < (line["nx"] - r["nx"] - r["nw"]) * self.wide < 1.15 * max(tall, r["nh"])), None)
            if row is None:
                rows.append({"foot": foot(line), "at": [i], "running": line.get("running", False), **{key: line[key] for key in ("nx", "ny", "nw", "nh")}})
                continue
            row["at"].append(i)
            bottom = max(row["ny"] + row["nh"], line["ny"] + tall)
            row["ny"] = min(row["ny"], line["ny"])
            row.update(nw=line["nx"] + line["nw"] - row["nx"], nh=bottom - row["ny"])
        return sorted(rows, key=lambda r: (round(r["foot"], 3), r["nx"]))

    def _blocks(self) -> list[list[int]]:
        """Rows right below each other in the same column, so that a sentence goes on in the next one"""
        blocks: list[list[dict[str, Any]]] = []
        rows = self._rows()
        beside = Counter(round(row["foot"] * 600) for row in rows)
        ends: dict[int, float] = defaultdict(float)  # How far the text goes that begins at a place
        for row in rows:
            at = round(row["nx"] * 500)
            ends[at] = max(ends[at], row["nx"] + row["nw"])
        for row in rows:
            best = None
            # Cells of a table stand in one line, and further below the last ones than the lines of a text.
            cell = max(beside[round(row["foot"] * 600) + k] for k in (-1, 0, 1)) > 1
            for block in () if row["running"] else blocks:
                last = block[-1]
                if last["running"]:
                    continue
                gap, tall = row["ny"] - last["ny"] - last["nh"], min(row["nh"], last["nh"])
                shared = min(row["nx"] + row["nw"], last["nx"] + last["nw"]) - max(row["nx"], last["nx"])
                # A line as long as any in its column goes on in the next one. After a shorter one another cell begins.
                full = last["nx"] + last["nw"] + 1.5 * last["nh"] / self.wide > max(ends.get(round(last["nx"] * 500) + k, 0) for k in (-1, 0, 1)) and last["nw"] * self.wide > 6 * last["nh"]
                if (-0.45 * tall < gap < (0.46 if cell and not full else 1.1) * tall and shared > 0.5 * min(row["nw"], last["nw"])
                        and max(row["nh"], last["nh"]) < 1.45 * tall and (best is None or gap < best[0])):
                    best = (gap, block)
            if best:
                best[1].append(row)
            else:
                blocks.append([row])
        self.ends: set[int] = set()  # Lines after which there was room for the next word: the text ended there.
        for block in blocks:
            right = max(row["nx"] + row["nw"] for row in block)
            for row, after in zip(block, block[1:]):
                first = self.lines[after["at"][0]]
                word = _WORD.match(first["text"])
                share = min(1.0, len(word.group()) / max(1, len(first["text"]))) if word else 0
                if row["nx"] + row["nw"] + share * first["nw"] + 2.5 * row["nh"] / self.wide < right:
                    self.ends.add(row["at"][-1])
        return [[i for row in block for i in row["at"]] for block in blocks]

    def _read(self, number: int, block: list[int], ignore_space: bool) -> None:
        said = ""
        sentence = len(self.sentences)

        def close():
            nonlocal said, sentence
            if said.strip():
                self.sentences.append(said.strip())
                sentence = len(self.sentences)
            said = ""

        for at in block:
            line = self.lines[at]
            text, edges = line["text"], line.get("edges") or []
            if said and said[-1].isascii() and text[:1].isascii() and said[-1] not in " -/":
                said += " "
            place = 0
            for found_part in _WORD.finditer(text):
                part, whole = found_part.group(), found_part.start()
                size = len(part.encode("utf-16-le")) // 2
                found = edges[place:place + size]
                place += size
                left, right = (found[0][0], found[-1][1]) if found else (line["nx"], line["nx"] + line["nw"])
                if not part.isspace():
                    self.words.append(Word(part, at, left, right, number, sentence))
                elif not ignore_space:
                    self.words.append(Word(part, at, left, right, number, sentence))
                said += part
                # A full stop after a word, not after a number, an initial or something short like "No."
                if part in _END or part == "." and text[whole + len(part):whole + len(part) + 1] in ("", " ") and re.search(r"[A-Za-z]{4}\.$", said):
                    close()
            if at in self.ends:
                close()
            if not ignore_space:
                self.words.append(Word("\n", at, line["nx"] + line["nw"], line["nx"] + line["nw"], number, sentence))
        close()

    def tails(self) -> list[dict[str, float]]:
        """Right below words with a letter like g or p. How far a font says its letters go down is often less than they do."""
        found = []
        for i, word in enumerate(self.words):
            if _TAILS.intersection(word.text):
                for box in self.boxes([i]):
                    found.append({**box, "ny": box["ny"] + box["nh"], "nh": 0.2 * box["nh"]})
        return found

    def area(self, numbers: Sequence[int]) -> tuple[float, float, float, float]:
        """The sides of a box around some words"""
        words = [self.words[i] for i in numbers]
        lines = [self.lines[word.line] for word in words]
        return (min(word.left for word in words), min(line["ny"] for line in lines), max(word.right for word in words), max(line["ny"] + line["nh"] for line in lines))

    def crossed(self, box: dict[str, float]) -> bool:
        """Whether other text is printed over the words in a box"""
        over = lambda line: (min(line["nx"] + line["nw"], box["nx"] + box["nw"]) - max(line["nx"], box["nx"]) > 0
                             and min(line["ny"] + line["nh"], box["ny"] + box["nh"]) - max(line["ny"], box["ny"]) > 0.15 * min(line["nh"], box["nh"]))
        return sum(map(over, self.lines)) > 1

    def boxes(self, numbers: Sequence[int]) -> list[dict[str, float]]:
        """The places of some words, those next to each other in one box"""
        found: list[list[float]] = []
        last = None
        for i in sorted(numbers):
            word = self.words[i]
            if word.right <= word.left:
                continue
            if last is not None and i - last <= 2 and found[-1][0] == word.line:
                found[-1][2] = max(found[-1][2], word.right)
            else:
                found.append([word.line, word.left, word.right])
            last = i
        return [{"nx": round(left, 5), "ny": round(self.lines[line]["ny"], 5), "nw": round(right - left, 5),
                 "nh": round(self.lines[line]["nh"], 5)} for line, left, right in found]


def _joined(sentences: Sequence[str]) -> str:
    """Sentences in a row. Where a Chinese one merely went on in the next line, nothing comes in between."""
    text = ""
    for sentence in sentences:
        wide = text and sentence and ord(text[-1]) > 0x2E7F and ord(sentence[0]) > 0x2E7F and text[-1] not in _END
        text += ("" if wide or not text else " ") + sentence
    return text


def _runs(free: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for i in free:
        if runs and runs[-1][-1] == i - 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def _elsewhere(old: list[str], new: list[str], free_old: list[int], free_new: list[int], least: int) -> list[tuple[int, int]]:
    """Words that are not where they were but still there: pairs of an old and a new number"""
    pairs: list[tuple[int, int]] = []
    for _ in range(200):
        a: list[Any] = []
        b: list[Any] = []
        for side, words, free in ((a, old, free_old), (b, new, free_new)):
            for number, run in enumerate(_runs(free)):
                side += [(words[i], i) for i in run] + [((id(side), number), None)]  # Never the same on both sides
        match = difflib.SequenceMatcher(None, [w for w, _ in a], [w for w, _ in b], autojunk=False).find_longest_match()
        found = [(a[match.a + k][1], b[match.b + k][1]) for k in range(match.size)]
        # Something short counts when it is all there is, like a heading or the text of a cell.
        whole = match.size and all((at == 0 or side[at - 1][1] is None) and side[at + match.size][1] is None
                                   for side, at in ((a, match.a), (b, match.b)))
        letters = sum(len(old[i]) for i, _ in found if old[i][0].isalnum())
        if sum(old[i][0].isalnum() for i, _ in found) < least and not (whole and letters > 1):
            break
        pairs += found
        gone, there = {i for i, _ in found}, {j for _, j in found}
        free_old = [i for i in free_old if i not in gone]
        free_new = [j for j in free_new if j not in there]
        if not free_old or not free_new:
            break
    return pairs


class Match:
    """Two pages and which words of one are which of the other"""

    def __init__(self, old: PageText, new: PageText):
        self.old, self.new = old, new
        self.where: list[Optional[int]] = [None] * len(old.words)
        self.stayed: list[tuple[int, int]] = []
        self.moved: list[tuple[int, int]] = []
        self.gone_on: list[set[int]] = [set(), set()]  # Words that went on to another page or came from one
        self._running()
        # Whole sentences first. In a list whose lines resemble each other, the longest run of words may join two halves.
        parts = [[tuple(page.keys[a:b]) for a, b in page.spans] for page in (old, new)]
        kept = {j for j in self.where if j is not None}
        for s, (a, _) in enumerate(old.spans):
            if self.where[a] is not None:
                parts[0][s] = ("old", s)
        for t, (b, _) in enumerate(new.spans):
            if b in kept:
                parts[1][t] = ("new", t)
        for tag, s1, s2, t1, _ in difflib.SequenceMatcher(None, *parts, autojunk=False).get_opcodes():
            for s, t in zip(range(s1, s2), range(t1, len(new.spans))) if tag == "equal" else ():
                if len(parts[0][s]) >= SHORT:
                    self._keep(zip(range(*old.spans[s]), range(*new.spans[t])))
        # Then those that stand elsewhere on the page. Another page may say the same, and has its own.
        gone, come = map(set, self.free())
        left: dict[tuple, list[tuple[int, int]]] = defaultdict(list)
        for part, span in zip(parts[1], new.spans):
            if len(part) >= 6 and come.issuperset(range(*span)):
                left[part].append(span)
        for part, span in zip(parts[0], old.spans):
            if left.get(part) and gone.issuperset(range(*span)):
                pairs = list(zip(range(*span), range(*left[part].pop(0))))
                self.moved += pairs
                for i, j in pairs:
                    self.where[i] = j

    def _running(self) -> None:
        """Headers and footers stay with those at the same place, whatever the page between them does"""
        words = [defaultdict(list), defaultdict(list)]
        for page, found in zip((self.old, self.new), words):
            for i, word in enumerate(page.words):
                if page.lines[word.line].get("running"):
                    found[word.line].append(i)
        for line, one in words[0].items():
            a = self.old.lines[line]
            for other, two in words[1].items():
                b = self.new.lines[other]
                if abs(a["nx"] - b["nx"]) < 0.02 and abs(a["ny"] - b["ny"]) < 0.01 and [self.old.keys[i] for i in one] == [self.new.keys[j] for j in two]:
                    for i, j in zip(one, two):
                        self.where[i] = j
                    del words[1][other]
                    break

    def _alone(self) -> None:
        """A number or a word for itself, like that of a step in its circle. A little higher or lower it is read before or after
        the text beside it. It is the same when it went along with what is around it."""
        shifts = None
        # First all that belongs to one sentence, then what is on one line, as the cells of a column may be read as one.
        for level in ("sentence", "line"):
            sides = []
            for page, free in zip((self.old, self.new), self.free()):
                found = []
                for run in _runs(free):
                    ends = [n for n in range(1, len(run)) if getattr(page.words[run[n]], level) != getattr(page.words[run[n - 1]], level)]
                    for n, end in zip([0, *ends], [*ends, len(run)]):
                        if end - n <= LEAST:
                            word = page.words[run[n]]
                            found.append((tuple(page.keys[i] for i in run[n:end]), run[n], run[end - 1] + 1, (word.left, page.lines[word.line]["ny"])))
                sides.append(found)
            if not all(sides):
                return
            shifts = shifts or Shifts(self.same_places())
            for text, a, b, here in list(sides[0]):
                fits = [part for part in sides[1] if part[0] == text and shifts.fits(here, part[3])]
                if fits:
                    part = min(fits, key=lambda p: abs(p[3][0] - here[0]) + abs(p[3][1] - here[1]))
                    sides[1].remove(part)
                    sides[0].remove((text, a, b, here))
                    self._pair(a, b, part[1])
        # Several of them, all different, that kept their order among each other moved as a group, like the numbers on a picture.
        left = sides[0]
        once = {part[0]: part for part in sides[1]}
        group = [(part, once[part[0]]) for part in left if part[0] in once]
        if len(group) >= 3 and len(group) == len(left) == len(sides[1]) == len(once) == len({part[0] for part in left}):
            order = lambda p, q, k: 0 if abs(p[3][k] - q[3][k]) < 0.012 else (1 if p[3][k] > q[3][k] else -1)
            if all(order(p, q, k) * order(r, s, k) >= 0 for n, (p, r) in enumerate(group) for q, s in group[n + 1:] for k in (0, 1)):
                for one, other in group:
                    self._pair(one[1], one[2], other[1])

    def _pair(self, a: int, b: int, there: int) -> None:
        for i in range(a, b):
            self.where[i] = there + i - a

    def _keep(self, pairs) -> None:
        for i, j in pairs:
            self.where[i] = j
            self.stayed.append((i, j))

    def finish(self) -> None:
        """What is left between the sentences that stayed, word by word, and then wherever it is"""
        self.stayed.sort()
        free = [set(side) for side in self.free()]
        steps: list[tuple[str, list[int], list[int]]] = []
        last = (-1, -1)
        for i, j in [*self.stayed, (len(self.old.words), len(self.new.words))]:
            a = [k for k in range(last[0] + 1, i) if k in free[0]]
            b = [k for k in range(last[1] + 1, j) if k in free[1]]
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [self.old.keys[k] for k in a], [self.new.keys[k] for k in b], autojunk=False).get_opcodes():
                steps.append((tag, a[i1:i2], b[j1:j2]))
            steps.append(("kept", [], []))
            last = (i, j)
        # A word or two in common between two long changes are chance, and only cut one change into pieces.
        size = lambda k: max(len(steps[k][1]), len(steps[k][2])) if 0 <= k < len(steps) and steps[k][0] != "kept" else 0
        for k, (tag, a, b) in enumerate(steps):
            if tag == "equal" and (len(a) > 2 or min(size(k - 1), size(k + 1)) <= 2 * len(a) + 1):
                self._keep(zip(a, b))
        self.stayed.sort()
        more = _elsewhere(self.old.keys, self.new.keys, *self.free(), LEAST)
        self.moved += more
        for i, j in more:
            self.where[i] = j
        self._alone()

    def free(self) -> tuple[list[int], list[int]]:
        taken = {j for j in self.where if j is not None}
        return ([i for i, j in enumerate(self.where) if j is None and i not in self.gone_on[0]],
                [j for j in range(len(self.new.words)) if j not in taken and j not in self.gone_on[1]])

    def unlike(self) -> bool:
        """Whether two pages have so little in common that a list of what differs would help nobody"""
        sizes = len(self.old.words), len(self.new.words)
        kept = [size - len(free) for size, free in zip(sizes, self.free())]
        return min(sizes) >= 40 and max(kept) < 0.2 * min(sizes)

    def same_places(self) -> list[tuple[dict[str, float], dict[str, float]]]:
        """Where the same words stand on both pages, in pieces that lie on one line in both"""
        found, run = [], []

        def close():
            if run:
                a, b = self.old.boxes([i for i, _ in run]), self.new.boxes([j for _, j in run])
                if len(a) == len(b) == 1:
                    found.append((a[0], b[0]))
            run.clear()

        for i, j in enumerate(self.where):
            if j is None:
                close()
                continue
            if run and (run[-1] != (i - 1, j - 1) or self.old.words[i].line != self.old.words[i - 1].line
                        or self.new.words[j].line != self.new.words[j - 1].line):
                close()
            run.append((i, j))
        close()
        return found

    def really_moved(self) -> list[tuple[list[int], list[int]]]:
        """Runs that stand somewhere else among their neighbours. Another order of reading is not a move."""
        shifts = sorted((self.old.lines[self.old.words[i].line]["ny"], self.new.lines[self.new.words[j].line]["ny"]) for i, j in self.stayed)
        found = []
        for run in _pair_runs(sorted(self.moved)):
            if sum(len(self.old.words[i].text) for i, _ in run if self.old.words[i].text[0].isalnum()) < 6:
                continue
            i, j = run[0]
            a, b = self.old.lines[self.old.words[i].line], self.new.lines[self.new.words[j].line]
            near = sorted(shifts, key=lambda s: abs(s[0] - a["ny"]))[:40]
            usual = sorted(there - here for here, there in near)[len(near) // 2] if near else 0.0
            if abs(b["ny"] - a["ny"] - usual) > 0.045 or abs(self.new.words[j].left - self.old.words[i].left) > 0.25:
                found.append(([i for i, _ in run], [j for _, j in run]))
        return found

    def changes(self, pages_on: int = 0) -> list[dict[str, Any]]:
        """Sentences that say something else, with the places of the words that differ.

        pages_on: how many pages further back this one is now. Its printed number went along, which is no difference.
        """
        old, new = self.old, self.new
        free_old, free_new = self.free()
        if any(self.gone_on):
            # What is left of a sentence that a page end cut is often just its full stop.
            marks = [j for j in free_new if not new.keys[j].isalnum()]
            for i in [i for i in free_old if not old.keys[i].isalnum()]:
                same = next((j for j in marks if new.keys[j] == old.keys[i]), None)
                if same is not None:
                    marks.remove(same)
                    free_old.remove(i)
                    free_new.remove(same)
        if pages_on:
            at_edge = lambda page, i: not 0.1 < page.lines[page.words[i].line]["ny"] < 0.88 and page.keys[i].isdecimal()
            for i in [i for i in free_old if at_edge(old, i)]:
                for j in [j for j in free_new if at_edge(new, j) and int(new.keys[j]) == int(old.keys[i]) + pages_on]:
                    free_old.remove(i)
                    free_new.remove(j)
                    break
        sizes = [Counter(word.sentence for word in page.words) for page in (old, new)]
        shared: Counter = Counter()
        for i, j in enumerate(self.where):
            if j is not None:
                shared[old.words[i].sentence, new.words[j].sentence] += 1
        # Sentences that have enough in common belong together, also when one was cut in two.
        group = {("old", s): ("old", s) for s in sizes[0]} | {("new", s): ("new", s) for s in sizes[1]}

        def root(key):
            while group[key] != key:
                key = group[key]
            return key

        for (s, t), n in shared.items():
            if n >= 0.3 * min(sizes[0][s], sizes[1][t]) or n >= 8:
                group[root(("new", t))] = root(("old", s))
        members: dict[Any, tuple[set, set]] = defaultdict(lambda: (set(), set()))
        for key in group:
            members[root(key)][key[0] == "new"].add(key[1])
        words: dict[Any, tuple[list, list]] = defaultdict(lambda: ([], []))
        for i in free_old:
            words[root(("old", old.words[i].sentence))][0].append(i)
        for j in free_new:
            words[root(("new", new.words[j].sentence))][1].append(j)
        found = []
        for key, (gone, come) in words.items():
            olds, news = members[key]
            if olds and news:
                kind = "replace"
            else:
                kind = "delete" if olds else "insert"
            join = lambda page, numbers: _joined([page.sentences[s] for s in sorted(numbers) if s < len(page.sentences)])
            found.append(dict(kind=kind, old_text=join(old, olds) if olds else "", new_text=join(new, news) if news else "",
                              gone=gone, come=come))
        found = self._gathered(self._beside(found))
        for run_old, run_new in self.really_moved():
            text = ""
            for i in run_old:
                word = old.words[i]
                apart = text and (word.line != old.words[i - 1].line or word.left - old.words[i - 1].right > 0.002)
                text += (" " if apart and text[-1].isascii() and word.text[0].isascii() else "") + word.text
            found.append(dict(kind="move", old_text=text, new_text=text, gone=run_old, come=run_new))
        out = []
        for chg in found:
            for part in chg.get("parts") or [chg]:
                part.update(old_boxes=old.boxes(part.pop("gone")), new_boxes=new.boxes(part.pop("come")))
            if chg["old_boxes"] or chg["new_boxes"]:
                out.append(chg)
        return sorted(out, key=lambda chg: min((b["ny"], b["nx"]) for b in chg["new_boxes"] or chg["old_boxes"]))

    def _gathered(self, found: list[dict]) -> list[dict]:
        """Where most of a paragraph is another one, or several in a row are, that is one change and no list of words.

        What it consists of is kept as its parts. Short texts like the cells of a table stay on their own, since there every number counts.
        """
        pages = self.old, self.new
        blocks: tuple[dict, dict] = ({}, {})
        for page, side in zip(pages, blocks):
            for i, word in enumerate(page.words):
                side.setdefault(word.block, []).append(i)
        areas = [{number: page.area(words) for number, words in side.items()} for page, side in zip(pages, blocks)]
        # A few letters in a row are alike in any two Chinese sentences, and nobody would say that they stayed.
        kept: tuple[set, set] = (set(), set())
        shared: Counter = Counter()
        for run in _pair_runs([(i, j) for i, j in enumerate(self.where) if j is not None]):
            shared.update((self.old.words[i].block, self.new.words[j].block) for i, j in run)
            if len(run) >= 3:
                kept[0].update(i for i, _ in run)
                kept[1].update(j for _, j in run)
        for side in (0, 1):
            kept[side].update(self.gone_on[side])
        nodes = [(side, number) for side in (0, 1) for number in blocks[side]]
        group = {node: node for node in nodes}

        def root(node):
            while group[node] != node:
                node = group[node]
            return node

        for (a, b), n in shared.items():
            if n >= 8 or n >= 0.3 * min(len(blocks[0][a]), len(blocks[1][b])):
                group[root((1, b))] = root((0, a))
        own = [{(side, page.words[i].block) for side, page, key in ((0, self.old, "gone"), (1, self.new, "come")) for i in chg[key]} for chg in found]
        for places in own:
            first, *others = sorted(places)
            for other in others:
                group[root(other)] = root(first)
        members: dict[Any, list] = defaultdict(list)
        for node in nodes:
            members[root(node)].append(node)
        changed = {root(next(iter(places))) for places in own}

        def much(key) -> bool:
            words = [[i for side, number in members[key] if side == at for i in blocks[at][number]] for at in (0, 1)]
            if any(pages[at].lines[pages[at].words[i].line].get("running") for at in (0, 1) for i in words[at]):
                return False
            if words[0] and words[1] and max(map(len, words)) < 12:
                return False
            return sum(len(set(words[at]) - kept[at]) for at in (0, 1)) > 0.5 * sum(map(len, words))

        whole = {key for key in changed if much(key)}

        def next_to(side: int, a: int, b: int) -> bool:
            """Whether nothing that stayed stands between two blocks of a column"""
            one, two = sorted((areas[side][a], areas[side][b]), key=lambda box: box[1])
            high = pages[side].lines[pages[side].words[blocks[side][a][0]].line]["nh"]
            if min(one[2], two[2]) <= max(one[0], two[0]) or two[1] - one[3] > 3 * high:
                return False
            return not any(root((side, number)) not in whole and one[3] - 0.3 * high < (box[1] + box[3]) / 2 < two[1] + 0.3 * high
                           and box[0] < max(one[2], two[2]) and box[2] > min(one[0], two[0]) for number, box in areas[side].items())

        parts = sorted(whole)
        together = {key: key for key in parts}

        def head(key):
            while together[key] != key:
                key = together[key]
            return key

        for n, one in enumerate(parts):
            for two in parts[n + 1:]:
                if head(one) != head(two) and any(next_to(side, a, b) for side, a in members[one] for other, b in members[two] if side == other):
                    together[head(two)] = head(one)
        out, gathered = [], defaultdict(list)
        for chg, places in zip(found, own):
            key = root(next(iter(places)))
            if key in whole:
                gathered[head(key)].append(chg)
            else:
                out.append(chg)
        for key, inner in gathered.items():
            sides = [sorted({number for part in parts if head(part) == key for side, number in members[part] if side == at}, key=lambda b: blocks[at][b][0]) for at in (0, 1)]
            size = max(sum(len(blocks[at][number]) for number in sides[at]) for at in (0, 1))
            if size < 12 or len(inner) == 1 and inner[0]["kind"] != "replace":
                out += inner
                continue
            texts, frames = [], []
            for at in (0, 1):
                numbers = sorted({pages[at].words[i].sentence for number in sides[at] for i in blocks[at][number]})
                texts.append(_joined([pages[at].sentences[s] for s in numbers if s < len(pages[at].sentences)]))
                boxes: list[list] = []
                for number in sides[at]:
                    box = areas[at][number]
                    near = next((other for other in boxes if any(next_to(at, number, b) for b in other[1])), None)
                    if near:
                        near[0] = (min(near[0][0], box[0]), min(near[0][1], box[1]), max(near[0][2], box[2]), max(near[0][3], box[3]))
                        near[1].append(number)
                    else:
                        boxes.append([box, [number]])
                frames.append([{"nx": round(x0, 5), "ny": round(y0, 5), "nw": round(x1 - x0, 5), "nh": round(y1 - y0, 5)} for (x0, y0, x1, y1), _ in boxes])
            out.append(dict(kind="replace" if all(texts) else "delete" if texts[0] else "insert", block=True, old_text=texts[0], new_text=texts[1],
                            old_boxes=frames[0], new_boxes=frames[1], parts=inner))
        return out

    def _beside(self, found: list[dict]) -> list[dict]:
        """New sentences that follow each other are one addition. A sentence that took the place of another replaced it."""
        out = [chg for chg in found if chg["kind"] == "replace"]
        for kind, page, key, text in (("delete", self.old, "gone", "old_text"), ("insert", self.new, "come", "new_text")):
            last = None
            for chg in sorted((c for c in found if c["kind"] == kind), key=lambda c: c[key][0]):
                if last and chg[key][0] == last[key][-1] + 1 and page.words[chg[key][0]].block == page.words[last[key][-1]].block:
                    last[key] += chg[key]
                    last[text] = _joined([last[text], chg[text]])
                else:
                    out.append(chg)
                    last = chg
        after = {i: j for i, j in self.stayed}
        for gone in [c for c in out if c["kind"] == "delete"]:
            i, k = gone["gone"][0] - 1, gone["gone"][-1] + 1
            for come in [c for c in out if c["kind"] == "insert"]:
                j, m = come["come"][0] - 1, come["come"][-1] + 1
                a, b = self.old.words[gone["gone"][0]], self.new.words[come["come"][0]]
                spot = max(abs(a.left - b.left), abs(self.old.lines[a.line]["ny"] - self.new.lines[b.line]["ny"])) < 0.004  # A new number in the old place
                if spot or (i < 0 and j < 0 or after.get(i) == j and i >= 0) and (after.get(k) == m or k == len(self.old.words) and m == len(self.new.words)):
                    gone.update(kind="replace", new_text=come["new_text"], come=come["come"])
                    out.remove(come)
                    break
        return out


def _pair_runs(pairs: list[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    runs: list[list[tuple[int, int]]] = []
    for i, j in pairs:
        if runs and runs[-1][-1] == (i - 1, j - 1):
            runs[-1].append((i, j))
        else:
            runs.append([(i, j)])
    return runs


def match_pages(pairs: Sequence[tuple[Optional[PageText], Optional[PageText]]]) -> list[Match]:
    """Compares pages with each other. Text that no longer fits goes on to the next page: neither taken out nor added."""
    matches = [Match(old or PageText([]), new or PageText([])) for old, new in pairs]

    def neighbours():
        for step in (1, -1, 2, -2):
            for n, here in enumerate(matches):
                if 0 <= n + step < len(matches):
                    gone, come = here.free()[0], matches[n + step].free()[1]
                    if gone and come:
                        yield here, matches[n + step], set(gone), set(come)

    flows: set[tuple[int, int]] = set()
    for here, there, gone, come in neighbours():
        left: dict[tuple, list[tuple[int, int]]] = defaultdict(list)
        for a, b in there.new.spans:
            if b - a >= 6 and come.issuperset(range(a, b)):
                left[tuple(there.new.keys[a:b])].append((a, b))
        for a, b in here.old.spans:
            same = left.get(tuple(here.old.keys[a:b]))
            if same and gone.issuperset(range(a, b)):
                flows.add((id(here), id(there)))
                here.gone_on[0].update(range(a, b))
                there.gone_on[1].update(range(*same.pop(0)))
    for match in matches:
        match.finish()
    for here, there, gone, come in neighbours():
        for i, j in _elsewhere(here.old.keys, there.new.keys, sorted(gone), sorted(come), 6):
            here.gone_on[0].add(i)
            there.gone_on[1].add(j)
            flows.add((id(here), id(there)))
    # Where much went on to the next page, so did the short rest: the end of a sentence that the old page end had cut.
    for here, there, gone, come in neighbours():
        if (id(here), id(there)) in flows:
            pairs = _elsewhere(here.old.keys, there.new.keys, sorted(gone), sorted(come), 2)
            rest = _runs(sorted(come - {j for _, j in pairs}))
            for run in _runs(sorted(gone - {i for i, _ in pairs})):
                same = next((other for other in rest if [there.new.keys[j] for j in other] == [here.old.keys[i] for i in run]), None)
                if same:
                    rest.remove(same)
                    pairs += zip(run, same)
            here.gone_on[0].update(i for i, _ in pairs)
            there.gone_on[1].update(j for _, j in pairs)
    return matches


def pair_pages(old: Sequence[PageText], new: Sequence[PageText], pictures: Optional[np.ndarray] = None) -> list[tuple[Optional[int], Optional[int]]]:
    """Which page became which, when some were put in or taken out in between.

    pictures: how much pages without words resemble each other, a row for every old page. Below 0 it is not known.
    """
    n, m = len(old), len(new)
    number: dict[str, int] = {}
    for page in (*old, *new):
        for key in page.keys:
            number.setdefault(key, len(number))
    # How often every word is on every page
    bags = [np.zeros((len(side), len(number)), dtype=np.uint8) for side in (old, new)]
    for bag, side in zip(bags, (old, new)):
        for row, page in zip(bag, side):
            for key, times in Counter(page.keys).items():
                row[number[key]] = min(times, 255)
    sizes = [bag.sum(axis=1, dtype=np.int64) for bag in bags]

    def alike(i, others):
        less, more = np.minimum(sizes[0][i], sizes[1][others]), np.maximum(sizes[0][i], sizes[1][others])
        share = np.minimum(bags[0][i], bags[1][others]).sum(axis=1, dtype=np.int64) / np.maximum(more, 1)
        # Pictures and scans tell nothing. They stay with their neighbours.
        found = np.where(less < 8, np.where(more < 30, 0.45, 0.1), share)
        if pictures is None:
            return found
        # Any two pages of text resemble each other in small. Only the upper half tells them apart.
        seen = pictures[i, others]
        return np.where((more < 30) & (seen >= 0), np.clip((seen - 0.5) * 2, 0, 1), found)

    def its_own(i):
        """Whether the page at the same place is the one, and no other scan resembles it more"""
        return alike(i, slice(i, i + 1))[0] > 0.4 and (pictures is None or pictures[i, i] < 0 or pictures[i, i] >= pictures[i].max() - 0.01)

    if n == m and all(its_own(i) for i in range(n)):
        return [(i, i) for i in range(n)]
    if n * m > 250000:
        return [(i if i < n else None, i if i < m else None) for i in range(max(n, m))]
    score = [[0.0] * (m + 1) for _ in range(n + 1)]
    same = [alike(i, slice(None)).tolist() for i in range(n)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            score[i][j] = max(score[i + 1][j], score[i][j + 1], score[i + 1][j + 1] + same[i][j] if same[i][j] > 0.3 else 0.0)
    rows: list[tuple[Optional[int], Optional[int]]] = []
    gone: list[int] = []
    come: list[int] = []

    def close():
        # Pages between two that match took each other's place as far as they go.
        for k in range(max(len(gone), len(come))):
            rows.append((gone[k] if k < len(gone) else None, come[k] if k < len(come) else None))
        gone.clear()
        come.clear()

    i = j = 0
    while i < n and j < m:
        if same[i][j] > 0.3 and score[i][j] == score[i + 1][j + 1] + same[i][j]:
            close()
            rows.append((i, j))
            i, j = i + 1, j + 1
        elif score[i + 1][j] >= score[i][j + 1]:
            gone.append(i)
            i += 1
        else:
            come.append(j)
            j += 1
    gone += range(i, n)
    come += range(j, m)
    close()
    return rows
