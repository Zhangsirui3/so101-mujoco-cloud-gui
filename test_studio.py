import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from aiohttp.test_utils import AioHTTPTestCase
from PIL import Image

from arm import HOME, Arm, load_model
from bridge import Bridge
from dataset import pack
from motion import PERIOD, PICK_PLACE, segment
from recording import Recorder, follower
from server import create_app


class MotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_model()

    def setUp(self):
        self.arm = Arm(self.model)

    def test_line_and_arc(self):
        start = np.array(HOME, dtype=float)
        end = start + [0, 100, 0, 0, 0, 0]
        for arc in (0, 20):
            path = np.array([start, *segment(start, end, arc, 100, 400)])
            np.testing.assert_allclose(path[-1], end)
            self.assertAlmostEqual(path[:, 2].max(), 155 + arc, delta=0.05)
            vel = np.diff(path[:, :3], axis=0) / PERIOD
            self.assertLessEqual(np.linalg.norm(vel, axis=1).max(), 100)
            self.assertLessEqual(
                np.linalg.norm(np.diff(vel, axis=0) / PERIOD, axis=1).max(), 400
            )

    def test_reject_entire_bad_path(self):
        a = self.arm
        with self.assertRaises(ValueError):
            a.play([[320, 60, 180, 35, 20, 45], [450, 400, 400, 0, 0, 40]])
        self.assertFalse(a.path)
        np.testing.assert_allclose(a.target, HOME)

    def test_pick_place(self):
        a = self.arm
        a.play(PICK_PLACE)
        a.advance(1640)
        self.assertTrue(a.state()["placed"])
        np.testing.assert_allclose(a.state()["cube"], [225, 66, 15], atol=2)
        a.reset()
        self.assertFalse(a.state()["lifted"])
        self.assertEqual(a.m.njnt, 7)
        self.assertEqual(a.m.neq, 0)

    def test_pause_sample_and_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = Recorder(tmp)
            rec.start("Test episode")
            self.arm.advance(21, rec.sample)
            self.arm.paused = True
            self.arm.advance(99, rec.sample)
            rec.stop()
            rec = Recorder(tmp)
            self.assertEqual(rec.count(), 2)
            np.testing.assert_allclose(
                rec.episodes[0].frames[0][19:25], follower(self.arm.goal, self.model)
            )
            rec.remove(rec.episodes[0].uid)
            self.assertEqual(Recorder(tmp).count(), 0)

    def test_dry_run_step(self):
        a = self.arm
        b = Bridge()
        initial = b.read(a)
        a.command([300, 4, 155, 45, 0, 38])
        a.advance(200)
        with self.assertRaises(ValueError):
            b.step(a, HOME)
        step = b.step(a, a.target.tolist())
        self.assertAlmostEqual(np.max(np.abs(step - initial)), 1)
        with self.assertRaises(ValueError):
            b.step(a, a.target.tolist())

    def test_follower_mismatch(self):
        a = self.arm
        b = Bridge()
        b.read(a)
        b.position[0] += 20
        with self.assertRaises(ValueError):
            b.step(a, HOME)
        np.testing.assert_allclose(b.position[0], np.rad2deg(a.data.qpos[0]) + 20)


class TestImages:
    """Synthetic RGB and depth for fast tests without a working GL driver."""

    @staticmethod
    def capture(qpos, view, depth=False):
        from concurrent.futures import Future

        future = Future()
        future.set_result(
            np.full((192, 256), 1250, np.uint16)
            if depth
            else np.full((192, 256, 3), 64, np.uint8)
        )
        return future


class FormatTests(unittest.TestCase):
    def test_multitask_episodes_and_depth(self):
        a = Arm(load_model())
        rec = Recorder()
        for task in ("lift", "place"):
            rec.start(task)
            a.advance(60, rec.sample)
            rec.stop()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out.zip"
            pack(rec.episodes, TestImages(), dest, True)
            with zipfile.ZipFile(dest) as z:
                info = json.loads(z.read("meta/info.json"))
                self.assertEqual(info["total_episodes"], 2)
                self.assertEqual(info["total_frames"], 6)
                with z.open("depth_mm/episode_000001/front/000002.png") as img:
                    self.assertEqual(Image.open(img).getpixel((0, 0)), 1250)
                with z.open("data/chunk-000/file-001.parquet") as f:
                    data = pq.read_table(f, use_threads=False)
                self.assertEqual(data["index"].to_pylist(), [3, 4, 5])
                self.assertEqual(data["task_index"].to_pylist(), [1, 1, 1])
                np.testing.assert_allclose(data["timestamp"].to_pylist(), [0, 0.1, 0.2])


class StudioAPI(AioHTTPTestCase):
    async def get_application(self):
        return create_app()

    async def test_recording_interlocks(self):
        self.assertEqual(
            (await self.client.post("/jog", json={"read": True})).status, 404
        )
        for cmd, status in [
            ({"export": False}, 400),
            ({"record": "cube"}, 200),
            ({"record": "again"}, 400),
            ({"reset": True}, 400),
            ({"finish": True}, 200),
            ({"capture_demo": True}, 200),
            ({"target": HOME}, 400),
            ({"finish": True}, 200),
            ({"reset": True}, 200),
        ]:
            result = await self.client.post("/api", json=cmd)
            self.assertEqual(result.status, status, cmd)
