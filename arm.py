"""MuJoCo SO-101 simulation. UI units are mm and degrees, model units SI."""

from pathlib import Path

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parent
HOME = [300, 0, 155, 45, 0, 35]
LIMITS = np.array(
    [[-100, 450], [-400, 400], [20, 450], [-60, 110], [-155, 160], [0, 95]]
)
SCALE = 0.12  # metres per radian, for weighting pitch in the task Jacobian


def load_model():
    spec = mj.MjSpec.from_file(str(ROOT / "model/so101.xml"))
    spec.worldbody.add_geom(
        name="table", type=mj.mjtGeom.mjGEOM_PLANE, size=[1, 1, 0.01], group=3
    )
    return spec.compile()


class Arm:
    def __init__(self, model):
        self.m = model
        self.data = mj.MjData(model)
        self.ik = mj.MjData(model)
        self.site = model.site("gripperframe").id
        self.bounds = np.stack(
            (
                np.maximum(model.jnt_range[:, 0], model.actuator_ctrlrange[:, 0]),
                np.minimum(model.jnt_range[:, 1], model.actuator_ctrlrange[:, 1]),
            )
        )
        self.reset()

    def reset(self):
        mj.mj_resetData(self.m, self.data)
        self.goal = np.array([0, -0.5, 0.3, 0.9, 0, 0.6])
        self.paused = False
        self.command(HOME)
        if not self.reachable:
            raise RuntimeError("Invalid home pose")
        self.data.ctrl[:] = self.data.qpos[:] = self.goal
        mj.mj_forward(self.m, self.data)

    def solve(self, target):
        """Use a separate MjData so failed searches never move the simulation."""
        d, m = self.ik, self.m
        xyz = target[:3] / 1000
        pitch, roll, jaw = np.deg2rad(target[3:])
        jac = np.empty((3, m.nv))
        # On this arm the three parallel pitch hinges sum to down-positive tilt.
        # Wrist roll is prescribed before solving since the tool site is off-axis.
        pan = -np.arctan2(xyz[1], xyz[0] - 0.0388353)
        seeds = [self.goal[:4], [pan, -0.5, 0.3, 0.9], [pan, 0.5, -1.45, 0.6]]
        for seed in seeds:
            q = d.qpos
            q[:4] = np.clip(seed, *self.bounds[:, :4])
            q[4:] = roll, jaw
            for _ in range(60):
                mj.mj_forward(m, d)
                err = xyz - d.site_xpos[self.site]
                tilt = pitch - q[1:4].sum()
                if np.linalg.norm(err) < 0.00005 and abs(tilt) < 0.0005:
                    if not any(c.dist < -0.0001 for c in d.contact):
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

    def command(self, values):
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
        solution = self.solve(target)
        self.target = target
        self.reachable = solution is not None
        if self.reachable:
            self.goal = solution

    def advance(self, steps):
        if self.paused or steps == 0:
            return
        d, m = self.data, self.m
        # Coordinated rate-limited servo commands. Never teleport qpos on a move.
        for _ in range(steps):
            diff = self.goal - d.ctrl
            d.ctrl[:] += diff / max(1.0, np.max(np.abs(diff)) / (2.1 * m.opt.timestep))
            mj.mj_step(m, d)
        mj.mj_forward(m, d)

    def state(self):
        d = self.data
        pos = d.site_xpos[self.site] * 1000
        return {
            "actual": pos.tolist(),
            "error": float(np.linalg.norm(pos - self.target[:3])),
            "angles": np.rad2deg(d.qpos).tolist(),
            "target": self.target.tolist(),
            "reachable": self.reachable,
            "paused": self.paused,
            "time": d.time,
            "contact": d.ncon > 0,
            "bodies": np.c_[d.xpos, d.xquat].tolist(),
        }
