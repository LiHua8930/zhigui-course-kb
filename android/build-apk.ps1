# Build the ZhiGui Android APK (no Android Studio / Gradle required).
# Usage: powershell -ExecutionPolicy Bypass -File android\build-apk.ps1
#
# Requires: JDK 17+ and Android SDK (platforms;android-34, build-tools;34.0.0).
# SDK root can be set via ANDROID_SDK_ROOT; default %LOCALAPPDATA%\Android\Sdk.

$ErrorActionPreference = 'Stop'

$Android = $PSScriptRoot
if (-not $Android) { $Android = Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $Android) { $Android = Join-Path (Get-Location).Path 'android' }
$Root = Split-Path -Parent $Android
Write-Host "Android project dir: $Android"

function Find-JavaHome {
    if ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME 'bin\javac.exe'))) { return $env:JAVA_HOME }
    $candidates = @(
        'C:\Program Files\Android\openjdk\jdk-21.0.8',
        'C:\Program Files\Android\openjdk\jdk-17.0.0',
        (Get-ChildItem 'C:\Program Files\Android\openjdk' -Directory -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName),
        (Get-ChildItem 'C:\Program Files\Java' -Directory -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName)
    ) | Where-Object { $_ -and (Test-Path (Join-Path $_ 'bin\javac.exe')) }
    if (-not $candidates) { throw 'JDK not found; please set JAVA_HOME.' }
    return $candidates[0]
}

$JavaHome = Find-JavaHome
$env:JAVA_HOME = $JavaHome
$env:Path = (Join-Path $JavaHome 'bin') + ';' + $env:Path

$SdkRoot = if ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT } else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
$BuildTools = Join-Path $SdkRoot 'build-tools\34.0.0'
$AndroidJar = Join-Path $SdkRoot 'platforms\android-34\android.jar'
foreach ($p in @($BuildTools, $AndroidJar)) {
    if (-not (Test-Path $p)) { throw "Missing Android SDK component: $p" }
}

$VersionCode = 2
$VersionName = '1.0.1'

$Build = Join-Path $Android 'build'
$Gen = Join-Path $Build 'gen'
$Classes = Join-Path $Build 'classes'
$Dex = Join-Path $Build 'dex'
Remove-Item $Build -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Gen, $Classes, $Dex | Out-Null

$ResDir = Join-Path $Android 'res'
if (-not (Test-Path $ResDir)) { throw "Android resources not found: $ResDir" }

# Offline page bundled as an asset, built from the static mobile site.
$AssetHtml = Join-Path $Root 'zhigui-mobile\index.html'
if (-not (Test-Path $AssetHtml)) { throw "Offline page not found: $AssetHtml" }

$aapt2 = Join-Path $BuildTools 'aapt2.exe'
$d8 = Join-Path $BuildTools 'd8.bat'
$zipalign = Join-Path $BuildTools 'zipalign.exe'
$apksigner = Join-Path $BuildTools 'apksigner.bat'
$javac = Join-Path $JavaHome 'bin\javac.exe'
$keytool = Join-Path $JavaHome 'bin\keytool.exe'

$ResZip = Join-Path $Build 'res.zip'
$BaseApk = Join-Path $Build 'base.apk'
$Unsigned = Join-Path $Build 'unsigned.apk'
$Aligned = Join-Path $Build 'aligned.apk'
$OutApk = Join-Path $Android 'zhigui.apk'

Write-Host '[1/7] aapt2 compile resources'
& $aapt2 compile --dir $ResDir -o $ResZip
if ($LASTEXITCODE -ne 0) { throw 'aapt2 compile failed' }

Write-Host '[2/7] aapt2 link'
& $aapt2 link -o $BaseApk -I $AndroidJar --manifest (Join-Path $Android 'AndroidManifest.xml') `
    $ResZip --java $Gen --min-sdk-version 24 --target-sdk-version 34 `
    --version-code $VersionCode --version-name $VersionName
if ($LASTEXITCODE -ne 0) { throw 'aapt2 link failed' }

Write-Host '[3/7] javac'
$JavaSources = @(
    (Join-Path $Android 'src\com\zhigui\kb\MainActivity.java'),
    (Join-Path $Gen 'com\zhigui\kb\R.java')
) | Where-Object { Test-Path $_ }
& $javac -source 8 -target 8 -bootclasspath $AndroidJar -encoding UTF-8 -Xlint:-options -d $Classes @JavaSources
if ($LASTEXITCODE -ne 0) { throw 'javac failed' }

Write-Host '[4/7] d8'
$ClassFiles = Get-ChildItem -Path $Classes -Recurse -Filter *.class | Select-Object -ExpandProperty FullName
if (-not $ClassFiles) { throw 'no .class files produced' }
& $d8 --release --min-api 24 --lib $AndroidJar --output $Dex @ClassFiles
if ($LASTEXITCODE -ne 0) { throw 'd8 failed' }

Write-Host '[5/7] pack assets and classes.dex'
Copy-Item $BaseApk $Unsigned -Force
$mergePy = @'
import sys, zipfile
apk = sys.argv[1]
pairs = sys.argv[2:]
with zipfile.ZipFile(apk, "a", zipfile.ZIP_DEFLATED) as z:
    for i in range(0, len(pairs), 2):
        z.write(pairs[i], pairs[i + 1])
'@
$mergePy | & (Join-Path $Root '.venv\Scripts\python.exe') - $Unsigned `
    $AssetHtml 'assets/index.html' `
    (Join-Path $Dex 'classes.dex') 'classes.dex'
if ($LASTEXITCODE -ne 0) { throw 'pack assets/classes.dex failed' }

Write-Host '[6/7] zipalign'
& $zipalign -p -f 4 $Unsigned $Aligned
if ($LASTEXITCODE -ne 0) { throw 'zipalign failed' }

Write-Host '[7/7] sign'
$Keystore = Join-Path $Android 'keystore\zhigui.keystore'
if (-not (Test-Path $Keystore)) {
    New-Item -ItemType Directory -Force -Path (Split-Path $Keystore) | Out-Null
    & $keytool -genkeypair -v -keystore $Keystore -alias zhigui -keyalg RSA -keysize 2048 `
        -validity 10000 -storepass zhigui2024 -keypass zhigui2024 `
        -dname 'CN=ZhiGui, OU=Dev, O=ZhiGui, L=Guangzhou, ST=Guangdong, C=CN'
}
& $apksigner sign --ks $Keystore --ks-key-alias zhigui --ks-pass pass:zhigui2024 `
    --key-pass pass:zhigui2024 --min-sdk-version 24 `
    --v1-signing-enabled true --v2-signing-enabled true --v3-signing-enabled true `
    --out $OutApk $Aligned
if ($LASTEXITCODE -ne 0) { throw 'apksigner failed' }

& $apksigner verify --verbose $OutApk
Write-Host "APK built: $OutApk"
