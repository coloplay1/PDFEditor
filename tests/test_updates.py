"""Updates use only synthetic payloads. No live network or installers in unit tests."""
import hashlib
import io
import json
import os
from unittest.mock import Mock
import zipfile

import pytest

from foldpdf import updates as u
from foldpdf.server import FoldPDFServer
from scripts.update_runner import portable_update

DATA = b"example bytes"
NEXT_TAG = f"v{int(u.APP_VERSION.split('.')[0]) + 1}.0.0"


def release(name=u.SETUP, tag=NEXT_TAG):
    return {"tag_name": tag, "body": "<b>Release</b>", "assets": [{
        "name": name, "size": len(DATA), "state": "uploaded",
        "digest": "sha256:" + hashlib.sha256(DATA).hexdigest(),
        "browser_download_url": f"https://github.com/{u.REPO}/releases/download/{tag}/{name}"}]}


def test_stable_versions_and_source():
    assert u._release(release(), "currentuser")["available"]
    for version in ("v0.9.2", "v" + u.APP_VERSION):
        assert not u._release(release(tag=version), "portable")["available"]
    for field in ("draft", "prerelease"):
        with pytest.raises(u.UpdateError):
            u._release(dict(release(), **{field: True}), "currentuser")
    for key, bad in [("browser_download_url", "https://example.org/x.exe"),
                     ("size", u.LIMIT + 1), ("digest", None), ("state", "open")]:
        raw = release()
        raw["assets"][0][key] = bad
        with pytest.raises(u.UpdateError):
            u._release(raw, "currentuser")
    with pytest.raises(u.UpdateError):
        u._Redirect().redirect_request(None, None, 302, "", {}, "http://github.com/x")


@pytest.mark.parametrize("mode,filename", [("portable", u.ZIP), ("allusers", u.SETUP),
                                           ("currentuser", u.SETUP)])
def test_manual_update_only(tmp_path, monkeypatch, mode, filename):
    fetch = Mock(side_effect=[io.BytesIO(json.dumps(release(filename)).encode()), io.BytesIO(DATA)])
    monkeypatch.setattr(u, "_get", fetch)
    monkeypatch.setattr(u, "install_mode", lambda: mode)
    updater = u.Updates(tmp_path)
    monkeypatch.setenv("FOLDPDF_DISABLE_UPDATES", "1")
    with pytest.raises(u.UpdateError):
        updater.request("check", None, True)
    fetch.assert_not_called()
    monkeypatch.delenv("FOLDPDF_DISABLE_UPDATES")
    info = updater.request("check", None, True)
    assert info["name"] == filename and "url" not in info
    with pytest.raises(u.UpdateError):
        updater.request("download", "wrong", True)
    assert updater.request("download", info["id"], True)["ready"]
    folder = updater.ready
    assert (folder / filename).read_bytes() == DATA
    updater.close()
    assert not folder.exists()


@pytest.mark.parametrize("bad", [DATA[:-1], DATA + b"1", DATA[::-1]])
def test_reject_bad_download(tmp_path, monkeypatch, bad):
    updater = u.Updates(tmp_path)
    monkeypatch.setattr(u, "_get", lambda url: io.BytesIO(bad))
    with pytest.raises(u.UpdateError):
        updater._download(u._release(release(), "currentuser"))
    assert not updater.ready and not list(updater.root.iterdir())


def test_portable_upgrade_preserves_files_and_rolls_back(tmp_path):
    root = tmp_path / "FoldPDF"
    root.mkdir()
    package = tmp_path / "test.zip"
    original = root / "FoldPDF.exe"
    original.write_bytes(b"old")
    (root / "mine.pdf").write_bytes(b"untouched")
    with zipfile.ZipFile(package, "w") as z:
        z.writestr("FoldPDF/FoldPDF.exe", b"new")
        z.writestr("FoldPDF/_internal/help.txt", b"readme")
    (root / "_internal").write_bytes(b"conflict")
    with pytest.raises(OSError):
        portable_update(package, root)
    assert original.read_bytes() == b"old"
    (root / "_internal").unlink()
    portable_update(package, root)
    assert original.read_bytes() == b"new"
    assert (root / "mine.pdf").read_bytes() == b"untouched"
    with zipfile.ZipFile(package, "a") as z:
        z.writestr("FoldPDF/../unsafe", b"x")
    with pytest.raises(ValueError):
        portable_update(package, root)
    assert not (tmp_path / "unsafe").exists()


@pytest.mark.skipif(os.environ.get("FOLDPDF_BROWSER_TEST") != "1", reason="Requires Chrome + Playwright")
@pytest.mark.parametrize("choice", ["clean", "discard", "save"])
def test_manual_update_and_unsaved_document(monkeypatch, tmp_path, choice):
    from playwright.sync_api import expect, sync_playwright
    server = FoldPDFServer()
    app = server.app_state
    app.destroy_window = Mock()
    target = tmp_path / "saved.pdf"
    save = Mock(return_value=str(target))
    app.native_dialogs["save_file"] = save
    fetch = Mock(side_effect=[io.BytesIO(json.dumps(release()).encode()), io.BytesIO(DATA)])
    monkeypatch.setattr(u, "_get", fetch)
    monkeypatch.setattr(u, "install_mode", lambda: "currentuser")
    launch = Mock()
    monkeypatch.setattr(app.updates, "_launch", launch)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 960, "height": 620})
            page.goto(server.start())
            loc = page.locator
            expect(loc("#splash-overlay")).to_be_hidden()
            page.click("#file-button")
            page.click("#file-new")
            expect(loc(".doc-tab.active")).to_contain_text("未命名")
            page.click("#btn-rotate-right")
            expect(loc("#status-save")).to_have_text("尚未儲存")
            page.click("#btn-help")
            page.click("#help-news")
            expect(loc("#check-update")).to_be_visible()
            fetch.assert_not_called()
            page.click("#update-close")
            page.click("#btn-help")
            page.click("#help-update")
            expect(loc("#update-title")).to_contain_text(NEXT_TAG)
            expect(loc("#update-notes div")).to_have_text("<b>Release</b>")
            page.click("#get-update")
            expect(loc("#get-update")).to_have_text("重新啟動並更新")
            page.click("#get-update")
            expect(loc("#exit-dialog")).to_be_visible()
            expect(loc("#exit-discard")).to_have_text("不儲存並更新")
            expect(loc("#exit-cancel")).to_be_focused()
            expect(loc("#exit-hint")).to_contain_text("移除其復原草稿")
            buttons = loc("#exit-dialog button")
            assert len({round(btn.bounding_box()["y"]) for btn in buttons.all()}) == 1
            if os.environ.get("FOLDPDF_UI_SHOTS"):
                loc("#exit-dialog").screenshot(path="test-results/update-choice.png")
            page.click("#exit-cancel")
            launch.assert_not_called()
            assert app.session.dirty and not app.exit_allowed.is_set()
            if choice == "clean":
                page.keyboard.press("Control+w")
                page.click("#btn-close-tab-confirm")
                expect(loc("#doc-tabs-strip .doc-tab")).to_have_count(0)
            page.click("#btn-help")
            page.click("#help-update")  # What was downloaded is still there
            if choice != "clean":
                page.click("#get-update")
                expect(loc("#exit-dialog")).to_be_visible()
            with page.expect_response(lambda res: res.url.endswith("/workspace/exit") and
                                      res.request.post_data_json.get("update") is not None) as reply:
                page.click("#get-update" if choice == "clean" else "#exit-" + choice)
            assert reply.value.ok
            assert reply.value.request.post_data_json["discard"] is (choice == "discard")
            launch.assert_called_once()
            assert target.exists() is (choice == "save")
            assert save.call_count == int(choice == "save")
            assert app.exit_allowed.is_set()
            browser.close()
    finally:
        server.stop()
