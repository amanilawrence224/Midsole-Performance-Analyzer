"""
fea_integration.py — CalculiX FEA integration for Midsole Analyzer.

Pipeline:
    1. Take the Shapely polygon from geometry.py
    2. Mesh it using gmsh (2D plane strain mesh)
    3. Write a CalculiX .inp input deck
    4. Run ccx_dynamic.exe via subprocess
    5. Parse the .frd results file
    6. Return a MechanicsResult (same type as mechanics.py)

Note on element type:
    CPE3 (plane strain triangle) is used. Plane strain over-stiffens
    by 1/(1-v²) relative to plane stress. A correction factor is applied
    in compute_fea_mechanics() to compensate. Full accuracy requires a
    3D mesh (Phase 3).
"""

import sys
import re
import subprocess
import tempfile
import logging
from pathlib import Path
from typing import Optional

import numpy as np
import meshio

from materials import FoamMaterial
from mechanics import MechanicsResult

logger = logging.getLogger(__name__)

CCX_PATH = r"C:\PrePoMax\Solver\ccx_dynamic.exe"
_GRAVITY = 9.81


# ---------------------------------------------------------------------------
# Step 1: Mesh Generation
# ---------------------------------------------------------------------------

def generate_mesh(polygon, mesh_size_mm: float = 3.0) -> Optional[Path]:
    """
    Generate a 2D triangular mesh from a Shapely polygon using gmsh.
    Runs gmsh in a subprocess to avoid Streamlit threading conflicts.
    """
    try:
        coords = list(polygon.exterior.coords[:-1])
        tmp_dir = Path(tempfile.mkdtemp())
        mesh_path = tmp_dir / "midsole_mesh.inp"
        gmsh_script = tmp_dir / "run_gmsh.py"
        coords_str = str(coords)

        script_content = f"""
import gmsh
coords = {coords_str}
mesh_size = {mesh_size_mm}
output_path = r"{str(mesh_path)}"
gmsh.initialize()
gmsh.option.setNumber("General.Terminal", 0)
gmsh.model.add("midsole")
point_tags = []
for i, (x, y) in enumerate(coords):
    tag = gmsh.model.geo.addPoint(x, y, 0, mesh_size)
    point_tags.append(tag)
line_tags = []
n = len(point_tags)
for i in range(n):
    start = point_tags[i]
    end = point_tags[(i + 1) % n]
    tag = gmsh.model.geo.addLine(start, end)
    line_tags.append(tag)
loop = gmsh.model.geo.addCurveLoop(line_tags)
surface = gmsh.model.geo.addPlaneSurface([loop])
gmsh.model.geo.synchronize()
gmsh.model.addPhysicalGroup(2, [surface], tag=1, name="MIDSOLE")
gmsh.model.mesh.generate(2)
gmsh.write(output_path)
gmsh.finalize()
print("MESH_OK")
"""
        with open(gmsh_script, "w") as f:
            f.write(script_content)

        result = subprocess.run(
            [sys.executable, str(gmsh_script)],
            capture_output=True, text=True, timeout=60
        )

        if "MESH_OK" not in result.stdout:
            logger.error(f"gmsh script failed: {result.stderr}")
            return None

        if not mesh_path.exists():
            logger.error("Mesh file was not created.")
            return None

        logger.info(f"Mesh generated: {mesh_path}")
        return mesh_path

    except Exception as e:
        logger.error(f"Mesh generation failed: {e}")
        return None


# ---------------------------------------------------------------------------
# Step 2: Write CalculiX Input Deck
# ---------------------------------------------------------------------------

def write_calculix_input(
    mesh_path: Path,
    material: FoamMaterial,
    applied_pressure_mpa: float,
    output_dir: Path,
    runner_mass_kg: float = 70.0,
) -> Optional[Path]:
    """
    Write a CalculiX .inp input file using CPE3 plane strain elements.
    """
    try:
        mesh = meshio.read(str(mesh_path))
        inp_path = output_dir / "midsole_analysis.inp"
        num_pts = len(mesh.points)
        pts = mesh.points
        y_coords = pts[:, 1]
        y_min = np.min(y_coords)
        y_max = np.max(y_coords)

        bottom_tol = 0.01
        top_tol = 3.0
        bottom_nodes = [i+1 for i, y in enumerate(y_coords) if y <= y_min + bottom_tol]
        top_nodes    = [i+1 for i, y in enumerate(y_coords) if y >= y_max - top_tol]

        total_force_N = runner_mass_kg * _GRAVITY
        force_per_node = total_force_N / max(len(top_nodes), 1)

        with open(inp_path, "w") as f:
            # Nodes
            f.write("*NODE, NSET=ALLNODES\n")
            for i, pt in enumerate(pts):
                x, y = pt[0], pt[1]
                f.write(f"{i+1}, {x:.6f}, {y:.6f}, 0.0\n")

            # Elements — CPE3 plane strain triangles
            f.write("*ELEMENT, TYPE=CPE3, ELSET=MIDSOLE\n")
            elem_count = 1
            for cell_block in mesh.cells:
                if cell_block.type == "triangle":
                    for conn in cell_block.data:
                        n1, n2, n3 = [n+1 for n in conn]
                        f.write(f"{elem_count}, {n1}, {n2}, {n3}\n")
                        elem_count += 1

            # Node sets
            f.write("*NSET, NSET=BOTTOM\n")
            _write_node_set(f, bottom_nodes)
            f.write("*NSET, NSET=TOP\n")
            _write_node_set(f, top_nodes)

            # Material
            f.write("*MATERIAL, NAME=FOAM\n")
            f.write("*ELASTIC\n")
            f.write(f"{material.E_mpa}, {material.poisson_ratio}\n")

            # Section
            f.write("*SOLID SECTION, ELSET=MIDSOLE, MATERIAL=FOAM\n")
            f.write("1.0,\n")

            # Boundary conditions
            f.write("*BOUNDARY\n")
            f.write("BOTTOM, 1, 1, 0.0\n")
            f.write("BOTTOM, 2, 2, 0.0\n")
            f.write(f"{bottom_nodes[0]}, 1, 1, 0.0\n")

            # Step
            f.write("*STEP\n")
            f.write("*STATIC\n")

            # Loads
            f.write("*CLOAD\n")
            for node_id in top_nodes:
                f.write(f"{node_id}, 2, {-force_per_node:.6f}\n")

            # Output
            f.write("*NODE FILE\n")
            f.write("U\n")
            f.write("*EL FILE\n")
            f.write("S\n")
            f.write("*END STEP\n")

        logger.info(f"CalculiX input written: {inp_path}")
        return inp_path

    except Exception as e:
        logger.error(f"Failed to write CalculiX input: {e}")
        return None


def _write_node_set(f, node_ids: list, per_line: int = 8):
    for i in range(0, len(node_ids), per_line):
        chunk = node_ids[i:i + per_line]
        f.write(", ".join(str(n) for n in chunk) + "\n")


# ---------------------------------------------------------------------------
# Step 3: Run CalculiX
# ---------------------------------------------------------------------------

def run_calculix(inp_path: Path) -> Optional[Path]:
    """Execute ccx_dynamic.exe on the input file."""
    if not Path(CCX_PATH).exists():
        logger.error(f"ccx_dynamic.exe not found at: {CCX_PATH}")
        return None

    working_dir = inp_path.parent
    job_name = inp_path.stem

    try:
        ccx_result = subprocess.run(
            [CCX_PATH, job_name],
            cwd=str(working_dir),
            capture_output=True,
            text=True,
            timeout=120
        )

        if ccx_result.returncode != 0:
            logger.error(f"CalculiX failed: {ccx_result.stdout[-2000:]}")
            return None

        frd_path = working_dir / f"{job_name}.frd"
        if not frd_path.exists():
            logger.error(f".frd results file not found: {frd_path}")
            return None

        logger.info(f"CalculiX completed. Results at: {frd_path}")
        return frd_path

    except subprocess.TimeoutExpired:
        logger.error("CalculiX timed out after 120 seconds.")
        return None
    except Exception as e:
        logger.error(f"Failed to run CalculiX: {e}")
        return None


# ---------------------------------------------------------------------------
# Step 4: Parse .frd Results
# ---------------------------------------------------------------------------

def parse_frd_results(frd_path: Path) -> Optional[dict]:
    """Parse CalculiX .frd results file for nodal displacements."""
    try:
        with open(frd_path, "r") as f:
            content = f.read()

        disp_idx = content.find("DISP")
        if disp_idx < 0:
            logger.error("No DISP block found in .frd file.")
            return None

        end_idx = content.find(" -3", disp_idx)
        if end_idx < 0:
            end_idx = len(content)

        disp_block = content[disp_idx:end_idx]
        lines = disp_block.split("\n")

        y_displacements = []
        for line in lines:
            line = line.strip()
            if not line.startswith("-1"):
                continue
            remainder = line[2:].strip()
            parts = remainder.split()
            if len(parts) < 3:
                continue
            try:
                uy = float(parts[2])
                y_displacements.append(uy)
            except ValueError:
                continue

        if not y_displacements:
            logger.error("Could not parse displacement values.")
            return None

        max_displacement_mm = max(abs(min(y_displacements)), abs(max(y_displacements)))
        logger.info(f"Max displacement: {max_displacement_mm:.4f} mm")

        return {
            "max_displacement_mm": max_displacement_mm,
            "strain_energy_J": None,
        }

    except Exception as e:
        logger.error(f"Failed to parse .frd file: {e}")
        return None


# ---------------------------------------------------------------------------
# Step 5: Main Entry Point
# ---------------------------------------------------------------------------

def compute_fea_mechanics(
    runner_mass_kg: float,
    material: FoamMaterial,
    polygon,
    area_mm2: float,
    stack_height_mm: float,
) -> Optional[MechanicsResult]:
    """
    Full FEA-based mechanics computation using CalculiX.
    Drop-in replacement for mechanics.compute_mechanics().
    """
    F = runner_mass_kg * _GRAVITY
    pressure = F / area_mm2

    working_dir = Path(tempfile.mkdtemp())

    # Stage 1: Mesh
    logger.info("FEA Stage 1: Meshing...")
    mesh_path = generate_mesh(polygon, mesh_size_mm=3.0)
    if mesh_path is None:
        return None

    # Stage 2: Write input deck
    logger.info("FEA Stage 2: Writing input deck...")
    inp_path = write_calculix_input(
        mesh_path=mesh_path,
        material=material,
        applied_pressure_mpa=pressure,
        output_dir=working_dir,
        runner_mass_kg=runner_mass_kg,
    )
    if inp_path is None:
        return None

    # Stage 3: Run solver
    logger.info("FEA Stage 3: Running CalculiX...")
    frd_path = run_calculix(inp_path)
    if frd_path is None:
        return None

    # Stage 4: Parse results
    logger.info("FEA Stage 4: Parsing results...")
    results = parse_frd_results(frd_path)
    if results is None:
        return None

    # Stage 5: Build MechanicsResult
    delta = results["max_displacement_mm"]

    # Apply plane strain correction: CPE3 over-stiffens by 1/(1-v²)
    plane_strain_correction = 1.0 - (material.poisson_ratio ** 2)
    delta_corrected = delta / plane_strain_correction
    k_eff = F / delta_corrected if delta_corrected > 0 else 0.0

    U_J = 0.5 * F * delta_corrected / 1000.0
    compression_pct = (delta_corrected / stack_height_mm) * 100.0
    energy_return_pct = material.energy_return_pct
    E_return_J = U_J * (energy_return_pct / 100.0)
    specific_stiffness = k_eff / runner_mass_kg

    return MechanicsResult(
        runner_mass_kg=runner_mass_kg,
        foam_type=material.name,
        area_mm2=area_mm2,
        stack_height_mm=stack_height_mm,
        applied_force_N=round(F, 1),
        stiffness_N_mm=round(k_eff, 2),
        compression_mm=round(delta_corrected, 2),
        compression_pct=round(compression_pct, 1),
        stored_energy_J=round(U_J, 4),
        energy_return_J=round(E_return_J, 4),
        energy_return_pct=energy_return_pct,
        specific_stiffness=round(specific_stiffness, 4),
    )