# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Call-scoped transient MTA execution engine for Windows Virtual Desktops.

This module provides the core desktop management functions. Every function
delegates to a call-scoped COM backend that acquires fresh COM pointers inside
its call scope, executes atomically, and releases all pointers immediately.
No COM interface pointers are ever persisted across function calls.
"""

from typing import List, Optional, Union
from uuid import UUID

from winvda._backends import ComDesktopBackend, DesktopBackend
from winvda.types import VirtualDesktop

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
