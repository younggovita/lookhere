# Runs publish_sim.py: build.publish() with gh/git stubbed (no network, no releases touched).
# Copies build.py, paths.py, release.json into %TEMP%\lookhere-pubsim and fakes the dist files.
$D = Join-Path $env:TEMP "lookhere-pubsim"
$A = Split-Path (Split-Path $PSScriptRoot)
if (Test-Path "$D\app") { Remove-Item -Recurse -Force "$D\app" }
New-Item -ItemType Directory -Force "$D\app\dist" | Out-Null
Copy-Item "$A\build.py","$A\paths.py","$A\release.json" "$D\app\"
foreach ($n in @("Lookhere-Setup-1.0.1.exe", "Lookhere-1.0.1-mac.dmg", "Lookhere-1.0.0-mac.dmg")) {
    Set-Content -Encoding utf8 (Join-Path "$D\app\dist" $n) "x"
}
Set-Location $D
& python -I (Join-Path $PSScriptRoot "publish_sim.py") "$D\app"
