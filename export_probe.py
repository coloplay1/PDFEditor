import ctypes, json, os, subprocess, sys, time, urllib.request, winreg
from pathlib import Path
import websocket
exe = sys.argv[1]; how = sys.argv[2]
u = ctypes.windll.user32; u.FindWindowW.restype = ctypes.c_void_p
FLAGS = "--remote-debugging-port=9333 --remote-allow-origins=*"
for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
    k = winreg.CreateKey(hive, "Software\\Policies\\Microsoft\\Edge\\WebView2\\AdditionalBrowserArguments")
    for name in ("*", "FoldPDF.exe"): winreg.SetValueEx(k, name, 0, winreg.REG_SZ, FLAGS)
os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = FLAGS
from reportlab.pdfgen.canvas import Canvas
for name, y in (("one", 300), ("two", 260)):
    c = Canvas(f"{name}.pdf", pagesize=(400, 500)); c.drawString(50, 400, "same line"); c.drawString(50, y, "moving line"); c.save()
p = subprocess.Popen([exe, str(Path("one.pdf").resolve())]); time.sleep(14)
subprocess.Popen([exe, "--open", str(Path("two.pdf").resolve())]); time.sleep(5)
page = next(x for x in json.load(urllib.request.urlopen("http://127.0.0.1:9333/json")) if x["type"] == "page" and "127.0.0.1" in x["url"])
ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=20); n = 0
def call(method, **params):
    global n; n += 1; ws.send(json.dumps(dict(id=n, method=method, params=params)))
    while True:
        r = json.loads(ws.recv())
        if r.get("id") == n: return r.get("result")
def js(code): return call("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)["result"].get("value")
def click(sel):
    b = js(f"(()=>{{const e=document.querySelector({json.dumps(sel)}); if(!e) return null; const r=e.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2]}})()")
    if not b: print("PROBE missing", sel); return
    for t in ("mousePressed", "mouseReleased"): call("Input.dispatchMouseEvent", type=t, x=b[0], y=b[1], button="left", clickCount=1)
    time.sleep(1.2)
view = lambda t: print("PROBE", how, t, js("[...document.querySelectorAll('.stage-view.active')].map(e=>e.id).join()+' | '+[...document.querySelectorAll('.toast, #saved-notice:not(.hidden)')].map(e=>e.innerText.replace(/\\n/g,' ')).join(' / ')+' | '+document.querySelectorAll('.doc-tab').length"), flush=True)
js("""(()=>{window.__log=[];const o=Element.prototype.setAttribute;const s=document.getElementById('stage-compare');
 new MutationObserver(()=>window.__log.push([Math.round(performance.now()),s.className,new Error().stack.split('\\n').length])).observe(s,{attributes:true});
 for(const t of ['pointerdown','click','focus','keydown','blur']) window.addEventListener(t,e=>window.__log.push([Math.round(performance.now()),t,e.target&&(e.target.id||e.target.className||e.target.nodeName||'window'),e.key||'']),true)})()""")
view("start")
click("#btn-split-view"); click("#split-right-tabs button"); view("split")
js("document.querySelector('#tool-rail-list [data-open-drawer=\"compare\"]').click()"); time.sleep(1)
click("#btn-run-compare"); time.sleep(3); view("compared"); js("window.__log.push('---export')")
click("#btn-cmp-stage-export"); time.sleep(3)
def dialog():
    found = []
    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(h, _):
        cls = ctypes.create_unicode_buffer(100); u.GetClassNameW(ctypes.c_void_p(h), cls, 100); t = ctypes.create_unicode_buffer(200); u.GetWindowTextW(ctypes.c_void_p(h), t, 200)
        if u.IsWindowVisible(ctypes.c_void_p(h)) and cls.value == "#32770": found.append((h, t.value))
        return True
    u.EnumWindows(each, 0); return found
d = dialog(); print("PROBE dialog", d, flush=True)
if d:
    u.SetForegroundWindow(ctypes.c_void_p(d[0][0])); time.sleep(.5)
    keys = [0x0D] if how != "cancel" else [0x1B]
    for vk in keys: u.keybd_event(vk, 0, 0, 0); u.keybd_event(vk, 0, 2, 0); time.sleep(.6)
    time.sleep(3); print("PROBE dialog after", dialog(), flush=True)
view("exported"); time.sleep(9); view("later"); print("PROBE log", json.dumps(js("window.__log.slice(-40)"))[:1800], flush=True)
print("PROBE files", [str(f) for d in (Path.home() / "Documents", Path.home() / "Desktop", Path.home() / "Downloads", Path.cwd(), Path.home()) for f in d.glob("*比對*")])
subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True); time.sleep(3)
