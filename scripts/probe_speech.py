import json, os, sys, tempfile, threading, time, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from foldpdf import main as desktop
from foldpdf.server import FoldPDFServer
pdfmetrics.registerFont(UnicodeCIDFont("MSung-Light"))
path = Path(tempfile.mkdtemp()) / "a.pdf"; c = Canvas(str(path))
for page in (["這是朗讀測試的第一句話。", "今天天氣很好，我們一起去公園散步。", "Hello, this is an English sentence."], ["第二頁也要唸出來。", "FoldPDF 可以離線朗讀 3 份文件。"]):
    c.setFont("MSung-Light", 16)
    for i, t in enumerate(page): c.drawString(60, 700 - 40 * i, t)
    c.showPage()
c.save()
HOOK = """(()=>{window.LOG=[];const T=performance.now(),L=(...a)=>LOG.push([Math.round(performance.now()-T),...a]);const s=speechSynthesis.speak.bind(speechSynthesis);
speechSynthesis.speak=u=>{L('speak',u.voice.name,u.rate,u.text);for(const e of['start','end','error','boundary'])u.addEventListener(e,x=>L(e,x.charIndex,x.charLength,x.error,document.querySelectorAll('.speech-layer i').length,document.getElementById('speech-where').textContent));s(u)}})();0"""
def drive(server, webview):
    try:
        while not server.app_state.last_heartbeat: time.sleep(.2)
        time.sleep(3); w = webview.windows[0]; js = w.evaluate_js; js(HOOK); js("document.getElementById('btn-speech').click();0"); time.sleep(1)
        print("options", js("[...document.getElementById('speech-voice').options].map(o=>o.text).join(' | ')"), "| hint", js("document.getElementById('speech-hint').innerText"), flush=True)
        def wait(n):
            for _ in range(n * 5):
                time.sleep(.2)
                if js("document.getElementById('speech-stop').disabled"): return
        js("document.getElementById('speech-play').click();0"); wait(60)
        js("LOG.push(['--- fast, with a pause']);var r=document.getElementById('speech-rate');r.value=2;r.oninput();r.onchange();document.getElementById('speech-scope').value='all';document.getElementById('speech-play').click();0")
        time.sleep(1.5); js("document.getElementById('speech-play').click();0"); time.sleep(2); js("LOG.push(['go on']);document.getElementById('speech-play').click();0"); wait(60)
        for row in json.loads(js("JSON.stringify(LOG)")): print(json.dumps(row, ensure_ascii=False), flush=True)
        print("hint", js("document.getElementById('speech-hint').innerText"), flush=True)
    except BaseException: traceback.print_exc()
    os._exit(0)
def run():
    import webview
    server = FoldPDFServer(); server.app_state.open_in_new_tab(path); url = server.start()
    threading.Thread(target=drive, args=(server, webview), daemon=True).start(); threading.Timer(240, lambda: os._exit(3)).start()
    desktop._launch_desktop_window(url, server.app_state)
run()
