"""
materials.py — Foam material property definitions for midsole analysis.

Material properties are sourced from published footwear engineering literature
and represent mid-range values for each foam class. Real compounds vary by
density, blowing agent, and cell structure — treat these as screening defaults.

Extensible: add new foam types to MATERIALS dict following the same schema.
Future FEA integration: E_mpa and poisson_ratio feed directly into CalculiX
material cards (*MATERIAL, *ELASTIC).
"""

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class FoamMaterial:
    """
    Mechanical and performance properties for a midsole foam compound.

    Attributes
    ----------
    name : str
        Display name.
    E_mpa : float
        Young's modulus in MPa. Used in compression stiffness model.
        Typical range: EVA 1–5 MPa, TPU 5–20 MPa, PEBA 3–10 MPa.
    poisson_ratio : float
        Poisson's ratio (dimensionless). Foams: ~0.1–0.3.
    density_kg_m3 : float
        Bulk density in kg/m³. Used for mass/volume estimates.
    energy_return_pct : float
        Empirical energy return percentage (0–100). Lab Achilles tendon drop
        test benchmark. EVA ~55%, TPU ~80%, PEBA ~85–88%.
    hardness_shore_c : float
        Shore C hardness. Proxy for perceived cushioning firmness.
    durability_index : float
        Relative durability (0–1 scale, 1 = best). Used in scoring model.
    description : str
        Engineering notes for UI display.
    """
    name: str
    E_mpa: float
    poisson_ratio: float
    density_kg_m3: float
    energy_return_pct: float
    hardness_shore_c: float
    durability_index: float
    description: str


# ---------------------------------------------------------------------------
# Material Library
# ---------------------------------------------------------------------------
# References:
#   Verdejo & Mills (2004) — EVA foam compression
#   Flores et al. (2021)  — PEBA midsole energy return
#   Industry white papers  — TPU expanded bead foams (Adidas Boost class)

MATERIALS: Dict[str, FoamMaterial] = {
    "EVA": FoamMaterial(
        name="EVA (Ethylene-Vinyl Acetate)",
        E_mpa=2.5,
        poisson_ratio=0.15,
        density_kg_m3=200,
        energy_return_pct=55.0,
        hardness_shore_c=55,
        durability_index=0.65,
        description=(
            "Classic midsole foam. Cost-effective, well-understood, tunable "
            "by density and VA content. Energy return degrades ~15% after "
            "500 km. Baseline reference material."
        ),
    ),
    "TPU": FoamMaterial(
        name="TPU (Expanded Thermoplastic Polyurethane)",
        E_mpa=8.0,
        poisson_ratio=0.20,
        density_kg_m3=300,
        energy_return_pct=80.0,
        hardness_shore_c=65,
        durability_index=0.90,
        description=(
            "Bead-fused expanded TPU (e.g., Boost-class foams). Higher "
            "stiffness than EVA with excellent energy return retention over "
            "mileage. Temperature-sensitive below 0°C."
        ),
    ),
    "PEBA": FoamMaterial(
        name="PEBA (Polyether Block Amide)",
        E_mpa=5.0,
        poisson_ratio=0.18,
        density_kg_m3=160,
        energy_return_pct=87.0,
        hardness_shore_c=52,
        durability_index=0.75,
        description=(
            "Premium race-day foam (e.g., Pebax-based compounds). Low density, "
            "very high energy return, excellent cold-temperature performance. "
            "Higher cost; durability below TPU at high mileage."
        ),
    ),
}


def get_material(foam_type: str) -> FoamMaterial:
    """
    Retrieve a FoamMaterial by key.

    Parameters
    ----------
    foam_type : str
        One of 'EVA', 'TPU', 'PEBA'.

    Returns
    -------
    FoamMaterial

    Raises
    ------
    KeyError if foam_type is not in the library.
    """
    if foam_type not in MATERIALS:
        raise KeyError(
            f"Unknown foam type '{foam_type}'. "
            f"Available: {list(MATERIALS.keys())}"
        )
    return MATERIALS[foam_type]


def list_materials() -> list:
    """Return sorted list of available foam type keys."""
    return sorted(MATERIALS.keys())
