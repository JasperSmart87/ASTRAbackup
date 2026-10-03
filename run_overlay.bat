@echo off
cd /d "%~dp0"
echo [overlay] Astra as a desktop layer. Flask must already be running on :5000
echo [overlay] Drag the window to park her. Close the overlay window to stop.
python vessel_overlay.py
if errorlevel 1 pause
