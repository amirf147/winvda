# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Protocol definitions for pluggable and testable WinVDA backend adapters."""

from typing import List, Optional, Protocol, Union
from uuid import UUID

from winvda.types import VirtualDesktop, WindowView

DesktopTarget = Union[VirtualDesktop, UUID, int, str]


class DesktopBackend(Protocol):
    """Abstract contract for virtual desktop management operations."""

    def get_desktops(self) -> List[VirtualDesktop]: ...

    def get_current_desktop(self) -> VirtualDesktop: ...

    def switch_desktop(self, target: DesktopTarget) -> None: ...

    def create_desktop(self, name: Optional[str] = None) -> VirtualDesktop: ...

    def remove_desktop(
        self,
        target: DesktopTarget,
        fallback: Optional[DesktopTarget] = None,
    ) -> None: ...

    def set_desktop_name(self, target: DesktopTarget, name: str) -> None: ...

    def move_window_to_desktop(self, hwnd: int, target: DesktopTarget) -> None: ...


class PinningBackend(Protocol):
    """Abstract contract for window and multi-window application pinning operations."""

    def get_window_view(self, hwnd: int) -> WindowView: ...

    def pin_window(self, hwnd: int) -> None: ...

    def unpin_window(self, hwnd: int) -> None: ...

    def toggle_pin_window(self, hwnd: int) -> bool: ...

    def pin_app(self, hwnd: int) -> None: ...

    def unpin_app(self, hwnd: int) -> None: ...

    def toggle_pin_app(self, hwnd: int) -> bool: ...

    def sync_pinned_apps(self) -> int: ...
