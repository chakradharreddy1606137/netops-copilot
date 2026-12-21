# Saves an API key into the project's .env (gitignored) without showing it on screen,
# then checks it with a free API call.
#
#   .\scripts\save_key.ps1                 # Gemini (free): key from https://aistudio.google.com/apikey
#   .\scripts\save_key.ps1 -Provider anthropic
param([ValidateSet('gemini', 'anthropic')][string]$Provider = 'gemini')

$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
$name = if ($Provider -eq 'gemini') { 'GEMINI_API_KEY' } else { 'ANTHROPIC_API_KEY' }
$prefix = if ($Provider -eq 'gemini') { 'AIza' } else { 'sk-ant-' }
$where = if ($Provider -eq 'gemini') { 'https://aistudio.google.com/apikey (free, no card needed)' } else { 'https://console.anthropic.com > API Keys' }

Write-Host "Get your key from $where"
Write-Host "Copy it there first, then paste it here with Ctrl+V (or right-click) and press Enter."
$secure = Read-Host "Paste your $name (hidden)" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr).Trim() } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }

if ($key.Length -lt 20 -or $key -match '\s' -or $key.StartsWith('&') -or $key -match '\.ps1') {
    Write-Host "That doesn't look like a key ($($key.Length) characters). Nothing was saved." -ForegroundColor Yellow
    Write-Host "Copy the key itself (not a command) and run this script again." -ForegroundColor Yellow
    Remove-Variable key
    exit 1
}
if (-not $key.StartsWith($prefix)) {
    Write-Host "Note: $Provider keys usually start with '$prefix'. Saving it anyway; the check below will tell you if it works." -ForegroundColor Yellow
}

# Keep other settings; replace this key; drop anything that isn't a real key
# (an earlier paste may have saved a command line instead of a key).
$lines = @()
if (Test-Path $envFile) {
    $lines = Get-Content $envFile | Where-Object {
        $k, $v = $_ -split '=', 2
        $k = $k.Trim(); $v = "$v".Trim()
        -not ($k -eq $name) -and
        -not ($k -eq 'ANTHROPIC_API_KEY' -and $v -and -not $v.StartsWith('sk-ant-'))
    }
}
$lines += "$name=$key"
[IO.File]::WriteAllLines($envFile, [string[]]$lines, (New-Object Text.UTF8Encoding $false))
Remove-Variable key
Write-Host "Saved $name to $envFile ($((Get-Item $envFile).Length) bytes). It is gitignored and stays on this PC." -ForegroundColor Green

& (Join-Path $root 'backend\.venv\Scripts\python.exe') -m netops.check_key --provider $Provider
