<#
.SYNOPSIS
    Create and provision the isolated .venv-lyrics environment for multilingual
    MMS_FA forced lyrics alignment without touching the main .venv (numpy<2).

.PARAMETER CpuOnly
    Force CPU-only PyTorch wheels even when an NVIDIA GPU is detected.

.PARAMETER PythonExe
    Base Python executable used to create the venv (default: python).
#>
[CmdletBinding()]
param(
    [switch]$CpuOnly,
    [string]$PythonExe = "python"
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$VenvDir = Join-Path $RepoRoot ".venv-lyrics"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

Write-Host "[setup-lyrics] Repo root: $RepoRoot"
Write-Host "[setup-lyrics] Target venv: $VenvDir"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[setup-lyrics] Creating virtual environment..."
    & $PythonExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create .venv-lyrics with '$PythonExe'."
    }
}

Write-Host "[setup-lyrics] Upgrading pip/wheel/setuptools..."
& $VenvPython -m pip install --upgrade pip wheel setuptools
if ($LASTEXITCODE -ne 0) {
    throw "Failed to upgrade pip tooling in .venv-lyrics."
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

# Pin torch/torchaudio versions that include torchaudio.functional.forced_align + MMS_FA.
$TorchSpec = "torch==2.5.1"
$TorchAudioSpec = "torchaudio==2.5.1"

if ($UseCuda) {
    $IndexUrl = "https://download.pytorch.org/whl/cu124"
    Write-Host "[setup-lyrics] NVIDIA GPU detected; installing CUDA PyTorch wheels ($IndexUrl)..."
} else {
    $IndexUrl = "https://download.pytorch.org/whl/cpu"
    Write-Host "[setup-lyrics] Installing CPU-only PyTorch wheels ($IndexUrl)..."
}

& $VenvPython -m pip install --index-url $IndexUrl $TorchSpec $TorchAudioSpec
if ($LASTEXITCODE -ne 0) {
    throw "Failed to install PyTorch/TorchAudio in .venv-lyrics."
}

Write-Host "[setup-lyrics] Installing NLP and audio dependencies..."
& $VenvPython -m pip install "numpy>=1.26,<2.2" "soundfile>=0.12" "pypinyin>=0.51" "pykakasi>=2.3" "pyphen>=0.15"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to install NLP/audio dependencies in .venv-lyrics."
}

Write-Host "[setup-lyrics] Verifying imports..."
& $VenvPython -c "import torch, torchaudio, soundfile, numpy, pypinyin, pykakasi, pyphen; from torchaudio.pipelines import MMS_FA; from torchaudio.functional import forced_align; print('OK', torch.__version__, torchaudio.__version__, 'cuda=' + str(torch.cuda.is_available()))"
if ($LASTEXITCODE -ne 0) {
    throw "Verification check failed in .venv-lyrics."
}

Write-Host "[setup-lyrics] Done."
