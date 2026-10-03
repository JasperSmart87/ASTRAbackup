@echo off
rem ===========================================================================
rem setup_env.bat -- build .venv and install dependencies for THIS tree.
rem
rem Run this once after moving/restoring the repo. It is repo-relative, so it
rem works wherever the tree lives (C:\Astra\ASTRA-main today).
rem
rem   setup_env.bat            core + research libs (requirements.txt)
rem   setup_env.bat --voice    also faster-whisper + PyAudio
rem   setup_env.bat --check    no installs; just compile-check the sources
rem   setup_env.bat --quick    full install, but the verifier skips LM Studio checks
rem
rem Needs a real Python 3.9+ on PATH (or the py launcher). If you have neither:
rem   winget install -e --id Python.Python.3.11 --source winget --scope user
rem ===========================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "MODE=%~1"
rem --quick is passed straight through to the verifier so a setup run with no
rem LM Studio still finishes instead of failing on unreachable-server checks.
set "VERIFY_ARGS="
if /I "%MODE%"=="--quick" set "VERIFY_ARGS=--quick"

rem --- Resolve an interpreter --------------------------------------------------
rem Every candidate is TRIED, not just found. C:\...\WindowsApps\python.exe is a
rem 0-byte App Execution Alias: `where python` finds it and it is NOT Python --
rem it prints "Python was not found; run without arguments to install from the
rem Microsoft Store" and exits nonzero. Accepting it on `where` alone was wrong
rem (this machine has exactly that stub and no py launcher).
set "BOOT_PY="
if defined ASTRA_SETUP_PY call :try_py "%ASTRA_SETUP_PY%" && goto :have_py
call :try_py "%~dp0.venv\Scripts\python.exe"                        && goto :have_py
call :try_py "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"  && goto :have_py
call :try_py "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"  && goto :have_py
call :try_py "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"  && goto :have_py
call :try_py "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"  && goto :have_py
call :try_py "%ProgramFiles%\Python313\python.exe"                  && goto :have_py
call :try_py "%ProgramFiles%\Python312\python.exe"                  && goto :have_py
call :try_py "%ProgramFiles%\Python311\python.exe"                  && goto :have_py
call :try_py "%ProgramFiles%\Python310\python.exe"                  && goto :have_py
call :try_cmd "py -3"                                               && goto :have_py
call :try_cmd "python"                                              && goto :have_py
echo [setup] ERROR: no working Python 3.9+ found.
echo   Tried .venv, %%LOCALAPPDATA%%\Programs\Python, %%ProgramFiles%%, py -3, python.
echo   Install one, then re-run this script:
echo     winget install -e --id Python.Python.3.11 --source winget --scope user
echo   ^(open a NEW terminal afterwards so PATH refreshes^)
echo   Or point this script straight at one:
echo     set ASTRA_SETUP_PY=C:\path\to\python.exe ^&^& setup_env.bat
exit /b 3

rem try_py <full path>  -- exists AND runs AND is 3.9+ ; sets BOOT_PY on success.
rem BOOT_PY keeps its quotes so a path with spaces (%ProgramFiles%\Python311)
rem still expands to one argument; `py -3` from try_cmd stays unquoted.
:try_py
if not exist "%~1" exit /b 1
"%~1" -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3,9) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
set BOOT_PY="%~1"
exit /b 0

rem try_cmd <command>   -- same, for things on PATH (py -3 / python)
:try_cmd
%~1 -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3,9) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
set "BOOT_PY=%~1"
exit /b 0

:have_py
echo [setup] bootstrap interpreter: %BOOT_PY%
%BOOT_PY% -c "import sys,platform;print('[setup] version:', sys.version.split()[0], platform.architecture()[0], sys.executable)"

if /I "%MODE%"=="--check" goto :compile

rem --- Create the venv ---------------------------------------------------------
rem Reuse a .venv only if its python actually RUNS. A venv left behind by an
rem interpreter that was removed, moved or upgraded still has python.exe on
rem disk but cannot execute -- the same stale case :try_py rejects above.
rem Deciding on `if exist` alone re-adopted that dead interpreter, sent every
rem pip install through it (absorbed as a soft WARNING), and then failed the
rem compile gate with "at least one source failed to compile" -- blaming the
rem SOURCES for a broken venv. Same invariant as the resolver: TRY, never
rem merely FIND.
set "VPY=%~dp0.venv\Scripts\python.exe"
set "VENV_OK="
if exist "%VPY%" call :try_py "%VPY%" && set "VENV_OK=1"
if defined VENV_OK (
    echo [setup] .venv already present and runnable - reusing it
) else (
    if exist "%~dp0.venv\" (
        echo [setup] .venv present but its python does not run - rebuilding it
        rmdir /s /q "%~dp0.venv"
    )
    echo [setup] creating .venv ...
    %BOOT_PY% -m venv "%~dp0.venv"
    if errorlevel 1 (
        echo [setup] ERROR: venv creation failed.
        exit /b 4
    )
)
rem Whatever we now have, prove it runs before anything is installed into it.
call :try_py "%VPY%"
if errorlevel 1 (
    echo [setup] ERROR: .venv python is still not runnable: %VPY%
    echo   Delete the .venv folder and re-run, or pass a known-good
    echo   interpreter: set ASTRA_SETUP_PY=C:\path\to\python.exe
    exit /b 4
)
rem :try_py has now pointed BOOT_PY at the venv python, so the compile gate below
rem runs under the same interpreter the app will use.

rem --- Dependencies ------------------------------------------------------------
echo [setup] upgrading pip / wheel ...
"%VPY%" -m pip install --upgrade pip wheel setuptools
echo [setup] installing requirements.txt ...
"%VPY%" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 (
    echo [setup] WARNING: some requirements failed. ASTRA still boots without the
    echo         optional tiers ^(PyAudio, ripser^) - each import is guarded.
)

if /I "%MODE%"=="--voice" (
    echo [setup] installing voice extras ...
    "%VPY%" -m pip install faster-whisper PyAudio
)

rem --- Runtime folders app.py would make anyway --------------------------------
for %%D in (astra_memories astra_workspace astra_tools astra_archives logs) do (
    if not exist "%%D\" mkdir "%%D"
)

rem (BOOT_PY was set to the venv python by the :try_py probe above)

:compile
rem --- Compile-check every source (the aasi rule: py_compile after any change) --
rem Skips: .venv, the vendored face_recognition tree, and her runtime dirs.
rem PLUS one named exception -- tools\_synthesis_prompt_thin.py is not a module,
rem it is a bare class-body fragment (every line indented, nothing at column 0)
rem left over from the pass that spliced _synthesis_prompt into brain.py:1785.
rem Nothing imports it and it has never been importable. Named explicitly so a
rem GENUINE new syntax error still fails this gate.
echo [setup] compile-checking sources ...
%BOOT_PY% -c "import compileall,re,sys; skip=re.compile('(venv|face_recognition-master|astra_workspace|astra_archives|astra_memories|node_modules|pytest-cache|__pycache__|_synthesis_prompt_thin)'); sys.exit(0 if compileall.compile_dir('.', maxlevels=2, quiet=1, rx=skip) else 1)"
if errorlevel 1 (
    echo [setup] ERROR: at least one source failed to compile ^(see above^).
    exit /b 5
)
echo [setup] compile check clean.

if /I "%MODE%"=="--check" goto :done

rem --- Verify ------------------------------------------------------------------
rem Do not just claim it is ready -- prove it. verify_improvements.py checks the
rem things this project has actually got wrong before: a model id that is not
rem served, LF line endings in the .bat launchers, embeddings silently falling
rem back to LM Studio, dead absolute paths, and a working_context smaller than
rem her own prompt. Non-zero exit here means the install is NOT good.
echo [setup] verifying the install ...
"%VPY%" "%~dp0verify_improvements.py" %VERIFY_ARGS%
set "VERIFY_RC=%ERRORLEVEL%"
echo.
if not "%VERIFY_RC%"=="0" (
    echo ============================================================
    echo   SETUP INCOMPLETE - verify_improvements.py reported failures
    echo   Fix the FAILED lines above, then re-run:  setup_env.bat
    echo ============================================================
    exit /b 6
)
echo ============================================================
echo   Ready. Launch with:  run_astra.bat
echo   Core + vision model: mistralai/ministral-3-3b ^(LM Studio^)
echo   Make sure LM Studio is serving it at http://localhost:1234/v1
echo ============================================================

:done
endlocal
exit /b 0
