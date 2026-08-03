@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel% equ 0 goto use_py

where python >nul 2>nul
if %errorlevel% equ 0 goto use_python

for %%P in (
  "%~dp0..\..\.venv\Scripts\python.exe"
  "%~dp0..\..\..\python_embeded\python.exe"
  "%~dp0..\..\..\python_embedded\python.exe"
  "%~dp0..\..\..\standalone-env\Scripts\python.exe"
  "%USERPROFILE%\ComfyUI_windows_portable\python_embeded\python.exe"
  "%USERPROFILE%\Downloads\ComfyUI_windows_portable\python_embeded\python.exe"
  "%USERPROFILE%\Desktop\ComfyUI_windows_portable\python_embeded\python.exe"
  "%USERPROFILE%\Documents\ComfyUI_windows_portable\python_embeded\python.exe"
) do if exist "%%~fP" (
  set "SETUP_PYTHON=%%~fP"
  goto use_bundled
)

echo Python 3 was not found automatically. See the Terminal fallback in README.md.
set "SETUP_STATUS=1"
goto finished

:use_py
py -3 scripts\quick_setup.py --skip-key
set "SETUP_STATUS=%errorlevel%"
goto finished

:use_python
python scripts\quick_setup.py --skip-key
set "SETUP_STATUS=%errorlevel%"
goto finished

:use_bundled
"%SETUP_PYTHON%" scripts\quick_setup.py --skip-key
set "SETUP_STATUS=%errorlevel%"

:finished
echo.
pause
exit /b %SETUP_STATUS%
