"""Run in a separate Python environment with lerobot[dataset]==0.7.1."""

import argparse
from pathlib import Path

import torch
from lerobot.datasets.lerobot_dataset import LeRobotDataset


def verify(root):
    data = LeRobotDataset("local/so101", root=root.resolve(), video_backend="pyav")
    assert len(data) > 0
    index = -1
    for i in range(len(data)):
        frame = data[i]
        episode = int(frame["episode_index"])
        if episode != index:
            assert episode == index + 1
            index = episode
            start = i
        assert int(frame["index"]) == i and int(frame["frame_index"]) == i - start
        assert abs(float(frame["timestamp"]) - (i - start) / data.fps) < 1e-4
        assert frame["task"].strip()
        for name in ["action", "observation.state"]:
            assert frame[name].shape == (6,) and torch.isfinite(frame[name]).all()
            assert 0 <= frame[name][5] <= 100
        for camera in ("front", "wrist"):
            image = frame["observation.images." + camera]
            assert (
                image.shape == (3, 192, 256) and image.min() >= 0 and image.max() <= 1
            )
    print(f"Validated {len(data)} frames in {index + 1} episodes at {data.fps} Hz")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    verify(parser.parse_args().directory)
