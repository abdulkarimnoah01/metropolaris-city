"""Stress benchmark: a square street-grid city with the HDA defaults (parcels, facades, zoning, street life,
utilities, road details), timed cold, after a look edit and after a massing edit, with peak memory.

    hython tools/bench_city.py 5000          # metres per side
    hython tools/bench_city.py 10000 prof    # with cProfile tables
"""
import sys, time, cProfile, pstats, io, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/src")
import metropolaris as m
from pxr import Usd, UsdGeom
size = float(sys.argv[1]); prof = len(sys.argv) > 2
P = dict(zone_mode="auto", lot_method="parcels", lay_facades=1, lay_utilities=1, lay_roaddetail=1, atmo_sky=1, tile_size=500,
         lot_frontage=26, lot_depth=28, max_height=200)
t = time.time(); pf = m.street_plan("grid", size, size, 120, 80, seed=1); tp = time.time() - t
def run(look):
    s = Usd.Stage.CreateInMemory()
    t = time.time(); r = m.build(s, pf, dict(P, look=look)); return s, r, time.time() - t
if prof:
    pr = cProfile.Profile(); pr.enable()
s, r, cold = run("day")
if prof:
    pr.disable(); b = io.StringIO(); pstats.Stats(pr, stream=b).sort_stats("cumtime").print_stats(30); print(b.getvalue()[:6000])
    pr = cProfile.Profile(); pr.enable()
s2, r2, warm = run("night")
P["seed_massing"] = 7
s3, r3, mass = run("night")
if prof:
    pr.disable(); b = io.StringIO(); pstats.Stats(pr, stream=b).sort_stats("tottime").print_stats(18); print(b.getvalue()[:4000])
n_inst = sum(len(UsdGeom.PointInstancer(p).GetProtoIndicesAttr().Get() or []) for p in s.Traverse() if p.IsA(UsdGeom.PointInstancer))
n_prims = sum(1 for _ in s.Traverse())
print("SIZE %.0f m: plan %.2fs, buildings %d, tiles %d, prims %d, instances %d, cold %.2fs, look edit %.2fs, massing edit %.2fs" % (
    size, tp, r["buildings"], len(r["tiles"]), n_prims, n_inst, cold, warm, mass))
try:
    import ctypes, ctypes.wintypes
    class PMC(ctypes.Structure):
        _fields_ = [("cb", ctypes.wintypes.DWORD), ("PageFaultCount", ctypes.wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    c = PMC(); c.cb = ctypes.sizeof(c)
    ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.wintypes.DWORD]
    ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    print("peak memory %.0f MB" % (c.PeakWorkingSetSize / 1e6))
except Exception as e:
    print("mem n/a", e)
