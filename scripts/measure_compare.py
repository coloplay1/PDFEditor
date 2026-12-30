"""Counts what the comparison tells in vain and what it misses, with time and memory

    python scripts/measure_compare.py [folder of another version of FoldPDF]

Every case runs in a process of its own, so that the memory is that of the case.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WORK = """
import json, sys, time
sys.path[:0] = [sys.argv[1], sys.argv[2]]
from pathlib import Path
from tests.compare_cases import CASES, judge
from foldpdf.compare_ops import compare_pdfs
case = CASES[int(sys.argv[3])]
old, new = Path(sys.argv[4]), Path(sys.argv[5])
start = time.perf_counter()
result = compare_pdfs(old, new)
seconds = time.perf_counter() - start
vain, missed = judge(result, case.truth)
try:
    import resource
    memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
except ImportError:  # Windows
    import ctypes, ctypes.wintypes as w
    counters = (ctypes.c_size_t * 10)()
    ctypes.windll.psapi.GetProcessMemoryInfo(w.HANDLE(-1), ctypes.byref(counters), ctypes.sizeof(counters))
    memory = counters[1] / 2 ** 20  # The peak follows the size of the record and the count of page faults.
print(json.dumps([len(vain), len(missed), len(case.truth), seconds, memory]))
"""


def main() -> None:
    sys.path.insert(0, str(ROOT))
    from tests.compare_cases import CASES

    code = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT
    print("| 案例 | 真正差異 | 誤報 | 漏報 | 時間（秒） | 記憶體峰值（MB） |\n| --- | ---: | ---: | ---: | ---: | ---: |")
    total = [0, 0]
    for number, case in enumerate(CASES):
        with tempfile.TemporaryDirectory() as folder:
            old, new = case.build(Path(folder))
            done = subprocess.run([sys.executable, "-c", WORK, str(code), str(ROOT), str(number), str(old), str(new)], capture_output=True, text=True, check=True, cwd=folder)
        vain, missed, true, seconds, memory = json.loads(done.stdout.splitlines()[-1])
        total[0] += vain
        total[1] += missed
        print(f"| {case.name} | {true} | {vain} | {missed} | {seconds:.2f} | {memory:.0f} |")
    print(f"| 合計 |  | {total[0]} | {total[1]} |  |  |")


if __name__ == "__main__":
    main()
