# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Amir Farhadi
"""Unit tests for Windows build vtable schemas and UBR-aware ranking."""

import uuid

import pytest

from winvda._vtables import (
    ADJACENT_DESKTOP_LEFT,
    ADJACENT_DESKTOP_RIGHT,
    ALL_CONFIGS,
    APP_VIEW_COLLECTION_SLOTS,
    APP_VIEW_SLOTS,
    CONFIG_14393,
    CONFIG_19041,
    CONFIG_22000,
    CONFIG_22621,
    CONFIG_22631,
    CONFIG_26100,
    PINNED_APPS_SLOTS,
    get_active_build_config,
    rank_configs_for_build,
)
from winvda._win32 import guid_to_py_uuid
from winvda.errors import UnsupportedBuildError


def test_active_build_config_detection():
    config = get_active_build_config()
    assert config is not None
    assert config.slot_get_count == 3
    assert config.slot_get_desktops in (7, 8)
    assert config.slot_vd_get_id == 4


def test_all_configs_integrity():
    for cfg in ALL_CONFIGS:
        assert cfg.build_min > 0
        assert cfg.build_max >= cfg.build_min
        assert cfg.ubr_min >= 0
        if cfg.build_min == cfg.build_max and cfg.ubr_max is not None:
            assert cfg.ubr_min <= cfg.ubr_max
        assert cfg.windows_version in (10, 11)
        assert cfg.slot_get_count == 3
        assert cfg.slot_vd_get_id == 4
        assert cfg.name

    assert (CONFIG_14393.build_min, CONFIG_14393.ubr_min) == (14393, 0)
    assert (CONFIG_14393.build_max, CONFIG_14393.ubr_max) == (19040, None)
    assert (CONFIG_19041.build_min, CONFIG_19041.ubr_min) == (19041, 0)
    assert (CONFIG_19041.build_max, CONFIG_19041.ubr_max) == (21999, None)
    assert (CONFIG_22000.build_min, CONFIG_22000.ubr_min) == (22000, 0)
    assert (CONFIG_22000.build_max, CONFIG_22000.ubr_max) == (22621, 2214)
    assert (CONFIG_22621.build_min, CONFIG_22621.ubr_min) == (22621, 2215)
    assert (CONFIG_22621.build_max, CONFIG_22621.ubr_max) == (22630, None)
    assert (CONFIG_22631.build_min, CONFIG_22631.ubr_min) == (22631, 0)
    assert (CONFIG_22631.build_max, CONFIG_22631.ubr_max) == (22631, 3084)
    assert (CONFIG_26100.build_min, CONFIG_26100.ubr_min) == (22631, 3085)
    assert (CONFIG_26100.build_max, CONFIG_26100.ubr_max) == (99999, None)

    # Consecutive configs (descending) partition the supported (build, ubr) space without gaps or overlaps.
    for newer, older in zip(ALL_CONFIGS, ALL_CONFIGS[1:]):
        if older.ubr_max is None:
            assert newer.build_min == older.build_max + 1
            assert newer.ubr_min == 0
        else:
            assert newer.build_min == older.build_max
            assert newer.ubr_min == older.ubr_max + 1


def test_win10_2004_22h2_uses_v2_naming_interfaces():
    assert guid_to_py_uuid(CONFIG_19041.manager_iid) == uuid.UUID("{0F3A72B0-4566-487E-9A33-4ED302F6D6CE}")
    assert guid_to_py_uuid(CONFIG_19041.desktop_iid) == uuid.UUID("{31EBDE3F-6EC3-4CBD-B9FB-0EF6D09B41F4}")
    assert CONFIG_19041.slot_vd_get_id == 4
    assert CONFIG_19041.slot_vd_get_name == 5
    assert CONFIG_19041.slot_set_name == 14

    # Legacy v1 fallback retains v1 IIDs with naming explicitly disabled
    assert guid_to_py_uuid(CONFIG_14393.manager_iid) == uuid.UUID("{F31574D6-B682-4CDC-BD56-1827860ABEC6}")
    assert guid_to_py_uuid(CONFIG_14393.desktop_iid) == uuid.UUID("{FF72FFDD-BE7E-43FC-9C03-AD81681E88E4}")
    assert CONFIG_14393.slot_vd_get_name is None
    assert CONFIG_14393.slot_set_name is None


def test_win11_22000_accounts_for_get_all_current_desktops_at_slot_7():
    assert guid_to_py_uuid(CONFIG_22000.manager_iid) == uuid.UUID("{B2F925B9-5A0F-4D2E-9F4D-2B1507593C10}")
    assert CONFIG_22000.get_count_takes_hwnd is True
    assert CONFIG_22000.slot_get_desktops == 8
    assert CONFIG_22000.slot_switch_desktop == 10
    assert CONFIG_22000.slot_create_desktop == 11
    assert CONFIG_22000.slot_remove_desktop == 13
    assert CONFIG_22000.slot_find_desktop == 14
    assert CONFIG_22000.slot_set_name == 16
    assert CONFIG_22000.slot_vd_get_name == 6


def test_view_and_pinned_slot_tables():
    assert ADJACENT_DESKTOP_LEFT == 3
    assert ADJACENT_DESKTOP_RIGHT == 4
    assert APP_VIEW_COLLECTION_SLOTS.get_views_by_z_order == 4
    assert APP_VIEW_COLLECTION_SLOTS.get_view_for_hwnd == 6
    assert APP_VIEW_SLOTS.get_thumbnail_window == 9
    assert APP_VIEW_SLOTS.get_app_user_model_id == 17
    assert APP_VIEW_SLOTS.get_virtual_desktop_id == 25
    assert PINNED_APPS_SLOTS.is_app_id_pinned == 3
    assert PINNED_APPS_SLOTS.pin_app_id == 4
    assert PINNED_APPS_SLOTS.unpin_app_id == 5
    assert PINNED_APPS_SLOTS.is_view_pinned == 6
    assert PINNED_APPS_SLOTS.pin_view == 7
    assert PINNED_APPS_SLOTS.unpin_view == 8


def test_extended_manager_slot_matrix():
    expected = [
        (CONFIG_14393, (5, 8, None, None, False)),
        (CONFIG_19041, (5, 8, None, None, False)),
        (CONFIG_22000, (5, 9, None, 12, True)),
        (CONFIG_22621, (5, 8, None, 11, False)),
        (CONFIG_22631, (5, 8, None, 11, False)),
        (CONFIG_26100, (5, 8, 10, 12, False)),
    ]
    for cfg, (can_move, adjacent, switch_fg, move_desktop, move_takes_hwnd) in expected:
        assert cfg.slot_can_view_move_desktops == can_move
        assert cfg.slot_get_adjacent_desktop == adjacent
        assert cfg.slot_switch_desktop_and_move_foreground_view == switch_fg
        assert cfg.slot_move_desktop == move_desktop
        assert cfg.move_desktop_takes_hwnd is move_takes_hwnd


@pytest.mark.parametrize(
    ("build", "ubr", "expected_first", "expected_second"),
    [
        (19045, 5000, CONFIG_19041, CONFIG_14393),
        (19041, 0, CONFIG_19041, CONFIG_14393),
        (18363, 0, CONFIG_14393, CONFIG_19041),
        (22000, 1000, CONFIG_22000, CONFIG_22621),
        (22621, 1000, CONFIG_22000, CONFIG_22621),
        (22621, 2214, CONFIG_22000, CONFIG_22621),
        (22621, 2215, CONFIG_22621, CONFIG_22000),
        (22621, 0, CONFIG_22621, CONFIG_22000),
        (22631, 2861, CONFIG_22631, CONFIG_26100),
        (22631, 3084, CONFIG_22631, CONFIG_26100),
        (22631, 3085, CONFIG_26100, CONFIG_22631),
        (22631, 0, CONFIG_26100, CONFIG_22631),
        (26100, 1, CONFIG_26100, CONFIG_22631),
        (26300, 0, CONFIG_26100, CONFIG_22631),
        (100000, 0, CONFIG_26100, CONFIG_22631),
    ],
)
def test_rank_configs_for_build(build, ubr, expected_first, expected_second):
    ranked = rank_configs_for_build(build, ubr)
    assert len(ranked) == len(ALL_CONFIGS)
    assert len({id(cfg) for cfg in ranked}) == len(ALL_CONFIGS)
    assert ranked[0] is expected_first
    assert ranked[1] is expected_second
    if build <= CONFIG_26100.build_max:
        assert ranked[0].matches(build, ubr)


def test_build_vtable_config_matches_and_version_distance():
    assert CONFIG_22000.matches(22621, 2214) is True
    assert CONFIG_22000.matches(22621, 2215) is False
    assert CONFIG_22621.matches(22621, 2214) is False
    assert CONFIG_22621.matches(22621, 2215) is True
    assert CONFIG_22621.version_distance(22621, 2214) == (0, 1)
    assert CONFIG_22000.version_distance(22621, 2215) == (0, 1)

    assert CONFIG_22631.matches(22631, 3084) is True
    assert CONFIG_22631.matches(22631, 3085) is False
    assert CONFIG_26100.matches(22631, 3084) is False
    assert CONFIG_26100.matches(22631, 3085) is True
    assert CONFIG_26100.version_distance(22631, 3084) == (0, 1)
    assert CONFIG_22631.version_distance(22631, 3085) == (0, 1)

    # Unknown UBR (ubr == 0) matches build tier without rejecting on UBR bounds
    assert CONFIG_22621.matches(22621, 0) is True
    assert CONFIG_22000.matches(22621, 0) is True
    assert CONFIG_26100.matches(22631, 0) is True
    assert CONFIG_22631.matches(22631, 0) is True


def test_rank_configs_unsupported_build():
    with pytest.raises(UnsupportedBuildError):
        rank_configs_for_build(10240)
