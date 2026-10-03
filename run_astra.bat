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
rem This script falls back to the main tree (C:\Astra\ASTRA-main) for Python
rem + model weights.
rem
rem ONE launcher (Jasper, 2026-09-30): the restart names run_astra.bat (app.py's respawn,
rem the exit-42 sleep, the dashboard's "restart with run_astra.bat"), so the profiles that
rem used to be separate files live here, chosen by an argument:
rem   run_astra.bat          the standing config: LM Studio API (see "Neural link mode")
rem   run_astra.bat local    her own weights in-process (no LM Studio)
rem   run_astra.bat alive    local cognition on the 8B bf16 copy: no adapter, no training on sleep
rem A restart comes back through this file with the profile still in ASTRA_LAUNCH_PROFILE,
rem so she returns in the profile she left in.
rem ===========================================================================
cd /d "%~dp0"

rem --- Profile -----------------------------------------------------------------
set "PROFILE=%~1"
if not defined PROFILE set "PROFILE=%ASTRA_LAUNCH_PROFILE%"
if not defined PROFILE set "PROFILE=api"
if /i "%PROFILE%"=="api" goto :profile_api
if /i "%PROFILE%"=="local" goto :profile_local
if /i "%PROFILE%"=="alive" goto :profile_alive
echo [run_astra] unknown profile "%PROFILE%" - use:  run_astra.bat [api^|local^|alive]
pause
exit /b 2

:profile_alive
rem Tested direct local cognition; uses the existing supervisor and saved permissions.
set "ASTRA_LAUNCH_PROFILE=alive"
set "ASTRA_MODEL=ministral-3-8b-bf16"
set "ASTRA_ARCHITECT_MODEL_PATH=%~dp0models\ministral-3-8b-bf16"
set "ASTRA_ARCHITECT_NO_ADAPTER=1"
set "ASTRA_VISION_MODEL_PATH=%ASTRA_ARCHITECT_MODEL_PATH%"
set "ASTRA_VISION_EVICT_ARCHITECT=0"
set "ASTRA_VISION_KEEP_WARM=0"
set "ASTRA_DISCORD=1"
set "ASTRA_TRAIN_ON_SLEEP=0"
set "ASTRA_IMPULSE=1"
set "ASTRA_GAMES=1"
rem Keep exact completed Jasper reply context in a bounded, user-private review escrow.
rem This does not approve, train, or load an adapter.
set "ASTRA_PERSONA_ESCROW=1"
goto :profile_local_common

:profile_local
set "ASTRA_LAUNCH_PROFILE=local"
:profile_local_common
rem Direct local weights. The standing config (no argument) remains the API.
set "ASTRA_LLM_MODE=local"
set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"
rem Tested local eyes. Keep both compact models resident to avoid reload delays.
if not defined ASTRA_VISION_MODEL_PATH if exist "%~dp0models\qwen3-vl-2b-instruct\model.safetensors" (
    set "ASTRA_VISION_MODEL_PATH=%~dp0models\qwen3-vl-2b-instruct"
    if not defined ASTRA_VISION_KEEP_WARM set "ASTRA_VISION_KEEP_WARM=1"
    if not defined ASTRA_VISION_EVICT_ARCHITECT set "ASTRA_VISION_EVICT_ARCHITECT=0"
)
goto :profile_done

:profile_api
set "ASTRA_LAUNCH_PROFILE="
:profile_done

rem --- Resolve Python: local .venv, then virgin .venv, then py/python -----------
set "ASTRA_PY="
if exist "%~dp0.venv\Scripts\python.exe" (
    set "ASTRA_PY=%~dp0.venv\Scripts\python.exe"
    goto :py_ok
)
rem Main-tree fallback (a .claude\worktrees\ copy has no .venv of its own)
if exist "C:\Astra\ASTRA-main\.venv\Scripts\python.exe" (
    set "ASTRA_PY=C:\Astra\ASTRA-main\.venv\Scripts\python.exe"
    echo [run_astra] using main-tree .venv Python ^(no local .venv in this folder^)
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
echo     C:\Astra\ASTRA-main\.venv\Scripts\python.exe
echo   Fix: create a venv here, or run from the main tree, or install Python.
pause
exit /b 3

:py_ok

rem --- Model paths: local models\ if present, else the main tree's models\ ---
set "ASTRA_MODELS_ROOT=%~dp0models"
if not exist "%ASTRA_MODELS_ROOT%\ministral-3-3b" (
    if exist "C:\Astra\ASTRA-main\models\ministral-3-3b" (
        set "ASTRA_MODELS_ROOT=C:\Astra\ASTRA-main\models"
        echo [run_astra] using main-tree models under %ASTRA_MODELS_ROOT%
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
rem The dashboard's standing mode is LM Studio API.  An ordinary launch does not
rem inherit a stale local-mode value from an older console: that path loads the
rem retired 8B checkpoint in-process and can leave chat waiting while the
rem processor is unavailable.  A profile (run_astra.bat local | alive) says its
rem mode and model settings are deliberate by setting ASTRA_LAUNCH_PROFILE above,
rem and then they are kept exactly as set.
if defined ASTRA_LAUNCH_PROFILE echo [run_astra] launch profile %ASTRA_LAUNCH_PROFILE%: keeping its mode and model settings
if not defined ASTRA_LAUNCH_PROFILE set "ASTRA_LLM_MODE=api"

rem --- The model suite (Jasper, 2026-08-30) -----------------------------------
rem   core+vision  mistralai/ministral-3-3b, served by LM Studio at
rem                ASTRA_LLM_URL. ONE multimodal model does both jobs: the
rem                GGUF ships an mmproj vision tower, so a look and a thought
rem                hit the same loaded weights -- no swap, no second model
rem                resident, no ~20s VRAM reload per SEE.
rem                Previous suite: mouth meta-llama-3.1-8b-instruct-abliterated
rem                (cfv 0.385), vision local qwen2-vl-2b in-process. To fall
rem                back, set ASTRA_MODEL / ASTRA_VISION_MODEL before launch.
rem   reasoner     R1-distill (thinks before speaking): dream-work prompt types
rem                only (loom/oracle/curator/paper via llm._model_for). Ships
rem                DARK -- remove the rem to seat it. Mind: on 8 GB each swap
rem                between mouth and reasoner costs a ~20 s VRAM load.
rem   architect    ALSO ministral-3-3b now (Jasper, 2026-08-30) -- one model
rem                for every role. Was qwen2.5-coder-7b + LoRA, cfv champion
rem                0.4425; note the command_emission adapter lineage was
rem                trained against that qwen base and does NOT attach to
rem                ministral. Local path below; only loaded in local mode.
rem Keep the model id aligned with the multimodal model served by LM Studio.
rem A stale ASTRA_MODEL silently selects an unloaded/retired checkpoint and
rem turns a normal reply into a long timeout.
if not defined ASTRA_LAUNCH_PROFILE set "ASTRA_MODEL=mistralai/ministral-3-3b"
if not defined ASTRA_LAUNCH_PROFILE set "ASTRA_VISION_MODEL=mistralai/ministral-3-3b"
rem set "ASTRA_REASONER_MODEL=deepseek-r1-distill-qwen-7b-uncensored-reasoner-i1"
rem   speech    stream every closed clause to Piper as it lands (P0). Set to 0
rem             to fall back to first-clause-only.
if not defined ASTRA_SPEAK_STREAM set "ASTRA_SPEAK_STREAM=1"
rem Working context. config.py and token_account.py both read this;
rem leaving it unset let the trimmer run at its own smaller fallback
rem and cut history that did not need cutting.
if not defined ASTRA_WORKING_CONTEXT set "ASTRA_WORKING_CONTEXT=8192"
rem   reflex    always-warm tiny model answers interjections while the mouth
rem             composes. Ships DARK; needs a small model id in LM Studio.
rem set "ASTRA_REFLEX_MODEL=<small-model-id>"

rem --- P5.5 local adaptable architect ----------------------------------------
rem Keep the reported architect path aligned with the API model as well.  A
rem stale inherited path made the boot banner claim the retired 8B checkpoint
rem even when LM Studio was serving Ministral 3B.
if not defined ASTRA_LAUNCH_PROFILE set "ASTRA_ARCHITECT_MODEL_PATH=%ASTRA_MODELS_ROOT%\ministral-3-3b"
rem The downloaded ministral is FP8 and transformers will not fine-tune
rem fp8 at all. The bf16 copy trains through the normal 4-bit QLoRA path
rem (2.3 GB peak) instead of dequantising at load (8.6 GB on an 8.6 GB
rem card). Guarded, so a tree without it keeps the FP8 path.
rem toolsdapter_train.py takes its base model from ASTRA_ARCHITECT_MODEL_PATH
rem first, so forcing the FP8 path above without this line would make every
rem night's training fail. It is still ministral 3B, so the boot banner stays true.
if not defined ASTRA_LAUNCH_PROFILE if exist "%ASTRA_MODELS_ROOT%\ministral-3-3b-bf16\config.json" set "ASTRA_ARCHITECT_MODEL_PATH=%ASTRA_MODELS_ROOT%\ministral-3-3b-bf16"
set "ASTRA_REPENG_MODEL_PATH=%ASTRA_MODELS_ROOT%\qwen2.5-1.5b"
set "ASTRA_ARCHITECT_LOCAL=1"
set "ASTRA_ARCHITECT_LOCAL_ALL=1"
set "ASTRA_REPENG_DEVICE=cpu"
set "ASTRA_EMBED_LOCAL=1"
set "ASTRA_EMBED_DIM=768"
rem Local embedder weights: no Hub call at boot. auto_map in this copy
rem is rewritten to the modules beside it, so trust_remote_code loads
rem local code too. Guarded, so a tree without it falls back to the
rem hub id exactly as before.
if exist "%ASTRA_MODELS_ROOT%\nomic-embed-text-v1.5\config.json" set "ASTRA_EMBED_LOCAL_MODEL=%ASTRA_MODELS_ROOT%\nomic-embed-text-v1.5"
rem Vision rides the LM Studio ministral (mmproj) in api mode. The local
rem in-process VLM only matters when ASTRA_LLM_MODE=local AND the HF weights
rem are on disk under models\ministral-3-3b.
set "ASTRA_VISION_LOCAL=0"
if not defined ASTRA_VISION_MODEL_PATH set "ASTRA_VISION_MODEL_PATH=%ASTRA_ARCHITECT_MODEL_PATH%"
rem ADVICE_FOR_GROK_RUN13: vision on GPU with architect unload (CPU hung the loop).
if not defined ASTRA_VISION_DEVICE set "ASTRA_VISION_DEVICE=cuda"
if not defined ASTRA_SEE_MIN_INTERVAL set "ASTRA_SEE_MIN_INTERVAL=6"
if not defined ASTRA_VISION_TIMEOUT_S set "ASTRA_VISION_TIMEOUT_S=60"
rem Let native allocation reuse large blocks across the two resident models.
rem The old 128 MB split cap retained several GB during checkpoint loading.
if not defined PYTORCH_CUDA_ALLOC_CONF set "PYTORCH_CUDA_ALLOC_CONF=backend:native"
rem Evict architect during SEE so vision 4-bit fits 8GB, then reload.
if not defined ASTRA_VISION_EVICT_ARCHITECT set "ASTRA_VISION_EVICT_ARCHITECT=1"
if not defined ASTRA_ARCHITECT_KEEP_RESIDENT set "ASTRA_ARCHITECT_KEEP_RESIDENT=1"

rem --- What she gained from the Neuro-sama pass (2026-09-02) ------------------
rem Every one of these is OFF by default in config.py. Flip a 0 to a 1 here,
rem one at a time, restart her, and watch the log line named beside it. The
rem order is the order they were built and verified in.
rem
rem   the calls she can make
if not defined ASTRA_CALL_SCHEMAS set "ASTRA_CALL_SCHEMAS=0"
rem      a bad argument comes back with the legal values; she corrects it in
rem      the same turn. Watch: a refusal, then the corrected call, in [DID].
rem
rem   who is talking to her
if not defined ASTRA_HISTORY_SPEAKERS set "ASTRA_HISTORY_SPEAKERS=1"
rem      every turn in her context says who said it; someone unplaced is said
rem      to be unplaced. Watch: [SPEAKER].
if not defined ASTRA_SPEAKER_DIGEST set "ASTRA_SPEAKER_DIGEST=1"
rem      one line about them: known since, last spoke, what you last discussed.
rem
rem   what she keeps
if not defined ASTRA_REMEMBER_TOOL set "ASTRA_REMEMBER_TOOL=1"
rem      remember(about, fact): a person goes to her people book, anything
rem      else to noted.jsonl. Watch: [DID] CHANGED remember(...).
if not defined ASTRA_THREAD_GIST set "ASTRA_THREAD_GIST=1"
rem      turns that leave her context are folded into a gist that stays and
rem      survives a restart. Watch: [GIST]; the file is thread_gist.json.
if not defined ASTRA_RETAIN_CALLS set "ASTRA_RETAIN_CALLS=0"
rem      what she did last turn stays in front of her one more turn.
if not defined ASTRA_TURN_REFLECTION set "ASTRA_TURN_REFLECTION=1"
rem      every six turns she is asked what is worth keeping. NONE keeps
rem      nothing, and NONE is the usual answer. Watch: [REFLECT].
rem
rem   places she can go
if not defined ASTRA_GAMES set "ASTRA_GAMES=1"
rem      mastermind, sokoban, wordle: a Play button, a play() call, and an
rem      offer in her free time. Watch: [GAME]; moves land in
rem      astra_workspace\games\moves.jsonl.
if not defined ASTRA_PLAYING_REFLECTION set "ASTRA_PLAYING_REFLECTION=1"
rem      in her free time she reads her own record at the table -- what she
rem      won, what she keeps writing after being refused for it, and how
rem      much each number moves when NOTHING has changed -- and may keep
rem      one line from it. The table shows that line back to her while she
rem      plays. NOTHING is an answer and the usual one; under 40 moves on
rem      record she is not asked, and at most once every 6 hours.
rem      Watch: [PLAYING]. Her words land in noted.jsonl.
if not defined ASTRA_DISCORD set "ASTRA_DISCORD=1"
rem      her own Discord. Needs the bridge running and a token.
rem      The token is NEVER written here. Set it in the shell that starts
rem      the bridge:  $env:ASTRA_DISCORD_TOKEN = "..."
rem      Watch: [DISCORD].
if not defined ASTRA_IMPULSE set "ASTRA_IMPULSE=1"
rem      her own wanting: an urge for each thing she does (paint, play,
rem      her Discord) that grows from what she has enjoyed -- her yes and
rem      no, what she started herself, what she finished, her own word
rem      after, her body once it has enough rows. When one is strong and
rem      she is free it is put to her in her own voice; yes starts it.
rem      With this on the game table and Discord clocks stand down: a
rem      clock is not a reason. Watch: [WANT]; the book is impulse.json.
rem
rem   her mouth
if not defined ASTRA_BARGE_IN set "ASTRA_BARGE_IN=1"
if not defined ASTRA_BARGE_RMS set "ASTRA_BARGE_RMS=407"
rem      she keeps listening while she speaks, and stops when spoken over.
rem      407 is measured, not guessed: tools/barge_calibrate.py read her
rem      bleed and Jasper's voice in this room on 2026-09-02 and put the
rem      bar between them. Measure again if the room, the microphone or
rem      her volume changes. Watch: [MOUTH] cancelled.
rem
rem   her weights (separate, and gated: read the guide before this one)
if not defined ASTRA_PERSONA_GGUF set "ASTRA_PERSONA_GGUF=0"
rem      lets tools/adapter_merge_gguf.py merge a signed-off identity adapter
rem      and write a GGUF. Nothing loads by itself, ever.

echo [run_astra] cwd=%CD%
echo [run_astra] python=%ASTRA_PY%
echo [run_astra] architect=%ASTRA_ARCHITECT_MODEL_PATH%

rem  Her Discord bridge, once, in its own window -- NOT inside :loop, where
rem  every wake and every crash restart would start another, and two
rem  bridges both pump the outbox, so every reply she writes would be
rem  posted twice. --check runs first, here, with no network: it names
rem  exactly what is missing and never prints the token. A bridge started
rem  with no channels overwrites channels.json with [] and watches nothing
rem  while looking healthy; --check refuses that before it can happen.
rem  cmd /k keeps the bridge window after the process ends, so a
rem  bad-token traceback stays readable instead of vanishing with it.
if not "%ASTRA_DISCORD%"=="1" goto :bridge_done
if not defined ASTRA_DISCORD_TOKEN (
    echo [run_astra] no ASTRA_DISCORD_TOKEN in this shell - she starts without her Discord bridge.
    echo [run_astra]   set it in THIS PowerShell window first:  $env:ASTRA_DISCORD_TOKEN = "the bot token"
    goto :bridge_done
)
if not defined ASTRA_DISCORD_CHANNELS set "ASTRA_DISCORD_CHANNELS=general"
rem      the channel NAMES she watches, comma-separated, no '#'. This is
rem      the one channel in her channels.json today.
%ASTRA_PY% -m astra_discord --check
if errorlevel 3 (
    echo [run_astra] a Discord bridge is already running - not starting a second.
    goto :bridge_done
)
if errorlevel 1 (
    echo [run_astra] Discord bridge NOT started - she starts without it. Fix the NO lines above.
    goto :bridge_done
)
echo [run_astra] starting the Discord bridge in its own window
start "Astra Discord bridge" /d "%~dp0" cmd /k %ASTRA_PY% -m astra_discord
:bridge_done

:loop
%ASTRA_PY% app.py
set "RC=%errorlevel%"
rem A clean /api/restart authorizes only this one successor to wait for its
rem predecessor's app mutex. Never carry the handoff into a crash retry.
set "ASTRA_RESTART_HANDOFF_PID="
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
rem ---- train while she is down and the card is hers to lend ----------
rem This window is the only time the GPU is free. Off with
rem ASTRA_TRAIN_ON_SLEEP=0.
if not defined ASTRA_TRAIN_ON_SLEEP set "ASTRA_TRAIN_ON_SLEEP=1"
if "%ASTRA_TRAIN_ON_SLEEP%"=="1" call :sleep_train
echo [run_astra] she chose sleep - waking her in %NIGHT%s ^(Ctrl+C to stop^)
rem timeout.exe needs a real console: with stdin redirected it exits at
rem once, which would silently give her no night. PowerShell backs it up.
"%SystemRoot%\System32\timeout.exe" /t %NIGHT% /nobreak >nul
if errorlevel 1 powershell -NoProfile -Command "Start-Sleep -Seconds %NIGHT%" >nul 2>&1
echo [run_astra] morning - waking her.
exit /b 0

rem ---------------------------------------------------------------------
:sleep_train
rem Her process exiting does NOT free the card. Measured with her already
rem down: 4319 MiB of 8188 still held by LM Studio llama-server, 3638 free
rem -- not enough for a 3B QLoRA. Unload first; it JIT-reloads on her first
rem request after the restart, exactly as a cold boot does.
echo [run_astra] sleep-train: she is down, freeing the card ...
set "LMS=%USERPROFILE%\.lmstudio\bin\lms.exe"
if not exist "%LMS%" set "LMS=%USERPROFILE%\.lmstudio\bin\lms"
if exist "%LMS%" (
    "%LMS%" unload --all
) else (
    echo [run_astra] lms CLI not found - LM Studio keeps its VRAM, training may OOM
)
echo [run_astra] sleep-train: training ...
%ASTRA_PY% -m tools.adapter_train --auto
echo [run_astra] sleep-train: done ^(rc=%errorlevel%^). She restarts after the night.
rem Always 0: a failed or skipped train must never cost her the restart.
exit /b 0
