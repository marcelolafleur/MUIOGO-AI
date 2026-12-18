# Get MUIOGO-AI on Windows with one line, in PowerShell:
#
#   irm https://raw.githubusercontent.com/EAPD-DRB/MUIOGO-AI/main/scripts/get.ps1 | iex
#
# It makes sure git is there (if not, it downloads Git for Windows' official portable edition,
# MinGit, into your own folder: no administrator rights, checksum-verified), puts MUIOGO-AI in
# your home folder (or updates it), and runs the installer, which asks which countries to set up.
#
# Everything is inside a function and ends with `return`, never `exit`: this text runs in your
# own PowerShell window, and `exit` would close it.

function Get-MuiogoAI {
    param([string[]]$InstallerArgs)

    # Messages programs such as git write to stderr are not errors here: results are judged by
    # exit codes. A window (or a profile) set to stop on any error would otherwise end the getter
    # at git's first progress line; this setting only lasts inside this function.
    $ErrorActionPreference = "Continue"

    $Repo   = if ($env:MUIOGO_AI_REPO)   { $env:MUIOGO_AI_REPO }   else { "https://github.com/EAPD-DRB/MUIOGO-AI.git" }
    $Branch = if ($env:MUIOGO_AI_BRANCH) { $env:MUIOGO_AI_BRANCH } else { "main" }
    $Target = Join-Path $HOME "MUIOGO-AI"
    $Shown  = "~\MUIOGO-AI"

    # Windows PowerShell 5.1 can default to old TLS; GitHub needs 1.2. Progress bars make
    # downloads in 5.1 many times slower.
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $ProgressPreference = "SilentlyContinue"

    Write-Host ""
    Write-Host "  Getting MUIOGO-AI"
    Write-Host ""

    # -- 1. git ----------------------------------------------------------------------------
    $earlier = Join-Path $env:LOCALAPPDATA "Programs\MinGit\cmd"
    if (-not (Get-Command git -ErrorAction SilentlyContinue) -and (Test-Path (Join-Path $earlier "git.exe"))) {
        $env:Path = "$earlier;$env:Path"         # unpacked by an earlier run; this window had not seen it yet
    }
    if (Get-Command git -ErrorAction SilentlyContinue) {
        Write-Host "  git .................................................. found"
    } else {
        Write-Host -NoNewline "  git .................................................. "
        try {
            $arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "arm64" } else { "64-bit" }
            try {
                $release = Invoke-RestMethod "https://api.github.com/repos/git-for-windows/git/releases/latest" -Headers @{ "User-Agent" = "MUIOGO-AI-getter" }
            } catch {
                $code = 0; try { $code = [int]$_.Exception.Response.StatusCode } catch {}
                if ($code -eq 403 -or $code -eq 429) { throw "GitHub is busy (too many downloads from this network in the last hour); try again in an hour" }
                throw "could not reach GitHub to find git ($($_.Exception.Message)); check the internet connection"
            }
            $asset = $release.assets | Where-Object { $_.name -match "^MinGit-[\d.]+-$arch\.zip$" } | Select-Object -First 1
            if (-not $asset) { $asset = $release.assets | Where-Object { $_.name -match "^MinGit-[\d.]+-64-bit\.zip$" } | Select-Object -First 1 }
            if (-not $asset) { throw "no MinGit download for $arch in Git for Windows' latest release" }
            $want = $null
            if ($asset.digest -and $asset.digest.StartsWith("sha256:")) { $want = $asset.digest.Substring(7) }
            if (-not $want) {
                $row = ($release.body -split "`n") | Where-Object { $_ -match [regex]::Escape($asset.name) + "\s*\|\s*([0-9a-fA-F]{64})" } | Select-Object -First 1
                if ($row -and ($row -match "([0-9a-fA-F]{64})")) { $want = $Matches[1] }
            }
            if (-not $want) { throw "Git for Windows did not publish a checksum for $($asset.name)" }
            $zip = Join-Path $env:TEMP $asset.name
            Invoke-WebRequest $asset.browser_download_url -OutFile $zip -UseBasicParsing
            $got = (Get-FileHash $zip -Algorithm SHA256).Hash
            if ($got -ne $want.ToUpper()) { Remove-Item $zip -ErrorAction SilentlyContinue; throw "the git download is damaged (checksum mismatch); run this again" }
            $gitDir = Join-Path $env:LOCALAPPDATA "Programs\MinGit"
            if (Test-Path $gitDir) { Remove-Item $gitDir -Recurse -Force }
            Expand-Archive $zip -DestinationPath $gitDir -Force
            Remove-Item $zip -ErrorAction SilentlyContinue
            $gitCmd = Join-Path $gitDir "cmd"
            $env:Path = "$gitCmd;$env:Path"
            # For new terminals too: the user's own PATH, keeping its registry type so entries
            # such as %USERPROFILE%\... keep expanding.
            $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment", $true)
            $old = $key.GetValue("Path", "", "DoNotExpandEnvironmentNames")
            $kind = if ($old) { $key.GetValueKind("Path") } else { [Microsoft.Win32.RegistryValueKind]::ExpandString }
            if (-not (($old -split ";") -contains $gitCmd)) {
                $new = (($old.TrimEnd(";"), $gitCmd) | Where-Object { $_ }) -join ";"
                $key.SetValue("Path", $new, $kind)
            }
            $key.Close()
            # Setting (then removing) a user variable through .NET announces the change to
            # Windows, so windows opened from now on see the new PATH without signing out.
            [Environment]::SetEnvironmentVariable("MUIOGO_AI_REFRESH", "1", "User")
            [Environment]::SetEnvironmentVariable("MUIOGO_AI_REFRESH", $null, "User")
            if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw "git was unpacked to $gitDir but does not run" }
            Write-Host "installed (Git for Windows $($release.tag_name), for you only)"
        } catch {
            Write-Host "FAILED" -ForegroundColor Red
            Write-Host ""
            Write-Host "  What went wrong: $($_.Exception.Message)"
            Write-Host "  You can install git yourself (https://git-scm.com/download/win), then paste the same line again."
            return
        }
    }

    # -- 2. MUIOGO-AI ----------------------------------------------------------------------
    Write-Host -NoNewline "  MUIOGO-AI ............................................ "
    if (Test-Path (Join-Path $Target ".git")) {
        git -C $Target pull --ff-only --quiet 2>$null | Out-Null
        $pulled = ($LASTEXITCODE -eq 0)
        if (-not (Test-Path (Join-Path $Target "scripts\install.ps1"))) {
            # An older copy, from before MUIOGO-AI had a Windows installer. Bring it up to date
            # if it has no changes of its own; never touch one that has.
            $changes = git -C $Target status --porcelain --untracked-files=no 2>$null
            if ($changes) {
                Write-Host "FAILED" -ForegroundColor Red
                Write-Host ""
                Write-Host "  What went wrong: $Shown is an older copy with changes of its own, so it was not updated."
                Write-Host "  Rename it (for example to MUIOGO-AI-old), then paste the same line again."
                return
            }
            git -C $Target fetch --quiet $Repo $Branch 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { git -C $Target switch --quiet -C $Branch FETCH_HEAD 2>$null | Out-Null }
            if (-not (Test-Path (Join-Path $Target "scripts\install.ps1"))) {
                Write-Host "FAILED" -ForegroundColor Red
                Write-Host ""
                Write-Host "  What went wrong: could not update $Shown to the version with the Windows installer."
                Write-Host "  Check the internet connection, then paste the same line again."
                return
            }
            Write-Host "updated ($Shown)"
        } elseif ($pulled) {
            Write-Host "up to date ($Shown)"
        } else {
            $changes = git -C $Target status --porcelain --untracked-files=no 2>$null
            $why = if ($changes) { "has changes of its own" } else { "could not be updated (no internet, or it was switched to another version)" }
            Write-Host "kept as it is" -ForegroundColor Yellow
            Write-Host "       note: $Shown $why; the installer runs from it as it is."
        }
    } elseif (Test-Path $Target) {
        Write-Host "FAILED" -ForegroundColor Red
        Write-Host ""
        Write-Host "  What went wrong: $Target already exists and is not a copy of MUIOGO-AI."
        Write-Host "  Move or rename it, then paste the same line again."
        return
    } else {
        git clone --quiet --branch $Branch $Repo $Target 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "FAILED" -ForegroundColor Red
            Write-Host ""
            Write-Host "  What went wrong: could not download MUIOGO-AI from $Repo. Check the internet connection,"
            Write-Host "  then paste the same line again."
            return
        }
        Write-Host "downloaded ($Shown)"
    }

    # -- 3. the installer ------------------------------------------------------------------
    # With nothing given, the installer asks which countries (first install) or re-checks what is there.
    if (-not $InstallerArgs) { $InstallerArgs = @() }
    $env:MUIOGO_AI_GETTER = "1"          # the installer leaves the last words to this window
    try {
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Target "scripts\install.ps1") @InstallerArgs
        $code = $LASTEXITCODE
    } finally {
        Remove-Item Env:\MUIOGO_AI_GETTER -ErrorAction SilentlyContinue
    }
    if ($code -ne 0) { return }

    # This text runs in your own window, so it can finish the job here: muiogo-ai works in this
    # window now, and the window moves to where the assistant is opened.
    $env:Path = "$HOME\.local\bin;$env:Path"
    $work = $null
    try {
        $status = muiogo-ai status --json 2>$null | Out-String | ConvertFrom-Json
        if ($status.workspace) { $work = Join-Path $status.workspace "MUIOGO-AI" }
    } catch {}
    if (-not ($work -and (Test-Path $work))) { return }     # nothing was installed (e.g. a question answered No)
    Set-Location $work
    Write-Host ""
    Write-Host "  This window is ready: it is in the MUIOGO-AI folder, and the muiogo-ai command works here."
    Write-Host "  Type:"
    Write-Host ""
    Write-Host "      claude"
    Write-Host ""
    Write-Host '  (or "codex"; either one must already be installed on this computer), then ask in plain'
    Write-Host '  words, for example: "What can I do here?"'
    Write-Host ""
    Write-Host "  Later, in a new window:  cd $(if ($work) { $work.Replace($HOME, '~') } else { '~\muiogoai\MUIOGO-AI' })   then   claude"
    Write-Host ""
    Write-Host "  To remove it, open a window in your home folder and run:"
    Write-Host "      powershell -ExecutionPolicy Bypass -File `"$(Join-Path $Target 'scripts\uninstall.ps1')`""
    Write-Host "  It moves everything aside and deletes nothing."
}

Get-MuiogoAI -InstallerArgs $args
