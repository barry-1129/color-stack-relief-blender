# -*- coding: utf-8 -*-
"""照片去边框：只裁四周的连续边带，不动主体内部。

【为什么是"裁边"而不是当年那个"去背景"】
v1.12.0–v1.13.0 内置过"去背景"（把背景做成透明），v1.14.0 移除 —— README
第 221 行留了结论：抠图判据对**羽化边**与**贴边主体**先天误判，会把主体边缘
啃掉一块，不适合作为自动功能交付。

裁切只做一件事：从四条边分别往内数"连续的同色带"，遇到第一个不是边带的
像素行就**立刻停**。这带来两个当年没有的性质：

* 主体内部的背景原样保留（不是抠图，模型上该有的桌面/墙面还在）；
* 主体贴着某一条边时，那一侧根本不存在"边带"，自然不会被啃 —— 旧算法的
  死因正好被结构性绕开。

四边**互相独立**：上白下黑、拍立得只有一圈白框、扫描件左侧有装订阴影，
都能各裁各的。

【判据（保守优先，宁可少裁）】对第 i 行（或列）：
1. 与参考色 ``ref`` 的平均通道差 ≤ ``tol``；
2. 行内颜色标准差 ≤ ``max(2·tol, 0.08)`` —— 挡掉木纹/草地这类"颜色接近
   但满是有结构"的背景。挡掉之后不会误裁，代价是毯纹背景要靠面板滑杆手调。
参考色 ``ref`` 取最外 ``2%`` 条带的**逐通道中位数**：一条 1px 的 JPEG 脏边
或扫描黑边不会污染参考色（中位数只要求带内过半是边框色）。
扫描时允许 ``max_jitter`` 条"脏行"混在带内（扫描件边缘常见），但只允许
这么几条，主体内部的纹理不会因此被吞进来。

**先过一道门**：最外 2% 条带自身必须是平的，否则这条边直接判"没有边框"。
这一步挡的正是纹理背景（木纹桌面、草地、织物）—— 它们的颜色可能接近
"同色"，但一行里满是明暗变化，逐行比对会被最外面一两行噪声骗过去。

参数与返回全部是**像素**；比例换算见 :func:`crop_box` / :func:`ratios`。
"""

try:
    import numpy as _np
except Exception:  # pragma: no cover - Blender 一定带 numpy
    _np = None


# 与参考色的平均通道差阈值（sRGB 0..1）。0.06 ≈ 15/255，
# 能容忍 JPEG 噪点与轻微镜头暗角，又不会被"浅灰背景"骗过去。
DEFAULT_TOL = 0.06

# 单边最多裁掉 45%（两边加起来仍可能把图裁没，见 _fit_side 的兜底）
MAX_FRAC = 0.45

# 少于 3px 的带不裁 —— 那是压缩振铃或条纹图案的一两个周期，不是"边框"
MIN_PX = 3

# 手动框选的最小有效框（相对预览图的比例）：比这更小的拖动视为误触，不改裁切
MIN_SELECT = 0.02

# 预览图最长边上限（像素）与数据块名（重复生成时按名字替换旧图）
PREVIEW_MAX_PX = 1024
PREVIEW_IMAGE_NAME = "CSTACK_crop_preview"

# 边带内允许跨过的脏行数（扫描件边缘那条黑线 / JPEG 振铃）。
# 只能跨 1 条：允许 2 条时，周期 4px 的图案会借"跨过两行"把带长续到 6px。
MAX_JITTER = 1


def _check_numpy():
    if _np is None:
        raise RuntimeError("去边框需要 numpy（Blender 自带），当前环境缺失")


def _lines(rgb, side):
    """按扫描方向取"一条条线"：上/下边取行，左/右边取列。"""
    if side == "top":
        return rgb
    if side == "bottom":
        return rgb[::-1]
    if side == "left":
        return rgb.transpose(1, 0, 2)
    return rgb.transpose(1, 0, 2)[::-1]


def _ref_color(lines, n_lines):
    """最外 ``n_lines`` 条线的逐通道中位数（抗 1px 脏边 / 局部高光）。"""
    strip = lines[:n_lines].reshape(-1, 3)
    return _np.median(strip, axis=0)


def _line_ok(line, ref, tol, flat_tol):
    """这一条线算不算"边框带"：颜色够近，且自身够平。"""
    d = _np.abs(line - ref).mean(axis=1)
    if float(d.mean()) > tol:
        return False
    # 行内平整度：木纹/草地/织物这类背景颜色可能接近参考色，
    # 但一行里满是明暗变化 —— 用标准差挡掉（这正是旧"去背景"翻车的场景）
    return float(line.std(axis=0).mean()) <= flat_tol


def _strip_is_flat(strip, ref, flat_tol):
    """最外条带够不够"平"：用**内点比例**而不是标准差。

    标准差会被一条脏边（扫描件顶部那条黑线）直接顶穿 —— 而中位数参考色
    恰恰能吸收它。所以判据是"多数像素贴着参考色"，不是"全都很接近"。
    """
    d = _np.abs(strip - ref).mean(axis=1)
    return float((d <= flat_tol).mean()) >= 0.6


def _looks_like_content(lines, band, tol, flat_tol):
    """带内侧和"边框带"是不是同一种东西（同一种东西 = 这不是边框）。

    没有这一步，一张竖条纹的图会被从上下各裁掉 45% —— 每一行都"颜色一致"，
    但它其实是画面内容，不是边框。判据：带内的均色与带外第一段均色接近，
    且带外并不比带内更有结构，就认定"只是内容"。
    """
    n = int(lines.shape[0])
    if band <= 0 or band >= n:
        return True
    inner = lines[band:min(n, band * 2)]
    if int(inner.shape[0]) <= 0:
        return True
    band_px = lines[:band].reshape(-1, 3)
    inner_px = inner.reshape(-1, 3)
    bm = band_px.mean(axis=0)
    im = inner_px.mean(axis=0)
    bstd = float(band_px.std(axis=0).mean())
    istd = float(inner_px.std(axis=0).mean())
    same_color = float(_np.abs(bm - im).mean()) <= tol * 1.5
    same_texture = istd <= max(flat_tol, bstd * 1.5)
    return bool(same_color and same_texture)


def _band(rgb, side, tol, max_frac, min_frac):
    """单边扫描，返回需要裁掉的像素数（0 = 这条边没有边框）。"""
    lines = _lines(rgb, side)
    n = int(lines.shape[0])
    if n < 4:
        return 0
    n_ref = max(3, int(round(0.02 * n)))
    strip = lines[:n_ref].reshape(-1, 3)
    flat_tol = max(2.0 * tol, 0.08)
    ref = _ref_color(lines, n_ref)
    if not _strip_is_flat(strip, ref, flat_tol):
        return 0

    band = 0
    jitter = 0
    for i in range(n):
        if _line_ok(lines[i], ref, tol, flat_tol):
            band = i + 1
            continue
        if jitter < MAX_JITTER:
            # 脏行只用来"跨过去"，**不计入带长** —— 否则每条边都会多裁
            # 2 行主体（v1.0.20 首版就是这么错的，白边 8px 被判成 10px）。
            jitter += 1
            continue
        break

    if band < max(MIN_PX, int(round(min_frac * n))):
        return 0
    # 先判"这是不是内容"，**再**封顶：封顶后的带可能整段落在边框内部，
    # 拿它跟内侧比会得出"和边框一样"的错误结论（45% 上限测试就是这么错的）。
    if _looks_like_content(lines, band, tol, flat_tol):
        return 0
    limit = int(max_frac * n)
    if band > limit:
        band = limit
    return band


def _fit_side(l, r, t, b):
    """按宽高各自的 90% 上限收敛，保证两边加起来不会把图裁没。"""
    if l + r > 0.9:
        k = 0.9 / (l + r)
        l, r = l * k, r * k
    if t + b > 0.9:
        k = 0.9 / (t + b)
        t, b = t * k, b * k
    return l, r, t, b


def detect(rgb, tol=DEFAULT_TOL, max_frac=MAX_FRAC, min_frac=0.002):
    """检测四边各能裁掉多少像素。

    ``rgb``：``(h, w, 3)`` 的 sRGB **0..1** 数组（顶部为 row 0，与
    ``image_analysis.read_image_grid`` 的口径一致）。

    返回 ``{"top": px, "bottom": px, "left": px, "right": px}``；
    没有任何一边可裁时四个值都是 0（调用方据此提示"没检测到边框"）。
    """
    _check_numpy()
    a = _np.asarray(rgb, dtype=_np.float32)
    if a.ndim == 2:
        a = _np.repeat(a[:, :, None], 3, axis=2)
    if a.ndim != 3 or a.shape[2] < 3:
        raise ValueError("去边框需要 (h, w, 3) 的彩色图")
    a = a[:, :, :3]
    h, w = int(a.shape[0]), int(a.shape[1])

    out = {
        "top": _band(a, "top", tol, max_frac, min_frac),
        "bottom": _band(a, "bottom", tol, max_frac, min_frac),
        "left": _band(a, "left", tol, max_frac, min_frac),
        "right": _band(a, "right", tol, max_frac, min_frac),
    }
    # 兜底：四边一起裁也不能让有效区域小于 8×8
    while (w - out["left"] - out["right"] < 8
           or h - out["top"] - out["bottom"] < 8):
        biggest = max(out, key=lambda k: out[k])
        if out[biggest] <= 0:
            break
        out[biggest] = 0
    return out


def ratios(pixels, w, h):
    """像素 → ``(left, right, top, bottom)`` 比例（存进 RNA 用这个）。"""
    w = max(1, int(w))
    h = max(1, int(h))
    return (float(pixels.get("left", 0)) / w,
            float(pixels.get("right", 0)) / w,
            float(pixels.get("top", 0)) / h,
            float(pixels.get("bottom", 0)) / h)


def crop_box(w, h, crop):
    """比例 → 像素矩形 ``(x0, y0, x1, y1)``，右下为开区间。

    ``crop`` 为 ``(left, right, top, bottom)``，允许 None / 空 / 负值：
    全都当 0 处理。结果保证至少 1px 宽高（最坏情形宁可少裁，不能让下游
    拿到空数组 —— 那会在降采样里变成除零）。
    """
    w, h = int(w), int(h)
    l, r, t, b = _fit_side(*_norm(crop))
    x0 = int(round(l * w))
    x1 = w - int(round(r * w))
    y0 = int(round(t * h))
    y1 = h - int(round(b * h))
    x0 = max(0, min(w - 1, x0))
    y0 = max(0, min(h - 1, y0))
    x1 = max(x0 + 1, min(w, x1))
    y1 = max(y0 + 1, min(h, y1))
    return x0, y0, x1, y1


def _norm(crop):
    vals = []
    for v in (crop or (0.0, 0.0, 0.0, 0.0)):
        try:
            f = float(v)
        except (TypeError, ValueError):
            f = 0.0
        if f != f:  # NaN
            f = 0.0
        vals.append(min(MAX_FRAC, max(0.0, f)))
    while len(vals) < 4:
        vals.append(0.0)
    return tuple(vals[:4])


def crop_size(w, h, crop):
    """裁切后的有效像素尺寸 ``(w, h)``。"""
    x0, y0, x1, y1 = crop_box(w, h, crop)
    return x1 - x0, y1 - y0


def has_crop(crop):
    """是否设置了任何一边的裁切（面板用来决定要不要显示读数）。"""
    return any(v > 1e-6 for v in _norm(crop))


def apply_crop(arr, crop):
    """按比例裁切 ``(h, w[, c])`` 数组；``crop`` 为空时原样返回。"""
    if not has_crop(crop):
        return arr
    h, w = int(arr.shape[0]), int(arr.shape[1])
    x0, y0, x1, y1 = crop_box(w, h, crop)
    return arr[y0:y1, x0:x1]


def select_ratios(crop, x0, y0, x1, y1):
    """在**裁后预览图**上框选保留区域 → 新的绝对裁切比例 ``(l, r, t, b)``。

    ``x0..x1`` 左→右、``y0..y1`` 顶→下，都是相对**当前裁后预览图**的
    0..1 归一化坐标（左上为原点）。

    预览图显示的是"已裁掉 crop 之后"的内容，所以要把框选区域**叠加**到旧裁切上：
    旧裁切先按 ``crop_box`` 同一口径收敛成**实际生效**的比例（``_fit_side``），
    再把框选区间映射进旧裁切剩下的那一段。框选区域过小（任一边 < ``MIN_SELECT``）
    或非法时原样返回旧裁切 —— 不做任何改动。

    返回顺序与 :func:`crop_box` / :func:`ratios` 一致：``(left, right, top, bottom)``。
    """
    l, r, t, b = _fit_side(*_norm(crop))
    try:
        ax0, ax1 = sorted((float(x0), float(x1)))
        ay0, ay1 = sorted((float(y0), float(y1)))
    except (TypeError, ValueError):
        return l, r, t, b
    ax0 = min(1.0, max(0.0, ax0))
    ax1 = min(1.0, max(0.0, ax1))
    ay0 = min(1.0, max(0.0, ay0))
    ay1 = min(1.0, max(0.0, ay1))
    if (ax1 - ax0) < MIN_SELECT or (ay1 - ay0) < MIN_SELECT:
        return l, r, t, b
    w_keep = max(0.0, 1.0 - l - r)
    h_keep = max(0.0, 1.0 - t - b)
    nl = l + ax0 * w_keep
    nr = r + (1.0 - ax1) * w_keep
    nt = t + ay0 * h_keep
    nb = b + (1.0 - ay1) * h_keep
    # 与 crop_box 同口径：单边 ≤ MAX_FRAC，两边合计 > 0.9 等比收敛
    return _fit_side(*_norm((nl, nr, nt, nb)))


def preview_array(rgb, crop=None, max_px=PREVIEW_MAX_PX):
    """裁切（按 crop）+ 长边超过 ``max_px`` 时按整数步长下采样 → ``(h, w, 3)``。

    预览图只用于人眼确认裁边效果，不做颜色分析；用步长抽样（最近邻）即可，
    避免为一张预览去解千万像素的均值池化。数组口径与 ``read_source_rgb`` 相同
    （sRGB 0..1，row 0 = 顶部）。
    """
    _check_numpy()
    a = _np.asarray(rgb, dtype=_np.float32)
    if a.ndim == 2:
        a = _np.repeat(a[:, :, None], 3, axis=2)
    if a.ndim != 3 or a.shape[2] < 3:
        raise ValueError("预览图需要 (h, w, 3) 的彩色数组")
    a = a[:, :, :3]
    if has_crop(crop):
        a = apply_crop(a, crop)
    h, w = int(a.shape[0]), int(a.shape[1])
    step = max(1, int(_np.ceil(max(h, w) / float(max(1, int(max_px))))))
    if step > 1:
        a = a[::step, ::step]
    return _np.ascontiguousarray(a, dtype=_np.float32)
