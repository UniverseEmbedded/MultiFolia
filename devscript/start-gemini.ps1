<#
start-gemini.ps1

说明：
- 不在磁盘写入 API key/base url（默认不会覆盖任何文件）。
- 优先从脚本目录的 .env 读取（格式 KEY=VALUE），若不存在则回退到 $HOME\.gemini\.env（仅读取）。
- 若找不到必要变量，会提示你输入（不会保存）。
- 清除本进程的代理环境变量，设置若干兼容性的 env 名称（GEMINI_BASE_URL / GOOGLE_API_KEY 等）。
- 使用当前 PowerShell 会话直接调用 `gemini`，并将脚本传入的参数透传给 `gemini`。
- 结束后按回车退出。

用法示例（在脚本目录）：
  pwsh -ExecutionPolicy Bypass -File .\start-gemini.ps1 -- -m gemini-2.5-flash

或者在交互式 PowerShell 中：
  .\start-gemini.ps1 -PassThruArgs '-m','gemini-2.5-flash'

#>

[CmdletBinding()]
param(
  [Parameter(ValueFromRemainingArguments=$true)]
  [string[]] $PassThruArgs
)

function Read-EnvFile {
    param([string]$Path)
    $map = @{}
    if (-not (Test-Path $Path)) { return $map }
    # 兼容各种换行与 BOM
    try {
        $lines = Get-Content -LiteralPath $Path -Encoding UTF8 -ErrorAction Stop
    } catch {
        try { $lines = Get-Content -LiteralPath $Path -Encoding Default -ErrorAction Stop } catch { return $map }
    }
    foreach ($raw in $lines) {
        if ($null -eq $raw) { continue }
        $line = $raw.Trim()
        if ($line -eq '') { continue }
        if ($line.TrimStart().StartsWith('#')) { continue }
        # split on first '='
        $parts = $line -split '=', 2
        if ($parts.Count -ge 1) {
            $k = $parts[0].Trim()
            $v = ''
            if ($parts.Count -ge 2) { $v = $parts[1].Trim().Trim('"').Trim("'") }
            if ($k -ne '') { $map[$k] = $v }
        }
    }
    return $map
}

function MaskKey($key) {
    if (-not $key) { return '[NOT SET]' }
    if ($key.Length -le 8) { return '***' }
    return $key.Substring(0,4) + '...' + $key.Substring($key.Length - 4)
}

# 1) 先尝试读取 .env（脚本目录优先）
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$envFileScript = Join-Path $scriptDir '.env'
$envMap = @{}

if (Test-Path $envFileScript) {
    Write-Host "Loading .env from $envFileScript"
    $envMap = Read-EnvFile -Path $envFileScript
} else {
    $homeGeminiEnv = Join-Path $HOME '.gemini\.env'
    if (Test-Path $homeGeminiEnv) {
        Write-Host "Loading .env from $homeGeminiEnv"
        $envMap = Read-EnvFile -Path $homeGeminiEnv
    } else {
        Write-Host "No .env found in script dir or $homeGeminiEnv"
    }
}

# 2) 把读取到的值临时导入当前进程环境（不写磁盘）
if ($envMap.ContainsKey('GEMINI_API_KEY')) { $env:GEMINI_API_KEY = $envMap['GEMINI_API_KEY'] }
if ($envMap.ContainsKey('GEMINI_API_BASE_URL')) { $env:GEMINI_API_BASE_URL = $envMap['GEMINI_API_BASE_URL'] }
if ($envMap.ContainsKey('GOOGLE_API_KEY')) { if (-not $env:GEMINI_API_KEY) { $env:GEMINI_API_KEY = $envMap['GOOGLE_API_KEY'] } }
if ($envMap.ContainsKey('GEMINI_API_BASE_URL')) {
    if (-not $env:GEMINI_API_BASE_URL) { $env:GEMINI_API_BASE_URL = $envMap['GEMINI_API_BASE_URL'] }
}
if ($envMap.ContainsKey('PROJECT_ROOT')) {
    $projectRoot = $envMap['PROJECT_ROOT']
    if ((Test-Path $projectRoot) -and (Get-Item $projectRoot).PSIsContainer) {
        Write-Host "Setting working directory to $projectRoot"
        Set-Location -Path $projectRoot
    } else {
        Write-Warning "PROJECT_ROOT '$projectRoot' not found or is not a directory."
    }
}

# 3) 若缺少关键变量，交互式提示输入（不会写入文件）
if (-not $env:GEMINI_API_KEY) {
    $secure = Read-Host "GEMINI_API_KEY not found. Enter GEMINI_API_KEY (input hidden)" -AsSecureString
    if ($null -ne $secure) {
        $ptr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { $plain = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) } finally { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
        $env:GEMINI_API_KEY = $plain
        # plain remains in memory until process ends; we do not persist to disk
    }
}

if (-not $env:GEMINI_API_BASE_URL) {
    $inputUrl = Read-Host "GEMINI_API_BASE_URL not found. Enter GEMINI_API_BASE_URL (e.g. https://generativelanguage.googleapis.com)"
    if ($inputUrl) { $env:GEMINI_API_BASE_URL = $inputUrl.Trim() }
}

# 4) 彻底清除代理相关环境变量（仅本进程）
$proxyVars = 'HTTP_PROXY','HTTPS_PROXY','http_proxy','https_proxy','ALL_PROXY','all_proxy','NO_PROXY','no_proxy'
foreach ($pv in $proxyVars) {
    # 先移除（如果存在）
    if (Test-Path "Env:$pv") { Remove-Item "Env:$pv" -ErrorAction SilentlyContinue }
    # 同时确保本进程范围清空（等价于删除）
    [System.Environment]::SetEnvironmentVariable($pv, $null, 'Process')
}

# 5) 设定常见别名以兼容不同实现（所有在内存中，**不写文件**）
if ($env:GEMINI_API_BASE_URL) {
    $env:GEMINI_BASE_URL = $env:GEMINI_API_BASE_URL
    $env:GOOGLE_GEMINI_BASE_URL = $env:GEMINI_API_BASE_URL
}
if ($env:GEMINI_API_KEY) {
    $env:GOOGLE_API_KEY = $env:GEMINI_API_KEY
}

# 6) 安全输出检查信息（掩码 key）
Write-Host ''
Write-Host "GEMINI_API_KEY: " (MaskKey $env:GEMINI_API_KEY)
Write-Host "GEMINI_API_BASE_URL: " $env:GEMINI_API_BASE_URL
Write-Host ''

# 7) 基本命令可用性检查
$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) {
    Write-Error "Node.js (node) not found in PATH. Please install Node >= 20 and ensure 'node' is in PATH."
    Read-Host -Prompt "Press Enter to close"
    exit 1
}
$geminiCmd = Get-Command gemini -ErrorAction SilentlyContinue
if (-not $geminiCmd) {
    Write-Error "gemini CLI not found in PATH. Try: npm install -g @google/gemini-cli"
    Read-Host -Prompt "Press Enter to close"
    exit 1
}

# 8) 最后运行 gemini（在当前 PowerShell 会话中，子进程继承当前 env）
try {
    Write-Host "Starting gemini with arguments:" ($PassThruArgs -join ' ')
    # Run gemini in interactive mode - it will inherit $env: variables
    & gemini @PassThruArgs
} catch {
    Write-Error "Failed to start gemini: $_"
    Read-Host -Prompt "Press Enter to close"
    exit 1
}

# 9) 结束等待
Write-Host ''
Read-Host -Prompt "gemini exited. Press Enter to close this window"
