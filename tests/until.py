"""Waiting for what the browser does in its own time"""
from __future__ import annotations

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
