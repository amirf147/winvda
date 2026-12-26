# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Multi-build COM vtable unit test matrix using independent ground-truth slot maps."""

import ctypes
from ctypes import c_void_p
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
from uuid import UUID, uuid4

import pytest

import winvda
import winvda._backends.desktop as desktop_mod
import winvda._backends.pinning as pinning_mod
import winvda._backends.views as views_mod
import winvda._com as com_mod
import winvda._win32 as win32_mod
from winvda._backends import ComDesktopBackend, ComPinningBackend, ComViewService
from winvda._vtables import (
    CONFIG_14393,
    CONFIG_19041,
    CONFIG_22000,
    CONFIG_22621,
    CONFIG_22631,
    CONFIG_26100,
    IID_IApplicationView,
    IID_IApplicationViewCollection,
    IID_IVirtualDesktopPinnedApps,
)
from winvda._win32 import (
    E_ACCESSDENIED,
    E_ELEMENTNOTFOUND,
    E_FAIL,
    E_NOINTERFACE,
    E_POINTER,
    RPC_S_SERVER_UNAVAILABLE,
    S_OK,
    TYPE_E_ELEMENTNOTFOUND,
    TYPE_E_OUTOFBOUNDS,
    guid_to_py_uuid,
    py_uuid_to_guid,
)
from winvda.errors import (
    DesktopNotFoundError,
    ShellUnavailableError,
    UnsupportedBuildError,
    VdaComError,
    WindowNotFoundError,
)


def _signed_hr(unsigned_hr: int) -> int:
    return unsigned_hr - (1 << 32) if unsigned_hr >= 0x80000000 else unsigned_hr


# Independent ground-truth Windows COM vtable layouts (intentionally NOT imported from _vtables.py)
@dataclass(frozen=True)
class _GroundTruthSchema:
    manager_iid: UUID
    desktop_iid: UUID
    v1_desktop_returned_by_manager: bool
    takes_hwnd: bool
    slot_move_view: int
    slot_can_view_move: int
    slot_get_current: int
    slot_get_desktops: int
    slot_get_adjacent: int
    slot_switch: int
    slot_switch_move_fg: Optional[int]
    slot_create: int
    slot_move_desktop: Optional[int]
    move_desktop_takes_hwnd: bool
    slot_remove: int
    slot_find: int
    slot_set_name: Optional[int]
    slot_vd_get_id: int
    slot_vd_get_name: Optional[int]


GT_WIN10_V1 = _GroundTruthSchema(
    manager_iid=UUID("{F31574D6-B682-4CDC-BD56-1827860ABEC6}"),
    desktop_iid=UUID("{FF72FFDD-BE7E-43FC-9C03-AD81681E88E4}"),
    v1_desktop_returned_by_manager=True,
    takes_hwnd=False,
    slot_move_view=4,
    slot_can_view_move=5,
    slot_get_current=6,
    slot_get_desktops=7,
    slot_get_adjacent=8,
    slot_switch=9,
    slot_switch_move_fg=None,
    slot_create=10,
    slot_move_desktop=None,
    move_desktop_takes_hwnd=False,
    slot_remove=11,
    slot_find=12,
    slot_set_name=None,
    slot_vd_get_id=4,
    slot_vd_get_name=None,
)

GT_WIN10_V2 = _GroundTruthSchema(
    manager_iid=UUID("{0F3A72B0-4566-487E-9A33-4ED302F6D6CE}"),
    desktop_iid=UUID("{31EBDE3F-6EC3-4CBD-B9FB-0EF6D09B41F4}"),
    v1_desktop_returned_by_manager=True,  # GetCurrent/Create/Find return IVirtualDesktop* (no GetName)
    takes_hwnd=False,
    slot_move_view=4,
    slot_can_view_move=5,
    slot_get_current=6,
    slot_get_desktops=7,
    slot_get_adjacent=8,
    slot_switch=9,
    slot_switch_move_fg=None,
    slot_create=10,
    slot_move_desktop=None,
    move_desktop_takes_hwnd=False,
    slot_remove=11,
    slot_find=12,
    slot_set_name=14,
    slot_vd_get_id=4,
    slot_vd_get_name=5,
)

GT_WIN11_22000 = _GroundTruthSchema(
    manager_iid=UUID("{B2F925B9-5A0F-4D2E-9F4D-2B1507593C10}"),
    desktop_iid=UUID("{536D3495-B208-4CC9-AE26-DE8111275BF8}"),
    v1_desktop_returned_by_manager=False,
    takes_hwnd=True,
    slot_move_view=4,
    slot_can_view_move=5,
    slot_get_current=6,
    slot_get_desktops=8,  # Slot 7 is GetAllCurrentDesktops()
    slot_get_adjacent=9,
    slot_switch=10,
    slot_switch_move_fg=None,
    slot_create=11,
    slot_move_desktop=12,
    move_desktop_takes_hwnd=True,
    slot_remove=13,
    slot_find=14,
    slot_set_name=16,
    slot_vd_get_id=4,
    slot_vd_get_name=6,
)

GT_WIN11_22621 = _GroundTruthSchema(
    manager_iid=UUID("{A3175F2D-239C-4BD2-8AA0-EEBA8B0B138E}"),
    desktop_iid=UUID("{3F07F4BE-B107-441A-AF0F-39D82529072C}"),
    v1_desktop_returned_by_manager=False,
    takes_hwnd=False,
    slot_move_view=4,
    slot_can_view_move=5,
    slot_get_current=6,
    slot_get_desktops=7,
    slot_get_adjacent=8,
    slot_switch=9,
    slot_switch_move_fg=None,
    slot_create=10,
    slot_move_desktop=11,
    move_desktop_takes_hwnd=False,
    slot_remove=12,
    slot_find=13,
    slot_set_name=15,
    slot_vd_get_id=4,
    slot_vd_get_name=5,
)

GT_WIN11_22631 = _GroundTruthSchema(
    manager_iid=UUID("{4970BA3D-FD4E-4647-BEA3-D89076EF4B9C}"),
    desktop_iid=UUID("{3F07F4BE-B107-441A-AF0F-39D82529072C}"),
    v1_desktop_returned_by_manager=False,
    takes_hwnd=False,
    slot_move_view=4,
    slot_can_view_move=5,
    slot_get_current=6,
    slot_get_desktops=7,
    slot_get_adjacent=8,
    slot_switch=9,
    slot_switch_move_fg=None,
    slot_create=10,
    slot_move_desktop=11,
    move_desktop_takes_hwnd=False,
    slot_remove=12,
    slot_find=13,
    slot_set_name=15,
    slot_vd_get_id=4,
    slot_vd_get_name=5,
)

GT_WIN11_26100 = _GroundTruthSchema(
    manager_iid=UUID("{53F5CA0B-158F-4124-900C-057158060B27}"),
    desktop_iid=UUID("{3F07F4BE-B107-441A-AF0F-39D82529072C}"),
    v1_desktop_returned_by_manager=False,
    takes_hwnd=False,
    slot_move_view=4,
    slot_can_view_move=5,
    slot_get_current=6,
    slot_get_desktops=7,
    slot_get_adjacent=8,
    slot_switch=9,
    slot_switch_move_fg=10,
    slot_create=11,
    slot_move_desktop=12,
    move_desktop_takes_hwnd=False,
    slot_remove=13,
    slot_find=14,
    slot_set_name=16,
    slot_vd_get_id=4,
    slot_vd_get_name=5,
)

# Independent ground-truth IApplicationView / Collection / PinnedApps slots
GT_AVC_GET_VIEWS_BY_Z_ORDER = 4
GT_AVC_GET_VIEW_FOR_HWND = 6
GT_VIEW_GET_THUMBNAIL_WINDOW = 9
GT_VIEW_GET_AUMID = 17
GT_VIEW_GET_VIRTUAL_DESKTOP_ID = 25
GT_PINNED_IS_APP_PINNED = 3
GT_PINNED_PIN_APP = 4
GT_PINNED_UNPIN_APP = 5
GT_PINNED_IS_VIEW_PINNED = 6
GT_PINNED_PIN_VIEW = 7
GT_PINNED_UNPIN_VIEW = 8


@dataclass
class _FakeDesktopState:
    uid: UUID
    name: str


@dataclass
class _FakeViewState:
    hwnd: int
    title: str
    aumid: Optional[str]
    desktop_id: UUID
    is_pinned: bool = False


@dataclass
class _FakeShellHarness:
    """In-memory COM vtable simulator with independent ground-truth ABI and leak tracking."""

    active_schema: Optional[_GroundTruthSchema]
    desktops: List[_FakeDesktopState] = field(default_factory=list)
    current_index: int = 0
    views: List[_FakeViewState] = field(default_factory=list)
    valid_non_view_hwnds: Set[int] = field(default_factory=set)
    pinned_app_ids: Set[str] = field(default_factory=set)
    fail_find_uuid: Optional[UUID] = None
    fail_avc_hr: Optional[int] = None
    fail_get_name_hr: Optional[int] = None
    fail_thumbnail_hr: Optional[int] = None
    fail_adjacent_hr: Optional[int] = None
    return_null_thumbnail: bool = False
    null_thumbnail_hwnds: Set[int] = field(default_factory=set)
    return_null_for_slot: Optional[int] = None
    non_movable_hwnds: Set[int] = field(default_factory=set)
    root_owner_map: Dict[int, int] = field(default_factory=dict)
    foreground_hwnd: int = 0

    _next_handle: int = 0x10000
    alive_ptrs: Dict[int, str] = field(default_factory=dict)
    ptr_objects: Dict[int, Tuple[str, object]] = field(default_factory=dict)
    alive_hstrings: Dict[int, str] = field(default_factory=dict)
    alive_cotaskmem: Dict[int, object] = field(default_factory=dict)
    session_count: int = 0
    query_service_iids: List[UUID] = field(default_factory=list)
    vdm_slots_called: List[int] = field(default_factory=list)
    view_slots_called: List[int] = field(default_factory=list)
    pinned_slots_called: List[int] = field(default_factory=list)
    title_lookups: List[int] = field(default_factory=list)

    def _alloc_ptr(self, kind: str, payload: object) -> int:
        handle = self._next_handle
        self._next_handle += 0x10
        self.alive_ptrs[handle] = kind
        self.ptr_objects[handle] = (kind, payload)
        return handle

    def release_ptr(self, ptr: Optional[c_void_p]) -> None:
        if not ptr or not getattr(ptr, "value", None):
            return
        handle = ptr.value
        assert handle in self.alive_ptrs, f"Double-release or unknown COM pointer {handle:#x}"
        del self.alive_ptrs[handle]

    def alloc_hstring(self, text: str) -> c_void_p:
        handle = self._next_handle
        self._next_handle += 0x10
        self.alive_hstrings[handle] = text
        return c_void_p(handle)

    def read_hstring(self, hstr: c_void_p) -> str:
        if not hstr or not hstr.value:
            return ""
        handle = hstr.value
        assert handle in self.alive_hstrings, f"Invalid HSTRING handle {handle:#x}"
        return self.alive_hstrings.pop(handle)

    def delete_hstring(self, hstr: Optional[c_void_p]) -> None:
        if not hstr or not getattr(hstr, "value", None):
            return
        handle = hstr.value
        assert handle in self.alive_hstrings, f"Double-free HSTRING handle {handle:#x}"
        del self.alive_hstrings[handle]

    def free_cotaskmem(self, ptr) -> None:
        addr = ctypes.cast(ptr, c_void_p).value
        assert addr in self.alive_cotaskmem, f"Invalid or double-freed CoTaskMem pointer {addr:#x}"
        del self.alive_cotaskmem[addr]

    def make_session(self):
        harness = self

        class _FakeSession:
            def __init__(self) -> None:
                self._sp = com_mod.ComPtr()

            @property
            def service_provider(self) -> c_void_p:
                return self._sp.raw

            def __enter__(self):
                harness.session_count += 1
                self._sp = com_mod.ComPtr(c_void_p(harness._alloc_ptr("IServiceProvider", None)))
                return self

            def query_service(self, service_guid, interface_iid, context):
                res = self.try_query_service(service_guid, interface_iid, context)
                if res is None:
                    raise VdaComError(E_NOINTERFACE, "No interface", context)
                return res

            def try_query_service(self, _service_guid, interface_iid, _context):
                req_uuid = guid_to_py_uuid(interface_iid)
                harness.query_service_iids.append(req_uuid)

                if req_uuid == guid_to_py_uuid(IID_IApplicationViewCollection):
                    return com_mod.ComPtr(c_void_p(harness._alloc_ptr("IApplicationViewCollection", None)))
                if req_uuid == guid_to_py_uuid(IID_IVirtualDesktopPinnedApps):
                    return com_mod.ComPtr(c_void_p(harness._alloc_ptr("IVirtualDesktopPinnedApps", None)))

                if harness.active_schema is not None and req_uuid == harness.active_schema.manager_iid:
                    ptr = harness._alloc_ptr("IVirtualDesktopManagerInternal", harness.active_schema)
                    return com_mod.ComPtr(c_void_p(ptr))
                return None

            def __exit__(self, exc_type, exc_val, exc_tb):
                self._sp.release()

        return _FakeSession()

    def call_vtable(self, ptr: c_void_p, slot: int, _restype, _argtypes, *args):
        assert ptr and ptr.value in self.alive_ptrs, f"Use-after-free or invalid COM pointer {ptr}"
        kind, payload = self.ptr_objects[ptr.value]

        if kind == "IVirtualDesktopManagerInternal":
            return self._dispatch_vdm(payload, slot, args)
        if kind == "IObjectArray":
            return self._dispatch_object_array(payload, slot, args)
        if kind in ("IVirtualDesktop_v1", "IVirtualDesktop_typed"):
            return self._dispatch_vd(kind, payload, slot, args)
        if kind == "IApplicationViewCollection":
            return self._dispatch_avc(slot, args)
        if kind == "IApplicationView":
            return self._dispatch_view(payload, slot, args)
        if kind == "IVirtualDesktopPinnedApps":
            return self._dispatch_pinned(slot, args)
        raise AssertionError(f"Unexpected COM object kind: {kind}")

    def _vd_kind_from_manager(self, schema: _GroundTruthSchema) -> str:
        return "IVirtualDesktop_v1" if schema.v1_desktop_returned_by_manager else "IVirtualDesktop_typed"

    def _dispatch_vdm(self, schema: _GroundTruthSchema, slot: int, args: tuple) -> int:
        self.vdm_slots_called.append(slot)
        if self.return_null_for_slot == slot:
            args[-1]._obj.value = None
            return S_OK

        if slot == schema.slot_can_view_move:
            p_view, out_bool = args
            _kv, view = self.ptr_objects[p_view.value]
            out_bool._obj.value = 0 if view.hwnd in self.non_movable_hwnds else 1
            return S_OK

        if slot == schema.slot_get_adjacent:
            p_from, u_dir, out_ptr = args
            assert u_dir in (3, 4)
            if self.fail_adjacent_hr is not None:
                return _signed_hr(self.fail_adjacent_hr)
            _k, (_s, from_d) = self.ptr_objects[p_from.value]
            idx = self.desktops.index(from_d)
            target_idx = idx - 1 if u_dir == 3 else idx + 1
            if target_idx < 0 or target_idx >= len(self.desktops):
                out_ptr._obj.value = None
                return _signed_hr(TYPE_E_OUTOFBOUNDS)
            adj = self.desktops[target_idx]
            out_ptr._obj.value = self._alloc_ptr(self._vd_kind_from_manager(schema), (schema, adj))
            return S_OK

        if schema.slot_switch_move_fg is not None and slot == schema.slot_switch_move_fg:
            (p_vd,) = args
            _k, (_s, d) = self.ptr_objects[p_vd.value]
            for v in self.views:
                if v.hwnd == self.foreground_hwnd:
                    v.desktop_id = d.uid
                    break
            self.current_index = self.desktops.index(d)
            return S_OK

        if schema.slot_move_desktop is not None and slot == schema.slot_move_desktop:
            if schema.move_desktop_takes_hwnd:
                assert len(args) == 3 and args[1] == 0
                p_vd, _hwnd, new_idx = args
            else:
                assert len(args) == 2
                p_vd, new_idx = args
            _k, (_s, d) = self.ptr_objects[p_vd.value]
            assert 0 <= new_idx < len(self.desktops)
            self.desktops.remove(d)
            self.desktops.insert(new_idx, d)
            return S_OK

        if slot == schema.slot_get_desktops:
            if schema.takes_hwnd:
                assert len(args) == 2 and args[0] == 0
                out_ptr = args[1]._obj
            else:
                assert len(args) == 1
                out_ptr = args[0]._obj
            items = [("IVirtualDesktop_typed", (schema, d)) for d in self.desktops]
            out_ptr.value = self._alloc_ptr("IObjectArray", (schema.desktop_iid, items))
            return S_OK

        if slot == schema.slot_get_current:
            if schema.takes_hwnd:
                assert len(args) == 2 and args[0] == 0
                out_ptr = args[1]._obj
            else:
                assert len(args) == 1
                out_ptr = args[0]._obj
            cur = self.desktops[self.current_index]
            out_ptr.value = self._alloc_ptr(self._vd_kind_from_manager(schema), (schema, cur))
            return S_OK

        if slot == schema.slot_find:
            req_uuid = guid_to_py_uuid(args[0]._obj)
            out_ptr = args[1]._obj
            if self.fail_find_uuid == req_uuid:
                return _signed_hr(E_FAIL)
            for d in self.desktops:
                if d.uid == req_uuid:
                    out_ptr.value = self._alloc_ptr(self._vd_kind_from_manager(schema), (schema, d))
                    return S_OK
            out_ptr.value = None
            return _signed_hr(TYPE_E_ELEMENTNOTFOUND)

        if slot == schema.slot_switch:
            if schema.takes_hwnd:
                assert len(args) == 2 and args[0] == 0
                target_ptr = args[1]
            else:
                assert len(args) == 1
                target_ptr = args[0]
            _kind, (_s, d) = self.ptr_objects[target_ptr.value]
            self.current_index = self.desktops.index(d)
            return S_OK

        if slot == schema.slot_create:
            if schema.takes_hwnd:
                assert len(args) == 2 and args[0] == 0
                out_ptr = args[1]._obj
            else:
                assert len(args) == 1
                out_ptr = args[0]._obj
            new_d = _FakeDesktopState(uid=uuid4(), name="")
            self.desktops.append(new_d)
            out_ptr.value = self._alloc_ptr(self._vd_kind_from_manager(schema), (schema, new_d))
            return S_OK

        if slot == schema.slot_remove:
            p_destroy, p_fallback = args
            _k1, (_s1, d_destroy) = self.ptr_objects[p_destroy.value]
            _k2, (_s2, d_fallback) = self.ptr_objects[p_fallback.value]
            assert d_destroy.uid != d_fallback.uid
            self.desktops.remove(d_destroy)
            self.current_index = self.desktops.index(d_fallback)
            return S_OK

        if schema.slot_set_name is not None and slot == schema.slot_set_name:
            p_vd, hstr = args
            _k, (_s, d) = self.ptr_objects[p_vd.value]
            assert hstr.value in self.alive_hstrings
            d.name = self.alive_hstrings[hstr.value]
            return S_OK

        if slot == schema.slot_move_view:
            p_view, p_vd = args
            _kv, view = self.ptr_objects[p_view.value]
            _kd, (_s, d) = self.ptr_objects[p_vd.value]
            view.desktop_id = d.uid
            return S_OK

        raise AssertionError(f"Unexpected VDM slot {slot} for {schema.manager_iid}")

    def _dispatch_object_array(self, payload, slot: int, args: tuple) -> int:
        expected_iid, items = payload
        if slot == 3:  # GetCount
            args[0]._obj.value = len(items)
            return S_OK
        if slot == 4:  # GetAt
            idx = args[0]
            req_iid = guid_to_py_uuid(args[1]._obj)
            out_ptr = args[2]._obj
            if req_iid != expected_iid:
                return _signed_hr(E_NOINTERFACE)
            item_kind, item_payload = items[idx]
            out_ptr.value = self._alloc_ptr(item_kind, item_payload)
            return S_OK
        raise AssertionError(f"Unexpected IObjectArray slot {slot}")

    def _dispatch_vd(self, kind: str, payload, slot: int, args: tuple) -> int:
        schema, desktop = payload
        if slot == schema.slot_vd_get_id:
            g = py_uuid_to_guid(desktop.uid)
            ctypes.memmove(ctypes.byref(args[0]._obj), ctypes.byref(g), ctypes.sizeof(g))
            return S_OK
        if schema.slot_vd_get_name is not None and slot == schema.slot_vd_get_name:
            # Enforce Win10 ABI: GetName is ONLY valid on IVirtualDesktop2 (from GetAt), never v1 IVirtualDesktop*
            assert kind == "IVirtualDesktop_typed", "Called GetName on raw v1 IVirtualDesktop* pointer"
            if self.fail_get_name_hr is not None:
                return _signed_hr(self.fail_get_name_hr)
            if desktop.name:
                args[0]._obj.value = self.alloc_hstring(desktop.name).value
            else:
                args[0]._obj.value = None
            return S_OK
        raise AssertionError(f"Unexpected {kind} slot {slot}")

    def _dispatch_avc(self, slot: int, args: tuple) -> int:
        if self.fail_avc_hr is not None:
            return _signed_hr(self.fail_avc_hr)
        if slot == GT_AVC_GET_VIEW_FOR_HWND:
            hwnd = args[0]
            out_ptr = args[1]._obj
            for v in self.views:
                if v.hwnd == hwnd:
                    out_ptr.value = self._alloc_ptr("IApplicationView", v)
                    return S_OK
            return _signed_hr(TYPE_E_ELEMENTNOTFOUND)
        if slot == GT_AVC_GET_VIEWS_BY_Z_ORDER:
            items = [("IApplicationView", v) for v in self.views]
            args[0]._obj.value = self._alloc_ptr("IObjectArray", (guid_to_py_uuid(IID_IApplicationView), items))
            return S_OK
        raise AssertionError(f"Unexpected IApplicationViewCollection slot {slot}")

    def _dispatch_view(self, view: _FakeViewState, slot: int, args: tuple) -> int:
        self.view_slots_called.append(slot)
        if slot == GT_VIEW_GET_THUMBNAIL_WINDOW:
            if self.fail_thumbnail_hr is not None:
                return _signed_hr(self.fail_thumbnail_hr)
            if self.return_null_thumbnail or view.hwnd in self.null_thumbnail_hwnds:
                args[0]._obj.value = None
            else:
                args[0]._obj.value = view.hwnd
            return S_OK
        if slot == GT_VIEW_GET_AUMID:
            if view.aumid is None:
                return _signed_hr(E_FAIL)
            buf = ctypes.create_unicode_buffer(view.aumid)
            addr = ctypes.addressof(buf)
            self.alive_cotaskmem[addr] = buf
            ctypes.memmove(
                ctypes.byref(args[0]._obj),
                ctypes.byref(c_void_p(addr)),
                ctypes.sizeof(c_void_p),
            )
            return S_OK
        if slot == GT_VIEW_GET_VIRTUAL_DESKTOP_ID:
            g = py_uuid_to_guid(view.desktop_id)
            ctypes.memmove(ctypes.byref(args[0]._obj), ctypes.byref(g), ctypes.sizeof(g))
            return S_OK
        raise AssertionError(f"Unexpected IApplicationView slot {slot}")

    def _dispatch_pinned(self, slot: int, args: tuple) -> int:
        self.pinned_slots_called.append(slot)
        if slot == GT_PINNED_IS_APP_PINNED:
            app_id = args[0]
            args[1]._obj.value = 1 if app_id in self.pinned_app_ids else 0
            return S_OK
        if slot == GT_PINNED_PIN_APP:
            self.pinned_app_ids.add(args[0])
            return S_OK
        if slot == GT_PINNED_UNPIN_APP:
            self.pinned_app_ids.discard(args[0])
            return S_OK
        if slot == GT_PINNED_IS_VIEW_PINNED:
            _k, view = self.ptr_objects[args[0].value]
            args[1]._obj.value = 1 if view.is_pinned else 0
            return S_OK
        if slot == GT_PINNED_PIN_VIEW:
            _k, view = self.ptr_objects[args[0].value]
            view.is_pinned = True
            return S_OK
        if slot == GT_PINNED_UNPIN_VIEW:
            _k, view = self.ptr_objects[args[0].value]
            view.is_pinned = False
            return S_OK
        raise AssertionError(f"Unexpected IVirtualDesktopPinnedApps slot {slot}")


def _patch_harness(monkeypatch, harness: _FakeShellHarness) -> None:
    monkeypatch.setattr(com_mod, "safe_release", harness.release_ptr)
    monkeypatch.setattr(com_mod, "call_vtable", harness.call_vtable)
    monkeypatch.setattr(com_mod, "create_hstring", harness.alloc_hstring)
    monkeypatch.setattr(com_mod, "delete_hstring", harness.delete_hstring)
    monkeypatch.setattr(desktop_mod, "call_vtable", harness.call_vtable)
    monkeypatch.setattr(desktop_mod, "read_hstring", harness.read_hstring)
    monkeypatch.setattr(desktop_mod, "delete_hstring", harness.delete_hstring)
    monkeypatch.setattr(views_mod, "call_vtable", harness.call_vtable)
    monkeypatch.setattr(pinning_mod, "call_vtable", harness.call_vtable)

    class _FakeUser32:
        def IsWindow(self, hwnd: int) -> int:
            if hwnd in harness.valid_non_view_hwnds:
                return 1
            return 1 if any(v.hwnd == hwnd for v in harness.views) else 0

        def GetForegroundWindow(self) -> int:
            return harness.foreground_hwnd

        def GetAncestor(self, hwnd: int, flags: int) -> int:
            assert flags == 3
            return harness.root_owner_map.get(hwnd, hwnd)

    class _FakeOle32:
        def CoTaskMemFree(self, ptr) -> None:
            harness.free_cotaskmem(ptr)

    def _get_title(hwnd: int) -> str:
        harness.title_lookups.append(hwnd)
        return next((v.title for v in harness.views if v.hwnd == hwnd), "")

    fake_user32 = _FakeUser32()
    monkeypatch.setattr(desktop_mod, "user32", fake_user32)
    monkeypatch.setattr(pinning_mod, "user32", fake_user32)
    monkeypatch.setattr(win32_mod, "user32", fake_user32)
    monkeypatch.setattr(pinning_mod, "get_window_title", _get_title)
    monkeypatch.setattr(views_mod, "ole32", _FakeOle32())


def test_issue_4_win10_22h2_returns_custom_desktop_names_and_supports_rename(monkeypatch):
    """Regression test for Issue #4: Windows 10 2004-22H2 (build 19045) custom desktop names."""
    d1, d2, d3 = uuid4(), uuid4(), uuid4()
    harness = _FakeShellHarness(
        active_schema=GT_WIN10_V2,
        desktops=[
            _FakeDesktopState(d1, "Coding"),
            _FakeDesktopState(d2, ""),
            _FakeDesktopState(d3, "Browser"),
        ],
        current_index=2,
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (19045, 5131),
    )

    desktops = backend.get_desktops()
    assert [(d.number, d.name, d.id) for d in desktops] == [
        (1, "Coding", d1),
        (2, "Desktop 2", d2),
        (3, "Browser", d3),
    ]
    assert backend.resolved_config is CONFIG_19041

    # get_current_desktop returns real name in a single COM session without calling slot 5 on v1 ptr
    sessions_before = harness.session_count
    cur = backend.get_current_desktop()
    assert cur.id == d3
    assert cur.number == 3
    assert cur.name == "Browser"
    assert harness.session_count == sessions_before + 1

    # set_desktop_name works natively via IVirtualDesktopManagerInternal2::SetName (slot 14)
    backend.set_desktop_name(2, "Docs")
    assert backend.get_desktops()[1].name == "Docs"

    # create_desktop(name=...) applies custom name in a single session
    sessions_before = harness.session_count
    created = backend.create_desktop(name="Research")
    assert created.name == "Research"
    assert created.number == 4
    assert harness.session_count == sessions_before + 1

    # switch_desktop resolves by custom name in a single session
    sessions_before = harness.session_count
    backend.switch_desktop("Coding")
    assert harness.current_index == 0
    assert harness.session_count == sessions_before + 1

    assert harness.alive_ptrs == {}
    assert harness.alive_hstrings == {}


def test_win10_v1_fallback_when_v2_unavailable(monkeypatch):
    """If a Win10 host lacks IVirtualDesktopManagerInternal2, gracefully downgrade to v1."""
    d1 = uuid4()
    harness = _FakeShellHarness(
        active_schema=GT_WIN10_V1,
        desktops=[_FakeDesktopState(d1, "IgnoredInV1")],
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (19045, 0),
    )

    desktops = backend.get_desktops()
    assert backend.resolved_config is CONFIG_14393
    assert desktops[0].name == "Desktop 1"

    with pytest.raises(UnsupportedBuildError):
        backend.set_desktop_name(1, "Renamed")

    assert harness.alive_ptrs == {}
    assert harness.alive_hstrings == {}


@pytest.mark.parametrize(
    ("schema", "expected_cfg", "build", "ubr"),
    [
        (GT_WIN11_22000, CONFIG_22000, 22000, 1000),
        (GT_WIN11_22621, CONFIG_22621, 22621, 2215),
        (GT_WIN11_22631, CONFIG_22631, 22631, 2861),
        (GT_WIN11_26100, CONFIG_26100, 26100, 100),
    ],
)
def test_all_windows_11_build_profiles_full_lifecycle(monkeypatch, schema, expected_cfg, build, ubr):
    d1, d2 = uuid4(), uuid4()
    harness = _FakeShellHarness(
        active_schema=schema,
        desktops=[_FakeDesktopState(d1, "Alpha"), _FakeDesktopState(d2, "Beta")],
        current_index=0,
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (build, ubr),
    )

    assert [d.name for d in backend.get_desktops()] == ["Alpha", "Beta"]
    assert backend.resolved_config is expected_cfg

    backend.switch_desktop("beta")
    assert backend.get_current_desktop().id == d2

    new_d = backend.create_desktop(name="Gamma")
    assert new_d.name == "Gamma"

    backend.remove_desktop(new_d.id, fallback=d1)
    assert [d.id for d in backend.get_desktops()] == [d1, d2]

    assert harness.alive_ptrs == {}
    assert harness.alive_hstrings == {}


def test_iid_negotiation_and_renegotiation_on_mid_build_drift(monkeypatch):
    """Probes fallback schemas on E_NOINTERFACE and heals if shell rotates IID later."""
    d1 = uuid4()
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Primary")],
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (22631, 2000),
    )

    desktops = backend.get_desktops()
    assert desktops[0].name == "Primary"
    assert backend.resolved_config is CONFIG_26100
    assert harness.query_service_iids == [
        guid_to_py_uuid(CONFIG_22631.manager_iid),
        guid_to_py_uuid(CONFIG_26100.manager_iid),
    ]

    # Subsequent call uses cached stateless schema on try #1 (single QueryService call)
    harness.query_service_iids.clear()
    backend.get_desktops()
    assert harness.query_service_iids == [guid_to_py_uuid(CONFIG_26100.manager_iid)]

    # Simulate explorer.exe exposing a different schema later -> auto-renegotiates
    harness.active_schema = GT_WIN11_22631
    harness.query_service_iids.clear()
    backend.get_desktops()
    assert backend.resolved_config is CONFIG_22631
    assert harness.query_service_iids == [
        guid_to_py_uuid(CONFIG_26100.manager_iid),
        guid_to_py_uuid(CONFIG_22631.manager_iid),
    ]
    assert harness.alive_ptrs == {}


def test_unsupported_shell_and_null_out_pointers_raise_clear_errors(monkeypatch):
    harness = _FakeShellHarness(active_schema=None)
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
    )

    with pytest.raises(UnsupportedBuildError):
        backend.get_desktops()
    assert harness.alive_ptrs == {}

    # S_OK with null out-pointer on GetDesktops / GetCurrentDesktop / CreateDesktop -> E_POINTER
    harness.active_schema = GT_WIN11_26100
    for slot, call_fn in (
        (GT_WIN11_26100.slot_get_desktops, backend.get_desktops),
        (GT_WIN11_26100.slot_get_current, backend.get_current_desktop),
        (GT_WIN11_26100.slot_create, backend.create_desktop),
    ):
        harness.return_null_for_slot = slot
        with pytest.raises(VdaComError) as exc_info:
            call_fn()
        assert exc_info.value.hresult == E_POINTER
        assert harness.alive_ptrs == {}


def test_remove_desktop_releases_destroy_ptr_when_fallback_find_fails(monkeypatch):
    """Regression test: p_destroy must not leak if FindDesktop(fallback) raises."""
    d1, d2 = uuid4(), uuid4()
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "One"), _FakeDesktopState(d2, "Two")],
        fail_find_uuid=d2,
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
    )

    with pytest.raises(VdaComError):
        backend.remove_desktop(d1, fallback=d2)

    assert harness.alive_ptrs == {}


def test_desktop_target_validation_fails_fast_before_com(monkeypatch):
    d1 = uuid4()
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Only")],
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
    )

    # TypeError and direct same-UUID ValueError must fail BEFORE opening any COM session
    with pytest.raises(TypeError):
        backend.switch_desktop(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Fallback desktop cannot be"):
        backend.remove_desktop(d1, fallback=d1)
    assert harness.session_count == 0

    with pytest.raises(DesktopNotFoundError):
        backend.switch_desktop(99)
    with pytest.raises(DesktopNotFoundError):
        backend.switch_desktop("NonExistent")
    with pytest.raises(VdaComError, match="sole remaining"):
        backend.remove_desktop(1)

    assert harness.alive_ptrs == {}


def test_move_window_to_desktop_single_session_and_leak_free(monkeypatch):
    d1, d2 = uuid4(), uuid4()
    view = _FakeViewState(hwnd=0x1111, title="Editor", aumid="App.Editor", desktop_id=d1)
    harness = _FakeShellHarness(
        active_schema=GT_WIN10_V2,
        desktops=[_FakeDesktopState(d1, "Main"), _FakeDesktopState(d2, "Side")],
        views=[view],
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (19045, 0),
    )

    backend.move_window_to_desktop(0x1111, "Side")
    assert view.desktop_id == d2
    assert harness.session_count == 1
    assert harness.alive_ptrs == {}

    with pytest.raises(WindowNotFoundError):
        backend.move_window_to_desktop(0x9999, "Side")


def test_pinning_backend_xaml_island_parity_toggles_and_cotaskmem_safety(monkeypatch):
    d1 = uuid4()
    term_1 = _FakeViewState(
        hwnd=0x2001,
        title="Terminal 1",
        aumid="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App~Wh~w0001",
        desktop_id=d1,
    )
    term_2 = _FakeViewState(
        hwnd=0x2002,
        title="Terminal 2",
        aumid="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App~Wh~w0002",
        desktop_id=d1,
    )
    classic = _FakeViewState(hwnd=0x2003, title="Classic Win32", aumid=None, desktop_id=d1)
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Main")],
        views=[term_1, term_2, classic],
    )
    _patch_harness(monkeypatch, harness)

    backend = ComPinningBackend(
        session_factory=harness.make_session,
        view_service=ComViewService(),
    )

    # Pinning multi-window app registers base AUMID and pins all sibling views in 1 session
    backend.pin_app(0x2001)
    assert harness.session_count == 1
    assert "Microsoft.WindowsTerminal_8wekyb3d8bbwe!App" in harness.pinned_app_ids
    assert term_1.is_pinned is True
    assert term_2.is_pinned is True
    assert classic.is_pinned is False

    # Newly opened third Terminal window is reconciled by sync_pinned_apps
    term_3 = _FakeViewState(
        hwnd=0x2004,
        title="Terminal 3",
        aumid="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App~Wh~w0003",
        desktop_id=d1,
    )
    harness.views.append(term_3)
    assert backend.sync_pinned_apps() == 1
    assert term_3.is_pinned is True

    # Single-session toggle_pin_app unpins all siblings in 1 session
    sessions_before = harness.session_count
    assert backend.toggle_pin_app(0x2001) is False
    assert harness.session_count == sessions_before + 1
    assert "Microsoft.WindowsTerminal_8wekyb3d8bbwe!App" not in harness.pinned_app_ids
    assert term_1.is_pinned is False
    assert term_2.is_pinned is False
    assert term_3.is_pinned is False

    # Single-session toggle_pin_window toggles classic Win32 window in 1 session
    sessions_before = harness.session_count
    assert backend.toggle_pin_window(0x2003) is True
    assert harness.session_count == sessions_before + 1
    assert classic.is_pinned is True

    # WindowView snapshot exposes normalized base_app_id, XAML island status, and desktop_id (slot 25)
    snap = backend.get_window_view(0x2001)
    assert snap.base_app_id == "Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"
    assert snap.is_xaml_island is True
    assert snap.desktop_id == d1

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}


def test_pinning_propagates_shell_unavailable_never_masks_transport_errors(monkeypatch):
    d1 = uuid4()
    view = _FakeViewState(hwnd=0x3001, title="App", aumid="App.Id", desktop_id=d1)
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Main")],
        views=[view],
        fail_avc_hr=RPC_S_SERVER_UNAVAILABLE,
    )
    _patch_harness(monkeypatch, harness)

    backend = ComPinningBackend(
        session_factory=harness.make_session,
        view_service=ComViewService(),
    )

    with pytest.raises(ShellUnavailableError):
        backend.get_window_view(0x3001)

    with pytest.raises(ShellUnavailableError):
        backend.sync_pinned_apps()

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}


def test_missing_desktop_uuid_raises_desktop_not_found_and_no_leaks(monkeypatch):
    """Regression test for Issue #6: FindDesktop TYPE_E_ELEMENTNOTFOUND -> DesktopNotFoundError."""
    d1 = uuid4()
    missing = uuid4()
    view = _FakeViewState(hwnd=0x4101, title="Editor", aumid="App.Editor", desktop_id=d1)
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Main")],
        views=[view],
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
    )

    with pytest.raises(DesktopNotFoundError):
        backend.switch_desktop(missing)
    with pytest.raises(DesktopNotFoundError):
        backend.set_desktop_name(missing, "Renamed")
    with pytest.raises(DesktopNotFoundError):
        backend.remove_desktop(missing, fallback=d1)
    with pytest.raises(DesktopNotFoundError):
        backend.remove_desktop(d1, fallback=missing)
    with pytest.raises(DesktopNotFoundError):
        backend.move_window_to_desktop(0x4101, missing)

    # S_OK with null out-pointer on FindDesktop also raises DesktopNotFoundError
    harness.return_null_for_slot = GT_WIN11_26100.slot_find
    with pytest.raises(DesktopNotFoundError):
        backend.switch_desktop(d1)

    assert harness.alive_ptrs == {}
    assert harness.alive_hstrings == {}


def test_desktop_get_name_propagates_shell_unavailable(monkeypatch):
    """Regression test for Issue #6: GetName RPC failure raises ShellUnavailableError instead of fallback name."""
    d1 = uuid4()
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Coding")],
        fail_get_name_hr=RPC_S_SERVER_UNAVAILABLE,
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
    )

    with pytest.raises(ShellUnavailableError):
        backend.get_desktops()

    # Non-transport GetName errors still fall back cleanly to default desktop label
    harness.fail_get_name_hr = E_FAIL
    desktops = backend.get_desktops()
    assert desktops[0].name == "Desktop 1"

    assert harness.alive_ptrs == {}
    assert harness.alive_hstrings == {}


def test_non_view_hwnd_consistent_window_not_found_and_preserves_unexpected_com_errors(monkeypatch):
    """Regression test for Issue #6: unify GetViewForHwnd error mapping across desktop and pinning backends."""
    d1 = uuid4()
    non_view_hwnd = 0x5001
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Main")],
        valid_non_view_hwnds={non_view_hwnd},
    )
    _patch_harness(monkeypatch, harness)

    desktop_backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
    )
    pinning_backend = ComPinningBackend(
        session_factory=harness.make_session,
        view_service=ComViewService(),
    )

    # All operations raise WindowNotFoundError on TYPE_E_ELEMENTNOTFOUND (0x8002802B)
    for fn in (
        lambda: desktop_backend.move_window_to_desktop(non_view_hwnd, d1),
        lambda: pinning_backend.get_window_view(non_view_hwnd),
        lambda: pinning_backend.is_window_pinned(non_view_hwnd),
        lambda: pinning_backend.is_app_pinned(non_view_hwnd),
        lambda: pinning_backend.pin_window(non_view_hwnd),
        lambda: pinning_backend.unpin_window(non_view_hwnd),
        lambda: pinning_backend.toggle_pin_window(non_view_hwnd),
        lambda: pinning_backend.pin_app(non_view_hwnd),
        lambda: pinning_backend.unpin_app(non_view_hwnd),
        lambda: pinning_backend.toggle_pin_app(non_view_hwnd),
    ):
        with pytest.raises(WindowNotFoundError):
            fn()

    # E_ELEMENTNOTFOUND and E_FAIL also map to WindowNotFoundError
    for hr in (E_ELEMENTNOTFOUND, E_FAIL):
        harness.fail_avc_hr = hr
        with pytest.raises(WindowNotFoundError):
            pinning_backend.pin_window(non_view_hwnd)

    # Unexpected COM errors (E_ACCESSDENIED, E_NOINTERFACE) must raise VdaComError, NOT WindowNotFoundError
    for hr in (E_ACCESSDENIED, E_NOINTERFACE):
        harness.fail_avc_hr = hr
        with pytest.raises(VdaComError) as exc_info:
            pinning_backend.get_window_view(non_view_hwnd)
        assert exc_info.value.hresult == hr
        with pytest.raises(VdaComError) as exc_info:
            pinning_backend.pin_window(non_view_hwnd)
        assert exc_info.value.hresult == hr

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}


def test_session_scoped_composition_across_desktop_view_and_pinning(monkeypatch):
    """Issue #8: compose desktop, view, and pinning operations inside a single ComSession."""
    d1 = uuid4()
    w1 = _FakeViewState(
        hwnd=0x6001,
        title="Terminal 1",
        aumid="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App~Wh~w0001",
        desktop_id=d1,
    )
    w2 = _FakeViewState(
        hwnd=0x6002,
        title="Terminal 2",
        aumid="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App~Wh~w0002",
        desktop_id=d1,
    )
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Main")],
        views=[w1, w2],
    )
    _patch_harness(monkeypatch, harness)

    views = ComViewService()
    desktop_backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
        view_service=views,
    )
    pinning_backend = ComPinningBackend(
        session_factory=harness.make_session,
        view_service=views,
    )

    with harness.make_session() as session:
        created = desktop_backend.create_desktop_in_session(session, name="Group")
        assert desktop_backend.resolve_desktop_id_in_session(session, "Group") == created.id
        assert desktop_backend.resolve_desktop_id_in_session(session, created.id) == created.id

        desktop_backend.move_window_to_desktop_in_session(session, 0x6001, "Group")
        desktop_backend.switch_desktop_in_session(session, "Group")
        assert desktop_backend.get_current_desktop_in_session(session).id == created.id

        desktop_backend.set_desktop_name_in_session(session, created.id, "Work")
        assert [d.name for d in desktop_backend.get_desktops_in_session(session)] == ["Main", "Work"]

        pinning_backend.pin_window_in_session(session, 0x6001)
        assert pinning_backend.is_window_pinned_in_session(session, 0x6001) is True
        assert pinning_backend.toggle_pin_window_in_session(session, 0x6001) is False

        pinning_backend.pin_app_in_session(session, 0x6001)
        assert pinning_backend.is_app_pinned_in_session(session, 0x6001) is True
        assert w1.is_pinned is True and w2.is_pinned is True

        # Add a third sibling window and reconcile inside the same session
        w3 = _FakeViewState(
            hwnd=0x6003,
            title="Terminal 3",
            aumid="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App~Wh~w0003",
            desktop_id=created.id,
        )
        harness.views.append(w3)
        assert pinning_backend.sync_pinned_apps_in_session(session) == 1
        assert w3.is_pinned is True

        snap = pinning_backend.get_window_view_in_session(session, 0x6001)
        assert snap.desktop_id == created.id
        assert snap.is_pinned is True
        assert snap.is_app_pinned is True

        pinning_backend.unpin_app_in_session(session, 0x6001)
        assert pinning_backend.is_app_pinned_in_session(session, 0x6001) is False

        desktop_backend.remove_desktop_in_session(session, "Work", fallback="Main")
        assert [d.id for d in desktop_backend.get_desktops_in_session(session)] == [d1]

    assert harness.session_count == 1
    assert harness.alive_ptrs == {}
    assert harness.alive_hstrings == {}
    assert harness.alive_cotaskmem == {}


def test_get_thumbnail_window_resolves_hwnd_handles_null_and_propagates_shell_unavailable(monkeypatch):
    """Issue #8: IApplicationView::GetThumbnailWindow (slot 9) maps views back to HWNDs."""
    d1 = uuid4()
    w1 = _FakeViewState(hwnd=0x7001, title="One", aumid="App.One", desktop_id=d1)
    w2 = _FakeViewState(hwnd=0x100007002, title="High64", aumid="App.Two", desktop_id=d1)
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Main")],
        views=[w1, w2],
    )
    _patch_harness(monkeypatch, harness)

    views = ComViewService()
    with harness.make_session() as session:
        with views.acquire_collection(session) as p_avc:
            resolved = [views.get_thumbnail_window(view_ptr.raw) for view_ptr in views.iter_views_by_z_order(p_avc.raw)]
            assert resolved == [0x7001, 0x100007002]

            # S_OK with NULL HWND returns None
            harness.return_null_thumbnail = True
            with views.get_view_for_hwnd(p_avc.raw, 0x7001) as p_view:
                assert views.get_thumbnail_window(p_view.raw) is None
            harness.return_null_thumbnail = False

            # Non-transport COM failure (e.g. closing view) returns None
            harness.fail_thumbnail_hr = E_FAIL
            with views.get_view_for_hwnd(p_avc.raw, 0x7001) as p_view:
                assert views.get_thumbnail_window(p_view.raw) is None

            # Shell transport failure propagates ShellUnavailableError
            harness.fail_thumbnail_hr = RPC_S_SERVER_UNAVAILABLE
            with views.get_view_for_hwnd(p_avc.raw, 0x7001) as p_view:
                with pytest.raises(ShellUnavailableError):
                    views.get_thumbnail_window(p_view.raw)

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}


def test_direct_pin_checks_skip_window_view_and_align_aumid_less_windows(monkeypatch):
    """Issue #8: direct boolean checks avoid WindowView construction and align AUMID-less apps."""
    d1 = uuid4()
    modern = _FakeViewState(
        hwnd=0x8001,
        title="Terminal",
        aumid="Microsoft.WindowsTerminal_8wekyb3d8bbwe!App~Wh~w0001",
        desktop_id=d1,
    )
    classic = _FakeViewState(
        hwnd=0x8002,
        title="Classic Win32",
        aumid=None,
        desktop_id=d1,
    )
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Main")],
        views=[modern, classic],
    )
    _patch_harness(monkeypatch, harness)

    backend = ComPinningBackend(
        session_factory=harness.make_session,
        view_service=ComViewService(),
    )

    # is_window_pinned executes directly without reading AUMID, desktop_id, app pin state, or title
    harness.view_slots_called.clear()
    harness.pinned_slots_called.clear()
    harness.title_lookups.clear()
    assert winvda.is_window_pinned(0x8001, _backend=backend) is False
    assert harness.view_slots_called == []
    assert harness.pinned_slots_called == [GT_PINNED_IS_VIEW_PINNED]
    assert harness.title_lookups == []

    # is_app_pinned for an AUMID-bearing window reads AUMID + IsAppIdPinned only (no desktop_id or title)
    harness.view_slots_called.clear()
    harness.pinned_slots_called.clear()
    harness.title_lookups.clear()
    assert winvda.is_app_pinned(0x8001, _backend=backend) is False
    assert harness.view_slots_called == [GT_VIEW_GET_AUMID]
    assert harness.pinned_slots_called == [GT_PINNED_IS_APP_PINNED]
    assert harness.title_lookups == []

    # AUMID-less window: pin_app / unpin_app / toggle_pin_app / is_app_pinned / get_window_view agree
    assert winvda.is_window_pinned(0x8002, _backend=backend) is False
    assert winvda.is_app_pinned(0x8002, _backend=backend) is False
    assert winvda.get_window_view(0x8002, _backend=backend).is_app_pinned is False

    winvda.pin_app(0x8002, _backend=backend)
    assert winvda.is_window_pinned(0x8002, _backend=backend) is True
    assert winvda.is_app_pinned(0x8002, _backend=backend) is True
    assert winvda.get_window_view(0x8002, _backend=backend).is_app_pinned is True

    assert winvda.toggle_pin_app(0x8002, _backend=backend) is False
    assert winvda.is_window_pinned(0x8002, _backend=backend) is False
    assert winvda.is_app_pinned(0x8002, _backend=backend) is False
    assert winvda.get_window_view(0x8002, _backend=backend).is_app_pinned is False

    assert winvda.toggle_pin_app(0x8002, _backend=backend) is True
    assert winvda.is_app_pinned(0x8002, _backend=backend) is True
    winvda.unpin_app(0x8002, _backend=backend)
    assert winvda.is_app_pinned(0x8002, _backend=backend) is False

    # Invalid HWND fails fast before opening a COM session
    sessions_before = harness.session_count
    with pytest.raises(WindowNotFoundError):
        winvda.is_window_pinned(0x9999, _backend=backend)
    with pytest.raises(WindowNotFoundError):
        winvda.is_app_pinned(0x9999, _backend=backend)
    assert harness.session_count == sessions_before

    # Transport errors propagate as ShellUnavailableError
    harness.fail_avc_hr = RPC_S_SERVER_UNAVAILABLE
    with pytest.raises(ShellUnavailableError):
        winvda.is_window_pinned(0x8001, _backend=backend)
    with pytest.raises(ShellUnavailableError):
        winvda.is_app_pinned(0x8001, _backend=backend)

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}


def test_window_enumeration_desktop_windows_and_pinned_windows(monkeypatch):
    """Issue #9: enumerate all, pinned, and per-desktop windows in a single ComSession."""
    d1, d2 = uuid4(), uuid4()
    w1 = _FakeViewState(hwnd=0x9001, title="Editor", aumid="App.Editor", desktop_id=d1)
    w2 = _FakeViewState(hwnd=0x9002, title="Browser", aumid="App.Browser", desktop_id=d2)
    w3 = _FakeViewState(hwnd=0x9003, title="Sticky", aumid=None, desktop_id=d1, is_pinned=True)
    w4 = _FakeViewState(hwnd=0x9004, title="PinnedApp", aumid="App.Sticky", desktop_id=d2)
    w_null_thumb = _FakeViewState(hwnd=0x9005, title="NoThumb", aumid="App.NoThumb", desktop_id=d1)
    # Duplicate HWND in z-order must be deduplicated
    w1_dup = _FakeViewState(hwnd=0x9001, title="EditorDup", aumid="App.Editor", desktop_id=d1)
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Work"), _FakeDesktopState(d2, "Web")],
        views=[w1, w2, w3, w4, w_null_thumb, w1_dup],
        pinned_app_ids={"App.Sticky"},
        null_thumbnail_hwnds={0x9005},
    )
    _patch_harness(monkeypatch, harness)

    views = ComViewService()
    pin_backend = ComPinningBackend(session_factory=harness.make_session, view_service=views)
    desk_backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
        view_service=views,
        pinning_backend=pin_backend,
    )

    sessions_before = harness.session_count
    all_wins = winvda.get_windows(_backend=pin_backend)
    assert [w.hwnd for w in all_wins] == [0x9001, 0x9002, 0x9003, 0x9004]
    assert harness.session_count == sessions_before + 1

    sessions_before = harness.session_count
    pinned_wins = winvda.get_pinned_windows(_backend=pin_backend)
    assert [w.hwnd for w in pinned_wins] == [0x9003, 0x9004]
    assert harness.session_count == sessions_before + 1

    sessions_before = harness.session_count
    d1_only = winvda.get_desktop_windows("Work", _backend=desk_backend)
    assert [w.hwnd for w in d1_only] == [0x9001]
    assert harness.session_count == sessions_before + 1

    sessions_before = harness.session_count
    d1_with_pinned = winvda.get_desktop_windows(d1, include_pinned=True, _backend=desk_backend)
    assert [w.hwnd for w in d1_with_pinned] == [0x9001, 0x9003, 0x9004]
    assert harness.session_count == sessions_before + 1

    with pytest.raises(DesktopNotFoundError):
        winvda.get_desktop_windows(uuid4(), _backend=desk_backend)

    harness.fail_avc_hr = RPC_S_SERVER_UNAVAILABLE
    with pytest.raises(ShellUnavailableError):
        winvda.get_windows(_backend=pin_backend)
    with pytest.raises(ShellUnavailableError):
        winvda.get_pinned_windows(_backend=pin_backend)
    with pytest.raises(ShellUnavailableError):
        winvda.get_desktop_windows(d1, _backend=desk_backend)

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}


def test_batch_pin_unpin_and_move_windows_atomic_and_root_owner(monkeypatch):
    """Issue #9: batch operations use a single session, pre-resolve atomically, and support root_owner."""
    d1, d2 = uuid4(), uuid4()
    w1 = _FakeViewState(hwnd=0xA001, title="One", aumid="App.One", desktop_id=d1)
    w2 = _FakeViewState(hwnd=0xA002, title="Two", aumid="App.Two", desktop_id=d1)
    non_view = 0xA099
    popup_of_w1 = 0xA101
    harness = _FakeShellHarness(
        active_schema=GT_WIN11_26100,
        desktops=[_FakeDesktopState(d1, "Main"), _FakeDesktopState(d2, "Target")],
        views=[w1, w2],
        valid_non_view_hwnds={non_view, popup_of_w1},
        root_owner_map={popup_of_w1: 0xA001},
    )
    _patch_harness(monkeypatch, harness)

    views = ComViewService()
    pin_backend = ComPinningBackend(session_factory=harness.make_session, view_service=views)
    desk_backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (26100, 0),
        view_service=views,
        pinning_backend=pin_backend,
    )

    # Empty batch returns 0 without opening a COM session
    assert winvda.pin_windows([], _backend=pin_backend) == 0
    assert winvda.unpin_windows([], _backend=pin_backend) == 0
    assert winvda.move_windows_to_desktop([], d2, _backend=desk_backend) == 0
    assert harness.session_count == 0

    # Non-int / bool fails fast before opening COM
    with pytest.raises(TypeError):
        winvda.pin_windows([True], _backend=pin_backend)  # type: ignore[list-item]
    with pytest.raises(TypeError):
        winvda.move_windows_to_desktop([True], d2, _backend=desk_backend)  # type: ignore[list-item]
    assert harness.session_count == 0

    # Atomic pre-resolution: valid w1 followed by non-view HWND must NOT pin/move w1
    with pytest.raises(WindowNotFoundError):
        winvda.pin_windows([0xA001, non_view], _backend=pin_backend)
    assert w1.is_pinned is False
    with pytest.raises(WindowNotFoundError):
        winvda.move_windows_to_desktop([0xA001, non_view], d2, _backend=desk_backend)
    assert w1.desktop_id == d1

    # root_owner deduplicates popup_of_w1 -> w1 in a single session
    sessions_before = harness.session_count
    assert winvda.pin_windows([popup_of_w1, 0xA001, 0xA002], root_owner=True, _backend=pin_backend) == 2
    assert harness.session_count == sessions_before + 1
    assert w1.is_pinned is True and w2.is_pinned is True

    sessions_before = harness.session_count
    assert winvda.unpin_windows([0xA001, 0xDEAD, non_view, 0xA002], ignore_missing=True, _backend=pin_backend) == 2
    assert harness.session_count == sessions_before + 1
    assert w1.is_pinned is False and w2.is_pinned is False

    sessions_before = harness.session_count
    assert (
        winvda.move_windows_to_desktop(
            [popup_of_w1, 0xDEAD, non_view, 0xA002],
            "Target",
            ignore_missing=True,
            root_owner=True,
            _backend=desk_backend,
        )
        == 2
    )
    assert harness.session_count == sessions_before + 1
    assert w1.desktop_id == d2 and w2.desktop_id == d2

    # ignore_missing=True must never mask ShellUnavailableError
    harness.fail_avc_hr = RPC_S_SERVER_UNAVAILABLE
    with pytest.raises(ShellUnavailableError):
        winvda.pin_windows([0xA001], ignore_missing=True, _backend=pin_backend)
    with pytest.raises(ShellUnavailableError):
        winvda.move_windows_to_desktop([0xA001], d1, ignore_missing=True, _backend=desk_backend)

    # Unexpected E_ACCESSDENIED must also propagate
    harness.fail_avc_hr = E_ACCESSDENIED
    with pytest.raises(VdaComError) as exc_info:
        winvda.pin_windows([0xA001], ignore_missing=True, _backend=pin_backend)
    assert exc_info.value.hresult == E_ACCESSDENIED

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}


@pytest.mark.parametrize(
    ("schema", "build", "ubr"),
    [
        (GT_WIN10_V1, 18363, 0),
        (GT_WIN10_V2, 19045, 0),
        (GT_WIN11_22000, 22000, 1000),
        (GT_WIN11_22621, 22621, 2215),
        (GT_WIN11_22631, 22631, 2861),
        (GT_WIN11_26100, 26100, 100),
    ],
)
def test_switch_adjacent_desktop_and_can_move_window_across_all_builds(monkeypatch, schema, build, ubr):
    d1, d2, d3 = uuid4(), uuid4(), uuid4()
    movable = _FakeViewState(hwnd=0xB001, title="Movable", aumid="App.Movable", desktop_id=d1)
    locked = _FakeViewState(hwnd=0xB002, title="Locked", aumid="App.Locked", desktop_id=d1)
    harness = _FakeShellHarness(
        active_schema=schema,
        desktops=[_FakeDesktopState(d1, "One"), _FakeDesktopState(d2, "Two"), _FakeDesktopState(d3, "Three")],
        views=[movable, locked],
        current_index=0,
        non_movable_hwnds={0xB002},
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (build, ubr),
    )

    # Validation fails fast before opening COM
    with pytest.raises(TypeError):
        backend.switch_adjacent_desktop(123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        backend.switch_adjacent_desktop("up")  # type: ignore[arg-type]
    assert harness.session_count == 0

    # Boundary left without wrap raises DesktopNotFoundError
    with pytest.raises(DesktopNotFoundError):
        backend.switch_adjacent_desktop("left")

    # Wrap left lands on last desktop
    wrapped_left = backend.switch_adjacent_desktop("left", wrap=True)
    assert wrapped_left.id == d3
    assert harness.current_index == 2

    # Wrap right lands on first desktop
    wrapped_right = backend.switch_adjacent_desktop("right", wrap=True)
    assert wrapped_right.id == d1
    assert harness.current_index == 0

    # Regular right step uses build-specific GetAdjacentDesktop slot
    harness.vdm_slots_called.clear()
    stepped = backend.switch_adjacent_desktop("right")
    assert stepped.id == d2
    assert schema.slot_get_adjacent in harness.vdm_slots_called

    # can_move_window works across all schemas
    assert backend.can_move_window(0xB001) is True
    assert backend.can_move_window(0xB002) is False
    with pytest.raises(WindowNotFoundError):
        backend.can_move_window(0xDEAD)

    # Unexpected GetAdjacentDesktop error must propagate as VdaComError
    harness.fail_adjacent_hr = E_ACCESSDENIED
    with pytest.raises(VdaComError) as exc_info:
        backend.switch_adjacent_desktop("left", wrap=True)
    assert exc_info.value.hresult == E_ACCESSDENIED

    harness.fail_adjacent_hr = RPC_S_SERVER_UNAVAILABLE
    with pytest.raises(ShellUnavailableError):
        backend.switch_adjacent_desktop("left", wrap=True)

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}


@pytest.mark.parametrize(
    ("schema", "build", "ubr"),
    [
        (GT_WIN10_V1, 18363, 0),
        (GT_WIN10_V2, 19045, 0),
        (GT_WIN11_22000, 22000, 1000),
        (GT_WIN11_22621, 22621, 2215),
        (GT_WIN11_22631, 22631, 2861),
        (GT_WIN11_26100, 26100, 100),
    ],
)
def test_move_desktop_and_switch_and_move_window_across_all_builds(monkeypatch, schema, build, ubr):
    d1, d2, d3 = uuid4(), uuid4(), uuid4()
    w1 = _FakeViewState(hwnd=0xC001, title="Active", aumid="App.Active", desktop_id=d1)
    w2 = _FakeViewState(hwnd=0xC002, title="Bg", aumid="App.Bg", desktop_id=d1)
    harness = _FakeShellHarness(
        active_schema=schema,
        desktops=[_FakeDesktopState(d1, "One"), _FakeDesktopState(d2, "Two"), _FakeDesktopState(d3, "Three")],
        views=[w1, w2],
        current_index=0,
        foreground_hwnd=0xC001,
    )
    _patch_harness(monkeypatch, harness)

    backend = ComDesktopBackend(
        session_factory=harness.make_session,
        version_provider=lambda: (build, ubr),
    )

    # Fail-fast index validation before COM
    with pytest.raises(TypeError):
        backend.move_desktop(1, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        backend.move_desktop(1, 0)
    assert harness.session_count == 0

    if schema.slot_move_desktop is None:
        with pytest.raises(UnsupportedBuildError):
            backend.move_desktop(d3, 1)
    else:
        with pytest.raises(ValueError, match="out of range"):
            backend.move_desktop(d3, 99)
        backend.move_desktop(d3, 1)
        assert [d.id for d in backend.get_desktops()] == [d3, d1, d2]

    # switch_and_move_window on foreground window uses slot 10 ONLY on Build 26100+
    harness.vdm_slots_called.clear()
    backend.switch_and_move_window(0xC001, d2)
    assert w1.desktop_id == d2
    assert harness.desktops[harness.current_index].uid == d2
    if schema.slot_switch_move_fg is not None:
        assert schema.slot_switch_move_fg in harness.vdm_slots_called
    else:
        assert schema.slot_move_view in harness.vdm_slots_called
        assert schema.slot_switch in harness.vdm_slots_called

    # Non-foreground window ALWAYS uses MoveViewToDesktop + SwitchDesktop (never slot 10)
    harness.vdm_slots_called.clear()
    backend.switch_and_move_window(0xC002, d1)
    assert w2.desktop_id == d1
    assert harness.desktops[harness.current_index].uid == d1
    if schema.slot_switch_move_fg is not None:
        assert schema.slot_switch_move_fg not in harness.vdm_slots_called
    assert schema.slot_move_view in harness.vdm_slots_called
    assert schema.slot_switch in harness.vdm_slots_called

    with pytest.raises(WindowNotFoundError):
        backend.switch_and_move_window(0xDEAD, d1)
    with pytest.raises(DesktopNotFoundError):
        backend.switch_and_move_window(0xC001, uuid4())

    assert harness.alive_ptrs == {}
    assert harness.alive_cotaskmem == {}
