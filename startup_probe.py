import ctypes, json, os, re, subprocess, sys, time, urllib.request, winreg
from pathlib import Path
import websocket
from PIL import ImageGrab, ImageChops, ImageStat
exe, tag = sys.argv[1], sys.argv[2]
cover = "cover" in sys.argv
u = ctypes.windll.user32
u.FindWindowW.restype = ctypes.c_void_p
for f in (u.IsWindowVisible, u.SetForegroundWindow): f.argtypes = [ctypes.c_void_p]
u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
for root in ("Software\\Policies\\Microsoft\\Edge\\WebView2\\AdditionalBrowserArguments",):
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            k = winreg.CreateKey(hive, root)
            for name in ("*", Path(exe).name): winreg.SetValueEx(k, name, 0, winreg.REG_SZ, "--remote-debugging-port=9333 --remote-allow-origins=*")
        except OSError as e: print("reg", e)
top = None
if cover:
    import tkinter
    top = tkinter.Tk(); top.attributes("-topmost", True); top.geometry("%dx%d+0+0" % (top.winfo_screenwidth(), top.winfo_screenheight())); top.update()
t0 = time.time(); wall = lambda: round(time.time() - t0, 2)
p = subprocess.Popen([exe], env=dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9333 --remote-allow-origins=*"))
seen, ws, n, frames, last = {}, None, 0, [], None
JS = """JSON.stringify((()=>{const s=document.getElementById('splash-overlay');return {origin:performance.timeOrigin,ready:document.readyState,
 splash:s?(s.classList.contains('hidden')?'gone':s.classList.contains('fade-out')?'fading':'shown'):'none',vis:document.visibilityState,focus:document.hasFocus(),
 paint:performance.getEntriesByType('paint').map(e=>[e.name,Math.round(e.startTime)]),
 calls:performance.getEntriesByType('resource').filter(e=>e.duration>60).map(e=>[e.name.replace(/^.*?:\\d+/,'').split('?')[0],Math.round(e.startTime),Math.round(e.duration)]).slice(0,14)}})())"""
limit = 25
while time.time() - t0 < limit:
    if top:
        if time.time() - t0 > 10: top.destroy(); top = None; seen["uncovered"] = wall()
        else: top.update()
    h = u.FindWindowW(None, "FoldPDF")
    if h and u.IsWindowVisible(h):
        seen.setdefault("window", wall())
        r = (ctypes.c_long * 4)(); u.GetWindowRect(h, r)
        try: frames.append((wall(), ImageGrab.grab((r[0] + 12, r[1] + 40, r[2] - 12, r[3] - 12)).convert("RGB").resize((160, 100))))
        except Exception as e: seen.setdefault("grab", str(e)[:100])
    if not ws:
        try:
            page = next(x for x in json.load(urllib.request.urlopen("http://127.0.0.1:9333/json", timeout=.3)) if x["type"] == "page" and "127.0.0.1" in x["url"])
            ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=5); seen["page"] = wall()
        except Exception as e: seen["nows"] = repr(e)[:80]
    else:
        n += 1
        try:
            ws.send(json.dumps(dict(id=n, method="Runtime.evaluate", params=dict(expression=JS)))); r = {}
            while r.get("id") != n: r = json.loads(ws.recv())
            last = json.loads(r["result"]["result"]["value"]); seen.setdefault("splash_" + last["splash"], wall())
        except Exception as e: seen["ws"] = repr(e)[:200]; ws = None
    time.sleep(.05)
if last: seen["page_began"] = round(last["origin"] / 1000 - t0, 2)
# When the picture became what it is in the end, and the steps before that
steps, prev = [], None
for at, im in frames:
    d = 99 if prev is None else sum(ImageStat.Stat(ImageChops.difference(im, prev)).mean)
    if d > 3: steps.append((at, round(d), tuple(round(v) for v in ImageStat.Stat(im).mean)))
    prev = im
seen["steps"] = steps[:12]
seen["log"] = [l[24:120] for l in open(Path(os.environ["LOCALAPPDATA"]) / "FoldPDF/logs/foldpdf.log", encoding="utf-8").read().splitlines()[-40:] if "程式啟動" in l or "WARN" in l or "ERR" in l or "Trace" in l][-6:]
print("PROBE", tag, json.dumps(seen), flush=True); print("PROBE", tag, json.dumps(last)[:260], flush=True)
if len(frames) > 3:
    for want in (steps[0][0] + .3, steps[0][0] + 3.2):
        at, im = min(frames, key=lambda f: abs(f[0] - want)); g = im.convert("L").crop((40, 25, 120, 75)).resize((80, 25)); lo, hi = g.getextrema()
        print("PROBE view", at, lo, hi)
        for y in range(25): print("PROBE |" + "".join("#" if (hi - g.getpixel((x, y))) > (hi - lo) * .35 else "." if (hi - g.getpixel((x, y))) > (hi - lo) * .12 else " " for x in range(80)))
if tag == "second":
    try:
        info = next(json.loads(f.read_text("utf-8")) for f in Path(os.environ["LOCALAPPDATA"]).glob("FoldPDF/**/instance.json"))
        for path in ("/api/info", "/api/fonts"):
            t = time.time(); urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{info['port']}{path}", headers={"X-FoldPDF-Token": info["token"]})).read(); print("PROBE warm", path, round(time.time() - t, 2))
    except Exception as e: print("PROBE info", repr(e)[:200])
subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True); time.sleep(3)
