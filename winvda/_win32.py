# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Low-level Win32 and COM interop bindings via standard library ctypes."""

import ctypes
import sys
import uuid
from ctypes import byref, c_long, c_void_p, wintypes
from typing import Any, Callable, List, NoReturn, Optional, Tuple

from winvda.errors import ShellUnavailableError, UnsupportedBuildError, VdaComError, VdaError

HRESULT = c_long

# COM apartment flags
COINIT_MULTITHREADED = 0x0
COINIT_APARTMENTTHREADED = 0x2
COINIT_DISABLE_OLE1DDE = 0x4

# COM execution contexts
CLSCTX_INPROC_SERVER = 0x1
CLSCTX_LOCAL_SERVER = 0x4

# HRESULT Constants
S_OK = 0x00000000
S_FALSE = 0x00000001
E_NOTIMPL = 0x80004001
E_NOINTERFACE = 0x80004002
E_POINTER = 0x80004003
E_FAIL = 0x80004005
E_ACCESSDENIED = 0x80070005
E_ELEMENTNOTFOUND = 0x80070490
TYPE_E_ELEMENTNOTFOUND = 0x8002802B
TYPE_E_OUTOFBOUNDS = 0x80028CA1
REGDB_E_CLASSNOTREG = 0x80040154

# Win32 GetAncestor flags
GA_ROOTOWNER = 3
CO_E_SERVER_EXEC_FAILURE = 0x80080005
RPC_E_CHANGED_MODE = 0x80010106
RPC_E_DISCONNECTED = 0x80010108
RPC_E_WRONG_THREAD = 0x8001010E
RPC_S_SERVER_UNAVAILABLE = 0x800706BA

# Shell unavailable error set
SHELL_UNAVAILABLE_HRESULTS = frozenset(
    {
        RPC_S_SERVER_UNAVAILABLE,
        RPC_E_DISCONNECTED,
        CO_E_SERVER_EXEC_FAILURE,
        REGDB_E_CLASSNOTREG,
    }
)

# Missing Shell element error set (desktop UUIDs, window views)
MISSING_ELEMENT_HRESULTS = frozenset(
    {
        TYPE_E_ELEMENTNOTFOUND,
        E_ELEMENTNOTFOUND,
    }
)


class GUID(ctypes.Structure):
    """Win32 GUID representation."""

    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]


class _UnsupportedPlatformLibrary:
    """Fallback proxy bound when ctypes.windll is unavailable (non-Windows hosts)."""

    def __init__(self, name: str) -> None:
        self._name = name

    def __getattr__(self, symbol: str) -> Callable[..., NoReturn]:
        def _unsupported(*_args: Any, **_kwargs: Any) -> NoReturn:
            raise UnsupportedBuildError(f"winvda only runs on Windows (win32); cannot invoke {self._name}.{symbol}")

        return _unsupported


def _load_win32_libraries(windll: Any) -> Tuple[Any, Any, Any, Any, Any, Any]:
    """Bind native Win32/COM DLL handles or non-Windows fallback proxies."""
    if windll is None:
        return (
            _UnsupportedPlatformLibrary("ole32"),
            _UnsupportedPlatformLibrary("user32"),
            _UnsupportedPlatformLibrary("combase"),
            None,
            None,
            None,
        )

    _ole32 = windll.ole32
    _user32 = windll.user32
    _combase = getattr(windll, "combase", _ole32)

    # Explicit Win32 / COM function signatures (prevents 64-bit HWND truncation and OverflowError)
    _ole32.CoInitializeEx.argtypes = [c_void_p, wintypes.DWORD]
    _ole32.CoInitializeEx.restype = HRESULT

    _ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(GUID),
        c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(GUID),
        ctypes.POINTER(c_void_p),
    ]
    _ole32.CoCreateInstance.restype = HRESULT

    _ole32.CoUninitialize.argtypes = []
    _ole32.CoUninitialize.restype = None

    _ole32.CoTaskMemFree.argtypes = [c_void_p]
    _ole32.CoTaskMemFree.restype = None

    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL

    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int

    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int

    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND

    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetAncestor.restype = wintypes.HWND

    # Windows Runtime String APIs
    get_buf = getattr(_combase, "WindowsGetStringRawBuffer", None)
    if get_buf:
        get_buf.restype = wintypes.LPCWSTR
        get_buf.argtypes = [c_void_p, ctypes.POINTER(wintypes.UINT)]

    del_str = getattr(_combase, "WindowsDeleteString", None)
    if del_str:
        del_str.restype = HRESULT
        del_str.argtypes = [c_void_p]

    create_str = getattr(_combase, "WindowsCreateString", None)
    if create_str:
        create_str.restype = HRESULT
        create_str.argtypes = [
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.POINTER(c_void_p),
        ]

    return (_ole32, _user32, _combase, get_buf, del_str, create_str)


(
    ole32,
    user32,
    combase,
    _WindowsGetStringRawBuffer,
    _WindowsDeleteString,
    _WindowsCreateString,
) = _load_win32_libraries(getattr(ctypes, "windll", None) if sys.platform == "win32" else None)


def py_uuid_to_guid(u: uuid.UUID) -> GUID:
    """Convert Python UUID to ctypes GUID."""
    fields = u.fields
    data4 = (wintypes.BYTE * 8)(*u.bytes[8:])
    return GUID(fields[0], fields[1], fields[2], data4)


def guid_to_py_uuid(g: GUID) -> uuid.UUID:
    """Convert ctypes GUID to Python UUID."""
    return uuid.UUID(bytes_le=bytes(g))


def is_hresult_success(hr: int) -> bool:
    """Return True if a signed or unsigned 32-bit COM HRESULT indicates success."""
    return ((hr & 0xFFFFFFFF) & 0x80000000) == 0


def raise_if_shell_unavailable(hr: int, context: Optional[str] = None) -> None:
    """Raise ShellUnavailableError if HRESULT indicates an Explorer/RPC transport failure."""
    unsigned_hr = hr & 0xFFFFFFFF
    if unsigned_hr in SHELL_UNAVAILABLE_HRESULTS:
        raise ShellUnavailableError(
            unsigned_hr,
            "Windows Shell (explorer.exe) is unavailable or restarting",
            context,
        )


def check_hresult(hr: int, context: Optional[str] = None) -> None:
    """Validate COM HRESULT and raise appropriate library exceptions."""
    if is_hresult_success(hr):
        return
    raise_if_shell_unavailable(hr, context)
    raise VdaComError(hr & 0xFFFFFFFF, "COM call returned error", context)


def call_vtable(ptr: c_void_p, slot: int, restype: Any, argtypes: List[Any], *args: Any) -> Any:
    """Execute a virtual method table slot dispatch on a COM interface pointer."""
    winfunctype = getattr(ctypes, "WINFUNCTYPE", None)
    if winfunctype is None:
        raise UnsupportedBuildError("winvda only runs on Windows (win32)")
    if not ptr:
        raise VdaComError(E_POINTER, "Attempted vtable call on null interface pointer")
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(c_void_p))).contents
    func_ptr = vtable[slot]
    proto = winfunctype(restype, c_void_p, *argtypes)
    func = proto(func_ptr)
    return func(ptr, *args)


def safe_release(ptr: Optional[c_void_p]) -> None:
    """Release an IUnknown interface pointer safely (Slot 2).

    Destructors and cleanup routines in COM must be non-throwing (noexcept).
    If the remote server (explorer.exe) terminated during execution, invoking
    Release on a dead RPC proxy raises an RPC communication failure. We
    explicitly suppress RPC/COM transport errors during teardown to avoid
    masking the primary exception in caller finally blocks.
    """
    if ptr and getattr(ptr, "value", None):
        try:
            call_vtable(ptr, 2, wintypes.ULONG, [])
        except (OSError, VdaError):
            pass


def read_hstring(hstr: c_void_p) -> str:
    """Read a Windows HSTRING into a Python str and free the handle."""
    if isinstance(combase, _UnsupportedPlatformLibrary):
        raise UnsupportedBuildError("winvda only runs on Windows (win32)")
    if not hstr or not getattr(hstr, "value", None):
        return ""
    try:
        if not _WindowsGetStringRawBuffer:
            return ""
        length = wintypes.UINT()
        raw = _WindowsGetStringRawBuffer(hstr, byref(length))
        return str(raw) if raw else ""
    finally:
        if _WindowsDeleteString:
            _WindowsDeleteString(hstr)


def create_hstring(text: str) -> c_void_p:
    """Create a Windows HSTRING from a Python str."""
    if isinstance(combase, _UnsupportedPlatformLibrary):
        raise UnsupportedBuildError("winvda only runs on Windows (win32)")
    if not _WindowsCreateString:
        return c_void_p()
    out_hstr = c_void_p()
    hr = _WindowsCreateString(text, len(text), byref(out_hstr))
    check_hresult(hr, "WindowsCreateString")
    return out_hstr


def delete_hstring(hstr: Optional[c_void_p]) -> None:
    """Release an unmanaged Windows HSTRING handle."""
    if not hstr or not getattr(hstr, "value", None):
        return
    if isinstance(combase, _UnsupportedPlatformLibrary):
        raise UnsupportedBuildError("winvda only runs on Windows (win32)")
    if _WindowsDeleteString:
        _WindowsDeleteString(hstr)


def get_window_title(hwnd: int) -> str:
    """Retrieve window title text via Win32 GetWindowTextW."""
    if not user32.IsWindow(hwnd):
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_root_owner_window(hwnd: int) -> int:
    """Resolve the root owner window handle via Win32 GetAncestor(GA_ROOTOWNER)."""
    if not hwnd:
        return 0
    root = user32.GetAncestor(hwnd, GA_ROOTOWNER)
    return int(root) if root else 0


def get_foreground_window(root_owner: bool = False) -> int:
    """Retrieve handle to active foreground window via Win32 GetForegroundWindow.

    When root_owner is True, normalizes owned dialogs and popups to their
    GA_ROOTOWNER ancestor window when available.
    """
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0
    hwnd_int = int(hwnd)
    if root_owner:
        root = user32.GetAncestor(hwnd_int, GA_ROOTOWNER)
        return int(root) if root else hwnd_int
    return hwnd_int
