import ctypes, os, sys, time
from ctypes import wintypes as wt

DLL = os.environ.get("DUMPER_DLL", r"D:\dumper\Dumper-7.dll")
WANT = os.environ.get("TARGET_EXE", "").strip()


def log(m):
    print("[inject] " + str(m), flush=True)


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)

PROCESS_ALL = 0x1F0FFF
TH32CS_SNAPPROCESS = 0x2
MAX_PATH = 260


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_char * MAX_PATH)]


def enable_debug():
    h = adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(wt.HANDLE()))
    tok = wt.HANDLE()
    if adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(tok)):
        class LUID(ctypes.Structure):
            _fields_ = [("LowPart", wt.DWORD), ("HighPart", ctypes.c_long)]

        class LUIDA(ctypes.Structure):
            _fields_ = [("Luid", LUID), ("Attributes", wt.DWORD)]

        class TP(ctypes.Structure):
            _fields_ = [("Count", wt.DWORD), ("Priv", LUIDA * 1)]

        tp = TP()
        tp.Count = 1
        if adv.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(tp.Priv[0].Luid)):
            tp.Priv[0].Attributes = 0x00000002
            adv.AdjustTokenPrivileges(tok, False, ctypes.byref(tp), 0, None, None)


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


def mem(pid):
    class PMC(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]
    h = k32.OpenProcess(0x0400 | 0x0010, False, pid)
    if not h:
        return 0
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    ok = psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
    k32.CloseHandle(h)
    return pmc.WorkingSetSize if ok else 0


def modules(pid):
    arr = (wt.HMODULE * 2048)()
    needed = wt.DWORD()
    h = k32.OpenProcess(0x0400 | 0x0010, False, pid)
    if not h:
        return []
    ok = psapi.EnumProcessModulesEx(h, ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(needed), 0x03)
    names = []
    if ok:
        for i in range(needed.value // ctypes.sizeof(wt.HMODULE)):
            buf = ctypes.create_unicode_buffer(MAX_PATH)
            if psapi.GetModuleFileNameExW(h, arr[i], buf, MAX_PATH):
                names.append(os.path.basename(buf.value))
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
    addr = k32.VirtualAllocEx(h, None, size, 0x1000 | 0x2000, 0x04)
    if not addr:
        log("VirtualAllocEx failed err=%d" % ctypes.get_last_error())
        k32.CloseHandle(h)
        return False
    written = ctypes.c_size_t(0)
    if not k32.WriteProcessMemory(h, addr, ctypes.byref(buf), size, ctypes.byref(written)):
        log("WriteProcessMemory failed err=%d" % ctypes.get_last_error())
        k32.CloseHandle(h)
        return False
    mod = k32.GetModuleHandleW("kernel32.dll")
    load = k32.GetProcAddress(mod, b"LoadLibraryW")
    tid = wt.DWORD(0)
    th = k32.CreateRemoteThread(h, None, 0, ctypes.c_void_p(load), addr, 0, ctypes.byref(tid))
    if not th:
        log("CreateRemoteThread failed err=%d" % ctypes.get_last_error())
        k32.CloseHandle(h)
        return False
    k32.WaitForSingleObject(th, 40000)
    code = wt.DWORD(0)
    k32.GetExitCodeThread(th, ctypes.byref(code))
    log("LoadLibraryW ret=0x%X sig=%d size=%d" % (code.value, written.value, size))
    log("  0=SUCCESS-ish 126=missing-dep 193=bad-image 1114=init-failed 5=access-denied")
    k32.VirtualFreeEx(h, addr, 0, 0x8000)
    k32.CloseHandle(th)
    k32.CloseHandle(h)
    return True


def main():
    log("dll=%s exists=%s size=%s" % (DLL, os.path.exists(DLL), os.path.getsize(DLL) if os.path.exists(DLL) else -1))
    enable_debug()
    all_p = procs()
    cands = [(pid, ppid, n) for pid, ppid, n in all_p
             if any(k in n.lower() for k in ("unreal", "playroom", "emilia"))]
    for pid, ppid, n in cands:
        log("proc pid=%d ppid=%d name=%s mem=%dMB" % (pid, ppid, n, mem(pid) // 1048576))

    target = None
    if WANT:
        target = next(((pid, n) for pid, ppid, n in cands if n.lower() == WANT.lower()), None)
        if target is None:
            target = next(((pid, n) for pid, ppid, n in cands if WANT.lower() in n.lower()), None)
    if target is None:
        ranked = sorted(((mem(pid), pid, n) for pid, ppid, n in cands), reverse=True)
        if ranked:
            target = (ranked[0][1], ranked[0][2])
    if target is None:
        log("ABORT: target not found")
        return 0
    pid, name = target
    log("target=%s pid=%d mem=%dMB" % (name, pid, mem(pid) // 1048576))

    before = modules(pid)
    log("modules_before=%d has_dumper=%s" % (len(before), any("Dumper" in m for m in before)))
    if not any("Dumper" in m for m in before):
        inject(pid)
    time.sleep(6)
    after = modules(pid)
    log("modules_after=%d has_dumper=%s" % (len(after), any("Dumper" in m for m in after)))
    for d in (r"C:\Dumper-7", r"D:\dumper"):
        if os.path.isdir(d):
            files = []
            for root, _, fs in os.walk(d):
                for f in fs:
                    files.append(os.path.join(root, f))
            log("dir %s files=%d" % (d, len(files)))
            for f in files[:20]:
                log("  " + f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
