import ctypes, ctypes.wintypes as wt, sys, os, time, subprocess

DLL = r"D:\dumper\Dumper-7.dll"
NAMES = ["MyProject.exe", "UnrealGame.exe"]
k32 = ctypes.WinDLL("kernel32", use_last_error=True)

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
targets = []
for pid, ppid, name in procs:
    if name.lower() in [n.lower() for n in NAMES]:
        print(f"   pid={pid} ppid={ppid} name={name}")
        targets.append((pid, name))
print(f"[inject] targets={targets} dll={DLL} exists={os.path.exists(DLL)} size={os.path.getsize(DLL) if os.path.exists(DLL) else -1}")

PROCESS_ALL = 0x1F0FFF
MEM_COMMIT_RESERVE = 0x3000
PAGE_RW = 0x04
MEM_RELEASE = 0x8000

def modules_of(pid):
    h = k32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED + VM_READ
    if not h:
        return []
    need = wt.DWORD(0)
    psapi = ctypes.WinDLL("psapi")
    psapi.EnumProcessModulesEx(h, None, 0, ctypes.byref(need), 0x03)
    cnt = need.value // ctypes.sizeof(wt.HMODULE)
    arr = (wt.HMODULE * max(cnt, 1))()
    psapi.EnumProcessModulesEx(h, arr, ctypes.sizeof(arr), ctypes.byref(need), 0x03)
    res = []
    for i in range(need.value // ctypes.sizeof(wt.HMODULE)):
        buf = ctypes.create_unicode_buffer(512)
        k32.GetModuleFileNameExW(h, arr[i], buf, 512)
        res.append(buf.value)
    k32.CloseHandle(h)
    return res

for pid, name in targets:
    h = k32.OpenProcess(PROCESS_ALL, False, pid)
    if not h:
        print(f"[inject] OpenProcess failed pid={pid} err={ctypes.get_last_error()}")
        continue
    k32.GetModuleFileNameExW.restype = wt.DWORD
    hmods_before = modules_of(pid)
    dll_path_bytes = (DLL + "\0").encode("utf-16-le")
    size = len(dll_path_bytes)
    addr = k32.VirtualAllocEx(h, None, size, MEM_COMMIT_RESERVE, PAGE_RW)
    if not addr:
        print(f"[inject] VirtualAllocEx failed pid={pid} err={ctypes.get_last_error()}")
        k32.CloseHandle(h); continue
    written = ctypes.c_size_t(0)
    if not k32.WriteProcessMemory(h, addr, dll_path_bytes, size, ctypes.byref(written)):
        print(f"[inject] WriteProcessMemory failed pid={pid} err={ctypes.get_last_error()}")
        k32.CloseHandle(h); continue
    k32.GetModuleHandleW.restype = wt.HMODULE
    k32.GetProcAddress.restype = ctypes.c_void_p
    load_lib = k32.GetProcAddress(k32.GetModuleHandleW("kernel32.dll"), b"LoadLibraryW")
    tid = wt.DWORD(0)
    th = k32.CreateRemoteThread(h, None, 0, ctypes.c_void_p(load_lib), addr, 0, ctypes.byref(tid))
    if not th:
        print(f"[inject] CreateRemoteThread failed pid={pid} err={ctypes.get_last_error()}")
        k32.VirtualFreeEx(h, addr, 0, MEM_RELEASE); k32.CloseHandle(h); continue
    print(f"[inject] remote thread created pid={pid} tid={tid.value}")
    k32.WaitForSingleObject(th, 20000)
    code = wt.DWORD(0)
    k32.GetExitCodeThread(th, ctypes.byref(code))
    print(f"[inject] LoadLibraryW returned 0x{code.value:X} pid={pid} => {'OK' if code.value else 'FAILED err='+str(ctypes.get_last_error())}")
    k32.CloseHandle(th)
    k32.VirtualFreeEx(h, addr, 0, MEM_RELEASE)
    time.sleep(2)
    after = modules_of(pid)
    new = [m for m in after if m not in hmods_before]
    print(f"[inject] new modules in pid={pid}: {new}")
    print(f"[inject] Dumper-7 present in module list: {any('Dumper-7' in m for m in after)}")
    k32.CloseHandle(h)

time.sleep(5)
print("[inject] scanning for Dumper-7 output dirs")
for root in ["C:\\", "D:\\", os.environ.get("TEMP", ""), os.environ.get("APPDATA", "")]:
    if not root: continue
    try:
        for entry in os.listdir(root):
            lown = entry.lower()
            if lown.startswith("dumper"):
                p = os.path.join(root, entry)
                print(f"   candidate {p}")
                try:
                    for f in os.listdir(p)[:20]:
                        print(f"      {f}")
                except Exception as e:
                    print(f"      listdir err {e}")
    except Exception as e:
        print(f"   scan {root} err {e}")
print("[inject] done")
