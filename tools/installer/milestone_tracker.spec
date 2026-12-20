# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

ROOT_DIR = Path(SPECPATH).resolve().parent.parent
ICON_PATH = ROOT_DIR / "assets" / "app" / "milestone_tracker_icon.ico"
VERSION_INFO_PATH = Path(SPECPATH).resolve() / "version_info.txt"

datas = [
    (str(ROOT_DIR / "web"), "web"),
    (str(ROOT_DIR / "assets"), "assets"),
    (str(ROOT_DIR / "VERSION"), "."),
    (str(ROOT_DIR / "data" / "curated_localization.json"), "data"),
    (str(ROOT_DIR / "data" / "ootp_ref" / "injuries_kr.json"), "data/ootp_ref"),
    (str(ROOT_DIR / "data" / "ootp_ref" / "team_nicknames_kr.json"), "data/ootp_ref"),
    (str(ROOT_DIR / "data" / "ootp_ref" / "names_kr.json"), "data/ootp_ref"),
]

hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "watchdog.observers.winapi",
    "app.main",
    "app.config",
    "app.database",
    "app.localization",
    "app.org_service",
    "app.sabermetrics",
    "app.tracker",
    "app.watcher",
    "app.updater",
    "app.launcher_ready",
    "app.parsers.box_score",
    "app.parsers.csv_exports",
    "app.parsers.event_details",
    "app.parsers.exports",
    "app.parsers.game_log",
    "app.parsers.messages",
    "app.parsers.parks",
]

excludes = [
    "torch",
    "torchvision",
    "torchaudio",
    "ultralytics",
    "cv2",
    "matplotlib",
    "scipy",
    "pandas",
    "numpy",
    "sklearn",
    "tensorflow",
    "keras",
    "onnx",
    "onnxruntime",
    "PIL",
    "tkinter",
    "_tkinter",
    "IPython",
    "jupyter",
    "notebook",
    "pytest",
    "unittest",
]

a = Analysis(
    [str(ROOT_DIR / "run.py")],
    pathex=[str(ROOT_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Milestone Tracker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ICON_PATH),
    version=str(VERSION_INFO_PATH) if VERSION_INFO_PATH.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Milestone Tracker",
)
