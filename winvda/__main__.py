# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Diagnostic and automation command-line interface for winvda."""

import argparse
import json
import sys
import time
from typing import Any, Dict, List, Optional, Union

import winvda
from winvda._win32 import get_window_title


def _emit_json(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2))


def _is_json(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "json", False))


def _parse_desktop_target(raw: str) -> Union[int, str]:
    try:
        return int(raw)
    except ValueError:
        return raw


def _parse_hwnd(raw: str) -> int:
    val = str(raw).strip()
    try:
        if val.lower().startswith("0x"):
            return int(val, 16)
        return int(val)
    except ValueError:
        raise winvda.VdaError(f"Invalid HWND format: '{raw}'")


def _resolve_hwnd(args: argparse.Namespace) -> int:
    delay = float(getattr(args, "delay", 0.0) or 0.0)
    if delay > 0:
        stream = sys.stderr if _is_json(args) else sys.stdout
        print(f"Waiting {delay:.1f}s before capturing foreground window...", file=stream)
        time.sleep(delay)

    root_owner = bool(getattr(args, "root_owner", False))
    raw_hwnd = getattr(args, "hwnd", None)
    if raw_hwnd is not None:
        hwnd = _parse_hwnd(str(raw_hwnd))
        if root_owner and hwnd:
            root = winvda.get_root_owner_window(hwnd)
            return root if root else hwnd
        return hwnd

    hwnd = winvda.get_foreground_window(root_owner=root_owner)
    if not hwnd:
        raise winvda.WindowNotFoundError("No active foreground window found.")
    return hwnd


def _window_label(hwnd: int) -> str:
    title = get_window_title(hwnd)
    return f"'{title}' ({hwnd:#x})" if title else f"HWND {hwnd:#x}"


def cmd_list(args: argparse.Namespace) -> int:
    current = winvda.get_current_desktop()
    desktops = winvda.get_desktops()

    if _is_json(args):
        _emit_json(
            {
                "current": current.to_dict(),
                "count": len(desktops),
                "desktops": [d.to_dict() for d in desktops],
            }
        )
        return 0

    print("=" * 72)
    print(f"  WinVDA Virtual Desktop Status (Total: {len(desktops)})")
    print("=" * 72)
    for d in desktops:
        marker = "-> [ACTIVE]" if d.id == current.id else "           "
        print(f" {marker} Desktop {d.number}: '{d.name}'")
        print(f"             UUID: {d.id}")
    print("=" * 72)
    return 0


def cmd_current(args: argparse.Namespace) -> int:
    cur = winvda.get_current_desktop()
    if _is_json(args):
        _emit_json(cur.to_dict())
        return 0
    print(f"Current Desktop: {cur.number} ('{cur.name}') [{cur.id}]")
    return 0


def cmd_switch(args: argparse.Namespace) -> int:
    target = _parse_desktop_target(args.target)
    winvda.switch_desktop(target)
    if _is_json(args):
        _emit_json({"action": "switch", "target": target})
        return 0
    if isinstance(target, int):
        print(f"Switched to desktop {target}.")
    else:
        print(f"Switched to desktop '{target}'.")
    return 0


def cmd_switch_adjacent(args: argparse.Namespace) -> int:
    desktop = winvda.switch_adjacent_desktop(args.direction, wrap=bool(args.wrap))
    if _is_json(args):
        _emit_json(
            {
                "action": "switch-adjacent",
                "direction": args.direction,
                "wrap": bool(args.wrap),
                "desktop": desktop.to_dict(),
            }
        )
        return 0
    print(f"Switched {args.direction} to desktop {desktop.number} ('{desktop.name}') [{desktop.id}].")
    return 0


def cmd_create(args: argparse.Namespace) -> int:
    new_d = winvda.create_desktop(name=args.name)
    if _is_json(args):
        _emit_json(new_d.to_dict())
        return 0
    print(f"Created new virtual desktop: {new_d.number} ('{new_d.name}') [{new_d.id}]")
    return 0


def cmd_remove(args: argparse.Namespace) -> int:
    target = _parse_desktop_target(args.target)
    fallback = _parse_desktop_target(args.fallback) if args.fallback is not None else None
    winvda.remove_desktop(target, fallback=fallback)
    if _is_json(args):
        _emit_json({"action": "remove", "target": target, "fallback": fallback})
        return 0
    print(f"Removed virtual desktop: {target}.")
    return 0


def cmd_rename(args: argparse.Namespace) -> int:
    target = _parse_desktop_target(args.target)
    winvda.set_desktop_name(target, args.name)
    if _is_json(args):
        _emit_json({"action": "rename", "target": target, "name": args.name})
        return 0
    print(f"Renamed desktop {target} to '{args.name}'.")
    return 0


def cmd_move_desktop(args: argparse.Namespace) -> int:
    target = _parse_desktop_target(args.target)
    index = int(args.index)
    winvda.move_desktop(target, index)
    if _is_json(args):
        _emit_json({"action": "move-desktop", "target": target, "index": index})
        return 0
    print(f"Moved desktop {target} to position {index}.")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    count = winvda.sync_pinned_apps()
    if _is_json(args):
        _emit_json({"action": "sync", "views_updated": count})
        return 0
    print(f"Synchronized pinned multi-window applications. Views updated: {count}.")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    view = winvda.get_window_view(hwnd)
    if _is_json(args):
        _emit_json(view.to_dict())
        return 0
    print(f"HWND: {view.hwnd:#x}")
    print(f"Title: {view.title}")
    print(f"App ID: {view.app_id}")
    print(f"Base App ID: {view.base_app_id}")
    print(f"Desktop ID: {view.desktop_id}")
    print(f"Pinned: {view.is_pinned}")
    print(f"App Pinned: {view.is_app_pinned}")
    print(f"XAML Island: {view.is_xaml_island}")
    return 0


def cmd_windows(args: argparse.Namespace) -> int:
    if args.pinned:
        wins = winvda.get_pinned_windows()
    elif args.desktop is not None:
        target = _parse_desktop_target(args.desktop)
        wins = winvda.get_desktop_windows(target, include_pinned=bool(args.include_pinned))
    else:
        wins = winvda.get_windows()

    if _is_json(args):
        _emit_json({"count": len(wins), "windows": [w.to_dict() for w in wins]})
        return 0

    print(f"Windows ({len(wins)}):")
    for w in wins:
        flags: List[str] = []
        if w.is_pinned:
            flags.append("PIN")
        if w.is_app_pinned:
            flags.append("APP")
        if w.is_xaml_island:
            flags.append("XAML")
        flag_str = f" [{','.join(flags)}]" if flags else ""
        desk_str = str(w.desktop_id) if w.desktop_id else "-"
        print(f"  {w.hwnd:#010x}  {desk_str}  {w.title}{flag_str}")
    return 0


def cmd_move_window(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    target = _parse_desktop_target(args.target)
    winvda.move_window_to_desktop(hwnd, target)
    if _is_json(args):
        _emit_json({"action": "move-window", "hwnd": hwnd, "target": target})
        return 0
    print(f"Moved window {_window_label(hwnd)} to desktop {target}.")
    return 0


def cmd_switch_move(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    target = _parse_desktop_target(args.target)
    winvda.switch_and_move_window(hwnd, target)
    if _is_json(args):
        _emit_json({"action": "switch-move", "hwnd": hwnd, "target": target})
        return 0
    print(f"Moved window {_window_label(hwnd)} to desktop {target} and switched to it.")
    return 0


def cmd_can_move(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    movable = winvda.can_move_window(hwnd)
    if _is_json(args):
        _emit_json({"hwnd": hwnd, "can_move": movable})
        return 0
    state = "can" if movable else "cannot"
    print(f"Window {_window_label(hwnd)} {state} move between virtual desktops.")
    return 0


def cmd_pin_window(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    winvda.pin_window(hwnd)
    if _is_json(args):
        _emit_json({"action": "pin-window", "hwnd": hwnd, "is_pinned": True})
        return 0
    print(f"Pinned window {_window_label(hwnd)} to all virtual desktops.")
    return 0


def cmd_unpin_window(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    winvda.unpin_window(hwnd)
    if _is_json(args):
        _emit_json({"action": "unpin-window", "hwnd": hwnd, "is_pinned": False})
        return 0
    print(f"Unpinned window {_window_label(hwnd)} from all virtual desktops.")
    return 0


def cmd_toggle_pin_window(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    new_state = winvda.toggle_pin_window(hwnd)
    if _is_json(args):
        _emit_json({"action": "toggle-pin-window", "hwnd": hwnd, "is_pinned": new_state})
        return 0
    verb = "Pinned" if new_state else "Unpinned"
    print(f"{verb} window {_window_label(hwnd)}.")
    return 0


def cmd_pin_app(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    winvda.pin_app(hwnd)
    if _is_json(args):
        _emit_json({"action": "pin-app", "hwnd": hwnd, "is_app_pinned": True})
        return 0
    print(f"Pinned application {_window_label(hwnd)} across all virtual desktops.")
    return 0


def cmd_unpin_app(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    winvda.unpin_app(hwnd)
    if _is_json(args):
        _emit_json({"action": "unpin-app", "hwnd": hwnd, "is_app_pinned": False})
        return 0
    print(f"Unpinned application {_window_label(hwnd)} from all virtual desktops.")
    return 0


def cmd_toggle_pin_app(args: argparse.Namespace) -> int:
    hwnd = _resolve_hwnd(args)
    new_state = winvda.toggle_pin_app(hwnd)
    if _is_json(args):
        _emit_json({"action": "toggle-pin-app", "hwnd": hwnd, "is_app_pinned": new_state})
        return 0
    verb = "Pinned" if new_state else "Unpinned"
    print(f"{verb} application {_window_label(hwnd)}.")
    return 0


def cmd_pin_windows(args: argparse.Namespace) -> int:
    hwnds = [_parse_hwnd(h) for h in args.hwnds]
    count = winvda.pin_windows(
        hwnds,
        ignore_missing=bool(args.ignore_missing),
        root_owner=bool(args.root_owner),
    )
    if _is_json(args):
        _emit_json({"action": "pin-windows", "count": count})
        return 0
    print(f"Pinned {count} window(s) to all virtual desktops.")
    return 0


def cmd_unpin_windows(args: argparse.Namespace) -> int:
    hwnds = [_parse_hwnd(h) for h in args.hwnds]
    count = winvda.unpin_windows(
        hwnds,
        ignore_missing=bool(args.ignore_missing),
        root_owner=bool(args.root_owner),
    )
    if _is_json(args):
        _emit_json({"action": "unpin-windows", "count": count})
        return 0
    print(f"Unpinned {count} window(s) from all virtual desktops.")
    return 0


def cmd_move_windows(args: argparse.Namespace) -> int:
    target = _parse_desktop_target(args.target)
    hwnds = [_parse_hwnd(h) for h in args.hwnds]
    count = winvda.move_windows_to_desktop(
        hwnds,
        target,
        ignore_missing=bool(args.ignore_missing),
        root_owner=bool(args.root_owner),
    )
    if _is_json(args):
        _emit_json({"action": "move-windows", "target": target, "count": count})
        return 0
    print(f"Moved {count} window(s) to desktop {target}.")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    json_parent = argparse.ArgumentParser(add_help=False)
    json_parent.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Emit machine-readable JSON output",
    )

    window_parent = argparse.ArgumentParser(add_help=False)
    window_parent.add_argument(
        "--hwnd",
        "-w",
        help="Window handle in hex or decimal (defaults to active foreground window)",
    )
    window_parent.add_argument(
        "--delay",
        "-d",
        type=float,
        default=0.0,
        help="Seconds to wait before capturing active foreground window",
    )
    window_parent.add_argument(
        "--root-owner",
        "-r",
        action="store_true",
        default=False,
        help="Normalize owned dialogs or popups via GA_ROOTOWNER",
    )

    batch_window_parent = argparse.ArgumentParser(add_help=False)
    batch_window_parent.add_argument(
        "--ignore-missing",
        action="store_true",
        default=False,
        help="Skip invalid, destroyed, or viewless HWNDs instead of failing",
    )
    batch_window_parent.add_argument(
        "--root-owner",
        "-r",
        action="store_true",
        default=False,
        help="Normalize owned dialogs or popups via GA_ROOTOWNER",
    )

    parser = argparse.ArgumentParser(prog="winvda", description="WinVDA CLI management tool")
    parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Emit machine-readable JSON output",
    )
    subparsers = parser.add_subparsers(dest="command", help="Subcommand to execute")

    sub_list = subparsers.add_parser("list", parents=[json_parent], help="List all virtual desktops")
    sub_list.set_defaults(func=cmd_list)

    sub_cur = subparsers.add_parser(
        "current",
        parents=[json_parent],
        help="Show the currently active virtual desktop",
    )
    sub_cur.set_defaults(func=cmd_current)

    sub_switch = subparsers.add_parser(
        "switch",
        parents=[json_parent],
        help="Switch to a virtual desktop (by index, name, or UUID)",
    )
    sub_switch.add_argument("target", help="Desktop number, name, or UUID")
    sub_switch.set_defaults(func=cmd_switch)

    sub_adj = subparsers.add_parser(
        "switch-adjacent",
        parents=[json_parent],
        help="Switch to the adjacent virtual desktop (left or right)",
    )
    sub_adj.add_argument("direction", choices=["left", "right"], help="Adjacent direction")
    sub_adj.add_argument("--wrap", action="store_true", default=False, help="Wrap around at boundaries")
    sub_adj.set_defaults(func=cmd_switch_adjacent)

    sub_create = subparsers.add_parser("create", parents=[json_parent], help="Create a new virtual desktop")
    sub_create.add_argument("--name", "-n", default=None, help="Optional name for the new desktop")
    sub_create.set_defaults(func=cmd_create)

    sub_remove = subparsers.add_parser("remove", parents=[json_parent], help="Remove a virtual desktop")
    sub_remove.add_argument("target", help="Desktop number, name, or UUID to remove")
    sub_remove.add_argument(
        "--fallback",
        "-f",
        default=None,
        help="Optional fallback desktop number, name, or UUID",
    )
    sub_remove.set_defaults(func=cmd_remove)

    sub_rename = subparsers.add_parser("rename", parents=[json_parent], help="Rename a virtual desktop")
    sub_rename.add_argument("target", help="Desktop number, name, or UUID")
    sub_rename.add_argument("name", help="New name for the desktop")
    sub_rename.set_defaults(func=cmd_rename)

    sub_move_d = subparsers.add_parser(
        "move-desktop",
        parents=[json_parent],
        help="Reorder a virtual desktop to a 1-based position",
    )
    sub_move_d.add_argument("target", help="Desktop number, name, or UUID")
    sub_move_d.add_argument("index", type=int, help="Target 1-based desktop position")
    sub_move_d.set_defaults(func=cmd_move_desktop)

    sub_sync = subparsers.add_parser(
        "sync",
        parents=[json_parent],
        help="Synchronize multi-window application pinning",
    )
    sub_sync.set_defaults(func=cmd_sync)

    sub_inspect = subparsers.add_parser(
        "inspect",
        parents=[json_parent, window_parent],
        help="Inspect shell view metadata for a window",
    )
    sub_inspect.set_defaults(func=cmd_inspect)

    sub_windows = subparsers.add_parser(
        "windows",
        parents=[json_parent],
        help="List managed shell windows",
    )
    win_filter = sub_windows.add_mutually_exclusive_group()
    win_filter.add_argument("--desktop", default=None, help="Filter windows on a specific desktop")
    win_filter.add_argument("--pinned", action="store_true", default=False, help="List only pinned windows")
    sub_windows.add_argument(
        "--include-pinned",
        action="store_true",
        default=False,
        help="Include pinned windows when filtering with --desktop",
    )
    sub_windows.set_defaults(func=cmd_windows)

    sub_move_w = subparsers.add_parser(
        "move-window",
        parents=[json_parent, window_parent],
        help="Move a window to a target virtual desktop",
    )
    sub_move_w.add_argument("target", help="Target desktop number, name, or UUID")
    sub_move_w.set_defaults(func=cmd_move_window)

    sub_switch_move = subparsers.add_parser(
        "switch-move",
        parents=[json_parent, window_parent],
        help="Move a window to a target virtual desktop and switch to it",
    )
    sub_switch_move.add_argument("target", help="Target desktop number, name, or UUID")
    sub_switch_move.set_defaults(func=cmd_switch_move)

    sub_can_move = subparsers.add_parser(
        "can-move",
        parents=[json_parent, window_parent],
        help="Check whether a window can be moved across virtual desktops",
    )
    sub_can_move.set_defaults(func=cmd_can_move)

    sub_pin_w = subparsers.add_parser(
        "pin-window",
        parents=[json_parent, window_parent],
        help="Pin a window across all virtual desktops (defaults to foreground window)",
    )
    sub_pin_w.set_defaults(func=cmd_pin_window)

    sub_unpin_w = subparsers.add_parser(
        "unpin-window",
        parents=[json_parent, window_parent],
        help="Unpin a window from all virtual desktops (defaults to foreground window)",
    )
    sub_unpin_w.set_defaults(func=cmd_unpin_window)

    sub_toggle_w = subparsers.add_parser(
        "toggle-pin-window",
        parents=[json_parent, window_parent],
        help="Toggle pinned state for a window (defaults to foreground window)",
    )
    sub_toggle_w.set_defaults(func=cmd_toggle_pin_window)

    sub_pin_a = subparsers.add_parser(
        "pin-app",
        parents=[json_parent, window_parent],
        help="Pin an application across all virtual desktops (defaults to foreground window)",
    )
    sub_pin_a.set_defaults(func=cmd_pin_app)

    sub_unpin_a = subparsers.add_parser(
        "unpin-app",
        parents=[json_parent, window_parent],
        help="Unpin an application from all virtual desktops (defaults to foreground window)",
    )
    sub_unpin_a.set_defaults(func=cmd_unpin_app)

    sub_toggle_a = subparsers.add_parser(
        "toggle-pin-app",
        parents=[json_parent, window_parent],
        help="Toggle pinned state for an application (defaults to foreground window)",
    )
    sub_toggle_a.set_defaults(func=cmd_toggle_pin_app)

    sub_pin_ws = subparsers.add_parser(
        "pin-windows",
        parents=[json_parent, batch_window_parent],
        help="Pin multiple windows in a single COM session",
    )
    sub_pin_ws.add_argument("hwnds", nargs="+", help="Window handles in hex or decimal")
    sub_pin_ws.set_defaults(func=cmd_pin_windows)

    sub_unpin_ws = subparsers.add_parser(
        "unpin-windows",
        parents=[json_parent, batch_window_parent],
        help="Unpin multiple windows in a single COM session",
    )
    sub_unpin_ws.add_argument("hwnds", nargs="+", help="Window handles in hex or decimal")
    sub_unpin_ws.set_defaults(func=cmd_unpin_windows)

    sub_move_ws = subparsers.add_parser(
        "move-windows",
        parents=[json_parent, batch_window_parent],
        help="Move multiple windows to a target desktop in a single COM session",
    )
    sub_move_ws.add_argument("target", help="Target desktop number, name, or UUID")
    sub_move_ws.add_argument("hwnds", nargs="+", help="Window handles in hex or decimal")
    sub_move_ws.set_defaults(func=cmd_move_windows)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    parser = _build_parser()
    if not argv:
        parser.print_help()
        return 0

    parsed = parser.parse_args(argv)
    if hasattr(parsed, "func"):
        try:
            return int(parsed.func(parsed))
        except (winvda.VdaError, ValueError) as e:
            if _is_json(parsed):
                print(json.dumps({"error": type(e).__name__, "message": str(e)}), file=sys.stderr)
            else:
                print(f"WinVDA Error: {e}", file=sys.stderr)
            return 1
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
