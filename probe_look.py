import base64, io
from pathlib import Path
import numpy as np
from PIL import Image
import foldpdf.compare_ops as c
from tests.test_compare import page
d = Path("."); old, new = page(d / "po.pdf"), page(d / "pn.pdf", size=(596.2, 843))
L = c._extract_doc_pages(old)[0]["lines"][15]
print("LINE", L["text"], round(L["ny"] * 842, 2), round(L["nh"] * 842, 2), round(L["nx"] * 595, 2), round(L["nw"] * 595, 2))
o = c._unexplained
def f(a, b, p):
    m = o(a, b, p)
    print("PLACES", p, "MARKS", int(m[0].sum()), c._regions(m[0]))
    for look, name in ((a, "a"), (b, "b")):
        for kind in ("whole", "colors"):
            im = Image.fromarray(getattr(look, kind)[360:480, 90:330].astype(np.uint8)); s = io.BytesIO(); im.save(s, "PNG", optimize=True)
            print("PNG", name, kind, base64.b64encode(s.getvalue()).decode())
    return m
c._unexplained = f
print([(x["new_text"], x["new_boxes"]) for x in c.compare_pdfs(old, new)["pages"][0]["changes"]])
