# PyInstaller spec:  pyinstaller unbeatable.spec   ->  dist/UNBEATABLE.exe
# Playwright's Chromium is NOT bundled (it is ~150 MB and downloaded per user): see README "Single .exe".
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hidden = (
    collect_submodules("keyring.backends")      # Windows Credential Manager backend is loaded dynamically
    + collect_submodules("sympy.parsing")
    + ["argon2", "argon2.low_level"]
)
datas = (collect_data_files("tzdata") + collect_data_files("sympy")
         + collect_data_files("playwright", include_py_files=False))   # bundles the Node driver

a = Analysis(
    ["main.py"],
    pathex=["."],
    datas=datas,
    hiddenimports=hidden,
    excludes=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
              "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtPdf", "PySide6.QtMultimedia",
              "tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="UNBEATABLE",
    console=False,          # windowed app; the log file is in %APPDATA%\UNBEATABLE\logs
    upx=False,
    onefile=True,
)
