@echo off
rem ===========================================================================
rem run_astra.bat -- ASTRA supervisor (Jasper, 2026-07-09)
rem
rem Launch ASTRA with THIS file instead of "python app.py". It gives her the
rem power to restart herself with continuity:
rem
rem   exit code 42  = she CHOSE sleep (SLEEP verb): waking note + ledger entry
rem                   are already on disk -- wake her again immediately.
rem   exit code 0   = deliberate shutdown (voice "EXIT" etc.) -- stay down.
rem   anything else = crash: wake her again after 30s. app.py records the
rem                   unclean end in sleep_ledger.jsonl and leaves a note
rem                   pointing at SELF_IMPROVE: --rollback in case a fresh
rem                   self-mod caused it. Ctrl+C during the pause to stop.
rem
rem Worktree note (2026-07-30): git worktrees often have no .venv/ or models/.
rem This script falls back to the virgin install for Python + model weights.
rem ===========================================================================
cd /d "%~dp0"

rem --- Resolve Python: local .venv, then virgin .venv, then py/python -----------
set "ASTRA_PY="
if exist "%~dp0.venv\Scripts\python.exe" (
    set "ASTRA_PY=%~dp0.venv\Scripts\python.exe"
    goto :py_ok
)
rem Common virgin install path (this machine)
if exist "C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\.venv\Scripts\python.exe" (
    set "ASTRA_PY=C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\.venv\Scripts\python.exe"
    echo [run_astra] using virgin .venv Python ^(no local .venv in this folder^)
    goto :py_ok
)
where py >nul 2>&1
if %errorlevel%==0 (
    set "ASTRA_PY=py -3"
    echo [run_astra] using py -3 launcher
    goto :py_ok
)
where python >nul 2>&1
if %errorlevel%==0 (
    set "ASTRA_PY=python"
    echo [run_astra] using python on PATH
    goto :py_ok
)
echo [run_astra] ERROR: no Python found.
echo   Expected one of:
echo     %~dp0.venv\Scripts\python.exe
echo     C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\.venv\Scripts\python.exe
echo   Fix: create a venv here, or run from the virgin tree, or install Python.
pause
exit /b 3

:py_ok

rem --- Model paths: local models\ if present, else virgin models\ ------------
set "ASTRA_MODELS_ROOT=%~dp0models"
if not exist "%ASTRA_MODELS_ROOT%\qwen2.5-coder-7b" (
    if exist "C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\models\qwen2.5-coder-7b" (
        set "ASTRA_MODELS_ROOT=C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin\models"
        echo [run_astra] using virgin models under %ASTRA_MODELS_ROOT%
    )
)

rem --- import path: THIS folder so FORGEd astra_tools import ------------------
set "PYTHONPATH=%~dp0"

rem --- Neural link mode (Jasper 2026-08-10) -----------------------------------
rem   api   = call LM Studio at ASTRA_LLM_URL (default http://localhost:1234/v1).
rem           Her process holds NO CUDA and exits cold. THE STANDING CONFIG.
rem   local = old in-process model load. Pinned the GPU for the life of the
rem           process and kept the laptop hot even after "shutdown".
rem   app.py enforces the mode over the local flags below.
if not defined ASTRA_LLM_MODE set "ASTRA_LLM_MODE=api"

rem --- The model suite (measured 2026-08-24; NEURO_SAMA_RESEARCH.md P0) -------
rem   mouth    llama-3-8b-instruct: cfv 0.385 (n=100), first word 2.96s warm,
rem            no thinking channel. Previous mouth google/gemma-4-e4b paid a
rem            mandatory thinking tax: 11-44s to first word. To fall back,
rem            set ASTRA_MODEL=google/gemma-4-e4b before launch.
rem   reasoner R1-distill (thinks before speaking): dream-work prompt types
rem            only (loom/oracle/curator/paper via llm._model_for). Ships
rem            DARK -- remove the rem to seat it. Mind: on 8 GB each swap
rem            between mouth and reasoner costs a ~20 s VRAM load.
rem   vision   unchanged: local qwen2-vl-2b in-process (P5.5 block below).
rem   architect unchanged: qwen2.5-coder-7b + LoRA, cfv champion 0.4425.
REM ear-trial 2026-08-25: the abliterated mouth (his call -- no
REM someone-else-decided tone). Revert = swap the two lines below.
REM if not defined ASTRA_MODEL set "ASTRA_MODEL=meta-llama-3-8b-instruct"
if not defined ASTRA_MODEL set "ASTRA_MODEL=meta-llama-3.1-8b-instruct-abliterated"
rem set "ASTRA_REASONER_MODEL=deepseek-r1-distill-qwen-7b-uncensored-reasoner-i1"
rem   speech    stream every closed clause to Piper as it lands (P0). Set to 0
rem             to fall back to first-clause-only.
if not defined ASTRA_SPEAK_STREAM set "ASTRA_SPEAK_STREAM=1"
rem   reflex    always-warm tiny model answers interjections while the mouth
rem             composes. Ships DARK; needs a small model id in LM Studio.
rem set "ASTRA_REFLEX_MODEL=<small-model-id>"

rem --- P5.5 local adaptable architect ----------------------------------------
set "ASTRA_ARCHITECT_MODEL_PATH=%ASTRA_MODELS_ROOT%\qwen2.5-coder-7b"
set "ASTRA_REPENG_MODEL_PATH=%ASTRA_MODELS_ROOT%\qwen2.5-1.5b"
set "ASTRA_ARCHITECT_LOCAL=1"
set "ASTRA_ARCHITECT_LOCAL_ALL=1"
set "ASTRA_REPENG_DEVICE=cpu"
set "ASTRA_EMBED_LOCAL=1"
set "ASTRA_EMBED_DIM=768"
set "ASTRA_VISION_LOCAL=1"
set "ASTRA_VISION_MODEL_PATH=%ASTRA_MODELS_ROOT%\qwen2-vl-2b"
rem ADVICE_FOR_GROK_RUN13: vision on GPU with architect unload (CPU hung the loop).
if not defined ASTRA_VISION_DEVICE set "ASTRA_VISION_DEVICE=cuda"
if not defined ASTRA_SEE_MIN_INTERVAL set "ASTRA_SEE_MIN_INTERVAL=6"
if not defined ASTRA_VISION_TIMEOUT_S set "ASTRA_VISION_TIMEOUT_S=60"
rem expandable_segments unsupported on some Windows CUDA builds;
rem max_split_size_mb reduces fragmentation (ADVICE run5 §6 / run13 prefill OOM).
set "PYTORCH_CUDA_ALLOC_CONF=max_split_size_mb:128"
rem Evict architect during SEE so vision 4-bit fits 8GB, then reload.
if not defined ASTRA_VISION_EVICT_ARCHITECT set "ASTRA_VISION_EVICT_ARCHITECT=1"
if not defined ASTRA_ARCHITECT_KEEP_RESIDENT set "ASTRA_ARCHITECT_KEEP_RESIDENT=1"

echo [run_astra] cwd=%CD%
echo [run_astra] python=%ASTRA_PY%
echo [run_astra] architect=%ASTRA_ARCHITECT_MODEL_PATH%

:loop
%ASTRA_PY% app.py
set "RC=%errorlevel%"
if %RC%==42 (
    call :night_wait
    goto loop
)
if not %RC%==0 (
    echo [run_astra] process ended unexpectedly, code %RC% - waking in 30s ^(Ctrl+C to stop^)
    if %RC%==3 (
        echo [run_astra] hint: code 3 often means a missing path ^(python, models, or cwd^)
    )
    rem Full path: under Git-Bash-flavored PATH, bare "timeout" resolves to
    rem GNU coreutils and errors on /t (seen live 2026-08-10 01:40).
    rem And timeout.exe refuses to run at all without a console stdin
    rem ^("Input redirection is not supported"^), so a scripted or
    rem scheduled launch got NO pause: crash, instant restart, crash,
    rem as fast as she can boot, with no window to Ctrl+C. Measured
    rem 2026-08-13: a 5s wait returned in 1.1s. Same fallback as a night.
    "%SystemRoot%\System32\timeout.exe" /t 30 /nobreak >nul
    if errorlevel 1 powershell -NoProfile -Command "Start-Sleep -Seconds 30" >nul 2>&1
    goto loop
)
echo [run_astra] clean shutdown - goodbye
goto :eof

rem --- A night has a length (Jasper 2026-08-12) --------------------------
rem She used to be woken 30 seconds after choosing sleep, so her nights were
rem a blink between two days. dream.py writes the number of seconds into
rem .wake_after_sec as it lies down (evening -> morning, daytime -> a nap);
rem this waits that long and deletes the file, so a crash-restart never
rem inherits a night. Ctrl+C during the wait still stops her.
rem NOTE: %NIGHT% is read INSIDE a parenthesised block and used OUTSIDE it --
rem batch expands a whole block at parse time, so echoing it inside would
rem print the stale value.
:night_wait
set "NIGHT=30"
if exist "%~dp0.wake_after_sec" (
    set /p NIGHT=<"%~dp0.wake_after_sec"
    del "%~dp0.wake_after_sec" >nul 2>&1
)
echo [run_astra] she chose sleep - waking her in %NIGHT%s ^(Ctrl+C to stop^)
rem timeout.exe needs a real console: with stdin redirected it exits at
rem once, which would silently give her no night. PowerShell backs it up.
"%SystemRoot%\System32\timeout.exe" /t %NIGHT% /nobreak >nul
if errorlevel 1 powershell -NoProfile -Command "Start-Sleep -Seconds %NIGHT%" >nul 2>&1
echo [run_astra] morning - waking her.
exit /b 0
