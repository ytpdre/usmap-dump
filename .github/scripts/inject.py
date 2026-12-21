import ctypes, ctypes.wintypes as wt, os, time

DLL = r"D:\dumper\Dumper-7.dll"
NAMES = ["MyProject.exe", "UnrealGame.exe"]
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)

TH32CS_SNAPPROCESS = 0x2
class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_char * 260)]

def enum_procs():
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    e = PROCESSENTRY32(); e.dwSize = ctypes.sizeof(PROCESSENTRY32)
    out = []
    ok = k32.Process32First(snap, ctypes.byref(e))
    while ok:
        out.append((e.th32ProcessID, e.th32ParentProcessID, e.szExeFile.decode(errors="ignore")))
        ok = k32.Process32Next(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return out

print("[inject] all processes containing target names:")
procs = enum_procs()
targets = [(pid, name) for pid, ppid, name in procs if name.lower() in [n.lower() for n in NAMES]]
for pid, ppid, name in procs:
    if name.lower() in [n.lower() for n in NAMES]:
        print(f"   pid={pid} ppid={ppid} name={name}")
print(f"[inject] targets={targets} dll={DLL} exists={os.path.exists(DLL)} size={os.path.getsize(DLL) if os.path.exists(DLL) else -1}")

PROCESS_ALL = 0x1F0FFF
MEM_COMMIT_RESERVE = 0x3000
PAGE_RW = 0x04
MEM_RELEASE = 0x8000

psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.POINTER(wt.HMODULE), wt.DWORD, ctypes.POINTER(wt.DWORD), wt.DWORD]
psapi.GetModuleFileNameExW.argtypes = [wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD]
psapi.GetModuleFileNameExW.restype = wt.DWORD

def modules_of(pid):
    h = k32.OpenProcess(0x1000 | 0x0010, False, pid)
    if not h:
        print(f"[inject] OpenProcess(query) failed pid={pid} err={ctypes.get_last_error()}")
        return []
    need = wt.DWORD(0)
    arr = (wt.HMODULE * 1024)()
    ok = psapi.EnumProcessModulesEx(h, arr, ctypes.sizeof(arr), ctypes.byref(need), 0x03)
    res = []
    if ok:
        cnt = need.value // ctypes.sizeof(wt.HMODULE)
        for i in range(min(cnt, 1024)):
            buf = ctypes.create_unicode_buffer(512)
            n = psapi.GetModuleFileNameExW(h, arr[i], buf, 512)
            if n:
                res.append(buf.value)
    else:
        print(f"[inject] EnumProcessModulesEx failed pid={pid} err={ctypes.get_last_error()}")
    k32.CloseHandle(h)
    return res

for pid, name in targets:
    print(f"[inject] === pid={pid} {name} ===")
    before = modules_of(pid)
    print(f"[inject] modules before={len(before)} has_dumper={any('Dumper-7' in m for m in before)}")
    h = k32.OpenProcess(PROCESS_ALL, False, pid)
    if not h:
        err = ctypes.get_last_error()
        print(f"[inject] OpenProcess(ALL) failed pid={pid} err={err} (5=denied)")
        continue
    data = (DLL + "\0").encode("utf-16-le")
    addr = k32.VirtualAllocEx(h, None, len(data), MEM_COMMIT_RESERVE, PAGE_RW)
    if not addr:
        print(f"[inject] VirtualAllocEx failed err={ctypes.get_last_error()}")
        k32.CloseHandle(h); continue
    written = ctypes.c_size_t(0)
    if not k32.WriteProcessMemory(h, addr, data, len(data), ctypes.byref(written)):
        print(f"[inject] WriteProcessMemory failed err={ctypes.get_last_error()}")
        k32.CloseHandle(h); continue
    k32.GetModuleHandleW.restype = wt.HMODULE
    k32.GetProcAddress.restype = ctypes.c_void_p
    k32.GetProcAddress.argtypes = [wt.HMODULE, ctypes.c_char_p]
    hmod_k32 = k32.GetModuleHandleW("kernel32.dll")
    load_lib = k32.GetProcAddress(hmod_k32, b"LoadLibraryW")
    print(f"[inject] LoadLibraryW addr=0x{load_lib:X}")
    tid = wt.DWORD(0)
    th = k32.CreateRemoteThread(h, None, 0, ctypes.c_void_p(load_lib), addr, 0, ctypes.byref(tid))
    if not th:
        print(f"[inject] CreateRemoteThread failed err={ctypes.get_last_error()}")
        k32.VirtualFreeEx(h, addr, 0, MEM_RELEASE); k32.CloseHandle(h); continue
    print(f"[inject] remote thread tid={tid.value} waiting...")
    k32.WaitForSingleObject(th, 20000)
    code = wt.DWORD(0)
    k32.GetExitCodeThread(th, ctypes.byref(code))
    print(f"[inject] LoadLibraryW returned 0x{code.value:X} => {'SUCCESS' if code.value else 'FAILED'}")
    if not code.value:
        print(f"[inject] hint: err 126=module not found/dep missing, 193=bad image, 1114=init failed")
    k32.CloseHandle(th)
    k32.VirtualFreeEx(h, addr, 0, MEM_RELEASE)
    k32.CloseHandle(h)
    time.sleep(3)
    after = modules_of(pid)
    new = [m for m in after if m not in before]
    print(f"[inject] modules after={len(after)} new={new}")
    print(f"[inject] Dumper-7 loaded: {any('Dumper-7' in m for m in after)}")

time.sleep(5)
print("[inject] scan output dirs")
for root in ["C:\\", "D:\\", os.environ.get("TEMP", ""), os.environ.get("APPDATA", ""), r"D:\game\demo\Windows\Engine\Binaries\Win64"]:
    if not root or not os.path.isdir(root):
        continue
    try:
        for entry in os.listdir(root):
            if entry.lower().startswith("dumper"):
                p = os.path.join(root, entry)
                print(f"   candidate {p}")
                try:
                    for f in os.listdir(p)[:25]:
                        print(f"      {f}")
                except Exception as e:
                    print(f"      listdir err {e}")
    except Exception as e:
        print(f"   scan {root} err {e}")
print("[inject] done")
