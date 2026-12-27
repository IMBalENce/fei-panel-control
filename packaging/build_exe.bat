@echo off
rem Builds the Windows program in its own Python environment.
cd /d "%~dp0.."
python -m venv build\venv || goto :failed
rem Without this, vgamepad would start the ViGEmBus installer.
set VGAMEPAD_SKIP_VIGEMBUS_INSTALL=true
build\venv\Scripts\python -m pip install pyinstaller==6.22.3 hidapi==0.16.0 vgamepad==0.2.0 markdown || goto :failed
build\venv\Scripts\python -m PyInstaller --noconfirm --distpath dist --workpath build packaging\panel_control.spec || goto :failed
build\venv\Scripts\python packaging\make_guide.py "dist\FEI Panel Control" || goto :failed
copy /y THIRD_PARTY_LICENSES.txt "dist\FEI Panel Control\" >nul
echo Done. The program is in dist\FEI Panel Control
pause
exit /b
:failed
echo The build failed.
pause
