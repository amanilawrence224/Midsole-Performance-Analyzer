"""
scoring.py — Midsole performance scoring engine.

Scoring Philosophy
------------------
All scores are derived exclusively from geometry and material properties.
Compression-dependent metrics (stiffness, stored energy) are reserved for
Phase 3 (3D CalculiX integration) and are not used in scoring.

Score Dimensions
----------------
1. Cushioning Score   — heel stack, foam volume index, heel-toe drop
2. Stability Score    — base width ratio, waist/heel ratio, rocker index
3. Energy Return Score — material energy return, rocker efficiency, durability
4. Overall Score      — weighted composite tuned per intended use
"""

from dataclasses import dataclass
from typing import Dict
import numpy as np
from mechanics import MechanicsResult


# ---------------------------------------------------------------------------
# Target Ranges by Intended Use
# ---------------------------------------------------------------------------

USE_TARGETS: Dict[str, Dict] = {
    "Recovery": {
        "heel_stack_mm":        (38, 48, 28, 55),
        "drop_mm":              (8,  14,  4, 20),
        "compression_pct":      (12, 22,  6, 35),
        "energy_return_pct":    (50, 90, 40, 98),
        "rocker_index":         (0.03, 0.08, 0.0, 0.15),
        "waist_thickness_ratio":(0.55, 0.75, 0.40, 1.10),
    },
    "Daily Trainer": {
        "heel_stack_mm":        (30, 42, 22, 50),
        "drop_mm":              (6,  12,  2, 18),
        "compression_pct":      (10, 20,  5, 30),
        "energy_return_pct":    (60, 80, 45, 90),
        "rocker_index":         (0.04, 0.10, 0.0, 0.18),
        "waist_thickness_ratio":(0.50, 0.70, 0.35, 1.10),
    },
    "Tempo": {
        "heel_stack_mm":        (28, 38, 20, 46),
        "drop_mm":              (4,  10,  0, 16),
        "compression_pct":      (8,  18,  4, 28),
        "energy_return_pct":    (70, 88, 55, 95),
        "rocker_index":         (0.06, 0.14, 0.01, 0.22),
        "waist_thickness_ratio":(0.45, 0.65, 0.30, 1.10),
    },
    "Race": {
        "heel_stack_mm":        (32, 45, 24, 52),
        "drop_mm":              (2,  8,   0, 14),
        "compression_pct":      (6,  15,  3, 22),
        "energy_return_pct":    (80, 92, 65, 98),
        "rocker_index":         (0.08, 0.18, 0.02, 0.28),
        "waist_thickness_ratio":(0.40, 0.62, 0.28, 1.10),
    },
}

USE_WEIGHTS: Dict[str, list] = {
    "Recovery":     [0.50, 0.30, 0.20],
    "Daily Trainer":[0.35, 0.35, 0.30],
    "Tempo":        [0.25, 0.30, 0.45],
    "Race":         [0.20, 0.25, 0.55],
}


# ---------------------------------------------------------------------------
# Score Dataclass
# ---------------------------------------------------------------------------

@dataclass
class MidsoleScore:
    intended_use: str
    cushioning_score: float
    stability_score: float
    energy_return_score: float
    overall_score: float
    cushioning_breakdown: dict
    stability_breakdown: dict
    energy_return_breakdown: dict


# ---------------------------------------------------------------------------
# Core Scoring Engine
# ---------------------------------------------------------------------------

def _linear_score(value: float, lo: float, hi: float,
                  hard_min: float, hard_max: float) -> float:
    if value <= hard_min or value >= hard_max:
        return 0.0
    if lo <= value <= hi:
        return 100.0
    if value < lo:
        return 100.0 * (value - hard_min) / (lo - hard_min)
    return 100.0 * (hard_max - value) / (hard_max - hi)


def _score_cushioning(geom: dict, mech: MechanicsResult, targets: dict) -> tuple:
    """
    Cushioning Score — geometry and material based only.
    Sub-indicators:
    - Heel stack height     (weight 0.45): more stack = more cushion
    - Foam volume index     (weight 0.30): area/length = cushion volume proxy
    - Heel-toe drop         (weight 0.25): drop influences cushion distribution
    """
    scores = {}

    scores["Heel Stack (mm)"] = _linear_score(
        geom["heel_stack_mm"], *targets["heel_stack_mm"]
    )

    # Foam volume index: cross-sectional area per mm of shoe length
    foam_volume_index = geom["area_mm2"] / geom["bbox_width_mm"] if geom["bbox_width_mm"] > 0 else 0
    scores["Foam Volume Index (mm²/mm)"] = _linear_score(
        foam_volume_index, 28, 42, 15, 55
    )

    scores["Heel-Toe Drop (mm)"] = _linear_score(
        geom["drop_mm"], *targets["drop_mm"]
    )

    weights = [0.45, 0.30, 0.25]
    composite = float(np.dot(weights, list(scores.values())))
    return composite, scores


def _score_stability(geom: dict, mech: MechanicsResult, targets: dict) -> tuple:
    """
    Stability Score — geometry based only.
    Sub-indicators:
    - Base width ratio      (weight 0.45): waist/stack height
    - Waist/Heel ratio      (weight 0.30): midfoot width vs heel
    - Rocker index          (weight 0.25): moderate rocker aids stable gait
    """
    scores = {}

    base_width_ratio = geom["waist_thickness_mm"] / geom["max_stack_mm"] if geom["max_stack_mm"] > 0 else 0
    scores["Base Width Ratio"] = _linear_score(
        base_width_ratio, 0.70, 0.95, 0.40, 1.20
    )

    waist_ratio = geom["waist_thickness_mm"] / geom["heel_stack_mm"] if geom["heel_stack_mm"] > 0 else 0
    scores["Waist/Heel Ratio"] = _linear_score(
        waist_ratio, 0.55, 0.95, 0.30, 1.20
    )

    scores["Rocker Index"] = _linear_score(
        geom["rocker_index"], *targets["rocker_index"]
    )

    weights = [0.45, 0.30, 0.25]
    composite = float(np.dot(weights, list(scores.values())))
    return composite, scores


def _score_energy_return(geom: dict, mech: MechanicsResult,
                          targets: dict, material_durability: float) -> tuple:
    """
    Energy Return Score — material and geometry based only.
    Sub-indicators:
    - Material return (%)   (weight 0.50): intrinsic foam energy return
    - Rocker efficiency     (weight 0.30): rocker geometry aids energy transfer
    - Foam durability       (weight 0.20): return retained over mileage
    """
    scores = {}

    scores["Material Return (%)"] = _linear_score(
        mech.energy_return_pct, *targets["energy_return_pct"]
    )

    # Rocker efficiency: how well rocker index matches intended use target
    rocker_lo = targets["rocker_index"][0]
    rocker_hi = targets["rocker_index"][1]
    rocker_mid = (rocker_lo + rocker_hi) / 2.0
    rocker_range = max(rocker_hi - rocker_lo, 0.001)
    rocker_efficiency = max(0.0, 100.0 - abs(geom["rocker_index"] - rocker_mid) / rocker_range * 100.0)
    scores["Rocker Efficiency"] = min(100.0, rocker_efficiency)

    scores["Foam Durability"] = material_durability * 100.0

    weights = [0.50, 0.30, 0.20]
    composite = float(np.dot(weights, list(scores.values())))
    return composite, scores


def compute_scores(geom: dict, mech: MechanicsResult,
                   intended_use: str, material_durability: float) -> MidsoleScore:
    if intended_use not in USE_TARGETS:
        raise ValueError(f"Unknown intended use '{intended_use}'.")

    targets = USE_TARGETS[intended_use]
    dim_weights = USE_WEIGHTS[intended_use]

    c_score, c_breakdown = _score_cushioning(geom, mech, targets)
    s_score, s_breakdown = _score_stability(geom, mech, targets)
    e_score, e_breakdown = _score_energy_return(geom, mech, targets, material_durability)

    overall = float(np.dot(dim_weights, [c_score, s_score, e_score]))

    return MidsoleScore(
        intended_use=intended_use,
        cushioning_score=round(c_score, 1),
        stability_score=round(s_score, 1),
        energy_return_score=round(e_score, 1),
        overall_score=round(overall, 1),
        cushioning_breakdown={k: round(v, 1) for k, v in c_breakdown.items()},
        stability_breakdown={k: round(v, 1) for k, v in s_breakdown.items()},
        energy_return_breakdown={k: round(v, 1) for k, v in e_breakdown.items()},
    )


def recommend_use(geom: dict, mech: MechanicsResult,
                  material_durability: float) -> dict:
    categories = ["Recovery", "Daily Trainer", "Tempo", "Race"]
    all_scores = {}
    for category in categories:
        score = compute_scores(geom=geom, mech=mech,
                               intended_use=category,
                               material_durability=material_durability)
        all_scores[category] = score.overall_score

    recommended = max(all_scores, key=all_scores.get)
    explanation = _generate_explanation(recommended, geom, mech)

    return {
        "recommended_use": recommended,
        "all_scores": all_scores,
        "explanation": explanation,
    }


def _generate_explanation(category: str, geom: dict, mech: MechanicsResult) -> str:
    drop = geom["drop_mm"]
    heel = geom["heel_stack_mm"]
    rocker = geom["rocker_index"]
    energy_return = mech.energy_return_pct
    foam_volume = geom["area_mm2"] / geom["bbox_width_mm"] if geom["bbox_width_mm"] > 0 else 0

    if category == "Recovery":
        return (
            f"This midsole shows a high heel stack ({heel:.1f} mm) and "
            f"elevated heel-to-toe drop ({drop:.1f} mm), indicating generous "
            f"cushioning volume suited for post-run recovery. The foam volume "
            f"index of {foam_volume:.1f} mm²/mm reflects a soft, impact-absorbing "
            f"geometry rather than a propulsive one."
        )
    elif category == "Daily Trainer":
        return (
            f"The profile balances a moderate heel stack ({heel:.1f} mm) with "
            f"a {drop:.1f} mm drop and {energy_return:.0f}% energy return — "
            f"characteristics typical of an all-purpose daily training shoe. "
            f"Foam volume index of {foam_volume:.1f} mm²/mm sits in a range "
            f"suitable for extended mileage without excessive fatigue."
        )
    elif category == "Tempo":
        return (
            f"A rocker index of {rocker:.3f} and {energy_return:.0f}% energy "
            f"return point toward a tempo-oriented design. The {drop:.1f} mm "
            f"drop supports faster turnover while retaining enough cushioning "
            f"volume ({foam_volume:.1f} mm²/mm) for sustained effort runs."
        )
    elif category == "Race":
        return (
            f"High energy return ({energy_return:.0f}%), a pronounced rocker "
            f"index ({rocker:.3f}), and low heel-to-toe drop ({drop:.1f} mm) "
            f"are hallmarks of a race-day midsole. The lean foam volume index "
            f"({foam_volume:.1f} mm²/mm) suggests an efficient, propulsion-focused "
            f"design optimised for short-duration maximum effort."
        )
    return "Insufficient data to generate explanation."


def score_label(score: float) -> str:
    if score >= 85: return "Excellent"
    if score >= 70: return "Good"
    if score >= 55: return "Adequate"
    if score >= 35: return "Fair"
    return "Poor"


def score_color(score: float) -> str:
    if score >= 75: return "#2ECC71"
    if score >= 50: return "#F39C12"
    return "#E74C3C"