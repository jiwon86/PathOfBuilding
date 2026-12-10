# 로컬 Windows에서 GitHub(ai-pob) 푸시 후 OCI 오사카 운영 서버에 원클릭 배포하는 PowerShell 스크립트
[CmdletBinding()]
param(
    [string]$Remote = "ai-pob",
    [string]$Branch = "dev",
    [string]$HostTarget = "ubuntu@129.225.189.132",
    [string]$SshKey = (Join-Path $HOME ".ssh\oci_pob_agent"),
    [string]$RemoteDir = "/srv/pob-agent",
    [switch]$SkipPush
)

$ErrorActionPreference = "Stop"

$repoRoot = (git rev-parse --show-toplevel).Trim()
if (-not $repoRoot) {
    throw "Git 저장소 루트를 찾을 수 없습니다."
}

Push-Location $repoRoot
try {
    $currentBranch = (git rev-parse --abbrev-ref HEAD).Trim()
    if ($currentBranch -ne $Branch) {
        throw "현재 브랜치($currentBranch)가 대상 브랜치($Branch)와 다릅니다. 브랜치를 전환한 뒤 다시 실행하세요."
    }

    if (-not $SkipPush) {
        $dirty = git status --porcelain
        if ($dirty) {
            Write-Host "[ERROR] 커밋되지 않은 변경 사항이 있습니다. 먼저 커밋한 뒤 배포하세요:" -ForegroundColor Red
            Write-Host $dirty
            exit 1
        }

        Write-Host "[1/2] GitHub($Remote/$Branch)로 푸시 중..." -ForegroundColor Cyan
        git push $Remote $Branch
        if ($LASTEXITCODE -ne 0) {
            throw "git push 실패 (exit=$LASTEXITCODE)"
        }
    } else {
        Write-Host "[1/2] -SkipPush 옵션으로 푸시 단계를 건너뜁니다." -ForegroundColor Yellow
    }

    if (-not (Test-Path $SshKey)) {
        throw "SSH 개인키를 찾을 수 없습니다: $SshKey"
    }

    Write-Host "[2/2] 오사카 운영 서버($HostTarget) 배포 실행 중..." -ForegroundColor Cyan
    $remoteCmd = "POB_APP_DIR='$RemoteDir' POB_DEPLOY_BRANCH='$Branch' bash '$RemoteDir/pob_ai/scripts/deploy_osaka.sh'"
    & ssh -i $SshKey -o StrictHostKeyChecking=accept-new $HostTarget $remoteCmd
    if ($LASTEXITCODE -ne 0) {
        throw "원격 배포 실패 (exit=$LASTEXITCODE)"
    }

    Write-Host "[DONE] 운영 서버 배포 및 헬스체크가 완료되었습니다! https://pobagent.com" -ForegroundColor Green
} finally {
    Pop-Location
}
