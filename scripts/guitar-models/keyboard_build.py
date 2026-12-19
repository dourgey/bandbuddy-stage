"""Blender keybed shared by the 61- and 73-key instruments."""

from pathlib import Path
import sys
import bpy
import numpy as np
import shapes as s
from geometry import Surface, box, plate, skin
from synth_keys import RANGES, BLACK, PITCH, PIVOT, key_x

here = Path(__file__).resolve().parent


def export_keyboard(model):
    LOW, HIGH = RANGES[model]
    # Each key is its own glTF node. Store its origin on the balance rail.
    key_materials = {}
    for midi in range(LOW, HIGH + 1):
        x = key_x(midi, model)
        black = midi % 12 in BLACK
        material = Surface(
            "Key" + str(midi), (23, 24, 28) if black else (238, 236, 224), 0.26 if black else 0.22
        )
        if black:
            rings = [
                (-8, 12.3, 96, -56),
                (6, 12, 96, -56),
                (11, 10.8, 91, -53.5),
                (11.8, 10.4, 90, -53),
                (12, 9.5, 89, -52.5),
            ]
            loops = [np.c_[s.rounded(x, y, w, h, 1.5, n=5), np.full(20, z)] for z, w, h, y in rings]
            skin(material, loops)
            material.add(loops[-1], [range(20)], False)
            material.add(loops[0], [range(19, -1, -1)], False)
        else:
            left = x - PITCH / 2 + 0.51
            r = x + PITCH / 2 - 0.51
            a = key_x(midi - 1, model) + 6.94 if midi > LOW and (midi - 1) % 12 in BLACK else left
            b = key_x(midi + 1, model) - 6.94 if midi < HIGH and (midi + 1) % 12 in BLACK else r
            # Only cut a shoulder where an accidental actually fits.
            outline = [
                (left, -157.8),
                (left + 0.38, -158.64),
                (left + 1.3, -159),
                (r - 1.3, -159),
                (r - 0.38, -158.64),
                (r, -157.8),
            ]
            if b != r:
                outline.extend([(r, -106), (b, -106)])
            outline.extend([(b, -8.8), (a, -8.8)])
            if a != left:
                outline.extend([(a, -106), (left, -106)])
            plate(material, np.array(outline), -17, 0, 0.74)
            box(material, x, -156, -23, PITCH - 1.25, 4, 6, 0.68)
        material.verts = [(u - x, v - PIVOT, z) for u, v, z in material.verts]
        material.realize()
        obj = bpy.data.objects[material.mat.name]
        obj.location = (x, PIVOT, 0)
        obj.data.materials[0] = key_materials.setdefault(black, material.mat)

    for black, mat in key_materials.items():
        mat.name = "Ebony keys" if black else "Ivory keys"
    out = here.parents[1] / "site/guitar/models" / (model + ".glb")
    bpy.ops.export_scene.gltf(
        filepath=str(out),
        export_format="GLB",
        export_animations=False,
        export_yup=False,
        export_image_format="JPEG",
        export_jpeg_quality=94,
    )
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 0.001
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1], compress=True)
    print("Synth GLB", out.stat().st_size)
