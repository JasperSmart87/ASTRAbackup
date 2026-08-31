@echo off
REM ==========================================================================
REM  setup_git.bat  --  one-shot git bootstrap for ASTRA (run on Windows)
REM  Initializes the repo, activates the truncation guard hook, first commit.
REM  Safe to re-run. Double-click, or run from a terminal in this folder.
REM ==========================================================================
setlocal
cd /d "%~dp0"

echo [setup] Working in %CD%

REM 1) Remove any broken/partial .git left by a failed init (e.g. from sandbox).
if exist ".git" (
    echo [setup] Removing existing .git ...
    rmdir /s /q ".git"
)

REM 2) Initialize a fresh repo.
git init || goto :err
git config core.hooksPath .githooks || goto :err
git config core.autocrlf false

REM 3) Sanity: run the guard once before committing.
where py >nul 2>nul && (set PY=py) || (set PY=python)
echo [setup] Running truncation guard with %PY% ...
%PY% tools\check_truncation.py || (echo [setup] Guard found issues^^! Fix before committing. & goto :err)

REM 4) First commit.
git add -A || goto :err
git commit -m "Initial commit: ASTRA source + truncation guard hook" || goto :err

echo.
echo [setup] Done. Repo initialized and guarded.
echo [setup] The pre-commit hook now blocks truncated/broken modules.
echo [setup] Bypass once if ever needed:  git commit --no-verify
goto :eof

:err
echo [setup] FAILED (see message above). Nothing was committed.
exit /b 1
