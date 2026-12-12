# 공지 반영 확인을 켠다. 키는 화면에 보이지 않게 입력받고 이 창 안에서만 쓴다.
#   .\run_notice_agent.ps1 -Project "C:\Users\...\tracky-shop"            한 번 확인
#   .\run_notice_agent.ps1 -Project "C:\Users\...\tracky-shop" -Watch     계속 확인
#   .\run_notice_agent.ps1 -Project "..." -DryRun                         Slack에 올리지 않음
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [switch]$Watch,
    [switch]$Webhook,
    [switch]$DryRun,
    [string]$Model = "gpt-6.1-terra"
)

function Read-Secret([string]$Label, [string]$Prefix) {
    $secure = Read-Host -AsSecureString $Label
    $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
    if ($Prefix -and $value -and -not $value.StartsWith($Prefix)) {
        Write-Host "$Label 형식이 아닙니다. ${Prefix}로 시작해야 합니다." -ForegroundColor Yellow
        exit 1
    }
    return $value
}

if (-not $env:OPENAI_API_KEY) { $env:OPENAI_API_KEY = Read-Secret "OpenAI API 키" "sk-" }
if (-not $DryRun -and -not $env:SLACK_BOT_TOKEN) { $env:SLACK_BOT_TOKEN = Read-Secret "Slack 봇 토큰" "xoxb-" }
if (-not $env:FIGMA_TOKEN) {
    if ($Webhook) { $env:FIGMA_TOKEN = Read-Secret "Figma 토큰 (내 계정, webhooks:write 권한)" "figd_" }
    else {
        $figma = Read-Secret "Figma 토큰 (댓글을 안 볼 거면 그냥 Enter)" ""
        if ($figma) { $env:FIGMA_TOKEN = $figma }
    }
}
$env:OPENAI_MODEL = $Model

$arguments = @("$PSScriptRoot\notice_agent.py", $Project)
if ($Watch) { $arguments += "--watch" }
if ($Webhook) { $arguments += "--figma-webhook" }
if ($DryRun) { $arguments += "--dry-run" }
python @arguments
