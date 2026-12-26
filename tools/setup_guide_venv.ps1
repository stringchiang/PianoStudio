<#
.SYNOPSIS
    Create and provision the isolated .venv-guide environment for PianoStudio's
    automated tutorial video recorder, local Qwen3-TTS voice cloning, and manual
    builder without touching the main .venv (numpy<2).

.PARAMETER CpuOnly
    Force CPU-only PyTorch wheels even when an NVIDIA GPU is detected.

.PARAMETER PythonExe
    Optional base Python executable used to create the venv. When omitted,
    prefers uv (Python 3.11), then .venv's base Python, then py -3.11 / -3.12.

.PARAMETER Force
    Remove and recreate .venv-guide if it already exists.
#>
[CmdletBinding()]
param(
    [switch]$CpuOnly,
    [string]$PythonExe = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$VenvDir = Join-Path $RepoRoot ".venv-guide"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$UvCmd = Get-Command "uv" -ErrorAction SilentlyContinue

Write-Host "[setup-guide] Repo root: $RepoRoot"
Write-Host "[setup-guide] Target venv: $VenvDir"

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

if (Test-Path $VenvDir) {
    $shouldRemove = $Force.IsPresent
    if (-not $shouldRemove -and (Test-Path $VenvPython)) {
        $curVer = Get-PythonMinorVersion -Exe $VenvPython
        if ($curVer -and ([version]$curVer -ge [version]"3.13" -or [version]$curVer -lt [version]"3.10")) {
            Write-Host "[setup-guide] Existing .venv-guide uses Python $curVer (need 3.10-3.12); recreating..."
            $shouldRemove = $true
        }
    }
    if ($shouldRemove) {
        Remove-Item -Recurse -Force $VenvDir
    }
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "[setup-guide] Creating virtual environment..."
    if ($PythonExe) {
        & $PythonExe -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create .venv-guide with '$PythonExe'."
        }
    } elseif ($null -ne $UvCmd) {
        Write-Host "[setup-guide] Using uv to create Python 3.11 venv..."
        & $UvCmd.Source venv $VenvDir --python 3.11 --seed
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create .venv-guide via uv (Python 3.11)."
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
                    throw "Default 'python' is version $ver (need Python 3.10-3.12). Install Python 3.11 or pass -PythonExe <path>."
                }
            } else {
                throw "No compatible Python 3.10-3.12 interpreter found."
            }
        }
        Write-Host "[setup-guide] Using Python interpreter: $ChosenExe"
        & $ChosenExe -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create .venv-guide with '$ChosenExe'."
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

$TorchSpec = "torch==2.11.0"
$TorchAudioSpec = "torchaudio==2.11.0"

if ($UseCuda) {
    $IndexUrl = "https://download.pytorch.org/whl/cu128"
    Write-Host "[setup-guide] NVIDIA GPU detected; installing CUDA PyTorch wheels ($IndexUrl)..."
} else {
    $IndexUrl = "https://download.pytorch.org/whl/cpu"
    Write-Host "[setup-guide] Installing CPU-only PyTorch wheels ($IndexUrl)..."
}

$ExtraPkgs = @(
    "qwen-tts",
    "soundfile>=0.12",
    "playwright>=1.48",
    "edge-tts>=6.1",
    "pyyaml>=6.0",
    "pillow>=10.0"
)

if ($null -ne $UvCmd) {
    Write-Host "[setup-guide] Installing PyTorch/TorchAudio via uv..."
    & $UvCmd.Source pip install --python $VenvPython --index-url $IndexUrl $TorchSpec $TorchAudioSpec
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install PyTorch/TorchAudio in .venv-guide via uv."
    }

    Write-Host "[setup-guide] Installing guide builder dependencies via uv..."
    & $UvCmd.Source pip install --python $VenvPython @ExtraPkgs
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install guide builder dependencies in .venv-guide via uv."
    }
} else {
    Write-Host "[setup-guide] Upgrading pip/wheel/setuptools..."
    & $VenvPython -m pip install --upgrade pip wheel setuptools
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to upgrade pip tooling in .venv-guide."
    }

    & $VenvPython -m pip install --index-url $IndexUrl $TorchSpec $TorchAudioSpec
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install PyTorch/TorchAudio in .venv-guide."
    }

    & $VenvPython -m pip install @ExtraPkgs
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install guide builder dependencies in .venv-guide."
    }
}

Write-Host "[setup-guide] Verifying imports and CUDA..."
& $VenvPython -c "import torch, soundfile, yaml, PIL, edge_tts, playwright, qwen_tts; from qwen_tts import Qwen3TTSModel; print('OK', torch.__version__, 'cuda=' + str(torch.cuda.is_available()))"
if ($LASTEXITCODE -ne 0) {
    throw "Verification check failed in .venv-guide."
}

Write-Host "[setup-guide] Done."
