# Installs YUYUTSAVA on Windows, or updates it if it is already here:
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/Abhinav210310453045/YUYUTSAVA-backend/main/install.ps1 | iex"
#
# It installs uv (https://docs.astral.sh/uv/) if you don't have it, and then the
# `yuyutsava` command. uv brings a suitable Python by itself. Nothing needs an
# administrator.

function Install-Yuyutsava {
    $ErrorActionPreference = "Stop"

    # Windows PowerShell 5 takes anything a program writes to stderr, once redirected,
    # for a failure, and uv writes ordinary messages there.
    function Get-Uv {
        $ErrorActionPreference = "Continue"
        & uv @args 2>$null
    }

    function Invoke-Uv {
        & uv @args
        if ($LASTEXITCODE -ne 0) { throw "uv $($args -join ' ') failed" }
    }

    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        # Where uv's own installer puts it, for a window that was open before it ran.
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    }
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "Installing uv, which installs and updates YUYUTSAVA..."
        powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    }

    # The Pythons every library is ready for; the same range as in pyproject.toml.
    # Theirs if it fits; if not, uv brings one for YUYUTSAVA alone.
    $pythons = ">=3.11,<3.15"
    Get-Uv python find $pythons | Out-Null
    if ($LASTEXITCODE -ne 0) {
        $theirs = if (Get-Command python -ErrorAction SilentlyContinue) { & python --version 2>$null }
        if ($theirs) {
            Write-Host "You have $theirs. YUYUTSAVA needs 3.11 to 3.14, so it gets its own. Yours stays as it is."
        }
    }
    Write-Host "Installing YUYUTSAVA..."
    if ($env:YUYUTSAVA_VERSION) {
        Invoke-Uv tool install --python $pythons --force "yuyutsava==$env:YUYUTSAVA_VERSION"
    } elseif ((Get-Uv tool list) -match "^yuyutsava ") {
        Invoke-Uv tool upgrade yuyutsava
    } else {
        Invoke-Uv tool install --python $pythons yuyutsava
    }

    $bin = (Get-Uv tool dir --bin).Trim()
    Write-Host ""
    & "$bin\yuyutsava.exe" --version
    $ready = ($env:Path -split ";") -contains $bin
    Get-Uv tool update-shell | Out-Null
    Write-Host ""
    if ($ready) {
        Write-Host "Ready. Type:  yuyutsava"
    } else {
        Write-Host "Ready. Open a new terminal and type:  yuyutsava"
    }
    Write-Host "The first run asks which AI model to use. Everything else has a default."
}

Install-Yuyutsava
