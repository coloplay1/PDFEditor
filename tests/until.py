"""Waiting for what the browser does in its own time"""
from __future__ import annotations

import re
import time
from typing import Any, Callable


def until(look: Callable[[], Any], right: Callable[[Any], bool] = bool, seconds: float = 6) -> Any:
    """What look() returns as soon as it is right. After that time it is returned as it is, for the test to fail on.

    Styles, sizes and saved settings follow a click a moment later. How long that takes depends on the computer.
    """
    end = time.monotonic() + seconds
    while True:
        seen = look()
        if right(seen) or time.monotonic() > end:
            return seen
        time.sleep(0.03)


def compare_tabs(page: Any, old: int = 1, new: int = 2) -> None:
    """Choose open tabs for the comparison, counted from one in the order of the tab bar"""
    for side, number in (("old", old), ("new", new)):
        page.locator(f"#cmp-{side}-source").select_option(index=number)


def at_rest(what: Any, seconds: float = 0.7) -> dict[str, float]:
    """The place of something on the page once it stays. Pages are drawn again, and sized again, a moment after a panel or
    a tab has changed, and what is being drawn on one at that moment is lost."""
    look = """(e, ms) => {
        const b = e.getBoundingClientRect(), now = performance.now(), at = [b.x, b.y, b.width, b.height].join();
        if (e.restedAt !== at) { e.restedAt = at; e.restedSince = now; }
        return now - e.restedSince >= ms;
    }"""
    assert until(lambda: what.is_visible() and what.evaluate(look, seconds * 1000), seconds=15)
    return what.bounding_box()


def pull(page: Any, what: Any, to: str, at: tuple[float, float] = (0.5, 0.4)) -> None:
    """Press on something, move it onto a box of the tool at the right and let go"""
    from playwright.sync_api import expect

    box, target = at_rest(what, 0.3), page.locator(to).bounding_box()
    page.mouse.move(box["x"] + box["width"] * at[0], box["y"] + min(300, box["height"] * at[1]))
    page.mouse.down()
    page.mouse.move(target["x"] - 60, target["y"] + 40, steps=5)
    for step in range(8):
        page.mouse.move(target["x"] + 30 + 8 * step, target["y"] + 15)
    expect(page.locator(to)).to_have_class(re.compile("is-over"))
    page.mouse.up()
    expect(page.locator(".is-over")).to_have_count(0)
    expect(page.locator(".tab-ghost")).to_have_count(0)


def pull_tab(page: Any, name: str, to: str) -> None:
    pull(page, page.locator(".doc-tab", has_text=f"{name}.pdf"), to, at=(0.3, 0.5))
