import ctypes, json, os, subprocess, sys, time, urllib.request
from pathlib import Path
import websocket
from PIL import ImageGrab
exe, tag = sys.argv[1], sys.argv[2]
cover = "cover" in sys.argv
out = Path("shots"); out.mkdir(exist_ok=True)
u = ctypes.windll.user32
u.FindWindowW.restype = ctypes.c_void_p; u.IsWindowVisible.argtypes = [ctypes.c_void_p]
env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9333 --remote-allow-origins=*")
if cover:
    import tkinter
    top = tkinter.Tk(); top.attributes("-topmost", True); top.geometry("%dx%d+0+0" % (top.winfo_screenwidth(), top.winfo_screenheight())); top.update()
t0 = time.time(); wall = lambda: round(time.time() - t0, 2)
p = subprocess.Popen([exe], env=env)
seen, ws, n, shot = {}, None, 0, 0
JS = """JSON.stringify((()=>{const s=document.getElementById('splash-overlay');return {origin:performance.timeOrigin,ready:document.readyState,
 splash:s?(s.classList.contains('hidden')?'gone':s.classList.contains('fade-out')?'fading':'shown'):'none',vis:document.visibilityState,focus:document.hasFocus(),
 paint:performance.getEntriesByType('paint').map(e=>[e.name,Math.round(e.startTime)]),
 calls:performance.getEntriesByType('resource').filter(e=>e.name.includes('/api/')&&e.duration>80).map(e=>[e.name.replace(/^.*?\\/api/,'/api').split('?')[0],Math.round(e.startTime),Math.round(e.duration)]).slice(0,12)}})())"""
last = None
while time.time() - t0 < 60:
    if cover: top.update()
    h = u.FindWindowW(None, "FoldPDF")
    if h and u.IsWindowVisible(h) and "window" not in seen: seen["window"] = wall()
    if time.time() - t0 > shot * 0.7 and shot < 45:
        try: ImageGrab.grab().resize((640, 400)).save(out / f"{tag}-{wall():05.1f}.png")
        except Exception as e: seen.setdefault("grab", str(e))
        shot += 1
    if not ws:
        try:
            pages = json.load(urllib.request.urlopen("http://127.0.0.1:9333/json", timeout=.5))
            page = next(x for x in pages if x["type"] == "page" and "127.0.0.1" in x["url"])
            ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=5); seen["page"] = wall()
        except Exception: pass
    else:
        n += 1
        try:
            ws.send(json.dumps(dict(id=n, method="Runtime.evaluate", params=dict(expression=JS))))
            r = {}
            while r.get("id") != n: r = json.loads(ws.recv())
            last = json.loads(r["result"]["result"]["value"])
            seen.setdefault("splash_" + last["splash"], wall())
            if last["splash"] == "gone" and time.time() - t0 > seen["splash_gone"] + 5: break
        except Exception as e: seen["ws"] = repr(e)[:200]; ws = None
    time.sleep(.05)
if last: seen["page_began"] = round(last["origin"] / 1000 - t0, 2)
print("PROBE", tag, json.dumps(seen), flush=True); print("PROBE", tag, json.dumps(last), flush=True)
subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True); time.sleep(3)
