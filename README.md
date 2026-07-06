# Midsole Analyzer

**Engineering screening tool for running shoe midsole cross-section evaluation.**

A portfolio project demonstrating applied footwear engineering, computational geometry, and mechanical modeling in Python.

---

## Project Structure

```
midsole_analyzer/
├── app.py              # Streamlit UI — entry point
├── geometry.py         # SVG/DXF parsing, Shapely geometry extraction
├── materials.py        # Foam material property library (EVA, TPU, PEBA)
├── mechanics.py        # Compression spring model (k = EA/L)
├── scoring.py          # Performance scoring engine (0–100 per dimension)
├── fea_integration.py  # CalculiX FEA stub (future integration)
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
| SVG or DXF file | 2D midsole sagittal cross-section. Toe at left, heel at right. |
| Runner mass (kg) | Body mass for load calculation |
| Foam type | EVA / TPU / PEBA |
| Intended use | Recovery / Daily Trainer / Tempo / Race |

**SVG format tips:**
- Draw the midsole outline as a single closed `<polygon>` or `<path>` element
- 1 SVG user unit = 1 mm (adjust scale factor in sidebar for other scales)
- Export from Fusion 360, Rhino, or Illustrator at 1:1 scale

**DXF format tips:**
- Export as R2010 or later DXF from SolidWorks / AutoCAD / Rhino
- Midsole profile must be a single closed `LWPOLYLINE`

---

## Outputs

### Geometry
- Cross-sectional area (mm²)
- Max / heel / forefoot stack heights (mm)
- Heel-to-toe drop (mm)
- Rocker index (dimensionless)
- Midfoot waist thickness (mm)

### Mechanics (k = EA/L model)
- Applied force (N)
- Effective stiffness (N/mm)
- Static compression (mm)
- Stored elastic energy (J)
- Estimated energy return (J, %)

### Scores (0–100)
- **Cushioning Score** — impact attenuation potential
- **Stability Score** — resistance to excessive compression/pronation
- **Energy Return Score** — elastic energy restitution efficiency
- **Overall Midsole Score** — weighted composite for intended use

---

## Engineering Assumptions

See in-app "Engineering Assumptions & Limitations" expander for full details.

**Key simplifications:**
1. Linear elastic compression (k = EA/L) with empirical correction factors
2. 2D cross-section only — no torsional or medial arch stiffness modeled
3. Quasi-static loading — dynamic impact forces not simulated
4. Uniform stress distribution — no localized pressure modeling

---

## Future CalculiX FEA Integration

`fea_integration.py` defines the full integration roadmap:

```
Phase 1 (current):  Linear elastic analytical model
Phase 2 (planned):  pygmsh mesh → CalculiX linear static FEA
Phase 3 (future):   Nonlinear hyperelastic (Mooney-Rivlin) + fatigue
```

The scoring layer (`scoring.py`) is completely decoupled from the mechanics
backend — swapping in FEA results requires zero changes to scoring or UI.

---

## Material References

- Verdejo & Mills (2004) — *EVA foam compression under simulated running*
- Flores et al. (2021) — *PEBA midsole energy return*
- Nigg et al. (2017) — *Shoe stack height targets by shoe category*
- Franz et al. (2012) — *Midsole stiffness and metabolic cost*

---

## License

Portfolio project — educational use. Not for commercial product validation.
