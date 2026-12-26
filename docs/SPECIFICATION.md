# WinVDA Technical Specification

## 1. Executive Summary

`winvda` is a lightweight, zero-dependency Python library for querying, switching, and manipulating Windows 10 and 11 Virtual Desktops.

It replaces legacy stateful wrappers by eliminating cached COM proxies, cross-apartment thread violations, and unhandled `~Wh~` sub-AUMID application pinning failures.

---

## 2. Target Quality Attributes

`winvda` wraps undocumented, out-of-process Windows Shell COM interfaces (`explorer.exe` / `twinui.pcshell.dll`) for long-running automation hosts such as voice-control engines (Caster, Talon) and window managers. Design decisions optimize for six primary attributes:

| Attribute | Engineering Invariant |
| :--- | :--- |
| **Fault Tolerance** | Zero-cached-state call-scoped COM sessions; automatic recovery across `explorer.exe` restarts; deterministic RAII release of `IUnknown`, `HSTRING`, and `CoTaskMem` allocations; typed error boundaries (`ShellUnavailableError`, `VdaComError`). |
| **Forward Compatibility** | Ordered IID negotiation against live `IServiceProvider::QueryService` responses rather than blind major-build assumptions, allowing cumulative Update Build Revision (UBR) interface rotations to bind safely without code changes when an existing schema matches. |
| **Modularity** | Strict layer separation between Win32/COM primitives (`_win32.py`, `_com.py`), build-aware COM adapters (`_vtables.py`, `_backends/`), domain services (`engine.py`, `pinning.py`), and the public API/CLI (`__init__.py`, `__main__.py`). Domain modules contain zero raw vtable slot indices or ABI flags. |
| **Extensibility** | New OS build schemas register declaratively in `_vtables.py`. New Shell COM capabilities (such as Snap Groups or `IVirtualDesktopNotification` sinks) plug in as isolated backend adapters reusing `ComSession` and `ComViewService` without modifying desktop or pinning code. |
| **Testability** | Backend protocols allow deterministic unit testing of every Windows build profile (Windows 10 through Windows 11 24H2+), IID negotiation fallbacks, and mid-call COM failure cleanup in CI without multi-OS VMs. |
| **Zero-Dependency Simplicity** | Pure Python standard library (`ctypes`, `winreg`), low call latency (< 0.05 ms per operation), frozen immutable value objects (`VirtualDesktop`, `WindowView`), and full static typing (`py.typed`). |

---

## 3. Layered Architecture

```text
+-------------------------------------------------------------------+
| Public Facade & CLI (winvda/__init__.py, winvda/__main__.py)      |
+-------------------------------------------------------------------+
| Domain Services (winvda/engine.py, winvda/pinning.py)             |
|   - Input normalization, value objects, single-session workflows  |
+-------------------------------------------------------------------+
| Build-Aware Backend Adapters (winvda/_backends/, winvda/_vtables) |
|   - Declarative build/UBR schemas & IID negotiation               |
|   - ComDesktopBackend, ComViewService, ComPinningBackend          |
+-------------------------------------------------------------------+
| COM & Win32 Primitives (winvda/_com.py, winvda/_win32.py)         |
|   - ComSession, ComPtr, HString, CoTaskMem cleanup, vtable calls  |
+-------------------------------------------------------------------+
```

### 3.1 Zero-Cached-State (Call-Scoped Transient Invocation)
Out-of-process COM interface pointers to `explorer.exe` (`IVirtualDesktopManagerInternal`, `IApplicationView`, `IVirtualDesktopPinnedApps`) are never persisted across function calls.
* Every public operation executes inside a single call-scoped `ComSession` joining the Multithreaded Apartment (`COINIT_MULTITHREADED`) or safely reusing an existing caller STA (`RPC_E_CHANGED_MODE`).
* Only the resolved stateless `BuildVtableConfig` metadata descriptor (pure Python data, zero COM pointers) may be cached across calls. If `explorer.exe` restarts or changes schema, the next call binds fresh pointers or renegotiates automatically.

### 3.2 Stateless Immutable Value Objects
Domain entities are modeled as frozen dataclasses:
```python
@dataclass(frozen=True)
class VirtualDesktop:
    id: UUID
    number: int
    name: str


@dataclass(frozen=True)
class WindowView:
    hwnd: int
    title: str
    app_id: Optional[str]
    base_app_id: Optional[str]
    desktop_id: Optional[UUID]
    is_pinned: bool
    is_app_pinned: bool
```
Value objects contain zero COM pointers. They cross thread boundaries safely and serialize directly to JSON.

### 3.3 Task View Parity Pinning
Modern hosted applications (Windows Terminal, VS Code, Electron apps) assign dynamic sub-AUMIDs (`<Package>!App~Wh~w<HEX_HWND>`) to secondary windows.
* `winvda` strips `~Wh~` tokens to derive the canonical package identity (`base_app_id`).
* Pinning an application registers `base_app_id` via `IVirtualDesktopPinnedApps::PinAppID` and enumerates active sibling views via `ComViewService` to invoke `PinView` on each matching sub-window, matching `twinui.pcshell.dll`.

---

## 4. Windows OS Build Support Matrix

All schemas query `IServiceProvider::QueryService` with service CLSID `{C5E0CDCA-7B6E-41B2-9FC4-D93975CC467B}` (`CLSID_VirtualDesktopManagerInternal`) and negotiate the exact Manager IID exposed by the active `explorer.exe` instance. `(build, ubr)` is used to rank the fast-path candidate first; `E_NOINTERFACE` falls through to remaining compatible schemas.

| Build / UBR Tier | Windows Release | Manager IID (`IVirtualDesktopManagerInternal*`) | Desktop IID (`IVirtualDesktop*`) | Key ABI Characteristics |
| :--- | :--- | :--- | :--- | :--- |
| **14393 - 19040** | Windows 10 1607 - 1909 (v1 fallback) | `{F31574D6-B682-4CDC-BD56-1827860ABEC6}` | `{FF72FFDD-BE7E-43FC-9C03-AD81681E88E4}` | No `GetName`, `SetName`, or `MoveDesktop` methods; `CanViewMoveDesktops` slot 5, `GetAdjacentDesktop` slot 8, `FindDesktop` slot 12. Note: `IApplicationView` / pinning IIDs require Windows 10 1809+ (Build `17763+`). |
| **19041 - 21999** | Windows 10 2004 - 22H2 / Server 2022 (v2) | `{0F3A72B0-4566-487E-9A33-4ED302F6D6CE}` | `{31EBDE3F-6EC3-4CBD-B9FB-0EF6D09B41F4}` | `IVirtualDesktopManagerInternal2` (`SetName` slot 14) and `IVirtualDesktop2` (`GetName` slot 5). `CanViewMoveDesktops` slot 5, `GetAdjacentDesktop` slot 8; no `MoveDesktop`. |
| **22000 - 22621 (< .2215)** | Windows 11 21H2 / Early 22H2 | `{B2F925B9-5A0F-4D2E-9F4D-2B1507593C10}` | `{536D3495-B208-4CC9-AE26-DE8111275BF8}` | Monitor `HWND` parameter on `GetCount`, `GetCurrentDesktop`, `GetDesktops`, `SwitchDesktop`, `CreateDesktop`, and `MoveDesktop` (slot 12); `GetAllCurrentDesktops` at slot 7 shifts `GetDesktops` to 8, `GetAdjacentDesktop` to 9, and `SetName` to 16; `GetName` slot 6. |
| **22621 (>= .2215)** | Windows 11 22H2 (KB5029351+) | `{A3175F2D-239C-4BD2-8AA0-EEBA8B0B138E}` | `{3F07F4BE-B107-441A-AF0F-39D82529072C}` | Monitor `HWND` parameter removed; `CanViewMoveDesktops` slot 5, `GetAdjacentDesktop` slot 8, `CreateDesktop` slot 10, `MoveDesktop` slot 11, `SetName` slot 15, `GetName` slot 5. |
| **22631 (< .3085)** | Windows 11 23H2 (Pre-KB5034765) | `{4970BA3D-FD4E-4647-BEA3-D89076EF4B9C}` | `{3F07F4BE-B107-441A-AF0F-39D82529072C}` | Same slot layout as `22621` (>= .2215) with rotated Manager IID. |
| **22631 (>= .3085) / 26100+** | Windows 11 23H2 (KB5034765+) & 24H2+ | `{53F5CA0B-158F-4124-900C-057158060B27}` | `{3F07F4BE-B107-441A-AF0F-39D82529072C}` | Added `SwitchDesktopAndMoveForegroundView` at slot 10, shifting `CreateDesktop` to 11, `MoveDesktop` to 12, `RemoveDesktop` to 13, `FindDesktop` to 14, `SetName` to 16. |

### 4.1 Window Enumeration & Batch Group Execution
* `get_windows()`, `get_desktop_windows(target, include_pinned=...)`, and `get_pinned_windows()` enumerate z-order views inside a single `ComSession`, resolving HWNDs via `IApplicationView::GetThumbnailWindow` (slot 9) and deduplicating valid Win32 handles.
* `pin_windows(hwnds)`, `unpin_windows(hwnds)`, and `move_windows_to_desktop(hwnds, target)` execute atomically inside a single `ComSession`: all target `IApplicationView` pointers are pre-resolved before mutating any view, with optional `root_owner=True` (`GA_ROOTOWNER`) normalization and `ignore_missing=True` filtering.
* `switch_and_move_window(hwnd, target)` uses native `SwitchDesktopAndMoveForegroundView` (slot 10 on Build `22631.3085+` / `26100+`) only when `hwnd` matches the active foreground window, and falls back to `MoveViewToDesktop` followed by `SwitchDesktop` in the same session otherwise.
* `switch_adjacent_desktop(direction, wrap=...)` invokes `GetAdjacentDesktop` (`3` = left, `4` = right) and maps boundary `TYPE_E_OUTOFBOUNDS` (`0x80028CA1`) to `DesktopNotFoundError` unless `wrap=True`.
* `move_desktop(target, index)` converts 1-based public indices to 0-based `MoveDesktop` indices and raises `UnsupportedBuildError` on Windows 10 schemas lacking `MoveDesktop`.

---

## 5. Error Taxonomy

* `VdaError`: Base exception for all library errors.
* `VdaComError`: Base COM invocation error carrying HRESULT and operation context.
* `ShellUnavailableError`: Subclass of `VdaComError` raised when `explorer.exe` is restarting or its COM ALPC port is unavailable.
* `DesktopNotFoundError`: Raised when an index, name, or UUID does not map to an existing desktop.
* `WindowNotFoundError`: Raised when an `HWND` is invalid, destroyed, or has no shell view.
* `UnsupportedBuildError`: Raised on non-Windows platforms, unsupported operations on legacy schemas, or when no registered COM schema matches the active shell.
