# Runs publish_guard_sim.py: build.py --publish guards with real git in a temp clone, gh stubbed.
$D = Join-Path $env:TEMP "lookhere-guardsim"
$A = Split-Path (Split-Path $PSScriptRoot)
New-Item -ItemType Directory -Force $D | Out-Null
Set-Location $D
& python -I (Join-Path $PSScriptRoot "publish_guard_sim.py") $A $D
