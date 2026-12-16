"""Cartesian motion for SO-101. Lengths and derived limits are in mm and seconds."""

import math
from collections import deque

import numpy as np

PERIOD = 0.025
MAX_POINTS = 1200


def segment(start, end, arc, speed, acceleration):
    """A line or circular arc with a vertical bow and quintic ease-in/out."""
    delta = end - start
    chord = np.linalg.norm(delta[:3])
    length, curvature = chord, 0.0
    if arc:
        if chord < 1 or np.linalg.norm(delta[:2]) < 1 or abs(arc) > chord / 2:
            raise ValueError("弧高需小于等于弦长的一半，端点不能在同一竖线上")
        axis = delta[:3] / chord
        up = np.array([0.0, 0.0, 1.0]) - axis[2] * axis
        up /= np.linalg.norm(up)
        radius = chord**2 / (8 * abs(arc)) + abs(arc) / 2
        half_angle = 2 * math.atan(2 * abs(arc) / chord)
        length = 2 * radius * half_angle
        curvature = 1 / radius
    # max |ds/du|=1.875 and max |d²s/du²|<5.78. Reserve centripetal acceleration.
    duration = max(
        PERIOD,
        1.875 * length / speed,
        math.sqrt((5.78 * length + curvature * (1.875 * length) ** 2) / acceleration),
        1.875 * np.max(np.abs(delta[3:])) / 85,
    )
    n = math.ceil(duration / PERIOD)
    if n > MAX_POINTS:
        raise ValueError("单段轨迹超过 30 秒")
    for u in np.arange(1, n + 1) / n:
        s = u**3 * (10 + u * (-15 + 6 * u))
        target = start + s * delta
        if arc:
            theta = (2 * s - 1) * half_angle
            target[:3] = (start[:3] + end[:3]) / 2 + radius * (
                axis * math.sin(theta)
                + np.sign(arc) * up * (math.cos(theta) - math.cos(half_angle))
            )
        yield target


def plan(arm, points, speed=100, acceleration=400, arc=0):
    """Preflight the whole path. A bad waypoint must not start a partial move."""
    if (
        not isinstance(points, list)
        or not 1 <= len(points) <= 20
        or not all(
            type(x) in (int, float) and math.isfinite(x)
            for x in (speed, acceleration, arc)
        )
        or not 10 <= speed <= 250
        or not 50 <= acceleration <= 1500
        or abs(arc) > 100
    ):
        raise ValueError("轨迹参数超出范围")
    if not arm.reachable:
        raise ValueError("请先选择可达的起点")
    queue = deque()
    start = arm.target.copy()
    seed = arm.goal.copy()
    for i, point in enumerate(points, 1):
        end = arm.validate(point)
        for target in segment(start, end, arc, speed, acceleration):
            if len(queue) >= MAX_POINTS:
                raise ValueError("总时长超过 30 秒，请减少路径点")
            q = arm.solve(target, seed)
            if q is None or np.max(np.abs(q - seed)) > 2.1 * PERIOD + 0.001:
                raise ValueError(f"第 {i} 段无解或关节变化过快，请降速或调整路径")
            queue.append((target, q))
            seed = q
        start = end
    return queue


# Move a 30 mm cube by friction alone. The fingertip site is offset from the jaw centre.
PICK_PLACE = [
    [229, 0, 65, 90, 0, 30],
    [229, 0, 20, 90, 0, 30],
    [229, 0, 20, 90, 0, 8],
    [229, 0, 60, 90, 0, 8],
    [229, 70, 60, 90, 0, 8],
    [229, 70, 20, 90, 0, 8],
    [229, 70, 20, 90, 0, 30],
    [229, 70, 60, 90, 0, 30],
]
