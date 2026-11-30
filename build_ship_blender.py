"""
Build the official hand-painted SpaceChico 3D Spaceship in Blender 5.3.
Generates:
  - SpaceChico_Ship.blend (editable source scene with packed textures)
  - SpaceChico_Ship.glb   (WebAR-ready binary glTF 2.0 matching index.html pivots)
  - scratch/ship_preview_front.png & scratch/ship_preview_rear.png (EEVEE renders)

Coordinate mapping (Blender Z-up -> glTF/Three.js Y-up via export_yup=True):
  Blender +X -> Three.js +X (Right / Starboard)
  Blender +Z -> Three.js +Y (Up)
  Blender -Y -> Three.js +Z (Forward / Nose)
  Blender +Y -> Three.js -Z (Rear / Turbine)
"""

import math
import os
import bpy
import bmesh
from mathutils import Matrix, Vector

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
TEX_DIR = os.path.join(ROOT_DIR, "scratch", "tex")
BLEND_OUT = os.path.join(ROOT_DIR, "SpaceChico_Ship.blend")
GLB_OUT = os.path.join(ROOT_DIR, "SpaceChico_Ship.glb")
PREVIEW_FRONT = os.path.join(ROOT_DIR, "scratch", "ship_preview_front.png")
PREVIEW_REAR = os.path.join(ROOT_DIR, "scratch", "ship_preview_rear.png")


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def get_bsdf(mat):
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    return nt, bsdf


def load_image(filename, colorspace="sRGB"):
    path = os.path.join(TEX_DIR, filename)
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = colorspace
    return img


def make_solid_mat(name, rgba, roughness=0.45, metallic=0.05, emission_rgba=None, emission_strength=0.0, specular=0.35):
    mat = bpy.data.materials.new(name)
    _, bsdf = get_bsdf(mat)
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = specular
    if emission_rgba is not None and emission_strength > 0.0:
        bsdf.inputs["Emission Color"].default_value = emission_rgba
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def make_textured_mat(name, albedo_file, emissive_file=None, emissive_strength=1.25, roughness=0.42, metallic=0.05):
    mat = bpy.data.materials.new(name)
    nt, bsdf = get_bsdf(mat)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.35

    tex_alb = nt.nodes.new("ShaderNodeTexImage")
    tex_alb.image = load_image(albedo_file, "sRGB")
    tex_alb.extension = "EXTEND"
    nt.links.new(tex_alb.outputs["Color"], bsdf.inputs["Base Color"])

    if emissive_file:
        tex_emi = nt.nodes.new("ShaderNodeTexImage")
        tex_emi.image = load_image(emissive_file, "sRGB")
        tex_emi.extension = "EXTEND"
        nt.links.new(tex_emi.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = emissive_strength

    return mat


def make_canopy_glass_mat():
    mat = bpy.data.materials.new("Mat_Canopy_Glass")
    nt, bsdf = get_bsdf(mat)
    bsdf.inputs["Roughness"].default_value = 0.06
    bsdf.inputs["Metallic"].default_value = 0.04
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.72
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.65
        bsdf.inputs["Coat Roughness"].default_value = 0.04

    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = load_image("canopy_glass.png", "sRGB")
    tex.extension = "CLIP"
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])

    if hasattr(mat, "blend_method"):
        mat.blend_method = "BLEND"
    mat.use_backface_culling = False
    return mat


def make_ink_outline_mat():
    mat = bpy.data.materials.new("Mat_Comic_Ink")
    nt, bsdf = get_bsdf(mat)
    # Dark comic ink #1e113b — unlit dark tone using Emission=0 and subtle base dark color
    ink = (0.015, 0.006, 0.045, 1.0)
    bsdf.inputs["Base Color"].default_value = ink
    bsdf.inputs["Roughness"].default_value = 1.0
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.0
    bsdf.inputs["Emission Color"].default_value = ink
    bsdf.inputs["Emission Strength"].default_value = 1.0
    mat.use_backface_culling = True
    return mat


def set_smooth(obj):
    if obj.type != "MESH":
        return
    for poly in obj.data.polygons:
        poly.use_smooth = True


def link_obj(obj, parent=None):
    bpy.context.scene.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def make_empty(name, location=(0, 0, 0), parent=None):
    emp = bpy.data.objects.new(name, None)
    emp.empty_display_type = "PLAIN_AXES"
    emp.empty_display_size = 0.12
    emp.location = location
    return link_obj(emp, parent)


def add_comic_outline(obj, mat_ink, thickness=0.016):
    """Create inverted-hull backface-culled cartoon ink outline shell."""
    out_mesh = obj.data.copy()
    out_mesh.name = f"{obj.name}_OutlineMesh"
    bm = bmesh.new()
    bm.from_mesh(out_mesh)
    bm.verts.ensure_lookup_table()
    bm.normal_update()

    for v in bm.verts:
        if v.normal.length > 1e-6:
            v.co += v.normal.normalized() * thickness

    bmesh.ops.reverse_faces(bm, faces=bm.faces)
    bm.normal_update()
    bm.to_mesh(out_mesh)
    bm.free()

    out_mesh.materials.clear()
    out_mesh.materials.append(mat_ink)

    out_obj = bpy.data.objects.new(f"{obj.name}_Outline", out_mesh)
    link_obj(out_obj, parent=obj)
    set_smooth(out_obj)
    return out_obj


def hull_radius(u):
    """Plump convex bullet-nose shuttle profile matching prop_crashed_ship.png (u=0 tail, u=1 nose tip)."""
    # Smooth convex nose dome: sqrt-like falloff near u=1 gives a plump rounded nose, not a straight cone
    base = 0.54 * math.sin(math.pow(max(1e-4, 1.0 - (1.0 - u) * 0.88), 0.72) * math.pi * 0.94 + 0.08)
    dome = 0.54 * math.sqrt(max(0.0, 1.0 - max(0.0, (u - 0.52) / 0.48) ** 2))
    r = base if u < 0.52 else (0.45 * base + 0.55 * dome)
    plump = 0.045 * math.exp(-((u - 0.34) / 0.22) ** 2)
    return max(0.012, r + plump)


def build_fuselage_with_cockpit(mat_hull, mat_interior, mat_ink, parent):
    """Sculpt smooth teardrop fuselage with exact UVs + Boolean sunken cockpit cavity."""
    n_u = 48
    n_v = 48
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    rings = []
    for iu in range(n_u + 1):
        u = iu / n_u
        y = 0.98 + (-1.18 - 0.98) * u  # +0.98 rear -> -1.18 front nose tip
        r = hull_radius(u)
        rx = r * 1.07
        rz_up = r * (0.94 + 0.14 * math.exp(-((u - 0.32) / 0.20) ** 2))
        rz_down = r * 0.72
        # Gentle upward nose/tail rocker curve
        z_center = 0.44 + 0.03 * (u - 0.5) ** 2

        ring = []
        for iv in range(n_v):
            v = iv / n_v
            # Seam placed at bottom belly center (theta = -pi/2)
            theta = -0.5 * math.pi + 2.0 * math.pi * v
            cx = math.cos(theta)
            cz = math.sin(theta)
            px = rx * cx
            pz = z_center + (rz_up * cz if cz >= 0 else rz_down * cz)
            # Softly flatten bottom skid contact on ground
            if pz < 0.06:
                pz = 0.06 - (0.06 - pz) * 0.28
            vert = bm.verts.new((px, y, pz))
            ring.append((vert, u, v))
        rings.append(ring)

    # Cap ends cleanly with tiny inner poles to make mesh manifold for Boolean EXACT solver
    pole_rear = bm.verts.new((0.0, 0.99, 0.44))
    pole_nose = bm.verts.new((0.0, -1.19, 0.45))

    for iu in range(n_u):
        r0 = rings[iu]
        r1 = rings[iu + 1]
        for iv in range(n_v):
            iv_next = (iv + 1) % n_v
            v00, u00, w00 = r0[iv]
            v10, u10, w10 = r1[iv]
            v11, u11, w11 = r1[iv_next]
            v01, u01, w01 = r0[iv_next]
            w01_uv = 1.0 if iv_next == 0 else w01
            w11_uv = 1.0 if iv_next == 0 else w11
            face = bm.faces.new((v00, v01, v11, v10))
            uvs = [(u00, w00), (u01, w01_uv), (u11, w11_uv), (u10, w10)]
            for loop, uv in zip(face.loops, uvs):
                loop[uv_layer].uv = uv

    # Rear & nose end triangle fans
    for iv in range(n_v):
        iv_next = (iv + 1) % n_v
        f_rear = bm.faces.new((pole_rear, rings[0][iv_next][0], rings[0][iv][0]))
        for lp in f_rear.loops:
            lp[uv_layer].uv = (0.01, 0.5)
        f_nose = bm.faces.new((pole_nose, rings[-1][iv][0], rings[-1][iv_next][0]))
        for lp in f_nose.loops:
            lp[uv_layer].uv = (0.99, 0.5)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    hull_mesh = bpy.data.meshes.new("Ship_Hull_Mesh")
    bm.to_mesh(hull_mesh)
    bm.free()

    hull_mesh.materials.append(mat_hull)
    hull_obj = link_obj(bpy.data.objects.new("Ship_Hull", hull_mesh), parent)
    set_smooth(hull_obj)

    # Boolean cutter for deep sunken cockpit well (at Y_B = -0.10, X_B = 0, Z_B = 0.72)
    bm_c = bmesh.new()
    bmesh.ops.create_icosphere(bm_c, subdivisions=3, radius=1.0)
    for v in bm_c.verts:
        # Compact ellipsoidal cockpit well completely covered by Cockpit_Collar rim
        v.co.x *= 0.315
        v.co.y *= 0.445
        v.co.z *= 0.36
        if v.co.z > 0:
            v.co.z += 0.16
    cutter_mesh = bpy.data.meshes.new("Cockpit_Cutter_Mesh")
    bm_c.to_mesh(cutter_mesh)
    bm_c.free()
    cutter_obj = link_obj(bpy.data.objects.new("Cockpit_Cutter", cutter_mesh))
    cutter_obj.location = (0.0, -0.11, 0.78)

    bpy.context.view_layer.update()
    mod = hull_obj.modifiers.new("CockpitCut", "BOOLEAN")
    mod.operation = "DIFFERENCE"
    mod.solver = "EXACT"
    mod.object = cutter_obj
    bpy.context.view_layer.objects.active = hull_obj
    bpy.ops.object.modifier_apply(modifier=mod.name)

    # Remove temporary cutter
    bpy.data.objects.remove(cutter_obj, do_unlink=True)
    bpy.data.meshes.remove(cutter_mesh)

    # Outline around clean carved hull
    add_comic_outline(hull_obj, mat_ink, thickness=0.015)

    # Dark interior bathtub shell lining the cockpit well cleanly
    bm_in = bmesh.new()
    bmesh.ops.create_uvsphere(bm_in, u_segments=32, v_segments=16, radius=1.0)
    for v in bm_in.verts:
        if v.co.z > 0.05:
            v.co.z = 0.05
        v.co.x *= 0.305
        v.co.y *= 0.435
        v.co.z *= 0.26
    in_mesh = bpy.data.meshes.new("Cockpit_Interior_Mesh")
    bm_in.to_mesh(in_mesh)
    bm_in.free()
    in_mesh.materials.append(mat_interior)
    in_obj = link_obj(bpy.data.objects.new("Cockpit_Interior", in_mesh), parent)
    in_obj.location = (0.0, -0.11, 0.67)
    set_smooth(in_obj)

    return hull_obj


def build_cockpit_collar(mat_purple, mat_ink, parent):
    """High-arched purple cockpit collar riding cleanly above hull rim."""
    n_maj = 48
    n_min = 16
    bm = bmesh.new()
    verts_grid = []

    for i in range(n_maj):
        t = (i / n_maj) * 2.0 * math.pi
        cx = 0.340 * math.cos(t)
        cy = -0.11 + 0.468 * math.sin(t)
        rear_factor = max(0.0, math.sin(t)) ** 1.30
        side_arch = 0.06 * (abs(math.cos(t)) ** 1.8)
        cz = 0.805 + 0.23 * rear_factor + side_arch - 0.04 * max(0.0, -math.sin(t))
        tube_r = 0.064 + 0.022 * rear_factor

        # Tangent & radial outward direction in XY
        nx = math.cos(t)
        ny = math.sin(t)
        ring = []
        for j in range(n_min):
            phi = (j / n_min) * 2.0 * math.pi
            px = cx + tube_r * math.cos(phi) * nx
            py = cy + tube_r * math.cos(phi) * ny
            pz = cz + tube_r * 0.92 * math.sin(phi)
            ring.append(bm.verts.new((px, py, pz)))
        verts_grid.append(ring)

    for i in range(n_maj):
        i2 = (i + 1) % n_maj
        for j in range(n_min):
            j2 = (j + 1) % n_min
            bm.faces.new((verts_grid[i][j], verts_grid[i2][j], verts_grid[i2][j2], verts_grid[i][j2]))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new("Cockpit_Collar_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat_purple)
    obj = link_obj(bpy.data.objects.new("Cockpit_Collar", mesh), parent)
    set_smooth(obj)
    add_comic_outline(obj, mat_ink, thickness=0.014)
    return obj


def build_delta_wing(side, mat_wing, mat_ink, parent):
    """Build thick swept cartoon delta wing (side=-1 Left, +1 Right) with planar UV."""
    name = "Wing_Left" if side < 0 else "Wing_Right"
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    # 8 spanwise stations from u=0 (root inside hull) to u=1 (rounded tip)
    stations = [
        (0.00, -0.34, 0.34, 0.070),
        (0.18, -0.26, 0.35, 0.066),
        (0.42, -0.15, 0.36, 0.060),
        (0.68, -0.02, 0.36, 0.052),
        (0.86, 0.07, 0.34, 0.044),
        (0.95, 0.13, 0.31, 0.036),
        (0.99, 0.18, 0.27, 0.024),
        (1.00, 0.21, 0.24, 0.012),
    ]
    n_prof = 18
    span_len = 0.78

    rings = []
    for u, y_lead, y_trail, half_thk in stations:
        x_base = side * (u * span_len)
        chord = y_trail - y_lead
        ring = []
        for j in range(n_prof):
            ang = (j / n_prof) * 2.0 * math.pi
            # Smooth rounded airfoil cross section: v_local=0 trailing, 1 leading
            v_frac = 0.5 - 0.5 * math.cos(ang)  # 0 at trailing -> 1 at leading -> 0
            px = x_base
            py = y_trail - v_frac * chord
            # Thick rounded leading/trailing edges
            pz = half_thk * math.sin(ang) * (0.85 + 0.25 * v_frac)
            # Soft inward rounding at outer wingtip cap
            if u > 0.90:
                px += side * 0.015 * math.sin((1.0 - v_frac) * math.pi)
            ring.append((bm.verts.new((px, py, pz)), u, v_frac))
        rings.append(ring)

    # Tip cap pole
    tip_y = (stations[-1][1] + stations[-1][2]) * 0.5
    tip_pole = bm.verts.new((side * (span_len + 0.018), tip_y, 0.0))
    root_y = (stations[0][1] + stations[0][2]) * 0.5
    root_pole = bm.verts.new((0.0, root_y, 0.0))

    for i in range(len(rings) - 1):
        r0 = rings[i]
        r1 = rings[i + 1]
        for j in range(n_prof):
            jn = (j + 1) % n_prof
            v00, u00, w00 = r0[j]
            v10, u10, w10 = r1[j]
            v11, u11, w11 = r1[jn]
            v01, u01, w01 = r0[jn]
            if side > 0:
                f = bm.faces.new((v00, v01, v11, v10))
                uvs = [(u00, w00), (u01, w01), (u11, w11), (u10, w10)]
            else:
                f = bm.faces.new((v00, v10, v11, v01))
                uvs = [(u00, w00), (u10, w10), (u11, w11), (u01, w01)]
            for lp, uv in zip(f.loops, uvs):
                lp[uv_layer].uv = uv

    for j in range(n_prof):
        jn = (j + 1) % n_prof
        if side > 0:
            ft = bm.faces.new((tip_pole, rings[-1][jn][0], rings[-1][j][0]))
            fr = bm.faces.new((root_pole, rings[0][j][0], rings[0][jn][0]))
        else:
            ft = bm.faces.new((tip_pole, rings[-1][j][0], rings[-1][jn][0]))
            fr = bm.faces.new((root_pole, rings[0][jn][0], rings[0][j][0]))
        for lp in ft.loops:
            lp[uv_layer].uv = (0.98, 0.5)
        for lp in fr.loops:
            lp[uv_layer].uv = (0.02, 0.5)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat_wing)

    obj = link_obj(bpy.data.objects.new(name, mesh), parent)
    obj.location = (side * 0.36, 0.14, 0.33)
    obj.rotation_euler = (0.0, side * 0.10, 0.0)  # Subtle downward dihedral matching screenshot
    set_smooth(obj)
    add_comic_outline(obj, mat_ink, thickness=0.015)
    return obj


def build_cheek_intake(side, mat_purple, mat_interior, mat_metal, mat_ink, parent):
    name = "Intake_Left" if side < 0 else "Intake_Right"
    grp = make_empty(name, (side * 0.475, -0.50, 0.37), parent)
    grp.rotation_euler = (-0.03, side * -0.10, side * 0.38)

    # Outer purple beveled intake housing
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
    outer = bpy.context.active_object
    outer.name = f"{name}_Frame"
    outer.scale = (0.09, 0.24, 0.16)
    bpy.ops.object.transform_apply(scale=True)
    bev = outer.modifiers.new("Bevel", "BEVEL")
    bev.width = 0.022
    bev.segments = 3
    bpy.ops.object.modifier_apply(modifier=bev.name)
    outer.data.materials.append(mat_purple)
    outer.parent = grp
    set_smooth(outer)
    add_comic_outline(outer, mat_ink, thickness=0.010)

    # Dark cavity inset
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(side * 0.018, 0, 0))
    cav = bpy.context.active_object
    cav.name = f"{name}_Cavity"
    cav.scale = (0.072, 0.19, 0.115)
    bpy.ops.object.transform_apply(scale=True)
    cav.data.materials.append(mat_interior)
    cav.parent = grp

    # 4 horizontal grey louvre slats
    for k in range(4):
        sz = -0.036 + k * 0.024
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(side * 0.046, 0, sz))
        slat = bpy.context.active_object
        slat.name = f"{name}_Slat_{k}"
        slat.scale = (0.024, 0.18, 0.013)
        bpy.ops.object.transform_apply(scale=True)
        slat.data.materials.append(mat_metal)
        slat.parent = grp


def build_cockpit_interior(mat_seat, mat_console, mat_metal, mat_copper, mat_dash_alarm, mat_ink, parent):
    # Pilot seat cushion base
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, -0.04, 0.56))
    pan = bpy.context.active_object
    pan.name = "Pilot_Seat_Pan"
    pan.scale = (0.31, 0.26, 0.09)
    bpy.ops.object.transform_apply(scale=True)
    bev = pan.modifiers.new("Bevel", "BEVEL")
    bev.width = 0.025
    bev.segments = 3
    bpy.ops.object.modifier_apply(modifier=bev.name)
    pan.data.materials.append(mat_seat)
    pan.parent = parent
    set_smooth(pan)

    # Contoured backrest + 3 rib bolsters
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0.09, 0.70))
    back = bpy.context.active_object
    back.name = "Pilot_Seat_Back"
    back.scale = (0.29, 0.09, 0.27)
    bpy.ops.object.transform_apply(scale=True)
    bev = back.modifiers.new("Bevel", "BEVEL")
    bev.width = 0.028
    bev.segments = 3
    bpy.ops.object.modifier_apply(modifier=bev.name)
    back.rotation_euler = (-0.16, 0, 0)
    back.data.materials.append(mat_seat)
    back.parent = parent
    set_smooth(back)
    add_comic_outline(back, mat_ink, thickness=0.010)

    # Side bolsters on seat pan
    for side in (-1, 1):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(side * 0.145, -0.04, 0.59))
        bol = bpy.context.active_object
        bol.name = f"Seat_Bolster_{side}"
        bol.scale = (0.05, 0.24, 0.08)
        bpy.ops.object.transform_apply(scale=True)
        b2 = bol.modifiers.new("Bevel", "BEVEL")
        b2.width = 0.016
        b2.segments = 2
        bpy.ops.object.modifier_apply(modifier=b2.name)
        bol.data.materials.append(mat_console)
        bol.parent = parent
        set_smooth(bol)

    # Twin headrest mounting posts + chunky pillow headrest
    for side in (-0.05, 0.05):
        bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=0.010, depth=0.07, location=(side, 0.115, 0.82))
        post = bpy.context.active_object
        post.name = f"Headrest_Post_{side}"
        post.rotation_euler = (-0.16, 0, 0)
        post.data.materials.append(mat_metal)
        post.parent = parent

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0.13, 0.875))
    hrest = bpy.context.active_object
    hrest.name = "Pilot_Seat_Headrest"
    hrest.scale = (0.19, 0.08, 0.12)
    bpy.ops.object.transform_apply(scale=True)
    b3 = hrest.modifiers.new("Bevel", "BEVEL")
    b3.width = 0.030
    b3.segments = 3
    bpy.ops.object.modifier_apply(modifier=b3.name)
    hrest.rotation_euler = (-0.14, 0, 0)
    hrest.data.materials.append(mat_seat)
    hrest.parent = parent
    set_smooth(hrest)
    add_comic_outline(hrest, mat_ink, thickness=0.010)

    # Dashboard console slanted facing pilot
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, -0.36, 0.64))
    dash = bpy.context.active_object
    dash.name = "Cockpit_Console"
    dash.scale = (0.34, 0.16, 0.13)
    bpy.ops.object.transform_apply(scale=True)
    bd = dash.modifiers.new("Bevel", "BEVEL")
    bd.width = 0.02
    bd.segments = 2
    bpy.ops.object.modifier_apply(modifier=bd.name)
    dash.rotation_euler = (0.36, 0, 0)
    dash.data.materials.append(mat_console)
    dash.parent = parent
    set_smooth(dash)

    # Radar Screen Quad with exact [0,1] UV so Three.js binds live canvas radarTex!
    bm_r = bmesh.new()
    uv_l = bm_r.loops.layers.uv.new("UVMap")
    v0 = bm_r.verts.new((-0.065, 0.0, -0.048))
    v1 = bm_r.verts.new((0.065, 0.0, -0.048))
    v2 = bm_r.verts.new((0.065, 0.0, 0.048))
    v3 = bm_r.verts.new((-0.065, 0.0, 0.048))
    f_r = bm_r.faces.new((v0, v1, v2, v3))
    for lp, uv in zip(f_r.loops, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        lp[uv_l].uv = uv
    r_mesh = bpy.data.meshes.new("Radar_Screen_Mesh")
    bm_r.to_mesh(r_mesh)
    bm_r.free()
    r_mesh.materials.append(mat_dash_alarm)
    radar_obj = link_obj(bpy.data.objects.new("Radar_Screen", r_mesh), parent)
    radar_obj.location = (0.0, -0.335, 0.688)
    radar_obj.rotation_euler = (-0.36, 0, 0)

    # Warning alarm lamp dome on dashboard (flashes red in ship_story)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=14, ring_count=10, radius=0.028, location=(0.105, -0.34, 0.695))
    alarm = bpy.context.active_object
    alarm.name = "Dash_Alarm"
    alarm.data.materials.append(mat_dash_alarm)
    alarm.parent = parent
    set_smooth(alarm)

    # Joystick_Left & Joystick_Right (pivots at (±0.11, -0.25, 0.61) -> Three.js (±0.11, 0.61, 0.25))
    for side, jname in ((-1, "Joystick_Left"), (1, "Joystick_Right")):
        jpiv = make_empty(jname, (side * 0.11, -0.25, 0.61), parent)
        bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.036, depth=0.032, location=(0, 0, 0.016))
        boot = bpy.context.active_object
        boot.name = f"{jname}_Boot"
        boot.data.materials.append(mat_console)
        boot.parent = jpiv

        bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=0.013, depth=0.115, location=(0, 0, 0.075))
        stalk = bpy.context.active_object
        stalk.name = f"{jname}_Stalk"
        stalk.data.materials.append(mat_metal)
        stalk.parent = jpiv

        bpy.ops.mesh.primitive_uv_sphere_add(segments=14, ring_count=10, radius=0.028, location=(0, 0, 0.14))
        knob = bpy.context.active_object
        knob.name = f"{jname}_Knob"
        knob.data.materials.append(mat_copper)
        knob.parent = jpiv
        set_smooth(knob)


def build_canopy(mat_rim, mat_glass, mat_metal, mat_ink, parent):
    """Articulated glass canopy dome hinged at Blender (-0.36, -0.12, 0.74)."""
    pivot = make_empty("Canopy_Pivot", (-0.345, -0.11, 0.80), parent)

    # Metallic teal-slate elliptical collar rim
    n_maj = 48
    n_min = 14
    bm = bmesh.new()
    grid = []
    for i in range(n_maj):
        t = (i / n_maj) * 2.0 * math.pi
        cx = 0.36 + 0.36 * math.cos(t)
        cy = 0.01 + 0.485 * math.sin(t)
        nx = math.cos(t)
        ny = math.sin(t)
        ring = []
        for j in range(n_min):
            phi = (j / n_min) * 2.0 * math.pi
            ring.append(bm.verts.new((cx + 0.030 * math.cos(phi) * nx, cy + 0.030 * math.cos(phi) * ny, 0.026 * math.sin(phi))))
        grid.append(ring)
    for i in range(n_maj):
        i2 = (i + 1) % n_maj
        for j in range(n_min):
            j2 = (j + 1) % n_min
            bm.faces.new((grid[i][j], grid[i2][j], grid[i2][j2], grid[i][j2]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    rim_mesh = bpy.data.meshes.new("Canopy_Rim_Mesh")
    bm.to_mesh(rim_mesh)
    bm.free()
    rim_mesh.materials.append(mat_rim)
    rim_obj = link_obj(bpy.data.objects.new("Canopy_Rim", rim_mesh), pivot)
    set_smooth(rim_obj)
    add_comic_outline(rim_obj, mat_ink, thickness=0.011)

    # Mechanical hinge bracket at X = 0 relative to pivot
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 0.01))
    hinge = bpy.context.active_object
    hinge.name = "Canopy_Hinge"
    hinge.scale = (0.045, 0.11, 0.038)
    bpy.ops.object.transform_apply(scale=True)
    hinge.data.materials.append(mat_metal)
    hinge.parent = pivot

    # Smooth bubble glass dome with UV mapping for canopy_glass.png gloss streak
    bm_g = bmesh.new()
    uv_g = bm_g.loops.layers.uv.new("UVMap")
    n_u = 44
    n_v = 18
    dome_rings = []
    for iv in range(n_v + 1):
        # phi from 0 (equator) to pi/2 (top pole)
        phi = (iv / n_v) * (math.pi * 0.5)
        v_uv = iv / n_v
        ring = []
        for iu in range(n_u):
            ang = (iu / n_u) * 2.0 * math.pi
            u_uv = iu / n_u
            cphi = math.cos(phi)
            px = 0.36 + 0.355 * cphi * math.cos(ang)
            py = 0.01 + 0.48 * cphi * math.sin(ang)
            pz = 0.50 * math.sin(phi)
            ring.append((bm_g.verts.new((px, py, pz)), u_uv, v_uv))
        dome_rings.append(ring)

    top_pole = bm_g.verts.new((0.36, 0.01, 0.505))
    for iv in range(n_v - 1):
        r0 = dome_rings[iv]
        r1 = dome_rings[iv + 1]
        for iu in range(n_u):
            iun = (iu + 1) % n_u
            v00, u00, w00 = r0[iu]
            v10, u10, w10 = r1[iu]
            v11, u11, w11 = r1[iun]
            v01, u01, w01 = r0[iun]
            u01_uv = 1.0 if iun == 0 else u01
            u11_uv = 1.0 if iun == 0 else u11
            f = bm_g.faces.new((v00, v01, v11, v10))
            for lp, uv in zip(f.loops, [(u00, w00), (u01_uv, w01), (u11_uv, w11), (u10, w10)]):
                lp[uv_g].uv = uv
    for iu in range(n_u):
        iun = (iu + 1) % n_u
        ft = bm_g.faces.new((dome_rings[-2][iu][0], dome_rings[-2][iun][0], top_pole))
        for lp in ft.loops:
            lp[uv_g].uv = (0.5, 0.98)

    bmesh.ops.recalc_face_normals(bm_g, faces=bm_g.faces)
    g_mesh = bpy.data.meshes.new("Canopy_Glass_Mesh")
    bm_g.to_mesh(g_mesh)
    bm_g.free()
    g_mesh.materials.append(mat_glass)
    g_obj = link_obj(bpy.data.objects.new("Canopy_Glass", g_mesh), pivot)
    set_smooth(g_obj)
    return pivot


def build_exhaust_and_antenna(mat_purple, mat_metal, mat_dark, mat_interior, mat_ink, parent):
    """Twin angled exhaust chimneys + kinked S-curve antenna behind cockpit arch."""
    for name, loc, rot in (
        ("Exhaust_Left", (-0.11, 0.49, 0.99), (0.34, -0.16, 0.0)),
        ("Exhaust_Right", (0.11, 0.55, 0.96), (0.34, 0.16, 0.0)),
    ):
        ex = make_empty(name, loc, parent)
        ex.rotation_euler = rot

        bpy.ops.mesh.primitive_cylinder_add(vertices=18, radius=0.072, depth=0.032, location=(0, 0, 0))
        flange = bpy.context.active_object
        flange.name = f"{name}_Flange"
        flange.data.materials.append(mat_purple)
        flange.parent = ex
        set_smooth(flange)

        bpy.ops.mesh.primitive_cone_add(vertices=18, radius1=0.052, radius2=0.062, depth=0.20, location=(0, 0, 0.10))
        pipe = bpy.context.active_object
        pipe.name = f"{name}_Pipe"
        pipe.data.materials.append(mat_metal)
        pipe.parent = ex
        set_smooth(pipe)
        add_comic_outline(pipe, mat_ink, thickness=0.011)

        bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.044, depth=0.045, location=(0, 0, 0.19))
        bore = bpy.context.active_object
        bore.name = f"{name}_Bore"
        bore.data.materials.append(mat_interior)
        bore.parent = ex

    # Curved Springy Radio Antenna Pivot sitting cleanly atop dorsal ridge at (-0.09, 0.34, 0.98)
    ant_piv = make_empty("Antenna_Pivot", (-0.09, 0.34, 0.98), parent)
    bpy.ops.mesh.primitive_cylinder_add(vertices=12, radius=0.025, depth=0.035, location=(0, 0, 0.018))
    ant_base = bpy.context.active_object
    ant_base.name = "Antenna_Base"
    ant_base.data.materials.append(mat_dark)
    ant_base.parent = ant_piv

    # Kinked curve matching screenshot antenna
    curve_data = bpy.data.curves.new("Antenna_Curve", type="CURVE")
    curve_data.dimensions = "3D"
    curve_data.bevel_depth = 0.011
    curve_data.bevel_resolution = 3
    spline = curve_data.splines.new("POLY")
    pts = [(0.0, 0.0, 0.03), (-0.03, 0.02, 0.11), (0.035, 0.04, 0.18), (0.0, 0.05, 0.27)]
    spline.points.add(len(pts) - 1)
    for idx, p in enumerate(pts):
        spline.points[idx].co = (*p, 1.0)
    ant_stem = link_obj(bpy.data.objects.new("Antenna_Stem", curve_data), ant_piv)
    ant_stem.data.materials.append(mat_metal)
    bpy.context.view_layer.objects.active = ant_stem
    bpy.ops.object.convert(target="MESH")
    set_smooth(ant_stem)

    bpy.ops.mesh.primitive_uv_sphere_add(segments=14, ring_count=10, radius=0.032, location=(0.0, 0.05, 0.28))
    ball = bpy.context.active_object
    ball.name = "Antenna_Ball"
    ball.data.materials.append(mat_purple)
    ball.parent = ant_piv
    set_smooth(ball)
    add_comic_outline(ball, mat_ink, thickness=0.009)
    return ant_piv


def build_turbine_and_flame(mat_purple, mat_dark, mat_metal, mat_lav, mat_interior, mat_ink, parent):
    """Rear open-duct turbine housing + 10-blade spinning fan + Flame_Anchor."""
    # Hollow cylindrical metal cowl shroud (end_fill_type='NOTHING' so blades inside are visible!)
    bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=0.295, depth=0.18, end_fill_type="NOTHING", location=(0, 0.96, 0.44))
    cowl = bpy.context.active_object
    cowl.name = "Turbine_Cowl"
    cowl.rotation_euler = (math.pi / 2, 0, 0)
    sol = cowl.modifiers.new("Solidify", "SOLIDIFY")
    sol.thickness = 0.032
    bpy.ops.object.modifier_apply(modifier=sol.name)
    cowl.data.materials.append(mat_metal)
    cowl.parent = parent
    set_smooth(cowl)
    add_comic_outline(cowl, mat_ink, thickness=0.014)

    # Outer dark purple nozzle lip ring
    bpy.ops.mesh.primitive_torus_add(major_segments=32, minor_segments=12, major_radius=0.285, minor_radius=0.036, location=(0, 1.04, 0.44))
    lip = bpy.context.active_object
    lip.name = "Turbine_Lip"
    lip.rotation_euler = (math.pi / 2, 0, 0)
    lip.data.materials.append(mat_dark)
    lip.parent = parent
    set_smooth(lip)

    # Dark backplate recessed cleanly in FRONT of fan blades (Y_B = 0.89)
    bpy.ops.mesh.primitive_cylinder_add(vertices=28, radius=0.265, depth=0.04, location=(0, 0.89, 0.44))
    backp = bpy.context.active_object
    backp.name = "Turbine_Backplate"
    backp.rotation_euler = (math.pi / 2, 0, 0)
    backp.data.materials.append(mat_interior)
    backp.parent = parent

    # Spinning Turbine_Fan Empty at Blender (0, 0.99, 0.44) -> Three.js (0, 0.44, -0.99)
    fan = make_empty("Turbine_Fan", (0.0, 0.99, 0.44), parent)
    bpy.ops.mesh.primitive_cone_add(vertices=18, radius1=0.088, radius2=0.012, depth=0.14, location=(0, 0, 0))
    hub = bpy.context.active_object
    hub.name = "Turbine_Hub"
    hub.data.materials.append(mat_purple)
    hub.parent = fan
    hub.location = (0.0, 0.045, 0.0)
    hub.rotation_euler = (-math.pi / 2, 0, 0)
    set_smooth(hub)

    n_blades = 10
    for b in range(n_blades):
        ang = (b / n_blades) * 2.0 * math.pi
        bx = math.cos(ang) * 0.15
        bz = math.sin(ang) * 0.15
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
        bl = bpy.context.active_object
        bl.name = f"Turbine_Blade_{b}"
        bl.scale = (0.19, 0.020, 0.064)
        bpy.ops.object.transform_apply(scale=True)
        bl.data.materials.append(mat_lav)
        bl.parent = fan
        bl.location = (bx, 0.01, bz)
        eul_local = Matrix.Rotation(-ang, 3, "Y") @ Matrix.Rotation(0.45, 3, "X")
        bl.rotation_euler = eul_local.to_euler()
        add_comic_outline(bl, mat_ink, thickness=0.005)

    # Flame_Anchor at rear exhaust outlet
    make_empty("Flame_Anchor", (0.0, 1.06, 0.44), parent)
    return fan


def render_previews(canopy_pivot):
    """Open canopy briefly and render front-3/4 and rear-3/4 EEVEE preview PNGs."""
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 860
    scene.render.film_transparent = False

    # Twilight background matching screenshot
    world = bpy.data.worlds.new("PreviewWorld")
    scene.world = world
    world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = (0.48, 0.44, 0.72, 1.0)
        bg.inputs["Strength"].default_value = 1.45

    # Bright studio sun + fill + rim lighting matching game brightness
    sun_data = bpy.data.lights.new("KeySun", type="SUN")
    sun_data.energy = 2.6
    sun_data.color = (1.0, 0.98, 0.95)
    sun = link_obj(bpy.data.objects.new("KeySun", sun_data))
    sun.rotation_euler = (0.55, 0.35, -0.7)

    for lname, lloc, energy, color in (
        ("FillLight", (2.6, -2.5, 2.2), 160.0, (0.85, 0.96, 1.0)),
        ("RimLight", (-1.5, 3.2, 2.5), 140.0, (0.76, 0.65, 1.0)),
    ):
        ldata = bpy.data.lights.new(lname, type="POINT")
        ldata.energy = energy
        ldata.color = color
        lobj = link_obj(bpy.data.objects.new(lname, ldata))
        lobj.location = lloc

    # Swing canopy wide open just like prop_crashed_ship.png (viewed from +X side!)
    canopy_pivot.rotation_euler = (0.0, -1.18, 0.0)

    cam_data = bpy.data.cameras.new("PreviewCam")
    cam_data.lens = 40.0
    cam = link_obj(bpy.data.objects.new("PreviewCam", cam_data))
    scene.camera = cam

    def aim_and_render(cam_pos, target, out_path):
        cam.location = cam_pos
        direction = Vector(target) - Vector(cam_pos)
        cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = out_path
        bpy.ops.render.render(write_still=True)

    # +X front-3/4 angle matches exact prop_crashed_ship.png silhouette!
    aim_and_render((2.45, -1.85, 1.38), (-0.05, 0.0, 0.56), PREVIEW_FRONT)
    aim_and_render((2.15, 2.25, 1.45), (0.0, 0.15, 0.50), PREVIEW_REAR)

    # Restore closed canopy resting pose for WebAR export!
    canopy_pivot.rotation_euler = (0.0, 0.0, 0.0)


def main():
    reset_scene()

    ship_root = make_empty("SpaceChico_Ship_Root", (0, 0, 0))

    mat_hull = make_textured_mat("Mat_Ship_Hull", "ship_hull_albedo.png", "ship_hull_emissive.png", 1.25, 0.42, 0.05)
    mat_wing = make_textured_mat("Mat_Ship_Wing", "ship_wing_albedo.png", "ship_wing_emissive.png", 1.25, 0.40, 0.05)
    mat_purple = make_solid_mat("Mat_Ship_Purple", (0.21, 0.06, 0.65, 1.0), roughness=0.38, metallic=0.10)
    mat_dark = make_solid_mat("Mat_Ship_DarkPurple", (0.05, 0.02, 0.18, 1.0), roughness=0.55, metallic=0.15)
    mat_lav = make_solid_mat("Mat_Ship_Lav", (0.62, 0.54, 0.88, 1.0), roughness=0.44, metallic=0.10)
    mat_metal = make_solid_mat("Mat_Ship_Metal", (0.22, 0.22, 0.32, 1.0), roughness=0.36, metallic=0.52)
    mat_seat = make_solid_mat("Mat_Ship_Seat", (0.24, 0.23, 0.34, 1.0), roughness=0.68, metallic=0.06)
    mat_console = make_solid_mat("Mat_Ship_Console", (0.20, 0.24, 0.38, 1.0), roughness=0.55, metallic=0.12)
    mat_interior = make_solid_mat("Mat_Ship_Interior", (0.018, 0.011, 0.05, 1.0), roughness=0.85, metallic=0.05)
    mat_copper = make_solid_mat("Mat_Ship_Copper", (0.48, 0.09, 0.13, 1.0), roughness=0.28, metallic=0.15)
    mat_dash_alarm = make_solid_mat("Mat_Dash_Alarm", (0.04, 0.90, 1.0, 1.0), roughness=0.2, emission_rgba=(0.04, 0.90, 1.0, 1.0), emission_strength=1.2)
    mat_canopy_rim = make_solid_mat("Mat_Canopy_Rim", (0.12, 0.22, 0.30, 1.0), roughness=0.34, metallic=0.35)
    mat_glass = make_canopy_glass_mat()
    mat_ink = make_ink_outline_mat()

    build_fuselage_with_cockpit(mat_hull, mat_interior, mat_ink, ship_root)
    build_cockpit_collar(mat_purple, mat_ink, ship_root)
    build_delta_wing(-1, mat_wing, mat_ink, ship_root)
    build_delta_wing(1, mat_wing, mat_ink, ship_root)
    build_cheek_intake(-1, mat_purple, mat_interior, mat_metal, mat_ink, ship_root)
    build_cheek_intake(1, mat_purple, mat_interior, mat_metal, mat_ink, ship_root)
    build_cockpit_interior(mat_seat, mat_console, mat_metal, mat_copper, mat_dash_alarm, mat_ink, ship_root)
    canopy_pivot = build_canopy(mat_canopy_rim, mat_glass, mat_metal, mat_ink, ship_root)
    build_exhaust_and_antenna(mat_purple, mat_metal, mat_dark, mat_interior, mat_ink, ship_root)
    build_turbine_and_flame(mat_purple, mat_dark, mat_metal, mat_lav, mat_interior, mat_ink, ship_root)

    # Render front + rear previews before removing lights/cameras for clean GLB export
    render_previews(canopy_pivot)

    # Remove preview lights, world, camera so GLB only holds the clean ship hierarchy
    for obj in list(bpy.data.objects):
        if obj.type in {"CAMERA", "LIGHT"}:
            bpy.data.objects.remove(obj, do_unlink=True)

    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=BLEND_OUT)

    bpy.ops.export_scene.gltf(
        filepath=GLB_OUT,
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_materials="EXPORT",
        export_texcoords=True,
        export_image_format="AUTO",
        use_visible=True,
    )
    print(f"Exported BLEND ({os.path.getsize(BLEND_OUT)} bytes) & GLB ({os.path.getsize(GLB_OUT)} bytes)")


if __name__ == "__main__":
    main()
