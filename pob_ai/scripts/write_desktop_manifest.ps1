# Local builds and CI publish one manifest next to the already signed installer.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$InstallerPath,
    [Parameter(Mandatory)][string]$Version,
    [string]$PublicBaseUrl = "https://pobagent.com/desktop/releases",
    [string]$Notes = "",
    [string]$PubDate = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
)

$ErrorActionPreference = "Stop"
$installer = Get-Item -LiteralPath $InstallerPath
$signature = (Get-Content -Raw -Encoding UTF8 -LiteralPath "$($installer.FullName).sig").Trim()
$sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $installer.FullName).Hash.ToLowerInvariant()

# Version-specific copy keeps last release's translations out of a new build.
$notesPath = Join-Path $PSScriptRoot "../desktop/release-notes/$Version.json"
$translations = [ordered]@{}
if (Test-Path -LiteralPath $notesPath) {
    $source = Get-Content -Raw -Encoding UTF8 -LiteralPath $notesPath | ConvertFrom-Json
    foreach ($lang in "ko", "en", "ja") {
        $text = $source.$lang
        if ($null -eq $text) { continue }
        if ($text -isnot [string] -or -not $text.Trim()) {
            throw "Expected non-empty text for $lang in $notesPath"
        }
        $translations[$lang] = $text.Trim()
    }
    if (-not $translations.Count) { throw "No supported translations in $notesPath" }
}

# -Notes still controls the in-app updater and the web fallback.
if (-not $Notes.Trim()) {
    $Notes = if ($translations.Count) { $translations[0] } else { "POB AGENT for Windows v$Version" }
}
$manifest = [ordered]@{
    version = $Version
    notes = $Notes
    pub_date = $PubDate
    platforms = [ordered]@{
        "windows-x86_64" = [ordered]@{
            url = "$($PublicBaseUrl.TrimEnd('/'))/$($installer.Name)"
            signature = $signature
        }
    }
}
if ($translations.Count) { $manifest["notes_i18n"] = $translations }

$utf8 = [System.Text.UTF8Encoding]::new($false)
$outputDir = $installer.DirectoryName
[System.IO.File]::WriteAllText(
    (Join-Path $outputDir "SHA256SUMS.txt"), "$sha256  $($installer.Name)`n", $utf8
)
[System.IO.File]::WriteAllText(
    (Join-Path $outputDir "latest.json"), ($manifest | ConvertTo-Json -Depth 5) + "`n", $utf8
)
$sha256
