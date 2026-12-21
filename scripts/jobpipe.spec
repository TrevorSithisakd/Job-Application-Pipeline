# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller recipe for the Windows build.  Built via `python scripts/build_exe.py`.

PyInstaller works by reading the code and following `import` statements. Anything
loaded another way is invisible to it and simply missing at runtime, which is
what every entry below is about:

* `collect_submodules("uvicorn")` — uvicorn picks its HTTP and WebSocket protocol
  implementations by NAME at runtime ("httptools", "websockets", …). Static
  analysis sees a string, not an import, so those modules would never be bundled
  and the server would start and then fail on the first connection.
* `collect_submodules("websockets")` — same reason, one layer down.
* `collect_data_files("googleapiclient")` — the Gmail client builds itself from
  JSON discovery documents shipped as DATA, not code.
* `collect_data_files("docx")` — python-docx renders from a bundled default
  .docx template; without it every resume render raises.
* `datas` — our own resources: the frontend, the example markdown that
  seed.ensure_files() copies in on first run, and the Google client. They land
  at the top of the bundle, which is what paths.APP_DIR points at when frozen.

`console=False` is what makes it windowless (see jobpipe/launcher.py for the consequences).
`onedir` rather than `onefile`: it starts faster, because onefile unpacks the
whole bundle to a temp directory on every launch, and it trips fewer antivirus
heuristics.
"""
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# Paths are built from the checkout root, so the build does not depend on the
# directory PyInstaller is run from. SPECPATH is the folder holding this file.
ROOT = os.path.dirname(os.path.abspath(SPECPATH))
PKG = os.path.join(ROOT, "jobpipe")

datas = [
    (os.path.join(PKG, "frontend"), "frontend"),
    (os.path.join(PKG, "data", "profile.example.md"), "data"),
    (os.path.join(PKG, "data", "fact_bank.example.md"), "data"),
]

# The Google OAuth client is bundled so friends never create one. It is
# gitignored, so a clone without it still builds — the app then says Gmail is
# unavailable instead of failing at startup.
if os.path.exists(os.path.join(ROOT, "credentials.json")):
    datas.append((os.path.join(ROOT, "credentials.json"), "."))

datas += collect_data_files("googleapiclient")
datas += collect_data_files("docx")

hiddenimports = collect_submodules("uvicorn") + collect_submodules("websockets")

a = Analysis(
    [os.path.join(PKG, "__main__.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # Packages the running app never imports; excluding them keeps the build smaller.
    excludes=["pytest", "tests", "matplotlib", "tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="JobPipeline",
    debug=False,
    strip=False,
    upx=False,
    console=False,          # no console window
    icon=os.path.join(PKG, "frontend", "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="JobPipeline",
)
