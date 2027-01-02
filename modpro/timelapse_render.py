# Mako Mesh — Timelapse: the pictures become an MP4 (runs in a Blender of its own, in the background)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""blender --background --python timelapse_render.py -- job.json"""
import json
import os
import sys

FPS = 24


def main(path):
    import bpy
    with open(path, encoding="utf-8") as f:
        job = json.load(f)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    se = sc.sequence_editor_create()
    strips = getattr(se, "strips", None)
    if strips is None:
        strips = se.sequences
    size = []
    font = None
    ui = os.path.join(bpy.utils.system_resource('DATAFILES') or "", "fonts", "Inter.woff2")
    if os.path.isfile(ui):
        try:
            font = bpy.data.fonts.load(ui)
        except RuntimeError:
            pass

    def image(name, file, at, n):
        s = strips.new_image(name=name, filepath=file, channel=1, frame_start=at)
        s.frame_final_duration = n
        if not size:
            e = s.elements[0]
            size.extend((e.orig_width, e.orig_height))
        return s

    def text(t, at, n):
        try:
            s = strips.new_effect(name="t", type='TEXT', channel=2, frame_start=at, length=n)
        except TypeError:                               # before 5.0
            s = strips.new_effect(name="t", type='TEXT', channel=2, frame_start=at, frame_end=at + n)
        s.text = t
        if font is not None:
            s.font = font
        s.font_size = size[1] * 0.042
        s.location = (0.035, 0.05)
        for k, v in (("anchor_x", 'LEFT'), ("anchor_y", 'BOTTOM'), ("align_x", 'LEFT'), ("align_y", 'BOTTOM'), ("alignment_x", 'LEFT')):
            try:
                setattr(s, k, v)
            except (AttributeError, TypeError):
                pass
        s.use_shadow = True
        s.blend_type = 'ALPHA_OVER'

    x, run = 1.0, None                                  # the speed need not divide 24: places are rounded, never added up
    step = FPS / job["speed"]
    rows = job["rows"]
    for k, (i, name) in enumerate(rows):
        a, b = round(x), round(x + step)
        if k == len(rows) - 1:
            b = a + FPS
        image(f"p{i}", os.path.join(job["path"], f"{i:05d}.png"), a, max(b - a, 1))
        if job["names"]:
            if run and run[0] == name:
                run[2] = b
            else:
                if run and run[0]:
                    text(run[0], run[1], run[2] - run[1])
                run = [name, a, b]
        x = b if k == len(rows) - 1 else x + step
    if run and run[0]:
        text(run[0], run[1], run[2] - run[1])
    end = round(x)
    for k in range(job["spin"]):
        image(f"s{k}", os.path.join(job["path"], f"spin_{k:03d}.png"), end, 1)
        end += 1
    sc.frame_start, sc.frame_end = 1, max(end - 1, 1)
    r = sc.render
    r.fps, r.fps_base = FPS, 1.0
    r.resolution_x, r.resolution_y, r.resolution_percentage = size[0], size[1], 100
    sc.view_settings.view_transform = 'Standard'
    if hasattr(r.image_settings, "media_type"):
        r.image_settings.media_type = 'VIDEO'
    r.image_settings.file_format = 'FFMPEG'
    r.ffmpeg.format = 'MPEG4'
    r.ffmpeg.codec = 'H264'
    r.ffmpeg.constant_rate_factor = 'HIGH'
    r.ffmpeg.gopsize = 24
    r.ffmpeg.audio_codec = 'NONE'
    r.filepath = job["out"]
    r.use_file_extension = False
    total = sc.frame_end

    def said(scene, *_a):
        if scene.frame_current % 6 == 0:
            with open(job["say"], "w", encoding="utf-8") as f:
                f.write(f"{scene.frame_current / total:.3f}")
    bpy.app.handlers.render_post.append(said)
    bpy.ops.render.render(animation=True)
    if not os.path.isfile(job["out"]):
        raise RuntimeError("no video was written")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1])
