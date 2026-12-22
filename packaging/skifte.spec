# PyInstaller recipe for the download: one folder with Skifte.exe (the window) and skifte-cli.exe (the commands).
# Built by .github/workflows/release.yml:  pyinstaller packaging/skifte.spec
import os

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                 VarStruct, VSVersionInfo)

ROOT = os.path.dirname(SPECPATH)
VERSION = os.environ.get("SKIFTE_VERSION", "0.0.0")
ICON = os.environ["SKIFTE_ICON"]
nums = tuple(int(n) for n in VERSION.split(".")) + (0,)


def info(exe, what):
    strings = {"ProductName": "Skifte", "FileDescription": what, "CompanyName": "LocallyInsaneDB",
               "LegalCopyright": "Copyright (c) 2026 LocallyInsaneDB. MIT License.", "OriginalFilename": exe,
               "FileVersion": VERSION, "ProductVersion": VERSION}
    return VSVersionInfo(ffi=FixedFileInfo(filevers=nums, prodvers=nums), kids=[
        StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in strings.items()])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])])])


def analyse(script):
    return Analysis([os.path.join(ROOT, script)], pathex=[ROOT], excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick"])


def program(a, name, what, console):
    # upx off: packed programs are flagged by antivirus far more often
    return EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name=name, console=console, upx=False, icon=ICON,
               version=info(name + ".exe", what))


window, cli = analyse("skifte_app.py"), analyse("skifte.py")
COLLECT(program(window, "Skifte", "Skifte", False), window.binaries, window.datas,
        program(cli, "skifte-cli", "Skifte commands", True), cli.binaries, cli.datas, name="Skifte", upx=False)
