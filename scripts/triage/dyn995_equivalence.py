#!/usr/bin/env python3
"""Run the old and the new decoded-guided partition side by side (dyn-995).

Usage: ``dyn995_equivalence.py <parts: "sha256 path" lines> <seconds per part>``
with ``src`` and ``scripts/triage`` on ``PYTHONPATH``.  The old function comes
from ``git show 415cc39c:src/catpart/brep/surface_fit.py``.  Prints one line
per part: sha12, state, calls, partitioned, differences, seconds.
"""

from __future__ import annotations

import signal
import subprocess
import sys
import time

from catpart.brep import surface_fit as sf

src = subprocess.check_output(
    ["git", "show", "415cc39c:src/catpart/brep/surface_fit.py"], text=True
)
a = src.index('def _decoded_guided_partition(')
b = src.index('def _adaptive_resplit_unfitted(')
ns = dict(vars(sf))
exec("from __future__ import annotations\n" + src[a:b], ns)
old = ns['_decoded_guided_partition']
new = sf._decoded_guided_partition
calls = [0, 0, 0]  # calls, partitioned, differences
def both(vertices, group, decoded, tol, counter, budget, reserved_keys=None):
    ns.update({k: v for k, v in vars(sf).items() if k != '_decoded_guided_partition'})
    c2 = list(counter)
    b2 = None if budget is None else list(budget)
    n = new(vertices, group, decoded, tol, counter, budget, reserved_keys=reserved_keys)
    o = old(vertices, group, decoded, tol, c2, b2, reserved_keys=reserved_keys)
    calls[0] += 1
    calls[1] += o is not None
    if repr(o) != repr(n) or c2 != counter or b2 != budget:
        calls[2] += 1
    return n
sf._decoded_guided_partition = both
sys.path.insert(0, 'scripts/triage')
import exact_step_emitter as em  # noqa: E402 - needs the path above
def alarm(*_):
    raise TimeoutError

signal.signal(signal.SIGALRM, alarm)
for sha, path in (l.split() for l in open(sys.argv[1])):
    calls[:] = [0, 0, 0]
    signal.alarm(int(sys.argv[2]))
    t = time.time()
    state = 'done'
    try:
        em.emit_exact_step(path)
    except TimeoutError:
        state = 'stopped'
    except Exception as e:
        state = type(e).__name__
    signal.alarm(0)
    print(sha[:12], state, *calls, round(time.time() - t), flush=True)
