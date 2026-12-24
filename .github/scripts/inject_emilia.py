import ctypes, os, sys, time
from ctypes import wintypes as wt

DLL = os.environ.get("DUMPER_DLL", r"D:\dumper\Dumper-7.dll")
WANT = os.environ.get("TARGET_EXE", "").strip()
LOG = []


def log(m):
    s = "[inject] " + str(m)
    print(s, flush=True)
    LOG.append(s)


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)

PROCESS_ALL = 0x1F0FFF
TH32CS_SNAPPROCESS = 2
MAX_PATH = 260


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_char * MAX_PATH)]


k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.OpenProcess.restype = wt.HANDLE
k32.CloseHandle.argtypes = [wt.HANDLE]
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.Process32First.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
k32.Process32Next.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
k32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
k32.VirtualAllocEx.restype = ctypes.c_void_p
k32.VirtualFreeEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD]
k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.restype = wt.BOOL
k32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
k32.GetModuleHandleW.restype = wt.HMODULE
k32.GetProcAddress.argtypes = [wt.HMODULE, wt.LPCSTR]
k32.GetProcAddress.restype = ctypes.c_void_p
k32.CreateRemoteThread.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                                   ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]
k32.CreateRemoteThread.restype = wt.HANDLE
k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
k32.WaitForSingleObject.restype = wt.DWORD
k32.GetExitCodeThread.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), wt.DWORD]
psapi.EnumProcessModulesEx.restype = wt.BOOL
psapi.GetModuleFileNameExW.argtypes = [wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD]
psapi.GetModuleFileNameExW.restype = wt.DWORD


def enable_debug():
    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wt.DWORD), ("HighPart", ctypes.c_long)]

    class LUIDA(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wt.DWORD)]

    class TP(ctypes.Structure):
        _fields_ = [("Count", wt.DWORD), ("Priv", LUIDA * 1)]

    tok = wt.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0028, ctypes.byref(tok)):
        log("OpenProcessToken failed")
        return
    tp = TP()
    tp.Count = 1
    if adv.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(tp.Priv[0].Luid)):
        tp.Priv[0].Attributes = 0x2
        ok = adv.AdjustTokenPrivileges(tok, False, ctypes.byref(tp), 0, None, None)
        log("SeDebugPrivilege ok=%s err=%d" % (bool(ok), ctypes.get_last_error()))
    k32.CloseHandle(tok)


def procs():
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    pe = PROCESSENTRY32()
    pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
    out = []
    if k32.Process32First(snap, ctypes.byref(pe)):
        while True:
            out.append((pe.th32ProcessID, pe.th32ParentProcessID, pe.szExeFile.decode("mbcs", "ignore")))
            if not k32.Process32Next(snap, ctypes.byref(pe)):
                break
    k32.CloseHandle(snap)
    return out


def is_alive(pid):
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    code = wt.DWORD(0)
    k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return code.value == 259


def modules(pid):
    arr = (wt.HMODULE * 2048)()
    need = wt.DWORD(0)
    h = k32.OpenProcess(0x0410, False, pid)
    if not h:
        return []
    names = []
    try:
        if psapi.EnumProcessModulesEx(h, ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(need), 0x03):
            for i in range(need.value // ctypes.sizeof(wt.HMODULE)):
                buf = ctypes.create_unicode_buffer(MAX_PATH)
                if psapi.GetModuleFileNameExW(h, arr[i], buf, MAX_PATH):
                    names.append(os.path.basename(buf.value))
    finally:
        k32.CloseHandle(h)
    return names


def inject(pid):
    path = os.path.abspath(DLL)
    buf = ctypes.create_unicode_buffer(path)
    size = ctypes.sizeof(buf)
    h = k32.OpenProcess(PROCESS_ALL, False, pid)
    if not h:
        log("OpenProcess failed err=%d" % ctypes.get_last_error())
        return False
    log("OpenProcess ok handle=%s" % h)
    addr = k32.VirtualAllocEx(h, None, size, 0x1000 | 0x2000, 0x04)
    if not addr:
        log("VirtualAllocEx failed err=%d" % ctypes.get_last_error())
        k32.CloseHandle(h)
        return False
    log("VirtualAllocEx addr=0x%X" % addr)
    written = ctypes.c_size_t(0)
    if not k32.WriteProcessMemory(h, addr, ctypes.cast(buf, ctypes.c_void_p), size, ctypes.byref(written)):
        log("WriteProcessMemory failed err=%d" % ctypes.get_last_error())
        k32.CloseHandle(h)
        return False
    log("WriteProcessMemory bytes=%d" % written.value)
    mod = k32.GetModuleHandleW("kernel32.dll")
    load = k32.GetProcAddress(mod, b"LoadLibraryW")
    log("LoadLibraryW addr=0x%X" % load)
    tid = wt.DWORD(0)
    th = k32.CreateRemoteThread(h, None, 0, ctypes.c_void_p(load), ctypes.c_void_p(addr), 0, ctypes.byref(tid))
    if not th:
        log("CreateRemoteThread failed err=%d" % ctypes.get_last_error())
        k32.CloseHandle(h)
        return False
    log("CreateRemoteThread ok tid=%d" % tid.value)
    k32.WaitForSingleObject(th, 40000)
    code = wt.DWORD(0)
    k32.GetExitCodeThread(th, ctypes.byref(code))
    v = code.value
    log("LoadLibraryW ret=0x%X (%d)" % (v, v))
    log("  meaning: nonzero=loaded, 0=LoadLibrary failed, 126=missing dep, 193=bad image, 1114=init fail")
    k32.VirtualFreeEx(h, addr, 0, 0x8000)
    k32.CloseHandle(th)
    k32.CloseHandle(h)
    return True


def scan_out():
    hits = []
    for d in (r"C:\Dumper-7", r"D:\dumper", r"D:\game"):
        if not os.path.isdir(d):
            continue
        for root, _, fs in os.walk(d):
            for f in fs:
                if f.lower().endswith((".usmap", ".hpp")):
                    fp = os.path.join(root, f)
                    hits.append((os.path.getsize(fp), fp))
    hits.sort(reverse=True)
    log("scan usmap/hpp found=%d" % len(hits))
    for sz, fp in hits[:15]:
        log("  %d %s" % (sz, fp))
    return hits


def main():
    log("dll exists=%s size=%s" % (os.path.exists(DLL), os.path.getsize(DLL) if os.path.exists(DLL) else -1))
    log("admin=%s want=%s" % (bool(ctypes.windll.shell32.IsUserAnAdmin()), WANT))
    enable_debug()
    cands = [(pid, ppid, n) for pid, ppid, n in procs()
             if any(k in n.lower() for k in ("unreal", "playroom", "emilia"))]
    for pid, ppid, n in cands:
        log("proc pid=%d ppid=%d name=%s alive=%s" % (pid, ppid, n, is_alive(pid)))

    target = None
    if WANT:
        target = next(((pid, n) for pid, ppid, n in cands if n.lower() == WANT.lower()), None)
        if target is None:
            target = next(((pid, n) for pid, ppid, n in cands if WANT.lower() in n.lower()), None)
    if target is None:
        big = [c for c in cands if "unreal" in c[2].lower()]
        if big:
            target = (big[0][0], big[0][2])
    if target is None:
        log("ABORT: target not found")
        scan_out()
        return 0
    pid, name = target
    log("TARGET=%s pid=%d" % (name, pid))

    before = modules(pid)
    log("modules_before=%d dumper=%s" % (len(before), [m for m in before if "umper" in m]))
    if not any("umper" in m for m in before):
        inject(pid)
    for i in range(6):
        time.sleep(5)
        after = modules(pid)
        d = [m for m in after if "umper" in m]
        log("check[%d] alive=%s modules=%d dumper=%s" % (i, is_alive(pid), len(after), d))
        if d:
            break
        scan_out()
    scan_out()
    return 0


if __name__ == "__main__":
    sys.exit(main())
