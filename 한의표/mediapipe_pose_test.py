import time
import math
import threading
from dataclasses import dataclass
from typing import Dict, Optional, Tuple, List

import cv2
import numpy as np

import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision

from realsense_ai_api import RealSenseAIApi, FrameBundle, Intrinsics


# ============================================================
#  TUNABLE PARAMS (한 곳에서 튜닝)
# ============================================================
# --- Input/Runtime ---
MODEL_PATH = "./model/pose_landmarker_heavy.task"
VIS_TH = 0.5

# --- Depth sampling ---
DEPTH_ROI = 5
DEPTH_MIN_VALID_RATIO = 0.25
DEPTH_OUTLIER_MAD_K = 3.5
DEPTH_Z_JUMP_MAX_M = 0.25          # 이전 z 대비 이 이상 튀면 hold
DEPTH_Z_MIN_M = 0.15               # 너무 가까운 값(노이즈) 컷(필요시)
DEPTH_Z_MAX_M = 6.0                # 너무 먼 값 컷(필요시)

# --- Tracking continuity (hold-last) ---
HOLD_TIMEOUT_S = 0.30              # visibility/depth 불량이어도 이 시간까지는 이전값 유지

# --- OneEuro (3D) ---
FILTER_MIN_CUTOFF = 1.5
FILTER_BETA = 0.02
FILTER_D_CUTOFF = 1.0

# --- EMA finishing (after OneEuro) ---
EMA_ALPHA_XYZ = 0.15               # 0.10~0.25 추천 (작을수록 더 부드러움)
EMA_ALPHA_SPEED = 0.20
EMA_ALPHA_ANGLE = 0.20

# --- Angle outlier clamp (deg / frame) ---
ANGLE_MAX_STEP_DEG = 25.0          # 프레임당 이 이상 변하면 clamp

# --- Silhouette smoothing ---
SIL_UPDATE_EVERY_N_FRAMES = 2      # hull 계산 주기 (2~3 추천)
SIL_EMA_ALPHA = 0.35               # hull 폴리라인 좌표 EMA (0.25~0.45 추천)
SIL_DASH_LEN = 14
SIL_GAP_LEN = 10
SIL_THICKNESS = 2
SIL_COLOR = (255, 255, 255)        # 단일 색(흰색)
SIL_OUTLINE = (0, 0, 0)

# --- Skeleton drawing ---
SKE_THICKNESS = 3
JOINT_RADIUS = 5
JOINT_COLOR = (255, 255, 255)
JOINT_OUTLINE = (0, 0, 0)

# BGR colors
PART_COLORS = {
    "left_arm": (255, 160, 0),     # orange
    "right_arm": (0, 200, 255),    # cyan
    "left_leg": (255, 0, 200),     # magenta
    "right_leg": (0, 255, 120),    # green
    "torso": (60, 255, 255),       # yellow-ish
}

# --- UI ---
WIN_NAME = "Rehab Pose (MediaPipe + RealSense Depth)"
WIN_W, WIN_H = 1280, 960


# =========================
#  One Euro Filter
# =========================
class OneEuroFilter1D:
    def __init__(self, min_cutoff=1.5, beta=0.02, d_cutoff=1.0):
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self.x_prev = None
        self.dx_prev = 0.0
        self.t_prev = None

    @staticmethod
    def _alpha(cutoff_hz: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff_hz)
        return 1.0 / (1.0 + tau / max(dt, 1e-6))

    def reset(self):
        self.x_prev = None
        self.dx_prev = 0.0
        self.t_prev = None

    def __call__(self, x: float, t: float) -> float:
        if self.t_prev is None or self.x_prev is None:
            self.t_prev = t
            self.x_prev = float(x)
            self.dx_prev = 0.0
            return float(x)

        dt = max(t - self.t_prev, 1e-6)

        dx = (x - self.x_prev) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        dx_hat = a_d * dx + (1.0 - a_d) * self.dx_prev

        cutoff = self.min_cutoff + self.beta * abs(dx_hat)
        a = self._alpha(cutoff, dt)

        x_hat = a * x + (1.0 - a) * self.x_prev

        self.x_prev = x_hat
        self.dx_prev = dx_hat
        self.t_prev = t
        return x_hat


class OneEuroFilter3D:
    def __init__(self, min_cutoff=1.5, beta=0.02, d_cutoff=1.0):
        self.fx = OneEuroFilter1D(min_cutoff, beta, d_cutoff)
        self.fy = OneEuroFilter1D(min_cutoff, beta, d_cutoff)
        self.fz = OneEuroFilter1D(min_cutoff, beta, d_cutoff)

    def reset(self):
        self.fx.reset()
        self.fy.reset()
        self.fz.reset()

    def __call__(self, xyz: np.ndarray, t: float) -> np.ndarray:
        x, y, z = float(xyz[0]), float(xyz[1]), float(xyz[2])
        return np.array([self.fx(x, t), self.fy(y, t), self.fz(z, t)], dtype=np.float32)


# =========================
#  EMA helpers
# =========================
def ema_vec(prev: Optional[np.ndarray], new: np.ndarray, a: float) -> np.ndarray:
    if prev is None:
        return new
    return (1.0 - a) * prev + a * new


def ema_scalar(prev: Optional[float], new: float, a: float) -> float:
    if prev is None or (isinstance(prev, float) and (math.isnan(prev) or math.isinf(prev))):
        return new
    return (1.0 - a) * float(prev) + a * float(new)


def clamp_step(prev: Optional[float], new: float, max_step: float) -> float:
    if prev is None or math.isnan(new) or math.isinf(new):
        return new
    d = new - prev
    if d > max_step:
        return prev + max_step
    if d < -max_step:
        return prev - max_step
    return new


# =========================
#  Depth + 3D helpers (no pyrealsense2 needed)
# =========================
@dataclass
class DepthSample:
    z_m: Optional[float]
    xyz_m: Optional[np.ndarray]  # (3,)
    valid: bool
    debug: str = ""


def deproject_pixel_to_point_pinhole(intr: Intrinsics, u: int, v: int, z_m: float) -> np.ndarray:
    X = (float(u) - intr.ppx) / intr.fx * float(z_m)
    Y = (float(v) - intr.ppy) / intr.fy * float(z_m)
    Z = float(z_m)
    return np.array([X, Y, Z], dtype=np.float32)


def robust_depth_at(
    depth_z16: np.ndarray,
    depth_scale: float,
    intr: Intrinsics,
    u: int,
    v: int,
    roi: int = 4,
    min_valid_ratio: float = 0.25,
    outlier_mad_k: float = 3.5,
) -> DepthSample:
    if depth_z16 is None:
        return DepthSample(None, None, False, "no depth frame")

    h, w = depth_z16.shape[:2]
    if u < 0 or v < 0 or u >= w or v >= h:
        return DepthSample(None, None, False, "OOB")

    x0 = max(u - roi, 0)
    x1 = min(u + roi + 1, w)
    y0 = max(v - roi, 0)
    y1 = min(v + roi + 1, h)

    patch = depth_z16[y0:y1, x0:x1].astype(np.float32)
    vals = patch.reshape(-1)
    vals = vals[vals > 0]

    if vals.size == 0:
        return DepthSample(None, None, False, "no depth")

    if (vals.size / patch.size) < min_valid_ratio:
        return DepthSample(None, None, False, "too few valid")

    med = float(np.median(vals))
    mad = float(np.median(np.abs(vals - med))) + 1e-6
    zscore = np.abs(vals - med) / mad
    kept = vals[zscore < outlier_mad_k]

    if kept.size < max(3, int(vals.size * 0.2)):
        final = med
        dbg = "mad fallback"
    else:
        final = float(np.median(kept))
        dbg = "mad ok"

    z_m = final * depth_scale
    if z_m < DEPTH_Z_MIN_M or z_m > DEPTH_Z_MAX_M:
        return DepthSample(None, None, False, "z range")

    xyz = deproject_pixel_to_point_pinhole(intr, u, v, z_m)
    return DepthSample(z_m, xyz, True, dbg)


# =========================
#  MediaPipe Pose (Tasks) async wrapper
# =========================
class PoseLandmarkerAsync:
    def __init__(self, model_path: str, num_poses: int = 1):
        self.model_path = model_path
        self.num_poses = num_poses
        self.landmarker = None

        self._lock = threading.Lock()
        self._latest = None
        self._latest_ts = -1

    def _callback(self, result: vision.PoseLandmarkerResult, output_image: mp.Image, timestamp_ms: int):
        with self._lock:
            if timestamp_ms >= self._latest_ts:
                self._latest = result
                self._latest_ts = timestamp_ms

    def start(self):
        base_options = python.BaseOptions(model_asset_path=self.model_path)
        options = vision.PoseLandmarkerOptions(
            base_options=base_options,
            running_mode=vision.RunningMode.LIVE_STREAM,
            num_poses=self.num_poses,
            result_callback=self._callback,
            min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self.landmarker = vision.PoseLandmarker.create_from_options(options)

    def close(self):
        if self.landmarker is not None:
            self.landmarker.close()
            self.landmarker = None

    def submit_bgr(self, frame_bgr: np.ndarray, ts_ms: int):
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        self.landmarker.detect_async(mp_image, ts_ms)

    def get_latest(self):
        with self._lock:
            return self._latest, self._latest_ts


# =========================
#  Geometry: angles, speed
# =========================
def angle_3pts(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
    ba = a - b
    bc = c - b
    nba = float(np.linalg.norm(ba))
    nbc = float(np.linalg.norm(bc))
    if nba < 1e-6 or nbc < 1e-6:
        return float("nan")
    cosang = float(np.dot(ba, bc) / (nba * nbc))
    cosang = max(-1.0, min(1.0, cosang))
    return math.degrees(math.acos(cosang))


@dataclass
class JointState:
    xyz_raw: Optional[np.ndarray]
    xyz_filt: Optional[np.ndarray]
    xyz_ema: Optional[np.ndarray]
    v_xyz: Optional[np.ndarray]
    speed: Optional[float]
    speed_ema: Optional[float]
    valid: bool
    held: bool
    debug: str = ""


# =========================
#  MediaPipe Pose indices
# =========================
MP_LM = mp.solutions.pose.PoseLandmark

IDX = {
    "NOSE": int(MP_LM.NOSE),
    "LEFT_EAR": int(MP_LM.LEFT_EAR),
    "RIGHT_EAR": int(MP_LM.RIGHT_EAR),
    "LEFT_SHOULDER": int(MP_LM.LEFT_SHOULDER),
    "RIGHT_SHOULDER": int(MP_LM.RIGHT_SHOULDER),
    "LEFT_ELBOW": int(MP_LM.LEFT_ELBOW),
    "RIGHT_ELBOW": int(MP_LM.RIGHT_ELBOW),
    "LEFT_WRIST": int(MP_LM.LEFT_WRIST),
    "RIGHT_WRIST": int(MP_LM.RIGHT_WRIST),
    "LEFT_HIP": int(MP_LM.LEFT_HIP),
    "RIGHT_HIP": int(MP_LM.RIGHT_HIP),
    "LEFT_KNEE": int(MP_LM.LEFT_KNEE),
    "RIGHT_KNEE": int(MP_LM.RIGHT_KNEE),
    "LEFT_ANKLE": int(MP_LM.LEFT_ANKLE),
    "RIGHT_ANKLE": int(MP_LM.RIGHT_ANKLE),
}


# =========================
#  Drawing: dashed + skeleton + convex-hull silhouette
# =========================
def draw_dashed_line(img, p1, p2, color, thickness=2, dash_len=12, gap_len=8):
    x1, y1 = p1
    x2, y2 = p2
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1e-6:
        return
    vx, vy = dx / dist, dy / dist
    step = dash_len + gap_len
    n = int(dist // step) + 1
    for i in range(n):
        start = i * step
        end = min(start + dash_len, dist)
        if start >= dist:
            break
        sx, sy = int(x1 + vx * start), int(y1 + vy * start)
        ex, ey = int(x1 + vx * end), int(y1 + vy * end)
        cv2.line(img, (sx, sy), (ex, ey), color, thickness, lineType=cv2.LINE_AA)


def draw_dashed_polyline(img, poly_xy: np.ndarray, is_closed: bool, color, thickness=2, dash_len=12, gap_len=8):
    if poly_xy is None or len(poly_xy) < 2:
        return
    n = len(poly_xy)
    last = n if not is_closed else n + 1
    for i in range(1, last):
        p1 = tuple(int(x) for x in poly_xy[i - 1])
        p2 = tuple(int(x) for x in poly_xy[i % n])
        draw_dashed_line(img, p1, p2, color, thickness=thickness, dash_len=dash_len, gap_len=gap_len)


def _lm_to_pts(lms_norm, w: int, h: int) -> List[Tuple[int, int]]:
    return [(int(lm.x * w), int(lm.y * h)) for lm in lms_norm]


# silhouette에 쓸 후보 점들 (너무 많으면 hull 흔들림↑, 너무 적으면 윤곽이 부정확)
SILH_LM_IDS = [
    IDX["NOSE"], IDX["LEFT_EAR"], IDX["RIGHT_EAR"],
    IDX["LEFT_SHOULDER"], IDX["RIGHT_SHOULDER"],
    IDX["LEFT_ELBOW"], IDX["RIGHT_ELBOW"],
    IDX["LEFT_WRIST"], IDX["RIGHT_WRIST"],
    IDX["LEFT_HIP"], IDX["RIGHT_HIP"],
    IDX["LEFT_KNEE"], IDX["RIGHT_KNEE"],
    IDX["LEFT_ANKLE"], IDX["RIGHT_ANKLE"],
]


def compute_convex_hull_poly(lms_norm, w: int, h: int) -> Optional[np.ndarray]:
    pts = []
    for idx in SILH_LM_IDS:
        lm = lms_norm[idx]
        u = int(lm.x * w)
        v = int(lm.y * h)
        if 0 <= u < w and 0 <= v < h:
            pts.append([u, v])
    if len(pts) < 3:
        return None
    pts = np.array(pts, dtype=np.int32)
    hull = cv2.convexHull(pts)  # (N,1,2)
    hull = hull.reshape(-1, 2)
    if hull.shape[0] < 3:
        return None
    return hull


def resample_polyline_closed(poly: np.ndarray, k: int) -> np.ndarray:
    """
    Closed polyline resampling to exactly k points, approximately uniform along arc length.
    poly: (N,2) int/float
    returns: (k,2) float32
    """
    poly = poly.astype(np.float32)
    n = len(poly)
    if n < 3:
        return poly

    # close
    pts = np.vstack([poly, poly[0:1]])
    seg = pts[1:] - pts[:-1]
    seglen = np.sqrt((seg ** 2).sum(axis=1))
    s = np.concatenate([[0.0], np.cumsum(seglen)])
    total = float(s[-1])
    if total < 1e-6:
        return np.repeat(poly[0:1], k, axis=0)

    target = np.linspace(0.0, total, k + 1)[:-1]
    out = np.zeros((k, 2), dtype=np.float32)

    j = 0
    for i, t in enumerate(target):
        while j < len(s) - 2 and s[j + 1] < t:
            j += 1
        t0, t1 = s[j], s[j + 1]
        if t1 - t0 < 1e-6:
            out[i] = pts[j]
        else:
            a = (t - t0) / (t1 - t0)
            out[i] = (1.0 - a) * pts[j] + a * pts[j + 1]
    return out


def smooth_poly_ema(prev: Optional[np.ndarray], new: np.ndarray, a: float) -> np.ndarray:
    if prev is None or prev.shape != new.shape:
        return new
    return (1.0 - a) * prev + a * new


# Part edges (landmark indices)
PART_EDGES = {
    "left_arm": [
        (IDX["LEFT_SHOULDER"], IDX["LEFT_ELBOW"]),
        (IDX["LEFT_ELBOW"], IDX["LEFT_WRIST"]),
    ],
    "right_arm": [
        (IDX["RIGHT_SHOULDER"], IDX["RIGHT_ELBOW"]),
        (IDX["RIGHT_ELBOW"], IDX["RIGHT_WRIST"]),
    ],
    "left_leg": [
        (IDX["LEFT_HIP"], IDX["LEFT_KNEE"]),
        (IDX["LEFT_KNEE"], IDX["LEFT_ANKLE"]),
    ],
    "right_leg": [
        (IDX["RIGHT_HIP"], IDX["RIGHT_KNEE"]),
        (IDX["RIGHT_KNEE"], IDX["RIGHT_ANKLE"]),
    ],
    "torso": [
        (IDX["LEFT_SHOULDER"], IDX["RIGHT_SHOULDER"]),
        (IDX["LEFT_SHOULDER"], IDX["LEFT_HIP"]),
        (IDX["RIGHT_SHOULDER"], IDX["RIGHT_HIP"]),
        (IDX["LEFT_HIP"], IDX["RIGHT_HIP"]),
    ],
}


def draw_skeleton_parts(img_bgr, lms_norm, thickness=3, joint_radius=5):
    h, w = img_bgr.shape[:2]
    pts = _lm_to_pts(lms_norm, w, h)

    # 1) edges
    for part, edges in PART_EDGES.items():
        col = PART_COLORS.get(part, (0, 255, 0))
        for a, b in edges:
            pa, pb = pts[a], pts[b]
            if 0 <= pa[0] < w and 0 <= pa[1] < h and 0 <= pb[0] < w and 0 <= pb[1] < h:
                cv2.line(img_bgr, pa, pb, (0, 0, 0), thickness + 2, cv2.LINE_AA)
                cv2.line(img_bgr, pa, pb, col, thickness, cv2.LINE_AA)

    # 2) joints
    for (u, v) in pts:
        if 0 <= u < w and 0 <= v < h:
            cv2.circle(img_bgr, (u, v), joint_radius + 2, JOINT_OUTLINE, -1, lineType=cv2.LINE_AA)
            cv2.circle(img_bgr, (u, v), joint_radius, JOINT_COLOR, -1, lineType=cv2.LINE_AA)


# =========================
#  Main
# =========================
def main():
    pose = PoseLandmarkerAsync(MODEL_PATH, num_poses=1)
    pose.start()

    # per-landmark filters
    filters_3d: Dict[int, OneEuroFilter3D] = {i: OneEuroFilter3D(FILTER_MIN_CUTOFF, FILTER_BETA, FILTER_D_CUTOFF) for i in range(33)}

    # state memories for continuity & smoothing
    last_good_xyz: Dict[int, np.ndarray] = {}
    last_good_t: Dict[int, float] = {}
    last_good_z: Dict[int, float] = {}

    ema_xyz: Dict[int, np.ndarray] = {}
    prev_xyz_for_v: Dict[int, Tuple[np.ndarray, float]] = {}
    ema_speed: Dict[int, float] = {}

    prev_angle: Dict[str, float] = {}
    ema_angle: Dict[str, float] = {}

    fps_ema = 0.0
    last_frame_t = time.time()

    # silhouette cache
    sil_prev_poly = None  # (K,2) float32
    sil_k = 64
    frame_idx = 0

    # UI init (루프 밖)
    cv2.namedWindow(WIN_NAME, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WIN_NAME, WIN_W, WIN_H)

    with RealSenseAIApi(
        rgb_size=(640, 480),
        depth_size=(640, 480),
        fps=30,
        enable_depth=True,
        align_depth_to="color",
        rgb_format="bgr",
        depth_hole_filling=1,
        depth_decimation=1,
        timeout_ms=2000,
    ) as cam:

        intr = cam.rgb_intrinsics()
        depth_scale = cam.depth_scale()
        if depth_scale is None:
            raise RuntimeError("Depth scale is None. Depth stream not enabled?")

        while True:
            frame_idx += 1
            bundle: FrameBundle = cam.get_frames(want_depth_frame=True, postprocess_depth=False)
            color_bgr = bundle.rgb
            depth_z16 = bundle.depth
            if depth_z16 is None or color_bgr is None:
                continue

            ts_ms = int(time.time() * 1000)
            pose.submit_bgr(color_bgr, ts_ms)

            result, _ = pose.get_latest()

            # 그리기용(원본에 바로 그림: copy 제거)
            out = color_bgr
            h, w = out.shape[:2]

            joint_states: Dict[int, JointState] = {}

            now_t = time.time()

            if result is not None and result.pose_landmarks:
                lms = result.pose_landmarks[0]

                # -------------------------
                # Silhouette (convex hull) smooth + dashed
                # -------------------------
                if frame_idx % SIL_UPDATE_EVERY_N_FRAMES == 0:
                    hull = compute_convex_hull_poly(lms, w, h)
                    if hull is not None and len(hull) >= 3:
                        hull_rs = resample_polyline_closed(hull, sil_k)  # (K,2) float32
                        sil_prev_poly = smooth_poly_ema(sil_prev_poly, hull_rs, SIL_EMA_ALPHA)

                if sil_prev_poly is not None and len(sil_prev_poly) >= 3:
                    poly_i = sil_prev_poly.astype(np.int32)
                    # outline -> main
                    draw_dashed_polyline(out, poly_i, True, SIL_OUTLINE, thickness=SIL_THICKNESS + 2, dash_len=SIL_DASH_LEN, gap_len=SIL_GAP_LEN)
                    draw_dashed_polyline(out, poly_i, True, SIL_COLOR, thickness=SIL_THICKNESS, dash_len=SIL_DASH_LEN, gap_len=SIL_GAP_LEN)

                # -------------------------
                # Skeleton (parts colored)
                # -------------------------
                draw_skeleton_parts(out, lms, thickness=SKE_THICKNESS, joint_radius=JOINT_RADIUS)

                # -------------------------
                # 3D processing per landmark
                # -------------------------
                for i, lm in enumerate(lms):
                    vis_ok = (lm.visibility is None) or (lm.visibility >= VIS_TH)

                    u = int(lm.x * w)
                    v = int(lm.y * h)

                    ds = None
                    xyz_raw = None
                    debug = ""
                    held = False

                    if vis_ok:
                        ds = robust_depth_at(
                            depth_z16, depth_scale, intr, u, v,
                            roi=DEPTH_ROI,
                            min_valid_ratio=DEPTH_MIN_VALID_RATIO,
                            outlier_mad_k=DEPTH_OUTLIER_MAD_K,
                        )
                        if ds.valid and ds.xyz_m is not None and ds.z_m is not None:
                            # depth jump gate
                            if i in last_good_z and abs(ds.z_m - last_good_z[i]) > DEPTH_Z_JUMP_MAX_M:
                                debug = "z jump -> hold"
                            else:
                                xyz_raw = ds.xyz_m
                                debug = ds.debug
                        else:
                            debug = ds.debug if ds is not None else "no depth"

                    if xyz_raw is None:
                        # hold-last
                        if i in last_good_xyz and i in last_good_t and (now_t - last_good_t[i]) <= HOLD_TIMEOUT_S:
                            xyz_raw = last_good_xyz[i]
                            held = True
                            debug = f"held ({debug})"
                        else:
                            joint_states[i] = JointState(None, None, None, None, None, None, False, False, debug)
                            continue

                    # update last good (even held uses existing last)
                    last_good_xyz[i] = xyz_raw
                    last_good_t[i] = now_t
                    if ds is not None and ds.z_m is not None and ("jump" not in debug):
                        last_good_z[i] = ds.z_m

                    # 1) OneEuro
                    xyz_f = filters_3d[i](xyz_raw, now_t)
                    # 2) EMA finishing
                    xyz_e = ema_vec(ema_xyz.get(i), xyz_f, EMA_ALPHA_XYZ)
                    ema_xyz[i] = xyz_e

                    # velocity/speed on EMA xyz
                    if i in prev_xyz_for_v:
                        prev_xyz, prev_t = prev_xyz_for_v[i]
                        dt = max(now_t - prev_t, 1e-6)
                        v_xyz = (xyz_e - prev_xyz) / dt
                        speed = float(np.linalg.norm(v_xyz))
                        speed_e = ema_scalar(ema_speed.get(i), speed, EMA_ALPHA_SPEED)
                        ema_speed[i] = speed_e
                    else:
                        v_xyz = None
                        speed = None
                        speed_e = None

                    prev_xyz_for_v[i] = (xyz_e, now_t)

                    joint_states[i] = JointState(
                        xyz_raw=xyz_raw,
                        xyz_filt=xyz_f,
                        xyz_ema=xyz_e,
                        v_xyz=v_xyz,
                        speed=speed,
                        speed_ema=speed_e,
                        valid=True,
                        held=held,
                        debug=debug,
                    )

                # -------------------------
                # angles overlay (use EMA xyz for stability)
                # -------------------------
                def get_xyz(idx: int) -> Optional[np.ndarray]:
                    js = joint_states.get(idx)
                    return js.xyz_ema if (js and js.valid and js.xyz_ema is not None) else None

                Ls = get_xyz(IDX["LEFT_SHOULDER"]);  Le = get_xyz(IDX["LEFT_ELBOW"]);  Lw = get_xyz(IDX["LEFT_WRIST"])
                Rs = get_xyz(IDX["RIGHT_SHOULDER"]); Re = get_xyz(IDX["RIGHT_ELBOW"]); Rw = get_xyz(IDX["RIGHT_WRIST"])
                Lh = get_xyz(IDX["LEFT_HIP"]);       Lk = get_xyz(IDX["LEFT_KNEE"]);   La = get_xyz(IDX["LEFT_ANKLE"])
                Rh = get_xyz(IDX["RIGHT_HIP"]);      Rk = get_xyz(IDX["RIGHT_KNEE"]);  Ra = get_xyz(IDX["RIGHT_ANKLE"])

                # 어깨 각도 (힙-어깨-팔꿈치)
                L_sh_angle = angle_3pts(Lh, Ls, Le) if (Lh is not None and Ls is not None and Le is not None) else float("nan")
                R_sh_angle = angle_3pts(Rh, Rs, Re) if (Rh is not None and Rs is not None and Re is not None) else float("nan")

                # 기존 각도
                L_el_angle = angle_3pts(Ls, Le, Lw) if (Ls is not None and Le is not None and Lw is not None) else float("nan")
                R_el_angle = angle_3pts(Rs, Re, Rw) if (Rs is not None and Re is not None and Rw is not None) else float("nan")
                L_kn_angle = angle_3pts(Lh, Lk, La) if (Lh is not None and Lk is not None and La is not None) else float("nan")
                R_kn_angle = angle_3pts(Rh, Rk, Ra) if (Rh is not None and Rk is not None and Ra is not None) else float("nan")

                def smooth_angle(name: str, ang: float) -> float:
                    if math.isnan(ang) or math.isinf(ang):
                        return ang
                    ang = clamp_step(prev_angle.get(name), ang, ANGLE_MAX_STEP_DEG)
                    prev_angle[name] = ang
                    ema = ema_scalar(ema_angle.get(name), ang, EMA_ALPHA_ANGLE)
                    ema_angle[name] = ema
                    return ema

                L_sh_angle = smooth_angle("L_sh", L_sh_angle)
                R_sh_angle = smooth_angle("R_sh", R_sh_angle)
                L_el_angle = smooth_angle("L_el", L_el_angle)
                R_el_angle = smooth_angle("R_el", R_el_angle)
                L_kn_angle = smooth_angle("L_kn", L_kn_angle)
                R_kn_angle = smooth_angle("R_kn", R_kn_angle)

                # -------------------------
                # overlay text
                # -------------------------
                ytxt = 25

                def put(line: str):
                    nonlocal ytxt
                    cv2.putText(out, line, (10, ytxt), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 4, cv2.LINE_AA)
                    cv2.putText(out, line, (10, ytxt), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA)
                    ytxt += 22

                if not math.isnan(L_sh_angle): put(f"L shoulder angle: {L_sh_angle:.1f} deg")
                if not math.isnan(R_sh_angle): put(f"R shoulder angle: {R_sh_angle:.1f} deg")
                if not math.isnan(L_el_angle): put(f"L elbow angle:    {L_el_angle:.1f} deg")
                if not math.isnan(R_el_angle): put(f"R elbow angle:    {R_el_angle:.1f} deg")
                if not math.isnan(L_kn_angle): put(f"L knee angle:     {L_kn_angle:.1f} deg")
                if not math.isnan(R_kn_angle): put(f"R knee angle:     {R_kn_angle:.1f} deg")

                # wrist speeds (EMA)
                Lw_state = joint_states.get(IDX["LEFT_WRIST"])
                Rw_state = joint_states.get(IDX["RIGHT_WRIST"])
                if Lw_state and Lw_state.valid and Lw_state.speed_ema is not None:
                    put(f"L wrist speed:    {Lw_state.speed_ema:.3f} m/s")
                if Rw_state and Rw_state.valid and Rw_state.speed_ema is not None:
                    put(f"R wrist speed:    {Rw_state.speed_ema:.3f} m/s")

            # FPS overlay
            now = time.time()
            dt = max(now - last_frame_t, 1e-6)
            last_frame_t = now
            fps = 1.0 / dt
            fps_ema = 0.9 * fps_ema + 0.1 * fps

            cv2.putText(out, f"FPS: {fps_ema:.1f}", (10, out.shape[0] - 15),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(out, f"FPS: {fps_ema:.1f}", (10, out.shape[0] - 15),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2, cv2.LINE_AA)

            cv2.imshow(WIN_NAME, out)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q") or key == 27:
                break

    pose.close()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
