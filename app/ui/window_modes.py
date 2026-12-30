"""Native width-resize intent and work-area placement for the Tk workspace."""
import ctypes
from ctypes import wintypes
import sys
import tkinter as tk


def hwnd(root):
    user = ctypes.windll.user32
    user.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
    user.GetAncestor.restype = wintypes.HWND
    return user.GetAncestor(root.winfo_id(), 2)


def work_area(root, rectangle=None):
    if sys.platform != "win32":
        return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                    ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

    user = ctypes.windll.user32
    if rectangle is None:
        user.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
        user.MonitorFromWindow.restype = wintypes.HMONITOR
        monitor = user.MonitorFromWindow(hwnd(root), 2)
    else:
        user.MonitorFromRect.argtypes = (ctypes.POINTER(wintypes.RECT), wintypes.DWORD)
        user.MonitorFromRect.restype = wintypes.HMONITOR
        monitor = user.MonitorFromRect(ctypes.byref(wintypes.RECT(*rectangle)), 2)
    user.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(MonitorInfo))
    info = MonitorInfo(ctypes.sizeof(MonitorInfo))
    if user.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return rect_tuple(info.work)
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def rect_tuple(rect):
    return rect.left, rect.top, rect.right, rect.bottom


def system_animation_enabled():
    if sys.platform != "win32":
        return False
    enabled = wintypes.BOOL()
    return bool(ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
                and enabled.value)


def window_rect(root):
    user = ctypes.windll.user32
    user.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    rect = wintypes.RECT()
    user.GetWindowRect(hwnd(root), ctypes.byref(rect))
    return rect_tuple(rect)


def place_client(root, width, height, area, *, anchor=None, fixed_right=False, scale=1):
    left, top, right, bottom = area
    chrome_w, chrome_h = round(16 * scale), round(40 * scale)
    if sys.platform == "win32" and root.winfo_width() > 1 and root.state() == "normal":
        x1, y1, x2, y2 = window_rect(root)
        chrome_w = max(0, x2 - x1 - root.winfo_width())
        chrome_h = max(0, y2 - y1 - root.winfo_height())
    width = max(1, min(width, right - left - chrome_w))
    height = max(1, min(height, bottom - top - chrome_h))
    outer_w, outer_h = width + chrome_w, height + chrome_h
    if anchor:
        x = anchor[2] - outer_w if fixed_right else anchor[0]
        y = anchor[1]
    else:
        x = left + (right - left - outer_w) // 2
        y = top + (bottom - top - outer_h) // 2
    x = max(left, min(x, right - outer_w))
    y = max(top, min(y, bottom - outer_h))
    root.geometry(f"{width}x{height}")
    if sys.platform == "win32":
        # A negative virtual-screen coordinate is absolute here. Tk geometry
        # interprets a negative coordinate as an offset from the far edge.
        user = ctypes.windll.user32
        user.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT)
        user.SetWindowPos(hwnd(root), None, x, y, outer_w, outer_h, 0x14)
    else:
        root.geometry(f"{width}x{height}+{x}+{y}")
    return width, height


class NativeResize:
    """Distinguish WM_SIZING from moves, Snap, DPI and programmatic geometry."""

    def __init__(self, root, preview, finish):
        self.root, self.preview, self.finish = root, preview, finish
        self.handle = None
        self.start = self.proposed = None
        self.start_client = None
        self.client_delta = 0
        self.edge = 0

    def install(self):
        if sys.platform != "win32":
            return
        callback = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                      wintypes.WPARAM, wintypes.LPARAM, ctypes.c_size_t,
                                      ctypes.c_size_t)
        self.api = ctypes.windll.comctl32
        self.api.SetWindowSubclass.argtypes = (wintypes.HWND, callback, ctypes.c_size_t, ctypes.c_size_t)
        self.api.RemoveWindowSubclass.argtypes = (wintypes.HWND, callback, ctypes.c_size_t)
        self.api.DefSubclassProc.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self.api.DefSubclassProc.restype = ctypes.c_ssize_t
        self.callback = callback(self._dispatch)
        handle = hwnd(self.root)
        if self.api.SetWindowSubclass(handle, self.callback, 1, 0):
            self.handle = handle

    def close(self):
        if self.handle:
            self.api.RemoveWindowSubclass(self.handle, self.callback, 1)
            self.handle = None

    def _dispatch(self, handle, message, wparam, lparam, _id, _data):
        result = self.api.DefSubclassProc(handle, message, wparam, lparam)
        try:
            if message == 0x0231:  # WM_ENTERSIZEMOVE
                self.start = window_rect(self.root)
                self.start_client = self.root.winfo_width(), self.root.winfo_height()
                self.client_delta = self.start[2] - self.start[0] - self.start_client[0]
                self.proposed = None
            elif message == 0x0214 and self.start and wparam in (1, 2, 4, 5, 7, 8):  # WM_SIZING
                rect = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT)).contents
                self.proposed = rect_tuple(rect)
                self.edge = wparam
                self.preview(rect.right - rect.left - self.client_delta, self.edge in (1, 4, 7))
            elif message == 0x0232:  # WM_EXITSIZEMOVE
                proposed, self.proposed = self.proposed, None
                start, self.start = self.start, None
                if start:
                    actual = window_rect(self.root)
                if proposed and start:
                    self.preview(None, False)
                    if actual[:3:2] != start[:3:2]:
                        self.root.after_idle(self.finish, actual, self.client_delta, self.edge in (1, 4, 7))
                        return result
                if start and actual[3] - actual[1] != start[3] - start[1]:
                    self.root.after_idle(self.finish, None, 0, False)
            elif message == 0x0082:  # WM_NCDESTROY
                self.close()
        except tk.TclError:
            pass
        return result
