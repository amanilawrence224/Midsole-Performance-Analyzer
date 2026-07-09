"""
geometry.py — 2D midsole profile parsing and geometric property extraction.

Supports SVG and DXF input formats with full curve handling:

SVG:
    - M, L, H, V, Z (move, line, horizontal, vertical, close)
    - C, c (cubic bezier — Fusion 360 splines)
    - Q, q (quadratic bezier)
    - S, s (smooth cubic bezier — Illustrator exports)
    - A, a (arc — Fusion 360 fillets and circles)
    - All absolute and relative variants

DXF:
    - LWPOLYLINE (closed polyline — most common CAD export)
    - ARC (true arc entity — Fusion 360 fillets)
    - CIRCLE (full circle entity)
    - SPLINE (NURBS — evaluated using scipy.interpolate.BSpline)
    - LINE (individual line segments, stitched into closed polygon)

Recommended format: SVG for Fusion 360 exports. Fusion 360 exports both
arcs and splines as standard SVG path commands (A and C) which are
universally supported and parsed reliably here.

Engineering Assumptions
-----------------------
1. Midsole cross-section is a 2D closed polygon in the sagittal plane.
2. Profile oriented heel at left (low X), toe at right (high X).
3. Outsole contact surface at Y = 0 after normalization.
4. Curves are sampled into dense point sequences (20 pts per segment).
5. All coordinates normalized to millimeters via svg_scale_mm_per_unit.
"""

import re
import io
import math
import numpy as np
from typing import List, Tuple, Optional
from shapely.geometry import Polygon, MultiPolygon, LineString
from shapely.ops import unary_union, polygonize


# ---------------------------------------------------------------------------
# SVG Parsing — Full Curve Support
# ---------------------------------------------------------------------------

def _cubic_bezier_points(p0, p1, p2, p3, n=20):
    """Sample a cubic bezier curve into n points."""
    pts = []
    for i in range(n + 1):
        t = i / n
        mt = 1 - t
        x = mt**3*p0[0] + 3*mt**2*t*p1[0] + 3*mt*t**2*p2[0] + t**3*p3[0]
        y = mt**3*p0[1] + 3*mt**2*t*p1[1] + 3*mt*t**2*p2[1] + t**3*p3[1]
        pts.append((x, y))
    return pts


def _quadratic_bezier_points(p0, p1, p2, n=20):
    """Sample a quadratic bezier curve into n points."""
    pts = []
    for i in range(n + 1):
        t = i / n
        mt = 1 - t
        x = mt**2*p0[0] + 2*mt*t*p1[0] + t**2*p2[0]
        y = mt**2*p0[1] + 2*mt*t*p1[1] + t**2*p2[1]
        pts.append((x, y))
    return pts


def _arc_points(cx, cy, rx, ry, start_angle, end_angle, n=20):
    """Sample an elliptical arc into n points."""
    pts = []
    for i in range(n + 1):
        t = start_angle + (end_angle - start_angle) * i / n
        x = cx + rx * math.cos(t)
        y = cy + ry * math.sin(t)
        pts.append((x, y))
    return pts


def _svg_arc_to_points(x1, y1, rx, ry, x_rotation, large_arc, sweep, x2, y2, n=20):
    """
    Convert SVG arc parameters to point sequence.
    Implements the SVG arc conversion algorithm from the spec.
    """
    if rx == 0 or ry == 0:
        return [(x2, y2)]

    phi = math.radians(x_rotation)
    cos_phi = math.cos(phi)
    sin_phi = math.sin(phi)

    # Step 1: compute (x1', y1')
    dx = (x1 - x2) / 2
    dy = (y1 - y2) / 2
    x1p = cos_phi * dx + sin_phi * dy
    y1p = -sin_phi * dx + cos_phi * dy

    # Step 2: compute (cx', cy')
    rx = abs(rx)
    ry = abs(ry)
    x1p_sq = x1p ** 2
    y1p_sq = y1p ** 2
    rx_sq = rx ** 2
    ry_sq = ry ** 2

    # Ensure radii are large enough
    lam = x1p_sq / rx_sq + y1p_sq / ry_sq
    if lam > 1:
        lam_sqrt = math.sqrt(lam)
        rx = lam_sqrt * rx
        ry = lam_sqrt * ry
        rx_sq = rx ** 2
        ry_sq = ry ** 2

    num = rx_sq * ry_sq - rx_sq * y1p_sq - ry_sq * x1p_sq
    den = rx_sq * y1p_sq + ry_sq * x1p_sq

    if den == 0:
        return [(x2, y2)]

    sq = max(0, num / den)
    sq = math.sqrt(sq)
    if large_arc == sweep:
        sq = -sq

    cxp = sq * rx * y1p / ry
    cyp = -sq * ry * x1p / rx

    # Step 3: compute (cx, cy)
    cx = cos_phi * cxp - sin_phi * cyp + (x1 + x2) / 2
    cy = sin_phi * cxp + cos_phi * cyp + (y1 + y2) / 2

    # Step 4: compute angles
    def angle(ux, uy, vx, vy):
        n = math.sqrt(ux**2 + uy**2) * math.sqrt(vx**2 + vy**2)
        if n == 0:
            return 0
        c = max(-1, min(1, (ux*vx + uy*vy) / n))
        a = math.acos(c)
        if ux*vy - uy*vx < 0:
            a = -a
        return a

    theta1 = angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = angle(
        (x1p - cxp) / rx, (y1p - cyp) / ry,
        (-x1p - cxp) / rx, (-y1p - cyp) / ry
    )

    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi

    # Sample the arc
    pts = []
    for i in range(n + 1):
        t = theta1 + dtheta * i / n
        x = cos_phi * rx * math.cos(t) - sin_phi * ry * math.sin(t) + cx
        y = sin_phi * rx * math.cos(t) + cos_phi * ry * math.sin(t) + cy
        pts.append((x, y))
    return pts


def _parse_svg_path_d(d: str) -> List[Tuple[float, float]]:
    """
    Full SVG path 'd' attribute parser.

    Handles:
        M/m  — moveto
        L/l  — lineto
        H/h  — horizontal lineto
        V/v  — vertical lineto
        C/c  — cubic bezier
        Q/q  — quadratic bezier
        S/s  — smooth cubic bezier
        A/a  — elliptical arc
        Z/z  — closepath

    Returns list of (x, y) tuples representing the sampled path.
    """
    # Tokenize: split into commands and numbers
    token_re = re.compile(r'([MLHVCSQTAZmlhvcsqtaz])|([+-]?\d*\.?\d+(?:[eE][+-]?\d+)?)')
    tokens = [m.group() for m in token_re.finditer(d)]

    points = []
    x, y = 0.0, 0.0
    start_x, start_y = 0.0, 0.0
    cmd = 'M'
    last_cp = None  # Last control point for smooth curves
    i = 0

    def next_float():
        nonlocal i
        while i < len(tokens) and tokens[i] in 'MLHVCSQTAZmlhvcsqtaz':
            i += 1
        if i >= len(tokens):
            return None
        val = float(tokens[i])
        i += 1
        return val

    while i < len(tokens):
        t = tokens[i]
        if t in 'MLHVCSQTAZmlhvcsqtaz':
            cmd = t
            i += 1
        
        if cmd in ('M', 'm'):
            nx = next_float()
            ny = next_float()
            if nx is None:
                break
            if cmd == 'm':
                x += nx
                y += ny
            else:
                x, y = nx, ny
            start_x, start_y = x, y
            points.append((x, y))
            cmd = 'L' if cmd == 'M' else 'l'

        elif cmd in ('L', 'l'):
            nx = next_float()
            ny = next_float()
            if nx is None:
                break
            if cmd == 'l':
                x += nx
                y += ny
            else:
                x, y = nx, ny
            points.append((x, y))

        elif cmd in ('H', 'h'):
            nx = next_float()
            if nx is None:
                break
            if cmd == 'h':
                x += nx
            else:
                x = nx
            points.append((x, y))

        elif cmd in ('V', 'v'):
            ny = next_float()
            if ny is None:
                break
            if cmd == 'v':
                y += ny
            else:
                y = ny
            points.append((x, y))

        elif cmd in ('C', 'c'):
            # Cubic bezier: 3 coordinate pairs
            vals = [next_float() for _ in range(6)]
            if None in vals:
                break
            if cmd == 'c':
                cp1 = (x + vals[0], y + vals[1])
                cp2 = (x + vals[2], y + vals[3])
                ep  = (x + vals[4], y + vals[5])
            else:
                cp1 = (vals[0], vals[1])
                cp2 = (vals[2], vals[3])
                ep  = (vals[4], vals[5])
            pts = _cubic_bezier_points((x, y), cp1, cp2, ep)
            points.extend(pts[1:])  # Skip first (already have current pos)
            last_cp = cp2
            x, y = ep

        elif cmd in ('S', 's'):
            # Smooth cubic bezier: reflects last control point
            vals = [next_float() for _ in range(4)]
            if None in vals:
                break
            if last_cp is not None:
                cp1 = (2*x - last_cp[0], 2*y - last_cp[1])
            else:
                cp1 = (x, y)
            if cmd == 's':
                cp2 = (x + vals[0], y + vals[1])
                ep  = (x + vals[2], y + vals[3])
            else:
                cp2 = (vals[0], vals[1])
                ep  = (vals[2], vals[3])
            pts = _cubic_bezier_points((x, y), cp1, cp2, ep)
            points.extend(pts[1:])
            last_cp = cp2
            x, y = ep

        elif cmd in ('Q', 'q'):
            # Quadratic bezier
            vals = [next_float() for _ in range(4)]
            if None in vals:
                break
            if cmd == 'q':
                cp = (x + vals[0], y + vals[1])
                ep = (x + vals[2], y + vals[3])
            else:
                cp = (vals[0], vals[1])
                ep = (vals[2], vals[3])
            pts = _quadratic_bezier_points((x, y), cp, ep)
            points.extend(pts[1:])
            last_cp = cp
            x, y = ep

        elif cmd in ('A', 'a'):
            # Elliptical arc
            vals = [next_float() for _ in range(7)]
            if None in vals:
                break
            rx, ry, x_rot = vals[0], vals[1], vals[2]
            large_arc, sweep = int(vals[3]), int(vals[4])
            if cmd == 'a':
                ex, ey = x + vals[5], y + vals[6]
            else:
                ex, ey = vals[5], vals[6]
            pts = _svg_arc_to_points(x, y, rx, ry, x_rot, large_arc, sweep, ex, ey)
            points.extend(pts[1:])
            x, y = ex, ey

        elif cmd in ('Z', 'z'):
            points.append((start_x, start_y))
            x, y = start_x, start_y
            i += 1
            continue

        else:
            i += 1

        if cmd not in ('C', 'c', 'S', 's', 'Q', 'q'):
            last_cp = None

    return points


def load_svg(file_content: bytes) -> Polygon:
    """
    Parse an SVG file and extract the largest closed polygon.

    Handles:
    - <polygon points="...">
    - <path d="..."> with full curve support (C, Q, S, A, L, H, V, Z)
    - <rect x y width height>
    - <circle cx cy r>
    - <ellipse cx cy rx ry>

    Returns the largest polygon by area.
    """
    content = file_content.decode('utf-8', errors='replace')
    all_polygons = []

    # --- <polygon points="..."> ---
    for pts_str in re.findall(r'<polygon[^>]*points=["\']([^"\']+)["\']', content):
        nums = re.findall(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?', pts_str)
        coords = [(float(nums[i]), float(nums[i+1])) for i in range(0, len(nums)-1, 2)]
        if len(coords) >= 3:
            try:
                p = Polygon(coords)
                if p.is_valid and p.area > 0:
                    all_polygons.append(p)
            except Exception:
                pass

    # --- <path d="..."> with full curve support ---
    path_matches = re.findall(r'<path[^>]*\bd=["\']([^"\']+)["\']', content, re.IGNORECASE)
    for d in path_matches:
        coords = _parse_svg_path_d(d)
        if len(coords) >= 3:
            try:
                p = Polygon(coords)
                if not p.is_valid:
                    p = p.buffer(0)
                if p.is_valid and p.area > 0:
                    all_polygons.append(p)
            except Exception:
                pass

    # --- <rect> ---
    for m in re.finditer(r'<rect([^>]*)>', content):
        attrs = m.group(1)
        def get_attr(name):
            match = re.search(rf'{name}=["\']([^"\']+)["\']', attrs)
            return float(match.group(1)) if match else None
        x = get_attr('x') or 0
        y = get_attr('y') or 0
        w = get_attr('width')
        h = get_attr('height')
        if w and h:
            try:
                p = Polygon([(x,y),(x+w,y),(x+w,y+h),(x,y+h)])
                all_polygons.append(p)
            except Exception:
                pass

    # --- <circle cx cy r> ---
    for m in re.finditer(r'<circle([^>]*)>', content):
        attrs = m.group(1)
        def get_attr(name):
            match = re.search(rf'{name}=["\']([^"\']+)["\']', attrs)
            return float(match.group(1)) if match else None
        cx = get_attr('cx') or 0
        cy = get_attr('cy') or 0
        r  = get_attr('r')
        if r:
            try:
                from shapely.geometry import Point
                p = Point(cx, cy).buffer(r, resolution=32)
                if p.area > 0:
                    all_polygons.append(p)
            except Exception:
                pass

    if not all_polygons:
        raise ValueError(
            "No closed polygon found in SVG. Ensure the midsole profile is "
            "drawn as a <polygon>, <path>, <rect>, or <circle> element. "
            "For Fusion 360 exports, use File > Export > SVG."
        )

    return max(all_polygons, key=lambda p: p.area)


# ---------------------------------------------------------------------------
# DXF Parsing — Full Curve Support
# ---------------------------------------------------------------------------

def _arc_entity_to_points(cx, cy, r, start_angle_deg, end_angle_deg, n=40):
    """
    Convert a DXF ARC entity to a dense point sequence.
    DXF arc angles are in degrees, counter-clockwise from positive X.
    """
    start = math.radians(start_angle_deg)
    end   = math.radians(end_angle_deg)

    # Handle wrap-around (e.g. start=350, end=10)
    if end < start:
        end += 2 * math.pi

    pts = []
    for i in range(n + 1):
        t = start + (end - start) * i / n
        x = cx + r * math.cos(t)
        y = cy + r * math.sin(t)
        pts.append((x, y))
    return pts


def _evaluate_nurbs_spline(control_points, knots, degree, n_samples=100):
    """
    Evaluate a NURBS/B-spline using scipy.interpolate.BSpline.

    Parameters
    ----------
    control_points : list of (x, y) tuples
    knots : list of float knot values
    degree : int spline degree (typically 3 for cubic)
    n_samples : int number of output points

    Returns
    -------
    List of (x, y) sample points.
    """
    try:
        from scipy.interpolate import BSpline
        import numpy as np

        cp = np.array(control_points)
        knots = np.array(knots, dtype=float)
        t_min = knots[degree]
        t_max = knots[-(degree + 1)]

        if t_min >= t_max:
            return control_points

        t_eval = np.linspace(t_min, t_max, n_samples)
        spl_x = BSpline(knots, cp[:, 0], degree)
        spl_y = BSpline(knots, cp[:, 1], degree)

        xs = spl_x(t_eval)
        ys = spl_y(t_eval)
        return list(zip(xs.tolist(), ys.tolist()))

    except Exception:
        # Fallback: use control points directly
        return control_points


def _stitch_lines_to_polygon(line_segments, tol=0.1):
    """
    Stitch individual LINE entities into a closed polygon.
    Used when DXF exports individual line segments instead of LWPOLYLINE.
    """
    try:
        lines = [LineString(seg) for seg in line_segments]
        result = list(polygonize(lines))
        if result:
            return max(result, key=lambda p: p.area)
    except Exception:
        pass
    return None


def load_dxf(file_content: bytes) -> Polygon:
    """
    Parse a DXF file and extract a midsole profile polygon.

    Handles:
    - LWPOLYLINE (closed polyline)
    - ARC entities (sampled to dense point sequences)
    - CIRCLE entities
    - SPLINE entities (NURBS evaluated via scipy)
    - LINE entities (stitched into closed polygon)

    Returns the largest closed polygon by area.
    """
    try:
        import ezdxf
    except ImportError:
        raise ImportError(
            "ezdxf is required for DXF parsing. "
            "Install with: pip install ezdxf"
        )

    # DXF files are ASCII text — decode bytes to string stream
    try:
        dxf_str = file_content.decode('utf-8')
    except UnicodeDecodeError:
        dxf_str = file_content.decode('latin-1')

    stream = io.StringIO(dxf_str)
    try:
        doc = ezdxf.read(stream)
    except Exception:
        try:
            import ezdxf.recover
            stream.seek(0)
            doc, _ = ezdxf.recover.readfile(stream)
        except Exception as e:
            raise ValueError(
                f"Could not parse DXF file: {e}\n"
                "Ensure the file was exported from Fusion 360 as a 2D sketch DXF."
            )

    msp = doc.modelspace()
    all_polygons = []
    line_segments = []

    for entity in msp:
        etype = entity.dxftype()

        # --- LWPOLYLINE ---
        if etype == 'LWPOLYLINE':
            pts = [(p[0], p[1]) for p in entity.get_points()]
            if len(pts) >= 3:
                try:
                    p = Polygon(pts)
                    if not p.is_valid:
                        p = p.buffer(0)
                    if p.is_valid and p.area > 0:
                        all_polygons.append(p)
                except Exception:
                    pass

        # --- ARC ---
        elif etype == 'ARC':
            try:
                cx = entity.dxf.center.x
                cy = entity.dxf.center.y
                r  = entity.dxf.radius
                start = entity.dxf.start_angle
                end   = entity.dxf.end_angle
                pts = _arc_entity_to_points(cx, cy, r, start, end, n=40)
                if len(pts) >= 3:
                    # Store as line segment endpoints for stitching
                    for i in range(len(pts) - 1):
                        line_segments.append((pts[i], pts[i+1]))
            except Exception:
                pass

        # --- CIRCLE ---
        elif etype == 'CIRCLE':
            try:
                cx = entity.dxf.center.x
                cy = entity.dxf.center.y
                r  = entity.dxf.radius
                pts = _arc_entity_to_points(cx, cy, r, 0, 360, n=64)
                p = Polygon(pts)
                if p.is_valid and p.area > 0:
                    all_polygons.append(p)
            except Exception:
                pass

        # --- SPLINE (NURBS) ---
        elif etype == 'SPLINE':
            try:
                cp = [(p[0], p[1]) for p in entity.control_points]
                degree = entity.dxf.degree if hasattr(entity.dxf, 'degree') else 3

                # Try to get knot vector
                knots = list(entity.knots) if hasattr(entity, 'knots') else None

                if knots and len(knots) >= len(cp) + degree + 1:
                    pts = _evaluate_nurbs_spline(cp, knots, degree, n_samples=100)
                else:
                    # Fallback: chord-length parameterized interpolation
                    pts = cp

                if len(pts) >= 3:
                    try:
                        p = Polygon(pts)
                        if not p.is_valid:
                            p = p.buffer(0)
                        if p.is_valid and p.area > 0:
                            all_polygons.append(p)
                        else:
                            # Store as line segments for stitching
                            for i in range(len(pts) - 1):
                                line_segments.append((pts[i], pts[i+1]))
                    except Exception:
                        pass
            except Exception:
                pass

        # --- LINE ---
        elif etype == 'LINE':
            try:
                x1, y1 = entity.dxf.start.x, entity.dxf.start.y
                x2, y2 = entity.dxf.end.x, entity.dxf.end.y
                line_segments.append(((x1, y1), (x2, y2)))
            except Exception:
                pass

    # Try stitching LINE and ARC segments into a closed polygon
    if line_segments and len(line_segments) > 3:
        stitched = _stitch_lines_to_polygon(line_segments)
        if stitched and stitched.area > 0:
            all_polygons.append(stitched)

    if not all_polygons:
        raise ValueError(
            "No closed polygon found in DXF. Check that:\n"
            "1. The midsole outline is a single closed LWPOLYLINE, or\n"
            "2. ARC/LINE/SPLINE entities form a closed boundary.\n"
            "In Fusion 360: right-click the sketch > Save As DXF.\n"
            "Tip: SVG export handles curves more reliably than DXF."
        )

    return max(all_polygons, key=lambda p: p.area)


# ---------------------------------------------------------------------------
# Geometry Normalization
# ---------------------------------------------------------------------------

def normalize_profile(polygon: Polygon) -> Polygon:
    """
    Normalize so Y_min = 0 (outsole on ground plane) and
    X_min = 0 (profile starts at origin).
    Ensures consistent coordinate system regardless of source file origin.
    """
    minx, miny, _, _ = polygon.bounds
    coords = [(x - minx, y - miny) for x, y in polygon.exterior.coords]
    norm = Polygon(coords)
    if not norm.is_valid:
        norm = norm.buffer(0)
    return norm


# ---------------------------------------------------------------------------
# Geometric Property Extraction
# ---------------------------------------------------------------------------

def extract_geometry(polygon: Polygon, svg_scale_mm_per_unit: float = 1.0) -> dict:
    """
    Compute all midsole geometric properties from a normalized Shapely Polygon.

    Parameters
    ----------
    polygon : Polygon
        Normalized midsole cross-section (Y=0 at outsole base).
    svg_scale_mm_per_unit : float
        Scale factor to convert SVG/DXF units to millimeters.
        Default 1.0 assumes 1 unit = 1 mm.

    Returns
    -------
    dict with geometric properties in mm.
    """
    s = svg_scale_mm_per_unit
    poly = polygon

    minx, miny, maxx, maxy = poly.bounds
    width = (maxx - minx) * s

    area_mm2    = poly.area * (s ** 2)
    max_stack_mm = maxy * s

    # Heel zone = rear 8% of length (left side, low X = heel)
    # Forefoot zone = front 8% of length (right side, high X = toe)
    heel_x_min  = minx + 0.0  * (maxx - minx)
    heel_x_max  = minx + 0.08 * (maxx - minx)
    fore_x_min  = minx + 0.92 * (maxx - minx)
    fore_x_max  = maxx

    heel_stack_mm     = _zone_max_y(poly, heel_x_min, heel_x_max) * s
    forefoot_stack_mm = _zone_max_y(poly, fore_x_min, fore_x_max) * s
    drop_mm           = abs(heel_stack_mm - forefoot_stack_mm)

    mid_x = (minx + maxx) / 2.0
    waist_w = 0.02 * (maxx - minx)
    waist_thickness_mm = _zone_max_y(poly, mid_x - waist_w, mid_x + waist_w) * s

    rocker_index = _compute_rocker_index(poly)

    return {
        "area_mm2":            round(area_mm2, 1),
        "max_stack_mm":        round(max_stack_mm, 1),
        "heel_stack_mm":       round(heel_stack_mm, 1),
        "forefoot_stack_mm":   round(forefoot_stack_mm, 1),
        "drop_mm":             round(drop_mm, 1),
        "rocker_index":        round(float(rocker_index), 4),
        "waist_thickness_mm":  round(waist_thickness_mm, 1),
        "bbox_width_mm":       round(width, 1),
        "bbox_height_mm":      round(maxy * s, 1),
    }


def _zone_max_y(poly: Polygon, x_min: float, x_max: float) -> float:
    """
    Return the maximum Y coordinate of the polygon within an X slice.
    Uses dense boundary sampling (500 points) for reliable detection.
    """
    boundary = poly.exterior
    num_samples = 500
    sampled_pts = [
        boundary.interpolate(i / num_samples, normalized=True)
        for i in range(num_samples + 1)
    ]
    coords = np.array([(pt.x, pt.y) for pt in sampled_pts])
    mask = (coords[:, 0] >= x_min) & (coords[:, 0] <= x_max)
    zone_pts = coords[mask]
    if len(zone_pts) == 0:
        return 0.0
    return float(np.max(zone_pts[:, 1]))


def _compute_rocker_index(poly: Polygon) -> float:
    """
    Estimate rocker curvature index from the upper surface.

    Measures maximum deviation of the upper surface from a straight
    reference line connecting heel-top to toe-top, normalized by
    profile length. Higher = more rockered.

    Typical values:
        Daily trainer: 0.03 – 0.06
        Tempo/Race:    0.06 – 0.15
        Flat sole:     < 0.01
    """
    boundary = poly.exterior
    num_samples = 500
    sampled_pts = [
        boundary.interpolate(i / num_samples, normalized=True)
        for i in range(num_samples + 1)
    ]
    coords = np.array([(pt.x, pt.y) for pt in sampled_pts])

    minx, miny, maxx, maxy = poly.bounds
    height = maxy - miny
    profile_length = maxx - minx

    # Upper surface: top 50% of profile height
    upper_threshold = miny + 0.50 * height
    upper = coords[coords[:, 1] > upper_threshold]

    if len(upper) < 3:
        return 0.0

    # Sort by X position
    upper_sorted = upper[np.argsort(upper[:, 0])]

    x_left  = upper_sorted[0][0]
    y_left  = upper_sorted[0][1]
    x_right = upper_sorted[-1][0]
    y_right = upper_sorted[-1][1]

    if abs(x_right - x_left) < 1e-6:
        return 0.0

    # Compute deviation of each point from the straight reference line
    deviations = []
    for pt in upper_sorted:
        x, y = pt
        t = (x - x_left) / (x_right - x_left)
        y_line = y_left + t * (y_right - y_left)
        deviations.append(y - y_line)

    max_deviation = float(np.max(np.abs(deviations)))
    rocker_index = max_deviation / profile_length
    return min(rocker_index, 1.0)


# ---------------------------------------------------------------------------
# Demo Profile Generator
# ---------------------------------------------------------------------------

def generate_demo_profile() -> Polygon:
    """
    Generate a parametric midsole cross-section for testing.

    Dimensions:
    - Length: 280mm
    - Heel stack: 38mm (left side, low X)
    - Forefoot stack: 25mm (right side, high X)
    - Sine rocker curve on upper surface (amplitude 4mm)
    """
    n = 200
    x_vals = np.linspace(0, 280, n)
    t = x_vals / 280.0

    y_bottom = np.zeros(n)
    heel_h = 38.0
    fore_h = 25.0
    y_top = heel_h + (fore_h - heel_h) * t + 4.0 * np.sin(np.pi * t)

    bottom_pts = list(zip(x_vals, y_bottom))
    top_pts    = list(zip(x_vals[::-1], y_top[::-1]))
    all_pts    = bottom_pts + top_pts

    poly = Polygon(all_pts)
    return normalize_profile(poly)