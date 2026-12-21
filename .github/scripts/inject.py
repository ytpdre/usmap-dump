import ctypes, ctypes.wintypes as wt, os, sys, time

DLL = r"D:\dumper\Dumper-7.dll"
ONLY = "UnrealGame.exe"
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)

def log(m):
    print(m, flush=True)

# ---------- SeDebugPrivilege ----------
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
    advapi32.OpenProcessToken.restype = wt.BOOL
    advapi32.LookupPrivilegeValueW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, ctypes.POINTER(LUID)]
    advapi32.LookupPrivilegeValueW.restype = wt.BOOL
    advapi32.AdjustTokenPrivileges.argtypes = [wt.HANDLE, wt.BOOL, ctypes.POINTER(TOKEN_PRIVILEGES), wt.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    advapi32.AdjustTokenPrivileges.restype = wt.BOOL
    htok = wt.HANDLE()
    if not advapi32.OpenProcessToken(k32.GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, ctypes.byref(htok)):
        log(f"[priv] OpenProcessToken failed err={ctypes.get_last_error()}"); return False
    luid = LUID()
    if not advapi32.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(luid)):
        log(f"[priv] LookupPrivilegeValue failed err={ctypes.get_last_error()}"); return False
    tp = TOKEN_PRIVILEGES()
    tp.PrivilegeCount = 1
    tp.Privileges[0].Luid = luid
    tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
    if not advapi32.AdjustTokenPrivileges(htok, False, ctypes.byref(tp), 0, None, None):
        log(f"[priv] AdjustTokenPrivileges failed err={ctypes.get_last_error()}"); return False
    k32.CloseHandle(htok)
    ok = ctypes.get_last_error() == 0
    log(f"[priv] SeDebugPrivilege enabled={ok}")
    return ok

log(f"[inject] is_admin={bool(ctypes.windll.shell32.IsUserAnAdmin())}")

# ---------- process enum ----------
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
    if name.lower() in ("unrealgame.exe", "myproject.exe"):
        log(f"   pid={pid} ppid={ppid} name={name}")
targets = [(pid, name) for pid, ppid, name in procs if name.lower() == ONLY.lower()]
log(f"[inject] target={targets} dll exists={os.path.exists(DLL)} size={os.path.getsize(DLL) if os.path.exists(DLL) else -1}")
if not targets:
    log("[inject] ABORT: UnrealGame.exe not found"); sys.exit(0)

# ---------- module query ----------
psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.POINTER(wt.HMODULE), wt.DWORD, ctypes.POINTER(wt.DWORD), wt.DWORD]
psapi.GetModuleFileNameExW.argtypes = [wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD]
psapi.GetModuleFileNameExW.restype = wt.DWORD
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.OpenProcess.restype = wt.HANDLE

def modules_of(pid):
    h = k32.OpenProcess(0x1000 | 0x0010, False, pid)
    if not h:
        log(f"[inject] OpenProcess(query) failed pid={pid} err={ctypes.get_last_error()}"); return []
    need = wt.DWORD(0); arr = (wt.HMODULE * 1024)()
    res = []
    if psapi.EnumProcessModulesEx(h, arr, ctypes.sizeof(arr), ctypes.byref(need), 0x03):
        cnt = min(need.value // ctypes.sizeof(wt.HMODULE), 1024)
        for i in range(cnt):
            buf = ctypes.create_unicode_buffer(600)
            if psapi.GetModuleFileNameExW(h, arr[i], buf, 600):
                res.append(buf.value)
    else:
        log(f"[inject] EnumProcessModulesEx failed pid={pid} err={ctypes.get_last_error()}")
    k32.CloseHandle(h)
    return res

# ---------- 64-bit safe injection ----------
k32.VirtualAllocEx.argtypes = [wt.HANDLE, wt.LPVOID, ctypes.c_size_t, wt.DWORD, wt.DWORD]
k32.VirtualAllocEx.restype = wt.LPVOID
k32.WriteProcessMemory.argtypes = [wt.HANDLE, wt.LPVOID, wt.LPCVOID, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.restype = wt.BOOL
k32.GetModuleHandleW.argtypes = [wt.LPCWSTR]; k32.GetModuleHandleW.restype = wt.HMODULE
k32.GetProcAddress.argtypes = [wt.HMODULE, ctypes.c_char_p]; k32.GetProcAddress.restype = wt.LPVOID
k32.CreateRemoteThread.argtypes = [wt.HANDLE, wt.LPVOID, ctypes.c_size_t, wt.LPVOID, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD)]
k32.CreateRemoteThread.restype = wt.HANDLE
k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]; k32.WaitForSingleObject.restype = wt.DWORD
k32.GetExitCodeThread.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
k32.VirtualFreeEx.argtypes = [wt.HANDLE, wt.LPVOID, ctypes.c_size_t, wt.DWORD]

enable_debug_priv()

PROCESS_ALL = 0x1F0FFF
MEM_COMMIT_RESERVE = 0x3000
PAGE_RW = 0x04
MEM_RELEASE = 0x8000

for pid, name in targets:
    log(f"[inject] === pid={pid} {name} ===")
    before = modules_of(pid)
    log(f"[inject] modules before={len(before)} has_dumper={any('Dumper-7' in m for m in before)}")
    h = k32.OpenProcess(PROCESS_ALL, False, pid)
    if not h:
        log(f"[inject] OpenProcess(ALL) failed err={ctypes.get_last_error()} (5=denied)"); continue
    data = (DLL + "\0").encode("utf-16-le")
    addr = k32.VirtualAllocEx(h, None, len(data), MEM_COMMIT_RESERVE, PAGE_RW)
    log(f"[inject] VirtualAllocEx -> 0x{(addr or 0):X} len={len(data)}")
    if not addr:
        log(f"[inject] VirtualAllocEx failed err={ctypes.get_last_error()}"); k32.CloseHandle(h); continue
    written = ctypes.c_size_t(0)
    ok = k32.WriteProcessMemory(h, addr, data, len(data), ctypes.byref(written))
    log(f"[inject] WriteProcessMemory ok={ok} written={written.value} err={ctypes.get_last_error()}")
    if not ok:
        k32.VirtualFreeEx(h, addr, 0, MEM_RELEASE); k32.CloseHandle(h); continue
    hmod = k32.GetModuleHandleW("kernel32.dll")
    load_lib = k32.GetProcAddress(hmod, b"LoadLibraryW")
    log(f"[inject] LoadLibraryW addr=0x{(load_lib or 0):X}")
    tid = wt.DWORD(0)
    th = k32.CreateRemoteThread(h, None, 0, load_lib, addr, 0, ctypes.byref(tid))
    log(f"[inject] CreateRemoteThread handle=0x{(th or 0):X} tid={tid.value} err={ctypes.get_last_error()}")
    if not th:
        k32.VirtualFreeEx(h, addr, 0, MEM_RELEASE); k32.CloseHandle(h); continue
    k32.WaitForSingleObject(th, 30000)
    code = wt.DWORD(0)
    k32.GetExitCodeThread(th, ctypes.byref(code))
    r = code.value & 0xFFFFFFFF
    log(f"[inject] LoadLibraryW returned 0x{r:08X} => {'SUCCESS' if r else 'FAILED (126=missing dep, 193=bad image, 1114=init failed)'}")
    k32.CloseHandle(th)
    k32.VirtualFreeEx(h, addr, 0, MEM_RELEASE)
    k32.CloseHandle(h)
    time.sleep(4)
    after = modules_of(pid)
    new = [m for m in after if m not in before]
    log(f"[inject] modules after={len(after)} new={new}")
    log(f"[inject] Dumper-7 loaded: {any('Dumper-7' in m for m in after)}")

time.sleep(3)
log("[inject] scan output dirs")
for root in ["C:\\", "D:\\", os.environ.get("TEMP", ""), os.environ.get("APPDATA", "")]:
    if not root or not os.path.isdir(root): continue
    try:
        for entry in os.listdir(root):
            if entry.lower().startswith("dumper"):
                p = os.path.join(root, entry)
                log(f"   candidate {p}")
                try:
                    for f in os.listdir(p)[:30]: log(f"      {f}")
                except Exception as e: log(f"      listdir err {e}")
    except Exception as e: log(f"   scan {root} err {e}")
log("[inject] done")
