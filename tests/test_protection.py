"""Documents that forbid changes, and signed ones"""
import re

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from foldpdf.batch_ops import process_batch_pipeline_file
from foldpdf.pdf_engine import PDFEngineError, unprotect_pdf
from foldpdf.protection import DocumentLockedError, read_protection
from foldpdf.server import FoldPDFServer
from tests.test_speech import App, browser_test
from tests.test_windows import post
from tests.until import at_rest, until

NOTHING = dict(modify_annotation=False, modify_assembly=False, modify_form=False, modify_other=False)
WORD = {"type": "text_edit", "page_index": 0, "nx": 0.1, "ny": 0.3, "nw": 0.4, "nh": 0.03, "text": "CHANGED", "font_size": 14, "color": "#000000"}
LINE = {"type": "rect", "page_index": 0, "nx": 0.1, "ny": 0.5, "nw": 0.3, "nh": 0.08, "color": "#00695F"}


def plain(path, pages=3):
    """Links, bookmarks and form fields, which all have to survive"""
    c = canvas.Canvas(str(path), pagesize=(595, 842))
    for i in range(pages):
        c.bookmarkPage(f"p{i}")
        c.addOutlineEntry(f"Page {i}", f"p{i}", 0)
        c.setFont("Helvetica", 14)
        c.drawString(72, 700, f"Synthetic page {i}")
        c.linkRect("", f"p{(i + 1) % pages}", (70, 690, 200, 720))
        c.acroForm.textfield(name=f"field{i}", x=72, y=500, width=200, height=20, value=f"value {i}")
        c.showPage()
    c.save()
    return path


def locked(path, user="", owner="author", R=6, **allow):
    raw = plain(path.with_name("raw_" + path.name))
    with pikepdf.open(raw) as pdf:
        limits = pikepdf.Permissions(**{**NOTHING, **allow})
        pdf.save(path, encryption=pikepdf.Encryption(user=user, owner=owner, R=R, allow=limits, aes=R >= 4, metadata=R >= 4))
    return path


def signed(path):
    """The parts a signature leaves in the file. Whether it is valid is not what FoldPDF looks at."""
    raw = plain(path.with_name("raw_" + path.name))
    with pikepdf.open(raw) as pdf:
        value = pdf.make_indirect(Dictionary(Type=Name.Sig, Filter=Name("/Adobe.PPKLite"), ByteRange=Array([0, 10, 20, 30]), Contents=b"x" * 40))
        field = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Sig, T="Signed", V=value, Rect=Array([0, 0, 0, 0])))
        pdf.pages[0].Annots.append(field)
        pdf.Root.AcroForm.Fields.append(field)
        pdf.save(path)
    return path


@pytest.fixture
def server():
    server = FoldPDFServer()
    server.start()
    yield server
    server.stop()


def open_it(server, path, password=""):
    return post(server, "doc/open", path=str(path), password=password, new_tab=True)["document"]


def refused(server, route, **body):
    """What the interface goes by"""
    answer = post(server, route, **body)
    assert answer.get("code") == "LOCKED", answer
    return answer["error"]


def inside(path, password=""):
    """Everything that refers to something else in the document"""
    with pikepdf.open(path, password=password) as pdf:
        pages = {page.obj.objgen: i for i, page in enumerate(pdf.pages)}
        widgets = {a.objgen for page in pdf.pages for a in page.get("/Annots", [])}
        with pdf.open_outline() as outline:
            marks = [(item.title, pages[item.destination[0].objgen]) for item in outline.root]
        fields = [(str(f.T), str(f.V), f.objgen in widgets) for f in pdf.Root.AcroForm.Fields if f.FT == Name.Tx]
        links = [pages[a.Dest[0].objgen] for page in pdf.pages for a in page.Annots if a.Subtype == Name.Link]
        return marks, fields, links


def test_what_a_document_allows(tmp_path):
    assert read_protection(plain(tmp_path / "p.pdf")) == {
        "encrypted": False, "owner": True, "signatures": 0, "allow": dict(modify=True, annotate=True, form=True, assemble=True)}
    found = read_protection(locked(tmp_path / "form.pdf", modify_form=True))
    assert found["encrypted"] and not found["owner"]
    assert found["allow"] == dict(modify=False, annotate=False, form=True, assemble=False)
    found = read_protection(locked(tmp_path / "comments.pdf", modify_annotation=True))
    assert found["allow"] == dict(modify=False, annotate=True, form=True, assemble=False)
    assert read_protection(tmp_path / "form.pdf", "author")["owner"]
    assert read_protection(signed(tmp_path / "s.pdf"))["signatures"] == 1


def test_no_way_around_the_limits(server, tmp_path):
    doc = open_it(server, locked(tmp_path / "locked.pdf"))
    assert doc["limits"] == dict(modify=False, annotate=False, form=False, assemble=False)
    uids = [page["uid"] for page in doc["pages"]]
    for route, body in {
        "tools/annotate": {"annotations": [WORD]}, "doc/save": {"annotations": [LINE]}, "doc/rotate": {"uids": uids[:1]},
        "doc/delete": {"uids": uids[:1]}, "doc/reorder": {"ordered_uids": uids[::-1]}, "doc/insert_blank": {},
        "doc/bookmarks": {"action": "add", "title": "x", "page_number": 1}, "doc/metadata": {"title": "x"},
        "doc/insert": {"path": str(plain(tmp_path / "more.pdf"))}, "tools/fill_forms": {"values": {"field0": "x"}},
        "tools/split_extract": {"ranges": "1", "preview_only": True},
        **{"tools/" + name: {} for name in ("ocr", "crop_resize", "watermark", "header_footer", "compress", "mono", "scan_fix",
                                            "protect", "unprotect", "redact")},
    }.items():
        assert "禁止修改" in refused(server, route, **body), route
    state = server.app_state.session.get_state()
    assert not state["dirty"] and [page["uid"] for page in state["pages"]] == uids
    # Reading, searching and taking pages out into a file of their own stay possible.
    assert post(server, "tools/redact_search", query="Synthetic")["count"] == 3
    post(server, "tools/split_extract", ranges="1", target_path=str(tmp_path / "one.pdf"))


def test_what_is_allowed_can_be_done(server, tmp_path):
    open_it(server, locked(tmp_path / "form.pdf", modify_form=True))
    assert "禁止修改" in refused(server, "tools/annotate", annotations=[LINE])
    post(server, "tools/fill_forms", values={"field1": "filled in"}, preview_only=True)
    out = tmp_path / "out.pdf"
    post(server, "doc/save", target_path=str(out))
    # The author's limits and password still hold for what was filled in.
    found = read_protection(out)
    assert found["encrypted"] and not found["owner"] and found["allow"]["form"] and not found["allow"]["modify"]
    assert read_protection(out, "author")["owner"]
    assert ("field1", "filled in", True) in inside(out)[1]


@pytest.mark.parametrize("R", [3, 4, 6])
@pytest.mark.parametrize("user", ["", "reader"])
def test_the_password_of_the_author_allows_changes_and_the_limits_stay(server, tmp_path, user, R):
    source = locked(tmp_path / "locked.pdf", user=user, R=R)
    before = inside(source, user)
    open_it(server, source, user)
    for wrong in ("", "wrong", user):
        assert "不正確" in post(server, "doc/unlock", password=wrong)["error"]
    assert not server.app_state.session.allows("modify")
    assert post(server, "doc/unlock", password="author")["document"]["limits"]["modify"]
    out = tmp_path / "out.pdf"
    res = post(server, "doc/save", target_path=str(out), annotations=[WORD])
    assert not res["document"]["dirty"]
    assert inside(out, user) == before
    for password, owner in ((user, False), ("author", True)):
        found = read_protection(out, password)
        assert found["encrypted"] and found["owner"] is owner and not found["allow"]["modify"]
    if user:
        with pytest.raises(pikepdf.PasswordError):
            pikepdf.open(out)
    unprotect_pdf(out, tmp_path / "open.pdf", password="author")
    assert "CHANGED" in PdfReader(tmp_path / "open.pdf").pages[0].extract_text()
    # Work goes on, and a second save keeps the protection as well.
    post(server, "doc/rotate", uids=[server.app_state.session.pages[1]["uid"]])
    post(server, "doc/save", target_path=str(out))
    assert not read_protection(out, user)["owner"]


def test_an_unchanged_document_is_saved_as_it_is(server, tmp_path):
    for source in (signed(tmp_path / "signed.pdf"), locked(tmp_path / "locked.pdf")):
        doc = open_it(server, source)
        assert not doc["changed"]
        post(server, "doc/save", target_path=str(tmp_path / "copy.pdf"))
        assert (tmp_path / "copy.pdf").read_bytes() == source.read_bytes()
        assert not server.app_state.session.is_changed()


def test_a_signed_document_can_be_changed_after_the_warning(server, tmp_path):
    source = signed(tmp_path / "signed.pdf")
    doc = open_it(server, source)
    assert doc["signatures"] == 1 and doc["limits"]["modify"]
    out = tmp_path / "out.pdf"
    res = post(server, "doc/save", target_path=str(out), annotations=[LINE])
    assert res["document"]["signatures"] == 0  # Told once. What has been saved is no longer what was signed.
    assert read_protection(out)["signatures"] == 1  # Its remains let others see that something has changed.
    # Taken back to what was opened, it is the signed document again.
    post(server, "doc/undo")
    post(server, "doc/save", target_path=str(out))
    assert out.read_bytes() == source.read_bytes()


def test_the_reminder_comes_back_with_the_signed_document(server, tmp_path):
    source = signed(tmp_path / "signed.pdf")
    open_it(server, source)
    turn = lambda: post(server, "doc/rotate", uids=[server.app_state.session.pages[0]["uid"]])["document"]
    turn()
    assert post(server, "doc/save", target_path=str(tmp_path / "A.pdf"))["document"]["signatures"] == 0
    assert post(server, "doc/undo")["document"]["signatures"] == 1
    copy = tmp_path / "B.pdf"
    assert post(server, "doc/save", target_path=str(copy))["document"]["signatures"] == 1
    assert copy.read_bytes() == source.read_bytes()
    assert turn()["signatures"] == 1  # So the next save asks before it writes over the signed copy.


def test_a_save_that_fails_leaves_nothing_behind(server, tmp_path, monkeypatch):
    open_it(server, locked(tmp_path / "both.pdf", user="reader"), "reader")
    post(server, "doc/unlock", password="author")
    out, folder = tmp_path / "out.pdf", server.app_state.export_dir
    out.write_bytes(b"what was there before")
    before = set(folder.iterdir())
    for target in (out, tmp_path / "raw_both.pdf" / "nowhere.pdf"):  # The second one is no folder.
        with monkeypatch.context() as patched:
            if target is out:
                patched.setattr("foldpdf.server._FoldPDFRequestHandler._copy_output", staticmethod(lambda *a: (_ for _ in ()).throw(PermissionError("denied"))))
            assert "error" in post(server, "doc/save", target_path=str(target), annotations=[LINE])
        assert set(folder.iterdir()) == before
    assert out.read_bytes() == b"what was there before"
    post(server, "doc/save", target_path=str(out), annotations=[LINE])
    assert not read_protection(out, "reader")["owner"]
    for left in set(folder.iterdir()) - before:
        with pytest.raises(pikepdf.PasswordError):
            pikepdf.open(left)


def test_dates_follow_undo(server, tmp_path):
    open_it(server, plain(tmp_path / "a.pdf"))

    def dated():
        post(server, "doc/save", target_path=str(tmp_path / "out.pdf"))
        with pikepdf.open(tmp_path / "out.pdf") as pdf:
            return "/ModDate" in pdf.docinfo

    turn = lambda: post(server, "doc/rotate", uids=[server.app_state.session.pages[0]["uid"]])
    post(server, "doc/metadata", strip_all=True)
    post(server, "doc/undo")
    turn()
    assert dated()
    post(server, "doc/metadata", strip_all=True)
    turn()
    assert not dated()
    post(server, "doc/metadata", title="New")
    assert dated()
    post(server, "doc/undo")
    assert not dated()
    post(server, "doc/redo")
    assert dated()


def test_the_date_of_the_last_change(server, tmp_path):
    source = plain(tmp_path / "a.pdf")
    with pikepdf.open(source, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/ModDate"] = "D:20200101000000Z"
        with pdf.open_metadata() as meta:
            meta["xmp:ModifyDate"] = "2020-01-01T00:00:00Z"
        pdf.save()
    open_it(server, source)

    def dates(path=None):
        if not path:
            path = tmp_path / "out.pdf"
            post(server, "doc/save", target_path=str(path))
        with pikepdf.open(path) as pdf:
            with pdf.open_metadata() as meta:
                return str(pdf.docinfo.get("/ModDate", "")), str(meta.get("xmp:ModifyDate", ""))

    assert dates() == dates(source)  # Nothing has been changed.
    post(server, "doc/rotate", uids=[server.app_state.session.pages[0]["uid"]])
    post(server, "doc/rotate", uids=[server.app_state.session.pages[0]["uid"]], delta=-90)
    pdf_date, described = dates()
    assert re.fullmatch(r"D:20(?!20)\d{12}[+-]\d\d'\d\d'", pdf_date)
    assert described and not described.startswith("2020")
    # Whoever has removed all details gets none back.
    post(server, "doc/metadata", strip_all=True)
    assert dates() == ("", "")


def test_files_outside_a_tab(tmp_path):
    source, out = locked(tmp_path / "locked.pdf"), tmp_path / "out"
    out.mkdir()
    run = lambda *steps: process_batch_pipeline_file(source, out, steps=list(steps), suffix="_x", display_stem="x", scratch_dir=tmp_path)
    mark = ("watermark", {"text": "X"})
    with pytest.raises(DocumentLockedError):
        run(mark)
    with pytest.raises(PDFEngineError, match="權限密碼"):
        run(("unlock", {"password": ""}), mark)
    assert not list(out.iterdir())
    run(("unlock", {"password": "author"}), mark)
    with pytest.raises(PDFEngineError, match="權限密碼"):
        unprotect_pdf(source, tmp_path / "u.pdf", password="")
    # Without limits the password for reading is enough, as before.
    free = tmp_path / "free.pdf"
    with pikepdf.open(plain(tmp_path / "p.pdf")) as pdf:
        pdf.save(free, encryption=pikepdf.Encryption(user="open", owner="author"))
    unprotect_pdf(free, tmp_path / "u.pdf", password="open")


def test_a_damaged_file_without_pages_is_not_opened(server, tmp_path):
    source = tmp_path / "empty.pdf"
    with pikepdf.open(plain(tmp_path / "p.pdf")) as pdf:
        pdf.Root.Pages = pdf.make_indirect(Dictionary(Type=Name.Pages, Kids=Array(), Count=0))
        pdf.save(source)
    answer = post(server, "doc/open", path=str(source), new_tab=True)
    assert "損壞" in answer["error"]
    assert not server.app_state.get_tabs_state()


@browser_test
def test_the_password_is_asked_for_when_something_is_to_be_changed(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    files = [plain(tmp_path / "plain.pdf"), locked(tmp_path / "form.pdf", modify_form=True), locked(tmp_path / "locked.pdf")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        notice, modal, box = loc("#doc-notice"), loc("#password-modal"), loc("#modal-password-input")

        def tab(name):
            loc(".doc-tab", has_text=f"{name}.pdf").click()
            expect(loc(".doc-tab.active")).to_contain_text(f"{name}.pdf")
            expect(loc("#reader-scroll .reader-page-item img").first).to_have_attribute("data-loaded", "1")

        tool = lambda name: loc(f'#edit-rail [data-canvas-tool="{name}"]')
        expect(notice).to_contain_text("這份文件禁止修改。")
        for name in ("text_edit", "highlight", "textbox"):
            tool(name).click()
            expect(modal).to_be_visible()
            expect(loc("#password-file")).to_contain_text("locked.pdf")
            ui.click("#btn-pw-cancel")
            expect(tool(name)).not_to_have_class(re.compile("active"))
        # Something the server refuses asks as well.
        ui.click("#btn-rotate-right")
        expect(modal).to_be_visible()
        ui.click("#btn-pw-cancel")
        assert not app.server.app_state.session.dirty
        expect(loc(".toast.error")).to_have_count(0)  # The question says it.

        tab("form")
        expect(notice).to_contain_text("可以填寫表單。")
        ui.evaluate("document.querySelector('#tool-rail-list [data-open-drawer=\"forms\"]').click()")
        loc("#forms-fields-list input").first.fill("typed")
        ui.click("#btn-apply-forms")
        expect(loc("#preview-banner")).to_contain_text("已套用")
        expect(modal).to_be_hidden()
        tab("plain")
        expect(notice).to_be_hidden()
        tool("text_edit").click()
        expect(tool("text_edit")).to_have_class(re.compile("active"))
        tool("text_edit").click()

        tab("locked")
        tool("highlight").click()
        box.fill("wrong")
        box.press("Enter")
        expect(loc(".toast.error")).to_contain_text("權限密碼不正確")
        expect(modal).to_be_visible()
        box.fill("author")
        box.press("Enter")
        expect(modal).to_be_hidden()
        expect(tool("highlight")).to_have_class(re.compile("active"))  # It goes on with what was asked for.
        expect(notice).to_be_hidden()
        ui.click("#btn-rotate-right")
        expect(loc("#status-save")).to_have_text("尚未儲存")


@browser_test
def test_what_was_asked_for_is_done_after_the_password(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, App(pw, locked(tmp_path / "locked.pdf")) as app:
        ui, loc = app.page, app.page.locator
        modal, box = loc("#password-modal"), loc("#modal-password-input")
        turned = lambda: [page["rotation"] for page in app.server.app_state.session.pages]
        ui.click("#btn-rotate-right")
        expect(modal).to_be_visible()
        ui.keyboard.press("Escape")
        expect(modal).to_be_hidden()
        ui.click("#btn-rotate-right")  # Given up before, so this is the first one.
        box.fill("wrong")
        box.press("Enter")
        expect(loc(".toast.error")).to_contain_text("不正確")
        expect(modal).to_be_visible()
        assert turned() == [0, 0, 0]
        box.fill("author")
        box.press("Enter")
        assert until(turned, lambda now: now[0]) == [90, 0, 0]
        expect(modal).to_be_hidden()
        ui.click("#btn-rotate-right")
        assert until(turned, lambda now: now[0] == 180) == [180, 0, 0]


@browser_test
def test_a_signature_is_not_lost_unnoticed(tmp_path):
    from playwright.sync_api import expect, sync_playwright

    source = signed(tmp_path / "signed.pdf")
    with sync_playwright() as pw, App(pw, source) as app:
        ui, loc = app.page, app.page.locator
        expect(loc("#doc-notice")).to_contain_text("電子簽章")
        expect(loc("#btn-doc-unlock")).to_be_hidden()
        with ui.expect_download() as got:
            ui.click("#btn-primary-cta")
        assert open(got.value.path(), "rb").read() == source.read_bytes()
        ui.click("#btn-rotate-right")
        expect(loc("#status-save")).to_have_text("尚未儲存")
        ui.click("#btn-primary-cta")
        warning = loc("[role=dialog]:visible, dialog[open]").filter(has_text="電子簽章會失效")
        expect(warning).to_be_visible()
        warning.get_by_role("button", name="取消").click()
        expect(loc("#status-save")).to_have_text("尚未儲存")
        ui.click("#btn-primary-cta")
        with ui.expect_download() as got:
            warning.get_by_role("button", name="存成新檔").click()
        assert got.value.suggested_filename == "signed_修改.pdf"
        expect(loc("#doc-notice")).to_be_hidden()


@browser_test
def test_each_side_of_a_split_has_its_own_limits(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from tests.test_editor_browser import _fill_right

    files = [plain(tmp_path / "plain.pdf"), locked(tmp_path / "locked.pdf")]
    with sync_playwright() as pw, App(pw, *files) as app:
        ui, loc = app.page, app.page.locator
        tool = loc('#edit-rail [data-canvas-tool="highlight"]')

        def draw(on):
            # A click of Playwright may have scrolled the page before, when something lay over its place at that moment.
            on.evaluate("el => el.scrollIntoView({ block: 'start' })")
            at = at_rest(on)
            ui.mouse.move(at["x"] + 60, at["y"] + 90)
            ui.mouse.down()
            ui.mouse.move(at["x"] + 160, at["y"] + 130, steps=5)
            ui.mouse.up()

        ui.click("#btn-split-view")
        _fill_right(ui)
        right = ui.frame_locator("#split-pane-frame")
        page = right.locator(".reader-page-item").first.locator("img")
        expect(page).to_have_attribute("data-loaded", "1")
        expect(loc("#doc-notice")).to_be_visible()
        expect(right.locator("#doc-notice")).to_be_hidden()
        # The side in use can be changed, whatever holds for the other one.
        right.locator(".reader-text").first.click()
        expect(loc(".split-half-right")).to_have_class(re.compile("is-focused"))
        tool.click()
        expect(tool).to_have_class(re.compile("active"))
        expect(loc("#password-modal")).to_be_hidden()
        draw(page)
        beside = loc("#split-pane-frame").element_handle().content_frame()
        assert until(lambda: beside.evaluate("FoldPDFEditor.pending().total")) == 1
        expect(loc("#password-modal")).to_be_hidden()
        # On the locked side the page asks instead of drawing.
        draw(loc("#reader-scroll .preview-canvas-wrap").first)
        expect(loc("#password-modal")).to_be_visible()
        assert not ui.evaluate("FoldPDFEditor.pending().total")
        ui.click("#btn-pw-cancel")
        tool.click()
        expect(tool).not_to_have_class(re.compile("active"))
        tool.click()
        expect(loc("#password-modal")).to_be_visible()
