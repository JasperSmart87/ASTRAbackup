@echo off
setlocal

:: Where ComfyUI lives. Override with:  set ASTRA_COMFY_DIR=D:\path\to\ComfyUI  (the folder that holds custom_nodes)
if not defined ASTRA_COMFY_DIR set "ASTRA_COMFY_DIR=C:\Users\Jaspe\ComfyUI-Installs\jasper\ComfyUI"
set "SOURCE=%~dp0astra_comfy"
set "TARGET=%ASTRA_COMFY_DIR%\custom_nodes\astra_comfy"

:: The removal below is recursive, so it only ever runs on a folder named astra_comfy.
for %%I in ("%TARGET%") do set "LEAF=%%~nxI"
if /I not "%LEAF%"=="astra_comfy" goto :bad_target

echo.
echo ASTRA ComfyUI Node Installer
echo ==============================
echo Source: %SOURCE%
echo Target: %TARGET%
echo.

:: Check source exists
if not exist "%SOURCE%" (
    echo ERROR: Source folder not found: %SOURCE%
    pause & exit /b 1
)

:: Check custom_nodes exists
if not exist "%ASTRA_COMFY_DIR%\custom_nodes" (
    echo ERROR: ComfyUI custom_nodes folder not found.
    echo        Expected: %ASTRA_COMFY_DIR%\custom_nodes
    echo        Set ASTRA_COMFY_DIR to your ComfyUI folder and run this again.
    pause & exit /b 1
)

:: Remove existing link/folder if present
if exist "%TARGET%" (
    echo Removing existing installation...
    rmdir "%TARGET%" 2>nul
    if exist "%TARGET%" (
        echo Folder exists and is not a junction - removing contents...
        rmdir /s /q "%TARGET%"
    )
)

:: Create junction (no admin required, unlike symlinks)
echo Creating junction link...
mklink /J "%TARGET%" "%SOURCE%"

if errorlevel 1 (
    echo.
    echo Junction failed. Falling back to full copy...
    xcopy /E /I /Y "%SOURCE%" "%TARGET%"
    if errorlevel 1 (
        echo ERROR: Copy also failed.
        pause & exit /b 1
    )
    echo Copied successfully.
    echo NOTE: Changes to astra_comfy will NOT auto-update.
    echo       Re-run this script after making changes.
) else (
    echo.
    echo Junction created successfully.
    echo Changes to astra_comfy will appear in ComfyUI automatically.
)

echo.
echo Done! Now restart ComfyUI and the ASTRA nodes will appear
echo in the Add Node menu under ASTRA/Core, ASTRA/Memory, etc.
echo.
pause
goto :eof

:bad_target
echo ERROR: refusing to touch "%TARGET%" - its last folder is not astra_comfy.
echo        Check ASTRA_COMFY_DIR.
pause
exit /b 1
