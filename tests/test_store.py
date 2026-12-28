"""The Microsoft Store edition: same program, different place for files, updates and Explorer commands."""
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from foldpdf import ipc, packaged, shell_integration, updates
from foldpdf.pdf_engine import SUPPORTED_MERGE_EXTS
from scripts import build_msix
from tests.test_speech import App, browser_test, make

ROOT = Path(__file__).resolve().parent.parent
FAMILY = "JiaRong.FoldPDF_abcdefgh12345"


@pytest.fixture
def store(monkeypatch, tmp_path):
    packaged.family_name.cache_clear()
    monkeypatch.setattr(packaged, "_current", lambda _function: FAMILY)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    for name in ("TEMP", "TMP"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    yield tmp_path
    packaged.family_name.cache_clear()


def test_ordinary_install_is_unchanged(monkeypatch):
    assert not packaged.is_store_app() and packaged.data_dir() is None
    before = tempfile.gettempdir()
    packaged.prepare()
    assert tempfile.gettempdir() == before
    monkeypatch.delenv("FOLDPDF_DISABLE_UPDATES", raising=False)
    assert not updates.disabled()
    assert ipc.SingleInstanceGuard().mutex_name == ipc.DEFAULT_MUTEX_NAME


def test_store_files_stay_in_the_package_folder(store, monkeypatch):
    packaged.prepare()
    home = store / "Packages" / FAMILY / "LocalCache" / "FoldPDF"
    assert Path(tempfile.mkdtemp()).parent == home / "Temp"
    monkeypatch.setattr(ipc.sys, "platform", "win32")
    assert ipc.get_runtime_dir() == home
    assert ipc.SingleInstanceGuard().mutex_name == ipc.STORE_MUTEX_NAME != ipc.DEFAULT_MUTEX_NAME


def test_store_edition_leaves_updates_to_the_store(store, tmp_path):
    with pytest.raises(updates.UpdateError, match="Microsoft Store"):
        updates.Updates(tmp_path).request("check", None, True)


def test_store_edition_does_not_write_explorer_settings(store, monkeypatch):
    monkeypatch.setattr(shell_integration.sys, "platform", "win32")
    assert shell_integration.get_shell_integration_status()["store"] is True
    for action in ("install_sendto", "uninstall_sendto", "install_context_menu", "uninstall_context_menu"):
        assert getattr(shell_integration, action)()["ok"] is False


def test_manifest_and_explorer_commands_agree():
    root = ET.fromstring(build_msix.manifest())
    ns = "{http://schemas.microsoft.com/appx/manifest/foundation/windows10}"
    identity = root.find(ns + "Identity")
    assert re.fullmatch(r"\d+\.\d+\.\d+\.0", identity.get("Version"))
    assert identity.get("Name") == build_msix.IDENTITY["NAME"]
    assert root.find(f"{ns}Applications/{ns}Application").get("Id") == packaged.APP_ID
    classes = {e.get("Id") for e in root.iter() if e.tag.endswith("}Class")}
    verbs = {e.get("Clsid") for e in root.iter() if e.tag.endswith("}Verb")}
    source = build_msix.menu_source()
    assert classes == verbs == set(re.findall(r'uuid\("([^"]+)"\)', source))
    kinds = re.search(r"kinds\[\] = \{(.*)\}", source).group(1)
    assert set(re.findall(r'L"([^"]+)"', kinds)) == set(SUPPORTED_MERGE_EXTS)


def test_manifest_icons_exist(tmp_path):
    build_msix.write_assets(tmp_path)
    named = set(re.findall(r"Assets\\(\w+)\.png", build_msix.manifest()))
    made = {p.name.split(".")[0] for p in tmp_path.iterdir()}
    assert named <= made and len(named) == 7


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_no_package_outside_the_store():
    packaged.family_name.cache_clear()
    assert packaged.family_name() == ""


@pytest.mark.skipif(sys.platform == "win32", reason="Opens a window")
@browser_test
def test_store_edition_screens(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    import foldpdf.server as server_module

    monkeypatch.setattr(server_module, "is_store_app", lambda: True)
    monkeypatch.setattr(server_module, "updates_disabled", lambda: True)
    with sync_playwright() as pw, App(pw, make(tmp_path / "a.pdf", [[(60, 100, 14, "第一頁")]])) as app:
        page = app.page
        page.reload()
        expect(page.locator("#splash-overlay")).to_be_hidden()
        page.evaluate("document.getElementById('update-dialog').showModal()")
        expect(page.locator("#check-update")).to_be_hidden()
        expect(page.locator("#update-status")).to_contain_text("由 Microsoft Store 自動更新")
        page.locator("#update-dialog").screenshot(path=str(tmp_path / "update.png"))
        page.click("#update-close")
        page.click("#btn-open-settings")
        expect(page.locator("#btn-open-default-apps")).to_be_visible()
        expect(page.locator("#btn-install-ctx")).to_be_hidden()
        expect(page.locator("#btn-install-sendto")).to_be_hidden()
