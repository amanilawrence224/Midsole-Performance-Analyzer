"""
app.py — Midsole Analyzer | Streamlit Application
Entry point: streamlit run app.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import streamlit as st
import numpy as np
import matplotlib.pyplot as plt
from shapely.geometry import Polygon

from materials import MATERIALS, get_material, list_materials
from geometry import load_svg, load_dxf, extract_geometry, normalize_profile, generate_demo_profile
from mechanics import compute_mechanics, format_mechanics_report
from scoring import compute_scores, recommend_use, score_label, score_color, USE_TARGETS

USE_FEA = True
SVG_SCALE_MM_PER_UNIT = 1.0

st.set_page_config(
    page_title="Midsole Analyzer",
    page_icon="👟",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@300;400;500;600;700&family=DM+Mono:wght@400;500&display=swap');
    html, body, [class*="css"] { font-family: 'DM Sans', sans-serif; }
    .stApp { background-color: #0F1117; color: #E8EAF0; }
    [data-testid="stSidebar"] { background-color: #161A24; border-right: 1px solid #2A2F3E; }
    .score-card {
        background: linear-gradient(135deg, #1A1F2E 0%, #1E2436 100%);
        border: 1px solid #2A2F3E; border-radius: 12px;
        padding: 20px; text-align: center; margin: 6px 0;
    }
    .score-value { font-size: 3rem; font-weight: 700; line-height: 1; font-family: 'DM Mono', monospace; }
    .score-label { font-size: 0.85rem; color: #8892A4; text-transform: uppercase; letter-spacing: 0.08em; margin-top: 6px; }
    .score-badge { display: inline-block; font-size: 0.75rem; font-weight: 600; padding: 3px 10px; border-radius: 20px; margin-top: 8px; letter-spacing: 0.05em; }
    .metric-row { display: flex; justify-content: space-between; align-items: center; padding: 10px 0; border-bottom: 1px solid #1E2436; font-size: 0.9rem; }
    .metric-key { color: #8892A4; }
    .metric-val { font-family: 'DM Mono', monospace; color: #E8EAF0; font-weight: 500; }
    .section-header { font-size: 0.7rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.12em; color: #5B6478; margin: 24px 0 12px 0; padding-bottom: 6px; border-bottom: 1px solid #2A2F3E; }
    .overall-banner { background: linear-gradient(135deg, #1A1F2E 0%, #0F1117 100%); border: 1px solid #3D4560; border-radius: 16px; padding: 28px; text-align: center; margin-bottom: 24px; }
    .callout { background: #1A1F2E; border-left: 3px solid #4A90D9; border-radius: 0 8px 8px 0; padding: 12px 16px; font-size: 0.85rem; color: #A0AABB; margin: 16px 0; }
    #MainMenu {visibility: hidden;} footer {visibility: hidden;} header {visibility: hidden;}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.markdown("## 👟 Midsole Analyzer")
    st.markdown('<div class="callout">Upload a midsole cross-section (SVG or DXF) and configure runner parameters to generate a performance evaluation.</div>', unsafe_allow_html=True)

    st.markdown('<div class="section-header">Profile Input</div>', unsafe_allow_html=True)
    uploaded_file = st.file_uploader("Upload midsole profile", type=["svg", "dxf"],
                                      help="2D sagittal cross-section. Heel at left, toe at right.")
    use_demo = st.checkbox("Use demo profile (parametric midsole)", value=uploaded_file is None)

    st.markdown('<div class="section-header">Runner Parameters</div>', unsafe_allow_html=True)
    runner_mass = st.number_input("Runner mass (kg)", min_value=40.0, max_value=150.0,
                                   value=70.0, step=0.5)

    st.markdown('<div class="section-header">Material</div>', unsafe_allow_html=True)
    foam_type = st.selectbox("Foam compound", options=list_materials())
    mat = get_material(foam_type)
    st.markdown(f'<div class="callout">{mat.description}</div>', unsafe_allow_html=True)

    st.markdown('<div class="section-header">Scale</div>', unsafe_allow_html=True)
    svg_scale = st.number_input("SVG units → mm scale factor", min_value=0.01,
                                 max_value=10.0, value=SVG_SCALE_MM_PER_UNIT, step=0.01)

    run_analysis = st.button("▶  Run Analysis", use_container_width=True, type="primary")


# ---------------------------------------------------------------------------
# Main Panel
# ---------------------------------------------------------------------------

st.markdown("# Midsole Performance Analyzer")
st.markdown("*Engineering screening tool for midsole cross-section evaluation*")
st.divider()

if not run_analysis:
    st.markdown("""
    <div style='text-align:center; padding: 60px 0; color: #5B6478;'>
        <div style='font-size: 3rem; margin-bottom: 16px;'>⬅</div>
        <div style='font-size: 1.1rem; font-weight: 500;'>Configure inputs in the sidebar and click <strong style='color:#E8EAF0'>Run Analysis</strong></div>
        <div style='font-size: 0.85rem; margin-top: 8px;'>Upload an SVG/DXF midsole profile or use the parametric demo profile</div>
    </div>
    """, unsafe_allow_html=True)
    st.stop()


# ---------------------------------------------------------------------------
# Analysis Pipeline
# ---------------------------------------------------------------------------

with st.spinner("Parsing profile and running analysis..."):
    try:
        # 1. Load profile
        if use_demo or uploaded_file is None:
            polygon = generate_demo_profile()
            profile_source = "Parametric demo profile (280 mm length)"
        else:
            file_bytes = uploaded_file.read()
            ext = uploaded_file.name.lower().split(".")[-1]
            if ext == "svg":
                raw_polygon = load_svg(file_bytes)
            elif ext == "dxf":
                raw_polygon = load_dxf(file_bytes)
            else:
                st.error("Unsupported file type. Upload SVG or DXF.")
                st.stop()
            polygon = normalize_profile(raw_polygon)
            profile_source = uploaded_file.name

        # 2. Extract geometry
        geom = extract_geometry(polygon, svg_scale_mm_per_unit=svg_scale)

        # 3. Mechanics — FEA or analytical fallback
        mech = None
        if USE_FEA:
            from fea_integration import compute_fea_mechanics
            mech = compute_fea_mechanics(
                runner_mass_kg=runner_mass,
                material=mat,
                polygon=polygon,
                area_mm2=geom["area_mm2"],
                stack_height_mm=geom["max_stack_mm"],
            )
            if mech is None:
                st.warning("FEA solver failed — falling back to analytical model.")

        if mech is None:
            mech = compute_mechanics(
                runner_mass_kg=runner_mass,
                material=mat,
                area_mm2=geom["area_mm2"],
                stack_height_mm=geom["max_stack_mm"],
            )

        # 4. Scoring
        recommendation = recommend_use(
            geom=geom,
            mech=mech,
            material_durability=mat.durability_index,
        )
        intended_use = recommendation["recommended_use"]
        scores = compute_scores(
            geom=geom,
            mech=mech,
            intended_use=intended_use,
            material_durability=mat.durability_index,
        )

    except Exception as e:
        st.error(f"Analysis failed: {e}")
        st.exception(e)
        st.stop()


# ---------------------------------------------------------------------------
# Profile Visualization Function
# ---------------------------------------------------------------------------

def plot_profile(polygon: Polygon, geom: dict) -> plt.Figure:
    fig, ax = plt.subplots(figsize=(10, 3.5), facecolor="#0F1117")
    ax.set_facecolor("#0F1117")
    coords = np.array(polygon.exterior.coords)
    ax.fill(coords[:, 0], coords[:, 1], color="#2A3352", alpha=0.8, zorder=1)
    ax.plot(coords[:, 0], coords[:, 1], color="#4A90D9", linewidth=1.5, zorder=2)
    minx, miny, maxx, maxy = polygon.bounds
    width = maxx - minx

    # Heel annotation (left side)
    hx = minx + 0.05 * width
    hy = geom["heel_stack_mm"]
    ax.annotate("", xy=(hx, hy), xytext=(hx, 0),
                arrowprops=dict(arrowstyle="<->", color="#E74C3C", lw=1.2))
    ax.text(hx + width*0.02, hy/2, f"H {geom['heel_stack_mm']}mm",
            color="#E74C3C", fontsize=7.5, va="center", fontfamily="monospace")

    # Forefoot annotation (right side)
    fx = minx + 0.92 * width
    fy = geom["forefoot_stack_mm"]
    ax.annotate("", xy=(fx, fy), xytext=(fx, 0),
                arrowprops=dict(arrowstyle="<->", color="#2ECC71", lw=1.2))
    ax.text(fx - width*0.02, fy/2, f"FF {geom['forefoot_stack_mm']}mm",
            color="#2ECC71", fontsize=7.5, va="center", ha="right", fontfamily="monospace")

    ax.axhline(0, color="#3D4560", linewidth=0.8, linestyle="--")
    ax.set_xlim(minx - width*0.05, maxx + width*0.05)
    ax.set_ylim(-5, maxy * 1.25)
    ax.tick_params(colors="#5B6478", labelsize=8)
    for spine in ax.spines.values():
        spine.set_color("#2A2F3E")
    ax.set_xlabel("Longitudinal position (mm)", color="#5B6478", fontsize=8)
    ax.set_ylabel("Stack height (mm)", color="#5B6478", fontsize=8)
    ax.set_title(f"Midsole Cross-Section  ·  {profile_source}", color="#8892A4", fontsize=9, pad=10)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# Recommendation Banner
# ---------------------------------------------------------------------------

oc = score_color(scores.overall_score)
all_scores = recommendation["all_scores"]
explanation = recommendation["explanation"]

st.markdown(f"""
<div class="overall-banner">
    <div style="color: #8892A4; font-size: 0.75rem; text-transform: uppercase;
         letter-spacing: 0.12em; margin-bottom: 8px;">Recommended Use</div>
    <div style="font-size: 2.8rem; font-weight: 700; color: {oc};
         font-family: 'DM Mono', monospace; line-height: 1;">{intended_use}</div>
    <div style="font-size: 1rem; font-weight: 700; color: {oc}; margin-top: 6px;">
        Overall Score: {scores.overall_score} — {score_label(scores.overall_score)}
    </div>
    <div style="font-size: 0.85rem; color: #A0AABB; margin-top: 14px;
         max-width: 640px; margin-left: auto; margin-right: auto; line-height: 1.6;">
        {explanation}
    </div>
    <div style="font-size: 0.75rem; color: #5B6478; margin-top: 12px;">
        {foam_type} · {runner_mass} kg · {profile_source}
    </div>
</div>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Radar Chart
# ---------------------------------------------------------------------------

st.markdown('<div class="section-header">Category Fit Analysis</div>', unsafe_allow_html=True)

categories = list(all_scores.keys())
values = list(all_scores.values())
angles = np.linspace(0, 2 * np.pi, len(categories), endpoint=False).tolist()
values_plot = values + [values[0]]
angles_plot = angles + [angles[0]]

fig_radar, ax = plt.subplots(figsize=(5, 5), subplot_kw=dict(polar=True), facecolor="#0F1117")
ax.set_facecolor("#0F1117")
ax.fill(angles_plot, values_plot, color=oc, alpha=0.25)
ax.plot(angles_plot, values_plot, color=oc, linewidth=2)
ax.scatter(angles, values, color=oc, s=60, zorder=5)

for angle, value, label in zip(angles, values, categories):
    ax.annotate(f"{value:.0f}", xy=(angle, value), xytext=(angle, value + 6),
                ha="center", va="center", color="#E8EAF0", fontsize=9, fontfamily="monospace")

ax.set_xticks(angles)
ax.set_xticklabels(categories, color="#8892A4", fontsize=10)
ax.set_ylim(0, 100)
ax.set_yticks([25, 50, 75, 100])
ax.set_yticklabels(["25", "50", "75", "100"], color="#5B6478", fontsize=7)
ax.grid(color="#2A2F3E", linewidth=0.8)
ax.spines["polar"].set_color("#2A2F3E")
fig_radar.tight_layout()

col_radar, col_spacer = st.columns([1, 1])
with col_radar:
    st.pyplot(fig_radar, use_container_width=True)


# ---------------------------------------------------------------------------
# Score Cards
# ---------------------------------------------------------------------------

def score_card(title: str, score: float, breakdown: dict):
    color = score_color(score)
    label = score_label(score)
    rows = ""
    for k, v in breakdown.items():
        rows += f'<div class="metric-row"><span class="metric-key">{k}</span><span class="metric-val">{v:.0f}</span></div>'
    return f"""
    <div class="score-card">
        <div class="score-value" style="color:{color};">{score:.0f}</div>
        <div class="score-label">{title}</div>
        <span class="score-badge" style="background:{color}22; color:{color};">{label}</span>
        <div style="margin-top: 16px; text-align: left;">{rows}</div>
    </div>
    """

col1, col2, col3 = st.columns(3)
with col1:
    st.markdown(score_card("Cushioning", scores.cushioning_score, scores.cushioning_breakdown), unsafe_allow_html=True)
with col2:
    st.markdown(score_card("Stability", scores.stability_score, scores.stability_breakdown), unsafe_allow_html=True)
with col3:
    st.markdown(score_card("Energy Return", scores.energy_return_score, scores.energy_return_breakdown), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Geometry & Mechanics Tables
# ---------------------------------------------------------------------------

col_a, col_b = st.columns(2)

with col_a:
    st.markdown('<div class="section-header">Geometric Properties</div>', unsafe_allow_html=True)
    geo_display = {
        "Cross-sectional area":    f"{geom['area_mm2']:.0f} mm²",
        "Max stack height":        f"{geom['max_stack_mm']:.1f} mm",
        "Heel stack height":       f"{geom['heel_stack_mm']:.1f} mm",
        "Forefoot stack height":   f"{geom['forefoot_stack_mm']:.1f} mm",
        "Heel-to-toe drop":        f"{geom['drop_mm']:.1f} mm",
        "Rocker index":            f"{geom['rocker_index']:.4f}",
        "Midfoot waist thickness": f"{geom['waist_thickness_mm']:.1f} mm",
        "Profile length":          f"{geom['bbox_width_mm']:.0f} mm",
    }
    for k, v in geo_display.items():
        st.markdown(
            f'<div class="metric-row"><span class="metric-key">{k}</span>'
            f'<span class="metric-val">{v}</span></div>',
            unsafe_allow_html=True
        )

with col_b:
    st.markdown('<div class="section-header">Mechanical Analysis</div>', unsafe_allow_html=True)
    mech_display = {
        "Applied Force (N)":  mech.applied_force_N,
        "Energy Return (%)":  f"{mech.energy_return_pct}%",
        "Returned Energy (J)": mech.energy_return_J,
    }
    for k, v in mech_display.items():
        st.markdown(
            f'<div class="metric-row"><span class="metric-key">{k}</span>'
            f'<span class="metric-val">{v}</span></div>',
            unsafe_allow_html=True
        )


# ---------------------------------------------------------------------------
# Material Properties
# ---------------------------------------------------------------------------

st.markdown(f'<div class="section-header">Foam Material — {foam_type}</div>', unsafe_allow_html=True)
mat_cols = st.columns(4)
mat_props = [
    ("Young's Modulus", f"{mat.E_mpa} MPa"),
    ("Poisson's Ratio", str(mat.poisson_ratio)),
    ("Density", f"{mat.density_kg_m3} kg/m³"),
    ("Shore C Hardness", str(mat.hardness_shore_c)),
]
for col, (k, v) in zip(mat_cols, mat_props):
    col.metric(k, v)


# ---------------------------------------------------------------------------
# Profile Visualization
# ---------------------------------------------------------------------------

st.markdown('<div class="section-header">Profile Visualization</div>', unsafe_allow_html=True)
st.pyplot(plot_profile(polygon, geom), use_container_width=True)


# ---------------------------------------------------------------------------
# Engineering Assumptions
# ---------------------------------------------------------------------------

with st.expander("Engineering Assumptions & Limitations"):
    st.markdown("""
**Geometry Model**
- Midsole modeled as a 2D closed polygon in the sagittal plane
- Heel zone = rear 8% of profile length; forefoot zone = front 8%
- Stack heights measured as maximum Y within each zone using dense boundary sampling (500 points)
- Rocker index = arc rise / chord length on upper profile surface

**Scoring Model**
- All scores derived exclusively from geometry and material properties
- Cushioning: heel stack height, foam volume index (area/length), heel-toe drop
- Stability: base width ratio (waist/stack height), waist/heel ratio, rocker index
- Energy Return: material energy return %, rocker efficiency, foam durability index
- Weights tuned by recommended use category (Recovery → Race)
- Scores reflect fit-to-purpose, not absolute mechanical quality

**Mechanical Analysis — Displayed Properties**
- Applied Force = runner mass × 9.81 m/s²
- Energy Return % = material property from published drop-test data (Verdejo & Mills 2004; Flores et al. 2021)
- Returned Energy = applied force × energy return %

**Phase 3 — 3D CalculiX Integration (Planned)**
Stiffness, compression, and stored elastic energy require a full 3D solid mesh
for accurate results. The current 2D plane strain (CPE3) CalculiX implementation
overestimates stiffness by approximately 6× due to out-of-plane constraint
assumptions inherent to plane strain elements. Phase 3 will implement a proper
3D extruded mesh with realistic shoe width (~100 mm) and free lateral surfaces,
resolving the stiffness discrepancy and enabling accurate compression and energy
storage calculations. A plane strain correction factor (1 - ν²) is applied to
partially compensate, but full accuracy requires the 3D model.

**This tool is a design screening aid, not a validated biomechanical simulator.**
For product development, supplement with physical testing per ASTM F1614 and ISO 22675.
    """)