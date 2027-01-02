"""Places on pages that are shown turned. Everything that turns a place, a box or a drawing uses these.

Turns are in degrees, clockwise as seen on the screen, in steps of 90. Shares of a page count from its top left corner
as it is shown, from 0 to 1. PDF points count from the bottom left of the page as it is stored.
"""

from __future__ import annotations

from typing import Callable, Sequence


def turned_box(box: Sequence[float], turn: int) -> list[float]:
    """Left, top, right and bottom as shares of the page, after the page with the box on it has been turned"""
    a, b, c, d = box
    for _ in range(turn % 360 // 90):
        a, b, c, d = 1 - d, a, 1 - b, c
    return [a, b, c, d]


def seen_from(bounds: Sequence[float], turn: int) -> Callable[[float, float], tuple[float, float]]:
    """For a place in PDF points: how far it is from the left and from the top once the page is shown turned.

    bounds are the left, bottom, right and top of the page as it is stored.
    """
    left, bottom, right, top = bounds
    return {
        90: lambda x, y: (y - bottom, x - left),
        180: lambda x, y: (right - x, y - bottom),
        270: lambda x, y: (top - y, right - x),
    }.get(turn % 360, lambda x, y: (x - left, top - y))


def sheet_matrix(turn: int, width: float, height: float) -> tuple[float, float, float, float, float, float]:
    """Puts an upright sheet, drawn in PDF points, onto a page of this width and height so that it lies turned there"""
    return {
        90: (0, -1, 1, 0, 0, height),
        180: (-1, 0, 0, -1, width, height),
        270: (0, 1, -1, 0, width, 0),
    }.get(turn % 360, (1, 0, 0, 1, 0, 0))
