"""Procedural photoreal-ish CPU / circuit-board scene for Blender (bpy).
Usage: python3 chip.py <shot> <frames> <outdir> [hdri_dir]
Shots: flyin, reveal, die, pulses, pullback
Renders PNG frames f_0001.png ... at 540x960 (upscaled later by the engine), 24 fps."""
import bpy, math, random, sys, time, os
from mathutils import Vector

SHOT, FRAMES, OUT = sys.argv[1], int(sys.argv[2]), sys.argv[3]
HDRI = os.path.join(sys.argv[4] if len(sys.argv) > 4 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "hdr"), "studio.exr")
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
random.seed(3)


def mat(name, color, metal=0.0, rough=0.5, aniso=0.0, coat=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = rough
    if aniso: b.inputs["Anisotropic"].default_value = aniso
    if coat: b.inputs["Coat Weight"].default_value = coat
    return m


def box(name, size, loc, m, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object; o.name = name; o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    if bevel:
        md = o.modifiers.new("b", "BEVEL"); md.width = bevel; md.segments = 3
    o.data.materials.append(m)
    return o


def pulse_material(name, base, glow, strength, speed, frames):
    """Trace material: copper under green mask + cyan light pulses travelling along each trace (local X)."""
    m = mat(name, base, 0.2, 0.25); nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    if strength <= 0: return m
    tc = nt.nodes.new("ShaderNodeTexCoord")
    wave = nt.nodes.new("ShaderNodeTexWave"); wave.wave_type = 'BANDS'; wave.bands_direction = 'X'
    wave.wave_profile = 'SAW'; wave.inputs["Scale"].default_value = 1.2; wave.inputs["Distortion"].default_value = 0
    nt.links.new(tc.outputs["Generated"], wave.inputs["Vector"])
    ph = wave.inputs["Phase Offset"]
    ph.default_value = 0; ph.keyframe_insert("default_value", frame=1)
    ph.default_value = -speed * frames / 24.0; ph.keyframe_insert("default_value", frame=max(2, frames))
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.82; ramp.color_ramp.elements[0].color = (0, 0, 0, 1)
    ramp.color_ramp.elements[1].position = 0.97; ramp.color_ramp.elements[1].color = (1, 1, 1, 1)
    nt.links.new(wave.outputs["Fac"], ramp.inputs["Fac"])
    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'; mul.inputs[1].default_value = strength
    nt.links.new(ramp.outputs["Color"], mul.inputs[0])
    b.inputs["Emission Color"].default_value = (*glow, 1)
    nt.links.new(mul.outputs[0], b.inputs["Emission Strength"])
    for fc in (m.node_tree.animation_data.action.fcurves if m.node_tree.animation_data and hasattr(m.node_tree.animation_data.action, "fcurves") else []):
        for k in fc.keyframe_points: k.interpolation = 'LINEAR'
    return m


glow_traces = {"pulses": 25.0, "reveal": 6.0, "pullback": 10.0, "die": 0.0, "flyin": 0.0}.get(SHOT, 0.0)

# ---------- board ----------
box("PCB", (14, 14, 0.16), (0, 0, -0.08), mat("pcb", (0.012, 0.05, 0.03), 0, 0.28, coat=0.3))
trace_m = pulse_material("trace", (0.03, 0.16, 0.07), (0.2, 0.8, 1.0), glow_traces, 1.6, FRAMES)
via_m = mat("via", (0.9, 0.75, 0.45), 1.0, 0.25)


def seg(p, q, w=0.035):
    d = q - p; L = d.length
    if L < 1e-3: return
    o = box("t", (L + w, w, 0.012), ((p + q) / 2).to_tuple(), trace_m)
    o.location.z = 0.006 + random.uniform(0, 0.0008)
    o.rotation_euler.z = math.atan2(d.y, d.x)


for i in range(18):
    for side in range(4):
        p0 = -1.15 + i * 2.3 / 17
        dirs = [(0, -1), (0, 1), (-1, 0), (1, 0)][side]
        start = Vector(([(p0, -1.45), (p0, 1.45), (-1.45, p0), (1.45, p0)][side]) + (0,))
        d = Vector(dirs + (0,))
        mid = start + d * random.uniform(0.3, 1.6)
        bend = (d * 0.7071 + Vector((abs(dirs[1]) * random.choice([-1, 1]), abs(dirs[0]) * random.choice([-1, 1]), 0)) * 0.7071)
        end = mid + bend * random.uniform(0.4, 1.4)
        fin = end + d * random.uniform(0.5, 3.0)
        seg(start, mid); seg(mid, end); seg(end, fin)
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.06, depth=0.02, location=(fin.x, fin.y, 0.01))
        bpy.context.object.data.materials.append(via_m)

# ---------- chip package ----------
box("Substrate", (2.6, 2.6, 0.12), (0, 0, 0.06), mat("sub", (0.03, 0.18, 0.08), 0, 0.4), 0.02)
gold = mat("gold", (1.0, 0.72, 0.3), 1.0, 0.18)
for i in range(18):
    for side in range(4):
        p = -1.15 + i * 2.3 / 17
        x, y = [(p, -1.36), (p, 1.36), (-1.36, p), (1.36, p)][side]
        sx, sy = (0.05, 0.14) if side < 2 else (0.14, 0.05)
        box(f"pad{i}{side}", (sx, sy, 0.02), (x, y, 0.01), gold)

# silicon die: real rectangular floorplan built as geometry (random binary partition into logic blocks),
# each block a different iridescent tint x fine standard-cell grid; gaps glow cyan from an emissive base plate.
fine_mats = []
for col in [(0.10, 0.06, 0.22), (0.05, 0.18, 0.24), (0.28, 0.10, 0.30), (0.07, 0.22, 0.14), (0.40, 0.30, 0.10), (0.06, 0.08, 0.20)]:
    m = mat("blk", col, 0.75, 0.15); nt = m.node_tree; bb = nt.nodes["Principled BSDF"]
    tc = nt.nodes.new("ShaderNodeTexCoord")
    fine = nt.nodes.new("ShaderNodeTexBrick"); fine.inputs["Scale"].default_value = random.choice([25, 40, 60])
    fine.inputs["Mortar Size"].default_value = 0.05
    fine.inputs["Color1"].default_value = (*col, 1); fine.inputs["Color2"].default_value = tuple(c * 0.75 for c in col) + (1,)
    fine.inputs["Mortar"].default_value = (0.02, 0.02, 0.03, 1)
    nt.links.new(tc.outputs["Object"], fine.inputs["Vector"]); nt.links.new(fine.outputs["Color"], bb.inputs["Base Color"])
    fine_mats.append(m)
glow_k = 5.0 if SHOT in ("die", "reveal") else 0.0
plate = mat("plate", (0.02, 0.05, 0.07), 0, 0.5)
pb = plate.node_tree.nodes["Principled BSDF"]; pb.inputs["Emission Color"].default_value = (0.25, 0.8, 1.0, 1); pb.inputs["Emission Strength"].default_value = glow_k
box("DiePlate", (1.32, 1.32, 0.02), (0, 0, 0.13), plate)
def split(x0, y0, x1, y1, depth):
    w_, h_ = x1 - x0, y1 - y0
    if depth == 0 or (depth < 3 and random.random() < 0.25) or min(w_, h_) < 0.12:
        g = 0.012
        o = box("blk", (w_ - g, h_ - g, 0.012 + random.uniform(0, 0.006)), ((x0 + x1) / 2, (y0 + y1) / 2, 0.146), random.choice(fine_mats))
        return
    if w_ > h_:
        c = x0 + w_ * random.uniform(0.3, 0.7); split(x0, y0, c, y1, depth - 1); split(c, y0, x1, y1, depth - 1)
    else:
        c = y0 + h_ * random.uniform(0.3, 0.7); split(x0, y0, x1, c, depth - 1); split(x0, c, x1, y1, depth - 1)
split(-0.65, -0.65, 0.65, 0.65, 6)
bpy.ops.object.mode_set(mode='OBJECT')

ihs = box("IHS", (2.1, 2.1, 0.14), (0, 0, 0.19), mat("ihs", (0.85, 0.86, 0.88), 1.0, 0.22, aniso=0.6), 0.04)
if SHOT == "reveal":  # heat spreader lifts off and tilts away, exposing the die
    ihs.keyframe_insert("location", frame=1); ihs.keyframe_insert("rotation_euler", frame=1)
    ihs.location = (0.6, 1.4, 2.6); ihs.rotation_euler = (0.5, -0.25, 0.3)
    k2 = max(2, int(FRAMES * 0.8))
    ihs.keyframe_insert("location", frame=k2); ihs.keyframe_insert("rotation_euler", frame=k2)
if SHOT in ("die",):
    ihs.hide_render = True

cer = mat("cer", (0.45, 0.32, 0.2), 0, 0.5); tin = mat("tin", (0.8, 0.8, 0.82), 1.0, 0.3)
for k in range(60):
    while True:
        x, y = random.uniform(-4.5, 4.5), random.uniform(-4.5, 4.5)
        if max(abs(x), abs(y)) > 1.8: break
    box(f"cap{k}", (0.28, 0.14, 0.12), (x, y, 0.06), cer, 0.01)
    for s in (-1, 1):
        box(f"end{k}{s}", (0.06, 0.15, 0.13), (x + s * 0.13, y, 0.065), tin, 0.01)

# ---------- world + lights ----------
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True; wn = w.node_tree
env = wn.nodes.new("ShaderNodeTexEnvironment"); env.image = bpy.data.images.load(HDRI)
bg = wn.nodes["Background"]; bg.inputs["Strength"].default_value = 0.08 if SHOT == "die" else 0.25
wn.links.new(env.outputs["Color"], bg.inputs["Color"])
lp = wn.nodes.new("ShaderNodeLightPath"); mixs = wn.nodes.new("ShaderNodeMixShader"); dark = wn.nodes.new("ShaderNodeBackground")
dark.inputs["Color"].default_value = (0.004, 0.006, 0.01, 1)
wn.links.new(lp.outputs["Is Camera Ray"], mixs.inputs[0]); wn.links.new(bg.outputs[0], mixs.inputs[1]); wn.links.new(dark.outputs[0], mixs.inputs[2])
wn.links.new(mixs.outputs[0], wn.nodes["World Output"].inputs["Surface"])


def area(loc, energy, color, size):
    bpy.ops.object.light_add(type='AREA', location=loc)
    l = bpy.context.object; l.data.energy = energy; l.data.color = color; l.data.size = size
    l.rotation_euler = (Vector((0, 0, 0)) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()


dim = {"pulses": 0.45, "die": 0.25}.get(SHOT, 1.0)
area((-4, -3, 5), 260 * dim, (1.0, 0.85, 0.7), 3)
area((5, 4, 2.5), 500 * dim, (0.4, 0.65, 1.0), 1.5)

# ---------- camera per shot ----------
bpy.ops.object.camera_add(); cam = bpy.context.object; sc.camera = cam
cam.data.dof.use_dof = True
bpy.ops.object.empty_add(location=(0, 0, 0.2)); tgt = bpy.context.object
cam.data.dof.focus_object = tgt
tr = cam.constraints.new('TRACK_TO'); tr.target = tgt; tr.track_axis = 'TRACK_NEGATIVE_Z'; tr.up_axis = 'UP_Y'


def cam_keys(a, b, ta=(0, 0, 0.2), tb=None, lens=40, f=2.0):
    cam.data.lens = lens; cam.data.dof.aperture_fstop = f
    for fr, (r, ang, z), t in ((1, a, ta), (max(2, FRAMES), b, tb or ta)):
        cam.location = (r * math.cos(ang), r * math.sin(ang), z); cam.keyframe_insert("location", frame=fr)
        tgt.location = t; tgt.keyframe_insert("location", frame=fr)


if SHOT == "flyin":
    cam_keys((9.5, -1.9, 5.5), (4.6, -1.45, 2.6))
elif SHOT == "reveal":
    cam_keys((5.2, -1.2, 3.6), (4.4, -1.05, 3.4), (0, 0, 0.15), (0, 0, 0.15), lens=45, f=2.8)
elif SHOT == "die":
    cam_keys((1.1, -1.9, 1.05), (0.75, -1.3, 0.75), (-0.15, 0.1, 0.14), (0.1, 0.05, 0.14), lens=60, f=1.4)
elif SHOT == "pulses":
    cam_keys((3.2, -0.55, 0.9), (2.7, -0.25, 0.75), (2.2, 0.3, 0.0), (1.9, 0.6, 0.0), lens=35, f=1.8)
elif SHOT == "pullback":
    cam_keys((4.0, -1.5, 4.5), (9.0, -1.6, 12.5), lens=40, f=4.0)
sc.frame_start, sc.frame_end = 1, FRAMES

sc.render.engine = 'CYCLES'; sc.cycles.device = 'CPU'
sc.cycles.samples = int(os.environ.get("MQ_B3D_SAMPLES", "12")); sc.cycles.use_denoising = True
sc.cycles.use_adaptive_sampling = True; sc.cycles.max_bounces = 4
sc.render.resolution_x, sc.render.resolution_y = 1080, 1920
sc.render.resolution_percentage = int(os.environ.get("MQ_B3D_RES", "50"))
sc.render.fps = 24
sc.view_settings.view_transform = 'AgX'; sc.view_settings.look = 'AgX - Medium High Contrast'
sc.render.use_persistent_data = True
sc.render.image_settings.file_format = 'PNG'
sc.render.filepath = os.path.join(OUT, "f_")
t = time.time(); bpy.ops.render.render(animation=True)
print("B3D_DONE", SHOT, FRAMES, round(time.time() - t, 1), "s")
