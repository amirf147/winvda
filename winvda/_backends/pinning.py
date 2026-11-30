# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""COM adapter for IVirtualDesktopPinnedApps and multi-window Task View parity."""

import ctypes
from ctypes import byref, c_void_p, wintypes
from typing import Callable, Optional

from winvda._backends.views import ComViewService, normalize_base_app_id
from winvda._com import ComPtr, ComSession
from winvda._vtables import (
    PINNED_APPS_SLOTS,
    CLSID_VirtualDesktopPinnedApps,
    IID_IVirtualDesktopPinnedApps,
    PinnedAppsSlots,
)
from winvda._win32 import (
    HRESULT,
    call_vtable,
    check_hresult,
    get_window_title,
    is_hresult_success,
    raise_if_shell_unavailable,
    user32,
)
from winvda.errors import WindowNotFoundError
from winvda.types import WindowView


class ComPinningBackend:
    """Stateless COM adapter implementing PinningBackend in single-session scopes."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], ComSession] = ComSession,
        view_service: Optional[ComViewService] = None,
        pinned_slots: PinnedAppsSlots = PINNED_APPS_SLOTS,
    ) -> None:
        self._session_factory = session_factory
        self._views = view_service or ComViewService()
        self._slots = pinned_slots

    def _acquire_pinned_apps(self, session: ComSession) -> ComPtr:
        return session.query_service(
            CLSID_VirtualDesktopPinnedApps,
            IID_IVirtualDesktopPinnedApps,
            "QueryService(IVirtualDesktopPinnedApps)",
        )

    def _is_view_pinned_raw(self, p_pinned: c_void_p, p_view: c_void_p) -> bool:
        is_vp = wintypes.BOOL()
        hr = call_vtable(
            p_pinned,
            self._slots.is_view_pinned,
            HRESULT,
            [c_void_p, ctypes.POINTER(wintypes.BOOL)],
            p_view,
            byref(is_vp),
        )
        if not is_hresult_success(hr):
            raise_if_shell_unavailable(hr, "IVirtualDesktopPinnedApps::IsViewPinned")
            return False
        return bool(is_vp.value)

    def _is_app_id_pinned_raw(self, p_pinned: c_void_p, app_id: str) -> bool:
        is_ap = wintypes.BOOL()
        hr = call_vtable(
            p_pinned,
            self._slots.is_app_id_pinned,
            HRESULT,
            [wintypes.LPCWSTR, ctypes.POINTER(wintypes.BOOL)],
            app_id,
            byref(is_ap),
        )
        if not is_hresult_success(hr):
            raise_if_shell_unavailable(hr, "IVirtualDesktopPinnedApps::IsAppIdPinned")
            return False
        return bool(is_ap.value)

    def _pin_view_raw(self, p_pinned: c_void_p, p_view: c_void_p, *, check: bool = True) -> int:
        hr = call_vtable(p_pinned, self._slots.pin_view, HRESULT, [c_void_p], p_view)
        if check:
            check_hresult(hr, "IVirtualDesktopPinnedApps::PinView")
        elif not is_hresult_success(hr):
            raise_if_shell_unavailable(hr, "IVirtualDesktopPinnedApps::PinView")
        return int(hr)

    def _unpin_view_raw(self, p_pinned: c_void_p, p_view: c_void_p, *, check: bool = True) -> int:
        hr = call_vtable(p_pinned, self._slots.unpin_view, HRESULT, [c_void_p], p_view)
        if check:
            check_hresult(hr, "IVirtualDesktopPinnedApps::UnpinView")
        elif not is_hresult_success(hr):
            raise_if_shell_unavailable(hr, "IVirtualDesktopPinnedApps::UnpinView")
        return int(hr)

    def _apply_app_pin_in_session(
        self,
        p_pinned: c_void_p,
        p_avc: c_void_p,
        p_view: c_void_p,
        base_id: Optional[str],
        *,
        pin: bool,
    ) -> None:
        if not base_id:
            if pin:
                self._pin_view_raw(p_pinned, p_view)
            else:
                self._unpin_view_raw(p_pinned, p_view)
            return

        slot = self._slots.pin_app_id if pin else self._slots.unpin_app_id
        ctx = "IVirtualDesktopPinnedApps::PinAppID" if pin else "IVirtualDesktopPinnedApps::UnpinAppID"
        hr_app = call_vtable(p_pinned, slot, HRESULT, [wintypes.LPCWSTR], base_id)
        check_hresult(hr_app, ctx)

        for sub_view in self._views.iter_views_by_z_order(p_avc):
            sub_raw = self._views.get_app_user_model_id(sub_view.raw)
            if normalize_base_app_id(sub_raw) == base_id:
                if pin:
                    self._pin_view_raw(p_pinned, sub_view.raw, check=False)
                else:
                    self._unpin_view_raw(p_pinned, sub_view.raw, check=False)

    def get_window_view(self, hwnd: int) -> WindowView:
        """Retrieve the WindowView snapshot for a specific top-level window handle."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")

        with self._session_factory() as session:
            with self._acquire_pinned_apps(session) as p_pinned:
                with self._views.acquire_collection(session) as p_avc:
                    with self._views.get_view_for_hwnd(
                        p_avc.raw,
                        hwnd,
                        missing_as_window_error=True,
                    ) as p_view:
                        raw_app_id = self._views.get_app_user_model_id(p_view.raw)
                        base_app_id = normalize_base_app_id(raw_app_id)
                        desktop_id = self._views.get_virtual_desktop_id(p_view.raw)
                        is_pinned = self._is_view_pinned_raw(p_pinned.raw, p_view.raw)
                        is_app_pinned = self._is_app_id_pinned_raw(p_pinned.raw, base_app_id) if base_app_id else False
                        title = get_window_title(hwnd)

                        return WindowView(
                            hwnd=hwnd,
                            title=title,
                            app_id=raw_app_id,
                            base_app_id=base_app_id,
                            desktop_id=desktop_id,
                            is_pinned=is_pinned,
                            is_app_pinned=is_app_pinned,
                        )

    def pin_window(self, hwnd: int) -> None:
        """Pin an individual window to appear on all virtual desktops."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid window handle: {hwnd:#x}")

        with self._session_factory() as session:
            with self._acquire_pinned_apps(session) as p_pinned:
                with self._views.acquire_collection(session) as p_avc:
                    with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                        self._pin_view_raw(p_pinned.raw, p_view.raw)

    def unpin_window(self, hwnd: int) -> None:
        """Unpin an individual window from all virtual desktops."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid window handle: {hwnd:#x}")

        with self._session_factory() as session:
            with self._acquire_pinned_apps(session) as p_pinned:
                with self._views.acquire_collection(session) as p_avc:
                    with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                        self._unpin_view_raw(p_pinned.raw, p_view.raw)

    def toggle_pin_window(self, hwnd: int) -> bool:
        """Toggle the pinned state of an individual window inside a single COM session."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")

        with self._session_factory() as session:
            with self._acquire_pinned_apps(session) as p_pinned:
                with self._views.acquire_collection(session) as p_avc:
                    with self._views.get_view_for_hwnd(
                        p_avc.raw,
                        hwnd,
                        missing_as_window_error=True,
                    ) as p_view:
                        if self._is_view_pinned_raw(p_pinned.raw, p_view.raw):
                            self._unpin_view_raw(p_pinned.raw, p_view.raw)
                            return False
                        self._pin_view_raw(p_pinned.raw, p_view.raw)
                        return True

    def pin_app(self, hwnd: int) -> None:
        """Pin an entire application and its active sibling sub-views across all desktops."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")

        with self._session_factory() as session:
            with self._acquire_pinned_apps(session) as p_pinned:
                with self._views.acquire_collection(session) as p_avc:
                    with self._views.get_view_for_hwnd(
                        p_avc.raw,
                        hwnd,
                        missing_as_window_error=True,
                    ) as p_view:
                        raw_app_id = self._views.get_app_user_model_id(p_view.raw)
                        base_id = normalize_base_app_id(raw_app_id)
                        self._apply_app_pin_in_session(p_pinned.raw, p_avc.raw, p_view.raw, base_id, pin=True)

    def unpin_app(self, hwnd: int) -> None:
        """Unpin an entire application and its active sibling sub-views from all desktops."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")

        with self._session_factory() as session:
            with self._acquire_pinned_apps(session) as p_pinned:
                with self._views.acquire_collection(session) as p_avc:
                    with self._views.get_view_for_hwnd(
                        p_avc.raw,
                        hwnd,
                        missing_as_window_error=True,
                    ) as p_view:
                        raw_app_id = self._views.get_app_user_model_id(p_view.raw)
                        base_id = normalize_base_app_id(raw_app_id)
                        self._apply_app_pin_in_session(p_pinned.raw, p_avc.raw, p_view.raw, base_id, pin=False)

    def toggle_pin_app(self, hwnd: int) -> bool:
        """Toggle the pinned state of an entire application inside a single COM session."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")

        with self._session_factory() as session:
            with self._acquire_pinned_apps(session) as p_pinned:
                with self._views.acquire_collection(session) as p_avc:
                    with self._views.get_view_for_hwnd(
                        p_avc.raw,
                        hwnd,
                        missing_as_window_error=True,
                    ) as p_view:
                        raw_app_id = self._views.get_app_user_model_id(p_view.raw)
                        base_id = normalize_base_app_id(raw_app_id)
                        currently_pinned = (
                            self._is_app_id_pinned_raw(p_pinned.raw, base_id)
                            if base_id
                            else self._is_view_pinned_raw(p_pinned.raw, p_view.raw)
                        )
                        new_state = not currently_pinned
                        self._apply_app_pin_in_session(p_pinned.raw, p_avc.raw, p_view.raw, base_id, pin=new_state)
                        return new_state

    def sync_pinned_apps(self) -> int:
        """Reconcile newly opened secondary windows of pinned applications."""
        synced_count = 0
        with self._session_factory() as session:
            with self._acquire_pinned_apps(session) as p_pinned:
                with self._views.acquire_collection(session) as p_avc:
                    for sub_view in self._views.iter_views_by_z_order(p_avc.raw):
                        if self._is_view_pinned_raw(p_pinned.raw, sub_view.raw):
                            continue
                        sub_raw = self._views.get_app_user_model_id(sub_view.raw)
                        base_id = normalize_base_app_id(sub_raw)
                        if base_id and self._is_app_id_pinned_raw(p_pinned.raw, base_id):
                            hr = self._pin_view_raw(p_pinned.raw, sub_view.raw, check=False)
                            if is_hresult_success(hr):
                                synced_count += 1
        return synced_count
