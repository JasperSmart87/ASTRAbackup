@echo off
setlocal EnableExtensions
cd /d "%~dp0"
rem ===========================================================================
rem reset.bat -- return ASTRA to a first boot. Nothing is deleted: everything is
rem MOVED into _reset_backup_<time>\ beside this file (same drive = instant, even
rem for the 11 GB memory catalogue), so a reset can be undone by moving it back.
rem
rem   reset.bat            asks you to type RESET, refuses while she is running
rem   reset.bat --force    skips ONLY the "is she running" check (use if the check
rem                        itself cannot run); the RESET confirmation still applies
rem
rem Automation may pass the confirmation as ASTRA_RESET_CONFIRM=RESET and
rem suppress the closing pause with ASTRA_RESET_NOPAUSE=1.
rem
rem Written with labels, not nested blocks: exit codes and variables inside a
rem parenthesised block misbehave in cmd.exe (see setup_git.bat).
rem
rem What it used to get wrong (2026-09-30): it deleted only root *.json/*.jsonl and
rem never touched the SQLite databases (turn journal, activities, predictions,
rem action outbox, continuity ledger, memory catalogue), so the "virgin" state was
rem half old and half new; it kept no copy; and it never checked she was running.
rem ===========================================================================
set "FORCE="
if /I "%~1"=="--force" set "FORCE=1"

echo ============================================================
echo    ASTRA  -  RESET TO VIRGIN STATE
echo ============================================================
echo   Moves everything she has LEARNED into a backup folder and
echo   returns her to day one:
echo     - memories            (astra_memories\)
echo     - workspace + papers  (astra_workspace\)
echo     - forged tools        (astra_tools\*.py)
echo     - archives / notes    (astra_archives\ notes_archive\)
echo     - trained adapters    (adapters\)
echo     - runtime state       (*.json *.jsonl *.sqlite3, lessons_learned.txt)
echo     - trust + whitelist   (tools\self_mod_history.json, approved_whitelist.json)
echo.
echo   KEEPS: all her code, config.py (her self-model), .venv\, models\,
echo          the Piper voice config, known_faces\, and permissions.json
echo          (what YOU have allowed her; it is not her experience).
echo.
echo   Undo: move the items back out of _reset_backup_^<time^>\.
echo ============================================================

if defined FORCE goto :confirm
set "PYX=%~dp0.venv\Scripts\python.exe"
if not exist "%PYX%" set "PYX=python"
"%PYX%" -c "import sys; sys.path.insert(0, r'%CD%'); import app_instance; sys.exit(0 if app_instance.acquire_app_instance(r'%CD%') else 1)" >nul 2>nul
if errorlevel 1 goto :running

:confirm
if defined ASTRA_RESET_CONFIRM (
    set "CONFIRM=%ASTRA_RESET_CONFIRM%"
) else (
    set "CONFIRM="
    set /p "CONFIRM=Type  RESET  (all caps) to confirm, or anything else to abort: "
)
if /I not "%CONFIRM%"=="RESET" goto :aborted

for /f %%I in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set "STAMP=%%I"
set "BK=%~dp0_reset_backup_%STAMP%"
mkdir "%BK%" || goto :nobackup
set "MOVED=0"
set "FAILED=0"
echo.
echo Moving experience into %BK% ...

for %%D in (astra_memories astra_workspace astra_archives notes_archive adapters) do call :move_dir "%%D"

if exist "astra_tools\*.py" (
    mkdir "%BK%\astra_tools"
    move "astra_tools\*.py" "%BK%\astra_tools\" >nul 2>nul || call :note_fail "astra_tools\*.py"
)

for %%F in (*.json *.jsonl *.sqlite3 *.sqlite3-wal *.sqlite3-shm) do call :move_state "%%F"

mkdir "%BK%\tools" 2>nul
for %%F in (tools\self_mod_history.json tools\approved_whitelist.json tools\whitelist_requests.txt lessons_learned.txt notes_to_jasper.txt) do call :move_file "%%F"
del /Q ".write_test" "config.py.__ovtest__" >nul 2>nul

echo.
echo Recreating empty runtime folders...
for %%D in (astra_memories astra_workspace astra_tools astra_archives) do if not exist "%%D\" mkdir "%%D"

echo.
echo ============================================================
if not "%FAILED%"=="0" (
    echo    Reset INCOMPLETE: %FAILED% item^(s^) could not be moved ^(in use?^).
    echo    Close whatever holds them and run reset.bat again.
) else (
    echo    Done. She is virgin again -- next launch is a first boot.
    echo    Launch:  run_astra.bat
)
echo    Backup of what was moved: %BK%
echo ============================================================
goto :done

:move_dir
if not exist "%~1\" exit /b 0
move "%~1" "%BK%\%~1" >nul 2>nul && (echo    moved %~1\) || call :note_fail "%~1\"
exit /b 0

:move_state
if /I "%~1"=="en_GB-alba-medium.onnx.json" exit /b 0
if /I "%~1"=="permissions.json" exit /b 0
move "%~1" "%BK%\" >nul 2>nul || call :note_fail "%~1"
exit /b 0

:move_file
if not exist "%~1" exit /b 0
move "%~1" "%BK%\%~1" >nul 2>nul || call :note_fail "%~1"
exit /b 0

:note_fail
set /a FAILED+=1
echo    COULD NOT MOVE %~1  ^(in use?^)
exit /b 0

:running
echo.
echo   REFUSING: she is running ^(or the check could not run^). A reset under a live
echo   process would leave her writing into a half-wiped tree. Stop her first
echo   ^(close run_astra.bat^), then run reset.bat again. Nothing was changed.
echo   ^(If the check itself cannot run: reset.bat --force^)
set "RC=3"
goto :finish

:nobackup
echo.
echo   Could not create the backup folder %BK% -- nothing was moved.
set "RC=4"
goto :finish

:aborted
echo.
echo Aborted -- nothing was changed.
set "RC=0"
goto :finish

:done
set "RC=0"

:finish
if not defined ASTRA_RESET_NOPAUSE pause
endlocal & exit /b %RC%
