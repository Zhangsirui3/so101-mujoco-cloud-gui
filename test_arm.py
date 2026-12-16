import io
import unittest
import zipfile

import numpy as np
from aiohttp.test_utils import AioHTTPTestCase

from arm import HOME, Arm, load_model
from server import create_app


class PhysicsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_model()

    def setUp(self):
        self.arm = Arm(self.model)

    def test_tracking(self):
        for target in (
            HOME,
            [320, 60, 180, 35, 20, 45],
            [280, -120, 105, 55, 0, 20],
            [240, 100, 230, 25, 0, 45],
            [350, 0, 100, 45, 0, 35],
        ):
            with self.subTest(target=target):
                a = self.arm
                before = a.data.qpos.copy()
                a.command(target)
                np.testing.assert_array_equal(before, a.data.qpos)
                self.assertTrue(a.reachable)
                self.assertTrue(
                    (a.goal >= a.bounds[0]).all() and (a.goal <= a.bounds[1]).all()
                )
                a.advance(300)
                state = a.state()
                self.assertLess(state["error"], 0.5)
                self.assertFalse(state["contact"])
                angles = state["angles"]
                np.testing.assert_allclose(
                    [sum(angles[1:4]), *angles[4:]], target[3:], atol=0.15
                )

    def test_invalid_input(self):
        for invalid in (
            [],
            None,
            [float("nan"), *HOME[1:]],
            [True] * 6,
            [0] * 6,
            HOME + [0],
        ):
            with self.assertRaises(ValueError):
                self.arm.command(invalid)

    def test_no_solution_holds_previous_command(self):
        a = self.arm
        before = a.goal.copy()
        a.command([450, 400, 400, 0, 0, 40])
        self.assertFalse(a.reachable)
        np.testing.assert_array_equal(before, a.goal)
        a.command(HOME)
        self.assertTrue(a.reachable)

    def test_pause_reset(self):
        a = self.arm
        a.paused = True
        a.command([320, 60, 180, 35, 20, 45])
        a.advance(100)
        self.assertEqual(a.data.time, 0)
        a.paused = False
        a.advance(100)
        self.assertAlmostEqual(a.data.time, 0.5)
        a.reset()
        self.assertEqual(a.state()["target"], HOME)
        self.assertEqual(a.data.time, 0)


class WebTests(AioHTTPTestCase):
    async def get_application(self):
        return create_app()

    async def test_source_download(self):
        response = await self.client.get("/source.zip")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.content_type, "application/zip")
        with zipfile.ZipFile(io.BytesIO(await response.read())) as archive:
            prefix = "so101-mujoco-cloud-gui/"
            names = set(archive.namelist())
            for file in (
                "README.md",
                "CLAUDE.md",
                ".devcontainer/devcontainer.json",
                ".vscode/tasks.json",
                "model/so101.xml",
                "static/app.js",
                "requirements.txt",
                "arm.py",
                "server.py",
            ):
                self.assertIn(prefix + file, names)
            for name in names:
                self.assertTrue(name.startswith(prefix))
                self.assertFalse({".git", ".venv", "upstream"} & set(name.split("/")))

    async def test_api(self):
        for body in (
            {"target": [123]},
            {"paused": "true"},
            {"target": [1e100] * 6},
            {"other": 1},
        ):
            self.assertEqual((await self.client.post("/api", json=body)).status, 400)
        self.assertEqual((await self.client.post("/api", data="{}")).status, 415)
        response = await self.client.post("/api", json={"paused": True})
        self.assertTrue((await response.json())["paused"])
        response = await self.client.post("/api", json={"reset": True})
        self.assertFalse((await response.json())["paused"])
        self.assertEqual((await self.client.get("/.git/config")).status, 404)
        self.assertEqual((await self.client.get("/scene")).status, 200)


if __name__ == "__main__":
    unittest.main()
