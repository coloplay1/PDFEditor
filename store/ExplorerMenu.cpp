// File Explorer commands of the Microsoft Store edition.
// A package cannot add "shell" keys to the registry for Explorer, so the three commands of the
// ordinary installer are offered through IExplorerCommand. They only start FoldPDF.exe.
#include <windows.h>
#include <shlobj.h>
#include <shlwapi.h>
#include <shobjidl_core.h>
#include <wrl/client.h>
#include <wrl/implements.h>
#include <wrl/module.h>
#include <string>
#include <vector>

#pragma comment(lib, "shlwapi.lib")
#pragma comment(lib, "runtimeobject.lib")

using namespace Microsoft::WRL;

static HMODULE g_module;

static std::wstring ExePath() {
    wchar_t path[2048];
    DWORD n = GetModuleFileNameW(g_module, path, ARRAYSIZE(path));
    if (!n || n == ARRAYSIZE(path)) return L"";
    PathRemoveFileSpecW(path);
    return std::wstring(path) + L"\\FoldPDF.exe";
}

static std::vector<std::wstring> Paths(IShellItemArray* items, DWORD limit = MAXDWORD) {
    std::vector<std::wstring> out;
    DWORD count = 0;
    if (!items || FAILED(items->GetCount(&count))) return out;
    for (DWORD i = 0; i < count && i < limit; ++i) {
        ComPtr<IShellItem> item;
        PWSTR path = nullptr;
        if (SUCCEEDED(items->GetItemAt(i, &item)) && SUCCEEDED(item->GetDisplayName(SIGDN_FILESYSPATH, &path))) {
            out.emplace_back(path);
            CoTaskMemFree(path);
        }
    }
    return out;
}

// Same list as SUPPORTED_MERGE_EXTS in foldpdf/pdf_engine.py (compared by tests/test_store.py).
static bool Mergeable(const std::wstring& path) {
    static const wchar_t* const kinds[] = { /*EXTS*/ };
    const wchar_t* ext = PathFindExtensionW(path.c_str());
    for (auto kind : kinds)
        if (_wcsicmp(ext, kind) == 0) return true;
    return false;
}

static HRESULT Start(const std::wstring& arguments) {
    std::wstring exe = ExePath();
    if (exe.empty()) return E_FAIL;
    std::wstring line = L"\"" + exe + L"\" " + arguments;
    STARTUPINFOW si = { sizeof(si) };
    PROCESS_INFORMATION pi = {};
    if (!CreateProcessW(exe.c_str(), &line[0], nullptr, nullptr, FALSE, 0, nullptr, nullptr, &si, &pi))
        return HRESULT_FROM_WIN32(GetLastError());
    AllowSetForegroundWindow(pi.dwProcessId);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return S_OK;
}

static std::wstring Quoted(std::wstring path) {
    if (!path.empty() && path.back() == L'\\') path += L'\\';  // "C:\" would escape the closing quote
    return L"\"" + path + L"\"";
}

class Command : public RuntimeClass<RuntimeClassFlags<ClassicCom>, IExplorerCommand> {
public:
    IFACEMETHODIMP GetTitle(IShellItemArray*, LPWSTR* name) override { return SHStrDupW(Title(), name); }
    IFACEMETHODIMP GetIcon(IShellItemArray*, LPWSTR* icon) override {
        return SHStrDupW((ExePath() + L",0").c_str(), icon);
    }
    IFACEMETHODIMP GetToolTip(IShellItemArray*, LPWSTR* tip) override { *tip = nullptr; return E_NOTIMPL; }
    IFACEMETHODIMP GetCanonicalName(GUID* name) override { *name = GUID_NULL; return S_OK; }
    IFACEMETHODIMP GetFlags(EXPCMDFLAGS* flags) override { *flags = ECF_DEFAULT; return S_OK; }
    IFACEMETHODIMP EnumSubCommands(IEnumExplorerCommand** commands) override { *commands = nullptr; return E_NOTIMPL; }
    IFACEMETHODIMP GetState(IShellItemArray* items, BOOL, EXPCMDSTATE* state) override {
        *state = Shown(items) ? ECS_ENABLED : ECS_HIDDEN;
        return S_OK;
    }
protected:
    virtual const wchar_t* Title() = 0;
    virtual bool Shown(IShellItemArray* items) = 0;

    static HRESULT Merge(const std::vector<std::wstring>& paths) {
        // Windows allows 32767 characters in one command; FoldPDF adds the later parts to the same list.
        std::wstring line;
        for (const auto& path : paths) {
            if (line.size() + path.size() > 30000) {
                HRESULT hr = Start(L"--merge" + line);
                if (FAILED(hr)) return hr;
                line.clear();
            }
            line += L" " + Quoted(path);
        }
        return line.empty() ? S_OK : Start(L"--merge" + line);
    }
};

class __declspec(uuid("6B0E7C41-52B4-4C0A-9F5D-0C1A7E2D9A01")) OpenCommand final : public Command {
public:
    IFACEMETHODIMP Invoke(IShellItemArray* items, IBindCtx*) override {
        for (const auto& path : Paths(items)) {
            HRESULT hr = Start(L"--open " + Quoted(path));
            if (FAILED(hr)) return hr;
        }
        return S_OK;
    }
protected:
    const wchar_t* Title() override { return L"使用 FoldPDF 開啟與編輯"; }
    bool Shown(IShellItemArray* items) override {
        DWORD count = 0;
        if (!items || FAILED(items->GetCount(&count)) || !count || count > 15) return false;
        for (const auto& path : Paths(items))
            if (_wcsicmp(PathFindExtensionW(path.c_str()), L".pdf") != 0) return false;
        return true;
    }
};

class __declspec(uuid("6B0E7C41-52B4-4C0A-9F5D-0C1A7E2D9A02")) MergeCommand final : public Command {
public:
    IFACEMETHODIMP Invoke(IShellItemArray* items, IBindCtx*) override { return Merge(Paths(items)); }
protected:
    const wchar_t* Title() override { return L"在 FoldPDF 中合併檔案…"; }
    bool Shown(IShellItemArray* items) override {
        for (const auto& path : Paths(items, 200))
            if (Mergeable(path)) return true;
        return false;
    }
};

class __declspec(uuid("6B0E7C41-52B4-4C0A-9F5D-0C1A7E2D9A03")) FolderCommand final : public Command {
public:
    IFACEMETHODIMP Invoke(IShellItemArray* items, IBindCtx*) override { return Merge(Paths(items)); }
protected:
    const wchar_t* Title() override { return L"在 FoldPDF 中合併資料夾內檔案…"; }
    bool Shown(IShellItemArray* items) override { return items != nullptr; }
};

CoCreatableClass(OpenCommand)
CoCreatableClass(MergeCommand)
CoCreatableClass(FolderCommand)

STDAPI DllGetClassObject(REFCLSID clsid, REFIID iid, void** out) {
    return Module<InProc>::GetModule().GetClassObject(clsid, iid, out);
}
STDAPI DllCanUnloadNow() { return Module<InProc>::GetModule().GetObjectCount() == 0 ? S_OK : S_FALSE; }

BOOL APIENTRY DllMain(HMODULE module, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_module = module;
        DisableThreadLibraryCalls(module);
    }
    return TRUE;
}
