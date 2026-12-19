"""Solver registry for Route Architecture Lab.

To add a new experimental solver (v1, v2, ...):
1. Create a new file under `lab/solvers/<solver_name>.py` implementing `RouteSolver`
   with `is_baseline = False` and zero hardcoded station/line IDs.
2. Register its factory in `SOLVER_FACTORIES` below.
"""

from __future__ import annotations

from typing import Callable

from lab.solvers.base import RouteSolver
from lab.solvers.baseline_v0 import BaselineV0Solver

SOLVER_FACTORIES: dict[str, Callable[[], RouteSolver]] = {
    "baseline_v0": BaselineV0Solver,
}


def get_solver_factory(name: str) -> Callable[[], RouteSolver]:
    if name not in SOLVER_FACTORIES:
        available = ", ".join(sorted(SOLVER_FACTORIES.keys()))
        raise KeyError(f"Unknown solver {name!r}. Available: {available}")
    return SOLVER_FACTORIES[name]
