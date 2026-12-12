<#
.SYNOPSIS
    One-click interactive Windows desktop runner for FlowPilot v3.2.5:
    1. Runs the full 79-suite --require-all interactive desktop release gate.
    2. Runs the live VB-Cable + isolated Notepad benchmark using the rebuilt
       dist\FlowPilot\FlowPilot.exe (v3.2.5) pinned deterministically to CABLE Output,
       paired against Wispr Flow (if running) or standalone.
#>
param(
    [switch]$SkipGate,
    [switch]$SkipBenchmark,
    [switch]$FlowPilotOnly,
    [int]$Limit = 10,
    [string]$Tag = "v323_vs_wispr_en10",
    [string]$WisprHotkey = "ctrl+win",
    [string]$WisprMode = "hold",
    [ValidateSet("base", "small", "large-v3-turbo", "parakeet-en")]
    [string]$FlowPilotModel = "base"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    throw "Virtualenv Python not found at $Py"
}

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "  FLOWPILOT v3.2.5 FINAL DESKTOP GATE & PAIRED BENCHMARK RUNNER" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan

# 1. Verify we are on the unlocked interactive Default desktop
$interactive = & $Py -X utf8 -c "import tests.notepad_harness as nh; print('YES' if nh.is_interactive_desktop() else 'NO')"
if ($interactive.Trim() -ne "YES") {
    throw "This script must run from your unlocked interactive Windows desktop PowerShell (detected interactive=$interactive)."
}

# Serialize desktop runs: running two instances concurrently kills FlowPilot.exe and steals Notepad focus.
$runnerMutex = New-Object System.Threading.Mutex($false, "Global\FlowPilot_DesktopGateAndBenchmarkRunner")
$mutexAcquired = $false
try {
    try {
        $mutexAcquired = $runnerMutex.WaitOne(0)
    } catch [System.Threading.AbandonedMutexException] {
        $mutexAcquired = $true
    }
    if (-not $mutexAcquired) {
        throw "Another instance of run_final_desktop_gate_and_benchmark.ps1 is already running. Phase A (gate) and Phase B (benchmark) must run sequentially in ONE terminal so they do not kill FlowPilot.exe or fight over Notepad focus."
    }

    # 2. Stop any stale running FlowPilot.exe (e.g., older v3.1.1) so hotkeys and mutexes stay clean
    $stale = Get-Process -Name "FlowPilot" -ErrorAction SilentlyContinue
    if ($stale) {
        Write-Host "Stopping existing FlowPilot process(es) so v3.2.5 tests/benchmarks run cleanly..." -ForegroundColor Yellow
        $stale | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 1
    }

    # 3. Phase A: Full interactive 79-suite --require-all gate
    if (-not $SkipGate) {
        Write-Host "`n[Phase A] Running repository consistency + full 79-suite --require-all interactive gate..." -ForegroundColor Green
        Write-Host "          Keep hands off mouse/keyboard until the gate finishes (~4 minutes)." -ForegroundColor Yellow
        & $Py -X utf8 scripts/check_repository_consistency.py
        if ($LASTEXITCODE -ne 0) { throw "Repository consistency check failed." }

        New-Item -ItemType Directory -Force -Path (Join-Path $RepoRoot "scratch") | Out-Null
        $GateLog = Join-Path $RepoRoot "scratch\v323_interactive_gate_latest.log"
        & $Py -X utf8 tests/run_all_tests.py --require-all 2>&1 | Tee-Object -FilePath $GateLog
        if ($LASTEXITCODE -ne 0) {
            Write-Host "`n[WARN] Interactive gate exited with code $LASTEXITCODE. Review $GateLog" -ForegroundColor Red
            exit $LASTEXITCODE
        }
        Write-Host "`n[Phase A] PASSED: Full interactive gate green! Log saved to $GateLog" -ForegroundColor Green
    }

    # 4. Phase B: Live VB-Cable + Notepad benchmark (FlowPilot v3.2.5 exe auto-pinned to CABLE Output)
    if (-not $SkipBenchmark) {
        $wisprRunning = [bool](Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match "Wispr" })
        $useWispr = (-not $FlowPilotOnly) -and $wisprRunning

        if ($useWispr) {
            Write-Host "`n[Phase B] Preparing paired FlowPilot v3.2.5 (exe) vs Wispr Flow benchmark ($Limit EN clips)..." -ForegroundColor Green
            Write-Host "          IMPORTANT: Confirm Wispr Flow's microphone is set to 'CABLE Output (VB-Audio Virtual Cable)'" -ForegroundColor Yellow
            Write-Host "          (and mute your physical mic if needed so room speech cannot leak in)." -ForegroundColor Yellow
            Write-Host "          Starting in 5 seconds - keep hands off mouse/keyboard..." -ForegroundColor Yellow
            Start-Sleep -Seconds 5

            & $Py -X utf8 benchmarks/run_paired_head_to_head.py `
                --tools flowpilot wispr_flow `
                --launch-flowpilot exe `
                --hotkey "flowpilot=f9" --mode "flowpilot=toggle" `
                --hotkey "wispr_flow=$WisprHotkey" --mode "wispr_flow=$WisprMode" `
                --manifest docs/evaluation/EN_HI_TA_ML_REAL_VOICE_MANIFEST.json `
                --languages en --limit $Limit --schedule abba --no-block-prompts --export-blind `
                --pre-play-delay-ms 350 --post-play-delay-ms 350 --timeout-sec 15 --settle-ms 400 --inter-trial-gap-sec 2.0 `
                --flowpilot-model $FlowPilotModel `
                --note "flowpilot=v3.2.5 packaged exe model $FlowPilotModel en (pinned CABLE Output)" `
                --note "wispr_flow=cloud connected en" `
                --tag $Tag
        } else {
            Write-Host "`n[Phase B] Running standalone FlowPilot v3.2.5 (exe) VB-Cable + Notepad benchmark ($Limit EN clips)..." -ForegroundColor Green
            if (-not $FlowPilotOnly) {
                Write-Host "          (Wispr Flow process not detected; run with Wispr Flow open later and merge with --analyze.)" -ForegroundColor Yellow
            }
            Start-Sleep -Seconds 3
            $fpTag = "${Tag}_flowpilot_only"
            & $Py -X utf8 benchmarks/run_paired_head_to_head.py `
                --tools flowpilot `
                --launch-flowpilot exe `
                --hotkey "flowpilot=f9" --mode "flowpilot=toggle" `
                --manifest docs/evaluation/EN_HI_TA_ML_REAL_VOICE_MANIFEST.json `
                --languages en --limit $Limit --schedule sequential --no-block-prompts `
                --pre-play-delay-ms 350 --post-play-delay-ms 350 --timeout-sec 15 --settle-ms 400 --inter-trial-gap-sec 2.0 `
                --flowpilot-model $FlowPilotModel `
                --note "flowpilot=v3.2.5 packaged exe model $FlowPilotModel en (pinned CABLE Output)" `
                --tag $fpTag
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Host "`n[WARN] Benchmark exited with code $LASTEXITCODE" -ForegroundColor Red
            exit $LASTEXITCODE
        }
    }
} finally {
    if ($mutexAcquired) {
        try { $runnerMutex.ReleaseMutex() } catch {}
    }
    $runnerMutex.Dispose()
}

Write-Host "`nALL DONE! Tell your assistant 'done check now' to inspect the gate log and paired scoreboard." -ForegroundColor Cyan
