$ErrorActionPreference = 'Stop'
$taskRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$processes = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'"
foreach ($process in $processes) {
    $command = [string]$process.CommandLine
    $exe = [string]$process.ExecutablePath
    $isTaskPython = $exe.StartsWith($taskRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or $command.Contains((Join-Path $taskRoot '.venv\Scripts\python.exe'))
    $isTaskServer = $command -match '(app[\\/]server\.py|-m\s+app\.server)'
    if ($isTaskPython -and $isTaskServer) {
        Stop-Process -Id $process.ProcessId -Force
        Write-Output "已停止本项目服务进程 $($process.ProcessId)"
    }
}
