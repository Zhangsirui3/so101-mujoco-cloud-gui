"""Opt-in, loopback-only SO-101 jog bridge. No hardware access by default."""

import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np
from aiohttp import web

if sys.platform.startswith("linux"):
    os.environ.setdefault("MUJOCO_GL", "egl")
from recording import NAMES, follower


class Bridge:
    def __init__(self, robot=None):
        self.robot = robot
        self.position = None
        self.last = -1.0
        self.fault = False

    def read(self, arm):
        if self.robot:
            observation = self.robot.get_observation()
            self.position = np.array([float(observation[k]) for k in NAMES])
        elif self.position is None:
            self.position = follower(arm.data.qpos, arm.m)
        return self.position.copy()

    def step(self, arm, expected):
        if self.fault:
            raise ValueError("连接异常，请检查后重新启动桥接")
        if (
            not isinstance(expected, list)
            or len(expected) != 6
            or any(type(x) not in (int, float) for x in expected)
        ):
            raise ValueError("缺少目标确认")
        if (
            not arm.reachable
            or arm.paused
            or arm.path
            or arm.wait
            or arm.state()["contact"]
            or np.max(np.abs(arm.goal - arm.data.qpos[:6])) > 0.01
        ):
            raise ValueError("请等待仿真稳定，确认无碰撞后再单步")
        if not np.allclose(expected, arm.target, rtol=0, atol=0.001):
            raise ValueError("目标已更改，请重新确认")
        goal = follower(arm.goal, arm.m)
        now = time.monotonic()
        if now - self.last < 0.25:
            raise ValueError("请放慢单步操作")
        self.last = now
        measured = self.read(arm)
        delta = goal - measured
        if not np.all(np.isfinite(delta)) or np.max(np.abs(delta)) > 15:
            raise ValueError("任一关节偏差超过 15 或读数异常，请先手动对齐仿真与真机")
        cmd = measured + delta / max(1.0, float(np.max(np.abs(delta))))
        lo, hi = (follower(v, arm.m) for v in arm.bounds)
        if (cmd < lo).any() or (cmd > hi).any():
            raise ValueError("目标超出模型范围")
        if self.robot:
            self.robot.send_action(dict(zip(NAMES, cmd.tolist(), strict=True)))
        else:
            self.position = cmd
        return cmd.tolist()

    def install(self, app, arm, port):
        @web.middleware
        async def local(request, handler):
            if request.host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
                raise web.HTTPForbidden()
            if (
                request.method == "POST"
                and request.headers.get("Origin") != "http://" + request.host
            ):
                raise web.HTTPForbidden()
            response = await handler(request)
            if not response.prepared:
                response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
            return response

        async def jog(request):
            if request.content_type != "application/json":
                raise web.HTTPUnsupportedMediaType()
            try:
                data = await request.json()
                if data == {"read": True}:
                    return web.json_response({"position": self.read(arm).tolist()})
                if not isinstance(data, dict) or set(data) != {"step"}:
                    raise ValueError("无效指令")
                command = self.step(arm, data["step"])
                return web.json_response(
                    {"command": command, "position": self.read(arm).tolist()}
                )
            except (ValueError, OverflowError) as exc:
                raise web.HTTPConflict(text=str(exc)) from exc
            except Exception as exc:
                self.fault = True
                raise web.HTTPServiceUnavailable(
                    text="读取或发送失败，已锁定单步操作"
                ) from exc

        app.middlewares.append(local)
        app.router.add_post("/jog", jog)


def main():
    from server import ROOT, create_app

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--serial")
    parser.add_argument("--id")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    robot = None
    if args.live:
        if not args.serial or not args.id:
            parser.error(
                "Specify --serial and --id for the previously calibrated follower"
            )
        from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

        robot = SO101Follower(
            SO101FollowerConfig(
                port=args.serial, id=args.id, use_degrees=True, max_relative_target=1.0
            )
        )
        if not robot.calibration or not Path(robot.calibration_fpath).is_file():
            parser.error("Run lerobot-calibrate for this device ID first")
        if (
            input(
                "Check arm support, clear workspace and power cut-off. Type LIVE to connect: "
            )
            != "LIVE"
        ):
            return
    try:
        if robot:
            robot.connect(calibrate=False)
            if not robot.is_calibrated:
                raise RuntimeError("Device calibration mismatch")
        web.run_app(
            create_app(ROOT / "recordings", Bridge(robot), args.port),
            host="127.0.0.1",
            port=args.port,
            access_log=None,
        )
    finally:
        if robot and robot.is_connected:
            robot.disconnect()


if __name__ == "__main__":
    main()
