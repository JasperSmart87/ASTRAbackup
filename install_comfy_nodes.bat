@echo off
setlocal

set SOURCE=%~dp0astra_comfy
set TARGET=C:\Users\Jaspe\ComfyUI-Installs\jasper\ComfyUI\custom_nodes\astra_comfy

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
if not exist "C:\Users\Jaspe\ComfyUI-Installs\jasper\ComfyUI\custom_nodes" (
    echo ERROR: ComfyUI custom_nodes folder not found.
    echo        Expected: C:\Users\Jaspe\ComfyUI-Installs\jasper\ComfyUI\custom_nodes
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
    echo NOTE: Changes to csm\astra_comfy will NOT auto-update.
    echo       Re-run this script after making changes.
) else (
    echo.
    echo Junction created successfully.
    echo Changes to csm\astra_comfy will appear in ComfyUI automatically.
)

echo.
echo Done! Now restart ComfyUI and the ASTRA nodes will appear
echo in the Add Node menu under ASTRA/Core, ASTRA/Memory, etc.
echo.
pause
