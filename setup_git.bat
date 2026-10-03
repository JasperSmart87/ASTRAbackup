@echo off
REM ==========================================================================
REM  setup_git.bat  --  one-shot git bootstrap for ASTRA (run on Windows)
REM  Initializes a NEW repo, activates the truncation guard hook, first commit.
REM
REM  It NEVER deletes a repository. If a .git with history is already here it
REM  stops with exit code 2 and changes nothing; a .git that git cannot read is
REM  moved aside to .git.broken-<timestamp>, not removed. It used to run
REM  "rmdir /s /q .git" first, which would have erased her whole commit history
REM  while saying "safe to re-run".
REM
REM  Written with labels, not nested blocks, on purpose: "exit /b N" inside a
REM  parenthesised block that also holds a redirected command loses its exit
REM  code in cmd.exe (measured 2026-09-30: returned 0), and a variable set and
REM  read inside one block expands empty.
REM ==========================================================================
setlocal
cd /d "%~dp0"

echo [setup] Working in %CD%

REM 1) An existing repository is never removed.
if not exist ".git" goto :init
git rev-parse --verify HEAD >nul 2>nul
if not errorlevel 1 goto :refuse
git status >nul 2>nul
if errorlevel 1 goto :broken
echo [setup] a valid repository with no commits yet is here - keeping it
goto :init

:broken
for /f %%I in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set "STAMP=%%I"
echo [setup] .git is unreadable - moving it aside to .git.broken-%STAMP% (not deleting it)
move ".git" ".git.broken-%STAMP%" >nul || goto :err
goto :init

:refuse
echo [setup] REFUSING: a git repository with history already exists here.
echo [setup] This script only bootstraps a NEW repo and never deletes one.
echo [setup] Nothing was changed. To re-activate only the guard hook run:
echo [setup]     git config core.hooksPath .githooks
exit /b 2

:init
REM 2) Initialize the repo (a no-op on a valid existing one).
git init || goto :err
git config core.hooksPath .githooks || goto :err
git config core.autocrlf false

REM 3) Sanity: run the guard once before committing.
where py >nul 2>nul && (set PY=py) || (set PY=python)
echo [setup] Running truncation guard with %PY% ...
%PY% tools\check_truncation.py || goto :guard_failed

REM 4) First commit.
git add -A || goto :err
git commit -m "Initial commit: ASTRA source + truncation guard hook" || goto :err

echo.
echo [setup] Done. Repo initialized and guarded.
echo [setup] The pre-commit hook now blocks truncated/broken modules.
echo [setup] Bypass once if ever needed:  git commit --no-verify
goto :eof

:guard_failed
echo [setup] The truncation guard found issues. Fix them before committing.
goto :err

:err
echo [setup] FAILED (see message above). Nothing was committed.
exit /b 1
