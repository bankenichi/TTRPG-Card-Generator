# Helpers for the Android side of the parity check. Dot-source: . tools\parity\android.ps1
# Set $env:TTRPG_ANDROID_REPO to the Android repository first.
$script:Adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
$script:AndroidRepo = $env:TTRPG_ANDROID_REPO
$script:Package = 'ttrpg.card.generator'

function Build-App {
    $env:JAVA_HOME = 'C:\Program Files\Android\jbr-21'
    Push-Location $script:AndroidRepo
    try { cmd /c ".\gradlew.bat assembleDebug assembleDebugAndroidTest --console=plain -q 2>&1" | Select-Object -Last 25 }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'build failed' }
}

function Install-App {
    $apk = Join-Path $script:AndroidRepo 'app\build\outputs\apk'
    & $script:Adb install -r -t "$apk\debug\app-debug.apk" | Select-Object -Last 1
    & $script:Adb install -r -t "$apk\androidTest\debug\app-debug-androidTest.apk" | Select-Object -Last 1
}

function Invoke-AppTest([string]$Class, [string[]]$Extra = @()) {
    & $script:Adb shell am instrument -w -e class "ttrpg.card.generator.$Class" @Extra "$script:Package.test/androidx.test.runner.AndroidJUnitRunner"
}

# Copy a file out of the app's private storage (debug build).
function Get-AppFile([string]$Path, [string]$Destination) {
    $parent = Split-Path -Parent $Destination
    if ($parent) { New-Item -ItemType Directory -Force $parent | Out-Null }
    cmd /c "`"$script:Adb`" exec-out run-as $script:Package cat `"files/$Path`" > `"$Destination`""
}

function Get-AppListing([string]$Path = '') { & $script:Adb shell "run-as $script:Package ls -la files/$Path" }

# Run page.html + script.js in the app's export WebView; returns the script's JSON answer. -Print also writes page.pdf.
function Invoke-SheetProbe([string]$Page, [string]$Script, [string]$OutDir, [switch]$Print) {
    New-Item -ItemType Directory -Force $OutDir | Out-Null
    & $script:Adb push $Page /data/local/tmp/probe-page.html | Out-Null
    & $script:Adb push $Script /data/local/tmp/probe-script.js | Out-Null
    & $script:Adb shell "run-as $script:Package sh -c 'mkdir -p files/probe && rm -f files/probe/* && cp /data/local/tmp/probe-page.html files/probe/page.html && cp /data/local/tmp/probe-script.js files/probe/script.js'"
    $extra = @('-e','probe','true'); if ($Print) { $extra += @('-e','print','true') }
    Invoke-AppTest 'SheetProbeTest' $extra | Select-Object -Last 4 | Out-Host
    Get-AppFile 'probe/result.json' (Join-Path $OutDir 'android-result.json')
    if ($Print) { Get-AppFile 'probe/page.pdf' (Join-Path $OutDir 'android-page.pdf') }
}

# Pull the deck, the finished PDF, the fitted layouts and the run report of the last export into a folder.
function Get-AndroidRun([string]$OutDir) {
    Remove-Item -Recurse -Force $OutDir -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force "$OutDir\sheets", "$OutDir\layouts" | Out-Null
    cmd /c "`"$script:Adb`" exec-out run-as $script:Package sh -c `"cd files && tar cf - Custom_Deck_Cards_sheet_*.html Custom_Deck_Cards.manifest.json exports export-evidence srd-export-run.json`" > `"$OutDir\files.tar`""
    tar -xf "$OutDir\files.tar" -C $OutDir; Remove-Item "$OutDir\files.tar"
    Move-Item "$OutDir\Custom_Deck_Cards_sheet_*.html" "$OutDir\sheets\"
    Move-Item "$OutDir\export-evidence\*" "$OutDir\layouts\"; Remove-Item "$OutDir\export-evidence"
    Move-Item (Get-ChildItem "$OutDir\exports\Custom_Deck_Cards_*.pdf")[0].FullName "$OutDir\cards.pdf"
}
