# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Curated COM interface identifiers and vtable slot matrices for Windows 10/11."""

import sys
import uuid
from dataclasses import dataclass
from typing import List, Optional, Tuple

from winvda._win32 import GUID, py_uuid_to_guid
from winvda.errors import UnsupportedBuildError

# Common Well-Known COM Class & Service GUIDs
CLSID_ImmersiveShell = py_uuid_to_guid(uuid.UUID("{C2F03A33-21F5-47FA-B4BB-156362A2F239}"))
IID_IServiceProvider = py_uuid_to_guid(uuid.UUID("{6D5140C1-7436-11CE-8034-00AA006009FA}"))
IID_IApplicationViewCollection = py_uuid_to_guid(uuid.UUID("{1841C6D7-4F9D-42C0-AF41-8747538F10E5}"))
IID_IApplicationView = py_uuid_to_guid(uuid.UUID("{372E1D3B-38D3-42E4-A15B-8AB2B178F513}"))
IID_IVirtualDesktopPinnedApps = py_uuid_to_guid(uuid.UUID("{4CE81583-1E4C-4632-A621-07A53543148F}"))
CLSID_VirtualDesktopPinnedApps = py_uuid_to_guid(uuid.UUID("{B5A399E7-1C87-46B8-88E9-FC5747B171BD}"))
CLSID_VirtualDesktopManagerInternal = py_uuid_to_guid(uuid.UUID("{C5E0CDCA-7B6E-41B2-9FC4-D93975CC467B}"))

# IVirtualDesktopManagerInternal::GetAdjacentDesktop direction constants
ADJACENT_DESKTOP_LEFT = 3
ADJACENT_DESKTOP_RIGHT = 4


@dataclass(frozen=True)
class ApplicationViewCollectionSlots:
    """Vtable slot indices for IApplicationViewCollection."""

    get_views_by_z_order: int = 4
    get_view_for_hwnd: int = 6


@dataclass(frozen=True)
class ApplicationViewSlots:
    """Vtable slot indices for IApplicationView (inherits IInspectable, slots 0..5)."""

    get_thumbnail_window: int = 9
    get_app_user_model_id: int = 17
    get_virtual_desktop_id: int = 25


@dataclass(frozen=True)
class PinnedAppsSlots:
    """Vtable slot indices for IVirtualDesktopPinnedApps."""

    is_app_id_pinned: int = 3
    pin_app_id: int = 4
    unpin_app_id: int = 5
    is_view_pinned: int = 6
    pin_view: int = 7
    unpin_view: int = 8


APP_VIEW_COLLECTION_SLOTS = ApplicationViewCollectionSlots()
APP_VIEW_SLOTS = ApplicationViewSlots()
PINNED_APPS_SLOTS = PinnedAppsSlots()


@dataclass(frozen=True)
class BuildVtableConfig:
    """Vtable slot indices and interface GUIDs for a specific Windows build tier."""

    build_min: int
    build_max: int
    name: str

    manager_iid: GUID
    desktop_iid: GUID

    # Manager slots (IVirtualDesktopManagerInternal / IVirtualDesktopManagerInternal2)
    slot_get_count: int
    slot_move_view_to_desktop: int
    slot_get_current_desktop: int
    slot_get_desktops: int
    slot_switch_desktop: int
    slot_create_desktop: int
    slot_remove_desktop: int
    slot_find_desktop: int
    slot_set_name: Optional[int]

    # Calling convention flags (pre-22H2 Win11 HMONITOR/HWND argument)
    switch_desktop_takes_hwnd: bool
    get_current_takes_hwnd: bool
    get_desktops_takes_hwnd: bool
    create_desktop_takes_hwnd: bool

    # Desktop slots (IVirtualDesktop / IVirtualDesktop2)
    slot_vd_get_id: int
    slot_vd_get_name: Optional[int]

    # Optional UBR, OS generation, and count-parameter metadata
    ubr_min: int = 0
    ubr_max: Optional[int] = None
    windows_version: int = 11
    get_count_takes_hwnd: bool = False

    # Additional IVirtualDesktopManagerInternal slots
    slot_can_view_move_desktops: int = 5
    slot_get_adjacent_desktop: int = 8
    slot_switch_desktop_and_move_foreground_view: Optional[int] = None
    slot_move_desktop: Optional[int] = None
    move_desktop_takes_hwnd: bool = False

    def matches(self, build: int, ubr: int = 0) -> bool:
        """Return True if (build, ubr) falls within this schema's build/UBR range.

        When ubr <= 0 (unknown or omitted), UBR thresholds are not enforced so
        matching falls back to inclusive build bounds.
        """
        if build < self.build_min or build > self.build_max:
            return False
        if ubr > 0:
            if build == self.build_min and ubr < self.ubr_min:
                return False
            if build == self.build_max and self.ubr_max is not None and ubr > self.ubr_max:
                return False
        return True

    def version_distance(self, build: int, ubr: int = 0) -> Tuple[int, int]:
        """Return (build_distance, ubr_distance) from (build, ubr) to this schema's range."""
        if self.matches(build, ubr):
            return (0, 0)
        if build < self.build_min:
            return (self.build_min - build, self.ubr_min)
        if build > self.build_max:
            return (build - self.build_max, 0)
        if build == self.build_min and ubr < self.ubr_min:
            return (0, self.ubr_min - ubr)
        if build == self.build_max and self.ubr_max is not None and ubr > self.ubr_max:
            return (0, ubr - self.ubr_max)
        return (0, 0)


CONFIG_26100 = BuildVtableConfig(
    build_min=22631,
    build_max=99999,
    name="Windows 11 23H2 (KB5034765+) / 24H2+ (Build 26100+)",
    manager_iid=py_uuid_to_guid(uuid.UUID("{53F5CA0B-158F-4124-900C-057158060B27}")),
    desktop_iid=py_uuid_to_guid(uuid.UUID("{3F07F4BE-B107-441A-AF0F-39D82529072C}")),
    slot_get_count=3,
    slot_move_view_to_desktop=4,
    slot_get_current_desktop=6,
    slot_get_desktops=7,
    slot_switch_desktop=9,
    slot_create_desktop=11,
    slot_remove_desktop=13,
    slot_find_desktop=14,
    slot_set_name=16,
    switch_desktop_takes_hwnd=False,
    get_current_takes_hwnd=False,
    get_desktops_takes_hwnd=False,
    create_desktop_takes_hwnd=False,
    slot_vd_get_id=4,
    slot_vd_get_name=5,
    ubr_min=3085,
    slot_can_view_move_desktops=5,
    slot_get_adjacent_desktop=8,
    slot_switch_desktop_and_move_foreground_view=10,
    slot_move_desktop=12,
    move_desktop_takes_hwnd=False,
)

CONFIG_22631 = BuildVtableConfig(
    build_min=22631,
    build_max=22631,
    name="Windows 11 23H2 (Build 22631)",
    manager_iid=py_uuid_to_guid(uuid.UUID("{4970BA3D-FD4E-4647-BEA3-D89076EF4B9C}")),
    desktop_iid=py_uuid_to_guid(uuid.UUID("{3F07F4BE-B107-441A-AF0F-39D82529072C}")),
    slot_get_count=3,
    slot_move_view_to_desktop=4,
    slot_get_current_desktop=6,
    slot_get_desktops=7,
    slot_switch_desktop=9,
    slot_create_desktop=10,
    slot_remove_desktop=12,
    slot_find_desktop=13,
    slot_set_name=15,
    switch_desktop_takes_hwnd=False,
    get_current_takes_hwnd=False,
    get_desktops_takes_hwnd=False,
    create_desktop_takes_hwnd=False,
    slot_vd_get_id=4,
    slot_vd_get_name=5,
    ubr_max=3084,
    slot_can_view_move_desktops=5,
    slot_get_adjacent_desktop=8,
    slot_switch_desktop_and_move_foreground_view=None,
    slot_move_desktop=11,
    move_desktop_takes_hwnd=False,
)

CONFIG_22621 = BuildVtableConfig(
    build_min=22621,
    build_max=22630,
    name="Windows 11 22H2 (Build 22621.2215+)",
    manager_iid=py_uuid_to_guid(uuid.UUID("{A3175F2D-239C-4BD2-8AA0-EEBA8B0B138E}")),
    desktop_iid=py_uuid_to_guid(uuid.UUID("{3F07F4BE-B107-441A-AF0F-39D82529072C}")),
    slot_get_count=3,
    slot_move_view_to_desktop=4,
    slot_get_current_desktop=6,
    slot_get_desktops=7,
    slot_switch_desktop=9,
    slot_create_desktop=10,
    slot_remove_desktop=12,
    slot_find_desktop=13,
    slot_set_name=15,
    switch_desktop_takes_hwnd=False,
    get_current_takes_hwnd=False,
    get_desktops_takes_hwnd=False,
    create_desktop_takes_hwnd=False,
    slot_vd_get_id=4,
    slot_vd_get_name=5,
    ubr_min=2215,
    slot_can_view_move_desktops=5,
    slot_get_adjacent_desktop=8,
    slot_switch_desktop_and_move_foreground_view=None,
    slot_move_desktop=11,
    move_desktop_takes_hwnd=False,
)

CONFIG_22000 = BuildVtableConfig(
    build_min=22000,
    build_max=22621,
    name="Windows 11 21H2 / Early 22H2 (Build 22000)",
    manager_iid=py_uuid_to_guid(uuid.UUID("{B2F925B9-5A0F-4D2E-9F4D-2B1507593C10}")),
    desktop_iid=py_uuid_to_guid(uuid.UUID("{536D3495-B208-4CC9-AE26-DE8111275BF8}")),
    # Slot 7 is GetAllCurrentDesktops(), shifting GetDesktops..SetName by +1 vs later builds
    slot_get_count=3,
    slot_move_view_to_desktop=4,
    slot_get_current_desktop=6,
    slot_get_desktops=8,
    slot_switch_desktop=10,
    slot_create_desktop=11,
    slot_remove_desktop=13,
    slot_find_desktop=14,
    slot_set_name=16,
    switch_desktop_takes_hwnd=True,
    get_current_takes_hwnd=True,
    get_desktops_takes_hwnd=True,
    create_desktop_takes_hwnd=True,
    slot_vd_get_id=4,
    slot_vd_get_name=6,
    ubr_max=2214,
    get_count_takes_hwnd=True,
    slot_can_view_move_desktops=5,
    slot_get_adjacent_desktop=9,
    slot_switch_desktop_and_move_foreground_view=None,
    slot_move_desktop=12,
    move_desktop_takes_hwnd=True,
)

CONFIG_19041 = BuildVtableConfig(
    build_min=19041,
    build_max=21999,
    name="Windows 10 2004 - 22H2 (Build 19041+ v2)",
    manager_iid=py_uuid_to_guid(uuid.UUID("{0F3A72B0-4566-487E-9A33-4ED302F6D6CE}")),
    desktop_iid=py_uuid_to_guid(uuid.UUID("{31EBDE3F-6EC3-4CBD-B9FB-0EF6D09B41F4}")),
    slot_get_count=3,
    slot_move_view_to_desktop=4,
    slot_get_current_desktop=6,
    slot_get_desktops=7,
    slot_switch_desktop=9,
    slot_create_desktop=10,
    slot_remove_desktop=11,
    slot_find_desktop=12,
    slot_set_name=14,
    switch_desktop_takes_hwnd=False,
    get_current_takes_hwnd=False,
    get_desktops_takes_hwnd=False,
    create_desktop_takes_hwnd=False,
    slot_vd_get_id=4,
    slot_vd_get_name=5,
    windows_version=10,
    slot_can_view_move_desktops=5,
    slot_get_adjacent_desktop=8,
    slot_switch_desktop_and_move_foreground_view=None,
    slot_move_desktop=None,
    move_desktop_takes_hwnd=False,
)

CONFIG_14393 = BuildVtableConfig(
    build_min=14393,
    build_max=19040,
    name="Windows 10 1607 - 1909 (Build 14393 v1)",
    manager_iid=py_uuid_to_guid(uuid.UUID("{F31574D6-B682-4CDC-BD56-1827860ABEC6}")),
    desktop_iid=py_uuid_to_guid(uuid.UUID("{FF72FFDD-BE7E-43FC-9C03-AD81681E88E4}")),
    slot_get_count=3,
    slot_move_view_to_desktop=4,
    slot_get_current_desktop=6,
    slot_get_desktops=7,
    slot_switch_desktop=9,
    slot_create_desktop=10,
    slot_remove_desktop=11,
    slot_find_desktop=12,
    slot_set_name=None,
    switch_desktop_takes_hwnd=False,
    get_current_takes_hwnd=False,
    get_desktops_takes_hwnd=False,
    create_desktop_takes_hwnd=False,
    slot_vd_get_id=4,
    slot_vd_get_name=None,
    windows_version=10,
    slot_can_view_move_desktops=5,
    slot_get_adjacent_desktop=8,
    slot_switch_desktop_and_move_foreground_view=None,
    slot_move_desktop=None,
    move_desktop_takes_hwnd=False,
)

ALL_CONFIGS: List[BuildVtableConfig] = [
    CONFIG_26100,
    CONFIG_22631,
    CONFIG_22621,
    CONFIG_22000,
    CONFIG_19041,
    CONFIG_14393,
]


def get_windows_build_and_ubr() -> Tuple[int, int]:
    """Return the active Windows (build, ubr) tuple from the OS version and registry."""
    if sys.platform != "win32":
        raise UnsupportedBuildError("winvda only runs on Windows (win32)")

    build = sys.getwindowsversion().build
    ubr = 0
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "UBR")
            if isinstance(val, int) and val >= 0:
                ubr = val
    except OSError:
        ubr = 0

    return (build, ubr)


def rank_configs_for_build(build: int, ubr: int = 0) -> List[BuildVtableConfig]:
    """Order candidate vtable configs for IID negotiation given an OS (build, ubr) hint.

    Index 0 is the fast-path primary schema; remaining entries are ordered fallbacks
    probed only when IServiceProvider::QueryService returns E_NOINTERFACE.
    """
    min_supported = min(cfg.build_min for cfg in ALL_CONFIGS)
    if build < min_supported:
        raise UnsupportedBuildError(f"Windows build {build} is not supported by winvda")

    order_index = {id(cfg): idx for idx, cfg in enumerate(ALL_CONFIGS)}
    matching = [cfg for cfg in ALL_CONFIGS if cfg.matches(build, ubr)]
    if matching:
        target_version = matching[0].windows_version
    else:
        closest = min(
            ALL_CONFIGS,
            key=lambda cfg: (cfg.version_distance(build, ubr), order_index[id(cfg)]),
        )
        target_version = closest.windows_version

    return sorted(
        ALL_CONFIGS,
        key=lambda cfg: (
            0 if cfg.matches(build, ubr) else 1,
            0 if cfg.windows_version == target_version else 1,
            cfg.version_distance(build, ubr),
            order_index[id(cfg)],
        ),
    )


def get_active_build_config() -> BuildVtableConfig:
    """Detect the host Windows build/UBR and return the primary candidate vtable configuration."""
    build, ubr = get_windows_build_and_ubr()
    return rank_configs_for_build(build, ubr)[0]
