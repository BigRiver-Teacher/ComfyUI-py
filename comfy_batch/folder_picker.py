"""本地目录选择器：由后端弹出系统文件夹对话框，返回绝对路径。"""
from __future__ import annotations

import json
import os
import sys


def _pick_windows(initial_dir: str = "") -> str:
    """Windows 原生 SHBrowseForFolder，不依赖 tkinter 或 PowerShell。"""
    import ctypes
    from ctypes import wintypes

    shell32 = ctypes.windll.shell32
    ole32 = ctypes.windll.ole32
    user32 = ctypes.windll.user32

    class BROWSEINFOW(ctypes.Structure):
        _fields_ = [
            ("hwndOwner", wintypes.HWND),
            ("pidlRoot", ctypes.c_void_p),
            ("pszDisplayName", wintypes.LPWSTR),
            ("lpszTitle", wintypes.LPCWSTR),
            ("ulFlags", wintypes.UINT),
            ("lpfn", ctypes.c_void_p),
            ("lParam", wintypes.LPARAM),
            ("iImage", ctypes.c_int),
        ]

    shell32.SHBrowseForFolderW.argtypes = [ctypes.POINTER(BROWSEINFOW)]
    shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
    shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
    shell32.SHGetPathFromIDListW.restype = wintypes.BOOL
    shell32.SHParseDisplayName.argtypes = [
        wintypes.LPCWSTR, ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    shell32.SHParseDisplayName.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]

    ole32.CoInitialize(None)
    root_pidl = ctypes.c_void_p()
    try:
        display = ctypes.create_unicode_buffer(260)
        browse = BROWSEINFOW()
        browse.hwndOwner = user32.GetForegroundWindow()
        browse.pidlRoot = None
        browse.pszDisplayName = ctypes.cast(display, wintypes.LPWSTR)
        browse.lpszTitle = "选择图片保存目录"
        browse.ulFlags = 0x51  # RETURNONLYFSDIRS | EDITBOX | NEWDIALOGSTYLE
        browse.lpfn = None
        browse.lParam = 0
        browse.iImage = 0

        if initial_dir and os.path.isdir(initial_dir):
            attributes = wintypes.DWORD()
            if shell32.SHParseDisplayName(
                initial_dir, None, ctypes.byref(root_pidl), 0,
                ctypes.byref(attributes),
            ) == 0:
                browse.pidlRoot = root_pidl

        pidl = shell32.SHBrowseForFolderW(ctypes.byref(browse))
        if not pidl:
            return ""
        try:
            path_buffer = ctypes.create_unicode_buffer(32768)
            if not shell32.SHGetPathFromIDListW(pidl, path_buffer):
                return ""
            return path_buffer.value
        finally:
            ole32.CoTaskMemFree(pidl)
    finally:
        if root_pidl:
            ole32.CoTaskMemFree(root_pidl)
        ole32.CoUninitialize()


def _pick_tk(initial_dir: str = "") -> str:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise RuntimeError("当前 Python 没有可用的图形界面文件夹选择器") from exc

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        root.update()
    except Exception:
        pass
    try:
        selected = filedialog.askdirectory(
            parent=root,
            initialdir=initial_dir or None,
            title="选择图片保存目录",
            mustexist=False,
        )
    finally:
        root.destroy()
    return selected or ""


def pick_folder(initial_dir: str = "") -> str:
    if os.name == "nt":
        return _pick_windows(initial_dir)
    return _pick_tk(initial_dir)


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    initial = args[0] if args else ""
    try:
        path = pick_folder(initial)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({"path": path}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
