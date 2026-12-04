"""Tests for PYTOOLBOX_STATE_DIR override in state_dir."""

from pathlib import Path

from pytoolbox.state import state_dir


def test_state_dir_uses_pytoolbox_state_dir_override(tmp_path: Path) -> None:
    custom = tmp_path / "portable-state"
    result = state_dir(
        env={"PYTOOLBOX_STATE_DIR": str(custom), "LOCALAPPDATA": str(tmp_path / "ignored")},
        platform="win32",
        home=tmp_path,
    )
    assert result == custom


def test_state_dir_ignores_empty_pytoolbox_state_dir(tmp_path: Path) -> None:
    local_app_data = tmp_path / "LocalAppData"
    result = state_dir(
        env={"PYTOOLBOX_STATE_DIR": "", "LOCALAPPDATA": str(local_app_data)},
        platform="win32",
        home=tmp_path,
    )
    assert result == local_app_data / "pytoolbox"
