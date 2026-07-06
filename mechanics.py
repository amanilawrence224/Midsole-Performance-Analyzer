"""
mechanics.py — Simplified compression mechanics model for midsole evaluation.

Model Summary
-------------
This module implements a one-dimensional linear elastic compression model
as a first-order approximation of midsole behavior under runner body weight.

The model treats the midsole foam column as a uniaxial spring following:

    k = E·A / L

where:
    E = Young's modulus of the foam [MPa = N/mm²]
    A = cross-sectional area [mm²]
    L = characteristic compression length = max stack height [mm]

Compression under static load:
    δ = F / k

Stored elastic energy:
    U = ½ · k · δ²  = F² / (2k)

Estimated energy return:
    E_return = U · (material energy return %)

Engineering Assumptions & Limitations
--------------------------------------
1.  LINEAR ELASTICITY: Foam is nonlinear (Ogden/Yeoh hyperelastic). This
    model is valid only for small-to-moderate strains (~10–20%). For heel
    strikes generating peak forces of 2–3× BW, stiffness will be
    underestimated. A correction factor (1.3×) is applied empirically.

2.  UNIFORM COMPRESSION: The model assumes uniform stress distribution
    across the cross-section. In reality, the heel pad and forefoot ball
    create localized high-pressure zones. A pressure concentration factor
    of 1.5 is applied for heel-dominant stiffness estimation.

3.  QUASI-STATIC LOADING: Impact dynamics (strain rate effects) are
    ignored. Dynamic stiffness of foam is typically 1.2–1.5× static
    stiffness. This is acknowledged but not modeled.

4.  BOUNDARY CONDITIONS: The outsole is assumed rigid. No account is taken
    of the carbon fiber plate (if present), torsional rigidity, or medial
    arch support stiffness.

5.  ENERGY RETURN: Material energy return % is from literature drop-test
    data. It represents hysteresis in the stress-strain cycle. This model
    cannot capture cycle-to-cycle fatigue degradation.

Future CalculiX FEA Integration
---------------------------------
Replace this module's output with FEA-derived values:
    - Mesh the Shapely polygon using pygmsh or meshio
    - Write CalculiX .inp file with *MATERIAL, *ELASTIC, *STEP, *CLOAD
    - Parse .frd output for nodal displacement and strain energy density
    - Feed back k_eff, delta, and U into scoring.py unchanged
See fea_integration.py (stub) for the interface contract.
"""

import math
from dataclasses import dataclass
from materials import FoamMaterial


# Empirical correction factors (calibrated against published shoe stiffness data)
_NONLINEARITY_CORRECTION = 1.30   # Accounts for foam strain-stiffening
_PRESSURE_CONCENTRATION  = 1.50   # Heel-zone stress concentration
_GRAVITY = 9.81  # m/s²


@dataclass
class MechanicsResult:
    """
    Results from the midsole compression mechanics model.

    All forces in Newtons, lengths in mm, energies in Joules.
    """
    # Inputs (stored for traceability)
    runner_mass_kg: float
    foam_type: str
    area_mm2: float
    stack_height_mm: float

    # Derived mechanical quantities
    applied_force_N: float        # Runner body weight [N]
    stiffness_N_mm: float         # Effective spring stiffness [N/mm]
    compression_mm: float         # Static deflection under BW load [mm]
    compression_pct: float        # Compression as % of stack height
    stored_energy_J: float        # Elastic strain energy [J]
    energy_return_J: float        # Energy returned per stride [J]
    energy_return_pct: float      # Material energy return % (from foam data)

    # Derived performance indicators
    specific_stiffness: float     # k / runner_mass [N/mm/kg] — size-normalized


def compute_mechanics(
    runner_mass_kg: float,
    material: FoamMaterial,
    area_mm2: float,
    stack_height_mm: float,
) -> MechanicsResult:
    """
    Run the compression mechanics model.

    Parameters
    ----------
    runner_mass_kg : float
        Runner body mass [kg].
    material : FoamMaterial
        Foam compound with mechanical properties.
    area_mm2 : float
        Midsole cross-sectional area [mm²].
    stack_height_mm : float
        Maximum midsole stack height used as compression length L [mm].

    Returns
    -------
    MechanicsResult dataclass with all computed values.

    Raises
    ------
    ValueError if inputs are physically unreasonable.
    """
    if runner_mass_kg <= 0:
        raise ValueError("Runner mass must be positive.")
    if area_mm2 <= 0:
        raise ValueError("Cross-sectional area must be positive.")
    if stack_height_mm <= 0:
        raise ValueError("Stack height must be positive.")

    # Body weight force [N]
    F = runner_mass_kg * _GRAVITY

    # Young's modulus [N/mm²]  (1 MPa = 1 N/mm²)
    E = material.E_mpa  # Already in N/mm²

    # Area [mm²], Length [mm]
    A = area_mm2
    L = stack_height_mm

    # Axial stiffness k = E·A / L  [N/mm]
    if L <= 0 or A <= 0:
        raise ValueError(f"Invalid geometry: area={A}, stack_height={L}")
    k_raw = (E * A) / L
    
    # Apply correction factors for nonlinearity and pressure concentration
    k = k_raw * _NONLINEARITY_CORRECTION * _PRESSURE_CONCENTRATION

    # Compression δ = F / k  [mm]
    delta = F / k

    # Compression as percentage of stack height
    compression_pct = (delta / L) * 100.0

    # Stored elastic strain energy U = ½·k·δ²  [N·mm = mJ → convert to J]
    U_Nmm = 0.5 * k * delta ** 2
    U_J = U_Nmm / 1000.0  # 1 N·mm = 0.001 J

    # Energy returned per stride
    energy_return_pct = material.energy_return_pct
    E_return_J = U_J * (energy_return_pct / 100.0)

    # Size-normalized stiffness
    specific_stiffness = k / runner_mass_kg

    return MechanicsResult(
        runner_mass_kg=runner_mass_kg,
        foam_type=material.name,
        area_mm2=area_mm2,
        stack_height_mm=stack_height_mm,
        applied_force_N=round(F, 1),
        stiffness_N_mm=round(k, 2),
        compression_mm=round(delta, 2),
        compression_pct=round(compression_pct, 1),
        stored_energy_J=round(U_J, 4),
        energy_return_J=round(E_return_J, 4),
        energy_return_pct=energy_return_pct,
        specific_stiffness=round(specific_stiffness, 4),
    )


def format_mechanics_report(result: MechanicsResult) -> dict:
    """
    Convert MechanicsResult to a flat dict suitable for display.
    """
    return {
        "Applied Force (N)": result.applied_force_N,
        "Effective Stiffness (N/mm)": result.stiffness_N_mm,
        "Static Compression (mm)": result.compression_mm,
        "Compression (% stack)": f"{result.compression_pct}%",
        "Stored Energy (J)": result.stored_energy_J,
        "Returned Energy (J)": result.energy_return_J,
        "Energy Return (%)": f"{result.energy_return_pct}%",
        "Specific Stiffness (N/mm/kg)": result.specific_stiffness,
    }
