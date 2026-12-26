# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""winvda - Hardened, zero-cached-state Virtual Desktop engine for Windows 10 and 11."""

__version__ = "0.1.1"
__author__ = "Amir Farhadi"
__license__ = "Apache-2.0"

from winvda._win32 import get_foreground_window, get_root_owner_window
from winvda.engine import (
    can_move_window,
    create_desktop,
    get_current_desktop,
    get_desktop_windows,
    get_desktops,
    move_desktop,
    move_window_to_desktop,
    move_windows_to_desktop,
    remove_desktop,
    set_desktop_name,
    switch_adjacent_desktop,
    switch_and_move_window,
    switch_desktop,
)
from winvda.errors import (
    DesktopNotFoundError,
    ShellUnavailableError,
    UnsupportedBuildError,
    VdaComError,
    VdaError,
    WindowNotFoundError,
)
from winvda.pinning import (
    get_pinned_windows,
    get_window_view,
    get_windows,
    is_app_pinned,
    is_window_pinned,
    normalize_base_app_id,
    pin_app,
    pin_window,
    pin_windows,
    sync_pinned_apps,
    toggle_pin_app,
    toggle_pin_window,
    unpin_app,
    unpin_window,
    unpin_windows,
)
from winvda.types import (
    VirtualDesktop,
    WindowView,
)

__all__ = [
    # Metadata
    "__version__",
    "__author__",
    "__license__",
    # Models
    "VirtualDesktop",
    "WindowView",
    # Exceptions
    "VdaError",
    "VdaComError",
    "ShellUnavailableError",
    "DesktopNotFoundError",
    "WindowNotFoundError",
    "UnsupportedBuildError",
    # Engine Operations
    "get_desktops",
    "get_current_desktop",
    "switch_desktop",
    "switch_adjacent_desktop",
    "create_desktop",
    "remove_desktop",
    "move_desktop",
    "set_desktop_name",
    "can_move_window",
    "move_window_to_desktop",
    "move_windows_to_desktop",
    "switch_and_move_window",
    "get_desktop_windows",
    # Pinning & Window Enumeration Operations
    "get_windows",
    "get_pinned_windows",
    "get_window_view",
    "is_window_pinned",
    "pin_window",
    "pin_windows",
    "unpin_window",
    "unpin_windows",
    "toggle_pin_window",
    "is_app_pinned",
    "pin_app",
    "unpin_app",
    "toggle_pin_app",
    "sync_pinned_apps",
    "normalize_base_app_id",
    # Utilities
    "get_foreground_window",
    "get_root_owner_window",
]
