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


def pull(page: Any, what: Any, to: str, at: tuple[float, float] = (0.5, 0.4)) -> None:
    """Press on something, move it onto a box of the tool at the right and let go"""
    from playwright.sync_api import expect

    until(lambda: what.bounding_box() == (time.sleep(0.1) or what.bounding_box()))  # It has come to rest.
    box, target = what.bounding_box(), page.locator(to).bounding_box()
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
