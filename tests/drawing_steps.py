"""Random work on a document with things drawn on it, checked by how its pages look after every step."""
from __future__ import annotations

import base64
import io
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from foldpdf.pdf_engine import render_page_png
from foldpdf.server import _export_as_shown
from tests.until import until

PASTE = """(data) => {
    const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0)), clip = new DataTransfer();
    clip.items.add(new File([bytes], "shot.png", { type: "image/png" }));
    document.body.dispatchEvent(new ClipboardEvent("paste", { clipboardData: clip, bubbles: true, cancelable: true }));
}"""


def printed_page(page):
    """The first page as it goes to the printer, through the print window of a computer without one"""
    page.locator("body").evaluate("() => window.focus()")
    page.keyboard.press("Control+p")
    page.wait_for_function("!document.querySelector('#print-go').disabled")
    with page.expect_response(lambda r: "/api/doc/print_image" in r.url and "preview" not in r.url) as answer:
        page.click("#print-go")
    image = np.asarray(Image.open(io.BytesIO(answer.value.body())).convert("RGB")).astype(int)
    page.wait_for_timeout(100)
    page.evaluate("document.querySelector('#print-dialog').open && document.querySelector('#print-close').click()")
    page.locator("body").evaluate("() => window.focus()")
    return image


def shot(width, height, color, text=""):
    """A screenshot with some content as base64"""
    image = Image.new("RGB", (width, height), color)
    draw = ImageDraw.Draw(image)
    for y in range(6, height - 12, 22):
        draw.text((8, y), f"{text} {y} " * 4, fill="black")
    draw.rectangle((0, 0, width - 1, height - 1), outline="black", width=3)
    out = io.BytesIO()
    image.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def looks(pages):
    return [np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(int) for png in pages]


def of_file(path, scale=0.5):
    import pypdf

    return looks([render_page_png(path, i, scale=scale) for i in range(len(pypdf.PdfReader(path).pages))])


def same(one, two, share=0.004, least=70):
    return len(one) == len(two) and all(a.shape == b.shape and (np.abs(a - b).max(axis=2) > least).mean() < share for a, b in zip(one, two))


def unchanged(one, two):
    """Both were made the same way, so also a pale mark counts."""
    return same(one, two, 0.00001, 12)


class Work:
    """The window as somebody uses it. Every step is known by the look of all pages after it."""

    def __init__(self, app, folder, seed=0):
        self.app, self.page, self.folder, self.random = app, app.page, Path(folder), random.Random(seed)
        self.count = 0
        self.log = []
        self.states = [self.now()]
        self.at = 0
        self.kept = {}  # By the step of the document: how its pages look without marks that are not saved

    @property
    def session(self):
        return self.app.server.app_state.session

    def drawn(self):
        return self.page.evaluate("FoldPDFEditor.annotationPayload()")

    def now(self):
        self.settled()
        out = self.folder / "now.pdf"
        _export_as_shown(self.session, out, self.session.on_pages(self.drawn()))
        return of_file(out)

    def only_saved(self):
        """Printed without unsaved marks, the pages are as they were saved, or as they were when all of it became part of the document."""
        look = self.kept.get(self.session.get_state()["step"])
        if look is None:
            return
        marks, out = self.page.evaluate("FoldPDFEditor.savedPayload()"), self.folder / "kept.pdf"
        _export_as_shown(self.session, out, self.session.on_pages(self.drawn() if marks is None else marks))
        assert same(of_file(out), look, 0.0005), ("without unsaved marks", self.log)

    def settled(self):
        """Nothing is under way, and the window shows the state the server has."""
        self.page.wait_for_function("""(want) => document.querySelector('#loading-overlay').classList.contains('hidden') &&
            document.querySelectorAll('.reader-page-item').length === want""", arg=len(self.session.pages))
        self.page.wait_for_timeout(60)

    def did(self, name):
        self.log.append(name)
        look = self.now()
        if unchanged(look, self.states[self.at]):
            if self.page.locator("#btn-redo").is_disabled():
                del self.states[self.at + 1:]  # Nothing to be seen, but something new was done.
            return
        del self.states[self.at + 1:]
        self.states.append(look)
        self.at += 1

    # --- What can be done ---
    def tool(self, name):
        self.page.click(f'#edit-rail [data-canvas-tool="{name}"]')

    def put_down(self):
        for _ in range(3):
            self.page.keyboard.press("Escape")

    def spot(self):
        """Somewhere on a page that is in view"""
        n = self.random.randrange(len(self.session.pages))
        item = self.page.locator(".reader-page-item").nth(n)
        item.evaluate("e => e.scrollIntoView({ block: 'center' })")
        self.page.wait_for_timeout(120)
        box, view = item.bounding_box(), self.page.locator("#reader-scroll").bounding_box()
        top, bottom = max(box["y"], view["y"] + 70) + 10, min(box["y"] + box["height"], view["y"] + view["height"]) - 10
        return (box["x"] + 20 + self.random.random() * (box["width"] - 260), top + self.random.random() * max(1, bottom - top - 160))

    def paste(self):
        self.count += 1
        self.spot()
        before = self.page.evaluate("FoldPDFEditor.pending().edits")
        color = tuple(self.random.randint(120, 255) for _ in range(3))
        self.page.evaluate(PASTE, shot(self.random.randint(150, 700), self.random.randint(100, 500), color, f"S{self.count}"))
        edits, ask = lambda: self.page.evaluate("FoldPDFEditor.pending().edits"), self.page.locator("#app-confirm-dialog")
        assert until(lambda: edits() == before + 1 or ask.is_visible())
        if ask.is_visible():  # The page is full.
            pages, free = len(self.session.pages), self.page.locator("#app-confirm-alt").is_visible()
            answer = self.random.choice(["ok", "ok", "cancel"] + ["alt"] * free)
            new = answer == "ok" and "新增" in self.page.locator("#app-confirm-ok").inner_text()
            self.log.append(f"room: {answer}{' +page' * new}")
            self.page.click(f"#app-confirm-{answer}")
            assert until(lambda: edits() == before + (answer != "cancel") and len(self.session.pages) == pages + new)

    def draw(self):
        x, y = self.spot()
        self.tool(self.random.choice(["arrow", "rect", "ellipse", "highlight", "ink", "line"]))
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + self.random.randint(40, 200), y + self.random.randint(30, 120), steps=4)
        self.page.mouse.up()
        self.put_down()

    def write(self):
        self.count += 1
        x, y = self.spot()
        self.tool("textbox")
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + self.random.randint(80, 220), y + self.random.randint(20, 60), steps=4)
        self.page.mouse.up()
        self.page.keyboard.type(f"第{self.count}步：" + self.random.choice(["開啟設定", "確認 IP address 是否為自動取得，再按「確定」。" * 2]))
        self.page.keyboard.press("Control+Enter")
        self.put_down()

    def objects(self):
        return self.page.locator(".overlay-draft-item:not(.source-edit), .shape-hit")

    def pick(self):
        self.spot()
        for item in self.random.sample(self.objects().all(), self.objects().count()):
            box = item.bounding_box()
            view = self.page.locator("#reader-scroll").bounding_box()
            if box and box["y"] > view["y"] + 70 and box["y"] + box["height"] < view["y"] + view["height"]:
                item.dispatch_event("mousedown", {"button": 0, "clientX": box["x"] + 5, "clientY": box["y"] + 5, "bubbles": True})
                self.page.mouse.up()
                return True
        return False

    def nudge(self):
        if self.pick():
            for _ in range(3):
                self.page.keyboard.press(self.random.choice(["Shift+ArrowRight", "Shift+ArrowDown", "Shift+ArrowLeft"]))
            self.page.wait_for_timeout(950)  # The next one is a step of its own.
        self.put_down()

    def remove(self):
        if self.pick():
            self.page.keyboard.press("Delete")
        self.put_down()

    def resize(self):
        """Pulls at one of the handles of a picture or a text box, on pages that lie any way"""
        if self.pick():
            grips = self.page.locator(".overlay-draft-item.selected > :is(.draft-resize-handle, .draft-corner, .draft-edge-handle)")
            if grips.count():
                box, view = grips.nth(self.random.randrange(grips.count())).bounding_box(), self.page.locator("#reader-scroll").bounding_box()
                if box and view["y"] < box["y"] < view["y"] + view["height"] - 20:
                    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                    self.page.mouse.move(x, y)
                    self.page.mouse.down()
                    self.page.mouse.move(x + self.random.randint(-60, 60), y + self.random.randint(-60, 60), steps=4)
                    self.page.mouse.up()
        self.put_down()

    def copy(self):
        if self.pick():
            self.page.keyboard.press("Control+c")
            self.page.keyboard.press("Control+v")
            self.page.wait_for_timeout(120)
            if self.page.locator("#app-confirm-dialog").is_visible():  # Larger than the page it goes to
                self.page.click(self.random.choice(["#app-confirm-ok", "#app-confirm-cancel"]))
        self.put_down()

    # --- Several at once ---
    def choose(self):
        """All of a page, or some of them one by one. Answers how many."""
        if not self.pick():
            return 0
        if self.random.random() < 0.6:
            self.page.keyboard.press("Control+a")
        else:
            for item in self.random.sample(self.objects().all(), min(2, self.objects().count())):
                box, view = item.bounding_box(), self.page.locator("#reader-scroll").bounding_box()
                if box and box["y"] > view["y"] + 70 and box["y"] + box["height"] < view["y"] + view["height"]:
                    item.dispatch_event("mousedown", {"button": 0, "clientX": box["x"] + 5, "clientY": box["y"] + 5, "bubbles": True, "shiftKey": True})
                    self.page.mouse.up()
        return self.page.locator(".chosen-frame").count()

    def act_on(self, act):
        """Whatever is done with several is one step to undo, and choosing them is none."""
        steps = lambda: self.page.evaluate("document.querySelectorAll('#edit-history button').length")  # noqa: E731
        before = steps(), self.page.evaluate("JSON.stringify([...FoldPDFEditor.drawnByPage()])")
        if self.choose():
            assert (steps(), self.page.evaluate("JSON.stringify([...FoldPDFEditor.drawnByPage()])")) == before, self.log
            act()
            self.page.wait_for_timeout(60)
            assert steps() - before[0] <= 1 or before[0] > 40, (steps(), before[0], self.log)
        self.put_down()

    def shift_all(self):
        def act():
            box = self.page.locator(".chosen-frame").first.bounding_box()
            x, y = box["x"] + box["width"] / 2, box["y"] + min(8, box["height"] / 2)
            self.page.mouse.move(x, y)
            self.page.mouse.down()
            self.page.mouse.move(x + self.random.randint(-90, 90), y + self.random.randint(-90, 90), steps=5)
            self.page.mouse.up()
        self.act_on(act)

    def copy_all(self):
        self.act_on(lambda: self.page.keyboard.press("Control+d"))

    def line_up(self):
        self.act_on(lambda: self.page.click(f"[data-align={self.random.choice(['left', 'center', 'right', 'top', 'middle', 'bottom'])}]"))

    def restack(self):
        self.act_on(lambda: self.page.keyboard.press(self.random.choice(["Control+]", "Control+[", "Control+Shift+]", "Control+Shift+["])))

    def remove_all(self):
        self.act_on(lambda: self.page.keyboard.press("Delete"))

    def lock(self):
        """Locked and, some time later, open again. What is locked does not change."""
        marks = self.page.locator(".lock-mark button")
        if marks.count():
            self.spot()
            marks.first.dispatch_event("click")
        else:
            self.act_on(lambda: self.page.click("[data-object=lock]"))
        self.put_down()

    def on_pages(self, act):
        self.page.click("#btn-toggle-organize")
        cards = self.page.locator(".org-card")
        n = self.random.randrange(cards.count())
        cards.nth(n).locator(".org-thumb").click()
        act(n, cards.count())
        until(lambda: self.page.locator("#loading-overlay").is_hidden())
        self.page.wait_for_timeout(200)
        self.page.click("#btn-toggle-organize")

    def add_page(self):
        self.spot()
        count = len(self.session.pages)
        if count < 5:
            self.page.click("#btn-insert-blank")
            assert until(lambda: len(self.session.pages) == count + 1)

    def turn(self):
        def act(n, count):
            before = self.session.pages[n]["rotation"]
            self.page.click("#org-rot-r")
            assert until(lambda: self.session.pages[n]["rotation"] != before)
        self.on_pages(act)

    def delete_page(self):
        def act(n, count):
            if count > 1:
                self.page.click("#org-delete")
                assert until(lambda: len(self.session.pages) == count - 1)
        self.on_pages(act)

    def move_page(self):
        def act(n, count):
            order = [p["uid"] for p in self.session.pages]
            if n + 1 < count:
                self.page.keyboard.press("Alt+ArrowRight")
                assert until(lambda: [p["uid"] for p in self.session.pages] != order)
        self.on_pages(act)

    def watermark(self):
        """A tool that works on the whole document with everything on it"""
        before = self.session.get_state()["step"]
        self.page.evaluate("""() => FoldPDFEditor.commitAnnotations()""")
        self.settled()
        if self.session.get_state()["step"] != before:
            self.kept[self.session.get_state()["step"]] = self.now()

    def save(self):
        with self.page.expect_download() as download:
            self.page.keyboard.press("Control+s")
        path = self.folder / "saved.pdf"
        download.value.save_as(path)
        until(lambda: self.page.locator("#status-save").inner_text() == "已儲存")
        assert self.page.locator("#status-save").inner_text() == "已儲存" and self.page.evaluate("FoldPDFEditor.unsaved()") == 0, self.log
        assert same(of_file(path), self.states[self.at], 0.0005), ("saved", self.log)
        self.kept = {self.session.get_state()["step"]: self.states[self.at]}

    def step(self, forward):
        button = self.page.locator("#btn-redo" if forward else "#btn-undo")
        if button.is_disabled():
            assert self.at == (len(self.states) - 1 if forward else 0), (forward, self.at, len(self.states), self.log)
            return
        # Some steps change nothing that can be seen, so it goes on until something does.
        look = self.states[self.at]
        while unchanged(look, self.states[self.at]) and button.is_enabled():
            self.page.keyboard.press("Control+y" if forward else "Control+z")
            self.page.wait_for_timeout(250)  # A page and the picture on it go together, one after the other.
            look = self.now()
        if unchanged(look, self.states[self.at]):
            return
        self.at += 1 if forward else -1
        self.log.append("redo" if forward else "undo")
        assert 0 <= self.at < len(self.states) and unchanged(look, self.states[self.at]), (self.at, len(self.states), self.log)

    def at_random(self, steps):
        acts = [self.paste] * 3 + [self.draw] * 3 + [self.write] * 2 + [self.nudge, self.remove, self.copy, self.resize, self.resize, self.add_page, self.add_page,
                                                                         self.turn, self.move_page, self.delete_page, self.watermark,
                                                                         self.shift_all, self.shift_all, self.copy_all, self.line_up, self.restack, self.restack, self.remove_all, self.lock]
        for _ in range(steps):
            what = self.random.random()
            if what < 0.3:
                self.step(self.random.random() < 0.4)
            elif what < 0.4:
                self.save()
                self.log.append("save")
            else:
                act = self.random.choice(acts)
                act()
                self.did(act.__name__)
            self.only_saved()
            assert not self.app.errors, (self.app.errors, self.log)
