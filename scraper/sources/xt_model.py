"""
Pure mathematical primitives for the Markovian 12x8 Expected Threat (xT) model (v1.0-xt).
No database or I/O dependencies.
"""

import logging
from typing import Tuple
import numpy as np

logger = logging.getLogger(__name__)

MODEL_VERSION = "v1.0-xt"
GRID_COLS = 12
GRID_ROWS = 8
NUM_CELLS = GRID_COLS * GRID_ROWS
SHRINKAGE_M = 10.0
OPEN_PLAY_SHOT_SITUATIONS = ("assisted", "regular", "fast-break")


def is_corner_g1(x_start: float, y_start: float) -> bool:
    """Returns True if (x_start, y_start) falls in the G1 corner region."""
    x = float(x_start)
    y = float(y_start)
    return (x <= 1.0 or x >= 99.0) and (y <= 1.0 or y >= 99.0)


def align_shot_coords(coord_x: float, coord_y: float) -> Tuple[float, float]:
    """Rotates raw shot coordinates by 180 degrees to align with attacking X -> 100."""
    return 100.0 - float(coord_x), 100.0 - float(coord_y)


def coord_to_cell(x: float, y: float) -> Tuple[int, int]:
    """Maps (x, y) in [0, 100] to (col_idx in 0..11, row_idx in 0..7)."""
    col_idx = int(np.clip(np.floor(float(x) / 100.0 * GRID_COLS), 0, GRID_COLS - 1))
    row_idx = int(np.clip(np.floor(float(y) / 100.0 * GRID_ROWS), 0, GRID_ROWS - 1))
    return col_idx, row_idx


def cell_to_flat_idx(col_idx: int, row_idx: int) -> int:
    """Converts 2D cell (col_idx, row_idx) to flat index in 0..95."""
    return int(col_idx) * GRID_ROWS + int(row_idx)


def flat_idx_to_cell(flat_idx: int) -> Tuple[int, int]:
    """Converts flat index in 0..95 back to (col_idx, row_idx)."""
    return int(flat_idx) // GRID_ROWS, int(flat_idx) % GRID_ROWS


def compute_shot_values_eb(
    hist_shot_counts: np.ndarray,
    hist_shot_xg_sums: np.ndarray,
    m: float = SHRINKAGE_M,
) -> np.ndarray:
    """
    Computes Empirical Bayes shot value V_shot(z) on a (GRID_COLS, GRID_ROWS) grid:
        V_shot(z) = (n_z * xG_mean_z + m * mu_col(z)) / (n_z + m)
    where mu_col(z) is the mean calculated_xg across all historical open-play shots
    in column col_idx (0.0 if the column has 0 shots).
    """
    v_shot = np.zeros((GRID_COLS, GRID_ROWS), dtype=float)
    for c in range(GRID_COLS):
        col_shots = float(np.sum(hist_shot_counts[c, :]))
        col_xg_sum = float(np.sum(hist_shot_xg_sums[c, :]))
        mu_col = (col_xg_sum / col_shots) if col_shots > 0.0 else 0.0
        if col_shots == 0.0 and m > 0.0:
            v_shot[c, :] = 0.0
            continue
        for r in range(GRID_ROWS):
            n_z = float(hist_shot_counts[c, r])
            xg_sum_z = float(hist_shot_xg_sums[c, r])
            v_shot[c, r] = (xg_sum_z + m * mu_col) / (n_z + m)
    return v_shot


def solve_xt_linear(Q: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Solves (I - Q) xT = r directly via numpy.linalg.solve."""
    n = len(r)
    ident = np.eye(n, dtype=float)
    xt = np.linalg.solve(ident - Q, r)
    return np.maximum(0.0, xt)


def solve_xt_value_iteration(
    Q: np.ndarray,
    r: np.ndarray,
    tol: float = 1e-8,
    max_iter: int = 10000,
) -> np.ndarray:
    """Solves xT = r + Q xT iteratively until max abs diff < tol."""
    xt = np.zeros_like(r, dtype=float)
    for _ in range(max_iter):
        xt_next = r + Q @ xt
        if float(np.max(np.abs(xt_next - xt))) < tol:
            xt = xt_next
            break
        xt = xt_next
    return np.maximum(0.0, xt)


def solve_xt_system(
    Q: np.ndarray,
    r: np.ndarray,
    tol: float = 1e-8,
) -> np.ndarray:
    """Solves (I - Q) xT = r via linalg.solve with fallback to value iteration."""
    try:
        xt = solve_xt_linear(Q, r)
        if not np.all(np.isfinite(xt)):
            raise np.linalg.LinAlgError("Non-finite solution in linalg.solve")
        return xt
    except np.linalg.LinAlgError:
        logger.warning("Singular or ill-conditioned (I - Q); falling back to value iteration.")
        return solve_xt_value_iteration(Q, r, tol=tol)


def compute_p90(value: float, minutes_played: int) -> float:
    """
    Computes per-90 rate with a 90-minute denominator floor:
        value / max(minutes_played, 90) * 90.0
    Returns 0.0 if minutes_played <= 0.
    """
    if minutes_played is None or int(minutes_played) <= 0:
        return 0.0
    denom = max(int(minutes_played), 90)
    return (float(value) / float(denom)) * 90.0
