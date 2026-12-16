"""Headless cameras. Render a copy of qpos so exports cannot disturb live physics."""

import io
import os
import sys
from concurrent.futures import ThreadPoolExecutor

if sys.platform.startswith("linux"):
    os.environ.setdefault("MUJOCO_GL", "egl")

import mujoco as mj
import numpy as np
from PIL import Image

WIDTH, HEIGHT = 256, 192
VIEWS = ("front", "wrist_cam")


def encode(pixels, fmt="PNG"):
    out = io.BytesIO()
    Image.fromarray(pixels).save(out, fmt, compress_level=2)
    return out.getvalue()


class Cameras:
    """OpenGL contexts must remain on their owner thread."""

    def __init__(self, model):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.model = model
        self.renderer = None
        self.data = mj.MjData(model)
        self.options = mj.MjvOption()
        self.options.geomgroup[:] = [1, 1, 1, 0, 0, 0]
        self.options.sitegroup[:] = 0
        self.options.flags[mj.mjtVisFlag.mjVIS_TRANSPARENT] = 0

    def capture(self, qpos, view, depth=False):
        return self.pool.submit(self._capture, qpos.copy(), view, depth)

    def _capture(self, qpos, view, depth):
        if self.renderer is None:
            self.renderer = mj.Renderer(self.model, HEIGHT, WIDTH)
        self.data.qpos[:] = qpos
        mj.mj_forward(self.model, self.data)
        r = self.renderer
        if depth:
            r.enable_depth_rendering()
        else:
            r.disable_depth_rendering()
        r.update_scene(self.data, view, scene_option=self.options)
        r.scene.flags[mj.mjtRndFlag.mjRND_SHADOW] = 0
        pixels = r.render()
        if depth:
            return np.clip(np.rint(pixels * 1000), 0, 65535).astype(np.uint16)
        return pixels

    def close(self):
        if self.renderer:
            self.pool.submit(self.renderer.close).result()
        self.pool.shutdown()
