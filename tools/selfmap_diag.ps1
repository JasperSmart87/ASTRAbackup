<#
 selfmap_diag.ps1 -- read-only check of her self-map pipeline (selfmap_r26, Wren, 3 Nov 2026). Runs once; no loop.
 Reads: self_map\debug.log (+ debug.1.log), self_map\evidence.jsonl, self_map\episodes.jsonl (last lines only),
        the selfmap switch names below (User env, one at a time, value only), GET :5000/vessel/settings (read-only)
        and GET :8089/health (her own model server, read-only).
 Never: writes anything, calls port 1234, lists environment variables, opens runtime.json.
 Per stage: lines in the last -Minutes, last seen (GMT), last error, and PASS / STALL / ERROR / OFF.
   PASS  = lines in the window and no error in the window
   STALL = switch on but no line in the window (event stages only fire when the event happens -- see "needs")
   ERROR = an [SM error] for that stage in the window
   OFF   = its switch is not "1"
 Usage:  powershell -NoProfile -ExecutionPolicy Bypass -File C:\Astra\ASTRA-main\tools\selfmap_diag.ps1 [-Minutes 15]
#>
param([string]$Root = 'C:\Astra\ASTRA-main', [int]$Minutes = 15, [int]$Tail = 20000)
$ErrorActionPreference = 'Continue'
$sm = Join-Path $Root 'self_map'
$nowU = [DateTime]::UtcNow
$since = $nowU.AddMinutes(-$Minutes)
function Gmt([object]$d) { if ($d -eq $null) { 'never' } else { ([DateTime]$d).ToString('yyyy-MM-dd HH:mm:ss') + ' GMT' } }
function Read-Shared([string]$p, [int]$max) {
  # FileShare.ReadWrite so the app can keep appending while this reads; only the last $max lines are kept
  if (-not (Test-Path -LiteralPath $p)) { return @() }
  try {
    $fs = New-Object IO.FileStream($p, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]'ReadWrite, Delete')
    $sr = New-Object IO.StreamReader($fs, [Text.Encoding]::UTF8)
    $all = $sr.ReadToEnd(); $sr.Close(); $fs.Close()
    $ls = $all -split "`r?`n" | Where-Object { $_ -ne '' }
    if ($ls.Count -gt $max) { $ls = $ls[($ls.Count - $max)..($ls.Count - 1)] }
    return ,$ls
  } catch { Write-Host "  (could not read $p : $($_.Exception.GetType().Name))"; return @() }
}
function SwitchVal([string]$name) {
  $v = [Environment]::GetEnvironmentVariable($name, 'User')
  if ($v -eq $null) { return '(not set)' }
  if ($v.Length -le 3) { return $v }
  return '(set, not "1")'
}

"=== selfmap_diag  $(Gmt $nowU)  window: last $Minutes min  root: $Root"
"--- switches (User env, one at a time; on = exactly 1)"
$names = @('ASTRA_SELF_MAP_DEBUG', 'ASTRA_NO_LMSTUDIO', 'ASTRA_VISION_NO_1234', 'ASTRA_SELF_MAP_LOG', 'ASTRA_SELF_EPISODES',
  'ASTRA_MIRROR_VISION_SERVER', 'ASTRA_MIRROR_CONTINGENCY', 'ASTRA_SELF_MAP_FACTS', 'ASTRA_LEARNING_PROGRESS_FACTS',
  'ASTRA_TOUCH_PREDICT', 'ASTRA_SIGHT_PREDICT', 'ASTRA_OWN_VOICE_TAG', 'ASTRA_EFFECT_MODEL', 'ASTRA_TOOL_REACH',
  'ASTRA_SLEEP_BODY_FIT', 'ASTRA_R25_PAGE_FLAGS', 'ASTRA_MIRROR_PAD_LOOK', 'ASTRA_MIRROR_EYES_RENDER', 'ASTRA_MIRROR_POSE')
$sw = @{}
foreach ($n in $names) { $sw[$n] = SwitchVal $n; "  {0,-32} {1}" -f $n, $sw[$n] }
function IsOn([string[]]$ns) { foreach ($n in $ns) { if ($sw[$n] -eq '1') { return $true } }; return $false }

"--- server (read-only GETs)"
$pageFlags = $null
try {
  $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5000/vessel/settings' -TimeoutSec 5
  $j = $r.Content | ConvertFrom-Json
  $pageFlags = $j.flags
  "  :5000 /vessel/settings  HTTP $($r.StatusCode)"
  $fl = @('self_map_debug', 'self_map_log', 'mirror_contingency', 'touch_predict', 'tool_reach', 'r25_page_flags', 'mirror_pose')
  "  page flags as the running server sees them: " + (($fl | ForEach-Object { "$_=" + $(if ($pageFlags.PSObject.Properties[$_]) { $pageFlags.$_ } else { 'absent' }) }) -join '  ')
} catch { "  :5000 /vessel/settings  DOWN or error: $($_.Exception.GetType().Name)" }
try {
  $h = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8089/health' -TimeoutSec 5
  "  :8089 /health  HTTP $($h.StatusCode)  $($h.Content.Substring(0, [Math]::Min(60, $h.Content.Length)))"
} catch { "  :8089 /health  DOWN or error: $($_.Exception.GetType().Name)" }

"--- debug.log"
$dl = Join-Path $sm 'debug.log'
$lines = @()
$d1 = Join-Path $sm 'debug.1.log'
if (Test-Path -LiteralPath $d1) { $lines += Read-Shared $d1 $Tail }
$lines += Read-Shared $dl $Tail
if (Test-Path -LiteralPath $dl) { "  $dl  $([Math]::Round((Get-Item -LiteralPath $dl).Length / 1KB)) KB, $($lines.Count) lines read" } else { "  $dl  not there yet (nothing written: debug off, or the app has not run with it)" }
$rx = '^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.\d{3} GMT (page )?\[SM ([^\]]+)\] ?(.*)$'
$cnt = @{}; $pcnt = @{}; $last = @{}; $err = @{}; $errAt = @{}
foreach ($l in $lines) {
  if ($l -notmatch $rx) { continue }
  $t = [DateTime]::ParseExact($Matches[1], 'yyyy-MM-dd HH:mm:ss', [Globalization.CultureInfo]::InvariantCulture)
  $tag = $Matches[3]; $isPage = [bool]$Matches[2]; $msg = $Matches[4]
  if ($tag -eq 'error') {
    if ($msg -match '^stage=(.+?) where=(.+)$') { $st = $Matches[1]; $err[$st] = "where=" + $Matches[2]; $errAt[$st] = $t }
    if ($isPage -and $msg -match '^([^:]+): (.*)$') { $st = $Matches[1]; $err[$st] = 'page: ' + $Matches[2]; $errAt[$st] = $t }
    continue
  }
  $last[$tag] = $t
  if ($t -ge $since) { if ($isPage) { $pcnt[$tag] = 1 + [int]$pcnt[$tag] } else { $cnt[$tag] = 1 + [int]$cnt[$tag] } }
}
$stages = @(
  @('page->server', @('ASTRA_SELF_MAP_LOG', 'ASTRA_SELF_MAP_DEBUG'), 'a body report from an open body page'),
  @('evidence', @('ASTRA_SELF_MAP_LOG'), 'body reports with self-map rows'),
  @('episode open', @('ASTRA_SELF_EPISODES'), 'a body command'),
  @('episode close', @('ASTRA_SELF_EPISODES'), 'a body command finishing'),
  @('mirror vision req', @('ASTRA_MIRROR_VISION_SERVER'), 'a mirror look where local vision gave no words'),
  @('mirror vision resp', @('ASTRA_MIRROR_VISION_SERVER'), 'an answer to a mirror vision request'),
  @('mirror vision empty', @('ASTRA_MIRROR_VISION_SERVER'), 'an empty answer (only on trouble)'),
  @('mirror vision err', @('ASTRA_MIRROR_VISION_SERVER'), 'a failed request (only on trouble)'),
  @('contingency', @('ASTRA_MIRROR_CONTINGENCY'), 'her looking into the mirror while moving'),
  @('facts emitted', @('ASTRA_SELF_MAP_FACTS', 'ASTRA_LEARNING_PROGRESS_FACTS'), 'a mind beat / place block'),
  @('progress', @('ASTRA_LEARNING_PROGRESS_FACTS'), 'an hour of self-map rows'),
  @('touch pred', @('ASTRA_TOUCH_PREDICT'), 'a touch on her body'),
  @('sight pred', @('ASTRA_SIGHT_PREDICT'), 'a turn of her head/body with sight on'),
  @('own voice', @('ASTRA_OWN_VOICE_TAG'), 'words heard by the mic'),
  @('effect model', @('ASTRA_EFFECT_MODEL'), 'a body command (predict) or a fit'),
  @('tool reach', @('ASTRA_TOOL_REACH'), 'her holding a tool and reaching'),
  @('sleep fit', @('ASTRA_SLEEP_BODY_FIT'), 'a check every 10 min; a fit after a sleep'),
  @('vision guard 1234', @('ASTRA_VISION_NO_1234'), 'only when something tries vision on :1234 (silence is good)'),
  @('lmstudio guard 1234', @('ASTRA_NO_LMSTUDIO'), 'the install line at boot; refusals only if something tries :1234')
)
"--- stages (count = server lines / page lines in the last $Minutes min)"
"  {0,-20} {1,-6} {2,9} {3,-24} {4}" -f 'stage', 'status', 'srv/page', 'last seen', 'last error / needs'
foreach ($s in $stages) {
  $tag = $s[0]; $n = [int]$cnt[$tag]; $p = [int]$pcnt[$tag]
  $e = if ($err.ContainsKey($tag)) { "$($err[$tag]) at $(Gmt $errAt[$tag])" } else { '' }
  if (-not (IsOn $s[1])) { $st = 'OFF' }
  elseif ($errAt.ContainsKey($tag) -and $errAt[$tag] -ge $since) { $st = 'ERROR' }
  elseif (($n + $p) -gt 0) { $st = 'PASS' }
  else { $st = 'STALL' }
  $note = if ($e) { $e } elseif ($st -eq 'STALL') { "needs: $($s[2])" } else { '' }
  "  {0,-20} {1,-6} {2,9} {3,-24} {4}" -f $tag, $st, "$n/$p", (Gmt $last[$tag]), $note
}
$other = @($err.Keys | Where-Object { $k = $_; -not ($stages | Where-Object { $_[0] -eq $k }) })
foreach ($k in $other) { "  error under another stage name: $k  $($err[$k]) at $(Gmt $errAt[$k])" }

"--- evidence.jsonl / episodes.jsonl (last lines only)"
$ev = Read-Shared (Join-Path $sm 'evidence.jsonl') 5000
$by = @{}; $evLast = $null; $evN = 0
$epoch = New-Object DateTime 1970, 1, 1, 0, 0, 0, ([DateTimeKind]::Utc)
foreach ($l in $ev) {
  if ($l -match '"t":\s*([0-9.]+)') { $t = $epoch.AddSeconds([double]$Matches[1]); if ($evLast -eq $null -or $t -gt $evLast) { $evLast = $t } } else { continue }
  if ($t -ge $since) { $evN++; if ($l -match '"stream":\s*"([^"]+)"') { $by[$Matches[1]] = 1 + [int]$by[$Matches[1]] } }
}
"  evidence rows in window: $evN   last row: $(Gmt $evLast)   by stream: " + (($by.Keys | Sort-Object | ForEach-Object { "$_=$($by[$_])" }) -join ' ')
$ep = Read-Shared (Join-Path $sm 'episodes.jsonl') 2000
$epN = 0; $epLast = $null; $epWord = ''
foreach ($l in $ep) {
  if ($l -notmatch '"kind":\s*"episode"') { continue }
  if ($l -match '"t0":\s*([0-9.]+)') { $t = $epoch.AddSeconds([double]$Matches[1]) } else { continue }
  if ($t -ge $since) { $epN++ }
  if ($epLast -eq $null -or $t -gt $epLast) { $epLast = $t; if ($l -match '"outcome_word":\s*"([^"]*)"') { $epWord = $Matches[1] } }
}
"  episodes in window: $epN   last episode: $(Gmt $epLast)  outcome: $epWord   (total lines read: $($ep.Count))"
"=== done (read-only; nothing written)"
