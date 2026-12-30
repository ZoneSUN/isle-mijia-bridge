"""One bridge per interactive Windows session. A second launch shows its UI."""
import ctypes
from ctypes import wintypes as w
import subprocess
import sys
import time

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateEventW.argtypes = [w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR]
kernel.CreateEventW.restype = w.HANDLE
kernel.SetEvent.argtypes = [w.HANDLE]
kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
kernel.WaitForSingleObject.restype = w.DWORD
kernel.CloseHandle.argtypes = [w.HANDLE]
EVENT = r"Local\IsleMijia.Show.v1"


def open_event():
    ctypes.set_last_error(0)
    handle = kernel.CreateEventW(None, False, False, EVENT)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    return handle, error == 183


def supervise(hidden):
    handle, running = open_event()
    try:
        if running:
            if not hidden:
                kernel.SetEvent(handle)
            return
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(sys.argv[0])
        command.append("--worker")
        delay = 2
        while True:
            start = time.monotonic()
            try:
                code = subprocess.call(command + (["--minimized"] if hidden else []))
            except OSError:
                code = 1
            if code == 0:  # explicit stop or a configuration error requiring user action
                return
            if time.monotonic() - start > 120:
                delay = 2
            time.sleep(delay)
            hidden = True
            delay = min(delay * 2, 60)
    finally:
        kernel.CloseHandle(handle)
