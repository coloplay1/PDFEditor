"""On Windows: prints a real document into a file with the printer that every Windows has, and looks at the result"""
import logging
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
logging.basicConfig(level=logging.INFO, stream=sys.stdout)

from foldpdf import win_print  # noqa: E402

if sys.platform != "win32":
    sys.exit("only on Windows")
with tempfile.TemporaryDirectory() as folder:
    print(win_print.check(Path(folder)))
