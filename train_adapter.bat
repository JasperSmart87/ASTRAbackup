@echo off
rem ===========================================================================
rem train_adapter.bat -- always use the CUDA-enabled project venv
rem
rem System Python often has torch+cpu. The project .venv has torch+cu124 and
rem sees the RTX 4060. This wrapper prevents the wrong interpreter.
rem
rem Examples:
rem   train_adapter.bat --status
rem   train_adapter.bat --auto --force-train
rem   train_adapter.bat --auto --force-train --limit 30
rem   train_adapter.bat --auto --force-train --identity
rem   train_adapter.bat --base-architect --auto --force-train
rem     (explicit architect base; the default is already the local architect,
rem      ministral-3-3b, or its bf16 copy that the launcher points at)
rem ===========================================================================
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo ERROR: .venv\Scripts\python.exe not found.
  echo Create the venv and install torch CUDA first.
  exit /b 1
)

set "PYTHONPATH=%~dp0"
".venv\Scripts\python.exe" -m tools.adapter_train %*
exit /b %ERRORLEVEL%
