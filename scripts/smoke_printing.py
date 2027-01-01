"""On Windows: prints a real document into a file with the printer that every Windows has, and looks at the result.

Then it opens the window of the driver and the print window of Windows, presses their buttons, and looks whether what was
chosen in FoldPDF went in and came back. Pictures of both go to the folder that is given.
"""
import ctypes
import logging
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
logging.basicConfig(level=logging.INFO, stream=sys.stdout)

from foldpdf import win_print  # noqa: E402

if sys.platform != "win32":
    sys.exit("only on Windows")
from ctypes import wintypes  # noqa: E402

user = ctypes.WinDLL("user32")
user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user.GetDlgItem.restype, user.GetDlgItem.argtypes = wintypes.HWND, [wintypes.HWND, ctypes.c_int]
EACH = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
pictures = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def words(hwnd):
    text, kind = ctypes.create_unicode_buffer(300), ctypes.create_unicode_buffer(100)
    user.GetWindowTextW(hwnd, text, 300)
    user.GetClassNameW(hwnd, kind, 100)
    return kind.value, text.value


def windows(parent=None):
    found = []
    call = EACH(lambda hwnd, _: found.append(hwnd) or True)
    user.EnumChildWindows(parent, call, 0) if parent else user.EnumWindows(call, 0)
    return found


def press(name, button):
    """Waits for a dialog of this program, tells what is in it, and presses OK (1) or Cancel (2)"""
    for _ in range(300):
        time.sleep(0.1)
        for hwnd in windows():
            owner = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == os.getpid() and user.IsWindowVisible(hwnd) and words(hwnd)[0] == "#32770":
                time.sleep(1.5)
                print(name, words(hwnd), [words(child) for child in windows(hwnd) if words(child)[1]], flush=True)
                if pictures:
                    from PIL import ImageGrab

                    pictures.mkdir(parents=True, exist_ok=True)
                    try:
                        ImageGrab.grab().save(pictures / f"{name}.png")
                    except OSError as error:
                        print("no picture:", error)
                user.PostMessageW(hwnd, 0x111, button, user.GetDlgItem(hwnd, button) or 0)
                return
    print(name, "did not open. Windows:", [words(hwnd) for hwnd in windows() if user.IsWindowVisible(hwnd)], flush=True)
    os._exit(1)


def in_time():
    time.sleep(150)
    print("A window did not close.", flush=True)
    os._exit(1)


def opened(name, button, show):
    threading.Thread(target=press, args=(name, button), daemon=True).start()
    told = show()
    print(name, {**told, "driver": len(told["driver"])} if told else told, flush=True)
    return told


with tempfile.TemporaryDirectory() as folder:
    print(win_print.check(Path(folder)))
printer = next((name for name in win_print.printers()["printers"] if win_print.writes_a_file(name)), "")
if printer:
    threading.Thread(target=in_time, daemon=True).start()
    chosen = {"copies": 2, "gray": False, "duplex": "off", "paper": 8, "landscape": True}
    told = opened("system", 1, lambda: win_print.system(printer, chosen, 0, (2, 3), 5))
    # Nobody changed anything: it lies, on A3, twice, pages 2 and 3.
    assert told["printer"] == printer and told["span"] == (2, 3) and told["changed"] == ["copies"], told
    assert (told["now"]["landscape"], told["now"]["paper"], told["now"]["copies"]) == (True, 8, 2), told
    later = win_print.about(printer, told["driver"])["now"]  # The next print begins as always.
    assert (later["landscape"], later["paper"], later["copies"]) == tuple(win_print.about(printer)["now"][what] for what in ("landscape", "paper", "copies"))
    assert opened("system-all", 1, lambda: win_print.system(printer, chosen, 0, (1, 5), 5))["span"] == (1, 5)
    assert opened("system-some", 1, lambda: win_print.system(printer, chosen, 0, None, 5))["span"] is None
    assert opened("system-cancel", 2, lambda: win_print.system(printer, chosen, 0, None, 5)) is None
    told = opened("driver", 1, lambda: win_print.setup(printer, chosen, 0))
    assert told["changed"] == [] and told["now"]["landscape"] and told["now"]["paper"] == 8, told
    assert opened("driver-cancel", 2, lambda: win_print.setup(printer, chosen, 0)) is None
    print("Both windows begin with what was chosen, and tell it back.")
