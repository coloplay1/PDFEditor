import sys, tempfile
from pathlib import Path
import cv2, numpy as np
print("CV", cv2.__version__, np.__version__, cv2.getBuildInformation().split("CPU/HW features")[1][:500])
import foldpdf.compare_scans as s
from foldpdf.compare_ops import compare_pdfs
from tests.compare_cases import CASES, judge
onto, closer, missing, rules = s._onto, s._closer, s._missing, s._missing_rules
def f(a, b):
    m = onto(a, b); print("  ONTO", None if m is None else m.round(5).tolist()); return m
def g(a, b, m, p):
    n = closer(a, b, m, p); print("  CLOSER", n.round(5).tolist(), len(p)); return n
def h(a, b, p):
    r = missing(a, b, p); print("  MISSING", len(p), r[:9]); return r
s._onto, s._closer, s._missing = f, g, h
for case in CASES:
    if "縮小" in case.name or "重新掃描" in case.name:
        r = compare_pdfs(*case.build(Path(tempfile.mkdtemp())))
        print(case.name.encode("unicode_escape"), [c["new_boxes"] for c in r["pages"][0]["changes"]][:4])
