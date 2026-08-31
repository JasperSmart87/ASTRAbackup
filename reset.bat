@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ============================================================
echo    ASTRA  -  RESET TO VIRGIN STATE
echo ============================================================
echo   Wipes everything she has LEARNED and returns her to day one:
echo     - memories            (astra_memories\)
echo     - workspace + papers  (astra_workspace\)
echo     - forged tools        (astra_tools\*.py)
echo     - archives / notes    (astra_archives\ notes_archive\)
echo     - trained adapters    (adapters\)
echo     - runtime state       (*.json *.jsonl lessons_learned.txt)
echo     - trust + whitelist   (tools\self_mod_history.json, approved_whitelist.json)
echo.
echo   KEEPS: all her code, config.py (her self-model), .venv\,
echo          models\, the Piper voice, and known_faces\.
echo.
echo   *** THIS CANNOT BE UNDONE ***
echo ============================================================
set "CONFIRM="
set /p "CONFIRM=Type  RESET  (all caps) to confirm, or anything else to abort: "
if /I not "%CONFIRM%"=="RESET" (
    echo.
    echo Aborted -- nothing was changed.
    goto :done
)
echo.
echo Wiping experience...
for %%D in (astra_memories astra_workspace astra_archives notes_archive adapters) do (
    if exist "%%D\" ( rmdir /S /Q "%%D" && echo    removed %%D\ )
)
if exist "astra_tools\" ( del /Q "astra_tools\*.py" >nul 2>&1 && echo    emptied astra_tools\ )
rem  root state files: every *.json/*.jsonl EXCEPT the Piper voice config
for %%F in (*.json *.jsonl) do (
    if /I not "%%F"=="en_GB-alba-medium.onnx.json" del /Q "%%F" >nul 2>&1
)
del /Q "lessons_learned.txt" "notes_to_jasper.txt" >nul 2>&1
del /Q "tools\self_mod_history.json" "tools\approved_whitelist.json" "tools\whitelist_requests.txt" >nul 2>&1
del /Q ".write_test" "config.py.__ovtest__" >nul 2>&1
echo    cleared runtime state, trust ledger + whitelist
echo.
echo Recreating empty runtime folders...
for %%D in (astra_memories astra_workspace astra_tools astra_archives) do if not exist "%%D\" mkdir "%%D"
echo.
echo ============================================================
echo    Done. She is virgin again -- next launch is a first boot.
echo    Launch:  run_astra.bat
echo ============================================================
:done
endlocal
pause
