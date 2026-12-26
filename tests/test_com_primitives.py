# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Unit tests for RAII COM primitives, Win32 ctypes signatures, and ComSession semantics."""

import ctypes
import importlib
import os
import subprocess
import sys
from ctypes import c_void_p
from pathlib import Path

import pytest

import winvda
import winvda._com as com_mod
import winvda._win32 as win32_mod
import winvda.engine as engine_mod
import winvda.pinning as pinning_mod
from winvda._vtables import CONFIG_26100, CLSID_VirtualDesktopManagerInternal
from winvda._win32 import (
    E_FAIL,
    E_NOINTERFACE,
    E_POINTER,
    GA_ROOTOWNER,
    RPC_E_CHANGED_MODE,
    RPC_S_SERVER_UNAVAILABLE,
    S_FALSE,
    S_OK,
    _load_win32_libraries,
    _UnsupportedPlatformLibrary,
    call_vtable,
    create_hstring,
    delete_hstring,
    get_foreground_window,
    get_root_owner_window,
    read_hstring,
    user32,
)
from winvda.errors import ShellUnavailableError, UnsupportedBuildError, VdaComError


def test_com_ptr_lifecycle_and_detach(monkeypatch):
    released = []
    monkeypatch.setattr(com_mod, "safe_release", lambda ptr: released.append(ptr.value))

    with com_mod.ComPtr(c_void_p(0x1001)) as ptr:
        assert bool(ptr) is True
        assert ptr.raw.value == 0x1001
    assert released == [0x1001]

    # Idempotent release
    ptr.release()
    assert released == [0x1001]

    # Detach transfers ownership without releasing
    with com_mod.ComPtr(c_void_p(0x1002)) as owned:
        raw = owned.detach()
        assert raw.value == 0x1002
        assert bool(owned) is False
    assert released == [0x1001]


def test_com_ptr_releases_on_exception(monkeypatch):
    released = []
    monkeypatch.setattr(com_mod, "safe_release", lambda ptr: released.append(ptr.value))

    with pytest.raises(RuntimeError, match="boom"):
        with com_mod.ComPtr(c_void_p(0x2001)):
            raise RuntimeError("boom")

    assert released == [0x2001]


def test_hstring_lifecycle_on_exception(monkeypatch):
    freed = []
    monkeypatch.setattr(com_mod, "create_hstring", lambda text: c_void_p(0x3001))
    monkeypatch.setattr(com_mod, "delete_hstring", lambda h: freed.append(h.value))

    with pytest.raises(ValueError, match="fail"):
        with com_mod.HString("Coding") as hstr:
            assert hstr.raw.value == 0x3001
            raise ValueError("fail")

    assert freed == [0x3001]


def test_win32_64bit_hwnd_and_foreground_window_int(monkeypatch):
    # Must not raise OverflowError for 64-bit HWND values
    assert bool(user32.IsWindow(0x100000001)) is False

    # get_foreground_window must always return an int, even if Win32 returns NULL/None
    class _NullFgUser32:
        def GetForegroundWindow(self):
            return None

    monkeypatch.setattr(win32_mod, "user32", _NullFgUser32())
    fg = get_foreground_window()
    assert fg == 0
    assert isinstance(fg, int)
    assert get_foreground_window(root_owner=True) == 0


def test_get_root_owner_and_foreground_normalization(monkeypatch):
    calls = []

    class _FakeUser32:
        def __init__(self, fg, ancestor):
            self._fg = fg
            self._ancestor = ancestor

        def GetForegroundWindow(self):
            return self._fg

        def GetAncestor(self, hwnd, flags):
            calls.append((hwnd, flags))
            return self._ancestor

    monkeypatch.setattr(win32_mod, "user32", _FakeUser32(fg=0x2002, ancestor=0x1001))
    assert get_root_owner_window(0) == 0
    assert get_root_owner_window(0x2002) == 0x1001
    assert get_foreground_window() == 0x2002
    assert get_foreground_window(root_owner=True) == 0x1001
    assert all(flag == GA_ROOTOWNER for _hwnd, flag in calls)

    # When GetAncestor returns NULL/None, get_foreground_window(root_owner=True) falls back to fg HWND
    monkeypatch.setattr(win32_mod, "user32", _FakeUser32(fg=0x2002, ancestor=None))
    assert get_root_owner_window(0x2002) == 0
    assert get_foreground_window(root_owner=True) == 0x2002


class _FakeOle32:
    def __init__(self, init_hr: int, create_hr: int = S_OK, sp_ptr: int = 0x5000):
        self.init_hr = init_hr
        self.create_hr = create_hr
        self.sp_ptr = sp_ptr
        self.uninit_calls = 0
        self.create_calls = 0

    def CoInitializeEx(self, _reserved, _coinit):
        return self.init_hr

    def CoCreateInstance(self, _clsid, _outer, _ctx, _iid, out_ptr):
        self.create_calls += 1
        if self.create_hr >= 0:
            out_ptr._obj.value = self.sp_ptr
        return self.create_hr

    def CoUninitialize(self):
        self.uninit_calls += 1


@pytest.mark.parametrize(
    ("init_hr", "expected_uninit"),
    [
        (S_OK, 1),
        (S_FALSE, 1),
        (RPC_E_CHANGED_MODE, 0),
        (RPC_E_CHANGED_MODE - (1 << 32), 0),
    ],
)
def test_com_session_apartment_handling(monkeypatch, init_hr, expected_uninit):
    fake_ole = _FakeOle32(init_hr=init_hr)
    released = []
    monkeypatch.setattr(com_mod, "ole32", fake_ole)
    monkeypatch.setattr(com_mod, "safe_release", lambda ptr: released.append(ptr.value))

    with com_mod.ComSession() as session:
        assert session.service_provider.value == 0x5000

    assert released == [0x5000]
    assert fake_ole.uninit_calls == expected_uninit


def test_com_session_hard_coinitialize_failure(monkeypatch):
    # E_OUTOFMEMORY (0x8007000E as signed 32-bit int)
    fake_ole = _FakeOle32(init_hr=0x8007000E - (1 << 32))
    monkeypatch.setattr(com_mod, "ole32", fake_ole)

    with pytest.raises(VdaComError):
        with com_mod.ComSession():
            pass

    assert fake_ole.create_calls == 0
    assert fake_ole.uninit_calls == 0


def test_com_session_cocreate_failure_and_null_ptr_still_uninitializes(monkeypatch):
    fake_ole = _FakeOle32(init_hr=S_OK, create_hr=RPC_S_SERVER_UNAVAILABLE - (1 << 32))
    monkeypatch.setattr(com_mod, "ole32", fake_ole)

    with pytest.raises(ShellUnavailableError):
        with com_mod.ComSession():
            pass
    assert fake_ole.uninit_calls == 1

    # S_OK with null out-pointer must raise E_POINTER and still uninitialize
    fake_ole_null = _FakeOle32(init_hr=S_OK, create_hr=S_OK, sp_ptr=0)
    monkeypatch.setattr(com_mod, "ole32", fake_ole_null)
    with pytest.raises(VdaComError) as exc_info:
        with com_mod.ComSession():
            pass
    assert exc_info.value.hresult == E_POINTER
    assert fake_ole_null.uninit_calls == 1


def test_query_service_and_query_interface_error_paths(monkeypatch):
    fake_ole = _FakeOle32(init_hr=S_OK)
    monkeypatch.setattr(com_mod, "ole32", fake_ole)
    monkeypatch.setattr(com_mod, "safe_release", lambda _ptr: None)

    # try_query_service returns None on E_NOINTERFACE
    monkeypatch.setattr(com_mod, "call_vtable", lambda *args: E_NOINTERFACE - (1 << 32))
    with com_mod.ComSession() as session:
        assert session.try_query_service(CLSID_VirtualDesktopManagerInternal, CONFIG_26100.manager_iid, "QS") is None

    # try_query_service propagates ShellUnavailableError
    monkeypatch.setattr(com_mod, "call_vtable", lambda *args: RPC_S_SERVER_UNAVAILABLE - (1 << 32))
    with com_mod.ComSession() as session:
        with pytest.raises(ShellUnavailableError):
            session.try_query_service(CLSID_VirtualDesktopManagerInternal, CONFIG_26100.manager_iid, "QS")

    # query_service rejects null pointer on S_OK
    monkeypatch.setattr(com_mod, "call_vtable", lambda *args: S_OK)
    with com_mod.ComSession() as session:
        with pytest.raises(VdaComError) as exc_info:
            session.query_service(CLSID_VirtualDesktopManagerInternal, CONFIG_26100.manager_iid, "QS")
        assert exc_info.value.hresult == E_POINTER

    # query_interface supports allow_nointerface and rejects null pointer on S_OK
    monkeypatch.setattr(com_mod, "call_vtable", lambda *args: E_NOINTERFACE - (1 << 32))
    assert com_mod.query_interface(c_void_p(0x10), CONFIG_26100.desktop_iid, allow_nointerface=True) is None

    monkeypatch.setattr(com_mod, "call_vtable", lambda *args: S_OK)
    with pytest.raises(VdaComError) as exc_info:
        com_mod.query_interface(c_void_p(0x10), CONFIG_26100.desktop_iid)
    assert exc_info.value.hresult == E_POINTER


def test_iter_object_array_propagates_nointerface_and_shell_unavailable(monkeypatch):
    def _make_vtable(get_at_hr: int):
        def _call(_ptr, slot, _restype, _argtypes, *args):
            if slot == 3:
                args[0]._obj.value = 1
                return S_OK
            if slot == 4:
                return get_at_hr
            raise AssertionError(slot)

        return _call

    # E_NOINTERFACE must always propagate (even when strict=False)
    monkeypatch.setattr(com_mod, "call_vtable", _make_vtable(E_NOINTERFACE - (1 << 32)))
    with pytest.raises(VdaComError) as exc_info:
        list(com_mod.iter_object_array(c_void_p(0x10), CONFIG_26100.desktop_iid, strict=False))
    assert exc_info.value.hresult == E_NOINTERFACE

    # ShellUnavailableError must always propagate
    monkeypatch.setattr(com_mod, "call_vtable", _make_vtable(RPC_S_SERVER_UNAVAILABLE - (1 << 32)))
    with pytest.raises(ShellUnavailableError):
        list(com_mod.iter_object_array(c_void_p(0x10), CONFIG_26100.desktop_iid, strict=False))

    # Transient E_FAIL skips when strict=False, raises when strict=True
    monkeypatch.setattr(com_mod, "call_vtable", _make_vtable(E_FAIL - (1 << 32)))
    assert list(com_mod.iter_object_array(c_void_p(0x10), CONFIG_26100.desktop_iid, strict=False)) == []
    with pytest.raises(VdaComError):
        list(com_mod.iter_object_array(c_void_p(0x10), CONFIG_26100.desktop_iid, strict=True))


def test_non_windows_win32_guards_raise_unsupported_build_error(monkeypatch):
    fake_ole32, fake_user32, fake_combase, get_buf, del_str, create_str = _load_win32_libraries(None)
    assert isinstance(fake_ole32, _UnsupportedPlatformLibrary)
    assert isinstance(fake_user32, _UnsupportedPlatformLibrary)
    assert isinstance(fake_combase, _UnsupportedPlatformLibrary)
    assert (get_buf, del_str, create_str) == (None, None, None)

    with pytest.raises(UnsupportedBuildError):
        fake_ole32.CoInitializeEx(None, 0)
    with pytest.raises(UnsupportedBuildError):
        fake_user32.IsWindow(1)
    with pytest.raises(UnsupportedBuildError):
        fake_user32.GetForegroundWindow()
    with pytest.raises(UnsupportedBuildError):
        fake_user32.GetAncestor(1, GA_ROOTOWNER)

    monkeypatch.setattr(win32_mod, "combase", fake_combase)
    with pytest.raises(UnsupportedBuildError):
        create_hstring("Desktop")
    with pytest.raises(UnsupportedBuildError):
        read_hstring(c_void_p(0x10))
    with pytest.raises(UnsupportedBuildError):
        delete_hstring(c_void_p(0x10))
    delete_hstring(None)

    monkeypatch.delattr(ctypes, "WINFUNCTYPE", raising=False)
    with pytest.raises(UnsupportedBuildError):
        call_vtable(c_void_p(0x10), 0, ctypes.c_long, [])


def test_non_windows_import_and_invocation_in_clean_subprocess():
    repo_root = Path(__file__).resolve().parent.parent
    script = """
import ctypes
import sys

sys.platform = "linux"
for attr in ("windll", "WINFUNCTYPE"):
    if hasattr(ctypes, attr):
        delattr(ctypes, attr)

import winvda

calls = [
    lambda: winvda.get_desktops(),
    lambda: winvda.get_current_desktop(),
    lambda: winvda.switch_adjacent_desktop("right"),
    lambda: winvda.move_desktop(1, 1),
    lambda: winvda.can_move_window(1),
    lambda: winvda.switch_and_move_window(1, 1),
    lambda: winvda.get_desktop_windows(1),
    lambda: winvda.get_windows(),
    lambda: winvda.get_pinned_windows(),
    lambda: winvda.pin_windows([1]),
    lambda: winvda.unpin_windows([1]),
    lambda: winvda.move_windows_to_desktop([1], 1),
    lambda: winvda.get_foreground_window(),
    lambda: winvda.get_foreground_window(root_owner=True),
    lambda: winvda.get_root_owner_window(1),
    lambda: winvda.pin_window(1),
    lambda: winvda.unpin_window(1),
    lambda: winvda.toggle_pin_window(1),
    lambda: winvda.pin_app(1),
    lambda: winvda.unpin_app(1),
    lambda: winvda.toggle_pin_app(1),
    lambda: winvda.get_window_view(1),
    lambda: winvda.is_window_pinned(1),
    lambda: winvda.is_app_pinned(1),
    lambda: winvda.move_window_to_desktop(1, 1),
    lambda: winvda.sync_pinned_apps(),
]
for fn in calls:
    try:
        fn()
    except winvda.UnsupportedBuildError:
        continue
    raise AssertionError("Expected UnsupportedBuildError on non-Windows platform")
"""
    env = {**os.environ, "PYTHONPATH": str(repo_root)}
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"


def test_dead_stubs_removed_and_public_api_preserved():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("winvda.events")

    assert not hasattr(engine_mod, "transient_mta_session")
    assert not hasattr(engine_mod, "_resolve_target_uuid")
    assert not hasattr(pinning_mod, "transient_pinning_session")
    assert "transient_pinning_session" not in pinning_mod.__all__

    expected_public_apis = {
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
        "get_foreground_window",
        "get_root_owner_window",
    }
    for name in expected_public_apis:
        assert name in winvda.__all__
        assert callable(getattr(winvda, name))
