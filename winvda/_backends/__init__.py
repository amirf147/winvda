# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Internal backend adapter package for WinVDA."""

from winvda._backends.desktop import ComDesktopBackend, resolve_desktop_uuid
from winvda._backends.pinning import ComPinningBackend
from winvda._backends.protocols import AdjacentDirection, DesktopBackend, DesktopTarget, PinningBackend
from winvda._backends.views import ComViewService, normalize_base_app_id, normalize_hwnd_batch

__all__ = [
    "AdjacentDirection",
    "ComDesktopBackend",
    "ComPinningBackend",
    "ComViewService",
    "DesktopBackend",
    "DesktopTarget",
    "PinningBackend",
    "normalize_base_app_id",
    "normalize_hwnd_batch",
    "resolve_desktop_uuid",
]
