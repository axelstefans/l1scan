"""
Pure mathematical primitives for the Markovian 12x8 Expected Threat (xT) model (v1.1-xt).
No database or I/O dependencies.
"""

import logging
import math
from typing import Optional, Tuple
import numpy as np

logger = logging.getLogger(__name__)

MODEL_VERSION = "v1.1-xt"
GRID_COLS = 12
GRID_ROWS = 8
NUM_CELLS = GRID_COLS * GRID_ROWS
SHRINKAGE_M = 10.0
OPEN_PLAY_SHOT_SITUATIONS = ("assisted", "regular", "fast-break")

# FIFA pitch dimensions and empirically calibrated logistic geometric shot prior
# (fitted on Liga 1 2023-2026 open-play non-own-goal shots under xG v1.1-pipeline).
PITCH_LENGTH_M = 105.0
PITCH_WIDTH_M = 68.0
GOAL_WIDTH_M = 7.32
PRIOR_INTERCEPT = -1.6781
PRIOR_DIST_COEF = -0.0761
PRIOR_ANGLE_COEF = 1.5199


def is_corner_g1(x_start: float, y_start: float) -> bool:
    """
    Returns True if (x_start, y_start) falls in an excluded corner region:
      - Defensive corner (G1): x <= 1.0 and (y <= 1.0 or y >= 99.0)
      - Attacking corner (expanded v1.1): x >= 98.0 and (y <= 2.0 or y >= 98.0)
    """
    x = float(x_start)
    y = float(y_start)
    in_def_corner = x <= 1.0 and (y <= 1.0 or y >= 99.0)
    in_atk_corner = x >= 98.0 and (y <= 2.0 or y >= 98.0)
    return in_def_corner or in_atk_corner


def align_shot_coords(coord_x: float, coord_y: float) -> Tuple[float, float]:
    """Rotates raw shot coordinates by 180 degrees to align with attacking X -> 100."""
    return 100.0 - float(coord_x), 100.0 - float(coord_y)


def coord_to_cell(x: float, y: float) -> Optional[Tuple[int, int]]:
    """
    Maps (x, y) strictly inside [0, 100] to (col_idx in 0..11, row_idx in 0..7).
    Returns None if either coordinate is None, non-finite, or outside [0, 100].
    """
    if x is None or y is None:
        return None
    xf = float(x)
    yf = float(y)
    if not (math.isfinite(xf) and math.isfinite(yf)):
        return None
    if xf < 0.0 or xf > 100.0 or yf < 0.0 or yf > 100.0:
        return None
    col_idx = min(int(math.floor(xf / 100.0 * GRID_COLS)), GRID_COLS - 1)
    row_idx = min(int(math.floor(yf / 100.0 * GRID_ROWS)), GRID_ROWS - 1)
    return col_idx, row_idx


def cell_to_flat_idx(col_idx: int, row_idx: int) -> int:
    """Converts 2D cell (col_idx, row_idx) to flat index in 0..95."""
    return int(col_idx) * GRID_ROWS + int(row_idx)


def flat_idx_to_cell(flat_idx: int) -> Tuple[int, int]:
    """Converts flat index in 0..95 back to (col_idx, row_idx)."""
    return int(flat_idx) // GRID_ROWS, int(flat_idx) % GRID_ROWS


def compute_geometric_shot_prior(col_idx: int, row_idx: int) -> float:
    """
    Computes a symmetric geometric open-play xG prior for the center of cell
    (col_idx, row_idx) using FIFA pitch distance and visible goal angle.
    """
    x_center = ((float(col_idx) + 0.5) / float(GRID_COLS)) * 100.0
    y_center = ((float(row_idx) + 0.5) / float(GRID_ROWS)) * 100.0
    dx = (100.0 - x_center) * (PITCH_LENGTH_M / 100.0)
    dy = abs(y_center - 50.0) * (PITCH_WIDTH_M / 100.0)
    distance_m = math.hypot(dx, dy)
    goal_half = GOAL_WIDTH_M / 2.0
    angle_rad = math.atan2(GOAL_WIDTH_M * dx, dx * dx + dy * dy - goal_half * goal_half)
    if angle_rad < 0.0:
        angle_rad += math.pi
    logit = PRIOR_INTERCEPT + PRIOR_DIST_COEF * distance_m + PRIOR_ANGLE_COEF * angle_rad
    return 1.0 / (1.0 + math.exp(-logit))


def compute_geometric_shot_prior_grid() -> np.ndarray:
    """Returns the full (GRID_COLS, GRID_ROWS) geometric shot-value prior matrix."""
    prior = np.zeros((GRID_COLS, GRID_ROWS), dtype=float)
    for c in range(GRID_COLS):
        for r in range(GRID_ROWS):
            prior[c, r] = compute_geometric_shot_prior(c, r)
    return prior


def compute_shot_values_eb(
    hist_shot_counts: np.ndarray,
    hist_shot_xg_sums: np.ndarray,
    m: float = SHRINKAGE_M,
) -> np.ndarray:
    """
    Computes Empirical Bayes shot value V_shot(z) on a (GRID_COLS, GRID_ROWS) grid:
        V_shot(z) = (xg_sum_z + m * mu_geom(z)) / (n_z + m)
    where mu_geom(z) is the cell-center geometric prior based on FIFA distance
    and goal angle, preserving left-right symmetry and avoiding corner inflation.
    """
    prior_grid = compute_geometric_shot_prior_grid()
    v_shot = np.zeros((GRID_COLS, GRID_ROWS), dtype=float)
    m_val = float(m)
    for c in range(GRID_COLS):
        for r in range(GRID_ROWS):
            n_z = float(hist_shot_counts[c, r])
            xg_sum_z = float(hist_shot_xg_sums[c, r])
            denom = n_z + m_val
            if denom > 0.0:
                v_shot[c, r] = (xg_sum_z + m_val * float(prior_grid[c, r])) / denom
            else:
                v_shot[c, r] = 0.0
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
