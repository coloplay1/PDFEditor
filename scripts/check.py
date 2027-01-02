"""Run the tests in the size that fits the moment. The levels are described in ARCHITECTURE.md.

    python scripts/check.py quick              L1: everything without a browser
    python scripts/check.py related            L2: what belongs to the files changed since the last commit
    python scripts/check.py related --since origin/main
    python scripts/check.py full               L3: everything, as on GitHub

Anything after -- goes to pytest, such as -- -k rotate.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# What a wide change may break first. Parts that all tools share come with these.
CORE = ["rotation_matrix", "rotation_flows", "tool_boxes", "drawn_pages", "crop", "ipc_and_session", "editor_ops", "pdf_engine"]
RELATED = {
    "page_turn.py": ["rotation_matrix", "rotation_flows", "turned_pages", "word_export", "on_the_page"],
    "pdf_engine.py": ["pdf_engine", "rotation_matrix", "crop", "protection", "api"],
    "editor_ops.py": ["editor_ops", "scan_to_word", "letter_body_mixed", "rotation_matrix", "rotation_flows", "turned_pages", "letter_places", "line_edit", "compare_text", "word_export", "text_marks"],
    "line_edit.py": ["line_edit", "editor_ops", "turned_pages", "letter_places"],
    "paragraphs.py": ["paragraphs", "line_edit"],
    "paragraph.js": ["paragraphs", "on_the_page"],
    "form_fields.py": ["editor_ops", "rotation_matrix", "protection"],
    "word_export.py": ["word_export", "scan_to_word", "letter_body_mixed", "rotation_matrix"],
    "crop_ops.py": ["crop", "rotation_matrix"],
    "crop.js": ["crop", "rotation_flows"],
    "scan_ops.py": ["scan", "rotation_matrix"],
    "scan_fix.js": ["scan", "rotation_flows"],
    "mono_ops.py": ["mono", "rotation_matrix"],
    "split_ops.py": ["split"],
    "split_tool.js": ["split"],
    "batch_ops.py": ["batch_ops", "mono", "scan"],
    "batch_center.js": ["batch_ops", "mono", "scan"],
    "batch_preview.js": ["batch_ops"],
    "merge_page.js": ["merge_result", "api"],
    "printing.py": ["printing"],
    "win_print.py": ["printing"],
    "file_menu.js": ["printing", "saved_notice", "word_export", "home"],
    "protection.py": ["protection", "pdf_engine"],
    "password_input.py": ["protection"],
    "session.py": ["ipc_and_session", "drawn_pages", "rotation_flows", "stability", "workspace"],
    "workspace.py": ["workspace", "stability", "windows"],
    "workspace.js": ["workspace", "saved_notice", "windows"],
    "windows.py": ["windows", "ipc_and_session"],
    "ipc.py": ["ipc_and_session", "windows"],
    "updates.py": ["updates"],
    "drawn_pages.js": ["drawn_pages"],
    "before_view.js": ["tool_boxes"],
    "reader.js": ["rotation_flows", "text_marks", "speech", "on_the_page"],
    "reading_order.js": ["speech", "text_marks"],
    "speech.js": ["speech", "text_marks"],
    "selection_bar.js": ["text_marks", "speech"],
    "object_layout.js": ["several_objects", "drawn_pages"],
    "editor_tools.js": ["several_objects", "drawn_pages", "rotation_flows", "text_and_brush", "text_marks", "on_the_page", "line_edit", "turned_pages"],
    "fonts.py": ["text_and_brush", "editor_ops", "line_edit"],
    "manual.html": ["manual"],
    "manual.src.html": ["manual"],
}


def changed(since: str) -> list[str]:
    git = lambda *args: subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    return sorted({*git("diff", "--name-only", since), *git("ls-files", "--others", "--exclude-standard")})


def related(files: list[str]) -> list[str]:
    """Test files that belong to changed files. What is not listed above counts as shared by all tools."""
    wanted: set[str] = set()
    for file in map(Path, files):
        if re.fullmatch(r"test_\w+\.py", file.name):
            wanted.add(file.stem[5:])
        elif file.name in RELATED:
            wanted.update(RELATED[file.name])
        elif re.match("compare_", file.name):
            wanted.update(path.stem[5:] for path in (ROOT / "tests").glob("test_compare*.py"))
        elif file.parts[0] in ("foldpdf", "tests") and file.suffix in (".py", ".js", ".html", ".css"):
            wanted.update(CORE)
    return [str(path) for name in sorted(wanted) if (path := ROOT / "tests" / f"test_{name}.py").is_file()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("level", choices=("quick", "related", "full"))
    parser.add_argument("--since", default="HEAD")
    parser.add_argument("rest", nargs="*", help="for pytest, after --")
    args = parser.parse_args()
    env = {**os.environ, "FOLDPDF_BROWSER_TEST": "1"}
    tests: list[str] = []
    if args.level == "quick":
        del env["FOLDPDF_BROWSER_TEST"]
    elif args.level == "related":
        tests = related(changed(args.since))
        if not tests:
            print("沒有需要測試的程式變更。")
            return 0
        print("測試：" + "、".join(Path(test).stem for test in tests), flush=True)
    if node := shutil.which("node"):
        for script in sorted((ROOT / "foldpdf" / "web").glob("*.js")):
            subprocess.run([node, "--check", str(script)], check=True)
        for script in sorted((ROOT / "tests").glob("*.js")):
            subprocess.run([node, str(script)], cwd=ROOT, check=True)
    workers = max(2, (os.cpu_count() or 2) * 3 // 4)  # The browsers need room as well.
    side_by_side = ["-n", str(workers), "--dist", "worksteal"] if importlib.util.find_spec("xdist") else []
    return subprocess.run([sys.executable, "-m", "pytest", "-q", *side_by_side, *tests, *args.rest], cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
