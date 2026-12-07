# -*- mode: python ; coding: utf-8 -*-
# Сборка: .\build.ps1  (или: python -m PyInstaller --noconfirm --clean ip_intelligence.spec)
import re
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = Path(SPECPATH)
version = re.search(r'__version__ = "([^"]+)"', (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")).group(1)
vt = tuple(int(x) for x in version.split(".")) + (0,)

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    datas=[("assets", "assets")],
    hiddenimports=["keyring.backends.Windows"],
    excludes=["tkinter", "pytest", "pytest_qt", "pytest_asyncio", "unittest", "pydoc_data"],
    noarchive=False,
)

# Babel: оставляем только нужные локали (ru, en и базовую root) — минус ~30 МБ
KEEP_LOCALES = {"root.dat", "ru.dat", "en.dat"}
a.datas = [
    d for d in a.datas
    if not (d[0].replace("\\", "/").startswith("babel/locale-data/") and Path(d[0]).name not in KEEP_LOCALES)
]

pyz = PYZ(a.pure)

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=vt, prodvers=vt),
    kids=[
        StringFileInfo([StringTable("041904B0", [
            StringStruct("CompanyName", "IP Intelligence"),
            StringStruct("FileDescription", "IP Intelligence — AbuseIPDB Bulk Checker"),
            StringStruct("FileVersion", version),
            StringStruct("InternalName", "IP-Intelligence"),
            StringStruct("OriginalFilename", "IP-Intelligence.exe"),
            StringStruct("ProductName", "IP Intelligence"),
            StringStruct("ProductVersion", version),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0419, 1200])]),
    ],
)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="IP-Intelligence",
    icon=str(ROOT / "assets" / "icons" / "app.ico"),
    version=version_info,
    console=False,
    upx=False,
    debug=False,
    strip=False,
    runtime_tmpdir=None,
)
