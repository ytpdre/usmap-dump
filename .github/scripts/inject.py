"""Inject a DLL into a running Windows process (ctypes only, no external tools).

Usage: python inject.py <dll_path> [name1,name2,...] [--wait SECONDS] [--all]
Process enumeration uses Toolhelp32Snapshot so it never depends on
powershell output encoding.
"""
import ctypes
import sys
import time
from ctypes import wintypes

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_ALL_ACCESS = 0x1F0FFF
MEM_COMMIT_RESERVE = 0x3000
PAGE_RW = 0x04
MAX_PATH = 260


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * MAX_PATH),
    ]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.VirtualAllocEx.restype = ctypes.c_void_p
k32.VirtualAllocEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
k32.WriteProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.GetModuleHandleW.restype = wintypes.HMODULE
k32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
k32.GetProcAddress.restype = ctypes.c_void_p
k32.GetProcAddress.argtypes = [wintypes.HMODULE, ctypes.c_char_p]
k32.CreateRemoteThread.restype = wintypes.HANDLE
k32.CreateRemoteThread.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.CloseHandle.argtypes = [wintypes.HANDLE]


def list_processes():
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap in (0, -1, 0xFFFFFFFFFFFFFFFF):
        return []
    out = []
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    ok = k32.Process32FirstW(snap, ctypes.byref(entry))
    while ok:
        out.append((entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile))
        ok = k32.Process32NextW(snap, ctypes.byref(entry))
    k32.CloseHandle(snap)
    return out


def inject(pid, dll_path):
    h = k32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
    if not h:
        print("[inject] open failed pid=%d err=%d" % (pid, ctypes.get_last_error()))
        return False
    buf = (ctypes.c_wchar * (len(dll_path) + 1))(*dll_path)
    size = ctypes.sizeof(buf)
    addr = k32.VirtualAllocEx(h, None, size, MEM_COMMIT_RESERVE, PAGE_RW)
    if not addr:
        print("[inject] alloc failed pid=%d" % pid)
        k32.CloseHandle(h)
        return False
    written = ctypes.c_size_t(0)
    if not k32.WriteProcessMemory(h, addr, buf, size, ctypes.byref(written)):
        print("[inject] write failed pid=%d err=%d" % (pid, ctypes.get_last_error()))
        k32.CloseHandle(h)
        return False
    load = k32.GetProcAddress(k32.GetModuleHandleW("kernel32.dll"), b"LoadLibraryW")
    tid = wintypes.DWORD(0)
    th = k32.CreateRemoteThread(h, None, 0, ctypes.c_void_p(load), addr, 0, ctypes.byref(tid))
    if not th:
        print("[inject] thread failed pid=%d err=%d" % (pid, ctypes.get_last_error()))
        k32.CloseHandle(h)
        return False
    k32.WaitForSingleObject(th, 30000)
    k32.CloseHandle(th)
    k32.CloseHandle(h)
    print("[inject] LoadLibraryW called pid=%d" % pid)
    return True


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    dll = args[0] if args else r"D:\dumper\Dumper-7.dll"
    names = args[1].split(",") if len(args) > 1 else ["UnrealGame", "MyProject"]
    wait = 0
    for f in flags:
        if f.startswith("--wait="):
            wait = int(f.split("=", 1)[1])

    want = {n.strip().lower() for n in names if n.strip()}
    want_exe = {n + ".exe" for n in want}

    deadline = time.time() + wait
    while True:
        procs = list_processes()
        matched = [(pid, name) for pid, ppid, name in procs if name.lower() in want_exe]
        if matched or time.time() >= deadline:
            break
        time.sleep(3)

    print("[inject] all processes containing target names:")
    for pid, ppid, name in procs:
        low = name.lower()
        if any(w in low for w in want) or low in ("unrealgame.exe", "myproject.exe", "crashreportclient.exe"):
            print("   pid=%d ppid=%d name=%s" % (pid, ppid, name))
    print("[inject] targets=%s dll=%s" % (matched, dll))
    if not matched:
        print("[inject] no process")
        return 1
    rc = 0
    for pid, name in matched:
        if not inject(pid, dll):
            rc = 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
