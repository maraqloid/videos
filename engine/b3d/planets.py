"""Procedural photoreal space scenes (planets with real textures, starfield, old brass telescope) for Blender (bpy).
Usage: python3 planets.py <shot> <frames> <outdir>
Shots:
  neptune   - Neptune close-up, slow rotation and push-in, blue atmospheric rim
  crescent  - Neptune back-lit as a crescent, slow drift
  jupiter   - Jupiter with the four Galilean moons in a line and a faint blue dot (Neptune) beside them
  dot       - camera flies past Jupiter towards the faint dot, which grows into Neptune
  telescope - old brass refracting telescope on a wooden tripod under a starry night sky
  pullback  - camera pulls away from Neptune until it is a tiny dot in black space
Textures: engine/assets/planets (Solar System Scope, CC BY 4.0). Renders f_0001.png ... at 540x960, 24 fps."""
import bpy, math, random, sys, time, os
from mathutils import Vector

SHOT, FRAMES, OUT = sys.argv[1], int(sys.argv[2]), sys.argv[3]
HERE = os.path.dirname(os.path.abspath(__file__))
TEX = os.path.join(HERE, "..", "assets", "planets")
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
random.seed(7)
LAST = max(2, FRAMES)


def lin(obj):
    ad = obj.animation_data
    if ad and ad.action and hasattr(ad.action, "fcurves"):
        for fc in ad.action.fcurves:
            for k in fc.keyframe_points:
                k.interpolation = 'LINEAR'


def planet(name, tex, radius, loc, spin_deg=20.0, tilt=0.0, rim=None, rim_k=1.0):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=64, radius=radius, location=loc)
    o = bpy.context.object; o.name = name
    bpy.ops.object.shade_smooth()
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    img = nt.nodes.new("ShaderNodeTexImage"); img.image = bpy.data.images.load(os.path.join(TEX, tex))
    nt.links.new(img.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.9
    b.inputs["Specular IOR Level"].default_value = 0.1
    o.data.materials.append(m)
    o.rotation_euler = (math.radians(tilt), 0, 0)
    o.keyframe_insert("rotation_euler", frame=1)
    o.rotation_euler = (math.radians(tilt), 0, math.radians(spin_deg * FRAMES / 72.0))
    o.keyframe_insert("rotation_euler", frame=LAST)
    lin(o)
    if rim:  # thin atmospheric shell: emission strongest at the limb, transparent at centre
        bpy.ops.mesh.primitive_uv_sphere_add(segments=96, ring_count=48, radius=radius * 1.025, location=loc)
        s = bpy.context.object; bpy.ops.object.shade_smooth()
        a = bpy.data.materials.new(name + "_atm"); a.use_nodes = True; an = a.node_tree
        for n in list(an.nodes):
            if n.type != 'OUTPUT_MATERIAL': an.nodes.remove(n)
        out = [n for n in an.nodes if n.type == 'OUTPUT_MATERIAL'][0]
        lw = an.nodes.new("ShaderNodeLayerWeight"); lw.inputs["Blend"].default_value = 0.35
        pw = an.nodes.new("ShaderNodeMath"); pw.operation = 'POWER'; pw.inputs[1].default_value = 3.5
        an.links.new(lw.outputs["Facing"], pw.inputs[0])
        em = an.nodes.new("ShaderNodeEmission"); em.inputs["Color"].default_value = (*rim, 1); em.inputs["Strength"].default_value = 0.5 * rim_k
        tr = an.nodes.new("ShaderNodeBsdfTransparent")
        mx = an.nodes.new("ShaderNodeMixShader")
        an.links.new(pw.outputs[0], mx.inputs[0]); an.links.new(tr.outputs[0], mx.inputs[1]); an.links.new(em.outputs[0], mx.inputs[2])
        an.links.new(mx.outputs[0], out.inputs["Surface"])
        a.blend_method = 'BLEND' if hasattr(a, "blend_method") else None
        s.data.materials.append(a)
        s.visible_shadow = False
    return o


def plain_sphere(radius, loc, color, rough=0.95):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=radius, location=loc)
    o = bpy.context.object; bpy.ops.object.shade_smooth()
    m = bpy.data.materials.new("moon"); m.use_nodes = True; b = m.node_tree.nodes["Principled BSDF"]
    nt = m.node_tree; nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 6
    rp = nt.nodes.new("ShaderNodeValToRGB")
    rp.color_ramp.elements[0].color = (*[c * 0.6 for c in color], 1); rp.color_ramp.elements[1].color = (*color, 1)
    nt.links.new(nz.outputs["Fac"], rp.inputs["Fac"]); nt.links.new(rp.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = rough
    o.data.materials.append(m)
    return o


def mat(name, color, metal=0.0, rough=0.5, aniso=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = rough
    if aniso: b.inputs["Anisotropic"].default_value = aniso
    return m


def wood_mat():
    m = mat("wood", (0.25, 0.12, 0.05), 0, 0.45); nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    wv = nt.nodes.new("ShaderNodeTexWave"); wv.inputs["Scale"].default_value = 3; wv.inputs["Distortion"].default_value = 6
    wv.bands_direction = 'Z'
    rp = nt.nodes.new("ShaderNodeValToRGB")
    rp.color_ramp.elements[0].color = (0.12, 0.05, 0.02, 1); rp.color_ramp.elements[1].color = (0.32, 0.16, 0.07, 1)
    nt.links.new(wv.outputs["Fac"], rp.inputs["Fac"]); nt.links.new(rp.outputs["Color"], b.inputs["Base Color"])
    return m


# ---------- world: black space with a dense starfield and a faint milky band ----------
w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True; wn = w.node_tree
bg = wn.nodes["Background"]
tc = wn.nodes.new("ShaderNodeTexCoord")
vor = wn.nodes.new("ShaderNodeTexVoronoi"); vor.inputs["Scale"].default_value = 260
vor.feature = 'F1'
wn.links.new(tc.outputs["Generated"], vor.inputs["Vector"])
sr = wn.nodes.new("ShaderNodeValToRGB")
sr.color_ramp.elements[0].position = 0.0; sr.color_ramp.elements[0].color = (1, 1, 1, 1)
sr.color_ramp.elements[1].position = 0.06; sr.color_ramp.elements[1].color = (0, 0, 0, 1)
wn.links.new(vor.outputs["Distance"], sr.inputs["Fac"])
# vary star brightness by cell colour
sep = wn.nodes.new("ShaderNodeSeparateColor"); wn.links.new(vor.outputs["Color"], sep.inputs["Color"])
pw = wn.nodes.new("ShaderNodeMath"); pw.operation = 'POWER'; pw.inputs[1].default_value = 3.0
wn.links.new(sep.outputs[0], pw.inputs[0])
mul = wn.nodes.new("ShaderNodeMixRGB"); mul.blend_type = 'MULTIPLY'; mul.inputs["Fac"].default_value = 1
wn.links.new(sr.outputs["Color"], mul.inputs[1]); wn.links.new(pw.outputs[0], mul.inputs[2])
nz = wn.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 2.5; nz.inputs["Detail"].default_value = 8
wn.links.new(tc.outputs["Generated"], nz.inputs["Vector"])
nr = wn.nodes.new("ShaderNodeValToRGB")
nr.color_ramp.elements[0].position = 0.5; nr.color_ramp.elements[0].color = (0, 0, 0, 1)
nr.color_ramp.elements[1].position = 0.85; nr.color_ramp.elements[1].color = (0.0015, 0.0018, 0.003, 1)
wn.links.new(nz.outputs["Fac"], nr.inputs["Fac"])
add = wn.nodes.new("ShaderNodeMixRGB"); add.blend_type = 'ADD'; add.inputs["Fac"].default_value = 1
wn.links.new(mul.outputs["Color"], add.inputs[1]); wn.links.new(nr.outputs["Color"], add.inputs[2])
star_k = 6.0 if SHOT != "telescope" else 9.0
bg.inputs["Strength"].default_value = star_k
wn.links.new(add.outputs["Color"], bg.inputs["Color"])
# world must not light the scene (stars only visible to camera)
lp = wn.nodes.new("ShaderNodeLightPath"); mixs = wn.nodes.new("ShaderNodeMixShader"); dark = wn.nodes.new("ShaderNodeBackground")
amb = (0.0008, 0.001, 0.002) if SHOT != "telescope" else (0.01, 0.014, 0.03)
dark.inputs["Color"].default_value = (*amb, 1)
wn.links.new(lp.outputs["Is Camera Ray"], mixs.inputs[0]); wn.links.new(dark.outputs[0], mixs.inputs[1]); wn.links.new(bg.outputs[0], mixs.inputs[2])
wn.links.new(mixs.outputs[0], wn.nodes["World Output"].inputs["Surface"])


def sun(direction, energy, color=(1.0, 0.97, 0.92)):
    bpy.ops.object.light_add(type='SUN')
    l = bpy.context.object; l.data.energy = energy; l.data.color = color; l.data.angle = math.radians(0.6)
    l.rotation_euler = (-Vector(direction)).to_track_quat('-Z', 'Y').to_euler()
    return l


# ---------- camera ----------
bpy.ops.object.camera_add(); cam = bpy.context.object; sc.camera = cam
bpy.ops.object.empty_add(location=(0, 0, 0)); tgt = bpy.context.object
trk = cam.constraints.new('TRACK_TO'); trk.target = tgt; trk.track_axis = 'TRACK_NEGATIVE_Z'; trk.up_axis = 'UP_Y'
cam.data.clip_end = 5000


def cam_path(a, b, ta=(0, 0, 0), tb=None, lens=50):
    cam.data.lens = lens
    for fr, p, t in ((1, a, ta), (LAST, b, tb or ta)):
        cam.location = p; cam.keyframe_insert("location", frame=fr)
        tgt.location = t; tgt.keyframe_insert("location", frame=fr)
    for o in (cam, tgt):
        ad = o.animation_data
        if ad and ad.action and hasattr(ad.action, "fcurves"):
            for fc in ad.action.fcurves:
                for k in fc.keyframe_points:
                    k.interpolation = 'BEZIER'; k.easing = 'EASE_IN_OUT'


NEP_RIM = (0.35, 0.6, 1.0)
if SHOT == "neptune":
    planet("Neptune", "neptune.jpg", 1.0, (0, 0, 0), spin_deg=18, tilt=28, rim=NEP_RIM)
    sun((-0.8, -0.9, 0.35), 4.5)
    cam_path((0.8, -6.2, 0.6), (0.5, -4.6, 0.4), (0.1, 0, 0), (0.05, 0, 0), lens=50)
elif SHOT == "crescent":
    planet("Neptune", "neptune.jpg", 1.0, (0, 0, 0), spin_deg=14, tilt=28, rim=NEP_RIM, rim_k=1.6)
    sun((-1.0, 1.35, 0.25), 6.0)
    cam_path((-0.8, -4.2, 0.9), (0.4, -4.0, 0.6), (0, 0, 0), lens=50)
elif SHOT in ("jupiter", "dot"):
    planet("Jupiter", "jupiter.jpg", 1.0, (0, 0, 0), spin_deg=30, tilt=3)
    # Galilean moons roughly in the equatorial plane, in a line as Galileo drew them
    for x, r, col in ((-1.9, 0.075, (0.85, 0.7, 0.35)), (-1.4, 0.065, (0.8, 0.78, 0.72)),
                      (1.7, 0.11, (0.6, 0.58, 0.55)), (2.6, 0.1, (0.42, 0.38, 0.34))):
        plain_sphere(r, (x, 0.0, x * 0.035), col)
    # Neptune: real distance would be ~30x further; far behind so it reads as a faint dot
    nep = planet("Neptune", "neptune.jpg", 1.0, (40, 160, 8), spin_deg=8, tilt=28, rim=NEP_RIM)
    sun((-0.85, -0.45, 0.1), 4.0)
    if SHOT == "jupiter":
        cam_path((-0.3, -9.5, 0.6), (0.2, -9.0, 0.5), (0.4, 0, 0.3), (0.4, 0, 0.3), lens=30)
    else:
        cam_path((3.0, -7.5, 1.6), (38.9, 155.6, 7.7), (6.0, 25, 1.5), (40, 160, 8), lens=40)
elif SHOT == "telescope":
    brass = mat("brass", (0.85, 0.6, 0.28), 1.0, 0.28, aniso=0.4)
    leather = mat("leather", (0.18, 0.07, 0.03), 0.0, 0.55)
    wood = wood_mat()
    tilt = math.radians(52)
    axis = Vector((0, math.cos(tilt), math.sin(tilt)))
    base = Vector((0, 0, 1.45))

    def tube(r0, r1, L, t0, m, verts=64):
        bpy.ops.mesh.primitive_cone_add(vertices=verts, radius1=r0, radius2=r1, depth=L)
        o = bpy.context.object; bpy.ops.object.shade_smooth()
        o.location = base + axis * (t0 + L / 2)
        o.rotation_euler = axis.to_track_quat('Z', 'Y').to_euler()
        o.data.materials.append(m)
        return o
    tube(0.09, 0.075, 1.3, -0.25, leather)          # main tube (leather covered, like Galileo's)
    tube(0.105, 0.105, 0.12, 0.95, brass)           # objective cell
    tube(0.098, 0.098, 0.05, -0.28, brass)          # back ring
    tube(0.06, 0.05, 0.35, -0.6, brass)             # draw tube
    tube(0.035, 0.035, 0.08, -0.68, brass)          # eyepiece
    for t in (0.15, 0.55):
        tube(0.094, 0.094, 0.03, t, brass)
    # mount + tripod
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.09, location=base); bpy.context.object.data.materials.append(brass)
    for k in range(3):
        a = math.radians(90 + k * 120)
        foot = Vector((0.75 * math.cos(a), 0.75 * math.sin(a), 0))
        top = base - Vector((0, 0, 0.05))
        d = top - foot; L = d.length
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.03, depth=L)
        o = bpy.context.object; o.location = (top + foot) / 2
        o.rotation_euler = d.to_track_quat('Z', 'Y').to_euler(); o.data.materials.append(wood)
    # ground: dark grassy hill
    bpy.ops.mesh.primitive_plane_add(size=60, location=(0, 0, 0))
    g = bpy.context.object; gm = mat("ground", (0.01, 0.015, 0.01), 0, 0.9); g.data.materials.append(gm)
    # moonlight + warm lantern rim
    sun((0.6, -0.5, 0.45), 0.9, (0.6, 0.7, 1.0))
    bpy.ops.object.light_add(type='POINT', location=(-0.9, -0.9, 0.9))
    l = bpy.context.object; l.data.energy = 90; l.data.color = (1.0, 0.6, 0.3); l.data.shadow_soft_size = 0.2
    cam_path((2.4, -3.4, 0.9), (1.8, -3.1, 0.8), (0, 0.3, 1.65), (0, 0.45, 1.85), lens=38)
elif SHOT == "pullback":
    planet("Neptune", "neptune.jpg", 1.0, (0, 0, 0), spin_deg=10, tilt=28, rim=NEP_RIM)
    sun((-0.8, -0.9, 0.3), 4.5)
    cam_path((0.5, -5.0, 0.5), (6, -140, 20), (0, 0, 0), lens=50)
elif SHOT in ("ceres", "spot", "belt", "rocks", "cerespull"):
    # Ceres: dark grey cratered dwarf planet (albedo ~0.09) with Occator's bright salt spots; asteroid belt rocks
    def ceres_body(radius, loc):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=160, ring_count=80, radius=radius, location=loc)
        o = bpy.context.object; o.name = "Ceres"; bpy.ops.object.shade_smooth()
        m = bpy.data.materials.new("ceres"); m.use_nodes = True; nt = m.node_tree; b = nt.nodes["Principled BSDF"]
        tco = nt.nodes.new("ShaderNodeTexCoord")
        h_sum = None
        for sc_, k in ((4.0, 1.0), (9.0, 0.55), (22.0, 0.3), (55.0, 0.15)):
            v = nt.nodes.new("ShaderNodeTexVoronoi"); v.inputs["Scale"].default_value = sc_
            v.inputs["Randomness"].default_value = 1.0
            nt.links.new(tco.outputs["Object"], v.inputs["Vector"])
            r = nt.nodes.new("ShaderNodeFloatCurve")
            c = r.mapping.curves[0]
            c.points[0].location = (0.0, 0.0); c.points[1].location = (1.0, 0.5)
            c.points.new(0.32, 0.18); c.points.new(0.40, 0.62); c.points.new(0.5, 0.5)
            r.mapping.update()
            nt.links.new(v.outputs["Distance"], r.inputs["Value"])
            mk = nt.nodes.new("ShaderNodeMath"); mk.operation = 'MULTIPLY'; mk.inputs[1].default_value = k
            nt.links.new(r.outputs["Value"], mk.inputs[0])
            if h_sum is None:
                h_sum = mk
            else:
                ad = nt.nodes.new("ShaderNodeMath"); ad.operation = 'ADD'
                nt.links.new(h_sum.outputs[0], ad.inputs[0]); nt.links.new(mk.outputs[0], ad.inputs[1]); h_sum = ad
        nzb = nt.nodes.new("ShaderNodeTexNoise"); nzb.inputs["Scale"].default_value = 30; nzb.inputs["Detail"].default_value = 10
        nt.links.new(tco.outputs["Object"], nzb.inputs["Vector"])
        ad2 = nt.nodes.new("ShaderNodeMath"); ad2.operation = 'MULTIPLY_ADD'; ad2.inputs[1].default_value = 0.25
        nt.links.new(nzb.outputs["Fac"], ad2.inputs[0]); nt.links.new(h_sum.outputs[0], ad2.inputs[2])
        bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.9; bump.inputs["Distance"].default_value = 0.04
        nt.links.new(ad2.outputs[0], bump.inputs["Height"]); nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
        # albedo: grey with subtle mottling + two bright spots (Occator crater, ~20 N)
        nzc = nt.nodes.new("ShaderNodeTexNoise"); nzc.inputs["Scale"].default_value = 3; nzc.inputs["Detail"].default_value = 6
        nt.links.new(tco.outputs["Object"], nzc.inputs["Vector"])
        rp = nt.nodes.new("ShaderNodeValToRGB")
        rp.color_ramp.elements[0].color = (0.10, 0.10, 0.105, 1); rp.color_ramp.elements[1].color = (0.22, 0.215, 0.21, 1)
        nt.links.new(nzc.outputs["Fac"], rp.inputs["Fac"])
        col = rp
        for sp, rad in ((Vector((0.55, -0.78, 0.30)), 0.045), (Vector((0.62, -0.74, 0.27)), 0.025)):
            sp = sp.normalized()
            dist = nt.nodes.new("ShaderNodeVectorMath"); dist.operation = 'DISTANCE'
            dist.inputs[1].default_value = sp * radius
            nt.links.new(tco.outputs["Object"], dist.inputs[0])
            ramp = nt.nodes.new("ShaderNodeMapRange"); ramp.inputs["From Min"].default_value = rad * radius
            ramp.inputs["From Max"].default_value = rad * radius * 0.35
            nt.links.new(dist.outputs["Value"], ramp.inputs["Value"])
            mx = nt.nodes.new("ShaderNodeMixRGB"); mx.inputs["Color2"].default_value = (0.9, 0.9, 0.92, 1)
            nt.links.new(ramp.outputs["Result"], mx.inputs["Fac"]); nt.links.new(col.outputs["Color"], mx.inputs["Color1"])
            col = mx
        nt.links.new(col.outputs["Color"], b.inputs["Base Color"])
        b.inputs["Roughness"].default_value = 0.95; b.inputs["Specular IOR Level"].default_value = 0.05
        o.data.materials.append(m)
        o.rotation_euler = (math.radians(4), 0, math.radians(-15))
        o.keyframe_insert("rotation_euler", frame=1)
        o.rotation_euler = (math.radians(4), 0, math.radians(-15 + 16 * FRAMES / 72.0))
        o.keyframe_insert("rotation_euler", frame=LAST); lin(o)
        return o

    def rock_meshes(n=4):
        meshes = []
        for i in range(n):
            bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=4, radius=1.0)
            o = bpy.context.object
            o.scale = (1.0, 0.6 + 0.3 * random.random(), 0.45 + 0.35 * random.random())
            t = bpy.data.textures.new(f"rt{i}", 'VORONOI'); t.noise_scale = 0.5 + 0.3 * random.random()
            d = o.modifiers.new("d", 'DISPLACE'); d.texture = t; d.strength = 0.35
            t2 = bpy.data.textures.new(f"rn{i}", 'CLOUDS'); t2.noise_scale = 0.25
            d2 = o.modifiers.new("d2", 'DISPLACE'); d2.texture = t2; d2.strength = 0.12
            bpy.ops.object.convert(target='MESH'); bpy.ops.object.transform_apply(scale=True)
            bpy.ops.object.shade_smooth()
            rm = mat(f"rock{i}", (0.16 + 0.05 * random.random(), 0.14, 0.12), 0, 0.92)
            o.data.materials.append(rm)
            meshes.append(o.data)
            bpy.data.objects.remove(o)
        return meshes

    def belt(count, box, rmin, rmax):
        ms = rock_meshes()
        for i in range(count):
            ob = bpy.data.objects.new(f"rock{i}", random.choice(ms)); sc.collection.objects.link(ob)
            ob.location = (random.uniform(*box[0]), random.uniform(*box[1]), random.gauss(0, box[2]))
            s_ = rmin * (rmax / rmin) ** (random.random() ** 2.2)
            ob.scale = (s_, s_, s_)
            ob.rotation_euler = (random.uniform(0, 6.3), random.uniform(0, 6.3), random.uniform(0, 6.3))
            ob.keyframe_insert("rotation_euler", frame=1)
            ob.rotation_euler.z += random.uniform(-0.6, 0.6); ob.keyframe_insert("rotation_euler", frame=LAST); lin(ob)

    if SHOT == "ceres":
        ceres_body(1.0, (0, 0, 0))
        sun((-0.9, -0.75, 0.3), 5.0)
        cam_path((0.9, -5.6, 0.5), (0.6, -3.9, 0.35), (0.1, 0, 0.05), (0.05, 0, 0.05), lens=50)
    elif SHOT == "spot":
        # a tiny moving point among the stars that slowly grows into Ceres
        ceres_body(1.0, (0, 0, 0))
        sun((-0.9, -0.6, 0.3), 5.5)
        cam_path((6, -120, 10), (1.6, -14, 1.2), (0, 0, 0), (0, 0, 0), lens=70)
    elif SHOT == "belt":
        # inside the asteroid belt, Jupiter glowing far behind
        planet("Jupiter", "jupiter.jpg", 9.0, (-30, 140, 6), spin_deg=20, tilt=3)
        belt(420, ((-40, 40), (-10, 90), 2.0), 0.08, 1.4)
        sun((-0.7, -0.6, 0.25), 4.5)
        cam_path((3, -16, 1.5), (0.5, -4, 0.8), (-6, 60, 2), (-12, 80, 3), lens=32)
    elif SHOT == "rocks":
        belt(380, ((-25, 25), (-5, 70), 1.6), 0.08, 1.6)
        sun((-0.8, -0.3, 0.35), 5.0)
        cam_path((-2, -12, 1.0), (1.5, 10, 0.4), (0, 30, 0), (2, 50, 0), lens=28)
    else:  # cerespull: start on Ceres, pull back to reveal the belt around it
        ceres_body(1.0, (0, 0, 0))
        belt(360, ((-45, 45), (-20, 80), 2.5), 0.04, 0.35)
        sun((-0.9, -0.75, 0.3), 5.0)
        cam_path((0.6, -4.2, 0.4), (10, -60, 12), (0, 0, 0), (0, 5, 0), lens=45)
sc.frame_start, sc.frame_end = 1, FRAMES

sc.render.engine = 'CYCLES'; sc.cycles.device = 'CPU'
sc.cycles.samples = int(os.environ.get("MQ_B3D_SAMPLES", "16")); sc.cycles.use_denoising = True
sc.cycles.use_adaptive_sampling = True; sc.cycles.max_bounces = 3
sc.render.resolution_x, sc.render.resolution_y = 1080, 1920
sc.render.resolution_percentage = int(os.environ.get("MQ_B3D_RES", "50"))
sc.render.fps = 24
sc.view_settings.view_transform = 'AgX'; sc.view_settings.look = 'AgX - Medium High Contrast'
sc.render.use_persistent_data = True
sc.render.image_settings.file_format = 'PNG'
sc.render.filepath = os.path.join(OUT, "f_")
if len(sys.argv) > 4 and sys.argv[4] == "still":  # quick test: render only the middle frame
    sc.frame_set(max(1, FRAMES // 2)); sc.render.filepath = os.path.join(OUT, "still.png")
    bpy.ops.render.render(write_still=True)
    print("B3D_STILL", SHOT); sys.exit(0)
t = time.time(); bpy.ops.render.render(animation=True)
print("B3D_DONE", SHOT, FRAMES, round(time.time() - t, 1), "s")
