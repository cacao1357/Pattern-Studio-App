"""CUDA-first inference for the local TGS-Net v3 + C2F Refiner line-art pipeline."""

from hashlib import file_digest
import importlib.util
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image

from app.config import PROJECT_ROOT
from app.schemas.contracts import ProcessingError
from app.services.lineart import LineartResult, _flatten_rgb


MODEL_DIR = PROJECT_ROOT / "model"
MODEL_VERSION = "lineart-tgs-v3-prod12k-c2f-v1"
MODEL_SHA256 = "d1aa5c94e666ef25b08f49792e8ba30e0eb03bae49321215073cded62991c144"
REFINER_SHA256 = "decb6d9956b63be3f2837b72f77de38f3fde27cd9b2be83f872c4cb2e6de028c"
INFERENCE_SPEC = {
    "architecture": "gts-v3-hrnet18",
    "family": "gts_v3",
    "decoder_class": "TextureGatedNetV3",
    "encoder": "tu-hrnet_w18",
    "input_size": 512,
    "input_channels": 3,
    "output_channels": 1,
    "normalization_mean": [0.485, 0.456, 0.406],
    "normalization_std": [0.229, 0.224, 0.225],
    "threshold": 0.5,
    "gate_alpha": 1.0,
    "gate_beta": 1.0,
    "output": "white_background_black_lines",
}
GATE_ALPHA = 1.0
GATE_BETA = 1.0
TILE_STRIDE = 256
C2F_MIN_LONG_SIDE = 1024
C2F_TILE_STRIDE = 384
C2F_BATCH_SIZE = 4
CPU_MAX_THREADS = 4


def _is_lfs_pointer(path: Path) -> bool:
    return path.stat().st_size < 1024 and path.read_bytes().startswith(b"version https://git-lfs.github.com/spec/v1")


def model_capability() -> dict:
    """Check prerequisites without importing ML runtimes or loading checkpoints.

    This is not an inference or CUDA readiness test. The worker still validates
    checkpoint integrity and reports runtime failures when a task is executed.
    """
    result = {"available": False, "reason": None, "checked": "prerequisites_only"}
    try:
        weights = MODEL_DIR / "model.pt"
        refiner = MODEL_DIR / "refiner.pt"
        config_path = MODEL_DIR / "inference.json"
        if (
            not weights.is_file()
            or not refiner.is_file()
            or not config_path.is_file()
            or weights.stat().st_size == 0
            or refiner.stat().st_size == 0
        ):
            return {**result, "reason": "model_files_missing"}
        # A Git LFS pointer is not an installed checkpoint. Read only a small
        # header when the file is small, never hash/load the weights in /health.
        if _is_lfs_pointer(weights) or _is_lfs_pointer(refiner):
            return {**result, "reason": "model_files_missing"}
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError):
            return {**result, "reason": "model_config_invalid"}
        if not isinstance(config, dict) or any(config.get(key) != value for key, value in INFERENCE_SPEC.items()):
            return {**result, "reason": "model_config_invalid"}
        if any(importlib.util.find_spec(name) is None for name in ("torch", "segmentation_models_pytorch")):
            return {**result, "reason": "dependencies_missing"}
        return {**result, "available": True}
    except (OSError, ImportError, ValueError, RuntimeError):
        return {**result, "reason": "model_check_failed"}


def _load_verified_state(torch, path: Path, expected_sha256: str, label: str):
    try:
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected_sha256:
                raise ValueError
            stream.seek(0)
            return torch.load(stream, map_location="cpu", weights_only=True)
    except (OSError, ValueError, RuntimeError, EOFError):
        raise ProcessingError(
            "LINEART_MODEL_UNAVAILABLE", f"model/{path.name} does not match the supplied {label} checkpoint.",
        ) from None


def _predict_c2f(
    torch,
    F,
    stage1_model,
    rgb: Image.Image,
    mean: np.ndarray,
    std: np.ndarray,
    size: int,
    device: str,
    refiner_path: Path,
    refiner_cls,
) -> tuple[np.ndarray, str]:
    """Route 2B Coarse-to-Fine refinement for high-res (>1024px) inputs."""
    rgb_512 = np.asarray(rgb.resize((size, size), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    rgb_512 = (rgb_512 - mean) / std
    x_global = torch.from_numpy(rgb_512.transpose(2, 0, 1)[None].copy()).to(device)
    out = stage1_model(x_global, return_aux=True)
    p_c = torch.sigmoid(out["logits"].float())[0, 0]
    g_t = torch.sigmoid(F.interpolate(out["gate"].float(), size=(size, size), mode="bilinear", align_corners=False))[0, 0]
    p_p = torch.sigmoid(out["pat"].float())[0, 0]
    priors_512 = torch.stack([p_c, g_t, p_p], dim=0).cpu()
    del out, p_c, g_t, p_p, x_global, stage1_model
    if device == "cuda":
        torch.cuda.empty_cache()

    refiner = refiner_cls(base_ch=24)
    try:
        refiner.load_state_dict(
            _load_verified_state(torch, refiner_path, REFINER_SHA256, "C2F Refiner"),
            strict=True,
        )
    except (ValueError, RuntimeError):
        raise ProcessingError(
            "LINEART_MODEL_UNAVAILABLE", "model/refiner.pt does not match the supplied C2F Refiner checkpoint.",
        ) from None
    refiner.to(device).eval()

    arr = np.asarray(rgb, dtype=np.uint8)
    h, w = arr.shape[:2]
    priors_hw = F.interpolate(
        priors_512[None], size=(h, w), mode="bilinear", align_corners=False
    )[0].numpy()

    stride = C2F_TILE_STRIDE
    ys = list(range(0, max(1, h - size + 1), stride))
    if ys[-1] + size < h:
        ys.append(max(0, h - size))
    xs = list(range(0, max(1, w - size + 1), stride))
    if xs[-1] + size < w:
        xs.append(max(0, w - size))

    wy = np.maximum(np.hanning(size).astype(np.float32), 0.1)
    wx = np.maximum(np.hanning(size).astype(np.float32), 0.1)
    win = wy[:, None] * wx[None, :]

    acc = np.zeros((h, w), dtype=np.float32)
    wacc = np.zeros((h, w), dtype=np.float32)
    m_t = torch.tensor(mean, device=device, dtype=torch.float32).view(1, 3, 1, 1)
    s_t = torch.tensor(std, device=device, dtype=torch.float32).view(1, 3, 1, 1)

    boxes = [(y0, x0, min(y0 + size, h), min(x0 + size, w)) for y0 in ys for x0 in xs]
    batch_size = C2F_BATCH_SIZE if device == "cuda" else 1
    for start in range(0, len(boxes), batch_size):
        batch_boxes = boxes[start : start + batch_size]
        crops = []
        p_crops = []
        for y0, x0, y1, x1 in batch_boxes:
            c_rgb = np.full((size, size, 3), 255, dtype=np.uint8)
            c_rgb[: y1 - y0, : x1 - x0] = arr[y0:y1, x0:x1]
            c_pr = np.zeros((3, size, size), dtype=np.float32)
            c_pr[:, : y1 - y0, : x1 - x0] = priors_hw[:, y0:y1, x0:x1]
            crops.append(c_rgb.transpose(2, 0, 1))
            p_crops.append(c_pr)
        xt = torch.from_numpy(np.stack(crops, axis=0)).to(device).float().div_(255.0)
        xt = (xt - m_t) / s_t
        pt = torch.from_numpy(np.stack(p_crops, axis=0)).to(device)
        logits = refiner(xt, pt[:, 0:1], pt[:, 1:2], pt[:, 2:3], residual_scale=1.0)
        probs = torch.sigmoid(logits.float())[:, 0].cpu().numpy()
        for prob, (y0, x0, y1, x1) in zip(probs, batch_boxes):
            ch, cw = y1 - y0, x1 - x0
            acc[y0:y1, x0:x1] += prob[:ch, :cw] * win[:ch, :cw]
            wacc[y0:y1, x0:x1] += win[:ch, :cw]
    return acc / np.maximum(wacc, 1e-6), device


def _predict(image: Image.Image) -> tuple[np.ndarray, str]:
    try:
        config = json.loads((MODEL_DIR / "inference.json").read_text(encoding="utf-8"))
        if not isinstance(config, dict) or any(config.get(key) != value for key, value in INFERENCE_SPEC.items()):
            raise ValueError
        weights = MODEL_DIR / "model.pt"
        refiner_path = MODEL_DIR / "refiner.pt"
        if not weights.is_file() or not refiner_path.is_file():
            raise FileNotFoundError
    except (OSError, ValueError):
        raise ProcessingError(
            "LINEART_MODEL_UNAVAILABLE", "Place the supplied model.pt, refiner.pt, and inference.json in model/.",
        ) from None

    try:
        import torch
        import torch.nn.functional as F
        from app.services.texture_gated_net import TextureGatedNetV3, TileRefinerNet
    except (ImportError, OSError, RuntimeError):
        raise ProcessingError(
            "LINEART_MODEL_UNAVAILABLE",
            "Check the line-art dependencies in the Pattern Studio Python environment. See the README.",
        ) from None

    device = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(1 if device == "cuda" else min(CPU_MAX_THREADS, os.cpu_count() or 1))
    model = TextureGatedNetV3(alpha=GATE_ALPHA, beta=GATE_BETA)
    try:
        model.load_state_dict(
            _load_verified_state(torch, weights, MODEL_SHA256, "TGS-Net v3"),
            strict=True,
        )
    except (ValueError, RuntimeError):
        raise ProcessingError(
            "LINEART_MODEL_UNAVAILABLE", "model/model.pt does not match the supplied TGS-Net v3 checkpoint.",
        ) from None

    size = config["input_size"]
    rgb = _flatten_rgb(image)
    pixels = np.asarray(rgb)
    mean = np.asarray(config["normalization_mean"], dtype=np.float32)
    std = np.asarray(config["normalization_std"], dtype=np.float32)

    try:
        model.to(device).eval()
        with torch.inference_mode():
            if max(pixels.shape[:2]) > C2F_MIN_LONG_SIDE:
                return _predict_c2f(
                    torch, F, model, rgb, mean, std, size, device, refiner_path, TileRefinerNet,
                )

            def predict_tile(tile):
                normalized = (tile.astype(np.float32) / 255 - mean) / std
                tensor = torch.from_numpy(normalized.transpose(2, 0, 1).copy())[None].to(device)
                return model(tensor).sigmoid()[0, 0].cpu().numpy(), device

            return _predict_tiles(pixels, predict_tile, size)
    except torch.cuda.OutOfMemoryError:
        raise ProcessingError(
            "LINEART_MODEL_GPU_OOM", "GPU memory allocation failed; release competing GPU work and retry.",
        ) from None


def _predict_tiles(pixels, predict_tile, size=512):
    """Edge-pad small inputs; taper-blend native-scale tile probabilities."""
    height, width = pixels.shape[:2]
    padded = np.pad(pixels, ((0, max(0, size - height)),
                            (0, max(0, size - width)), (0, 0)), mode="edge")

    def positions(length):
        return sorted(set([*range(0, length - size + 1, TILE_STRIDE), length - size]))

    probability = np.zeros(padded.shape[:2], dtype=np.float32)
    counts = np.zeros(padded.shape[:2], dtype=np.float32)
    edge = max(1, size // 8)
    ramp = np.ones(size, dtype=np.float32)
    ramp[:edge] = np.linspace(1e-3, 1, edge, dtype=np.float32)
    ramp[-edge:] = ramp[:edge][::-1]
    taper = np.outer(ramp, ramp)
    device = "cpu"
    for top in positions(padded.shape[0]):
        for left in positions(padded.shape[1]):
            tile, device = predict_tile(padded[top:top + size, left:left + size])
            probability[top:top + size, left:left + size] += tile * taper
            counts[top:top + size, left:left + size] += taper
    probability /= counts
    return probability[:height, :width].copy(), device


def extract_model_lineart(image: Image.Image) -> LineartResult:
    prediction, device = _predict(image)
    probability = Image.fromarray(prediction).resize(image.size, Image.Resampling.BILINEAR)
    threshold = INFERENCE_SPEC["threshold"]
    ink = np.asarray(probability) >= threshold
    alpha = Image.fromarray(ink.astype(np.uint8) * 255)
    result = Image.new("RGBA", image.size)
    result.putalpha(alpha)
    used_c2f = max(image.size) > C2F_MIN_LONG_SIDE
    return LineartResult(result, {
        "algorithm": MODEL_VERSION,
        "model_sha256": MODEL_SHA256,
        "refiner_sha256": REFINER_SHA256 if used_c2f else None,
        "inference_device": device,
        "inference_mode": "c2f-refiner" if used_c2f else "stage1-tiled",
        "input_size": INFERENCE_SPEC["input_size"],
        "resize": "global-512-c2f-hann-tiled" if used_c2f else "native-scale-edge-pad-overlap-taper",
        "tile_stride": C2F_TILE_STRIDE if used_c2f else TILE_STRIDE,
        "gate_alpha": GATE_ALPHA,
        "gate_beta": GATE_BETA,
        "threshold": threshold,
        "background": "transparent",
        "ink_ratio": round(float(ink.mean()), 4),
    })
