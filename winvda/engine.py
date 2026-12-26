# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Call-scoped transient MTA execution engine for Windows Virtual Desktops.

This module provides the core desktop management functions. Every function
delegates to a call-scoped COM backend that acquires fresh COM pointers inside
its call scope, executes atomically, and releases all pointers immediately.
No COM interface pointers are ever persisted across function calls.
"""

from typing import Iterable, List, Optional, Union
from uuid import UUID

from winvda._backends import AdjacentDirection, ComDesktopBackend, DesktopBackend
from winvda.types import VirtualDesktop, WindowView

_default_backend = ComDesktopBackend()


def _get_backend(backend: Optional[DesktopBackend] = None) -> DesktopBackend:
    return backend if backend is not None else _default_backend


def get_desktops(*, _backend: Optional[DesktopBackend] = None) -> List[VirtualDesktop]:
    """Enumerate all existing virtual desktops as immutable value objects."""
    return _get_backend(_backend).get_desktops()


def get_current_desktop(*, _backend: Optional[DesktopBackend] = None) -> VirtualDesktop:
    """Retrieve the currently active virtual desktop as an immutable value object."""
    return _get_backend(_backend).get_current_desktop()


def switch_desktop(
    target: Union[VirtualDesktop, UUID, int, str],
    *,
    _backend: Optional[DesktopBackend] = None,
) -> None:
    """Switch the active view to the specified virtual desktop."""
    _get_backend(_backend).switch_desktop(target)


def create_desktop(
    name: Optional[str] = None,
    *,
    _backend: Optional[DesktopBackend] = None,
) -> VirtualDesktop:
    """Create a new virtual desktop, optionally assigning a custom name."""
    return _get_backend(_backend).create_desktop(name=name)


def remove_desktop(
    target: Union[VirtualDesktop, UUID, int, str],
    fallback: Optional[Union[VirtualDesktop, UUID, int, str]] = None,
    *,
    _backend: Optional[DesktopBackend] = None,
) -> None:
    """Remove a virtual desktop, moving its windows to a fallback desktop."""
    _get_backend(_backend).remove_desktop(target, fallback=fallback)


def set_desktop_name(
    target: Union[VirtualDesktop, UUID, int, str],
    name: str,
    *,
    _backend: Optional[DesktopBackend] = None,
) -> None:
    """Rename an existing virtual desktop."""
    _get_backend(_backend).set_desktop_name(target, name)


def move_window_to_desktop(
    hwnd: int,
    target: Union[VirtualDesktop, UUID, int, str],
    *,
    _backend: Optional[DesktopBackend] = None,
) -> None:
    """Move a specific top-level window to a target virtual desktop."""
    _get_backend(_backend).move_window_to_desktop(hwnd, target)


def switch_adjacent_desktop(
    direction: AdjacentDirection,
    *,
    wrap: bool = False,
    _backend: Optional[DesktopBackend] = None,
) -> VirtualDesktop:
    """Switch the active view to the adjacent ('left' or 'right') virtual desktop."""
    return _get_backend(_backend).switch_adjacent_desktop(direction, wrap=wrap)


def move_desktop(
    target: Union[VirtualDesktop, UUID, int, str],
    index: int,
    *,
    _backend: Optional[DesktopBackend] = None,
) -> None:
    """Reorder an existing virtual desktop to a 1-based position."""
    _get_backend(_backend).move_desktop(target, index)


def can_move_window(
    hwnd: int,
    *,
    _backend: Optional[DesktopBackend] = None,
) -> bool:
    """Query whether a top-level window can be moved across virtual desktops."""
    return _get_backend(_backend).can_move_window(hwnd)


def move_windows_to_desktop(
    hwnds: Iterable[int],
    target: Union[VirtualDesktop, UUID, int, str],
    *,
    ignore_missing: bool = False,
    root_owner: bool = False,
    _backend: Optional[DesktopBackend] = None,
) -> int:
    """Move multiple top-level windows to a target desktop in a single COM session."""
    return _get_backend(_backend).move_windows_to_desktop(
        hwnds,
        target,
        ignore_missing=ignore_missing,
        root_owner=root_owner,
    )


def switch_and_move_window(
    hwnd: int,
    target: Union[VirtualDesktop, UUID, int, str],
    *,
    _backend: Optional[DesktopBackend] = None,
) -> None:
    """Move a top-level window to a target desktop and switch to it in a single COM session."""
    _get_backend(_backend).switch_and_move_window(hwnd, target)


def get_desktop_windows(
    target: Union[VirtualDesktop, UUID, int, str],
    *,
    include_pinned: bool = False,
    _backend: Optional[DesktopBackend] = None,
) -> List[WindowView]:
    """Enumerate shell windows residing on a target virtual desktop."""
    return _get_backend(_backend).get_desktop_windows(target, include_pinned=include_pinned)
