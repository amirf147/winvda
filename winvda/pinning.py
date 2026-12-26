# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Window and multi-window application pinning with native Task View parity.

This module resolves the sub-AUMID isolation defect where applications hosted
inside XAML Islands or detached frames (such as Windows Terminal or modern IDEs)
receive per-window identifiers (~Wh~w<HEX_HWND>).

It implements the native Task View execution path discovered in twinui.pcshell.dll:
1. Canonical base package registration in IVirtualDesktopPinnedApps::PinAppID.
2. Individual sub-view pinning via IVirtualDesktopPinnedApps::PinView.
3. Desktop switch synchronization via sync_pinned_apps().
"""

from typing import Iterable, List, Optional

from winvda._backends import (
    ComPinningBackend,
    ComViewService,
    PinningBackend,
    normalize_base_app_id,
)
from winvda.types import WindowView

_default_view_service = ComViewService()
_default_backend = ComPinningBackend(view_service=_default_view_service)


def _get_backend(backend: Optional[PinningBackend] = None) -> PinningBackend:
    return backend if backend is not None else _default_backend


def get_window_view(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> WindowView:
    """Retrieve the WindowView value object for a specific top-level window handle."""
    return _get_backend(_backend).get_window_view(hwnd)


def is_window_pinned(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> bool:
    """Check whether an individual window is pinned to all virtual desktops."""
    return _get_backend(_backend).is_window_pinned(hwnd)


def pin_window(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> None:
    """Pin an individual window to appear on all virtual desktops."""
    _get_backend(_backend).pin_window(hwnd)


def unpin_window(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> None:
    """Unpin an individual window from all virtual desktops."""
    _get_backend(_backend).unpin_window(hwnd)


def toggle_pin_window(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> bool:
    """Toggle the pinned state of an individual window. Returns the new pinned state."""
    return _get_backend(_backend).toggle_pin_window(hwnd)


def is_app_pinned(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> bool:
    """Check whether the application owning the window is pinned across all desktops.

    For windows without an Application User Model ID (AUMID), falls back to
    window-level pinned state to match pin_app(), unpin_app(), and toggle_pin_app().
    """
    return _get_backend(_backend).is_app_pinned(hwnd)


def pin_app(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> None:
    """Pin an entire application and all its current and future windows across all desktops.

    Implements native Task View parity:
    1. Registers canonical base_app_id via PinAppID.
    2. Enumerates all active application views and invokes PinView on each sibling view.
    """
    _get_backend(_backend).pin_app(hwnd)


def unpin_app(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> None:
    """Unpin an entire application from all virtual desktops."""
    _get_backend(_backend).unpin_app(hwnd)


def toggle_pin_app(hwnd: int, *, _backend: Optional[PinningBackend] = None) -> bool:
    """Toggle the pinned state of an entire application. Returns the new pinned state."""
    return _get_backend(_backend).toggle_pin_app(hwnd)


def sync_pinned_apps(*, _backend: Optional[PinningBackend] = None) -> int:
    """Reconcile newly opened secondary windows of pinned applications.

    Returns the count of views that were updated to pinned status.
    """
    return _get_backend(_backend).sync_pinned_apps()


def get_windows(*, _backend: Optional[PinningBackend] = None) -> List[WindowView]:
    """Enumerate all managed shell windows in z-order."""
    return _get_backend(_backend).get_windows()


def get_pinned_windows(*, _backend: Optional[PinningBackend] = None) -> List[WindowView]:
    """Enumerate all pinned shell windows (view-pinned or app-pinned)."""
    return _get_backend(_backend).get_pinned_windows()


def pin_windows(
    hwnds: Iterable[int],
    *,
    ignore_missing: bool = False,
    root_owner: bool = False,
    _backend: Optional[PinningBackend] = None,
) -> int:
    """Pin multiple top-level windows to all desktops in a single COM session."""
    return _get_backend(_backend).pin_windows(
        hwnds,
        ignore_missing=ignore_missing,
        root_owner=root_owner,
    )


def unpin_windows(
    hwnds: Iterable[int],
    *,
    ignore_missing: bool = False,
    root_owner: bool = False,
    _backend: Optional[PinningBackend] = None,
) -> int:
    """Unpin multiple top-level windows from all desktops in a single COM session."""
    return _get_backend(_backend).unpin_windows(
        hwnds,
        ignore_missing=ignore_missing,
        root_owner=root_owner,
    )


__all__ = [
    "get_pinned_windows",
    "get_window_view",
    "get_windows",
    "is_app_pinned",
    "is_window_pinned",
    "normalize_base_app_id",
    "pin_app",
    "pin_window",
    "pin_windows",
    "sync_pinned_apps",
    "toggle_pin_app",
    "toggle_pin_window",
    "unpin_app",
    "unpin_window",
    "unpin_windows",
]
