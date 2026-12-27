# Build with packaging\build_exe.bat, or: pyinstaller packaging/panel_control.spec
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(SPECPATH).parent
VGAMEPAD = Path(find_spec("vgamepad").origin).parent
CLIENT = "win/vigem/client/x64"

analysis = Analysis(
    [str(ROOT / "run_panels.py")],
    pathex=[str(ROOT)],
    binaries=[(str(VGAMEPAD / CLIENT / "ViGEmClient.dll"), f"vgamepad/{CLIENT}")],
    datas=[(str(ROOT / "fei_panels" / "web"), "fei_panels/web")],
    hiddenimports=["hid"],
    excludes=["tkinter", "unittest", "pydoc", "setuptools", "pip", "ssl", "_hashlib", "lzma", "bz2"],
)
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="FEI Panel Control",
    console=False,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="FEI Panel Control", upx=False)
