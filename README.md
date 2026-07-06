# Midsole Analyzer

**An engineering screening tool for running shoe midsole cross-section evaluation.**

A portfolio project demonstrating applied footwear engineering, computational geometry, mechanical modeling, and FEA integration in Python.

---

## Project Structure

```
midsole_analyzer/
├── app.py              # Streamlit UI — entry point
├── geometry.py         # SVG/DXF parsing, Shapely geometry extraction
├── materials.py        # Foam material property library (EVA, TPU, PEBA)
├── mechanics.py        # Analytical compression spring model (k = EA/L)
├── scoring.py          # Performance scoring engine (0–100 per dimension)
├── fea_integration.py  # CalculiX FEA pipeline
├── requirements.txt    # Python dependencies
└── README.md
```

---

## Quick Start

```bash
# 1. Clone / download the project
cd midsole_analyzer

# 2. Create virtual environment
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Launch the app
streamlit run app.py
```

---

## Inputs

| Input | Description |
|-------|-------------|
| SVG or DXF file | 2D midsole sagittal cross-section. Heel at left, toe at right. |
| Runner mass (kg) | Body mass for load calculation |
| Foam type | EVA / TPU / PEBA |

**SVG format (recommended for Fusion 360):**
- Fusion 360: right-click sketch → Save As SVG
- Arcs exported as SVG `A` commands, splines as cubic bezier `C` commands
- Both parsed reliably by the geometry engine
- Set scale factor to 1.0 if exported at 1:1 mm scale

**DXF format:**
- Fusion 360: right-click sketch → Save As DXF
- Supports LWPOLYLINE, ARC, CIRCLE, SPLINE (NURBS), and LINE entities
- SPLINE entities evaluated using scipy.interpolate.BSpline with knot vector
- ARC entities sampled to 40-point sequences
- LINE entities stitched into closed polygon via Shapely polygonize

---

## Outputs

### Recommendation
The app automatically evaluates the midsole against all four use categories and recommends the best fit:
- **Recovery** — high cushioning, generous stack, elevated drop
- **Daily Trainer** — balanced cushioning and energy return
- **Tempo** — moderate cushioning, higher energy return, lower drop
- **Race** — maximum energy return, pronounced rocker, low drop

A brief engineering explanation accompanies each recommendation.

### Category Fit Radar Chart
Scores plotted across all four categories simultaneously — shows at a glance how the midsole fits each use case.

### Geometry
- Cross-sectional area (mm²)
- Max / heel / forefoot stack heights (mm)
- Heel-to-toe drop (mm)
- Rocker index (dimensionless)
- Midfoot waist thickness (mm)
- Profile length (mm)

### Mechanical Analysis
- Applied force (N) — runner mass × 9.81
- Energy return % — material property from published data
- Returned energy (J)

### Scores (0–100)
- **Cushioning Score** — heel stack height, foam volume index, heel-toe drop
- **Stability Score** — base width ratio, waist/heel ratio, rocker index
- **Energy Return Score** — material energy return %, rocker efficiency, foam durability
- **Overall Midsole Score** — weighted composite tuned per recommended use

---

## Scoring Model

All scores derived exclusively from geometry and material properties — no compression or stiffness dependencies.

### Sub-Indicator Replacements (vs original design)
Compression-dependent metrics were replaced with geometry-only proxies for reliability:

| Original | Replaced With | Reason |
|---|---|---|
| Compression % (cushioning) | Foam Volume Index (area/length) | Requires 3D FEA for accuracy |
| Stiffness Proxy (stability) | Base Width Ratio (waist/stack) | Requires 3D FEA for accuracy |
| Stored Energy/Mass (energy return) | Rocker Efficiency | Requires 3D FEA for accuracy |

### Dimension Weights by Category

| Category | Cushioning | Stability | Energy Return |
|---|---|---|---|
| Recovery | 50% | 30% | 20% |
| Daily Trainer | 35% | 35% | 30% |
| Tempo | 25% | 30% | 45% |
| Race | 20% | 25% | 55% |

---

## FEA Integration (Phase 2)

CalculiX FEA is integrated via `fea_integration.py` using PrePoMax's `ccx_dynamic.exe`.

**Pipeline:**
1. Mesh Shapely polygon with gmsh (subprocess to avoid Streamlit threading conflicts)
2. Write CalculiX `.inp` input deck with CPE3 plane strain elements
3. Execute `ccx_dynamic.exe` via subprocess
4. Parse `.frd` results file for nodal displacements
5. Apply plane strain correction factor (1 - ν²)
6. Return `MechanicsResult` — identical interface to analytical model

**Toggle FEA on/off:**
```python
USE_FEA = True   # in app.py
```

**Known limitation:**
CPE3 plane strain elements overestimate stiffness by ~6× due to out-of-plane constraint assumptions. A correction factor (1 - ν²) is applied. Full accuracy requires Phase 3 (3D mesh).

**Phase 3 (planned):**
3D extruded mesh with ~100mm shoe width and free lateral surfaces. Will enable accurate stiffness, compression, and stored energy calculations.

**CalculiX path:**
```python
CCX_PATH = r"C:\PrePoMax\Solver\ccx_dynamic.exe"  # in fea_integration.py
```

---

## Material Library

| Foam | E (MPa) | Energy Return | Density | Durability |
|------|---------|---------------|---------|------------|
| EVA  | 2.5     | 55%           | 200 kg/m³ | 0.65 |
| TPU  | 8.0     | 80%           | 300 kg/m³ | 0.90 |
| PEBA | 5.0     | 87%           | 160 kg/m³ | 0.75 |

Material properties sourced from:
- Verdejo & Mills (2004) — EVA foam compression
- Flores et al. (2021) — PEBA midsole energy return
- Industry white papers — TPU expanded bead foams

---

## Geometry Engine

### SVG Curve Support
| Command | Description | Status |
|---------|-------------|--------|
| M/m, L/l, H/h, V/v, Z | Move, line, close | ✓ |
| C/c | Cubic bezier (Fusion 360 splines) | ✓ |
| S/s | Smooth cubic bezier (Illustrator) | ✓ |
| Q/q | Quadratic bezier | ✓ |
| A/a | Elliptical arc (Fusion 360 fillets) | ✓ |

### DXF Entity Support
| Entity | Description | Status |
|--------|-------------|--------|
| LWPOLYLINE | Closed polyline | ✓ |
| ARC | True arc entity | ✓ |
| CIRCLE | Full circle | ✓ |
| SPLINE | NURBS (scipy evaluated) | ✓ |
| LINE | Individual segments (stitched) | ✓ |

---

## Engineering Assumptions & Limitations

**Geometry:**
- 2D sagittal plane cross-section only
- Heel zone = rear 8% of profile length; forefoot zone = front 8%
- Dense boundary sampling (500 points) for reliable zone detection
- Rocker index = max deviation from reference line / profile length

**Scoring:**
- Scores reflect fit-to-purpose, not absolute mechanical quality
- Target ranges calibrated from Nigg et al. (2017), Franz et al. (2012)

**Mechanical:**
- Applied force = static body weight only (no dynamic impact modeling)
- Energy return from literature drop-test data, not stride cycle simulation

**This tool is a design screening aid, not a validated biomechanical simulator.**
For product development, supplement with physical testing per ASTM F1614 and ISO 22675.

---

## License

Portfolio project — educational use. Not for commercial product validation.