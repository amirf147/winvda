# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""RAII COM resource wrappers and unified call-scoped ComSession management.

Provides deterministic cleanup for COM interface pointers (IUnknown), WinRT
HSTRING handles, and out-of-process ImmersiveShell sessions across all winvda
subsystems (desktops, views, pinning, and future extensions).
"""

import ctypes
from ctypes import byref, c_void_p, wintypes
from types import TracebackType
from typing import Generator, Optional, Tuple, Type

from winvda._vtables import CLSID_ImmersiveShell, IID_IServiceProvider
from winvda._win32 import (
    CLSCTX_LOCAL_SERVER,
    COINIT_MULTITHREADED,
    E_NOINTERFACE,
    E_POINTER,
    GUID,
    HRESULT,
    RPC_E_CHANGED_MODE,
    call_vtable,
    check_hresult,
    create_hstring,
    delete_hstring,
    is_hresult_success,
    ole32,
    raise_if_shell_unavailable,
    safe_release,
)
from winvda.errors import VdaComError


class ComPtr:
    """Context-managed owner for a raw COM IUnknown interface pointer."""

    __slots__ = ("_ptr",)

    def __init__(self, ptr: Optional[c_void_p] = None) -> None:
        self._ptr: c_void_p = ptr if ptr is not None else c_void_p(0)

    @property
    def raw(self) -> c_void_p:
        """Return the underlying c_void_p without transferring ownership."""
        return self._ptr

    def __bool__(self) -> bool:
        return bool(self._ptr and getattr(self._ptr, "value", None))

    def release(self) -> None:
        """Idempotently release the owned COM interface pointer."""
        if self._ptr and getattr(self._ptr, "value", None):
            ptr = self._ptr
            self._ptr = c_void_p(0)
            safe_release(ptr)
        else:
            self._ptr = c_void_p(0)

    def detach(self) -> c_void_p:
        """Relinquish ownership and return the raw COM interface pointer."""
        ptr = self._ptr
        self._ptr = c_void_p(0)
        return ptr

    def __enter__(self) -> "ComPtr":
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        self.release()


class HString:
    """Context-managed owner for a Windows Runtime HSTRING handle."""

    __slots__ = ("_hstr",)

    def __init__(self, text: str) -> None:
        self._hstr: c_void_p = create_hstring(text)

    @property
    def raw(self) -> c_void_p:
        """Return the underlying HSTRING handle."""
        return self._hstr

    def close(self) -> None:
        """Idempotently free the owned HSTRING handle."""
        if self._hstr and getattr(self._hstr, "value", None):
            handle = self._hstr
            self._hstr = c_void_p(0)
            delete_hstring(handle)
        else:
            self._hstr = c_void_p(0)

    def __enter__(self) -> "HString":
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        self.close()


def query_interface(
    ptr: c_void_p,
    iid: GUID,
    *,
    allow_nointerface: bool = False,
    context: str = "IUnknown::QueryInterface",
) -> Optional[ComPtr]:
    """Invoke IUnknown::QueryInterface (slot 0) on a COM interface pointer."""
    out_ptr = c_void_p()
    hr = call_vtable(
        ptr,
        0,
        HRESULT,
        [ctypes.POINTER(GUID), ctypes.POINTER(c_void_p)],
        byref(iid),
        byref(out_ptr),
    )
    if allow_nointerface and (hr & 0xFFFFFFFF) == E_NOINTERFACE:
        if out_ptr:
            safe_release(out_ptr)
        return None
    check_hresult(hr, context)
    if not out_ptr:
        raise VdaComError(E_POINTER, "QueryInterface returned null interface pointer", context)
    return ComPtr(out_ptr)


def iter_object_array(
    p_array: c_void_p,
    item_iid: GUID,
    *,
    strict: bool = False,
    check_count: bool = True,
) -> Generator[Tuple[int, ComPtr], None, None]:
    """Iterate (index, ComPtr) pairs from a COM IObjectArray, releasing each pointer safely.

    Always propagates ShellUnavailableError and E_NOINTERFACE so schema mismatches
    and mid-enumeration explorer.exe crashes are never masked as empty results.
    When strict=True, any non-success GetAt HRESULT or null item raises VdaComError.
    """
    arr_len = wintypes.UINT()
    hr_len = call_vtable(
        p_array,
        3,  # IObjectArray::GetCount
        HRESULT,
        [ctypes.POINTER(wintypes.UINT)],
        byref(arr_len),
    )
    if check_count:
        check_hresult(hr_len, "IObjectArray::GetCount")
    elif not is_hresult_success(hr_len):
        raise_if_shell_unavailable(hr_len, "IObjectArray::GetCount")
        return

    for idx in range(arr_len.value):
        p_item = c_void_p()
        hr_get = call_vtable(
            p_array,
            4,  # IObjectArray::GetAt
            HRESULT,
            [wintypes.UINT, ctypes.POINTER(GUID), ctypes.POINTER(c_void_p)],
            idx,
            byref(item_iid),
            byref(p_item),
        )
        unsigned_hr = hr_get & 0xFFFFFFFF
        if not is_hresult_success(hr_get):
            if p_item:
                safe_release(p_item)
            raise_if_shell_unavailable(hr_get, "IObjectArray::GetAt")
            if strict or unsigned_hr == E_NOINTERFACE:
                check_hresult(hr_get, "IObjectArray::GetAt")
            continue
        if not p_item:
            if strict:
                raise VdaComError(E_POINTER, "IObjectArray::GetAt returned null item", "IObjectArray::GetAt")
            continue
        with ComPtr(p_item) as item:
            yield idx, item


class ComSession:
    """Call-scoped transient COM session anchored on ImmersiveShell IServiceProvider.

    Joins the Multithreaded Apartment (COINIT_MULTITHREADED), or safely executes
    inside a caller's pre-existing STA when CoInitializeEx returns RPC_E_CHANGED_MODE.
    Guarantees deterministic pointer release and balanced CoUninitialize on exit.
    """

    def __init__(self) -> None:
        self._co_initialized: bool = False
        self._sp: ComPtr = ComPtr()

    @property
    def service_provider(self) -> c_void_p:
        """Return the active IServiceProvider interface pointer."""
        return self._sp.raw

    def __enter__(self) -> "ComSession":
        hr_init = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        unsigned_init = hr_init & 0xFFFFFFFF
        if is_hresult_success(hr_init):
            self._co_initialized = True
        elif unsigned_init == RPC_E_CHANGED_MODE:
            # Calling thread already owns an STA apartment; operate within it without uninitializing.
            self._co_initialized = False
        else:
            check_hresult(hr_init, "CoInitializeEx(COINIT_MULTITHREADED)")

        p_sp = c_void_p()
        try:
            hr_sp = ole32.CoCreateInstance(
                byref(CLSID_ImmersiveShell),
                None,
                CLSCTX_LOCAL_SERVER,
                byref(IID_IServiceProvider),
                byref(p_sp),
            )
            check_hresult(hr_sp, "CoCreateInstance(CLSID_ImmersiveShell)")
            if not p_sp:
                raise VdaComError(
                    E_POINTER,
                    "CoCreateInstance returned null IServiceProvider pointer",
                    "CoCreateInstance(CLSID_ImmersiveShell)",
                )
            self._sp = ComPtr(p_sp)
        except Exception:
            if self._co_initialized:
                self._co_initialized = False
                ole32.CoUninitialize()
            raise

        return self

    def query_service(self, service_guid: GUID, interface_iid: GUID, context: str) -> ComPtr:
        """Acquire a required Shell COM service via IServiceProvider::QueryService (slot 3)."""
        p_out = c_void_p()
        hr = call_vtable(
            self._sp.raw,
            3,  # IServiceProvider::QueryService
            HRESULT,
            [ctypes.POINTER(GUID), ctypes.POINTER(GUID), ctypes.POINTER(c_void_p)],
            byref(service_guid),
            byref(interface_iid),
            byref(p_out),
        )
        check_hresult(hr, context)
        if not p_out:
            raise VdaComError(E_POINTER, "QueryService returned null interface pointer", context)
        return ComPtr(p_out)

    def try_query_service(self, service_guid: GUID, interface_iid: GUID, context: str) -> Optional[ComPtr]:
        """Attempt QueryService, returning None on E_NOINTERFACE while propagating transport errors."""
        p_out = c_void_p()
        hr = call_vtable(
            self._sp.raw,
            3,  # IServiceProvider::QueryService
            HRESULT,
            [ctypes.POINTER(GUID), ctypes.POINTER(GUID), ctypes.POINTER(c_void_p)],
            byref(service_guid),
            byref(interface_iid),
            byref(p_out),
        )
        if (hr & 0xFFFFFFFF) == E_NOINTERFACE:
            if p_out:
                safe_release(p_out)
            return None
        check_hresult(hr, context)
        if not p_out:
            return None
        return ComPtr(p_out)

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        self._sp.release()
        if self._co_initialized:
            self._co_initialized = False
            ole32.CoUninitialize()
