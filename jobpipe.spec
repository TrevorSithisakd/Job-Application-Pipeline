# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller recipe for the Windows build.  Built via `python build_exe.py`.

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
  seed.ensure_files() copies in on first run, and the Google client.

`console=False` is what makes it windowless (see run_app.py for the consequences).
`onedir` rather than `onefile`: it starts faster, because onefile unpacks the
whole bundle to a temp directory on every launch, and it trips fewer antivirus
heuristics.
"""
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = [
    ("frontend", "frontend"),
    ("data/profile.example.md", "data"),
    ("data/fact_bank.example.md", "data"),
]

# The Google OAuth client is bundled so friends never create one. It is
# gitignored, so a clone without it still builds — the app then says Gmail is
# unavailable instead of failing at startup.
if os.path.exists("credentials.json"):
    datas.append(("credentials.json", "."))

datas += collect_data_files("googleapiclient")
datas += collect_data_files("docx")

hiddenimports = collect_submodules("uvicorn") + collect_submodules("websockets")

a = Analysis(
    ["run_app.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # Test and optional-tooling packages. docx2pdf drives Word through COM and
    # pymupdf ships a large binary; neither is used by the running app, and
    # excluding them keeps the build far smaller.
    excludes=["pytest", "docx2pdf", "fitz", "pymupdf", "tests", "matplotlib", "tkinter"],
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
    icon=None,              # add an .ico here when you have one
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="JobPipeline",
)
