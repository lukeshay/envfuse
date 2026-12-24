<#
Installs envfuse on Windows from its GitHub releases.

    irm https://github.com/lukeshay/envfuse/releases/latest/download/install.ps1 | iex

To choose the version or folder, set ENVFUSE_VERSION or ENVFUSE_DIR first, or save the script and
pass -Version and -Dir. The default folder is %LOCALAPPDATA%\Programs\envfuse.
#>
param(
    [string]$Version = $env:ENVFUSE_VERSION,
    [string]$Dir = $env:ENVFUSE_DIR
)

& {
    $ErrorActionPreference = 'Stop'
    # The progress bar makes downloads many times slower in Windows PowerShell.
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    if (-not $Dir) { $Dir = Join-Path $env:LOCALAPPDATA 'Programs\envfuse' }
    $Version = $Version -replace '^v', ''
    if ($Version -and $Version -notmatch '^[0-9.]+$') { throw "bad version $Version" }
    $site = if ($env:ENVFUSE_HOST) { $env:ENVFUSE_HOST } else { 'https://github.com' }
    $from = if ($Version) { "download/v$Version" } else { 'latest/download' }
    $base = "$site/lukeshay/envfuse/releases/$from"
    $archive = 'envfuse-windows-x64.zip'

    $tmp = Join-Path ([IO.Path]::GetTempPath()) ([Guid]::NewGuid())
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        foreach ($name in 'checksums.txt', $archive) {
            Invoke-WebRequest -UseBasicParsing -Uri "$base/$name" -OutFile (Join-Path $tmp $name)
        }
        $want = Get-Content (Join-Path $tmp 'checksums.txt') | ForEach-Object { , ($_ -split '\s+') } | Where-Object { $_[1] -eq $archive } | ForEach-Object { $_[0] }
        $got = (Get-FileHash -Algorithm SHA256 (Join-Path $tmp $archive)).Hash
        if (-not $want -or $got -ne $want) { throw "checksum mismatch for $archive" }
        Expand-Archive -Path (Join-Path $tmp $archive) -DestinationPath (Join-Path $tmp 'out')

        New-Item -ItemType Directory -Force -Path $Dir | Out-Null
        $exe = Join-Path $Dir 'envfuse.exe'
        $old = "$exe.old"
        # Windows can't overwrite a running program, but can rename it. A later install removes it.
        Remove-Item -Force -ErrorAction SilentlyContinue $old
        if (Test-Path $exe) { Move-Item -Force $exe $old }
        try {
            Copy-Item (Join-Path $tmp 'out\envfuse.exe') $exe
        } catch {
            if (Test-Path $old) { Move-Item -Force $old $exe }
            throw
        }
        Remove-Item -Force -ErrorAction SilentlyContinue $old
    } finally {
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $tmp
    }

    Write-Host "Installed envfuse to $exe"
    $path = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not $env:GITHUB_ACTIONS -and ($env:Path -split ';') -notcontains $Dir -and ($path -split ';') -notcontains $Dir) {
        [Environment]::SetEnvironmentVariable('Path', (@($path, $Dir) -ne '' -join ';'), 'User')
        Write-Host "Added $Dir to your PATH. Open a new terminal to use it."
    }
}
