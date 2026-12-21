"""Generate the same Inno Setup input as the Windows build on every platform."""
from pathlib import Path

from scripts import build_windows


def test_pdf_document_icon_registration(tmp_path, monkeypatch):
    root = tmp_path / "FoldPDF 測試"
    (root / "build").mkdir(parents=True)
    dist = root / "dist"
    dist.mkdir()
    app_icon = root / "brand" / "AppIcon.ico"
    monkeypatch.setattr(build_windows, "ROOT", root)
    monkeypatch.setattr(build_windows, "_find_iscc", lambda: root / "ISCC.exe")

    def compile_script(args, cwd, check):
        assert check and cwd == root
        script = Path(args[1]).read_text(encoding="utf-8-sig")
        assert f"SetupIconFile={app_icon}" in script
        assert "ChangesAssociations=yes" in script
        registry = script.split("[Registry]", 1)[1].split("[Run]", 1)[0]
        entries = [line for line in registry.splitlines() if line.startswith("Root:")]
        assert not any("UserChoice" in line or 'Subkey: "Software\\Classes\\.pdf"' in line
                       for line in entries)

        def entry(key, name=""):
            prefix = f'Root: HKA; Subkey: "Software\\{key}"; ValueType: string; ValueName: "{name}";'
            matches = [line for line in entries if line.startswith(prefix)]
            assert len(matches) == 1
            assert "Tasks:" not in matches[0]
            return matches[0]

        prog = r"Classes\FoldPDF.Document"
        assert "uninsdeletekey" in entry(prog)
        icon = r'ValueData: """{app}\PDF-FileIcon.ico"",0"'
        assert icon in entry(prog + r"\DefaultIcon")
        assert r'ValueData: """{app}\FoldPDF.exe"" --open ""%1"""' in entry(prog + r"\shell\open\command")
        assert "uninsdeletevalue" in entry(r"Classes\.pdf\OpenWithProgids", "FoldPDF.Document")
        assert 'ValueData: "FoldPDF.Document"' in entry(r"FoldPDF\Capabilities\FileAssociations", ".pdf")
        assert "uninsdeletevalue" in entry("RegisteredApplications", "FoldPDF")
        legacy = entry(r"Classes\Applications\FoldPDF.exe\DefaultIcon")
        assert icon in legacy and "Check: MatchesExistingFoldPDF" in legacy
        hkcu_legacy = [
            line for line in entries
            if line.startswith(r'Root: HKCU; Subkey: "Software\Classes\Applications\FoldPDF.exe\DefaultIcon";')
        ]
        assert len(hkcu_legacy) == 1
        assert icon in hkcu_legacy[0] and "Check: MatchesCurrentUserFoldPDF" in hkcu_legacy[0]
        auto_file = entry(r"Classes\pdf_auto_file\DefaultIcon")
        assert icon in auto_file and "Check: MatchesExistingPdfAutoFile" in auto_file
        hkcu_auto_file = [
            line for line in entries
            if line.startswith(r'Root: HKCU; Subkey: "Software\Classes\pdf_auto_file\DefaultIcon";')
        ]
        assert len(hkcu_auto_file) == 1
        assert icon in hkcu_auto_file[0] and "Check: MatchesCurrentUserPdfAutoFile" in hkcu_auto_file[0]
        assert "IsAdminInstallMode and MatchesExistingFoldPDFKeyIn(HKEY_CURRENT_USER, 'Software\\Classes\\Applications\\FoldPDF.exe')" in script
        assert "IsAdminInstallMode and MatchesExistingFoldPDFKeyIn(HKEY_CURRENT_USER, 'Software\\Classes\\pdf_auto_file')" in script
        assert not any(r"Applications\FoldPDF.exe\shell" in line or r"pdf_auto_file\shell" in line for line in entries)
        tasks_block = script.split("[Tasks]", 1)[1].split("[Files]", 1)[0]
        assert 'Name: "defaultpdf"' in tasks_block and "Flags: unchecked" in tasks_block
        run_block = script.split("[Run]", 1)[1].split("[Code]", 1)[0]
        assert 'ms-settings:defaultapps?registeredAppUser=FoldPDF' in run_block
        assert 'ms-settings:defaultapps?registeredAppMachine=FoldPDF' in run_block
        assert "shellexec nowait skipifsilent; Tasks: defaultpdf" in run_block
        (dist / "FoldPDF-Setup.exe").touch()

    monkeypatch.setattr(build_windows.subprocess, "run", compile_script)
    build_windows._build_inno_installer(dist, dist / "FoldPDF", app_icon)
