# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""COM adapter for IVirtualDesktopManagerInternal and IVirtualDesktop operations.

Implements build-aware IID negotiation (with stateless schema metadata caching
and zero COM pointer caching) and single-session atomic desktop operations.
"""

import ctypes
import threading
from ctypes import byref, c_void_p, wintypes
from typing import Callable, List, Optional, Tuple
from uuid import UUID

from winvda._backends.protocols import DesktopTarget
from winvda._backends.views import ComViewService
from winvda._com import ComPtr, ComSession, HString, iter_object_array
from winvda._vtables import (
    BuildVtableConfig,
    CLSID_VirtualDesktopManagerInternal,
    get_windows_build_and_ubr,
    rank_configs_for_build,
)
from winvda._win32 import (
    E_FAIL,
    E_POINTER,
    GUID,
    HRESULT,
    MISSING_ELEMENT_HRESULTS,
    call_vtable,
    check_hresult,
    delete_hstring,
    guid_to_py_uuid,
    is_hresult_success,
    py_uuid_to_guid,
    raise_if_shell_unavailable,
    read_hstring,
    safe_release,
    user32,
)
from winvda.errors import (
    DesktopNotFoundError,
    UnsupportedBuildError,
    VdaComError,
    WindowNotFoundError,
)
from winvda.types import VirtualDesktop


def _validate_target_type(target: DesktopTarget) -> None:
    """Reject unsupported target types (including bool) before opening a COM session."""
    if isinstance(target, bool) or not isinstance(target, (VirtualDesktop, UUID, int, str)):
        raise TypeError(f"Invalid target desktop specification: {type(target)}")


def _try_extract_direct_uuid(target: DesktopTarget) -> Optional[UUID]:
    """Return UUID immediately if target requires no desktop enumeration, else None."""
    _validate_target_type(target)
    if isinstance(target, VirtualDesktop):
        return target.id
    if isinstance(target, UUID):
        return target
    if isinstance(target, str):
        try:
            return UUID(target)
        except ValueError:
            return None
    return None


def _validate_remove_targets(
    target: DesktopTarget,
    fallback: Optional[DesktopTarget],
) -> Tuple[Optional[UUID], Optional[UUID]]:
    """Validate remove_desktop targets before opening COM and return any direct UUIDs."""
    direct_target = _try_extract_direct_uuid(target)
    direct_fallback = _try_extract_direct_uuid(fallback) if fallback is not None else None
    if direct_target is not None and direct_fallback is not None and direct_target == direct_fallback:
        raise ValueError("Fallback desktop cannot be the desktop being destroyed")
    return direct_target, direct_fallback


def resolve_desktop_uuid(
    target: DesktopTarget,
    desktops_provider: Callable[[], List[VirtualDesktop]],
) -> UUID:
    """Normalize a target desktop specifier (object, UUID, 1-based index, or name) to a UUID."""
    direct = _try_extract_direct_uuid(target)
    if direct is not None:
        return direct
    if isinstance(target, int):
        desktops = desktops_provider()
        if 1 <= target <= len(desktops):
            return desktops[target - 1].id
        raise DesktopNotFoundError(f"Desktop index {target} out of range (1 to {len(desktops)})")
    if isinstance(target, str):
        desktops = desktops_provider()
        target_lower = target.lower()
        for desktop in desktops:
            if desktop.name.lower() == target_lower:
                return desktop.id
        raise DesktopNotFoundError(f"No virtual desktop found matching name '{target}'")
    raise TypeError(f"Invalid target desktop specification: {type(target)}")


class ComDesktopBackend:
    """Build-aware COM implementation of DesktopBackend with IID negotiation."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], ComSession] = ComSession,
        version_provider: Callable[[], Tuple[int, int]] = get_windows_build_and_ubr,
        view_service: Optional[ComViewService] = None,
    ) -> None:
        self._session_factory = session_factory
        self._version_provider = version_provider
        self._views = view_service or ComViewService()
        self._schema_lock = threading.Lock()
        # Caches only pure Python BuildVtableConfig metadata; never caches COM pointers.
        self._resolved_config: Optional[BuildVtableConfig] = None

    def reset_schema_cache(self) -> None:
        """Clear the cached stateless BuildVtableConfig metadata."""
        with self._schema_lock:
            self._resolved_config = None

    @property
    def resolved_config(self) -> Optional[BuildVtableConfig]:
        """Return the last successfully negotiated BuildVtableConfig, if any."""
        with self._schema_lock:
            return self._resolved_config

    def acquire_manager(self, session: ComSession) -> Tuple[ComPtr, BuildVtableConfig]:
        """Acquire IVirtualDesktopManagerInternal via ordered IID negotiation."""
        cached = self.resolved_config
        if cached is not None:
            p_vdm = session.try_query_service(
                CLSID_VirtualDesktopManagerInternal,
                cached.manager_iid,
                "QueryService(IVirtualDesktopManagerInternal)",
            )
            if p_vdm is not None:
                return p_vdm, cached

        build, ubr = self._version_provider()
        candidates = rank_configs_for_build(build, ubr)
        for cfg in candidates:
            if cfg is cached:
                continue
            p_vdm = session.try_query_service(
                CLSID_VirtualDesktopManagerInternal,
                cfg.manager_iid,
                "QueryService(IVirtualDesktopManagerInternal)",
            )
            if p_vdm is not None:
                with self._schema_lock:
                    self._resolved_config = cfg
                return p_vdm, cfg

        # Only clear cache if no other thread concurrently negotiated a valid schema.
        with self._schema_lock:
            if self._resolved_config is cached:
                self._resolved_config = None

        raise UnsupportedBuildError(
            f"No compatible IVirtualDesktopManagerInternal interface matched Windows build {build}.{ubr}"
        )

    def _read_desktop_id(self, p_vd: c_void_p, config: BuildVtableConfig) -> UUID:
        c_guid = GUID()
        hr_id = call_vtable(
            p_vd,
            config.slot_vd_get_id,
            HRESULT,
            [ctypes.POINTER(GUID)],
            byref(c_guid),
        )
        check_hresult(hr_id, "IVirtualDesktop::GetId")
        return guid_to_py_uuid(c_guid)

    def _read_desktop_name_from_typed_view(self, p_vd: c_void_p, config: BuildVtableConfig) -> str:
        """Read GetName from a pointer already queried as config.desktop_iid (e.g. IVirtualDesktop2)."""
        if config.slot_vd_get_name is None:
            return ""
        hstr = c_void_p()
        hr_name = call_vtable(
            p_vd,
            config.slot_vd_get_name,
            HRESULT,
            [ctypes.POINTER(c_void_p)],
            byref(hstr),
        )
        if not is_hresult_success(hr_name):
            if hstr:
                delete_hstring(hstr)
            raise_if_shell_unavailable(hr_name, "IVirtualDesktop::GetName")
            return ""
        return read_hstring(hstr) if hstr else ""

    def _get_desktops_with_manager(
        self,
        p_vdm: c_void_p,
        config: BuildVtableConfig,
    ) -> List[VirtualDesktop]:
        p_array = c_void_p()
        if config.get_desktops_takes_hwnd:
            hr_gd = call_vtable(
                p_vdm,
                config.slot_get_desktops,
                HRESULT,
                [wintypes.HWND, ctypes.POINTER(c_void_p)],
                0,
                byref(p_array),
            )
        else:
            hr_gd = call_vtable(
                p_vdm,
                config.slot_get_desktops,
                HRESULT,
                [ctypes.POINTER(c_void_p)],
                byref(p_array),
            )
        check_hresult(hr_gd, "IVirtualDesktopManagerInternal::GetDesktops")
        if not p_array:
            raise VdaComError(
                E_POINTER,
                "GetDesktops returned null IObjectArray pointer",
                "IVirtualDesktopManagerInternal::GetDesktops",
            )

        desktops: List[VirtualDesktop] = []
        with ComPtr(p_array) as array_ptr:
            for idx, vd_ptr in iter_object_array(array_ptr.raw, config.desktop_iid, strict=True):
                d_id = self._read_desktop_id(vd_ptr.raw, config)
                d_name = self._read_desktop_name_from_typed_view(vd_ptr.raw, config)
                if not d_name:
                    d_name = f"Desktop {idx + 1}"
                desktops.append(VirtualDesktop(id=d_id, number=idx + 1, name=d_name))
        return desktops

    def _find_desktop(
        self,
        p_vdm: c_void_p,
        config: BuildVtableConfig,
        desktop_id: UUID,
        context: str = "IVirtualDesktopManagerInternal::FindDesktop",
    ) -> ComPtr:
        p_vd = c_void_p()
        c_guid = py_uuid_to_guid(desktop_id)
        hr_find = call_vtable(
            p_vdm,
            config.slot_find_desktop,
            HRESULT,
            [ctypes.POINTER(GUID), ctypes.POINTER(c_void_p)],
            byref(c_guid),
            byref(p_vd),
        )
        if not is_hresult_success(hr_find):
            if p_vd:
                safe_release(p_vd)
            raise_if_shell_unavailable(hr_find, context)
            unsigned_hr = hr_find & 0xFFFFFFFF
            if unsigned_hr in MISSING_ELEMENT_HRESULTS:
                raise DesktopNotFoundError(
                    f"Virtual desktop {desktop_id} not found by shell (HRESULT 0x{unsigned_hr:08X})"
                )
            check_hresult(hr_find, context)
        if not p_vd:
            raise DesktopNotFoundError(f"Virtual desktop {desktop_id} not found by shell")
        return ComPtr(p_vd)

    def _set_name_with_manager(
        self,
        p_vdm: c_void_p,
        config: BuildVtableConfig,
        p_vd: c_void_p,
        name: str,
    ) -> None:
        if config.slot_set_name is None:
            raise UnsupportedBuildError("Desktop renaming is not supported on this Windows build")
        with HString(name) as hstr:
            hr_set = call_vtable(
                p_vdm,
                config.slot_set_name,
                HRESULT,
                [c_void_p, c_void_p],
                p_vd,
                hstr.raw,
            )
            check_hresult(hr_set, "IVirtualDesktopManagerInternal::SetName")

    def _move_view_to_desktop_raw(
        self,
        p_vdm: c_void_p,
        config: BuildVtableConfig,
        p_view: c_void_p,
        p_vd: c_void_p,
    ) -> None:
        hr_move = call_vtable(
            p_vdm,
            config.slot_move_view_to_desktop,
            HRESULT,
            [c_void_p, c_void_p],
            p_view,
            p_vd,
        )
        check_hresult(hr_move, "IVirtualDesktopManagerInternal::MoveViewToDesktop")

    def resolve_desktop_id_in_session(
        self,
        session: ComSession,
        target: DesktopTarget,
    ) -> UUID:
        """Normalize a DesktopTarget to a UUID inside an active ComSession."""
        direct = _try_extract_direct_uuid(target)
        if direct is not None:
            return direct
        p_vdm, config = self.acquire_manager(session)
        with p_vdm:
            return resolve_desktop_uuid(
                target,
                lambda: self._get_desktops_with_manager(p_vdm.raw, config),
            )

    def get_desktops_in_session(self, session: ComSession) -> List[VirtualDesktop]:
        """Enumerate all existing virtual desktops inside an active ComSession."""
        p_vdm, config = self.acquire_manager(session)
        with p_vdm:
            return self._get_desktops_with_manager(p_vdm.raw, config)

    def get_current_desktop_in_session(self, session: ComSession) -> VirtualDesktop:
        """Retrieve the currently active virtual desktop inside an active ComSession."""
        p_vdm, config = self.acquire_manager(session)
        with p_vdm:
            p_cur = c_void_p()
            if config.get_current_takes_hwnd:
                hr_cur = call_vtable(
                    p_vdm.raw,
                    config.slot_get_current_desktop,
                    HRESULT,
                    [wintypes.HWND, ctypes.POINTER(c_void_p)],
                    0,
                    byref(p_cur),
                )
            else:
                hr_cur = call_vtable(
                    p_vdm.raw,
                    config.slot_get_current_desktop,
                    HRESULT,
                    [ctypes.POINTER(c_void_p)],
                    byref(p_cur),
                )
            check_hresult(hr_cur, "IVirtualDesktopManagerInternal::GetCurrentDesktop")
            if not p_cur:
                raise VdaComError(
                    E_POINTER,
                    "GetCurrentDesktop returned null IVirtualDesktop pointer",
                    "IVirtualDesktopManagerInternal::GetCurrentDesktop",
                )

            with ComPtr(p_cur) as cur_ptr:
                cur_id = self._read_desktop_id(cur_ptr.raw, config)

            all_desktops = self._get_desktops_with_manager(p_vdm.raw, config)
            for desktop in all_desktops:
                if desktop.id == cur_id:
                    return desktop

            return VirtualDesktop(id=cur_id, number=1, name="Desktop 1")

    def switch_desktop_in_session(self, session: ComSession, target: DesktopTarget) -> None:
        """Switch the active view to the specified virtual desktop inside an active ComSession."""
        _validate_target_type(target)
        p_vdm, config = self.acquire_manager(session)
        with p_vdm:
            target_id = resolve_desktop_uuid(
                target,
                lambda: self._get_desktops_with_manager(p_vdm.raw, config),
            )
            with self._find_desktop(p_vdm.raw, config, target_id) as target_vd:
                if config.switch_desktop_takes_hwnd:
                    hr_switch = call_vtable(
                        p_vdm.raw,
                        config.slot_switch_desktop,
                        HRESULT,
                        [wintypes.HWND, c_void_p],
                        0,
                        target_vd.raw,
                    )
                else:
                    hr_switch = call_vtable(
                        p_vdm.raw,
                        config.slot_switch_desktop,
                        HRESULT,
                        [c_void_p],
                        target_vd.raw,
                    )
                check_hresult(hr_switch, "IVirtualDesktopManagerInternal::SwitchDesktop")

    def create_desktop_in_session(
        self,
        session: ComSession,
        name: Optional[str] = None,
    ) -> VirtualDesktop:
        """Create a new virtual desktop inside an active ComSession."""
        p_vdm, config = self.acquire_manager(session)
        with p_vdm:
            p_new_vd = c_void_p()
            if config.create_desktop_takes_hwnd:
                hr_create = call_vtable(
                    p_vdm.raw,
                    config.slot_create_desktop,
                    HRESULT,
                    [wintypes.HWND, ctypes.POINTER(c_void_p)],
                    0,
                    byref(p_new_vd),
                )
            else:
                hr_create = call_vtable(
                    p_vdm.raw,
                    config.slot_create_desktop,
                    HRESULT,
                    [ctypes.POINTER(c_void_p)],
                    byref(p_new_vd),
                )
            check_hresult(hr_create, "IVirtualDesktopManagerInternal::CreateDesktopW")
            if not p_new_vd:
                raise VdaComError(
                    E_POINTER,
                    "CreateDesktopW returned null IVirtualDesktop pointer",
                    "IVirtualDesktopManagerInternal::CreateDesktopW",
                )

            with ComPtr(p_new_vd) as new_vd:
                new_id = self._read_desktop_id(new_vd.raw, config)
                if name and config.slot_set_name is not None:
                    self._set_name_with_manager(p_vdm.raw, config, new_vd.raw, name)

            desktops = self._get_desktops_with_manager(p_vdm.raw, config)
            for desktop in desktops:
                if desktop.id == new_id:
                    return desktop

            fallback_num = max(len(desktops), 1)
            return VirtualDesktop(
                id=new_id,
                number=fallback_num,
                name=name or f"Desktop {fallback_num}",
            )

    def remove_desktop_in_session(
        self,
        session: ComSession,
        target: DesktopTarget,
        fallback: Optional[DesktopTarget] = None,
    ) -> None:
        """Remove a virtual desktop inside an active ComSession."""
        direct_target, direct_fallback = _validate_remove_targets(target, fallback)
        p_vdm, config = self.acquire_manager(session)
        with p_vdm:
            cached_desktops: Optional[List[VirtualDesktop]] = None

            def get_desktops_once() -> List[VirtualDesktop]:
                nonlocal cached_desktops
                if cached_desktops is None:
                    cached_desktops = self._get_desktops_with_manager(p_vdm.raw, config)
                return cached_desktops

            target_id = direct_target or resolve_desktop_uuid(target, get_desktops_once)
            if fallback is not None:
                fallback_id: Optional[UUID] = direct_fallback or resolve_desktop_uuid(fallback, get_desktops_once)
            else:
                fallback_id = None

            if fallback_id is None:
                desktops = get_desktops_once()
                if len(desktops) <= 1:
                    raise VdaComError(E_FAIL, "Cannot remove the sole remaining virtual desktop")
                for desktop in desktops:
                    if desktop.id != target_id:
                        fallback_id = desktop.id
                        break

            if fallback_id is None or fallback_id == target_id:
                raise ValueError("Fallback desktop cannot be the desktop being destroyed")

            with self._find_desktop(p_vdm.raw, config, target_id, "FindDesktop(destroy)") as p_destroy:
                with self._find_desktop(p_vdm.raw, config, fallback_id, "FindDesktop(fallback)") as p_fallback:
                    hr_rem = call_vtable(
                        p_vdm.raw,
                        config.slot_remove_desktop,
                        HRESULT,
                        [c_void_p, c_void_p],
                        p_destroy.raw,
                        p_fallback.raw,
                    )
                    check_hresult(hr_rem, "IVirtualDesktopManagerInternal::RemoveDesktop")

    def set_desktop_name_in_session(
        self,
        session: ComSession,
        target: DesktopTarget,
        name: str,
    ) -> None:
        """Rename an existing virtual desktop inside an active ComSession."""
        _validate_target_type(target)
        p_vdm, config = self.acquire_manager(session)
        with p_vdm:
            if config.slot_set_name is None:
                raise UnsupportedBuildError("Desktop renaming is not supported on this Windows build")

            target_id = resolve_desktop_uuid(
                target,
                lambda: self._get_desktops_with_manager(p_vdm.raw, config),
            )
            with self._find_desktop(p_vdm.raw, config, target_id, "FindDesktop") as p_vd:
                self._set_name_with_manager(p_vdm.raw, config, p_vd.raw, name)

    def move_window_to_desktop_in_session(
        self,
        session: ComSession,
        hwnd: int,
        target: DesktopTarget,
    ) -> None:
        """Move a specific top-level window to a target virtual desktop inside an active ComSession."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")
        _validate_target_type(target)

        p_vdm, config = self.acquire_manager(session)
        with p_vdm:
            target_id = resolve_desktop_uuid(
                target,
                lambda: self._get_desktops_with_manager(p_vdm.raw, config),
            )
            with self._views.acquire_collection(session) as p_avc:
                with self._views.get_view_for_hwnd(p_avc.raw, hwnd) as p_view:
                    with self._find_desktop(p_vdm.raw, config, target_id, "FindDesktop") as p_vd:
                        self._move_view_to_desktop_raw(p_vdm.raw, config, p_view.raw, p_vd.raw)

    def get_desktops(self) -> List[VirtualDesktop]:
        """Enumerate all existing virtual desktops as immutable value objects."""
        with self._session_factory() as session:
            return self.get_desktops_in_session(session)

    def get_current_desktop(self) -> VirtualDesktop:
        """Retrieve the currently active virtual desktop inside a single COM session."""
        with self._session_factory() as session:
            return self.get_current_desktop_in_session(session)

    def switch_desktop(self, target: DesktopTarget) -> None:
        """Switch the active view to the specified virtual desktop in a single COM session."""
        _validate_target_type(target)
        with self._session_factory() as session:
            self.switch_desktop_in_session(session, target)

    def create_desktop(self, name: Optional[str] = None) -> VirtualDesktop:
        """Create a new virtual desktop, optionally assigning a custom name."""
        with self._session_factory() as session:
            return self.create_desktop_in_session(session, name=name)

    def remove_desktop(
        self,
        target: DesktopTarget,
        fallback: Optional[DesktopTarget] = None,
    ) -> None:
        """Remove a virtual desktop, moving its windows to a fallback desktop."""
        _validate_remove_targets(target, fallback)
        with self._session_factory() as session:
            self.remove_desktop_in_session(session, target, fallback=fallback)

    def set_desktop_name(self, target: DesktopTarget, name: str) -> None:
        """Rename an existing virtual desktop inside a single COM session."""
        _validate_target_type(target)
        with self._session_factory() as session:
            self.set_desktop_name_in_session(session, target, name)

    def move_window_to_desktop(self, hwnd: int, target: DesktopTarget) -> None:
        """Move a specific top-level window to a target virtual desktop."""
        if not user32.IsWindow(hwnd):
            raise WindowNotFoundError(f"Invalid or destroyed window handle: {hwnd:#x}")
        _validate_target_type(target)
        with self._session_factory() as session:
            self.move_window_to_desktop_in_session(session, hwnd, target)
