#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
realsense_click_3d_distance.py

Features
- Color window에서 두 점을 클릭하면 (point1 -> point2)
  - 각 점의 depth를 "필터링 + ROI 샘플링(robust 통계)"로 안정적으로 추정
  - RealSense SDK deproject로 3D 좌표를 만들고
  - 두 3D 점 사이 거리(m)를 출력/오버레이
- 'r' 또는 우클릭: 포인트 리셋
- 'q': 종료

Accuracy improvements
1) Depth post-processing filters (RealSense SDK)
   - threshold_filter (min/max range)
   - spatial_filter
   - temporal_filter
   - hole_filling_filter (약하게)
2) ROI sampling around clicked pixel
   - window radius r (e.g., 4 -> 9x9)
   - drop zeros
   - median or trimmed mean
   - sample count / std 표시

Notes
- Depth는 color에 align해서 (x,y) 좌표가 1:1로 대응되게 함
- decimation=1 권장 (픽셀 1:1 매칭 유지)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple, Dict, Any, List
import math
import numpy as np

import pyrealsense2 as rs


@dataclass
class Intrinsics:
    width: int
    height: int
    fx: float
    fy: float
    ppx: float
    ppy: float
    model: str
    coeffs: Tuple[float, float, float, float, float]


@dataclass
class FrameBundle:
    rgb: np.ndarray                 # HxWx3 uint8 (BGR)
    depth: Optional[np.ndarray]     # HxW uint16 (aligned to RGB if align enabled)
    timestamp_ms: float


@dataclass
class DepthEstimate:
    z_m: Optional[float]
    n: int
    std_m: Optional[float]
    used_xy: Tuple[int, int]


class RealSenseAIApi:
    def __init__(
        self,
        *,
        rgb_size: Tuple[int, int] = (640, 480),    # (W, H)
        depth_size: Tuple[int, int] = (640, 480),  # (W, H)
        fps: int = 30,
        enable_depth: bool = True,
        align_depth_to_color: bool = True,

        # Depth filters (recommended defaults)
        depth_min_m: float = 0.20,    # discard too-close noise
        depth_max_m: float = 8.0,     # discard too-far noise
        spatial_alpha: float = 0.5,   # 0..1 (higher = smoother)
        spatial_delta: int = 20,      # edge threshold
        spatial_magnitude: int = 2,   # 1..5
        temporal_alpha: float = 0.4,  # 0..1
        temporal_delta: int = 20,
        hole_filling: int = 1,        # 0(off) .. 5 (higher = more fill)
        decimation: int = 1,          # keep 1 for 1:1 mapping

        timeout_ms: int = 2000,
        warmup_frames: int = 20,      # auto-exposure 안정화
    ):
        self.rgb_w, self.rgb_h = int(rgb_size[0]), int(rgb_size[1])
        self.dep_w, self.dep_h = int(depth_size[0]), int(depth_size[1])
        self.fps = int(fps)
        self.enable_depth = bool(enable_depth)
        self.align_depth_to_color = bool(align_depth_to_color)
        self.timeout_ms = int(timeout_ms)
        self.warmup_frames = int(warmup_frames)

        # Store filter params
        self.depth_min_m = float(depth_min_m)
        self.depth_max_m = float(depth_max_m)

        self.pipeline = rs.pipeline()
        self.config = rs.config()

        self.config.enable_stream(rs.stream.color, self.rgb_w, self.rgb_h, rs.format.bgr8, self.fps)
        if self.enable_depth:
            self.config.enable_stream(rs.stream.depth, self.dep_w, self.dep_h, rs.format.z16, self.fps)

        self._align = None
        if self.enable_depth and self.align_depth_to_color:
            self._align = rs.align(rs.stream.color)

        # Depth processing filters
        self._dec = rs.decimation_filter()
        self._th = rs.threshold_filter()
        self._spat = rs.spatial_filter()
        self._temp = rs.temporal_filter()
        self._hole = rs.hole_filling_filter()

        # Configure filters
        self._dec.set_option(rs.option.filter_magnitude, float(max(1, decimation)))
        self._th.set_option(rs.option.min_distance, float(self.depth_min_m))
        self._th.set_option(rs.option.max_distance, float(self.depth_max_m))

        self._spat.set_option(rs.option.filter_smooth_alpha, float(spatial_alpha))
        self._spat.set_option(rs.option.filter_smooth_delta, float(spatial_delta))
        self._spat.set_option(rs.option.filter_magnitude, float(spatial_magnitude))

        self._temp.set_option(rs.option.filter_smooth_alpha, float(temporal_alpha))
        self._temp.set_option(rs.option.filter_smooth_delta, float(temporal_delta))

        self._hole.set_option(rs.option.holes_fill, float(max(0, min(5, hole_filling))))

        self._profile = None
        self._depth_scale: Optional[float] = None
        self._rgb_intr: Optional[Intrinsics] = None
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        self._profile = self.pipeline.start(self.config)
        self._running = True

        # Depth scale
        if self.enable_depth:
            device = self._profile.get_device()
            depth_sensor = device.first_depth_sensor()
            self._depth_scale = float(depth_sensor.get_depth_scale())
        else:
            self._depth_scale = None

        # RGB intrinsics
        color_stream = self._profile.get_stream(rs.stream.color).as_video_stream_profile()
        intr = color_stream.get_intrinsics()
        self._rgb_intr = Intrinsics(
            width=int(intr.width),
            height=int(intr.height),
            fx=float(intr.fx),
            fy=float(intr.fy),
            ppx=float(intr.ppx),
            ppy=float(intr.ppy),
            model=str(intr.model),
            coeffs=tuple(float(c) for c in intr.coeffs),
        )

        # Warm-up frames (auto exposure 등 안정화)
        for _ in range(max(0, self.warmup_frames)):
            try:
                self.pipeline.wait_for_frames(1000)
            except Exception:
                pass

    def stop(self) -> None:
        if not self._running:
            return
        try:
            self.pipeline.stop()
        finally:
            self._running = False

    def __enter__(self) -> "RealSenseAIApi":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def rgb_intrinsics(self) -> Intrinsics:
        if not self._rgb_intr:
            raise RuntimeError("Camera not started yet.")
        return self._rgb_intr

    def _postprocess_depth(self, depth_frame: rs.depth_frame) -> rs.depth_frame:
        """
        Depth post-processing chain (RealSense SDK).
        Order is a common recommended pattern.
        """
        f = depth_frame
        f = self._dec.process(f)
        f = self._th.process(f)
        f = self._spat.process(f)
        f = self._temp.process(f)
        f = self._hole.process(f)
        return f

    def get_frames(self, *, include_depth: bool = True, postprocess_depth: bool = True) -> FrameBundle:
        if not self._running:
            raise RuntimeError("Camera not started. Call start() first.")

        frames = self.pipeline.wait_for_frames(self.timeout_ms)

        # Align depth -> color grid BEFORE converting to numpy
        if self.enable_depth and include_depth and self._align is not None:
            frames = self._align.process(frames)

        color_frame = frames.get_color_frame()
        if not color_frame:
            raise RuntimeError("No color frame received.")
        rgb = np.asanyarray(color_frame.get_data())  # BGR8

        depth_np = None
        if self.enable_depth and include_depth:
            depth_frame = frames.get_depth_frame()
            if depth_frame:
                if postprocess_depth:
                    depth_frame = self._postprocess_depth(depth_frame)
                depth_np = np.asanyarray(depth_frame.get_data())

        return FrameBundle(
            rgb=rgb,
            depth=depth_np,
            timestamp_ms=float(color_frame.get_timestamp()),
        )

    def robust_depth_at_pixel(
        self,
        x: int,
        y: int,
        *,
        bundle: FrameBundle,
        r: int = 4,                  # ROI radius => (2r+1)^2 samples
        method: str = "median",      # "median" | "trimmed_mean"
        trim: float = 0.2,           # for trimmed_mean
        min_samples: int = 8,        # if too few valid samples, return None
    ) -> DepthEstimate:
        """
        Robust depth estimate at (x,y) using ROI sampling on ALIGNED depth image.
        Returns depth in meters + sample stats.
        """
        if (not self.enable_depth) or (bundle.depth is None) or (self._depth_scale is None):
            return DepthEstimate(z_m=None, n=0, std_m=None, used_xy=(int(x), int(y)))

        d = bundle.depth
        h, w = d.shape[:2]
        x = int(x); y = int(y)
        if x < 0 or y < 0 or x >= w or y >= h:
            return DepthEstimate(z_m=None, n=0, std_m=None, used_xy=(x, y))

        x0 = max(0, x - r); x1 = min(w, x + r + 1)
        y0 = max(0, y - r); y1 = min(h, y + r + 1)

        roi = d[y0:y1, x0:x1].astype(np.int32).ravel()
        roi = roi[roi > 0]  # remove holes(0)

        if roi.size < min_samples:
            return DepthEstimate(z_m=None, n=int(roi.size), std_m=None, used_xy=(x, y))

        # robust representative depth (in raw units)
        if method == "median":
            rep = float(np.median(roi))
        elif method == "trimmed_mean":
            roi_sorted = np.sort(roi)
            k = int(len(roi_sorted) * float(trim))
            if k * 2 >= len(roi_sorted):
                rep = float(np.median(roi_sorted))
            else:
                rep = float(np.mean(roi_sorted[k:len(roi_sorted)-k]))
        else:
            raise ValueError("method must be 'median' or 'trimmed_mean'")

        z_m = rep * self._depth_scale
        std_m = float(np.std(roi) * self._depth_scale)
        return DepthEstimate(z_m=z_m, n=int(roi.size), std_m=std_m, used_xy=(x, y))

    def deproject_to_3d(self, x: int, y: int, z_m: float) -> List[float]:
        """
        Deproject pixel to 3D point using RealSense SDK.
        Returns [X,Y,Z] in meters in camera frame.
        """
        intr = self.rgb_intrinsics()
        # rs.rs2_deproject_pixel_to_point wants 'rs.intrinsics', but python accepts the intrinsics object
        # from stream.get_intrinsics(). We'll build it from profile for correctness:
        # easiest: take intr from active profile directly each time (but cached is ok for static stream)
        # We'll reconstruct an rs.intrinsics structure:
        rs_intr = rs.intrinsics()
        rs_intr.width = intr.width
        rs_intr.height = intr.height
        rs_intr.ppx = intr.ppx
        rs_intr.ppy = intr.ppy
        rs_intr.fx = intr.fx
        rs_intr.fy = intr.fy
        rs_intr.model = getattr(rs.distortion, "brown_conrady", rs.distortion.none)  # best-effort mapping
        rs_intr.coeffs = list(intr.coeffs)

        return rs.rs2_deproject_pixel_to_point(rs_intr, [float(x), float(y)], float(z_m))


def demo_click_two_points_distance():
    import cv2

    # Click state
    points: List[Dict[str, Any]] = []   # store up to 2 points
    last_distance_m: Optional[float] = None

    WIN = "RGB (click 2 points for 3D distance)"
    cv2.namedWindow(WIN, cv2.WINDOW_AUTOSIZE)

    def reset():
        nonlocal points, last_distance_m
        points = []
        last_distance_m = None

    def on_mouse(event, x, y, flags, param):
        nonlocal points
        if event == cv2.EVENT_RBUTTONDOWN:
            reset()
            return
        if event == cv2.EVENT_LBUTTONDOWN:
            if len(points) >= 2:
                reset()
            points.append({"x": int(x), "y": int(y)})

    cv2.setMouseCallback(WIN, on_mouse)

    # Accuracy knobs (you can tweak)
    ROI_R = 4                 # 9x9 samples
    STAT_METHOD = "median"    # "median" or "trimmed_mean"
    TRIM = 0.2
    MIN_SAMPLES = 10

    with RealSenseAIApi(
        rgb_size=(640, 480),
        depth_size=(640, 480),
        fps=30,
        enable_depth=True,
        align_depth_to_color=True,

        # Filters (good starting point)
        depth_min_m=0.20,
        depth_max_m=8.0,
        spatial_alpha=0.5,
        spatial_delta=20,
        spatial_magnitude=2,
        temporal_alpha=0.4,
        temporal_delta=20,
        hole_filling=1,
        decimation=1,

        warmup_frames=20,
    ) as cam:
        print("Running... Left click 2 points. Right click or 'r' to reset. 'q' to quit.")

        while True:
            bundle = cam.get_frames(include_depth=True, postprocess_depth=True)
            rgb = bundle.rgb.copy()

            # Draw points & compute if two points selected
            estimates: List[DepthEstimate] = []
            pts3d: List[List[float]] = []

            for i, p in enumerate(points):
                x, y = p["x"], p["y"]
                est = cam.robust_depth_at_pixel(
                    x, y,
                    bundle=bundle,
                    r=ROI_R,
                    method=STAT_METHOD,
                    trim=TRIM,
                    min_samples=MIN_SAMPLES,
                )
                estimates.append(est)

                # marker
                color = (0, 255, 0) if i == 0 else (0, 255, 255)
                cv2.drawMarker(rgb, (x, y), color, markerType=cv2.MARKER_CROSS, markerSize=18, thickness=2)

                # text for each point
                if est.z_m is None:
                    txt = f"P{i+1} ({x},{y}) z=None (n={est.n})"
                else:
                    txt = f"P{i+1} ({x},{y}) z={est.z_m:.3f}m  n={est.n}  std={est.std_m:.3f}m"
                cv2.putText(rgb, txt, (10, 30 + 28*i), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2, cv2.LINE_AA)

                # compute 3D point if depth valid
                if est.z_m is not None:
                    pt = cam.deproject_to_3d(x, y, est.z_m)
                    pts3d.append(pt)

            # Distance overlay
            if len(points) == 2 and len(pts3d) == 2:
                p1 = np.array(pts3d[0], dtype=np.float32)
                p2 = np.array(pts3d[1], dtype=np.float32)
                last_distance_m = float(np.linalg.norm(p1 - p2))

                cv2.line(rgb, (points[0]["x"], points[0]["y"]), (points[1]["x"], points[1]["y"]), (255, 0, 0), 2)
                cv2.putText(
                    rgb,
                    f"3D distance: {last_distance_m:.4f} m",
                    (10, 30 + 28*2),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.85,
                    (255, 0, 0),
                    2,
                    cv2.LINE_AA,
                )
            elif len(points) == 2:
                # Two points clicked but at least one invalid depth
                cv2.putText(
                    rgb,
                    "3D distance: (need valid depth on both points)",
                    (10, 30 + 28*2),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8,
                    (0, 0, 255),
                    2,
                    cv2.LINE_AA,
                )

            # UI tips
            cv2.putText(
                rgb,
                f"ROI r={ROI_R} ({2*ROI_R+1}x{2*ROI_R+1})  method={STAT_METHOD}",
                (10, rgb.shape[0] - 12),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (200, 200, 200),
                2,
                cv2.LINE_AA,
            )

            cv2.imshow(WIN, rgb)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("r"):
                reset()

        cv2.destroyAllWindows()


if __name__ == "__main__":
    demo_click_two_points_distance()
