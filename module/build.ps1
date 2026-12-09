# Builds the module with the portable JDK 17 + Gradle in .tools (see README).
# Usage: .\build.ps1            -> build\Designer-Tools.modl (signed if signing is configured, else .unsigned.modl)
#        .\build.ps1 <tasks>    -> run other Gradle tasks, e.g. .\build.ps1 clean build
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$jdk = Get-ChildItem "$here\.tools" -Directory -Filter "jdk-17*" | Select-Object -First 1
$gradle = Get-ChildItem "$here\.tools" -Directory -Filter "gradle-*" | Select-Object -First 1
if (-not $jdk -or -not $gradle) { throw "Missing .tools\jdk-17* or .tools\gradle-*; see README." }
$env:JAVA_HOME = $jdk.FullName
# clean: after a version bump, the old jars would otherwise clash with the new ones in the .modl
$tasks = if ($args.Count) { $args } else { @("clean", "build") }
$extra = @()
if (Test-Path "$here\gradle-local.properties") {
    Get-Content "$here\gradle-local.properties" | Where-Object { $_ -match "^\s*[^#].*=" } | ForEach-Object { $extra += "-P$($_.Trim())" }
}
& "$($gradle.FullName)\bin\gradle.bat" -p $here "-Dorg.gradle.java.installations.paths=$($jdk.FullName)" @extra @tasks
exit $LASTEXITCODE
