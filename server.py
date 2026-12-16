"""Single-user, headless physics server with a same-origin browser client."""

import os
import sys

if sys.platform.startswith("linux"):
    os.environ.setdefault("MUJOCO_GL", "egl")

import argparse
import asyncio
import base64
import gzip
import io
import json
import struct
import time
import zipfile

import mujoco as mj
import numpy as np
from aiohttp import web

from arm import HOME, LIMITS, ROOT, Arm, load_model
from cameras import VIEWS, Cameras, encode
from motion import PICK_PLACE
from recording import MAX_FRAMES, Export, Recorder


def scene(model):
    """Send compiled, recentered mesh vertices and local transforms only once."""
    shapes, meshes, parts = [], {}, []
    for i in range(model.ngeom):
        g = model.geom(i)
        if g.group[0] not in (1, 2):
            continue
        kind = mj.mjtGeom(int(g.type[0])).name.removeprefix("mjGEOM_")
        index = int(g.dataid[0])
        if kind == "MESH" and index not in meshes:
            v, f = model.mesh_vertadr[index], model.mesh_faceadr[index]
            vertices = model.mesh_vert[v : v + model.mesh_vertnum[index]].astype("<f4")
            faces = model.mesh_face[f : f + model.mesh_facenum[index]].astype("<u4")
            meshes[index] = [vertices.size, faces.size]
            parts.extend([vertices.tobytes(), faces.tobytes()])
        mat = model.material(int(g.matid[0])) if g.matid[0] >= 0 else None
        shapes.append(
            {
                "body": int(g.bodyid[0]),
                "kind": kind,
                "id": index,
                "pos": g.pos.tolist(),
                "quat": g.quat.tolist(),
                "size": g.size.tolist(),
                "dark": bool(mat and mat.rgba[0] < 0.5),
                "object": g.name,
            }
        )
    meta = json.dumps(
        {
            "shapes": shapes,
            "meshes": list(meshes.items()),
            "joints": np.rad2deg(model.jnt_range[:6]).tolist(),
            "home": HOME,
            "pick": PICK_PLACE,
            "limits": LIMITS.tolist(),
            "version": mj.__version__,
            "hz": round(1 / model.opt.timestep),
        }
    ).encode()
    meta += b" " * (-len(meta) % 4)
    return gzip.compress(
        struct.pack("<I", len(meta)) + meta + b"".join(parts), compresslevel=4
    )


def source_zip():
    # Explicit allowlist keeps local configuration and Git metadata out of downloads.
    files = [
        "README.md",
        "CLAUDE.md",
        "COMPARISON.md",
        ".devcontainer/devcontainer.json",
        ".devcontainer/Dockerfile",
        ".vscode/tasks.json",
        "requirements.txt",
        "arm.py",
        "motion.py",
        "cameras.py",
        "dataset.py",
        "recording.py",
        "bridge.py",
        "requirements-hardware.txt",
        "server.py",
        "test_arm.py",
        "test_studio.py",
        "verify_dataset.py",
        ".gitignore",
        ".gitmodules",
        "get_mujoco.py",
    ]
    paths = [ROOT / file for file in files]
    paths += [
        p
        for directory in ("static", "model")
        for p in (ROOT / directory).rglob("*")
        if p.suffix in {".js", ".css", ".html", ".stl", ".xml", ".png", ".md"}
        or p.name == "LICENSE"
    ]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for p in paths:
            if p.is_file() and not p.is_symlink():
                archive.write(
                    p, "so101-mujoco-cloud-gui/" + p.relative_to(ROOT).as_posix()
                )
    return output.getvalue()


def create_app(record_root=None, bridge=None, port=3000):
    model = load_model()
    arm = Arm(model)
    geometry = scene(model)
    cameras = Cameras(model)
    recorder = Recorder(record_root)
    export = Export(record_root or ROOT / "recordings")
    auto_end = None
    last = time.monotonic()
    app = web.Application(client_max_size=2048)

    if record_root:
        export.restore(recorder)
    if bridge:
        bridge.install(app, arm, port)

    async def cleanup(app):
        if export.job:
            await export.job
        if recorder.current:
            recorder.stop()
        cameras.close()

    app.on_cleanup.append(cleanup)

    async def camera(request):
        name = request.match_info["view"]
        if name not in VIEWS:
            raise web.HTTPNotFound()
        depth = request.query.get("depth") == "1"
        try:
            pixels = await asyncio.wrap_future(
                cameras.capture(arm.data.qpos, name, depth)
            )
        except Exception as exc:
            raise web.HTTPServiceUnavailable(
                text="相机不可用，请检查 OpenGL / EGL 设置"
            ) from exc
        if depth:
            # Near objects are bright. Sensor output is metric depth, not this preview.
            pixels = (255 - np.minimum(pixels.astype(float) * 0.255, 255)).astype(
                "uint8"
            )
        return web.Response(
            body=encode(pixels),
            content_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    app.router.add_get("/camera/{view}", camera)

    async def review(request):
        ep = next(
            (e for e in recorder.episodes if e.uid == request.match_info["uid"]), None
        )
        j = int(request.match_info["index"])
        if ep is None or j >= len(ep.frames):
            raise web.HTTPNotFound()
        frame = ep.frames[j]
        try:
            pixels = await asyncio.gather(
                *(
                    asyncio.wrap_future(cameras.capture(frame[:13], view))
                    for view in VIEWS
                )
            )
        except Exception as exc:
            raise web.HTTPServiceUnavailable(
                text="回看需要可用的 EGL / OpenGL 环境"
            ) from exc
        return web.json_response(
            {
                "images": [base64.b64encode(encode(p)).decode() for p in pixels],
                "actual": frame[13:19].tolist(),
                "action": frame[19:25].tolist(),
                "eef": frame[25:28].tolist(),
                "height": float(frame[8] * 1000),
            },
            headers={"Cache-Control": "no-store"},
        )

    app.router.add_get(r"/review/{uid}/{index:[0-9]+}", review)

    async def index(request):
        return web.FileResponse(ROOT / "static/index.html")

    async def get_scene(request):
        return web.Response(body=geometry, headers={"Content-Encoding": "gzip"})

    async def download(request):
        return web.Response(
            body=await asyncio.to_thread(source_zip),
            content_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="so101-mujoco-cloud-gui.zip"'
            },
        )

    async def download_dataset(request):
        if export.status["phase"] != "ready":
            raise web.HTTPNotFound()
        return web.FileResponse(
            export.result,
            headers={
                "Content-Disposition": 'attachment; filename="so101-dataset.zip"',
                "Cache-Control": "no-store",
            },
        )

    app.router.add_get("/dataset.zip", download_dataset)

    async def sync(request):
        nonlocal last, auto_end
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        try:
            cmd = await request.json()
            if not isinstance(cmd, dict) or set(cmd) - {
                "target",
                "paused",
                "reset",
                "path",
                "stop",
                "demo",
                "record",
                "finish",
                "remove",
                "export",
                "capture_demo",
            }:
                raise ValueError("Unknown command")
            if any(
                type(cmd[k]) is not bool
                for k in ("paused", "reset", "stop", "capture_demo", "demo", "finish")
                if k in cmd
            ):
                raise ValueError("Expected boolean")
            now = time.monotonic()
            dt = model.opt.timestep
            steps = int((now - last) / dt)
            last += steps * dt
            # Idle tabs don't accrue an unbounded physics backlog.
            steps = min(steps, int(0.25 / dt))
            if auto_end is not None and not arm.paused:
                steps = min(steps, auto_end)
                auto_end -= steps
            arm.advance(steps, recorder.sample)
            if auto_end == 0 or not recorder.current:
                if auto_end == 0 and recorder.current:
                    recorder.stop()
                auto_end = None
            if len(cmd) > 1 and set(cmd) - {"target", "paused"}:
                raise ValueError("请一次发送一条指令")
            if recorder.current and any(
                k in cmd for k in ("reset", "demo", "capture_demo")
            ):
                raise ValueError("请先结束录制，再复位或演示")
            if auto_end and set(cmd) - {"paused", "finish"}:
                raise ValueError("演示录制中，请先结束录制")
            if export.busy and ("record" in cmd or "capture_demo" in cmd):
                raise ValueError("请等待导出结束")
            if "record" in cmd:
                export.status = {"phase": "idle"}
                recorder.start(cmd["record"])
            elif cmd.get("finish"):
                recorder.stop()
                auto_end = None
            elif "remove" in cmd:
                if export.busy:
                    raise ValueError("导出完成后再删除")
                recorder.remove(cmd["remove"])
                export.status = {"phase": "idle"}
            elif "export" in cmd:
                export.start(recorder, cameras, cmd["export"])
            elif cmd == {"capture_demo": True}:
                if recorder.count() + 82 > MAX_FRAMES:
                    raise ValueError("剩余容量不足 82 帧")
                export.status = {"phase": "idle"}
                recorder.start(
                    "Pick up the blue cube and place it on the green target."
                )
                arm.reset()
                arm.play(PICK_PLACE)
                auto_end = 1640
            elif cmd == {"demo": True}:
                arm.reset()
                arm.play(PICK_PLACE)
            elif "path" in cmd:
                path = cmd["path"]
                if (
                    set(cmd) != {"path"}
                    or not isinstance(path, dict)
                    or set(path) != {"points", "speed", "acceleration", "arc"}
                ):
                    raise ValueError("Invalid path")
                arm.play(**path)
            elif cmd.get("stop"):
                arm.stop()
            elif cmd.get("reset"):
                arm.reset()
            else:
                if "target" in cmd:
                    arm.command(cmd["target"])
                if "paused" in cmd:
                    arm.paused = cmd["paused"]
        except (ValueError, OverflowError, RecursionError) as exc:
            raise web.HTTPBadRequest(text=str(exc)[:100]) from exc
        state = arm.state()
        state["bridge"] = ("live" if bridge.robot else "mock") if bridge else None
        state["recording"] = recorder.state()
        state["recording"]["auto"] = bool(auto_end)
        state["export"] = export.status
        return web.json_response(state, headers={"Cache-Control": "no-store"})

    app.router.add_get("/", index)
    app.router.add_get("/scene", get_scene)
    app.router.add_get("/source.zip", download)
    app.router.add_post("/api", sync)
    app.router.add_static("/static", ROOT / "static")
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    web.run_app(
        create_app(ROOT / "recordings"), host=args.host, port=args.port, access_log=None
    )
