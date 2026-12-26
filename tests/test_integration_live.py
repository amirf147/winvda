# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Live integration tests executed against running Windows Shell."""

import ctypes
from uuid import UUID, uuid4

import pytest

import winvda

pytestmark = pytest.mark.live


def test_live_get_desktops():
    desktops = winvda.get_desktops()
    assert len(desktops) >= 1
    for idx, d in enumerate(desktops):
        assert d.number == idx + 1
        assert d.id is not None
        assert isinstance(d.name, str)


def test_live_get_current_desktop():
    cur = winvda.get_current_desktop()
    assert cur is not None
    assert cur.number >= 1
    assert cur.id is not None


def test_live_sync_pinned_apps():
    synced = winvda.sync_pinned_apps()
    assert isinstance(synced, int)
    assert synced >= 0


def test_live_get_window_view_resolves_desktop_id():
    hwnd = winvda.get_foreground_window()
    assert isinstance(hwnd, int)
    if hwnd:
        try:
            view = winvda.get_window_view(hwnd)
        except winvda.WindowNotFoundError:
            return
        assert view.hwnd == hwnd
        # If the foreground window is a regular non-pinned shell view, desktop_id must resolve via slot 25
        if not view.is_pinned and view.desktop_id is not None:
            assert isinstance(view.desktop_id, UUID)
            desktop_ids = {d.id for d in winvda.get_desktops()}
            assert view.desktop_id in desktop_ids


def test_live_desktop_create_rename_remove():
    initial_count = len(winvda.get_desktops())

    # Create
    new_d = winvda.create_desktop(name="Pytest Temporary Desktop")
    assert new_d is not None
    assert new_d.name == "Pytest Temporary Desktop"
    assert len(winvda.get_desktops()) == initial_count + 1

    # Rename
    winvda.set_desktop_name(new_d.id, "Pytest Renamed Desktop")
    renamed_d = [d for d in winvda.get_desktops() if d.id == new_d.id][0]
    assert renamed_d.name == "Pytest Renamed Desktop"

    # Remove
    winvda.remove_desktop(new_d.id)
    assert len(winvda.get_desktops()) == initial_count


def test_move_window_invalid_hwnd():
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.move_window_to_desktop(0xDEADBEEF, 1)


def test_live_missing_desktop_uuid_raises_desktop_not_found():
    missing = uuid4()
    with pytest.raises(winvda.DesktopNotFoundError):
        winvda.switch_desktop(missing)
    with pytest.raises(winvda.DesktopNotFoundError):
        winvda.set_desktop_name(missing, "NonExistent")


def test_live_non_view_hwnd_raises_window_not_found():
    desktop_hwnd = int(ctypes.windll.user32.GetDesktopWindow())
    assert desktop_hwnd != 0
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.get_window_view(desktop_hwnd)
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.is_window_pinned(desktop_hwnd)
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.is_app_pinned(desktop_hwnd)
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.pin_window(desktop_hwnd)
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.unpin_window(desktop_hwnd)
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.move_window_to_desktop(desktop_hwnd, 1)


def test_live_get_thumbnail_window_roundtrip():
    from winvda._backends import ComViewService
    from winvda._com import ComSession
    from winvda._win32 import user32

    views = ComViewService()
    fg_hwnd = winvda.get_foreground_window()

    with ComSession() as session:
        with views.acquire_collection(session) as p_avc:
            # Verify slot 9 round-trips foreground HWND when it has a managed shell view
            if fg_hwnd:
                try:
                    with views.get_view_for_hwnd(p_avc.raw, fg_hwnd) as p_view:
                        assert views.get_thumbnail_window(p_view.raw) == fg_hwnd
                except winvda.WindowNotFoundError:
                    pass

            # Verify z-order enumerated views resolve back to valid Win32 HWNDs
            view_count = 0
            resolved_hwnds = []
            for p_view in views.iter_views_by_z_order(p_avc.raw):
                view_count += 1
                hwnd = views.get_thumbnail_window(p_view.raw)
                if hwnd is not None:
                    assert isinstance(hwnd, int) and hwnd > 0
                    assert user32.IsWindow(hwnd)
                    resolved_hwnds.append(hwnd)
            if view_count > 0:
                assert len(resolved_hwnds) >= 1


def test_live_direct_pin_checks_match_window_view():
    hwnd = winvda.get_foreground_window()
    if not hwnd:
        return
    try:
        view = winvda.get_window_view(hwnd)
    except winvda.WindowNotFoundError:
        return
    assert winvda.is_window_pinned(hwnd) is view.is_pinned
    assert winvda.is_app_pinned(hwnd) is view.is_app_pinned


def test_hstring_lifecycle():
    from winvda._win32 import create_hstring, delete_hstring

    # Safe release of null
    delete_hstring(None)

    # Valid string allocation and release
    hstr = create_hstring("test_string")
    assert hstr is not None
    delete_hstring(hstr)


def test_live_window_enumeration_and_filtering():
    all_windows = winvda.get_windows()
    pinned_windows = winvda.get_pinned_windows()
    current = winvda.get_current_desktop()

    all_hwnds = [w.hwnd for w in all_windows]
    assert len(all_hwnds) == len(set(all_hwnds))
    for w in pinned_windows:
        assert w.is_pinned or w.is_app_pinned

    cur_only = winvda.get_desktop_windows(current.id, include_pinned=False)
    cur_with_pinned = winvda.get_desktop_windows(current.id, include_pinned=True)
    assert all(not (w.is_pinned or w.is_app_pinned) and w.desktop_id == current.id for w in cur_only)
    assert len(cur_with_pinned) >= len(cur_only)

    with pytest.raises(winvda.DesktopNotFoundError):
        winvda.get_desktop_windows(uuid4())


def test_live_root_owner_can_move_and_batch_validation():
    fg_raw = winvda.get_foreground_window()
    fg_root = winvda.get_foreground_window(root_owner=True)
    assert isinstance(fg_root, int)
    if fg_raw:
        assert isinstance(winvda.get_root_owner_window(fg_raw), int)
        try:
            assert isinstance(winvda.can_move_window(fg_raw), bool)
        except winvda.WindowNotFoundError:
            pass

    desktop_hwnd = int(ctypes.windll.user32.GetDesktopWindow())
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.can_move_window(0xDEADBEEF)
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.can_move_window(desktop_hwnd)
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.switch_and_move_window(0xDEADBEEF, 1)
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.switch_and_move_window(desktop_hwnd, 1)

    assert winvda.pin_windows([]) == 0
    assert winvda.unpin_windows([]) == 0
    assert winvda.move_windows_to_desktop([], 1) == 0
    with pytest.raises(winvda.WindowNotFoundError):
        winvda.pin_windows([0xDEADBEEF])
    assert winvda.pin_windows([0xDEADBEEF], ignore_missing=True) == 0
    assert winvda.move_windows_to_desktop([0xDEADBEEF], 1, ignore_missing=True) == 0


def test_live_move_desktop_roundtrip():
    initial = winvda.get_desktops()
    temp = winvda.create_desktop(name="Pytest Move Desktop Temp")
    try:
        winvda.move_desktop(temp.id, 1)
        assert winvda.get_desktops()[0].id == temp.id
        winvda.move_desktop(temp.id, len(initial) + 1)
        assert winvda.get_desktops()[-1].id == temp.id
    finally:
        winvda.remove_desktop(temp.id)
    assert len(winvda.get_desktops()) == len(initial)


def test_live_switch_adjacent_boundary():
    desktops = winvda.get_desktops()
    current = winvda.get_current_desktop()
    if current.number == 1:
        with pytest.raises(winvda.DesktopNotFoundError):
            winvda.switch_adjacent_desktop("left")
    if current.number == len(desktops):
        with pytest.raises(winvda.DesktopNotFoundError):
            winvda.switch_adjacent_desktop("right")
