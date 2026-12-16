"""MuJoCo SO-101 simulation. UI units are mm and degrees, model units SI."""

from collections import deque
from pathlib import Path

import mujoco as mj
import numpy as np

from motion import PERIOD, plan

ROOT = Path(__file__).resolve().parent
HOME = [300, 0, 155, 45, 0, 35]
LIMITS = np.array(
    [[-100, 450], [-400, 400], [20, 450], [-60, 110], [-155, 160], [0, 95]]
)
SCALE = 0.12  # metres per radian, for weighting pitch in the task Jacobian


def load_model():
    spec = mj.MjSpec.from_file(str(ROOT / "model/so101.xml"))
    spec.worldbody.add_geom(
        name="table",
        type=mj.mjtGeom.mjGEOM_PLANE,
        size=[1, 1, 0.01],
        group=0,
        rgba=[0.78, 0.82, 0.85, 1],
    )
    cube = spec.worldbody.add_body(name="cube", pos=[0.225, 0, 0.0151])
    cube.add_freejoint()
    cube.add_geom(
        name="block",
        type=mj.mjtGeom.mjGEOM_BOX,
        size=[0.015] * 3,
        rgba=[0.08, 0.56, 0.85, 1],
        mass=0.028,
        group=1,
        condim=6,
        friction=[2, 0.008, 0.001],
        solref=[0.01, 1],
        priority=2,
    )
    spec.worldbody.add_geom(
        name="zone",
        type=mj.mjtGeom.mjGEOM_CYLINDER,
        size=[0.034, 0.0001, 0],
        pos=[0.225, 0.066, 0.0001],
        rgba=[0.2, 0.72, 0.45, 1],
        group=1,
        contype=0,
        conaffinity=0,
    )
    eye = np.array([0.46, -0.52, 0.42])
    z = eye - np.array([0.15, 0, 0.125])
    z /= np.linalg.norm(z)
    x = np.cross([0, 0, 1], z)
    x /= np.linalg.norm(x)
    quat = np.empty(4)
    mj.mju_mat2Quat(quat, np.column_stack((x, np.cross(z, x), z)).flatten())
    spec.worldbody.add_camera(name="front", pos=eye, quat=quat, fovy=38)
    spec.worldbody.add_light(
        pos=[0.25, -0.3, 0.85], dir=[0, 0.3, -1], diffuse=[0.65, 0.65, 0.65]
    )
    spec.visual.quality.offsamples = 1
    return spec.compile()


class Arm:
    def __init__(self, model):
        self.m = model
        self.data = mj.MjData(model)
        self.ik = mj.MjData(model)
        self.site = model.site("gripperframe").id
        self.bounds = np.stack(
            (
                np.maximum(model.jnt_range[:6, 0], model.actuator_ctrlrange[:, 0]),
                np.minimum(model.jnt_range[:6, 1], model.actuator_ctrlrange[:, 1]),
            )
        )
        self.reset()

    def reset(self):
        mj.mj_resetData(self.m, self.data)
        self.goal = np.array([0, -0.5, 0.3, 0.9, 0, 0.6])
        self.paused = False
        self.path = deque()
        self.duration = 0
        self.wait = 0
        self.lifted = False
        self.command(HOME)
        if not self.reachable:
            raise RuntimeError("Invalid home pose")
        self.data.ctrl[:] = self.data.qpos[:6] = self.goal
        mj.mj_forward(self.m, self.data)

    def solve(self, target, seed=None):
        """Use a separate MjData so failed searches never move the simulation."""
        d, m = self.ik, self.m
        xyz = target[:3] / 1000
        pitch, roll, jaw = np.deg2rad(target[3:])
        jac = np.empty((3, m.nv))
        # On this arm the three parallel pitch hinges sum to down-positive tilt.
        # Wrist roll is prescribed before solving since the tool site is off-axis.
        pan = -np.arctan2(xyz[1], xyz[0] - 0.0388353)
        seeds = [
            self.goal[:4] if seed is None else seed[:4],
            [pan, -0.5, 0.3, 0.9],
            [pan, 0.5, -1.45, 0.6],
        ]
        for initial in seeds:
            q = d.qpos[:6]
            q[:4] = np.clip(initial, *self.bounds[:, :4])
            q[4:] = roll, jaw
            d.qpos[6:9] = [
                1,
                1,
                1,
            ]  # object contact is evaluated during physics, not IK
            for _ in range(60):
                mj.mj_forward(m, d)
                err = xyz - d.site_xpos[self.site]
                tilt = pitch - q[1:4].sum()
                if np.linalg.norm(err) < 0.00005 and abs(tilt) < 0.0005:
                    if not any(
                        c.dist < -0.0001 and self.m.geom("block").id not in c.geom
                        for c in d.contact
                    ):
                        return q.copy()
                    break
                mj.mj_jacSite(m, d, jac, None, self.site)
                j = np.vstack((jac[:, :4], [0, SCALE, SCALE, SCALE]))
                delta = j.T @ np.linalg.solve(
                    j @ j.T + 0.006**2 * np.eye(4), np.r_[err, SCALE * tilt]
                )
                step = delta / max(1.0, np.max(np.abs(delta)) / 0.24)
                next_q = np.clip(q[:4] + step, *self.bounds[:, :4])
                if np.max(np.abs(next_q - q[:4])) < 1e-7:
                    break
                q[:4] = next_q
        return None

    @staticmethod
    def validate(values):
        if (
            not isinstance(values, list)
            or len(values) != 6
            or any(type(x) not in (int, float) for x in values)
        ):
            raise ValueError("Expected six numbers")
        target = np.array(values, dtype=float)
        if (
            not np.isfinite(target).all()
            or (target < LIMITS[:, 0]).any()
            or (target > LIMITS[:, 1]).any()
        ):
            raise ValueError("Target outside slider limits")
        return target

    def play(self, points, speed=100, acceleration=400, arc=0):
        if self.path or self.wait or np.max(np.abs(self.data.ctrl - self.goal)) > 0.005:
            raise ValueError("请等待到达起点")
        self.path = plan(self, points, speed, acceleration, arc)
        self.duration = len(self.path)

    def stop(self):
        self.path.clear()
        self.wait = 0
        self.duration = 0

    def command(self, values):
        target = self.validate(values)
        self.stop()
        solution = self.solve(target)
        self.target = target
        self.reachable = solution is not None
        if self.reachable:
            self.goal = solution

    def advance(self, steps, on_step=None):
        if self.paused or steps == 0:
            return
        d, m = self.data, self.m
        # Coordinated rate-limited servo commands. Never teleport qpos on a move.
        for _ in range(steps):
            if self.path and not self.wait:
                self.target, self.goal = self.path.popleft()
                self.wait = round(PERIOD / m.opt.timestep)
            if self.wait:
                self.wait -= 1
            diff = self.goal - d.ctrl
            d.ctrl[:] += diff / max(1.0, np.max(np.abs(diff)) / (2.1 * m.opt.timestep))
            if on_step:
                on_step(self)
            mj.mj_step(m, d)
            self.lifted |= bool(d.qpos[8] > 0.04)
        mj.mj_forward(m, d)

    def state(self):
        d = self.data
        pos = d.site_xpos[self.site] * 1000
        block = d.qpos[6:9] * 1000
        placed = bool(
            self.lifted
            and np.linalg.norm(block[:2] - [225, 66]) < 12
            and block[2] < 17
            and np.linalg.norm(d.qvel[6:9]) < 0.015
            and d.qpos[5] > 0.3
        )
        return {
            "placed": placed,
            "lifted": self.lifted,
            "actual": pos.tolist(),
            "motion": {
                "total": self.duration,
                "left": len(self.path),
                "active": bool(self.wait or self.path),
            },
            "error": float(np.linalg.norm(pos - self.target[:3])),
            "angles": np.rad2deg(d.qpos[:6]).tolist(),
            "target": self.target.tolist(),
            "reachable": self.reachable,
            "paused": self.paused,
            "time": d.time,
            "contact": any(
                set(c.geom) != {self.m.geom("table").id, self.m.geom("block").id}
                for c in d.contact
            ),
            "cube": (d.qpos[6:9] * 1000).tolist(),
            "bodies": np.c_[d.xpos, d.xquat].tolist(),
        }
