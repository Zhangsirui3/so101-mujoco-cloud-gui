"""Record fixed-rate simulation snapshots. Render images offline from exact poses."""

from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import mujoco as mj
import numpy as np

FPS = 10
MAX_FRAMES = 1200
NAMES = [
    "shoulder_pan.pos",
    "shoulder_lift.pos",
    "elbow_flex.pos",
    "wrist_flex.pos",
    "wrist_roll.pos",
    "gripper.pos",
]


def follower(q, model):
    """LeRobot SOFollower(use_degrees=True), including the 0..100 gripper."""
    out = np.rad2deg(q[:6])
    low, high = model.actuator_ctrlrange[5]
    out[5] = np.clip(100 * (q[5] - low) / (high - low), 0, 100)
    return out


@dataclass
class Episode:
    task: str
    frames: list = field(default_factory=list)
    uid: str = field(default_factory=lambda: uuid4().hex)


class Recorder:
    def __init__(self, root=None):
        self.root = Path(root) if root else None
        self.episodes = []
        self.current = None
        self.ticks = 0
        self.full = False
        if self.root and self.root.is_dir():
            for path in sorted(
                self.root.glob("*.npz"), key=lambda p: p.stat().st_mtime
            ):
                with np.load(path, allow_pickle=False) as saved:
                    self.episodes.append(
                        Episode(str(saved["task"]), list(saved["frames"]), path.stem)
                    )

    def count(self):
        return sum(len(e.frames) for e in self.episodes)

    def start(self, task):
        if (
            self.current
            or not isinstance(task, str)
            or not 1 <= len(task.strip()) <= 140
        ):
            raise ValueError("请输入任务描述，并先结束上一段录制")
        if self.count() >= MAX_FRAMES:
            raise ValueError("录制已满，请先下载并移除已有片段")
        self.full = False
        self.ticks = 0
        self.current = Episode(task.strip())

    def sample(self, arm):
        if self.current is None:
            return
        d, m = arm.data, arm.m
        if self.ticks % round(1 / (m.opt.timestep * FPS)) == 0:
            # mj_step leaves kinematics at the previous qpos. Recompute before capture.
            mj.mj_fwdPosition(m, d)
            self.current.frames.append(
                np.concatenate(
                    [
                        d.qpos.copy(),
                        follower(d.qpos, m),
                        follower(d.ctrl, m),
                        d.site_xpos[arm.site] * 1000,
                        arm.target.copy(),
                    ]
                )
            )
            if self.count() + len(self.current.frames) >= MAX_FRAMES:
                self.stop()
                self.full = True
        self.ticks += 1

    def stop(self):
        if self.current is None:
            raise ValueError("没有正在录制的片段")
        ep = self.current
        if ep.frames:
            if self.root:
                self.root.mkdir(parents=True, exist_ok=True)
                path = self.root / (ep.uid + ".npz")
                tmp = path.with_suffix(".tmp")
                with tmp.open("wb") as dest:
                    np.savez_compressed(dest, task=ep.task, frames=np.stack(ep.frames))
                tmp.replace(path)
            self.episodes.append(ep)
        self.current = None

    def remove(self, uid):
        for ep in self.episodes:
            if ep.uid == uid:
                if self.root:
                    (self.root / (ep.uid + ".npz")).unlink(missing_ok=True)
                self.episodes.remove(ep)
                self.full = False
                return
        raise ValueError("未找到片段")

    def state(self):
        return {
            "active": self.current is not None,
            "frames": len(self.current.frames) if self.current else 0,
            "full": self.full,
            "saved": self.count(),
            "fps": FPS,
            "limit": MAX_FRAMES,
            "episodes": [
                {"id": e.uid, "task": e.task, "frames": len(e.frames)}
                for e in self.episodes
            ],
        }


class Export:
    """One asynchronous, immutable snapshot per single-user server."""

    def __init__(self, root):
        self.root = root
        self.job = None
        self.status = {"phase": "idle"}
        self.result = None

    def restore(self, recorder):
        # Only offer exports matching the current recording set after a restart.
        import json
        import zipfile

        path = self.root / "so101-dataset.zip"
        if not path.is_file() or not recorder.episodes:
            return
        try:
            with zipfile.ZipFile(path) as z:
                saved = json.loads(z.read("meta/simulation.json"))
                if saved.get("episodes") != [e.uid for e in recorder.episodes]:
                    return
                self.result = path
                self.status = {"phase": "ready", "total": recorder.count()}
        except (KeyError, ValueError, OSError, zipfile.BadZipFile):
            return

    async def run(self, episodes, cameras, depth):
        import asyncio
        import logging

        def progress(n):
            self.status["done"] = n

        try:
            from dataset import pack

            self.root.mkdir(parents=True, exist_ok=True)
            dest = self.root / "so101-dataset.zip"
            tmp = self.root / "export.part"
            await asyncio.to_thread(pack, episodes, cameras, tmp, depth, progress)
            tmp.replace(dest)
            self.result = dest
            self.status["phase"] = "ready"
        except Exception:
            logging.getLogger(__name__).exception("Dataset export")
            self.status["phase"] = "failed"

    def start(self, recorder, cameras, depth):
        import asyncio

        if (
            self.busy
            or recorder.current
            or not recorder.episodes
            or not isinstance(depth, bool)
        ):
            raise ValueError("请先结束录制，至少保存一个片段，等待当前导出完成")
        self.status = {"phase": "rendering", "done": 0, "total": recorder.count()}
        self.job = asyncio.create_task(
            self.run(list(recorder.episodes), cameras, depth)
        )

    @property
    def busy(self):
        return self.job is not None and not self.job.done()
