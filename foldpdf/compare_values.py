"""Amounts, dates, percentages, quantities and periods in a paragraph that was rewritten

A rewritten paragraph is one difference, and nobody reads every word of it. That a sum in it is another one should not
be found out later. Rules only: what cannot be told apart is said to have changed, without guessing what became what.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any, Iterable, NamedTuple, Optional

_DIGITS = {**{ch: i for i, ch in enumerate("零一二三四五六七八九")}, "〇": 0, "兩": 2, "两": 2, **{ch: i for i, ch in enumerate("零壹貳參肆伍陸柒捌玖")}, "叁": 3}
_TENS = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000}
_HAN = "[零〇一二三四五六七八九十百千萬億兩两壹貳參叁肆伍陸柒捌玖拾佰仟]"
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_CURRENCY = {"NT$": "TWD", "NTD": "TWD", "TWD": "TWD", "新臺幣": "TWD", "新台幣": "TWD", "臺幣": "TWD", "台幣": "TWD", "$": "TWD", "元": "TWD", "US$": "USD", "USD": "USD", "美元": "USD", "美金": "USD",
             "HK$": "HKD", "港幣": "HKD", "RMB": "CNY", "CNY": "CNY", "人民幣": "CNY", "¥": "JPY", "JPY": "JPY", "日圓": "JPY", "日幣": "JPY", "€": "EUR", "EUR": "EUR", "歐元": "EUR", "£": "GBP"}
_BEFORE = "|".join(re.escape(name) for name in sorted((name for name in _CURRENCY if name != "元"), key=len, reverse=True))
_COUNTED = "台|臺|件|個(?!月|工作|人)|份|組|套|箱|人(?!民)|名|張|枚|支|隻|輛|間|戶|坪|公斤|公克|公噸|噸|公里|公尺|公分|平方公尺|小包|瓶|包|盒|本|冊|棟|筆|次|kg|km|GB|MB|TB|pcs|sets|units"
_PERIOD = {"日": ("日", 1), "天": ("日", 1), "days": ("日", 1), "day": ("日", 1), "週": ("日", 7), "周": ("日", 7), "星期": ("日", 7), "weeks": ("日", 7), "week": ("日", 7),
           "個月": ("月", 1), "months": ("月", 1), "month": ("月", 1), "年": ("月", 12), "years": ("月", 12), "year": ("月", 12), "小時": ("時", 1), "hours": ("時", 1), "hour": ("時", 1),
           "個工作日": ("工作日", 1), "工作日": ("工作日", 1), "個工作天": ("工作日", 1), "工作天": ("工作日", 1), "working days": ("工作日", 1), "business days": ("工作日", 1)}
_UNITS = "|".join(sorted(_PERIOD, key=len, reverse=True))

# Numbers that only say where something stands
_PLACES = re.compile(rf"第\s*(?:\d+|{_HAN}+)\s*(?:頁|章|節|條|項|款|點|目|版|次|步|列|欄|號|份|件|筆|個|屆|期)(?:之\d+)?|(?:附件|附錄|表|圖|頁)\s*[A-Z]?\d+(?:[-.]\d+)*|(?<![\d.$])\d+(?:\.\d+){{2,}}(?![\d.]*\s*[%％])|\bp(?:age|p)?\.?\s*\d+(?:[-–]\d+)?", re.I)
_DATE = re.compile(r"(?:民國|中華民國)?\s*(\d{2,4})\s*(?:年|/|-|\.)\s*(\d{1,2})\s*(?:月|/|-|\.)\s*(\d{1,2})(?!\d)\s*日?|(?:民國)?\s*(\d{2,4})\s*年\s*(\d{1,2})\s*月|(?<![\d/])(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_SHARE = re.compile(rf"({_NUM})\s*(%|‰)|(千|百)分之\s*({_NUM}|{_HAN}+(?:點{_HAN}+)?)")
_MONEY = re.compile(rf"(?:({_BEFORE})\s*({_NUM}|{_HAN}+)\s*([萬億千百]?)\s*(?:元|圓)?整?)|(?:({_NUM}|{_HAN}{{2,}})\s*([萬億千百]?)\s*(元|圓|美元|美金|日圓|歐元)整?)", re.I)
_TIME = re.compile(rf"(?<![\d年月/.-])({_NUM}|{_HAN}+)\s*({_UNITS})(?!\d)(?!曆|度|份|薪|報|級)", re.I)
_AMOUNT = re.compile(rf"({_NUM}|{_HAN}+)\s*({_COUNTED})(?![a-z])", re.I)

# What a number is about. Two that are about different things did not become each other.
_ABOUT = {"付款": "付款|支付|匯付|付清|尾款|餘額|貨款|價金|匯款|繳", "保固": "保固|保修|維護期", "交貨": "交貨|交付|送達|出貨|到貨", "期間": "有效|效期|合約期|租期|任期|為期", "逾期": "逾期|遲延|違約|罰", "通知": "通知|告知|答覆|回覆", "折扣": "折扣|優惠|減價"}


class Value(NamedTuple):
    kind: str
    unit: str
    number: float
    text: str
    about: frozenset[str]


def _number(text: str) -> Optional[float]:
    text = text.replace(",", "")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    whole, _, rest = text.partition("點")
    total, part, digit = 0, 0, 0
    if all(ch in _DIGITS for ch in whole) and len(whole) > 1:
        return float("".join(str(_DIGITS[ch]) for ch in whole))
    for ch in whole:
        if ch in _DIGITS:
            digit = _DIGITS[ch]
        elif ch in _TENS:
            part, digit = part + (digit or 1) * _TENS[ch], 0
        elif ch in "萬億":
            total, part, digit = (total + part + digit) * (10 ** 4 if ch == "萬" else 10 ** 8), 0, 0
        else:
            return None
    value = float(total + part + digit)
    return value + (float("0." + "".join(str(_DIGITS[ch]) for ch in rest)) if rest and all(ch in _DIGITS for ch in rest) else 0)


def values(text: str) -> list[Value]:
    """The numbers in a text that somebody would have to answer for, each only once"""
    text = unicodedata.normalize("NFKC", text)
    text = _PLACES.sub(lambda found: " " * len(found.group()), text)
    taken = bytearray(len(text))
    found: list[Value] = []

    def add(match: re.Match, kind: str, unit: str, number: Optional[float]) -> None:
        a, b = match.span()
        if number is None or any(taken[a:b]):
            return
        taken[a:b] = b"\1" * (b - a)
        start = max((text.rfind(mark, 0, a) for mark in "。；;！？!?"), default=-1) + 1
        ends = [end for end in (text.find(mark, b) for mark in "。；;！？!?") if end >= 0]
        # The clause it stands in, and where that says nothing the whole sentence
        clause = text[max(start, text.rfind("，", 0, a) + 1):min([*ends, *(end for end in (text.find("，", b),) if end >= 0), len(text)])]
        told = [frozenset(name for name, words in _ABOUT.items() if re.search(words, part)) for part in (clause, text[start:min([*ends, len(text)])])]
        found.append(Value(kind, unit, round(number, 6), " ".join(match.group().split()), told[0] or told[1]))

    for m in _DATE.finditer(text):
        y, mo, d = (m[1], m[2], m[3]) if m[1] else (m[4], m[5], "0") if m[4] else ("0", m[6], m[7])
        year = int(y) + (1911 if 0 < int(y) < 200 else 0)
        if 1 <= int(mo) <= 12 and int(d) <= 31 and (not int(y) or 1900 < year < 2200):
            add(m, "日期", "", year * 10000 + int(mo) * 100 + int(d))
    for m in _SHARE.finditer(text):
        add(m, "百分比", "", (_number(m[1]) or 0) / (1 if m[2] == "%" else 10) if m[1] else (_number(m[4]) or 0) / (1 if m[3] == "百" else 10))
    for m in _MONEY.finditer(text):
        name, digits, times = (m[1], m[2], m[3]) if m[1] else (m[6], m[4], m[5])
        number = _number(digits)
        unit = _CURRENCY.get(name.upper() if name.isascii() else name, "TWD")
        add(m, "金額", unit, number * {"": 1, "百": 100, "千": 1000, "萬": 10 ** 4, "億": 10 ** 8}[times or ""] if number is not None else None)
    for m in _TIME.finditer(text):
        unit, times = _PERIOD[m[2].lower() if m[2].isascii() else m[2]]
        number = _number(m[1])
        if number is not None and not (m[2] == "年" and number > 200):  # A year, not years
            add(m, "期限", unit, number * times)
    for m in _AMOUNT.finditer(text):
        if m[1] in ("一", "兩"):
            continue  # 一次、一份: a way to speak
        add(m, "數量", m[2].replace("臺", "台").lower(), _number(m[1]))
    return found


def changed_values(old: str, new: str) -> Optional[dict[str, Any]]:
    """What became of the numbers of a paragraph. pairs: old and new where that is beyond doubt. more: others changed as well."""
    sides = [values(old), values(new)]
    keys = [Counter((v.kind, v.unit, v.number) for v in side) for side in sides]
    left = []
    for side, spare in zip(sides, (keys[0] - keys[1], keys[1] - keys[0])):
        out = []
        for value in side:
            if spare[value[:3]] > 0:
                spare[value[:3]] -= 1
                out.append(value)
        left.append(out)
    if not left[0] and not left[1]:
        return None
    pairs, more = [], False
    for kind in dict.fromkeys(v.kind for v in (*left[0], *left[1])):
        gone, come = ([v for v in side if v.kind == kind] for side in left)
        about = gone and come and gone[0].about and come[0].about and not gone[0].about & come[0].about
        if len(gone) == len(come) == 1 and (gone[0].unit == come[0].unit or kind in ("金額", "期限")) and not about:
            pairs.append([gone[0].text, come[0].text])
        else:
            more = True
    return {"pairs": pairs, "more": more}


def note(found: Optional[dict[str, Any]]) -> list[str]:
    """What to show below a difference, line by line"""
    if not found:
        return []
    if not found["pairs"]:
        return ["本段包含數值變更"]
    return ["本段包含重要數值變更", *(f"{old} → {new}" for old, new in found["pairs"]), *(["另有其他數值變更"] if found["more"] else [])]


def of_parts(parts: Iterable[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The same for a change that consists of others"""
    parts = [part for part in parts if part["kind"] != "move"]
    return changed_values("。".join(part["old_text"] for part in parts), "。".join(part["new_text"] for part in parts))
