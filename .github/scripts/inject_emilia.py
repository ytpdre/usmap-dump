import ctypes, ctypes.wintypes as wt, os, sys, time

DLL = os.environ.get("DUMPER_DLL", r"D:\dumper\Dumper-7.dll")
ONLY = os.environ.get("TARGET_EXE", "UnrealGame-Win64-Shipping.exe")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)

def log(m):
    print(str(m), flush=True)

def enable_debug_priv():
    TOKEN_ADJUST_PRIVILEGES, TOKEN_QUERY = 0x0020, 0x0008
    SE_PRIVILEGE_ENABLED = 0x00000002
    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]
    class LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wt.DWORD)]
    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wt.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]
    advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
    advapi32.LookupPrivilegeValueW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, ctypes.POINTER(LUID)]
    advapi32.AdjustTokenPrivileges.argtypes = [wt.HANDLE, wt.BOOL, ctypes.POINTER(TOKEN_PRIVILEGES), wt.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    htok = wt.HANDLE()
    if not advapi32.OpenProcessToken(k32.GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, ctypes.byref(htok)):
        log(f"[priv] OpenProcessToken failed err={ctypes.get_last_error()}"); return
    luid = LUID()
    if not advapi32.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(luid)):
        log(f"[priv] LookupPrivilegeValue failed err={ctypes.get_last_error()}"); return
    tp = TOKEN_PRIVILEGES(); tp.PrivilegeCount = 1
    tp.Privileges[0].Luid = luid; tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
    if not advapi32.AdjustTokenPrivileges(htok, False, ctypes.byref(tp), 0, None, None):
        log(f"[priv] AdjustTokenPrivileges failed err={ctypes.get_last_error()}"); return
    k32.CloseHandle(htok)
    log(f"[priv] SeDebugPrivilege enabled err={ctypes.get_last_error()}")

log(f"[inject] is_admin={bool(ctypes.windll.shell32.IsUserAnAdmin())} target={ONLY} dll={DLL} exists={os.path.exists(DLL)} size={os.path.getsize(DLL) if os.path.exists(DLL) else -1}")

TH32CS_SNAPPROCESS = 0x2
class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_char * 260)]
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.Process32First.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
k32.Process32Next.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32)]

def enum_procs():
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    e = PROCESSENTRY32(); e.dwSize = ctypes.sizeof(PROCESSENTRY32)
    out = []
    if k32.Process32First(snap, ctypes.byref(e)):
        while True:
            out.append((e.th32ProcessID, e.th32ParentProcessID, e.szExeFile.decode(errors="ignore")))
            if not k32.Process32Next(snap, ctypes.byref(e)): break
    k32.CloseHandle(snap)
    return out

procs = enum_procs()
for pid, ppid, name in procs:
    low = name.lower()
    if "unreal" in low or "emilia" in low or "playroom" in low:
        log(f"   pid={pid} ppid={ppid} name={name}")
targets = [(pid, name) for pid, ppid, name in procs if name.lower() == ONLY.lower()]
log(f"[inject] targets={targets}")
if not targets:
    log("[inject] ABORT: target not found"); sys.exit(0)

psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.POINTER(wt.HMODULE), wt.DWORD, ctypes.POINTER(wt.DWORD), wt.DWORD]
psapi.GetModuleFileNameExW.argtypes = [wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD]
psapi.GetModuleFileNameExW.restype = wt.DWORD
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.OpenProcess.restype = wt.HANDLE

def modules_of(pid):
    h = k32.OpenProcess(0x1000 | 0x0010, False, pid)
    if not h:
        log(f"[inject] OpenProcess(query) failed pid={pid} err={ctypes.get_last_error()}"); return []
    need = wt.DWORD(0); arr = (wt.HMODULE * 2048)()
    res = []
    if psapi.EnumProcessModulesEx(h, arr, ctypes.sizeof(arr), ctypes.byref(need), 0x03):
        cnt = min(need.value // ctypes.sizeof(wt.HMODULE), 2048)
        for i in range(cnt):
            buf = ctypes.create_unicode_buffer(600)
            if psapi.GetModuleFileNameExW(h, arr[i], buf, 600):
                res.append(buf.value)
    else:
        log(f"[inject] EnumProcessModulesEx failed pid={pid} err={ctypes.get_last_error()}")
    k32.CloseHandle(h)
    return res

k32.VirtualAllocEx.argtypes = [wt.HANDLE, wt.LPVOID, ctypes.c_size_t, wt.DWORD, wt.DWORD]
k32.VirtualAllocEx.restype = wt.LPVOID
k32.WriteProcessMemory.argtypes = [wt.HANDLE, wt.LPVOID, wt.LPCVOID, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.GetModuleHandleW.argtypes = [wt.LPCWSTR]; k32.GetModuleHandleW.restype = wt.HMODULE
k32.GetProcAddress.argtypes = [wt.HMODULE, ctypes.c_char_p]; k32.GetProcAddress.restype = wt.LPVOID
k32.CreateRemoteThread.argtypes = [wt.HANDLE, wt.LPVOID, ctypes.c_size_t, wt.LPVOID, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD)]
k32.CreateRemoteThread.restype = wt.HANDLE
k32.GetExitCodeThread.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
k32.VirtualFreeEx.argtypes = [wt.HANDLE, wt.LPVOID, ctypes.c_size_t, wt.DWORD]

enable_debug_priv()

PROCESS_ALL = 0x1F0FFF
for pid, name in targets:
    log(f"[inject] === pid={pid} {name} ===")
    before = modules_of(pid)
    log(f"[inject] modules before={len(before)} has_dumper={any('Dumper-7' in m for m in before)}")
    if any('Dumper-7' in m for m in before):
        log("[inject] already loaded, skip"); continue
    h = k32.OpenProcess(PROCESS_ALL, False, pid)
    if not h:
        log(f"[inject] OpenProcess failed err={ctypes.get_last_error()} (5=denied)"); continue
    data = (DLL + "\0").encode("utf-16-le")
    addr = k32.VirtualAllocEx(h, None, len(data), 0x3000, 0x04)
    log(f"[inject] VirtualAllocEx=0x{(addr or 0):X} len={len(data)}")
    if not addr:
        log(f"[inject] VirtualAllocEx failed err={ctypes.get_last_error()}"); k32.CloseHandle(h); continue
    written = ctypes.c_size_t(0)
    ok = k32.WriteProcessMemory(h, addr, data, len(data), ctypes.byref(written))
    log(f"[inject] WriteProcessMemory ok={ok} written={written.value} err={ctypes.get_last_error()}")
    if not ok:
        k32.VirtualFreeEx(h, addr, 0, 0x8000); k32.CloseHandle(h); continue
    load_lib = k32.GetProcAddress(k32.GetModuleHandleW("kernel32.dll"), b"LoadLibraryW")
    log(f"[inject] LoadLibraryW=0x{(load_lib or 0):X}")
    tid = wt.DWORD(0)
    th = k32.CreateRemoteThread(h, None, 0, load_lib, addr, 0, ctypes.byref(tid))
    log(f"[inject] CreateRemoteThread=0x{(th or 0):X} tid={tid.value} err={ctypes.get_last_error()}")
    if not th:
        k32.VirtualFreeEx(h, addr, 0, 0x8000); k32.CloseHandle(h); continue
    k32.WaitForSingleObject(th, 60000)
    code = wt.DWORD(0); k32.GetExitCodeThread(th, ctypes.byref(code))
    r = code.value & 0xFFFFFFFF
    log(f"[inject] LoadLibraryW returned 0x{r:08X} => {'SUCCESS' if r else 'FAILED (126=missing dep, 193=bad image, 1114=init failed)'}")
    try: k32.CloseHandle(th)
    except Exception: pass
    try: k32.VirtualFreeEx(h, addr, 0, 0x8000)
    except Exception: pass
    try: k32.CloseHandle(h)
    except Exception: pass
    time.sleep(5)
    after = modules_of(pid)
    new = [m for m in after if m not in before]
    log(f"[inject] modules after={len(after)} new={new}")
    log(f"[inject] Dumper-7 loaded: {any('Dumper-7' in m for m in after)}")

log("[inject] done")
