# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""COM adapter for IApplicationViewCollection and IApplicationView inspection.

Centralizes view lookup, z-order enumeration, HWND resolution, AUMID extraction,
and virtual desktop ID queries so pinning, desktop moves, and future modules
(such as Snap Groups or taskbar diagnostics) share one verified ABI implementation.
"""

import ctypes
from ctypes import byref, c_void_p, wintypes
from typing import Generator, Iterable, List, Optional
from uuid import UUID

from winvda._com import ComPtr, ComSession, iter_object_array
from winvda._vtables import (
    APP_VIEW_COLLECTION_SLOTS,
    APP_VIEW_SLOTS,
    ApplicationViewCollectionSlots,
    ApplicationViewSlots,
    IID_IApplicationView,
    IID_IApplicationViewCollection,
)
from winvda._win32 import (
    E_FAIL,
    GUID,
    HRESULT,
    MISSING_ELEMENT_HRESULTS,
    call_vtable,
    check_hresult,
    get_root_owner_window,
    guid_to_py_uuid,
    is_hresult_success,
    ole32,
    raise_if_shell_unavailable,
    safe_release,
)
from winvda.errors import WindowNotFoundError

_MISSING_VIEW_HRESULTS = MISSING_ELEMENT_HRESULTS | {E_FAIL}


def normalize_base_app_id(app_id: Optional[str]) -> Optional[str]:
    """Strip ~Wh~ sub-AUMID tokens to extract the canonical application package identity."""
    if not app_id:
        return None
    if "~Wh~" in app_id:
        return app_id.split("~Wh~")[0]
    return app_id


def normalize_hwnd_batch(hwnds: Iterable[int], *, root_owner: bool = False) -> List[int]:
    """Validate, optionally GA_ROOTOWNER-normalize, and deduplicate HWNDs preserving order."""
    seen: set[int] = set()
    normalized: List[int] = []
    for raw in hwnds:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise TypeError(f"Expected integer HWND, got {type(raw)}")
        hwnd = raw
        if root_owner and hwnd:
            root = get_root_owner_window(hwnd)
            if root:
                hwnd = root
        if hwnd not in seen:
            seen.add(hwnd)
            normalized.append(hwnd)
    return normalized


class ComViewService:
    """Stateless adapter over IApplicationViewCollection and IApplicationView."""

    def __init__(
        self,
        collection_slots: ApplicationViewCollectionSlots = APP_VIEW_COLLECTION_SLOTS,
        view_slots: ApplicationViewSlots = APP_VIEW_SLOTS,
    ) -> None:
        self._collection_slots = collection_slots
        self._view_slots = view_slots

    def acquire_collection(self, session: ComSession) -> ComPtr:
        """Acquire IApplicationViewCollection from an active ComSession."""
        return session.query_service(
            IID_IApplicationViewCollection,
            IID_IApplicationViewCollection,
            "QueryService(IApplicationViewCollection)",
        )

    def get_view_for_hwnd(
        self,
        p_avc: c_void_p,
        hwnd: int,
    ) -> ComPtr:
        """Resolve an IApplicationView pointer for a given top-level HWND."""
        p_view = c_void_p()
        hr = call_vtable(
            p_avc,
            self._collection_slots.get_view_for_hwnd,
            HRESULT,
            [wintypes.HWND, ctypes.POINTER(c_void_p)],
            hwnd,
            byref(p_view),
        )
        if not is_hresult_success(hr):
            if p_view:
                safe_release(p_view)
            raise_if_shell_unavailable(hr, "IApplicationViewCollection::GetViewForHwnd")
            unsigned_hr = hr & 0xFFFFFFFF
            if unsigned_hr in _MISSING_VIEW_HRESULTS:
                raise WindowNotFoundError(f"Window {hwnd:#x} has no managed shell view (HRESULT 0x{unsigned_hr:08X})")
            check_hresult(hr, "IApplicationViewCollection::GetViewForHwnd")

        if not p_view:
            raise WindowNotFoundError(f"Window {hwnd:#x} has no managed shell view")
        return ComPtr(p_view)

    def iter_views_by_z_order(self, p_avc: c_void_p) -> Generator[ComPtr, None, None]:
        """Yield each active IApplicationView in z-order with automatic COM release."""
        p_array = c_void_p()
        hr = call_vtable(
            p_avc,
            self._collection_slots.get_views_by_z_order,
            HRESULT,
            [ctypes.POINTER(c_void_p)],
            byref(p_array),
        )
        if not is_hresult_success(hr):
            if p_array:
                safe_release(p_array)
            raise_if_shell_unavailable(hr, "IApplicationViewCollection::GetViewsByZOrder")
            return
        if not p_array:
            return

        with ComPtr(p_array) as array_ptr:
            for _idx, view_ptr in iter_object_array(
                array_ptr.raw,
                IID_IApplicationView,
                strict=False,
                check_count=False,
            ):
                yield view_ptr

    def get_thumbnail_window(self, p_view: c_void_p) -> Optional[int]:
        """Query the top-level HWND associated with an IApplicationView (slot 9)."""
        hwnd = wintypes.HWND()
        hr = call_vtable(
            p_view,
            self._view_slots.get_thumbnail_window,
            HRESULT,
            [ctypes.POINTER(wintypes.HWND)],
            byref(hwnd),
        )
        if not is_hresult_success(hr):
            raise_if_shell_unavailable(hr, "IApplicationView::GetThumbnailWindow")
            return None
        return int(hwnd.value) if hwnd.value else None

    def get_app_user_model_id(self, p_view: c_void_p) -> Optional[str]:
        """Extract the raw Application User Model ID (AUMID) from an IApplicationView."""
        aumid_ptr = wintypes.LPWSTR()
        try:
            hr = call_vtable(
                p_view,
                self._view_slots.get_app_user_model_id,
                HRESULT,
                [ctypes.POINTER(wintypes.LPWSTR)],
                byref(aumid_ptr),
            )
            if not is_hresult_success(hr):
                raise_if_shell_unavailable(hr, "IApplicationView::GetAppUserModelId")
                return None
            return aumid_ptr.value if aumid_ptr else None
        finally:
            if aumid_ptr:
                ole32.CoTaskMemFree(aumid_ptr)

    def get_virtual_desktop_id(self, p_view: c_void_p) -> Optional[UUID]:
        """Query the virtual desktop UUID assigned to an IApplicationView."""
        vd_guid = GUID()
        hr = call_vtable(
            p_view,
            self._view_slots.get_virtual_desktop_id,
            HRESULT,
            [ctypes.POINTER(GUID)],
            byref(vd_guid),
        )
        if not is_hresult_success(hr):
            raise_if_shell_unavailable(hr, "IApplicationView::GetVirtualDesktopId")
            return None
        return guid_to_py_uuid(vd_guid)
