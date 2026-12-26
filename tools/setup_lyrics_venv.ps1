<#
.SYNOPSIS
    Create and provision the isolated .venv-lyrics environment for multilingual
    MMS_FA forced lyrics alignment without touching the main .venv (numpy<2).

.PARAMETER CpuOnly
    Force CPU-only PyTorch wheels even when an NVIDIA GPU is detected.

.PARAMETER PythonExe
    Optional base Python executable used to create the venv. When omitted,
    prefers uv (Python 3.11), then .venv's base Python, then py -3.11 / -3.12.

.PARAMETER Force
    Remove and recreate .venv-lyrics if it already exists.
#>
[CmdletBinding()]
param(
    [switch]$CpuOnly,
    [string]$PythonExe = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$VenvDir = Join-Path $RepoRoot ".venv-lyrics"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$UvCmd = Get-Command "uv" -ErrorAction SilentlyContinue

Write-Host "[setup-lyrics] Repo root: $RepoRoot"
Write-Host "[setup-lyrics] Target venv: $VenvDir"

function Get-PythonMinorVersion {
    param([string]$Exe)
    try {
        $ver = & $Exe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $ver) {
            return $ver.Trim()
        }
    } catch {
        return $null
    }
    return $null
}

# Remove stale/incompatible existing venv (>= 3.13 or when -Force is passed).
if (Test-Path $VenvDir) {
    $shouldRemove = $Force.IsPresent
    if (-not $shouldRemove -and (Test-Path $VenvPython)) {
        $curVer = Get-PythonMinorVersion -Exe $VenvPython
        if ($curVer -and ([version]$curVer -ge [version]"3.13" -or [version]$curVer -lt [version]"3.10")) {
            Write-Host "[setup-lyrics] Existing .venv-lyrics uses Python $curVer (need 3.10-3.12); recreating..."
            $shouldRemove = $true
        }
    }
    if ($shouldRemove) {
        Remove-Item -Recurse -Force $VenvDir
    }
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "[setup-lyrics] Creating virtual environment..."
    if ($PythonExe) {
        & $PythonExe -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create .venv-lyrics with '$PythonExe'."
        }
    } elseif ($null -ne $UvCmd) {
        Write-Host "[setup-lyrics] Using uv to create Python 3.11 venv..."
        & $UvCmd.Source venv $VenvDir --python 3.11 --seed
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create .venv-lyrics via uv (Python 3.11)."
        }
    } else {
        $ChosenExe = $null
        $MainCfg = Join-Path $RepoRoot ".venv\pyvenv.cfg"
        if (Test-Path $MainCfg) {
            $HomeLine = Get-Content $MainCfg | Where-Object { $_ -match '^home\s*=\s*(.+)$' } | Select-Object -First 1
            if ($HomeLine -match '^home\s*=\s*(.+)$') {
                $Candidate = Join-Path $Matches[1].Trim() "python.exe"
                if (Test-Path $Candidate) {
                    $ChosenExe = $Candidate
                }
            }
        }
        if (-not $ChosenExe -and (Get-Command "py" -ErrorAction SilentlyContinue)) {
            foreach ($tag in @("-3.11", "-3.12")) {
                $p = & py $tag -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $p -and (Test-Path $p.Trim())) {
                    $ChosenExe = $p.Trim()
                    break
                }
            }
        }
        if (-not $ChosenExe) {
            $SysPy = Get-Command "python" -ErrorAction SilentlyContinue
            if ($null -ne $SysPy) {
                $ver = Get-PythonMinorVersion -Exe $SysPy.Source
                if ($ver -and [version]$ver -ge [version]"3.10" -and [version]$ver -lt [version]"3.13") {
                    $ChosenExe = $SysPy.Source
                } else {
                    throw "Default 'python' is version $ver (need Python 3.10-3.12 for PyTorch wheels). Install Python 3.11 or pass -PythonExe <path>."
                }
            } else {
                throw "No compatible Python 3.10-3.12 interpreter found. Install Python 3.11 or pass -PythonExe <path>."
            }
        }
        Write-Host "[setup-lyrics] Using Python interpreter: $ChosenExe"
        & $ChosenExe -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create .venv-lyrics with '$ChosenExe'."
        }
    }
}

$UseCuda = $false
if (-not $CpuOnly) {
    $NvidiaSmi = Get-Command "nvidia-smi" -ErrorAction SilentlyContinue
    if ($null -ne $NvidiaSmi) {
        try {
            & $NvidiaSmi.Source --query-gpu=name --format=csv,noheader | Out-Null
            if ($LASTEXITCODE -eq 0) {
                $UseCuda = $true
            }
        } catch {
            $UseCuda = $false
        }
    }
}

# Pin torch/torchaudio versions that include torchaudio.functional.forced_align + MMS_FA
# and support RTX 50-series (cu128) as well as CPU-only laptops.
$TorchSpec = "torch==2.11.0"
$TorchAudioSpec = "torchaudio==2.11.0"

if ($UseCuda) {
    $IndexUrl = "https://download.pytorch.org/whl/cu128"
    Write-Host "[setup-lyrics] NVIDIA GPU detected; installing CUDA PyTorch wheels ($IndexUrl)..."
} else {
    $IndexUrl = "https://download.pytorch.org/whl/cpu"
    Write-Host "[setup-lyrics] Installing CPU-only PyTorch wheels ($IndexUrl)..."
}

if ($null -ne $UvCmd) {
    Write-Host "[setup-lyrics] Installing PyTorch/TorchAudio via uv..."
    & $UvCmd.Source pip install --python $VenvPython --index-url $IndexUrl $TorchSpec $TorchAudioSpec
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install PyTorch/TorchAudio in .venv-lyrics via uv."
    }

    Write-Host "[setup-lyrics] Installing NLP and audio dependencies via uv..."
    & $UvCmd.Source pip install --python $VenvPython "numpy>=1.26,<2.5" "soundfile>=0.12" "pypinyin>=0.51" "pykakasi>=2.3" "pyphen>=0.15"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install NLP/audio dependencies in .venv-lyrics via uv."
    }
} else {
    Write-Host "[setup-lyrics] Upgrading pip/wheel/setuptools..."
    & $VenvPython -m pip install --upgrade pip wheel setuptools
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to upgrade pip tooling in .venv-lyrics."
    }

    & $VenvPython -m pip install --index-url $IndexUrl $TorchSpec $TorchAudioSpec
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install PyTorch/TorchAudio in .venv-lyrics."
    }

    Write-Host "[setup-lyrics] Installing NLP and audio dependencies..."
    & $VenvPython -m pip install "numpy>=1.26,<2.5" "soundfile>=0.12" "pypinyin>=0.51" "pykakasi>=2.3" "pyphen>=0.15"
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install NLP/audio dependencies in .venv-lyrics."
    }
}

Write-Host "[setup-lyrics] Verifying imports..."
& $VenvPython -c "import torch, torchaudio, soundfile, numpy, pypinyin, pykakasi, pyphen; from torchaudio.pipelines import MMS_FA; from torchaudio.functional import forced_align; print('OK', torch.__version__, torchaudio.__version__, 'cuda=' + str(torch.cuda.is_available()))"
if ($LASTEXITCODE -ne 0) {
    throw "Verification check failed in .venv-lyrics."
}

Write-Host "[setup-lyrics] Done."
