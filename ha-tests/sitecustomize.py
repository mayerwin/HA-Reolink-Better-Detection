"""Lets Home Assistant's clock run SPEED times faster, so that a story of ten minutes takes less than one. Loaded by Python itself before anything else."""
import datetime as _d, os, selectors, sys, time

K = float(os.environ.get("SPEED", "0"))
if K and "homeassistant" in " ".join(sys.orig_argv):
    _t, _m = time.time, time.monotonic
    t0, m0 = _t(), _m()
    time.time = lambda: t0 + (_t() - t0) * K
    time.monotonic = lambda: m0 + (_m() - m0) * K
    _select = selectors.EpollSelector.select
    selectors.EpollSelector.select = lambda self, timeout=None: _select(self, timeout if timeout is None or timeout <= 0 else timeout / K)
    sys.path.insert(0, "/usr/src/homeassistant")
    import homeassistant.util.dt as dt
    dt.utcnow = lambda: _d.datetime.fromtimestamp(time.time(), _d.UTC)
    dt.now = lambda time_zone=None: _d.datetime.fromtimestamp(time.time(), time_zone or dt.DEFAULT_TIME_ZONE)
