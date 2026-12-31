"""Step 6 - FRAME: decide how each shot is framed in 9:16.

  split clip into shots (scene cuts) -> detect faces ~2x per second -> per shot pick a layout:
    1 face                         -> single  : 9:16 crop centred on the face
    2 faces far apart (left/right) -> stacked : left person on top, right person below
    2 faces close together         -> single  : crop centred on both
    0 or 3+ faces                  -> wide    : whole frame over a blurred background

Output: clip_N/frame.json {width, height, segments:[{start, end, layout, crops:[[x,y,w,h],...]}]}
        (times relative to the trimmed clip, i.e. 0 = clip start)
"""
from __future__ import annotations

import os
import statistics
from collections import Counter

import cv2

from utils import log as logs
from utils import video_layout as video_layouts
from utils.faces import FaceDetector
from utils.progress import clip_label

log = logs.get("frame")
SAMPLE_FPS = 4          # frames per second examined for scene cuts
FACE_EVERY = 2          # run face detection on every 2nd sample (=2 fps)
CUT_THRESHOLD = 0.45    # histogram distance that counts as a shot change
MIN_SHOT = 1.2          # shots shorter than this inherit the previous layout
MIN_FACE_H = 0.07       # ignore faces smaller than 7% of frame height
STACK_ASPECT = 1080 / 960


def _suggested_layout_enabled() -> bool:
    value = os.getenv("USE_SUGGESTED_VIDEO_LAYOUT", "true").strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(
        "USE_SUGGESTED_VIDEO_LAYOUT must be a boolean "
        "(true/false, yes/no, on/off, or 1/0)"
    )


def _even(v) -> int:
    return int(round(v / 2)) * 2


def _clamp(v, lo, hi):
    return max(lo, min(v, hi))


# ---------------------------------------------------------------- layout maths (pure functions)
def single_crop(cx: float, W: int, H: int) -> list[int]:
    """Compute a 9:16 crop centred horizontally around `cx`."""
    cw = min(_even(H * 9 / 16), _even(W))
    x = _clamp(cx - cw / 2, 0, W - cw)
    return [_even(x), 0, cw, _even(H)]


def stacked_crops(left, right, W, H) -> list[list[int]]:
    """left/right = (cx, cy, face_h). Returns [top_crop, bottom_crop] each with 1080:960 aspect."""
    split = (left[0] + right[0]) / 2
    cw = min(split, W - split, H * STACK_ASPECT)
    ch = cw / STACK_ASPECT
    crops = []
    for (cx, cy, fh), lo, hi in ((left, 0, split), (right, split, W)):
        x = _clamp(cx - cw / 2, lo, hi - cw)
        y = _clamp(cy + 0.10 * ch - ch / 2, 0, H - ch)   # face slightly above centre
        crops.append([_even(x), _even(y), _even(cw), _even(ch)])
    return crops


def _centre(f):
    x, y, w, h = f[:4]
    return x + w / 2, y + h / 2, h


def _two_people_stats(faces: list[list]):
    pairs = [sorted(f, key=lambda z: z[0])[:2] if len(f) >= 2 else None for f in faces]
    pairs = [p for p in pairs if p]
    if not pairs:
        return None
    left_pts = [_centre(p[0]) for p in pairs]
    right_pts = [_centre(p[1]) for p in pairs]
    left = tuple(statistics.median(v[i] for v in left_pts) for i in range(3))
    right = tuple(statistics.median(v[i] for v in right_pts) for i in range(3))
    span = statistics.median(p[1][0] + p[1][2] - p[0][0] for p in pairs)
    return left, right, span


def _one_person_cx(faces: list[list], width: int) -> float:
    cs = [_centre(max(f, key=lambda z: z[2] * z[3]))[0] for f in faces if f]
    return statistics.median(cs) if cs else width / 2


def decide(samples: list[list], W: int, H: int, forced: str = "auto", detector_ok: bool = True) -> dict:
    """samples: list of face lists [(x,y,w,h,score),...] for one shot. Returns {layout, crops}."""
    faces = [[f for f in s if f[3] >= MIN_FACE_H * H and f[4] >= 0.6] for s in samples]
    counts = Counter(min(len(f), 3) for f in faces)
    n = counts.most_common(1)[0][0] if counts else 0
    vertical_source = W / H <= 9 / 16 + 0.02

    if forced in ("wide", "stacked", "single") and vertical_source:
        log.warning(f"forced {forced} layout on a vertical source")

    if forced == "wide":
        return {"layout": "wide", "crops": []}
    if forced == "stacked":
        tp = _two_people_stats(faces)
        if tp:
            return {"layout": "stacked", "crops": stacked_crops(tp[0], tp[1], W, H)}
        # no 2 faces found: assume a left/right split screen
        return {"layout": "stacked", "crops": stacked_crops((W / 4, H / 2, 0), (3 * W / 4, H / 2, 0), W, H)}
    if forced == "single":
        return {"layout": "single", "crops": [single_crop(_one_person_cx(faces, W), W, H)]}

    if vertical_source or not detector_ok or n == 0 or n >= 3:
        return {"layout": "wide", "crops": []}
    if n == 1:
        return {"layout": "single", "crops": [single_crop(_one_person_cx(faces, W), W, H)]}
    left, right, span = _two_people_stats(faces)
    if span <= H * 9 / 16 * 0.9:  # both fit in one vertical crop
        return {"layout": "single", "crops": [single_crop((left[0] + right[0]) / 2, W, H)]}
    return {"layout": "stacked", "crops": stacked_crops(left, right, W, H)}


def _similar(a, b, W) -> bool:
    if a["layout"] != b["layout"] or len(a["crops"]) != len(b["crops"]):
        return False
    return all(abs(p[0] - q[0]) < 0.04 * W and abs(p[1] - q[1]) < 0.04 * W for p, q in zip(a["crops"], b["crops"]))


def build_segments(shots, W, H, forced, detector_ok) -> list[dict]:
    """shots: [(start, end, samples)] -> merged segment list."""
    segs = []
    for start, end, samples in shots:
        d = decide(samples, W, H, forced, detector_ok)
        if segs and end - start < MIN_SHOT:          # too short to judge: keep previous framing
            d = {k: segs[-1][k] for k in ("layout", "crops")}
        if segs and _similar(segs[-1], d, W):
            segs[-1]["end"] = end
        else:
            segs.append({"start": start, "end": end, **d})
    return segs


def _resolve_shot_composition(video_type: str, faces: list, width: int, height: int) -> tuple[str, str, list[dict]]:
    selected_type = video_type
    layout_name = video_layouts.choose_layout(video_type, len(faces))
    if layout_name is None:
        selected_type = "general"
        layout_name = video_layouts.LAYOUTS["general"]["default_layout"]
    regions = video_layouts.compose_regions(selected_type, layout_name, faces, width, height)
    if regions is None:
        selected_type = "general"
        layout_name = video_layouts.LAYOUTS["general"]["default_layout"]
        regions = video_layouts.compose_regions(selected_type, layout_name, faces, width, height)
    if regions is None:
        regions = [{
            "source": "main_video",
            "x": 0,
            "y": 0,
            "width": 1,
            "height": 1,
            "crop": video_layouts._cover_crop(width, height, 1080 / 1920),
            "element_id": "main_video",
        }]
    return selected_type, layout_name, regions


def build_video_segments(shots, W: int, H: int, video_type: str, detector_ok: bool) -> list[dict]:
    """Build per-shot normalized compositions, independently cropping each detected element."""
    stacked_names = {
        "two_person_vertical",
        "interviewer_guest",
        "reaction_vertical",
        "presenter_screen",
        "gameplay_facecam",
    }
    segs = []
    for start, end, samples in shots:
        faces = video_layouts.face_elements(samples, H, W) if detector_ok else []
        if not faces and video_type in ("general", "presentation"):
            current = {
                "start": start,
                "end": end,
                "layout": "wide",
                "crops": [],
            }
            if segs and end - start < MIN_SHOT:
                current = {k: v for k, v in segs[-1].items() if k not in ("start", "end")}
                current = {"start": start, "end": end, **current}
            if segs and segs[-1]["layout"] == "wide" and current["layout"] == "wide":
                segs[-1]["end"] = end
            else:
                segs.append(current)
            continue
        selected_type, layout_name, regions = _resolve_shot_composition(video_type, faces, W, H)
        conventional_layout = "stacked" if layout_name in stacked_names else "single"
        composition = {"video_type": selected_type, "layout": layout_name, "regions": regions}
        if segs and end - start < MIN_SHOT:
            previous = segs[-1]
            conventional_layout = previous["layout"]
            composition = previous["composition"]
        current = {
            "start": start,
            "end": end,
            "layout": conventional_layout,
            "crops": [],
            "composition": composition,
        }
        if segs and _similar_composition(segs[-1], current, W):
            segs[-1]["end"] = end
        else:
            segs.append(current)
    return segs


def build_auto_segments(shots, W, H, video_type, detector_ok, suggested_layouts=True) -> list[dict]:
    """Select video-type suggested segments or legacy face-based auto segments."""
    if suggested_layouts:
        return build_video_segments(shots, W, H, video_type, detector_ok)
    return build_segments(shots, W, H, "auto", detector_ok)


def _similar_composition(a: dict, b: dict, W: int) -> bool:
    first, second = a["composition"], b["composition"]
    if first["layout"] != second["layout"]:
        return False
    regions_a, regions_b = first["regions"], second["regions"]
    if len(regions_a) != len(regions_b):
        return False
    return all(
        abs(region_a["crop"][axis] - region_b["crop"][axis]) < 0.04 * W
        for region_a, region_b in zip(regions_a, regions_b)
        for axis in (0, 1)
    )


# ---------------------------------------------------------------- video analysis
def analyse(path, t0, t1, detector: FaceDetector, step=None):
    """Return (W, H, shots) where shots = [(start, end, [faces per sample])], times relative to t0."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"cannot open {path}")
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.set(cv2.CAP_PROP_POS_MSEC, t0 * 1000)
    next_t, prev_hist, i = t0, None, 0
    cuts, samples = [0.0], []           # samples: (t_rel, faces or None)
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if t > t1:
            break
        if t + 1e-3 < next_t:
            continue
        next_t += 1 / SAMPLE_FPS
        rel = max(0.0, t - t0)
        small = cv2.resize(frame, (160, max(1, int(160 * H / W))))
        hist = cv2.calcHist([cv2.cvtColor(small, cv2.COLOR_BGR2HSV)], [0, 1], None, [32, 32], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        if prev_hist is not None and cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA) > CUT_THRESHOLD:
            if rel - cuts[-1] >= 0.5:
                cuts.append(rel)
        prev_hist = hist
        faces = detector.detect(frame) if (detector.available and i % FACE_EVERY == 0) else None
        samples.append((rel, faces))
        i += 1
        if step:
            step.fraction(rel / max(t1 - t0, 0.1), label=f"{rel:.0f}/{t1 - t0:.0f}s, {len(cuts) - 1} cuts")
    cap.release()
    dur = t1 - t0
    bounds = cuts + [dur]
    shots = []
    for a, b in zip(bounds, bounds[1:]):
        if b - a <= 0:
            continue
        shots.append((round(a, 2), round(b, 2), [f for t, f in samples if a <= t < b and f is not None]))
    return W, H, shots


def _save_video_layout(job, n: int, video_type: str, segs: list[dict], suggested_layouts: bool) -> None:
    video_layout_path = job.clip_dir(n) / "video_layout.json"
    if suggested_layouts:
        schema = {
            "default_layout": video_layouts.LAYOUTS[video_type]["default_layout"],
            "layouts": dict(video_layouts.LAYOUTS[video_type]["layouts"]),
            "segments": [{"start": sg["start"], "end": sg["end"], **sg["composition"]} for sg in segs],
        }
        schema["layouts"].setdefault("smart_crop", video_layouts.LAYOUTS["general"]["layouts"]["smart_crop"])
        job.save({video_type: schema}, f"clip_{n}", "video_layout.json")
    elif video_layout_path.exists():
        video_layout_path.unlink()


def run(job, clip: dict) -> None:
    """Detect shots/faces in a clip and save its 9:16 framing plan."""
    s, n = job.settings, clip["index"]
    key = f"clip_{n}.frame"
    video_layout_path = job.clip_dir(n) / "video_layout.json"
    suggested_layouts = s.layout == "auto" and _suggested_layout_enabled()
    if job.should_skip(key):
        layout_mode_matches = s.layout != "auto"
        if s.layout == "auto":
            previous_frame = job.load(f"clip_{n}", "frame.json", default={})
            layout_mode_matches = previous_frame.get("suggested_video_layout_enabled", True) == suggested_layouts
        if layout_mode_matches and (not suggested_layouts or video_layout_path.exists()):
            log.info(f"clip {n}: framing already decided - skipping")
            with job.pipe.step("frame", clip_label(clip, cached=True)):
                return
    meta = job.clip_meta(n)
    video_info = job.load("info.json", default={})
    video_type = video_layouts.classify_video(video_info)
    with job.pipe.step("frame", clip_label(clip)) as step:
        detector = FaceDetector(s.models_dir)
        W, H, shots = analyse(job.clip_dir(n) / "source.mp4", meta["trim_start"], meta["trim_end"], detector, step)
        if s.layout == "auto":
            segs = build_auto_segments(shots, W, H, video_type, detector.available, suggested_layouts)
        else:
            segs = build_segments(shots, W, H, s.layout, detector.available)
        if segs:
            segs[-1]["end"] = round(meta["trim_end"] - meta["trim_start"], 2)
    job.save(
        {
            "width": W,
            "height": H,
            "video_type": video_type,
            "suggested_video_layout_enabled": suggested_layouts,
            "segments": segs,
        },
        f"clip_{n}",
        "frame.json",
    )
    _save_video_layout(job, n, video_type, segs, suggested_layouts)
    summary = Counter(sg.get("composition", {}).get("layout", sg["layout"]) for sg in segs)
    log.info(
        f"clip {n}: {len(shots)} shots -> {len(segs)} segments "
        + ", ".join(f"{k}x{v}" for k, v in summary.items())
    )
    for sg in segs:
        name = sg.get("composition", {}).get("layout", sg["layout"])
        regions = sg.get("composition", {}).get("regions", sg["crops"])
        log.debug(f"  {sg['start']:6.2f}-{sg['end']:6.2f}s {name:<24} {regions}")
    job.state.mark(key, layouts=dict(summary))


if __name__ == "__main__":
    from utils.job import standalone
    standalone("frame", run, per_clip=True)
