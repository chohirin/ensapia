# 연습용 Unity 상점, 검수, Slack 을 한 번에 켠다.
# 토큰은 화면에 보이지 않게 입력받고 이 창에서만 쓴다. 파일에 저장하지 않는다.
param(
    [string]$UnityProject = "$env:USERPROFILE\UnityProjects\tracky-shop",
    [string]$FigmaFile = "UtFrb8g6uMJbH1ktMO07Ww",
    [string]$SlackChannel = "C0CR6B26YM9",
    [switch]$WithoutSlack
)

function Read-Token([string]$Name) {
    if ([Environment]::GetEnvironmentVariable($Name)) { return }
    $typed = Read-Host "$Name 붙여넣기" -AsSecureString
    $plain = (New-Object System.Net.NetworkCredential("", $typed)).Password
    [Environment]::SetEnvironmentVariable($Name, $plain, "Process")
}

Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path (Join-Path $UnityProject "Exports\shop\manifest.json"))) {
    Write-Host "Unity 내보내기가 아직 없습니다. Unity에서 $UnityProject 를 한 번 열어 주세요."
    exit 1
}
$env:PYTHONIOENCODING = "utf-8"
python unity_watch.py $UnityProject
Read-Token "FIGMA_TOKEN"
$options = @("review_server.py", "--figma-file", $FigmaFile, "--unity-project", $UnityProject)
if (-not $WithoutSlack) {
    Read-Token "SLACK_BOT_TOKEN"
    $options += @("--slack-channel", $SlackChannel, "--post-to-slack")
}
python @options
