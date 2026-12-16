"""A small LeRobotDataset v3.0 writer, PyArrow image storage, no training stack."""

import json
import zipfile

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from cameras import HEIGHT, VIEWS, WIDTH, encode
from recording import FPS, NAMES

DATA = "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet"
QUANTILES = [0.01, 0.1, 0.5, 0.9, 0.99]


def stats(values):
    if values.ndim == 1:
        values = values[:, None]
    result = {
        name: getattr(values, name)(axis=0).tolist()
        for name in ("min", "max", "mean", "std")
    }
    result["count"] = [len(values)]
    for q, v in zip(QUANTILES, np.quantile(values, QUANTILES, axis=0), strict=True):
        result[f"q{round(q * 100):02}"] = v.tolist()
    return result


def channel_stats(hist, count):
    # Exact channel moments without retaining full RGB arrays in memory.
    x = np.arange(256) / 255
    probabilities = hist / hist.sum(axis=1, keepdims=True)
    mean = probabilities @ x

    def shaped(values):
        return np.array(values).reshape(3, 1, 1).tolist()

    result = {
        "mean": shaped(mean),
        "std": shaped(np.sqrt(np.maximum(0, probabilities @ (x * x) - mean**2))),
        "count": [count],
    }
    cdf = np.cumsum(hist, axis=1)
    for name, q in [("min", 0), ("max", 1)] + [
        (f"q{round(100 * p):02}", p) for p in QUANTILES
    ]:
        result[name] = shaped(
            [np.searchsorted(row, 1 + int(q * (row[-1] - 1))) / 255 for row in cdf]
        )
    return result


def pack(episodes, cameras, dest, depth=False, progress=lambda n: None):
    """Each episode gets a separate file. Numeric features stay in contiguous global order."""
    tasks = list(dict.fromkeys(ep.task for ep in episodes))
    if not tasks:
        raise ValueError("请先保存一个片段")
    features = {}
    hf = {}

    def register(key, dtype, shape, names=None):
        features[key] = {"dtype": dtype, "shape": shape, "names": names}
        if dtype == "image":
            hf[key] = {"_type": "Image"}
        else:
            scalar = {"_type": "Value", "dtype": dtype}
            hf[key] = (
                scalar
                if not names
                else {"_type": "List", "length": shape[0], "feature": scalar}
            )

    for k, names in {
        "observation.state": NAMES,
        "action": NAMES,
        "observation.eef": ["x_mm", "y_mm", "z_mm"],
        "observation.environment_state": [
            "cube_x_m",
            "cube_y_m",
            "cube_z_m",
            "qw",
            "qx",
            "qy",
            "qz",
        ],
        "complementary_info.target": [
            "x_mm",
            "y_mm",
            "z_mm",
            "pitch_deg",
            "roll_deg",
            "jaw_deg",
        ],
    }.items():
        register(k, "float32", [len(names)], names)
    for k in ["timestamp", "frame_index", "episode_index", "index", "task_index"]:
        register(k, "float32" if k == "timestamp" else "int64", [1])
    views = {"observation.images.front": VIEWS[0], "observation.images.wrist": VIEWS[1]}
    for key in views:
        register(key, "image", [HEIGHT, WIDTH, 3], ["height", "width", "channels"])
    counts = {k: np.zeros((3, 256), dtype=np.int64) for k in views}
    totals = {}
    meta = []
    offset = 0
    with zipfile.ZipFile(dest, "w") as z:

        def write(path, table):
            output = pa.BufferOutputStream()
            pq.write_table(table, output, compression="zstd")
            z.writestr(path, output.getvalue().to_pybytes())

        def dump(path, obj):
            z.writestr(
                path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)
            )

        table = pd.DataFrame(
            {"task_index": np.arange(len(tasks))}, index=pd.Index(tasks, name="task")
        )
        write("meta/tasks.parquet", pa.Table.from_pandas(table, preserve_index=True))
        for i, ep in enumerate(episodes):
            frames = np.stack(ep.frames)
            n = len(frames)
            chunk, file = divmod(i, 1000)
            row = {
                "episode_index": i,
                "tasks": [ep.task],
                "length": n,
                "data/chunk_index": chunk,
                "data/file_index": file,
                "dataset_from_index": offset,
                "dataset_to_index": offset + n,
                "meta/episodes/chunk_index": 0,
                "meta/episodes/file_index": 0,
            }
            data = {
                "observation.state": frames[:, 13:19],
                "action": frames[:, 19:25],
                "observation.eef": frames[:, 25:28],
                "observation.environment_state": frames[:, 6:13],
                "complementary_info.target": frames[:, 28:34],
                "timestamp": np.arange(n) / FPS,
                "frame_index": np.arange(n),
                "episode_index": np.full(n, i),
                "index": offset + np.arange(n),
                "task_index": np.full(n, tasks.index(ep.task)),
            }
            arrays = {}
            summaries = {}
            for key, values in data.items():
                a = values.astype(features[key]["dtype"])
                totals.setdefault(key, []).append(a)
                summaries[key] = stats(a)
                arrays[key] = (
                    pa.array(a)
                    if a.ndim == 1
                    else pa.FixedSizeListArray.from_arrays(a.ravel(), a.shape[1])
                )
            images = {k: [] for k in views}
            hist = {k: np.zeros_like(counts[k]) for k in views}
            for j, frame in enumerate(frames):
                for key, view in views.items():
                    rgb = cameras.capture(frame[:13], view).result()
                    images[key].append({"bytes": encode(rgb), "path": None})
                    for axis in range(3):
                        hist[key][axis] += np.bincount(
                            rgb[:, :, axis].ravel(), minlength=256
                        )
                    if depth:
                        mm = cameras.capture(frame[:13], view, True).result()
                        z.writestr(
                            f"depth_mm/episode_{i:06d}/{view}/{j:06d}.png", encode(mm)
                        )
                progress(offset + j + 1)
            for key in views:
                arrays[key] = pa.array(
                    images[key],
                    type=pa.struct([("bytes", pa.binary()), ("path", pa.string())]),
                )
                summaries[key] = channel_stats(hist[key], n)
                counts[key] += hist[key]
            for key, summary in summaries.items():
                for stat, value in summary.items():
                    row[f"stats/{key}/{stat}"] = value
            meta.append(row)
            table = pa.table(arrays).replace_schema_metadata(
                {"huggingface": json.dumps({"info": {"features": hf}})}
            )
            write(DATA.format(chunk_index=chunk, file_index=file), table)
            offset += n
        write("meta/episodes/chunk-000/file-000.parquet", pa.Table.from_pylist(meta))
        summary = {k: stats(np.concatenate(v)) for k, v in totals.items()}
        summary.update({k: channel_stats(v, offset) for k, v in counts.items()})
        dump("meta/stats.json", summary)
        dump(
            "meta/info.json",
            {
                "codebase_version": "v3.0",
                "robot_type": "so_follower",
                "fps": FPS,
                "features": features,
                "total_episodes": len(episodes),
                "total_frames": offset,
                "total_tasks": len(tasks),
                "chunks_size": 1000,
                "data_files_size_in_mb": 100,
                "video_files_size_in_mb": 200,
                "data_path": DATA,
                "video_path": None,
                "splits": {"train": f"0:{len(episodes)}"},
            },
        )
        dump(
            "meta/simulation.json",
            {
                "source": "SO-101 MuJoCo GUI",
                "simulated": True,
                "episodes": [e.uid for e in episodes],
                "depth_mm": depth,
                "action": "instantaneous position servo command before integration",
                "rgb": "MuJoCo PNG",
                "gripper": "0..100 over the model actuator range",
            },
        )
