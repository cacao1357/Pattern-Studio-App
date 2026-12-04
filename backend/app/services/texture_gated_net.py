"""Inference structures for TGS-Net v3 and the Route 2B C2F tile refiner.

Self-contained deployment adaptation of the training project's ``scripts/gts_v3.py``,
``scripts/gts_v2.py``, ``scripts/gts_net.py``, and ``scripts/c2f_refiner.py``.
No pretrained encoder download or training-project import is needed.
"""

from __future__ import annotations

import math

import segmentation_models_pytorch as smp
import torch
import torch.nn as nn
import torch.nn.functional as F


IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
LUMA_WEIGHTS = (0.299, 0.587, 0.114)
V3_PRIOR_CHANNELS = (
    "lum",
    "fine",
    "mid",
    "grad",
    "spread",
    "lcn5",
    "lcn15",
    "coh3",
    "coh7",
    "chroma_grad",
    "chroma_lcn9",
    "chroma_coh5",
)

_KERNEL_CACHE: dict[tuple, torch.Tensor | tuple[torch.Tensor, torch.Tensor]] = {}


def _gaussian_kernel(size: int, sigma: float, device, dtype) -> torch.Tensor:
    key = ("gauss", size, sigma, str(device), str(dtype))
    if key not in _KERNEL_CACHE:
        axis = torch.arange(size, dtype=torch.float64) - (size - 1) / 2.0
        one = torch.exp(-(axis ** 2) / (2.0 * sigma ** 2))
        one = one / one.sum()
        kernel = (one[:, None] * one[None, :]).to(device=device, dtype=dtype)[None, None]
        _KERNEL_CACHE[key] = kernel
    return _KERNEL_CACHE[key]


def _sobel_kernels(device, dtype) -> tuple[torch.Tensor, torch.Tensor]:
    key = ("sobel", str(device), str(dtype))
    if key not in _KERNEL_CACHE:
        kx = torch.tensor([[-1.0, 0.0, 1.0], [-2.0, 0.0, 2.0], [-1.0, 0.0, 1.0]])
        ky = torch.tensor([[-1.0, -2.0, -1.0], [0.0, 0.0, 0.0], [1.0, 2.0, 1.0]])
        _KERNEL_CACHE[key] = (
            kx.to(device=device, dtype=dtype)[None, None],
            ky.to(device=device, dtype=dtype)[None, None],
        )
    return _KERNEL_CACHE[key]


def luminance(x_norm: torch.Tensor, mean=IMAGENET_MEAN, std=IMAGENET_STD) -> torch.Tensor:
    m = torch.tensor(mean, device=x_norm.device, dtype=x_norm.dtype)[None, :, None, None]
    s = torch.tensor(std, device=x_norm.device, dtype=x_norm.dtype)[None, :, None, None]
    w = torch.tensor(LUMA_WEIGHTS, device=x_norm.device, dtype=x_norm.dtype)[None, :, None, None]
    return ((x_norm * s + m) * w).sum(dim=1, keepdim=True)


def high_frequency_features(lum: torch.Tensor) -> torch.Tensor:
    device, dtype = lum.device, lum.dtype
    blur3 = F.conv2d(F.pad(lum, (1, 1, 1, 1), mode="replicate"), _gaussian_kernel(3, 0.8, device, dtype))
    blur9 = F.conv2d(F.pad(lum, (4, 4, 4, 4), mode="replicate"), _gaussian_kernel(9, 2.0, device, dtype))
    fine = (lum - blur3).abs()
    mid = (lum - blur9).abs()
    kx, ky = _sobel_kernels(device, dtype)
    padded = F.pad(lum, (1, 1, 1, 1), mode="replicate")
    grad = torch.sqrt(F.conv2d(padded, kx) ** 2 + F.conv2d(padded, ky) ** 2 + 1e-12)
    mean5 = F.avg_pool2d(F.pad(lum, (2, 2, 2, 2), mode="replicate"), 5, stride=1)
    mean5_sq = F.avg_pool2d(F.pad(lum ** 2, (2, 2, 2, 2), mode="replicate"), 5, stride=1)
    spread = (mean5_sq - mean5 ** 2).clamp_min(0).add(1e-12).sqrt()
    return torch.cat([lum, fine, mid, grad, spread], dim=1)


def _local_contrast_norm(lum: torch.Tensor, window: int, eps: float = 0.03) -> torch.Tensor:
    pad = window // 2
    mean = F.avg_pool2d(F.pad(lum, (pad, pad, pad, pad), mode="replicate"), window, stride=1)
    mean_sq = F.avg_pool2d(F.pad(lum * lum, (pad, pad, pad, pad), mode="replicate"), window, stride=1)
    std = (mean_sq - mean * mean).clamp_min(0.0).add(1e-12).sqrt()
    lcn = (lum - mean) / (std + eps)
    return lcn.clamp(-4.0, 4.0) * 0.25


def _structure_tensor_coherence(lum: torch.Tensor, window: int, sigma: float) -> torch.Tensor:
    device, dtype = lum.device, lum.dtype
    kx, ky = _sobel_kernels(device, dtype)
    padded = F.pad(lum, (1, 1, 1, 1), mode="replicate")
    gx = F.conv2d(padded, kx)
    gy = F.conv2d(padded, ky)

    k = _gaussian_kernel(window, sigma, device, dtype)
    p = window // 2
    jxx = F.conv2d(F.pad(gx * gx, (p, p, p, p), mode="replicate"), k)
    jyy = F.conv2d(F.pad(gy * gy, (p, p, p, p), mode="replicate"), k)
    jxy = F.conv2d(F.pad(gx * gy, (p, p, p, p), mode="replicate"), k)

    trace = jxx + jyy
    aniso = torch.sqrt((jxx - jyy) ** 2 + 4.0 * (jxy ** 2) + 1e-12)
    return (aniso / (trace + 1e-4)).clamp(0.0, 1.0)


def structure_contrast_features(
    x_norm: torch.Tensor,
    mean=IMAGENET_MEAN,
    std=IMAGENET_STD,
) -> torch.Tensor:
    """Compute 9-channel zero-parameter luminance physics prior in float32."""
    orig_dtype = x_norm.dtype
    with torch.amp.autocast(device_type=x_norm.device.type, enabled=False):
        x_f32 = x_norm.float()
        lum = luminance(x_f32, mean, std)
        hf5 = high_frequency_features(lum)
        lcn5 = _local_contrast_norm(lum, window=5)
        lcn15 = _local_contrast_norm(lum, window=15)
        coh3 = _structure_tensor_coherence(lum, window=5, sigma=1.0)
        coh7 = _structure_tensor_coherence(lum, window=9, sigma=2.2)
        prior = torch.cat([hf5, lcn5, lcn15, coh3, coh7], dim=1)
    return prior.to(dtype=orig_dtype)


def _di_zenzo_coherence(
    lum: torch.Tensor,
    rg: torch.Tensor,
    by: torch.Tensor,
    window: int = 7,
    sigma: float = 1.6,
) -> torch.Tensor:
    device, dtype = lum.device, lum.dtype
    kx, ky = _sobel_kernels(device, dtype)

    def _grads(ch: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        p = F.pad(ch, (1, 1, 1, 1), mode="replicate")
        return F.conv2d(p, kx), F.conv2d(p, ky)

    gxl, gyl = _grads(lum)
    gxr, gyr = _grads(rg)
    gxb, gyb = _grads(by)

    dxx = gxl * gxl + 0.75 * (gxr * gxr + gxb * gxb)
    dyy = gyl * gyl + 0.75 * (gyr * gyr + gyb * gyb)
    dxy = gxl * gyl + 0.75 * (gxr * gyr + gxb * gyb)

    k = _gaussian_kernel(window, sigma, device, dtype)
    p = window // 2
    jxx = F.conv2d(F.pad(dxx, (p, p, p, p), mode="replicate"), k)
    jyy = F.conv2d(F.pad(dyy, (p, p, p, p), mode="replicate"), k)
    jxy = F.conv2d(F.pad(dxy, (p, p, p, p), mode="replicate"), k)

    trace = jxx + jyy
    aniso = torch.sqrt((jxx - jyy) ** 2 + 4.0 * (jxy ** 2) + 1e-12)
    return (aniso / (trace + 1e-4)).clamp(0.0, 1.0)


def chroma_structure_features(
    x_norm: torch.Tensor,
    mean=IMAGENET_MEAN,
    std=IMAGENET_STD,
) -> torch.Tensor:
    """Compute 12-channel zero-parameter luminance + chromatic physics prior in float32."""
    orig_dtype = x_norm.dtype
    with torch.amp.autocast(device_type=x_norm.device.type, enabled=False):
        x_f32 = x_norm.float()
        m = torch.tensor(mean, device=x_f32.device, dtype=torch.float32).view(1, 3, 1, 1)
        s = torch.tensor(std, device=x_f32.device, dtype=torch.float32).view(1, 3, 1, 1)
        rgb = (x_f32 * s + m).clamp(0.0, 1.0)

        lum = luminance(x_f32, mean, std)
        hf5 = high_frequency_features(lum)
        lcn5 = _local_contrast_norm(lum, window=5)
        lcn15 = _local_contrast_norm(lum, window=15)
        coh3 = _structure_tensor_coherence(lum, window=5, sigma=1.0)
        coh7 = _structure_tensor_coherence(lum, window=9, sigma=2.2)

        r_ch, g_ch, b_ch = rgb[:, 0:1], rgb[:, 1:2], rgb[:, 2:3]
        rg = r_ch - g_ch
        by = 0.5 * (r_ch + g_ch) - b_ch

        kx, ky = _sobel_kernels(x_f32.device, torch.float32)
        p_rg = F.pad(rg, (1, 1, 1, 1), mode="replicate")
        p_by = F.pad(by, (1, 1, 1, 1), mode="replicate")
        gx_rg, gy_rg = F.conv2d(p_rg, kx), F.conv2d(p_rg, ky)
        gx_by, gy_by = F.conv2d(p_by, kx), F.conv2d(p_by, ky)
        c_mag = torch.sqrt(gx_rg * gx_rg + gy_rg * gy_rg + gx_by * gx_by + gy_by * gy_by + 1e-12)
        chroma_grad = torch.tanh(2.5 * c_mag)

        rg_lcn = _local_contrast_norm(rg, window=9, eps=0.025)
        by_lcn = _local_contrast_norm(by, window=9, eps=0.025)
        chroma_lcn9 = torch.sqrt(rg_lcn * rg_lcn + by_lcn * by_lcn + 1e-12).clamp(0.0, 1.0)

        chroma_coh5 = _di_zenzo_coherence(lum, rg, by, window=7, sigma=1.6)
        prior = torch.cat(
            [hf5, lcn5, lcn15, coh3, coh7, chroma_grad, chroma_lcn9, chroma_coh5], dim=1
        )
    return prior.to(dtype=orig_dtype)


class _SEBlock(nn.Module):
    def __init__(self, channels: int, reduction: int = 4):
        super().__init__()
        hidden = max(8, channels // reduction)
        self.fc = nn.Sequential(
            nn.AdaptiveAvgPool2d(1),
            nn.Conv2d(channels, hidden, 1),
            nn.SiLU(inplace=True),
            nn.Conv2d(hidden, channels, 1),
            nn.Sigmoid(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x * self.fc(x)


class _MultiScaleContextBlock(nn.Module):
    def __init__(self, channels: int):
        super().__init__()
        self.dw1 = nn.Conv2d(channels, channels, 3, padding=1, dilation=1, groups=channels, bias=False)
        self.dw2 = nn.Conv2d(channels, channels, 3, padding=2, dilation=2, groups=channels, bias=False)
        self.dw4 = nn.Conv2d(channels, channels, 3, padding=4, dilation=4, groups=channels, bias=False)
        self.bn_cat = nn.BatchNorm2d(channels * 3)
        self.act = nn.SiLU(inplace=True)
        self.pw = nn.Sequential(
            nn.Conv2d(channels * 3, channels, 1, bias=False),
            nn.BatchNorm2d(channels),
            nn.SiLU(inplace=True),
        )
        self.se = _SEBlock(channels)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = torch.cat([self.dw1(x), self.dw2(x), self.dw4(x)], dim=1)
        y = self.pw(self.act(self.bn_cat(y)))
        return x + self.se(y)


class CrossGatedDualBranch(nn.Module):
    def __init__(
        self,
        f2_channels: int,
        f4_channels: int,
        dec_channels: int,
        prior_channels: int = len(V3_PRIOR_CHANNELS),
        mid_channels: int = 48,
        pat_channels: int = 28,
    ):
        super().__init__()
        trunk_in = f2_channels + f4_channels + dec_channels + 2 * prior_channels
        self.stem = nn.Sequential(
            nn.Conv2d(trunk_in, mid_channels, 3, padding=1, bias=False),
            nn.BatchNorm2d(mid_channels),
            nn.SiLU(inplace=True),
        )
        self.context = _MultiScaleContextBlock(mid_channels)

        self.tex_head = nn.Sequential(
            nn.Conv2d(mid_channels, mid_channels // 2, 3, padding=1, bias=False),
            nn.BatchNorm2d(mid_channels // 2),
            nn.SiLU(inplace=True),
            nn.Conv2d(mid_channels // 2, 1, 1),
        )
        nn.init.constant_(self.tex_head[-1].bias, -4.0)

        self.film_head = nn.Conv2d(mid_channels, dec_channels * 2, 1)
        nn.init.zeros_(self.film_head.weight)
        nn.init.zeros_(self.film_head.bias)

        pat_in = mid_channels + dec_channels + 8 + 1
        self.pat_head = nn.Sequential(
            nn.Conv2d(pat_in, pat_channels, 3, padding=1, bias=False),
            nn.BatchNorm2d(pat_channels),
            nn.SiLU(inplace=True),
            nn.Conv2d(pat_channels, pat_channels, 3, padding=1, bias=False),
            nn.BatchNorm2d(pat_channels),
            nn.SiLU(inplace=True),
            nn.Conv2d(pat_channels, 1, 1),
        )
        nn.init.constant_(self.pat_head[-1].bias, -2.5)

    def forward(
        self,
        f2: torch.Tensor,
        f4: torch.Tensor,
        f_dec: torch.Tensor,
        prior: torch.Tensor,
    ) -> dict[str, torch.Tensor]:
        half_hw = f2.shape[-2:]
        full_hw = f_dec.shape[-2:]

        f4_up = F.interpolate(f4, size=half_hw, mode="bilinear", align_corners=False)
        dec_down = F.avg_pool2d(f_dec, 2) if f_dec.shape[-2:] != half_hw else f_dec
        if dec_down.shape[-2:] != half_hw:
            dec_down = F.interpolate(dec_down, size=half_hw, mode="bilinear", align_corners=False)

        prior_avg = F.avg_pool2d(prior, 2)
        prior_max = F.max_pool2d(prior, 2)
        if prior_avg.shape[-2:] != half_hw:
            prior_avg = F.interpolate(prior_avg, size=half_hw, mode="bilinear", align_corners=False)
            prior_max = F.interpolate(prior_max, size=half_hw, mode="bilinear", align_corners=False)

        feat_half = self.context(self.stem(torch.cat([f2, f4_up, dec_down, prior_avg, prior_max], dim=1)))
        tex_logits = self.tex_head(feat_half)

        film = F.interpolate(self.film_head(feat_half), size=full_hw, mode="bilinear", align_corners=False)
        gamma, delta = film.chunk(2, dim=1)
        gamma = 0.6 * torch.tanh(gamma)
        delta = 0.6 * torch.tanh(delta)

        feat_full = F.interpolate(feat_half, size=full_hw, mode="bilinear", align_corners=False)
        tex_prob_up = torch.sigmoid(
            F.interpolate(tex_logits, size=full_hw, mode="bilinear", align_corners=False)
        )
        fine_prior = torch.cat([prior[:, 3:4], prior[:, 5:12]], dim=1)
        if fine_prior.shape[-2:] != full_hw:
            fine_prior = F.interpolate(fine_prior, size=full_hw, mode="bilinear", align_corners=False)
        pat_logits = self.pat_head(torch.cat([feat_full, f_dec, fine_prior, tex_prob_up], dim=1))

        return {
            "tex": tex_logits,
            "pat": pat_logits,
            "film_gamma": gamma,
            "film_delta": delta,
        }


def _inv_softplus(val: float) -> float:
    return math.log(math.expm1(max(val, 1e-4)))


class TextureGatedNetV3(nn.Module):
    """TGS-Net v3: HRNet-W18 + U-Net++ + 12ch Chroma Prior + Cross-Gated Dual Branch."""

    family = "gts_v3"

    def __init__(
        self,
        encoder_name: str = "tu-hrnet_w18",
        in_channels: int = 3,
        classes: int = 1,
        branch_channels: int = 48,
        pat_channels: int = 28,
        gate_scale: float = 5.0,
        boost_scale: float = 4.0,
        alpha: float = 1.0,
        beta: float = 1.0,
        film_scale: float = 1.0,
        couple_film: bool = True,
    ):
        super().__init__()
        if classes != 1:
            raise ValueError("TGS-Net v3 only supports single-channel lineart output")
        self.line = smp.UnetPlusPlus(
            encoder_name=encoder_name,
            encoder_weights=None,
            in_channels=in_channels,
            classes=classes,
            activation=None,
        )
        enc_channels = list(self.line.encoder.out_channels)
        dec_channels = int(self.line.segmentation_head[0].in_channels)
        if len(enc_channels) < 3 or enc_channels[1] <= 0 or enc_channels[2] <= 0:
            raise ValueError(f"Encoder {encoder_name} must expose positive 1/2 and 1/4 channels: {enc_channels}")

        self.gate_stride = 2
        self.alpha = float(alpha)
        self.beta = float(beta)
        self.film_scale = float(film_scale)
        self.couple_film = bool(couple_film)

        self.raw_gate_scale = nn.Parameter(torch.tensor(_inv_softplus(float(gate_scale) - 0.5)))
        self.raw_boost_scale = nn.Parameter(torch.tensor(_inv_softplus(float(boost_scale) - 0.5)))

        self.branch = CrossGatedDualBranch(
            f2_channels=enc_channels[1],
            f4_channels=enc_channels[2],
            dec_channels=dec_channels,
            prior_channels=len(V3_PRIOR_CHANNELS),
            mid_channels=branch_channels,
            pat_channels=pat_channels,
        )
        self.register_buffer("_lum_mean", torch.tensor(IMAGENET_MEAN).view(1, 3, 1, 1), persistent=False)
        self.register_buffer("_lum_std", torch.tensor(IMAGENET_STD).view(1, 3, 1, 1), persistent=False)

    @property
    def gate_scale(self) -> torch.Tensor:
        return (0.5 + F.softplus(self.raw_gate_scale)).clamp(0.5, 10.0)

    @property
    def boost_scale(self) -> torch.Tensor:
        return (0.5 + F.softplus(self.raw_boost_scale)).clamp(0.5, 10.0)

    def _effective_film_scale(self) -> float:
        if self.couple_film and self.alpha == 0.0 and self.beta == 0.0:
            return 0.0
        return float(self.film_scale)

    def forward(self, x: torch.Tensor, return_aux: bool = False):
        features = self.line.encoder(x)
        f_dec = self.line.decoder(features)

        mean = self._lum_mean.view(-1).tolist()
        std = self._lum_std.view(-1).tolist()
        prior = chroma_structure_features(x, mean=mean, std=std)

        raw_line = self.line.segmentation_head(f_dec)
        br = self.branch(features[1], features[2], f_dec, prior)

        s_film = self._effective_film_scale()
        if s_film != 0.0:
            f_mod = f_dec * (1.0 + s_film * br["film_gamma"]) + s_film * br["film_delta"]
            line_logits = self.line.segmentation_head(f_mod)
        else:
            line_logits = raw_line

        tex_full = F.interpolate(br["tex"], size=line_logits.shape[-2:], mode="bilinear", align_corners=False)
        pat_prob = torch.sigmoid(br["pat"])
        tex_prob = torch.sigmoid(tex_full)

        k_b = self.boost_scale.to(dtype=line_logits.dtype)
        k_s = self.gate_scale.to(dtype=line_logits.dtype)
        boost = pat_prob * (self.beta * k_b)
        suppression = tex_prob * (1.0 - pat_prob) * (self.alpha * k_s)
        logits = line_logits + boost - suppression

        if return_aux:
            return {
                "logits": logits,
                "line": line_logits,
                "raw_line": raw_line,
                "gate": br["tex"],
                "pat": br["pat"],
                "suppression": suppression,
                "boost": boost,
                "prior": prior,
            }
        return logits


class _ConvBlock(nn.Module):
    def __init__(self, in_ch: int, out_ch: int):
        super().__init__()
        self.net = nn.Sequential(
            nn.Conv2d(in_ch, out_ch, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.SiLU(inplace=True),
            nn.Conv2d(out_ch, out_ch, 3, padding=1, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.SiLU(inplace=True),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


class TileRefinerNet(nn.Module):
    """Lightweight residual U-Net refiner (~0.27M params) for native high-res tiles."""

    def __init__(self, base_ch: int = 24):
        super().__init__()
        c1, c2, c3 = base_ch, base_ch * 2, base_ch * 4
        self.enc1 = _ConvBlock(11, c1)
        self.enc2 = _ConvBlock(c1, c2)
        self.bottleneck = _ConvBlock(c2, c3)
        self.dec2 = _ConvBlock(c3 + c2, c2)
        self.dec1 = _ConvBlock(c2 + c1, c1)
        self.out_conv = nn.Conv2d(c1, 1, 1)
        nn.init.zeros_(self.out_conv.weight)
        nn.init.zeros_(self.out_conv.bias)

    @staticmethod
    def _safe_logit(prob: torch.Tensor, eps: float = 1e-4) -> torch.Tensor:
        p = prob.clamp(eps, 1.0 - eps)
        return torch.log(p / (1.0 - p))

    def forward(
        self,
        x_tile: torch.Tensor,
        p_coarse: torch.Tensor,
        g_tex: torch.Tensor,
        p_pat: torch.Tensor,
        residual_scale: float = 1.0,
    ) -> torch.Tensor:
        prior = structure_contrast_features(x_tile)
        fine_prior = torch.cat([prior[:, 3:4], prior[:, 5:9]], dim=1)
        inp = torch.cat([x_tile, p_coarse, g_tex, p_pat, fine_prior], dim=1)

        e1 = self.enc1(inp)
        e2 = self.enc2(F.max_pool2d(e1, 2))
        b = self.bottleneck(F.max_pool2d(e2, 2))

        d2 = self.dec2(
            torch.cat([F.interpolate(b, size=e2.shape[-2:], mode="bilinear", align_corners=False), e2], dim=1)
        )
        d1 = self.dec1(
            torch.cat([F.interpolate(d2, size=e1.shape[-2:], mode="bilinear", align_corners=False), e1], dim=1)
        )
        delta = self.out_conv(d1)
        base_logits = self._safe_logit(p_coarse.float()).to(delta.dtype)
        return base_logits + float(residual_scale) * delta
