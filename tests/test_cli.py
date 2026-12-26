# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Unit tests for winvda command-line interface parsing and JSON output."""

import argparse
import json
from uuid import UUID

import pytest

import winvda
from winvda.__main__ import _resolve_hwnd, main
from winvda.errors import VdaError, WindowNotFoundError
from winvda.types import VirtualDesktop, WindowView

D1 = VirtualDesktop(id=UUID("11111111-1111-1111-1111-111111111111"), number=1, name="Main")
D2 = VirtualDesktop(id=UUID("22222222-2222-2222-2222-222222222222"), number=2, name="Work")
W1 = WindowView(
    hwnd=0x1234,
    title="Editor",
    app_id="App.Editor",
    base_app_id="App.Editor",
    desktop_id=D1.id,
    is_pinned=False,
    is_app_pinned=False,
)
W2 = WindowView(
    hwnd=0x5678,
    title="Terminal",
    app_id="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App~Wh~w0001",
    base_app_id="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App",
    desktop_id=D2.id,
    is_pinned=True,
    is_app_pinned=True,
)


def test_cli_help(capsys):
    ret = main([])
    assert ret == 0
    captured = capsys.readouterr()
    assert "pin-window" in captured.out
    assert "pin-app" in captured.out
    assert "inspect" in captured.out
    assert "windows" in captured.out
    assert "move-windows" in captured.out


def test_cli_invalid_hwnd():
    args = argparse.Namespace(hwnd="not_a_number", delay=0.0)
    with pytest.raises(VdaError, match="Invalid HWND format"):
        _resolve_hwnd(args)


def test_cli_hex_hwnd():
    args = argparse.Namespace(hwnd="0x1234", delay=0.0)
    assert _resolve_hwnd(args) == 0x1234


def test_cli_decimal_hwnd():
    args = argparse.Namespace(hwnd="4660", delay=0.0)
    assert _resolve_hwnd(args) == 4660


def test_cli_resolve_hwnd_root_owner_and_delay_stderr(monkeypatch, capsys):
    monkeypatch.setattr(winvda, "get_root_owner_window", lambda hwnd: 0x1000 if hwnd == 0x2000 else 0)
    monkeypatch.setattr(winvda, "get_foreground_window", lambda root_owner=False: 0x3000 if root_owner else 0x3001)
    monkeypatch.setattr("winvda.__main__.time.sleep", lambda _s: None)

    args_explicit = argparse.Namespace(hwnd="0x2000", delay=0.5, root_owner=True, json=True)
    assert _resolve_hwnd(args_explicit) == 0x1000
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Waiting 0.5s" in captured.err

    args_fg = argparse.Namespace(hwnd=None, delay=0.0, root_owner=True, json=False)
    assert _resolve_hwnd(args_fg) == 0x3000


def test_cli_desktop_commands_and_json_flag_positions(monkeypatch, capsys):
    monkeypatch.setattr(winvda, "get_current_desktop", lambda: D1)
    monkeypatch.setattr(winvda, "get_desktops", lambda: [D1, D2])
    monkeypatch.setattr(winvda, "switch_desktop", lambda target: None)
    monkeypatch.setattr(winvda, "switch_adjacent_desktop", lambda direction, wrap=False: D2)
    monkeypatch.setattr(winvda, "create_desktop", lambda name=None: D2)
    monkeypatch.setattr(winvda, "remove_desktop", lambda target, fallback=None: None)
    monkeypatch.setattr(winvda, "set_desktop_name", lambda target, name: None)
    monkeypatch.setattr(winvda, "move_desktop", lambda target, index: None)
    monkeypatch.setattr(winvda, "sync_pinned_apps", lambda: 3)

    # --json before subcommand
    assert main(["--json", "list"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 2
    assert payload["current"]["number"] == 1

    # --json after subcommand
    assert main(["current", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "Main"

    assert main(["switch", "2", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["target"] == 2

    assert main(["switch-adjacent", "right", "--wrap", "--json"]) == 0
    adj = json.loads(capsys.readouterr().out)
    assert adj["direction"] == "right" and adj["wrap"] is True and adj["desktop"]["number"] == 2

    assert main(["create", "--name", "Work", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == str(D2.id)

    assert main(["remove", "2", "--fallback", "1", "--json"]) == 0
    rem = json.loads(capsys.readouterr().out)
    assert rem["target"] == 2 and rem["fallback"] == 1

    assert main(["rename", "2", "Coding", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "Coding"

    assert main(["move-desktop", "2", "1", "--json"]) == 0
    mv = json.loads(capsys.readouterr().out)
    assert mv["target"] == 2 and mv["index"] == 1

    assert main(["sync", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["views_updated"] == 3


def test_cli_window_and_batch_commands(monkeypatch, capsys):
    captured_calls = {}

    monkeypatch.setattr("winvda.__main__.get_window_title", lambda hwnd: "Editor")
    monkeypatch.setattr(winvda, "get_window_view", lambda hwnd: W1)
    monkeypatch.setattr(winvda, "get_windows", lambda: [W1, W2])
    monkeypatch.setattr(winvda, "get_pinned_windows", lambda: [W2])
    monkeypatch.setattr(
        winvda,
        "get_desktop_windows",
        lambda target, include_pinned=False: [W1, W2] if include_pinned else [W1],
    )
    monkeypatch.setattr(winvda, "move_window_to_desktop", lambda hwnd, target: None)
    monkeypatch.setattr(winvda, "switch_and_move_window", lambda hwnd, target: None)
    monkeypatch.setattr(winvda, "can_move_window", lambda hwnd: True)
    monkeypatch.setattr(winvda, "pin_window", lambda hwnd: None)
    monkeypatch.setattr(winvda, "unpin_window", lambda hwnd: None)
    monkeypatch.setattr(winvda, "toggle_pin_window", lambda hwnd: True)
    monkeypatch.setattr(winvda, "pin_app", lambda hwnd: None)
    monkeypatch.setattr(winvda, "unpin_app", lambda hwnd: None)
    monkeypatch.setattr(winvda, "toggle_pin_app", lambda hwnd: False)

    def _pin_ws(hwnds, ignore_missing=False, root_owner=False):
        captured_calls["pin_windows"] = (hwnds, ignore_missing, root_owner)
        return len(hwnds)

    def _unpin_ws(hwnds, ignore_missing=False, root_owner=False):
        captured_calls["unpin_windows"] = (hwnds, ignore_missing, root_owner)
        return len(hwnds)

    def _move_ws(hwnds, target, ignore_missing=False, root_owner=False):
        captured_calls["move_windows"] = (hwnds, target, ignore_missing, root_owner)
        return len(hwnds)

    monkeypatch.setattr(winvda, "pin_windows", _pin_ws)
    monkeypatch.setattr(winvda, "unpin_windows", _unpin_ws)
    monkeypatch.setattr(winvda, "move_windows_to_desktop", _move_ws)

    assert main(["inspect", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["hwnd"] == 0x1234

    assert main(["windows", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 2

    assert main(["windows", "--pinned", "--json"]) == 0
    assert [w["hwnd"] for w in json.loads(capsys.readouterr().out)["windows"]] == [0x5678]

    assert main(["windows", "--desktop", "1", "--include-pinned", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 2

    with pytest.raises(SystemExit):
        main(["windows", "--pinned", "--desktop", "1"])

    assert main(["move-window", "2", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["target"] == 2

    assert main(["switch-move", "2", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "switch-move"

    assert main(["can-move", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["can_move"] is True

    assert main(["pin-window", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["is_pinned"] is True

    assert main(["unpin-window", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["is_pinned"] is False

    assert main(["toggle-pin-window", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["is_pinned"] is True

    assert main(["pin-app", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["is_app_pinned"] is True

    assert main(["unpin-app", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["is_app_pinned"] is False

    assert main(["toggle-pin-app", "--hwnd", "0x1234", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["is_app_pinned"] is False

    assert main(["pin-windows", "0x10", "32", "--ignore-missing", "--root-owner", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 2
    assert captured_calls["pin_windows"] == ([0x10, 32], True, True)

    assert main(["unpin-windows", "0x10", "--json"]) == 0
    assert captured_calls["unpin_windows"] == ([0x10], False, False)

    assert main(["move-windows", "2", "0x10", "0x20", "--ignore-missing", "--json"]) == 0
    assert captured_calls["move_windows"] == ([0x10, 0x20], 2, True, False)


def test_cli_error_formatting_plain_and_json(monkeypatch, capsys):
    def _boom(_hwnd):
        raise WindowNotFoundError("Missing window")

    monkeypatch.setattr(winvda, "get_window_view", _boom)

    assert main(["inspect", "--hwnd", "0x9999"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "WinVDA Error: Missing window" in captured.err

    assert main(["inspect", "--hwnd", "0x9999", "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err = json.loads(captured.err)
    assert err["error"] == "WindowNotFoundError"
    assert err["message"] == "Missing window"
