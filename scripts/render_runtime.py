"""Bounded CPU parallelism for independent photographic output bands.

No global/system settings, no changed tile geometry, no static LUT parallelism.
Mutable image writes are confined to disjoint row slices; source evidence
and generator seeds are unchanged. Explicit historical/narrow paths are serial.
"""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import os
from pathlib import Path


def _setting(name, fallback, maximum):
    value = os.environ.get(name)
    if value is None:
        return fallback
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer from 1 to {maximum}") from exc
    if not 1 <= parsed <= maximum:
        raise ValueError(f"{name} must be an integer from 1 to {maximum}")
    return parsed


def configure_cli_threads():
    """Limit tiny 3-channel BLAS operations before importing NumPy.

    Applies only to this executable process, not a caller importing the
    skill, desktop settings, or shell. Use VAN_NUMERIC_THREADS to opt up.
    """
    chosen=_setting("VAN_NUMERIC_THREADS",1,8)
    for key in ("OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","BLIS_NUM_THREADS","NUMEXPR_NUM_THREADS"):
        os.environ[key]=str(chosen)
    os.environ.setdefault("OMP_NUM_THREADS",str(chosen))


def cpu_capacity():
    try:
        count=len(os.sched_getaffinity(0))
    except (AttributeError,OSError):
        count=os.cpu_count() or 1
    # Honor container quota when exposed. Unsupported platforms retain
    # affinity/CPU count, with conservative default workers below.
    try:
        quota,period=Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if quota!="max":
            count=min(count,max(1,int(quota)//int(period)))
    except (OSError,ValueError,ZeroDivisionError):
        try:
            quota=int(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text())
            period=int(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text())
            if quota>0:
                count=min(count,max(1,quota//period))
        except (OSError,ValueError,ZeroDivisionError):
            pass
    return max(1,count)


def available_memory():
    """Best-effort process headroom; never require host-specific APIs."""
    candidates=[]
    try:
        candidates.append(os.sysconf("SC_AVPHYS_PAGES")*os.sysconf("SC_PAGE_SIZE"))
    except (AttributeError,OSError,ValueError):
        pass
    try:
        lim=Path("/sys/fs/cgroup/memory.max").read_text().strip()
        if lim!="max":
            candidates.append(int(lim)-int(Path("/sys/fs/cgroup/memory.current").read_text()))
    except (OSError,ValueError):
        pass
    return min(candidates) if candidates else None


def worker_count(size, rows, *, eligible=True):
    # Respect the existing 2GiB conservative pixel budget with the same
    # full-frame and per-band allowance, now multiplied by concurrent bands.
    w,h=size
    explicit=_setting("VAN_RENDER_WORKERS",None,4)
    if not eligible or rows<192 or (explicit is None and w*h<2_000_000):
        return 1
    scratch=480*w*max(1,min(h,rows))
    # Keep 128MiB of headroom for additional shared/loader allocations.
    reserve=128<<20
    memory=max(1,((1<<31)-reserve-40*w*h)//scratch)
    remaining=available_memory()
    if remaining is not None:
        memory=min(memory,max(1,(remaining-reserve)//scratch))
    threads=max(1,_setting("VAN_NUMERIC_THREADS",1,8))
    capacity=max(1,cpu_capacity()//threads)
    # Do not multiply workload by unbounded workers. The default is
    # deliberately two; callers can request more within the hard budget.
    return max(1,min(explicit or 2,capacity,memory,(h+rows-1)//rows))


def run_strips(height, rows, workers, render):
    starts=range(0,height,rows)
    if workers<=1:
        for y in starts:
            render(y)
        return
    # Only Python threads, avoiding extra full-image serialization. Context
    # variables (e.g. resource/narrow policy) also follow each band.
    with ThreadPoolExecutor(max_workers=workers,thread_name_prefix="van-row") as pool:
        pending=[pool.submit(copy_context().run,render,y) for y in starts]
        for job in pending:
            job.result()
