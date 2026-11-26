# Builds DesignerIconsAgent.jar (needs a JDK 11+) and DesignerIcons.exe
# (uses the .NET Framework compiler that ships with Windows).
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$bin = Join-Path $root 'bin'
New-Item -ItemType Directory -Force $bin | Out-Null

# ---- find a JDK (javac + jdk.attach); override with $env:DESIGNERICONS_JDK
$homes = @($env:DESIGNERICONS_JDK, $env:JAVA_HOME) + @(Get-Command javac -ErrorAction SilentlyContinue | ForEach-Object { Split-Path (Split-Path $_.Source) })
$jdk = $homes | Where-Object { $_ -and (Test-Path (Join-Path $_ 'bin\javac.exe')) } | Select-Object -First 1
if (-not $jdk) { throw 'No JDK found. Install a JDK 11+ or set DESIGNERICONS_JDK to its folder.' }
Write-Host "JDK: $jdk"

# ---- agent jar
$classes = Join-Path $env:TEMP 'designericons-classes'
Remove-Item $classes -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $classes | Out-Null
$sources = Get-ChildItem (Join-Path $root 'agent') -Recurse -Filter *.java | ForEach-Object { $_.FullName }
& (Join-Path $jdk 'bin\javac.exe') --release 11 -d $classes $sources
if ($LASTEXITCODE -ne 0) { throw "javac failed ($LASTEXITCODE)" }
$jar = Join-Path $bin 'DesignerIconsAgent.jar'
$tmpJar = Join-Path $env:TEMP 'DesignerIconsAgent.jar'
Remove-Item $tmpJar -Force -ErrorAction SilentlyContinue
& (Join-Path $jdk 'bin\jar.exe') --create --file $tmpJar --manifest (Join-Path $root 'agent\MANIFEST.MF') -C $classes .
if ($LASTEXITCODE -ne 0) { throw "jar failed ($LASTEXITCODE)" }
try { Copy-Item $tmpJar $jar -Force }
catch {
    # A Designer that loaded this exact file keeps it open; move it aside (allowed) and replace it.
    $aside = Join-Path $bin ("DesignerIconsAgent.locked-{0}.jar" -f (Get-Date -Format yyyyMMddHHmmss))
    Move-Item $jar $aside -Force
    Copy-Item $tmpJar $jar -Force
}
Get-ChildItem $bin -Filter 'DesignerIconsAgent.locked-*.jar' | ForEach-Object { Remove-Item $_.FullName -ErrorAction SilentlyContinue }
Set-Content -Path (Join-Path $bin 'jdk-path.txt') -Value $jdk -Encoding ascii
Write-Host "Built $jar"

# ---- tray helper
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $csc)) { throw "csc.exe not found at $csc" }
$out = Join-Path $bin 'DesignerIcons.exe'
& $csc /nologo /target:winexe /optimize+ /platform:anycpu "/out:$out" `
    /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll (Join-Path $root 'src\*.cs')
if ($LASTEXITCODE -ne 0) { throw "csc failed ($LASTEXITCODE)" }
Write-Host "Built $out"
