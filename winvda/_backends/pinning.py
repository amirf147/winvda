# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""COM adapter for IVirtualDesktopPinnedApps and multi-window Task View parity."""

import ctypes
from contextlib import ExitStack
from ctypes import byref, c_void_p, wintypes
from typing import Callable, Iterable, List, Optional, Set

from winvda._backends.views import ComViewService, normalize_base_app_id, normalize_hwnd_batch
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


def _validate_hwnd(hwnd: int) -> None:
    """Reject invalid or destroyed HWNDs before invoking Shell COM."""
    if not user32.IsWindow(hwnd):
        raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")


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

    def acquire_pinned_apps(self, session: ComSession) -> ComPtr:
        """Acquire IVirtualDesktopPinnedApps from an active ComSession."""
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

    def _is_app_pinned_for_view(
        self,
        p_pinned: c_void_p,
        p_view: c_void_p,
        base_id: Optional[str],
    ) -> bool:
        """Evaluate effective app-pinned state, falling back to view state when AUMID is absent."""
        if base_id:
            return self._is_app_id_pinned_raw(p_pinned, base_id)
        return self._is_view_pinned_raw(p_pinned, p_view)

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

    def _apply_app_pin_raw(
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

    def build_window_view(self, p_pinned: c_void_p, p_view: c_void_p, hwnd: int) -> WindowView:
        """Construct an immutable WindowView snapshot from active COM pointers."""
        raw_app_id = self._views.get_app_user_model_id(p_view)
        base_app_id = normalize_base_app_id(raw_app_id)
        desktop_id = self._views.get_virtual_desktop_id(p_view)
        is_pinned = self._is_view_pinned_raw(p_pinned, p_view)
        is_app_pinned = self._is_app_id_pinned_raw(p_pinned, base_app_id) if base_app_id else is_pinned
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

    def get_window_view_in_session(self, session: ComSession, hwnd: int) -> WindowView:
        """Retrieve a WindowView snapshot for hwnd inside an active ComSession."""
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    return self.build_window_view(p_pinned.raw, p_view.raw, hwnd)

    def is_window_pinned_in_session(self, session: ComSession, hwnd: int) -> bool:
        """Check whether an individual window is pinned inside an active ComSession."""
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    return self._is_view_pinned_raw(p_pinned.raw, p_view.raw)

    def is_app_pinned_in_session(self, session: ComSession, hwnd: int) -> bool:
        """Check whether the application owning hwnd is pinned inside an active ComSession.

        Falls back to view-level pinned state when the window has no AUMID, matching
        pin_app(), unpin_app(), and toggle_pin_app().
        """
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    raw_app_id = self._views.get_app_user_model_id(p_view.raw)
                    base_id = normalize_base_app_id(raw_app_id)
                    return self._is_app_pinned_for_view(p_pinned.raw, p_view.raw, base_id)

    def pin_window_in_session(self, session: ComSession, hwnd: int) -> None:
        """Pin an individual window inside an active ComSession."""
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    self._pin_view_raw(p_pinned.raw, p_view.raw)

    def unpin_window_in_session(self, session: ComSession, hwnd: int) -> None:
        """Unpin an individual window inside an active ComSession."""
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    self._unpin_view_raw(p_pinned.raw, p_view.raw)

    def toggle_pin_window_in_session(self, session: ComSession, hwnd: int) -> bool:
        """Toggle the pinned state of an individual window inside an active ComSession."""
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    if self._is_view_pinned_raw(p_pinned.raw, p_view.raw):
                        self._unpin_view_raw(p_pinned.raw, p_view.raw)
                        return False
                    self._pin_view_raw(p_pinned.raw, p_view.raw)
                    return True

    def pin_app_in_session(self, session: ComSession, hwnd: int) -> None:
        """Pin an entire application and its active sibling views inside an active ComSession."""
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    raw_app_id = self._views.get_app_user_model_id(p_view.raw)
                    base_id = normalize_base_app_id(raw_app_id)
                    self._apply_app_pin_raw(p_pinned.raw, p_avc.raw, p_view.raw, base_id, pin=True)

    def unpin_app_in_session(self, session: ComSession, hwnd: int) -> None:
        """Unpin an entire application and its active sibling views inside an active ComSession."""
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    raw_app_id = self._views.get_app_user_model_id(p_view.raw)
                    base_id = normalize_base_app_id(raw_app_id)
                    self._apply_app_pin_raw(p_pinned.raw, p_avc.raw, p_view.raw, base_id, pin=False)

    def toggle_pin_app_in_session(self, session: ComSession, hwnd: int) -> bool:
        """Toggle the pinned state of an entire application inside an active ComSession."""
        _validate_hwnd(hwnd)
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    raw_app_id = self._views.get_app_user_model_id(p_view.raw)
                    base_id = normalize_base_app_id(raw_app_id)
                    currently_pinned = self._is_app_pinned_for_view(p_pinned.raw, p_view.raw, base_id)
                    new_state = not currently_pinned
                    self._apply_app_pin_raw(p_pinned.raw, p_avc.raw, p_view.raw, base_id, pin=new_state)
                    return new_state

    def sync_pinned_apps_in_session(self, session: ComSession) -> int:
        """Reconcile newly opened secondary windows of pinned apps inside an active ComSession."""
        synced_count = 0
        with self.acquire_pinned_apps(session) as p_pinned:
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

    def get_windows_in_session(self, session: ComSession) -> List[WindowView]:
        """Enumerate all managed shell windows in z-order inside an active ComSession."""
        windows: List[WindowView] = []
        seen_hwnds: Set[int] = set()
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                for view_ptr in self._views.iter_views_by_z_order(p_avc.raw):
                    hwnd = self._views.get_thumbnail_window(view_ptr.raw)
                    if not hwnd or hwnd in seen_hwnds or not user32.IsWindow(hwnd):
                        continue
                    seen_hwnds.add(hwnd)
                    windows.append(self.build_window_view(p_pinned.raw, view_ptr.raw, hwnd))
        return windows

    def get_pinned_windows_in_session(self, session: ComSession) -> List[WindowView]:
        """Enumerate all pinned shell windows (view-pinned or app-pinned) inside an active ComSession."""
        pinned: List[WindowView] = []
        seen_hwnds: Set[int] = set()
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                for view_ptr in self._views.iter_views_by_z_order(p_avc.raw):
                    is_pinned = self._is_view_pinned_raw(p_pinned.raw, view_ptr.raw)
                    raw_app_id = self._views.get_app_user_model_id(view_ptr.raw)
                    base_app_id = normalize_base_app_id(raw_app_id)
                    is_app_pinned = self._is_app_id_pinned_raw(p_pinned.raw, base_app_id) if base_app_id else is_pinned
                    if not (is_pinned or is_app_pinned):
                        continue
                    hwnd = self._views.get_thumbnail_window(view_ptr.raw)
                    if not hwnd or hwnd in seen_hwnds or not user32.IsWindow(hwnd):
                        continue
                    seen_hwnds.add(hwnd)
                    desktop_id = self._views.get_virtual_desktop_id(view_ptr.raw)
                    title = get_window_title(hwnd)
                    pinned.append(
                        WindowView(
                            hwnd=hwnd,
                            title=title,
                            app_id=raw_app_id,
                            base_app_id=base_app_id,
                            desktop_id=desktop_id,
                            is_pinned=is_pinned,
                            is_app_pinned=is_app_pinned,
                        )
                    )
        return pinned

    def _batch_pin_windows_in_session(
        self,
        session: ComSession,
        hwnds: List[int],
        *,
        pin: bool,
        ignore_missing: bool = False,
    ) -> int:
        with self.acquire_pinned_apps(session) as p_pinned:
            with self._views.acquire_collection(session) as p_avc:
                with ExitStack() as stack:
                    views_to_act: List[ComPtr] = []
                    for hwnd in hwnds:
                        if not user32.IsWindow(hwnd):
                            if ignore_missing:
                                continue
                            raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")
                        try:
                            p_view = stack.enter_context(self._views.get_view_for_hwnd(p_avc.raw, hwnd))
                        except WindowNotFoundError:
                            if ignore_missing:
                                continue
                            raise
                        views_to_act.append(p_view)

                    for p_view in views_to_act:
                        if pin:
                            self._pin_view_raw(p_pinned.raw, p_view.raw)
                        else:
                            self._unpin_view_raw(p_pinned.raw, p_view.raw)
                    return len(views_to_act)

    def _prepare_hwnd_batch(
        self,
        hwnds: Iterable[int],
        *,
        ignore_missing: bool = False,
        root_owner: bool = False,
    ) -> List[int]:
        normalized = normalize_hwnd_batch(hwnds, root_owner=root_owner)
        if ignore_missing:
            return [h for h in normalized if user32.IsWindow(h)]
        for h in normalized:
            _validate_hwnd(h)
        return normalized

    def pin_windows_in_session(
        self,
        session: ComSession,
        hwnds: Iterable[int],
        *,
        ignore_missing: bool = False,
        root_owner: bool = False,
    ) -> int:
        """Pin multiple windows atomically inside an active ComSession."""
        normalized = self._prepare_hwnd_batch(hwnds, ignore_missing=ignore_missing, root_owner=root_owner)
        if not normalized:
            return 0
        return self._batch_pin_windows_in_session(session, normalized, pin=True, ignore_missing=ignore_missing)

    def unpin_windows_in_session(
        self,
        session: ComSession,
        hwnds: Iterable[int],
        *,
        ignore_missing: bool = False,
        root_owner: bool = False,
    ) -> int:
        """Unpin multiple windows atomically inside an active ComSession."""
        normalized = self._prepare_hwnd_batch(hwnds, ignore_missing=ignore_missing, root_owner=root_owner)
        if not normalized:
            return 0
        return self._batch_pin_windows_in_session(session, normalized, pin=False, ignore_missing=ignore_missing)

    def get_window_view(self, hwnd: int) -> WindowView:
        """Retrieve the WindowView snapshot for a specific top-level window handle."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            return self.get_window_view_in_session(session, hwnd)

    def is_window_pinned(self, hwnd: int) -> bool:
        """Check whether an individual window is pinned to all virtual desktops."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            return self.is_window_pinned_in_session(session, hwnd)

    def is_app_pinned(self, hwnd: int) -> bool:
        """Check whether the application owning the window is pinned across all desktops."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            return self.is_app_pinned_in_session(session, hwnd)

    def pin_window(self, hwnd: int) -> None:
        """Pin an individual window to appear on all virtual desktops."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            self.pin_window_in_session(session, hwnd)

    def unpin_window(self, hwnd: int) -> None:
        """Unpin an individual window from all virtual desktops."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            self.unpin_window_in_session(session, hwnd)

    def toggle_pin_window(self, hwnd: int) -> bool:
        """Toggle the pinned state of an individual window inside a single COM session."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            return self.toggle_pin_window_in_session(session, hwnd)

    def pin_app(self, hwnd: int) -> None:
        """Pin an entire application and its active sibling sub-views across all desktops."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            self.pin_app_in_session(session, hwnd)

    def unpin_app(self, hwnd: int) -> None:
        """Unpin an entire application and its active sibling sub-views from all desktops."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            self.unpin_app_in_session(session, hwnd)

    def toggle_pin_app(self, hwnd: int) -> bool:
        """Toggle the pinned state of an entire application inside a single COM session."""
        _validate_hwnd(hwnd)
        with self._session_factory() as session:
            return self.toggle_pin_app_in_session(session, hwnd)

    def sync_pinned_apps(self) -> int:
        """Reconcile newly opened secondary windows of pinned applications."""
        with self._session_factory() as session:
            return self.sync_pinned_apps_in_session(session)

    def get_windows(self) -> List[WindowView]:
        """Enumerate all managed shell windows in z-order inside a single COM session."""
        with self._session_factory() as session:
            return self.get_windows_in_session(session)

    def get_pinned_windows(self) -> List[WindowView]:
        """Enumerate all pinned shell windows inside a single COM session."""
        with self._session_factory() as session:
            return self.get_pinned_windows_in_session(session)

    def pin_windows(
        self,
        hwnds: Iterable[int],
        *,
        ignore_missing: bool = False,
        root_owner: bool = False,
    ) -> int:
        """Pin multiple windows atomically inside a single COM session."""
        normalized = self._prepare_hwnd_batch(hwnds, ignore_missing=ignore_missing, root_owner=root_owner)
        if not normalized:
            return 0
        with self._session_factory() as session:
            return self._batch_pin_windows_in_session(session, normalized, pin=True, ignore_missing=ignore_missing)

    def unpin_windows(
        self,
        hwnds: Iterable[int],
        *,
        ignore_missing: bool = False,
        root_owner: bool = False,
    ) -> int:
        """Unpin multiple windows atomically inside a single COM session."""
        normalized = self._prepare_hwnd_batch(hwnds, ignore_missing=ignore_missing, root_owner=root_owner)
        if not normalized:
            return 0
        with self._session_factory() as session:
            return self._batch_pin_windows_in_session(session, normalized, pin=False, ignore_missing=ignore_missing)
