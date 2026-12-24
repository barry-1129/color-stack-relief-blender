# -*- coding: utf-8 -*-
"""预览图视图导航（v1.0.25）：滚轮缩放 + 右键拖动平移 + 画笔三档。

不 import bpy：坐标换算、锚点缩放、边界钳制、HUD 布局都可直接单测。

口径（与 Blender 5.1.2 图像编辑器实测一致）：
* 坐标原点 = 图像编辑器 WINDOW region 左下角，单位屏幕像素；
* ``zoom`` = 屏幕像素 / 图像像素（1.0 = 100%）；
* ``pan = (pan_x, pan_y)`` 以图像像素为单位，图像中心位置为
  ``center = (rw/2 - pan_x * zoom, rh/2 - pan_y * zoom)``；
  实测 ``bpy.ops.image.view_pan(offset=(dx, dy))`` 正是给 pan 累加
  ``(dx, dy)``（换 zoom 时 Blender 保留 pan，屏幕位移随 zoom 同比放大）。
"""

ZOOM_STEP = 1.2          # 滚轮每格缩放倍率
MIN_ZOOM_REL = 0.5       # 最小缩放 = fit_zoom * 0.5（比适应窗口再小一半）
MAX_ZOOM = 16.0          # 最大 1600%
PAN_CLICK_SLOP = 4.0     # 右键按下后位移小于该值（px）= 单击（退出）

# ---- 画笔三档：半径 = 图像短边 × 比例（下限 2px，与旧行为一致）----
BRUSH_LEVELS = (0.025, 0.05, 0.09)
BRUSH_LABELS = ("细", "中", "粗")
DEFAULT_BRUSH_LEVEL = 1

# ---- HUD 三个笔刷按钮布局（region 左上角，绘制与点击命中共用）----
HUD_X = 12.0
HUD_Y_GAP = 12.0
HUD_CHIP_W = 44.0
HUD_CHIP_H = 26.0
HUD_CHIP_GAP = 6.0


def view_rect(zoom, pan_x, pan_y, rw, rh, iw, ih):
    """返回显示矩形 ``(left, bottom, width, height)``（region 左下角原点）。"""
    z = max(1e-6, float(zoom))
    w = float(iw) * z
    h = float(ih) * z
    cx = float(rw) * 0.5 - float(pan_x) * z
    cy = float(rh) * 0.5 - float(pan_y) * z
    return (cx - w * 0.5, cy - h * 0.5, w, h)


def clamp_pan(pan_x, pan_y, zoom, rw, rh):
    """钳制 pan：图像中心始终落在 region 内（怎么拖都不会丢图）。"""
    z = max(1e-6, float(zoom))
    lx = float(rw) * 0.5 / z
    ly = float(rh) * 0.5 / z
    return (max(-lx, min(lx, float(pan_x))),
            max(-ly, min(ly, float(pan_y))))


def zoom_at(zoom, pan_x, pan_y, factor, mx, my, rw, rh, iw, ih,
            zmin=0.05, zmax=MAX_ZOOM):
    """以 region 内鼠标点 ``(mx, my)`` 为锚点缩放。

    返回 ``(new_zoom, pan_x, pan_y)``；锚点下的图像位置缩放前后不变
    （被边界钳制时除外）。
    """
    z0 = max(1e-6, float(zoom))
    z1 = max(float(zmin), min(float(zmax), z0 * float(factor)))
    if abs(z1 - z0) < 1e-9:
        return z0, float(pan_x), float(pan_y)
    l0, b0, _w0, _h0 = view_rect(z0, pan_x, pan_y, rw, rh, iw, ih)
    # 鼠标下的图像坐标（图像像素，左下角原点）
    ix = (float(mx) - l0) / z0
    iy = (float(my) - b0) / z0
    # 新缩放下让同一图像坐标仍落在鼠标点
    cx = float(mx) - (ix - float(iw) * 0.5) * z1
    cy = float(my) - (iy - float(ih) * 0.5) * z1
    px = (float(rw) * 0.5 - cx) / z1
    py = (float(rh) * 0.5 - cy) / z1
    px, py = clamp_pan(px, py, z1, rw, rh)
    return z1, px, py


def pan_by(pan_x, pan_y, dx, dy, zoom, rw, rh):
    """按住右键拖动 ``(dx, dy)`` 屏幕像素后的新 pan（右正、上正）。"""
    z = max(1e-6, float(zoom))
    return clamp_pan(float(pan_x) - float(dx) / z,
                     float(pan_y) - float(dy) / z, z, rw, rh)


def uv_at(mx, my, zoom, pan_x, pan_y, rw, rh, iw, ih):
    """region 内鼠标点 → 图像归一化坐标 ``(u, v)``，v 自下而上，钳在 0~1。"""
    l, b, w, h = view_rect(zoom, pan_x, pan_y, rw, rh, iw, ih)
    if w <= 1e-6 or h <= 1e-6:
        return None
    u = min(1.0, max(0.0, (float(mx) - l) / w))
    v = min(1.0, max(0.0, (float(my) - b) / h))
    return (u, v)


def brush_radius(level, w, h):
    """第 ``level`` 档（0 细 / 1 中 / 2 粗）的笔刷半径（像素）。"""
    lv = max(0, min(len(BRUSH_LEVELS) - 1, int(level)))
    return max(2.0, float(BRUSH_LEVELS[lv]) * float(min(w, h)))


def hud_chip_rect(level, rw, rh):
    """第 ``level`` 个 HUD 笔刷按钮的矩形 ``(x0, y0, w, h)``。"""
    x0 = HUD_X + (HUD_CHIP_W + HUD_CHIP_GAP) * int(level)
    y0 = float(rh) - HUD_Y_GAP - HUD_CHIP_H
    return (x0, y0, HUD_CHIP_W, HUD_CHIP_H)


def hud_hit(mx, my, rw, rh, n_chips=3):
    """鼠标点命中的 HUD 笔刷按钮下标；未命中返回 -1。"""
    for i in range(int(n_chips)):
        x0, y0, w, h = hud_chip_rect(i, rw, rh)
        if x0 <= float(mx) <= x0 + w and y0 <= float(my) <= y0 + h:
            return i
    return -1
