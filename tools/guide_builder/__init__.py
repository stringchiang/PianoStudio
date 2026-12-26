"""Automated user guide and tutorial video builder for PianoStudio."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
GUIDE_VENV_PYTHON = REPO_ROOT / ".venv-guide" / "Scripts" / "python.exe"
GUIDE_ROOT = REPO_ROOT / "Docs" / "guide"
BUILDER_ROOT = REPO_ROOT / "tools" / "guide_builder"
VOICE_SAMPLE_DIR = BUILDER_ROOT / "voice_sample"
BUILD_DIR = BUILDER_ROOT / "build"

PRIMARY_DEMO_SONG = "taeyang-nun-ko-ib"
SECONDARY_DEMO_SONG = "adele-someone-like-you"

REQUIRED_DEMO_VARIANTS: tuple[str, ...] = (
    "original__original__f1",
    "accomp_novice__original__f1",
    "accomp_beginner__original__f1",
    "solo_novice__original__f1",
    "solo_beginner__original__f1",
    "accomp_novice__c_am__f1",
    "accomp_novice__c_am__f0",
    "solo_novice__c_am__f1",
)
