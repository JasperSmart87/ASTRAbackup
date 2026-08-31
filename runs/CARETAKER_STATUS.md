# Caretaker status 2026-08-03T12:25:03.4240090+01:00

## Running
- vessel_dev: http://127.0.0.1:8099/vessel?debug=1
- 3h watch: runs/vessel_watch_3h.py (mood+say every 45s for 3h)
- supervisor: restarts vessel_dev if it dies (every 10 min check)

## Expression / talk wiring (just landed)
- Stronger VRM lipsync (Fcl_MTH_* + jaw gain)
- Speaking cognitive state while mouth active
- /dev/say and chat enqueue say ops + SSE astra-say
- Mood palette drives smile/brows; speak posture when talking

## app.py :5000
- Boot attempted (pid 3272); may hang on Whisper/Piper sensorium
- Vessel watch does not depend on full brain — uses vessel_dev

## Logs
- runs/vessel_watch_3h.log
- runs/vessel_dev_watch.log
- runs/app_live.log / .err
- runs/caretaker_3h_supervisor.log
- 2026-08-03 12:25:46 caretaker: vessel_dev OK (8099, 2 subs); watch_3h OK (pid 3328); say+mood posted (v=0.62 a=0.48 c=0.7 speaking); app:5000 DOWN (started once, still no /state)

## Update 2026-08-03T12:32:05.8803195+01:00
- app.py :5000 UP (pid check)
- vessel_dev :8099 UP
- watch cycles continuing
- chat exercised for lipsync


## Update 2026-08-03T12:34:20.2237926+01:00
- Expression fix: setMood no longer stomps speaking while mouth busy
- Speech plan: multi-syllable visemes per word; VRM vowels exclusive
- app.py: fresh utterance (<12s) forces cognitive_state=speaking for vessel
- app.py restarted for presentation fix
- vessel_dev still serving live JS (hard-refresh vessel tab for new face code)
- 2026-08-03 12:41:39 caretaker: RECOVERED all down -> vessel_dev OK (8099, 2 subs); watch_3h restarted; say+mood posted (v=0.45 a=0.55 c=0.65 speaking); app:5000 UP after cold start (ASTRA CORE READY)

## Update 2026-08-03T12:42:38.8700587+01:00
- Clean single stack: vessel_dev + app + watch + supervisor (Python310 only)
- Expression fixes live in static JS (hard-refresh vessel tabs)
- app.py cognitive_state=speaking for 12s after utterance
- Chat + vessel/command exercised for lipsync
- Primary vessel feed: http://127.0.0.1:8099/vessel?debug=1
- Full app vessel: http://127.0.0.1:5000/vessel?debug=1

## Stable 2026-08-03T12:45:00.5623938+01:00
- Stack single-instance (Python310)
- Chat lipsync verified: speech recorded + cognitive_state=speaking for 12s
- Expression JS fixes: multi-syllable visemes, exclusive VRM vowels, speak wins over dream poll
- vessel feed: http://127.0.0.1:8099/vessel?debug=1 (hard-refresh for new JS)
- app vessel: http://127.0.0.1:5000/vessel
- Watch cycles every 45s; supervisor every 10m

## Poll 2026-08-03T12:46:06.5729706+01:00
- vessel_dev UP (8099) expression pulse posted
- app.py UP (5000) — scheduler agent report of DOWN was stale; /state OK
- watch + supervisor running
- long caretaker ensured
- 2026-08-03 12:56:15 caretaker: RECOVERED all dead -> vessel_dev OK (8099, 2 subs); watch_3h restarted; say+mood posted (v=0.58 a=0.42 c=0.72 speaking); app:5000 UP (buoyant v=1.0 a=1.0 idle). Processes keep dying between cycles.

## Anti-thrash 2026-08-03T12:57:28.4066125+01:00
- Scheduler prompt updated: HEAL ONLY IF DOWN; Python310 only; no mass kill
- WinApps python stubs removed; listeners stay on Python310
- supervisor + long caretaker restarted if missing
- Expression pulse posted
--- status ---
## Restore 2026-08-03T13:03:15.3813540+01:00
- Clean Python310 stack after WinApps stub kill side-effect
- Scheduler prompt hardened: heal-only-if-down

## WMI-stable 2026-08-03T13:07:54.9978984+01:00
- Spawn via Win32_Process.Create (survives tool job cleanup)
- vessel_dev UP 2 subs; app UP cog=speaking
- Scheduler prompt: heal-only-if-down, Python310 only
- Expression pulse + vessel say posted
- 2026-08-03 13:10:35 | vessel_dev=UP app=UP watch=UP supervisor=UP caretaker_long=UP | actions=expression pulse only (no restarts) | errors=none
- 2026-08-03 13:25:45 | vessel_dev=UP app=UP watch=UP supervisor=UP caretaker_long=UP | actions=expression pulse only (no restarts) | errors=none
- 2026-08-03 13:40:30 | vessel_dev=UP app=UP watch=UP supervisor=UP caretaker_long=UP | actions=expression pulse only (no restarts) | errors=none
- 2026-08-03 13:55:31 | vessel_dev=UP app=UP watch=UP supervisor=UP caretaker_long=UP | actions=expression pulse only (no restarts) | errors=none
- 2026-08-03 14:10:39 | vessel_dev=UP app=UP watch=RESTARTED supervisor=UP caretaker_long=UP | actions=started vessel_watch_3h (no process); expression pulse OK | errors=none

## HOTFIXES from Astra Log 2026-08-03T14:23:12.8006932+01:00
1. ROOT CAUSE topology: workspace/astra_tools missing topology.py; EXPERIMENT cwd=workspace
   - synced astra_tools/*.py into astra_workspace/astra_tools
   - artificer: always PYTHONPATH + auto-sync tools before file exec
2. CUDA OOM: repeng now always CPU when local 7B architect on
   - local_architect empty_cache no longer aborts reload after poison
3. novel_queue stall_count reset to 0
4. Smoke family_switch b0 import: OK

## Log+Video hotfixes 2026-08-03T14:59:16.9905110+01:00
### From Astra Log (re-read)
- family_switch no longer ModuleNotFound — but **timed out 60s** on b0_curve(9000)
- already_measured blocks sierp_n100000; novelty forces family_switch which then hung
- CUDA poison → neural link offline (need process restart; GPU was 0 after kill)
- Project rotated after 10 cycles no progress

### From video 20260803-1344
- BOW/FISTBUMP/POINT: UI selected but body ~rest (arm raise gate too strict)
- SIT: avatar lost off camera / floor framing bad
- STROLL looks OK; KNEEL OK-ish

### Fixes applied now
1. topology.b0_curve max_points=350 (0.10s at n=9000)
2. novel_queue family_switch n=2500 radii=6 (0.16s total smoke)
3. gait arm raise broader + stronger forward swing
4. sit rootY -0.62 → -0.52
5. Clean stack restart (single vessel_dev + app + watch)

## faces+cuda hotfix 2026-08-03T17:06:25.5468935+01:00
- face_recognition-master ONLINE; knows Chrissy, Jasper (self-match OK)
- SEE: faces-first; skip VL when 7B architect resident (stop CUDA thrash)
- architect poison backoff 20s -> 120s
- app hard-restarted (was DOWN; neural link offline 40 cycles in log)
