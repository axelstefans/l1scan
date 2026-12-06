"""
Reproducible xG training & out-of-time validation pipeline for L1Scan (Liga 1 Peru, 2023-2026).

Resolves audit findings ML-01, ML-02 and ML-13:
  - Strictly read-only DB access (`file:<db>?mode=ro`).
  - Filters `m.status = 'played'`, excludes penalties (`LOWER(COALESCE(ps.situation, '')) != 'penalty'`),
    excludes own goals (`(ps.is_home = 1 AND pms.team_id = m.away_team_id) OR ...`),
    and validates spatial ranges `[0, 100]`.
  - Preserves `'fast-break'` as its own `situation_grouped` category (via `group_shot_situation`).
  - Removes `StandardScaler` for tree-based `XGBClassifier`.
  - Strict zero-leakage temporal split:
      * train: 2023-2025 (`season_id != 88529`)
      * val:   Apertura 2026 (`season_id == 88529`, `tournament == 'Apertura'`)
      * test:  Clausura 2026 (`season_id == 88529`, `tournament == 'Clausura'`) — untouched until final evaluation
  - Evaluates regularization grid (`max_depth`, `min_child_weight`, `reg_lambda`, `learning_rate`, `n_estimators`)
    strictly on `val`, plus 5-fold OOF post-hoc calibration (`none` vs `sigmoid` vs `isotonic`) strictly on `val`.
  - Persists only native `scikit-learn` / `xgboost` classes into `xg_model_pipeline.pkl`.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from itertools import product
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from xgboost import XGBClassifier

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from scraper.sources.shotmap import MODEL_VERSION, PENALTY_XG, group_shot_situation

ACTIVE_SEASON_ID = 88529
NUMERIC_FEATURES = ["distance_m", "angle_rad"]
CATEGORICAL_FEATURES = ["body_part", "situation_grouped"]
FEATURE_COLUMNS = NUMERIC_FEATURES + CATEGORICAL_FEATURES
RANDOM_STATE = 42

SEASON_YEARS = {
    48078: 2023,
    57741: 2024,
    70962: 2025,
    88529: 2026,
}

SEASON_LABELS = {sid: str(yr) for sid, yr in SEASON_YEARS.items()}


def open_readonly_connection(db_path: str) -> sqlite3.Connection:
    abs_path = os.path.abspath(db_path)
    conn = sqlite3.connect(f"file:{abs_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def load_training_shots(db_path: str) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """
    Loads eligible non-penalty, non-own-goal shots from played matches in read-only mode.
    Returns `(df, audit_counts)`.
    """
    conn = open_readonly_connection(db_path)
    try:
        audit_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_raw_shots,
                SUM(CASE WHEN m.status != 'played' THEN 1 ELSE 0 END) AS non_played_shots,
                SUM(CASE WHEN m.status = 'played' AND LOWER(COALESCE(ps.situation, '')) = 'penalty' THEN 1 ELSE 0 END) AS played_penalties,
                SUM(CASE
                    WHEN m.status = 'played'
                     AND COALESCE(
                         (ps.is_home = 1 AND pms.team_id = m.away_team_id)
                         OR (ps.is_home = 0 AND pms.team_id = m.home_team_id),
                         0
                     ) = 1
                    THEN 1 ELSE 0
                END) AS played_own_goals
            FROM player_shots ps
            JOIN matches m ON ps.match_id = m.match_id
            LEFT JOIN player_match_stats pms
                   ON ps.match_id = pms.match_id
                  AND ps.player_id = pms.player_id
            """
        ).fetchone()

        query = """
            SELECT
                ps.shot_id,
                ps.match_id,
                ps.player_id,
                m.season_id,
                m.match_date,
                COALESCE(
                    tmm.tournament,
                    CASE WHEN strftime('%m', m.match_date) >= '06' THEN 'Clausura' ELSE 'Apertura' END
                ) AS tournament,
                ps.is_home,
                CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END AS shooting_team_id,
                ps.shot_type,
                ps.situation,
                ps.body_part,
                ps.coord_x,
                ps.coord_y,
                ps.distance_m,
                ps.angle_rad,
                p.name AS player_name,
                t.name AS team_name
            FROM player_shots ps
            JOIN matches m ON ps.match_id = m.match_id
            LEFT JOIN player_match_stats pms
                   ON ps.match_id = pms.match_id
                  AND ps.player_id = pms.player_id
            LEFT JOIN (
                SELECT DISTINCT match_id, tournament FROM team_match_metrics
            ) tmm ON tmm.match_id = ps.match_id
            LEFT JOIN players p ON ps.player_id = p.player_id
            LEFT JOIN teams t ON (CASE WHEN ps.is_home = 1 THEN m.home_team_id ELSE m.away_team_id END) = t.team_id
            WHERE m.status = 'played'
              AND LOWER(COALESCE(ps.situation, '')) != 'penalty'
              AND COALESCE(
                  (ps.is_home = 1 AND pms.team_id = m.away_team_id)
                  OR (ps.is_home = 0 AND pms.team_id = m.home_team_id),
                  0
              ) = 0
              AND ps.coord_x IS NOT NULL
              AND ps.coord_y IS NOT NULL
              AND ps.distance_m IS NOT NULL
              AND ps.angle_rad IS NOT NULL
            ORDER BY m.match_date ASC, ps.shot_id ASC
        """
        rows = conn.execute(query).fetchall()
    finally:
        conn.close()

    df = pd.DataFrame([dict(r) for r in rows])
    if df.empty:
        raise ValueError("No eligible training shots found in database.")

    # Strict spatial range validation [0, 100]
    in_bounds = (
        (df["coord_x"] >= 0.0)
        & (df["coord_x"] <= 100.0)
        & (df["coord_y"] >= 0.0)
        & (df["coord_y"] <= 100.0)
    )
    out_of_range = int((~in_bounds).sum())
    if out_of_range > 0:
        df = df.loc[in_bounds].copy()

    df["is_goal"] = (df["shot_type"].fillna("").astype(str).str.lower() == "goal").astype(int)
    df["situation_grouped"] = df["situation"].apply(group_shot_situation)
    df["season_label"] = df["season_id"].map(lambda sid: SEASON_LABELS.get(int(sid), str(sid)))
    df["period_label"] = np.where(
        df["season_id"] == ACTIVE_SEASON_ID,
        df["season_label"] + " " + df["tournament"].astype(str),
        df["season_label"],
    )

    audit_counts = {
        "total_raw_shots": int(audit_row["total_raw_shots"] or 0),
        "non_played_shots": int(audit_row["non_played_shots"] or 0),
        "played_penalties": int(audit_row["played_penalties"] or 0),
        "played_own_goals": int(audit_row["played_own_goals"] or 0),
        "out_of_range_coords": out_of_range,
        "eligible_shots": int(len(df)),
    }
    return df, audit_counts


def split_temporal(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Strict zero-leakage temporal split:
      - train: 2023-2025 (season_id != 88529)
      - val:   Apertura 2026 (season_id == 88529 & tournament == 'Apertura')
      - test:  Clausura 2026 (season_id == 88529 & tournament == 'Clausura')
    """
    train_df = df.loc[df["season_id"] != ACTIVE_SEASON_ID].copy()
    val_df = df.loc[(df["season_id"] == ACTIVE_SEASON_ID) & (df["tournament"] == "Apertura")].copy()
    test_df = df.loc[(df["season_id"] == ACTIVE_SEASON_ID) & (df["tournament"] == "Clausura")].copy()

    if train_df.empty or val_df.empty or test_df.empty:
        raise ValueError(
            f"Temporal split produced empty partition: train={len(train_df)}, val={len(val_df)}, test={len(test_df)}"
        )

    assert set(train_df["shot_id"]).isdisjoint(val_df["shot_id"])
    assert set(train_df["shot_id"]).isdisjoint(test_df["shot_id"])
    assert set(val_df["shot_id"]).isdisjoint(test_df["shot_id"])
    return train_df, val_df, test_df


def build_xgb_pipeline(
    *,
    max_depth: int = 4,
    min_child_weight: float = 10.0,
    reg_lambda: float = 15.0,
    learning_rate: float = 0.03,
    n_estimators: int = 150,
    subsample: float = 1.0,
    colsample_bytree: float = 1.0,
) -> Pipeline:
    """
    Tree-based xG pipeline using ONLY native scikit-learn / xgboost classes.
    No StandardScaler (unnecessary for decision trees).
    """
    preprocessor = ColumnTransformer(
        transformers=[
            ("num", "passthrough", NUMERIC_FEATURES),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_FEATURES),
        ]
    )
    classifier = XGBClassifier(
        objective="binary:logistic",
        eval_metric="logloss",
        max_depth=max_depth,
        min_child_weight=min_child_weight,
        reg_lambda=reg_lambda,
        learning_rate=learning_rate,
        n_estimators=n_estimators,
        subsample=subsample,
        colsample_bytree=colsample_bytree,
        random_state=RANDOM_STATE,
        n_jobs=1,
    )
    return Pipeline(
        steps=[
            ("preprocessor", preprocessor),
            ("classifier", classifier),
        ]
    )


def compute_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> float:
    """Expected Calibration Error (equal-width probability bins on [0, 1])."""
    y_true = np.asarray(y_true, dtype=float)
    y_prob = np.asarray(y_prob, dtype=float)
    n = len(y_true)
    if n == 0:
        return float("nan")
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for idx in range(n_bins):
        lo, hi = bins[idx], bins[idx + 1]
        if idx == n_bins - 1:
            mask = (y_prob >= lo) & (y_prob <= hi)
        else:
            mask = (y_prob >= lo) & (y_prob < hi)
        count = int(mask.sum())
        if count > 0:
            ece += (count / n) * abs(float(y_true[mask].mean()) - float(y_prob[mask].mean()))
    return float(ece)


def compute_metrics(y_true: np.ndarray, y_prob: np.ndarray) -> Dict[str, float]:
    y_true = np.asarray(y_true, dtype=int)
    y_prob_clip = np.clip(np.asarray(y_prob, dtype=float), 1e-6, 1.0 - 1e-6)
    goals = int(y_true.sum())
    xg_sum = float(y_prob_clip.sum())
    auc = float(roc_auc_score(y_true, y_prob_clip)) if len(np.unique(y_true)) > 1 else float("nan")
    return {
        "n": int(len(y_true)),
        "goals": goals,
        "xg_sum": xg_sum,
        "g_per_xg": (goals / xg_sum) if xg_sum > 0 else float("nan"),
        "roc_auc": auc,
        "brier": float(brier_score_loss(y_true, y_prob_clip)),
        "log_loss": float(log_loss(y_true, y_prob_clip, labels=[0, 1])),
        "ece": compute_ece(y_true, y_prob_clip, n_bins=10),
    }


def evaluate_by_column(df: pd.DataFrame, col: str, prob_col: str) -> pd.DataFrame:
    rows = []
    for key, grp in df.groupby(col, sort=True):
        m = compute_metrics(grp["is_goal"].to_numpy(), grp[prob_col].to_numpy())
        rows.append({col: key, **m})
    return pd.DataFrame(rows)


def evaluate_by_decile(df: pd.DataFrame, prob_col: str) -> pd.DataFrame:
    work = df[["is_goal", prob_col]].copy()
    work["decile"] = pd.qcut(work[prob_col], q=10, labels=[f"D{i:02d}" for i in range(1, 11)], duplicates="drop")
    rows = []
    for dec, grp in work.groupby("decile", observed=False):
        n = int(len(grp))
        goals = int(grp["is_goal"].sum())
        xg_sum = float(grp[prob_col].sum())
        rows.append(
            {
                "decile": str(dec),
                "n": n,
                "min_xg": float(grp[prob_col].min()),
                "max_xg": float(grp[prob_col].max()),
                "mean_xg": float(grp[prob_col].mean()),
                "obs_rate": float(grp["is_goal"].mean()),
                "goals": goals,
                "xg_sum": xg_sum,
                "g_per_xg": (goals / xg_sum) if xg_sum > 0 else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def _compute_recency_weights(season_ids: pd.Series, ref_year: int, decay: float) -> np.ndarray:
    years = season_ids.map(lambda sid: SEASON_YEARS.get(int(sid), ref_year)).to_numpy(dtype=float)
    age = np.maximum(0.0, float(ref_year) - years)
    return np.power(float(decay), age)


def select_best_model_and_calibration(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
) -> Tuple[Any, Dict[str, Any], List[Dict[str, Any]], Dict[str, Dict[str, float]], Dict[str, float]]:
    """
    1. Grid search regularization + temporal recency decay (DB-07 coverage drift)
       strictly on train (2023-2025) -> evaluated on val (Apertura 2026).
    2. Evaluate post-hoc calibration (none vs sigmoid vs isotonic) using 5-fold OOF on val.
    3. Final model fitted strictly on data <= Apertura 2026 (train + val refit with selected
       decay/regularization when calibration='none', or FrozenEstimator(train_model) calibrated
       on val when post-hoc calibration wins). Clausura 2026 (`test`) is NEVER touched.
    """
    X_train = train_df[FEATURE_COLUMNS]
    y_train = train_df["is_goal"].to_numpy()
    X_val = val_df[FEATURE_COLUMNS]
    y_val = val_df["is_goal"].to_numpy()

    grid = list(
        product(
            [1.0, 0.75, 0.5],    # temporal recency decay per year (DB-07 coverage drift)
            [2, 3, 4],           # max_depth
            [10.0, 20.0, 35.0],  # min_child_weight
            [1.0, 5.0, 15.0],    # reg_lambda
            [0.03, 0.05],        # learning_rate
            [150, 250],          # n_estimators
        )
    )

    search_results: List[Dict[str, Any]] = []
    best_pipe: Optional[Pipeline] = None
    best_params: Dict[str, Any] = {}
    best_key: Optional[Tuple[float, float]] = None
    best_val_metrics: Dict[str, float] = {}

    for decay, max_depth, min_child_weight, reg_lambda, lr, n_est in grid:
        w_train = _compute_recency_weights(train_df["season_id"], ref_year=2025, decay=decay)
        pipe = build_xgb_pipeline(
            max_depth=max_depth,
            min_child_weight=min_child_weight,
            reg_lambda=reg_lambda,
            learning_rate=lr,
            n_estimators=n_est,
            subsample=1.0,
            colsample_bytree=1.0,
        )
        pipe.fit(X_train, y_train, classifier__sample_weight=w_train)
        val_probs = pipe.predict_proba(X_val)[:, 1]
        metrics = compute_metrics(y_val, val_probs)
        rec = {
            "decay": decay,
            "max_depth": max_depth,
            "min_child_weight": min_child_weight,
            "reg_lambda": reg_lambda,
            "learning_rate": lr,
            "n_estimators": n_est,
            **metrics,
        }
        search_results.append(rec)
        key = (metrics["log_loss"], metrics["brier"])
        if best_key is None or key < best_key:
            best_key = key
            best_pipe = pipe
            best_val_metrics = metrics
            best_params = {
                "decay": decay,
                "max_depth": max_depth,
                "min_child_weight": min_child_weight,
                "reg_lambda": reg_lambda,
                "learning_rate": lr,
                "n_estimators": n_est,
                "subsample": 1.0,
                "colsample_bytree": 1.0,
            }

    assert best_pipe is not None

    # 5-fold Stratified OOF calibration comparison strictly within val (Apertura 2026)
    raw_val_probs = best_pipe.predict_proba(X_val)[:, 1]
    cal_eval: Dict[str, Dict[str, float]] = {
        "none": compute_metrics(y_val, raw_val_probs),
    }

    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=RANDOM_STATE)
    for method in ("sigmoid", "isotonic"):
        oof_probs = np.zeros(len(val_df), dtype=float)
        for tr_idx, va_idx in skf.split(X_val, y_val):
            cal = CalibratedClassifierCV(FrozenEstimator(best_pipe), method=method)
            cal.fit(X_val.iloc[tr_idx], y_val[tr_idx])
            oof_probs[va_idx] = cal.predict_proba(X_val.iloc[va_idx])[:, 1]
        cal_eval[method] = compute_metrics(y_val, oof_probs)

    # Adopt post-hoc calibration only if it genuinely improves OOF Log-Loss on val
    # without degrading Brier score.
    chosen_cal = "none"
    best_ll = cal_eval["none"]["log_loss"]
    base_brier = cal_eval["none"]["brier"]
    for method in ("sigmoid", "isotonic"):
        m = cal_eval[method]
        if m["log_loss"] < best_ll - 1e-4 and m["brier"] <= base_brier + 1e-4:
            best_ll = m["log_loss"]
            chosen_cal = method

    if chosen_cal == "none":
        # Refit selected regularized pipeline strictly on <= Apertura 2026 (train + val)
        # keeping Clausura 2026 (test) 100% out-of-time.
        train_val_df = pd.concat([train_df, val_df], ignore_index=True)
        w_tv = _compute_recency_weights(train_val_df["season_id"], ref_year=2026, decay=best_params["decay"])
        final_model: Any = build_xgb_pipeline(
            max_depth=best_params["max_depth"],
            min_child_weight=best_params["min_child_weight"],
            reg_lambda=best_params["reg_lambda"],
            learning_rate=best_params["learning_rate"],
            n_estimators=best_params["n_estimators"],
            subsample=best_params["subsample"],
            colsample_bytree=best_params["colsample_bytree"],
        )
        final_model.fit(
            train_val_df[FEATURE_COLUMNS],
            train_val_df["is_goal"].to_numpy(),
            classifier__sample_weight=w_tv,
        )
        best_params["final_fit_scope"] = "train+val (<= Apertura 2026)"
    else:
        final_model = CalibratedClassifierCV(FrozenEstimator(best_pipe), method=chosen_cal)
        final_model.fit(X_val, y_val)
        best_params["final_fit_scope"] = f"train (2023-2025) + {chosen_cal} cal on val (Apertura 2026)"

    best_params["calibration"] = chosen_cal
    return final_model, best_params, search_results, cal_eval, best_val_metrics


def predict_legacy_v10(legacy_model: Any, df: pd.DataFrame) -> np.ndarray:
    """Predicts using legacy v1.0 grouping (`fast-break` -> `regular`, `throw-in-set-piece` -> `set-piece`)."""
    legacy_sit = df["situation"].map(
        lambda s: "regular" if s == "fast-break" else ("set-piece" if s == "throw-in-set-piece" else s)
    )
    X_leg = pd.DataFrame(
        {
            "distance_m": df["distance_m"],
            "angle_rad": df["angle_rad"],
            "body_part": df["body_part"],
            "situation_grouped": legacy_sit,
        }
    )
    return legacy_model.predict_proba(X_leg)[:, 1]


def _fmt_metrics_line(label: str, m: Dict[str, float]) -> str:
    return (
        f"{label:<22} | N={m['n']:>5} | G={m['goals']:>4} | xG={m['xg_sum']:>7.2f} | "
        f"G/xG={m['g_per_xg']:>5.3f} | AUC={m['roc_auc']:>6.4f} | "
        f"Brier={m['brier']:>6.4f} | LL={m['log_loss']:>6.4f} | ECE={m['ece']:>6.4f}"
    )


def print_comparison_report(
    full_df: pd.DataFrame,
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    test_df: pd.DataFrame,
    best_params: Dict[str, Any],
    cal_eval: Dict[str, Dict[str, float]],
    audit_counts: Dict[str, int],
    has_legacy: bool,
) -> None:
    print("=" * 112)
    print(f"L1Scan xG Training Report ({MODEL_VERSION}) — Strict Out-of-Time Evaluation")
    print("=" * 112)
    print(
        f"Dataset audit: raw={audit_counts['total_raw_shots']}, non_played={audit_counts['non_played_shots']}, "
        f"penalties_excl={audit_counts['played_penalties']} (fixed {PENALTY_XG:.2f}), "
        f"own_goals_excl={audit_counts['played_own_goals']}, out_of_range_coords={audit_counts['out_of_range_coords']}, "
        f"eligible={audit_counts['eligible_shots']}"
    )
    print(
        f"Temporal split: train(2023-2025)={len(train_df)}, val(Apertura 2026)={len(val_df)}, "
        f"test(Clausura 2026)={len(test_df)}"
    )
    print(f"Selected hyperparameters: {best_params}")

    print("\n--- Post-hoc Calibration Selection (5-Fold Stratified OOF on Val = Apertura 2026) ---")
    for name, m in cal_eval.items():
        marker = " <-- SELECTED" if name == best_params["calibration"] else ""
        print(_fmt_metrics_line(f"cal={name}", m) + marker)

    print("\n--- Overall Partition Comparison ---")
    for label, part in (
        ("Train (2023-2025)", train_df),
        ("Val (Apertura 2026)", val_df),
        ("Test (Clausura 2026)", test_df),
        ("Full 2026", full_df.loc[full_df["season_id"] == ACTIVE_SEASON_ID]),
    ):
        if has_legacy:
            print(_fmt_metrics_line(f"[v1.0] {label}", compute_metrics(part["is_goal"], part["prob_v10"])))
        print(_fmt_metrics_line(f"[v1.1] {label}", compute_metrics(part["is_goal"], part["prob_v11"])))

    print("\n--- By Season / Tournament ---")
    for period, grp in full_df.groupby("period_label", sort=True):
        if has_legacy:
            print(_fmt_metrics_line(f"[v1.0] {period}", compute_metrics(grp["is_goal"], grp["prob_v10"])))
        print(_fmt_metrics_line(f"[v1.1] {period}", compute_metrics(grp["is_goal"], grp["prob_v11"])))

    print("\n--- By Situation (Test = Clausura 2026, strictly out-of-time) ---")
    for sit, grp in test_df.groupby("situation", sort=True):
        if has_legacy:
            print(_fmt_metrics_line(f"[v1.0] {sit}", compute_metrics(grp["is_goal"], grp["prob_v10"])))
        print(_fmt_metrics_line(f"[v1.1] {sit}", compute_metrics(grp["is_goal"], grp["prob_v11"])))

    print("\n--- By Situation (Full 2026: Apertura + Clausura) ---")
    df_2026 = full_df.loc[full_df["season_id"] == ACTIVE_SEASON_ID]
    for sit, grp in df_2026.groupby("situation", sort=True):
        if has_legacy:
            print(_fmt_metrics_line(f"[v1.0] {sit}", compute_metrics(grp["is_goal"], grp["prob_v10"])))
        print(_fmt_metrics_line(f"[v1.1] {sit}", compute_metrics(grp["is_goal"], grp["prob_v11"])))

    print("\n--- By Decile (Test = Clausura 2026, v1.1 vs v1.0) ---")
    dec_v11 = evaluate_by_decile(test_df, "prob_v11")
    if has_legacy:
        dec_v10 = evaluate_by_decile(test_df, "prob_v10")
        merged = dec_v11.merge(
            dec_v10[["decile", "mean_xg", "obs_rate", "g_per_xg"]],
            on="decile",
            suffixes=("_v11", "_v10"),
        )
        for _, r in merged.iterrows():
            print(
                f"{r['decile']} | N={int(r['n']):>4} | range=[{r['min_xg']:.4f},{r['max_xg']:.4f}] | "
                f"v1.0 mean={r['mean_xg_v10']:.4f} obs={r['obs_rate_v10']:.4f} G/xG={r['g_per_xg_v10']:.3f} || "
                f"v1.1 mean={r['mean_xg_v11']:.4f} obs={r['obs_rate_v11']:.4f} G/xG={r['g_per_xg_v11']:.3f}"
            )
    else:
        for _, r in dec_v11.iterrows():
            print(
                f"{r['decile']} | N={int(r['n']):>4} | range=[{r['min_xg']:.4f},{r['max_xg']:.4f}] | "
                f"v1.1 mean={r['mean_xg']:.4f} obs={r['obs_rate']:.4f} G/xG={r['g_per_xg']:.3f}"
            )

    print("\n--- Golden Set Sanity Check (Liga 1 2026 Non-Penalty, Top Clubs & Strikers) ---")
    club_agg = (
        df_2026.groupby("team_name", dropna=True)
        .agg(
            shots=("shot_id", "count"),
            goals=("is_goal", "sum"),
            npxg_v11=("prob_v11", "sum"),
            **({"npxg_v10": ("prob_v10", "sum")} if has_legacy else {}),
        )
        .sort_values("npxg_v11", ascending=False)
        .head(6)
    )
    for team_name, r in club_agg.iterrows():
        v10_str = f"v1.0={r['npxg_v10']:>5.2f} | " if has_legacy else ""
        print(
            f"  Club: {str(team_name):<24} | shots={int(r['shots']):>3} | npG={int(r['goals']):>2} | "
            f"{v10_str}v1.1={r['npxg_v11']:>5.2f}"
        )

    player_agg = (
        df_2026.groupby("player_name", dropna=True)
        .agg(
            shots=("shot_id", "count"),
            goals=("is_goal", "sum"),
            npxg_v11=("prob_v11", "sum"),
            **({"npxg_v10": ("prob_v10", "sum")} if has_legacy else {}),
        )
        .sort_values("npxg_v11", ascending=False)
        .head(8)
    )
    for pname, r in player_agg.iterrows():
        v10_str = f"v1.0={r['npxg_v10']:>5.2f} | " if has_legacy else ""
        print(
            f"  Player: {str(pname):<22} | shots={int(r['shots']):>3} | npG={int(r['goals']):>2} | "
            f"{v10_str}v1.1={r['npxg_v11']:>5.2f}"
        )
    print("=" * 112)


def main() -> int:
    parser = argparse.ArgumentParser(description="Train reproducible L1Scan xG pipeline (v1.1).")
    parser.add_argument("--db-path", default="liga1.db", help="Path to SQLite database (opened read-only).")
    parser.add_argument("--output", default="xg_model_pipeline.pkl", help="Output joblib path for trained pipeline.")
    parser.add_argument("--dry-run", action="store_true", help="Evaluate and print report without writing .pkl.")
    args = parser.parse_args()

    full_df, audit_counts = load_training_shots(args.db_path)
    train_df, val_df, test_df = split_temporal(full_df)

    legacy_model = None
    has_legacy = False
    if os.path.exists(args.output):
        try:
            legacy_model = joblib.load(args.output)
            has_legacy = True
        except Exception as exc:
            print(f"Warning: could not load existing baseline '{args.output}': {exc}")

    final_model, best_params, _search_results, cal_eval, _val_pre = select_best_model_and_calibration(
        train_df, val_df
    )

    full_df["prob_v11"] = np.clip(final_model.predict_proba(full_df[FEATURE_COLUMNS])[:, 1], 0.0, 1.0)
    if has_legacy and legacy_model is not None:
        full_df["prob_v10"] = np.clip(predict_legacy_v10(legacy_model, full_df), 0.0, 1.0)

    train_eval = full_df.loc[train_df.index]
    val_eval = full_df.loc[val_df.index]
    test_eval = full_df.loc[test_df.index]

    print_comparison_report(
        full_df=full_df,
        train_df=train_eval,
        val_df=val_eval,
        test_df=test_eval,
        best_params=best_params,
        cal_eval=cal_eval,
        audit_counts=audit_counts,
        has_legacy=has_legacy,
    )

    if args.dry_run:
        print("Dry-run active: xg_model_pipeline.pkl was NOT overwritten.")
        return 0

    joblib.dump(final_model, args.output)
    reloaded = joblib.load(args.output)
    sample_probs = reloaded.predict_proba(test_eval[FEATURE_COLUMNS].head(5))[:, 1]
    assert np.all((sample_probs >= 0.0) & (sample_probs <= 1.0)), "Reloaded probabilities out of [0, 1]!"
    print(f"Saved and verified reloaded pipeline at: {os.path.abspath(args.output)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
