# Windows NSIS 설치 패키지 빌드 + Ed25519 서명 + latest.json 매니페스트 생성(+ 선택적 운영 업로드) 스크립트
[CmdletBinding()]
param(
    [string]$SigningKeyPath = (Join-Path $HOME ".pob-agent-signing\pob-agent-updater.key"),
    [string]$SigningKeyPassword = "",
    [string]$PublicBaseUrl = "https://pobagent.com/desktop/releases",
    # 앱 내 공지와 웹 기본 문구. 번역은 desktop/release-notes/<버전>.json에 작성한다.
    [string]$Notes = "",
    [string]$OutputDir = "",
    [switch]$UploadToProd,
    [string]$HostTarget = "ubuntu@129.225.189.132",
    [string]$SshKey = (Join-Path $HOME ".ssh\oci_pob_agent"),
    [string]$RemoteAppDir = "/srv/pob-agent"
)

$ErrorActionPreference = "Stop"

$repoRoot = (git rev-parse --show-toplevel).Trim()
if (-not $repoRoot) {
    throw "Git 저장소 루트를 찾을 수 없습니다."
}

$desktopDir = Join-Path $repoRoot "pob_ai\desktop"
$tauriConfPath = Join-Path $desktopDir "src-tauri\tauri.conf.json"
$tauriConf = Get-Content -Raw -Encoding UTF8 $tauriConfPath | ConvertFrom-Json
$version = [string]$tauriConf.version
if (-not $version) {
    throw "tauri.conf.json에서 version을 찾을 수 없습니다."
}

if (-not (Test-Path $SigningKeyPath)) {
    throw "Ed25519 서명 개인키를 찾을 수 없습니다: $SigningKeyPath`n먼저 npx tauri signer generate로 키쌍을 생성하세요."
}

if (-not $OutputDir) {
    $OutputDir = Join-Path $repoRoot "pob_ai\out\desktop_releases\v$version"
}
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

Write-Host "[1/3] Tauri NSIS 설치 패키지 + Ed25519 서명 빌드 시작 (v$version)..." -ForegroundColor Cyan
$prevSigningKey = $env:TAURI_SIGNING_PRIVATE_KEY
$prevSigningPass = $env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD
$env:TAURI_SIGNING_PRIVATE_KEY = $SigningKeyPath
$env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD = $SigningKeyPassword

Push-Location $desktopDir
try {
    npx tauri build --bundles nsis --ci
    if ($LASTEXITCODE -ne 0) {
        throw "npx tauri build 실패 (exit=$LASTEXITCODE)"
    }
} finally {
    if ($null -eq $prevSigningKey) {
        Remove-Item Env:\TAURI_SIGNING_PRIVATE_KEY -ErrorAction SilentlyContinue
    } else {
        $env:TAURI_SIGNING_PRIVATE_KEY = $prevSigningKey
    }
    if ($null -eq $prevSigningPass) {
        Remove-Item Env:\TAURI_SIGNING_PRIVATE_KEY_PASSWORD -ErrorAction SilentlyContinue
    } else {
        $env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD = $prevSigningPass
    }
    Pop-Location
}

$nsisDir = Join-Path $desktopDir "src-tauri\target\release\bundle\nsis"
$installer = Get-ChildItem -Path $nsisDir -Filter "*_${version}_*-setup.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $installer) {
    throw "생성된 NSIS 설치 파일을 찾을 수 없습니다: $nsisDir"
}

$sigFile = "$($installer.FullName).sig"
if (-not (Test-Path $sigFile)) {
    throw "Ed25519 서명 파일(.sig)이 생성되지 않았습니다: $sigFile"
}

# URL 안전 파일명(공백 -> 하이픈)으로 복사해 웹/CDN 캐시 호환성을 보장한다.
$safeName = $installer.Name -replace '\s+', '-'
$outInstaller = Join-Path $OutputDir $safeName
$outSig = Join-Path $OutputDir "$safeName.sig"
Copy-Item -Force $installer.FullName $outInstaller
Copy-Item -Force $sigFile $outSig

Write-Host "[2/3] latest.json 및 SHA256SUMS.txt 생성..." -ForegroundColor Cyan
$sha256 = & (Join-Path $PSScriptRoot "write_desktop_manifest.ps1") `
    -InstallerPath $outInstaller -Version $version -Notes $Notes -PublicBaseUrl $PublicBaseUrl
$outManifest = Join-Path $OutputDir "latest.json"

Write-Host "  - 설치 파일 : $outInstaller ($([math]::Round($installer.Length / 1MB, 2)) MB)" -ForegroundColor Green
Write-Host "  - 서명 파일 : $outSig" -ForegroundColor Green
Write-Host "  - 매니페스트: $outManifest" -ForegroundColor Green
Write-Host "  - SHA-256   : $sha256" -ForegroundColor Green

if ($UploadToProd) {
    if (-not (Test-Path $SshKey)) {
        throw "SSH 개인키를 찾을 수 없습니다: $SshKey"
    }
    Write-Host "[3/3] 운영 서버($HostTarget) web 컨테이너 영구 볼륨(/var/lib/pob/desktop_releases)으로 업로드 중..." -ForegroundColor Cyan
    $stageDir = "/tmp/pob-desktop-release-$version"
    & ssh -i $SshKey -o StrictHostKeyChecking=accept-new $HostTarget "rm -rf '$stageDir' && mkdir -p '$stageDir'"
    if ($LASTEXITCODE -ne 0) { throw "원격 스테이징 디렉터리 생성 실패" }
    & scp -i $SshKey -o StrictHostKeyChecking=accept-new $outInstaller $outSig $outManifest "${HostTarget}:${stageDir}/"
    if ($LASTEXITCODE -ne 0) { throw "릴리즈 아티팩트 업로드 실패" }
    # 바이너리를 먼저 영구 볼륨에 복사한 뒤 마지막에 latest.json을 원자적으로 교체한다.
    $publishCmd = @"
set -euo pipefail
cd '$RemoteAppDir'
docker compose exec -T -u 10001 web mkdir -p /var/lib/pob/desktop_releases
docker compose cp '$stageDir/$safeName' web:/var/lib/pob/desktop_releases/$safeName
docker compose cp '$stageDir/$safeName.sig' web:/var/lib/pob/desktop_releases/$safeName.sig
docker compose cp '$stageDir/latest.json' web:/var/lib/pob/desktop_releases/latest.json.tmp
docker compose exec -T -u 10001 web mv -f /var/lib/pob/desktop_releases/latest.json.tmp /var/lib/pob/desktop_releases/latest.json
rm -rf '$stageDir'
"@
    & ssh -i $SshKey -o StrictHostKeyChecking=accept-new $HostTarget $publishCmd
    if ($LASTEXITCODE -ne 0) { throw "원격 컨테이너 릴리즈 게시 실패" }
    Write-Host "[DONE] 운영 자동 업데이트 배포 완료: https://pobagent.com/desktop/latest.json" -ForegroundColor Green
} else {
    Write-Host "[3/3] 로컬 패키징 완료 (-UploadToProd 지정 시 운영 서버에 즉시 게시됩니다)." -ForegroundColor Yellow
}
