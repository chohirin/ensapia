# 연습용 Unity 상점, 검수, Slack 을 한 번에 켠다.
# 토큰은 화면에 보이지 않게 입력받고 이 창에서만 쓴다. 파일에 저장하지 않는다.
param(
    [string]$UnityProject = "$env:USERPROFILE\UnityProjects\tracky-shop",
    [string]$FigmaFile = "UtFrb8g6uMJbH1ktMO07Ww",
    [string]$SlackChannel = "C0CR6B26YM9",
    [switch]$WithoutSlack,
    [switch]$WithWebhook
)

function Read-Token([string]$Name, [string]$Label, [string]$Prefix) {
    if ([Environment]::GetEnvironmentVariable($Name)) { return }
    while ($true) {
        $typed = Read-Host "$Label 붙여넣기 ($Prefix 로 시작)" -AsSecureString
        $plain = (New-Object System.Net.NetworkCredential("", $typed)).Password.Trim()
        if ($plain.StartsWith($Prefix)) { break }
        Write-Host "$Prefix 로 시작하는 토큰이 아닙니다. 다시 붙여넣어 주세요."
    }
    [Environment]::SetEnvironmentVariable($Name, $plain, "Process")
}

# Figma 알림이 이 PC까지 오려면 임시 인터넷 주소가 필요하다. 그 주소를 만드는 공식 프로그램이다.
function Install-Tunnel {
    if (Get-Command cloudflared -ErrorAction SilentlyContinue) { return }
    Write-Host "승인 즉시 알림에 필요한 cloudflared를 설치합니다. 설치 허용 창이 뜨면 예를 눌러 주세요."
    winget install --id Cloudflare.cloudflared --exact --accept-source-agreements --accept-package-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User") + ";" + $env:Path
}

Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path (Join-Path $UnityProject "Exports\shop\manifest.json"))) {
    Write-Host "Unity 내보내기가 아직 없습니다. Unity에서 $UnityProject 를 한 번 열어 주세요."
    exit 1
}
$env:PYTHONIOENCODING = "utf-8"
python unity_watch.py $UnityProject
Read-Token "FIGMA_TOKEN" "Figma 토큰" "figd_"
$options = @("review_server.py", "--figma-file", $FigmaFile, "--unity-project", $UnityProject, "--port", "8090", "--interval", "20", "--no-page-list")
if (-not $WithoutSlack) {
    Read-Token "SLACK_BOT_TOKEN" "Slack 봇 토큰" "xoxb-"
    $options += @("--slack-channel", $SlackChannel, "--post-to-slack")
}
# Figma 웹훅은 유료(Professional) 팀 파일에서만 된다. 기본은 20초마다 확인한다.
if ($WithWebhook) {
    Install-Tunnel
    $options += "--figma-webhook"
}
python @options
