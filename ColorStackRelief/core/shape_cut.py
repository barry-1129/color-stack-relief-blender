# -*- coding: utf-8 -*-
"""形状切割（v1.2.1）—— 生成后的网格后处理：按矩形 / 圆形 / 心形裁出外形。

用户需求（2026-12-26）：
  1. 形状有矩形、圆形、心形；
  2. 所有形状只能在生成的模型中进行拖拽调整大小（3D 视口里拖）；
  3. 切割后需要校验水密性和边框。

【做法】纯 2D 轮廓拉伸成贯穿 Z 的棱柱 → MANIFOLD 布尔 ``INTERSECT``
（与模型求交）→ 刀口材质回填 → 零面积面清理 → 水密 / 边框校验。
每个生成对象（主对象 + ``cstack_part == "base"`` 底板子对象）都用同一棱柱
切一遍 —— 只切主对象的话底板会留着旧矩形轮廓、把切掉的部分又托回来。

【为什么能直接布尔】生成结果是「每色一个封闭壳」的多壳网格（见 lanyard.py）。
``INTERSECT`` 新生成的侧壁面默认落在材质 0，必须按切前网格在面内侧反向
0.08mm 采样回填（同 lanyard._sample_material），否则导出后某几个颜色壳
少一圈面 → 破洞 → 切片器自动修复把形状又补回去。

【校验（硬门槛，失败即整件回滚）】
  * 水密性：boundary == 0、跨材质非流形 == 0、零面积面 == 0（同 lanyard）；
  * 边框：切割后 XY 包围盒 == 形状轮廓包围盒（旧轮廓无残留）、Z 厚度不变、
    沿轮廓内/外各偏移 0.20mm 做竖直射线采样 —— 内侧必命中实体（整圈侧壁
    完整）、外侧必不命中（旧外框已被裁掉）。
任何一项不过即恢复原网格并抛 ValueError（调用方报错），不静默留坏结果。
"""

import json
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .. import constants as C
from .. import i18n as I
from . import lanyard as LAN
from . import mesh_builder as MB

SHAPE_KINDS = ("rect", "circle", "heart")
SHAPE_LABELS = {"rect": "矩形", "circle": "圆形", "heart": "心形"}

MIN_SIZE_MM = 4.0             # 形状最小边 / 直径
CIRCLE_SEGMENTS = 96
HEART_SEGMENTS = 96
CUT_FACE_TOL_MM = 0.06        # 刀口面判定：面心到轮廓折线 <= 该值
SAMPLE_RADII = (0.40, 1.50, 4.00, 50.0)   # 刀口回填材质的最近面搜索半径（逐级放大）
SLIVER_WELD_MM = 0.010        # 零面积面清理：合并其重合/近重合顶点的半径（远小于打印精度）
BORDER_SAMPLES = 64           # 边框校验沿轮廓采样点数
BORDER_EPS_MM = 0.20          # 轮廓内/外偏移量
BORDER_BBOX_TOL_MM = 0.12     # 切后包围盒与轮廓包围盒允许误差
BORDER_Z_TOL_MM = 0.01
OUTLINE_BEVEL_MM = 0.25


# ---------------------------------------------------------------------------
# 纯 2D 几何（numpy，可脱离 bpy 单测）
# ---------------------------------------------------------------------------
def _signed_area(pts):
    s = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return 0.5 * s


def _heart_unit(segments):
    """经典心形曲线：归一化到 [-0.5, 0.5]² 并保证逆时针（面积 > 0）。"""
    n = max(24, int(segments))
    raw = []
    for i in range(n):
        t = 2.0 * math.pi * i / n
        x = 16.0 * (math.sin(t) ** 3)
        y = (13.0 * math.cos(t) - 5.0 * math.cos(2.0 * t)
             - 2.0 * math.cos(3.0 * t) - math.cos(4.0 * t))
        raw.append((x, y))
    xs = [p[0] for p in raw]
    ys = [p[1] for p in raw]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    sx = 1.0 / max(1e-9, x1 - x0)
    sy = 1.0 / max(1e-9, y1 - y0)
    pts = [((x - (x0 + x1) * 0.5) * sx, (y - (y0 + y1) * 0.5) * sy)
           for x, y in raw]
    if _signed_area(pts) < 0.0:
        pts.reverse()
    return pts


def shape_polygon(kind, cx, cy, w, h, segments=None):
    """返回形状轮廓（逆时针、不重复首点）的世界 XY 折线 list[(x, y)]。

    所有形状归一化到以 (cx, cy) 为中心、宽 w、高 h 的包围盒 ——
    圆用 4 的倍数分段（含 0/90/180/270° 顶点），极值恰为 ±w/2、±h/2。
    """
    if kind not in SHAPE_KINDS:
        raise ValueError(I.t("未知形状：%s") % kind)
    w = float(w)
    h = float(h)
    if w <= 0.0 or h <= 0.0:
        raise ValueError(I.t("形状尺寸必须大于 0"))
    if kind == "rect":
        base = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]
    elif kind == "circle":
        n = int(segments or CIRCLE_SEGMENTS)
        n = max(16, n - (n % 4))
        base = [(0.5 * math.cos(2.0 * math.pi * i / n),
                 0.5 * math.sin(2.0 * math.pi * i / n)) for i in range(n)]
    else:
        base = _heart_unit(segments or HEART_SEGMENTS)
    pts = [(float(cx) + x * w, float(cy) + y * h) for x, y in base]
    if _signed_area(pts) < 0.0:
        pts.reverse()
    return pts


def poly_bounds(poly):
    """轮廓包围盒 ``(xmin, xmax, ymin, ymax)``。"""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return (min(xs), max(xs), min(ys), max(ys))


def poly_area(poly):
    return abs(_signed_area(poly))


def point_in_polygon(x, y, poly):
    """2D 点是否在闭合多边形内（even-odd 射线法）。"""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (
                x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def resample_polyline(poly, n):
    """按弧长等比采样 n 个点（闭合折线；返回 (n, 2) ndarray）。"""
    pts = np.asarray(poly, dtype=np.float64)
    closed = np.vstack([pts, pts[0]])
    seg = np.linalg.norm(np.diff(closed, axis=0), axis=1)
    total = float(seg.sum())
    if total <= 1e-12:
        return np.repeat(pts[:1], n, axis=0)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    out = np.empty((n, 2), dtype=np.float64)
    for k in range(n):
        s = total * k / n
        i = int(np.searchsorted(cum, s, side="right") - 1)
        i = max(0, min(len(seg) - 1, i))
        f = (s - cum[i]) / max(seg[i], 1e-12)
        out[k] = closed[i] * (1.0 - f) + closed[i + 1] * f
    return out


def polyline_dist2(points, poly):
    """点集 (N,2) 到闭合折线的最短距离平方（向量化：逐段扫一遍）。"""
    q = np.asarray(points, dtype=np.float64).reshape(-1, 2)
    p = np.asarray(poly, dtype=np.float64)
    d2 = np.full(len(q), np.inf, dtype=np.float64)
    n = len(p)
    qx, qy = q[:, 0], q[:, 1]
    for i in range(n):
        ax, ay = p[i]
        bx, by = p[(i + 1) % n]
        vx, vy = bx - ax, by - ay
        l2 = vx * vx + vy * vy
        if l2 <= 1e-18:
            continue
        t = ((qx - ax) * vx + (qy - ay) * vy) / l2
        t = np.clip(t, 0.0, 1.0)
        dx = qx - (ax + t * vx)
        dy = qy - (ay + t * vy)
        np.minimum(d2, dx * dx + dy * dy, out=d2)
    return d2


def clamp_shape(kind, cx, cy, w, h, bounds, min_size=MIN_SIZE_MM):
    """把形状钳制到模型范围内（尺寸与中心一起收敛）。

    bounds = ``(xmin, xmax, ymin, ymax)`` 模型 XY 包围盒。
    圆 / 心形强制正方形（宽=高=最大边）；矩形宽高独立。
    """
    x0, x1, y0, y1 = [float(v) for v in bounds]
    bw, bh = x1 - x0, y1 - y0
    if bw <= 1e-6 or bh <= 1e-6:
        raise ValueError(I.t("模型尺寸无效"))
    if bw < min_size - 1e-9 or bh < min_size - 1e-9:
        raise ValueError(I.t("模型太小，无法做形状切割（至少 %.1f mm）")
                         % min_size)
    w = float(w) if w and w > 0 else min_size
    h = float(h) if h and h > 0 else min_size
    if kind in ("circle", "heart"):
        s = max(w, h)
        s = max(min_size, min(s, min(bw, bh)))
        w = h = s
    else:
        w = max(min_size, min(w, bw))
        h = max(min_size, min(h, bh))
    cx = float(cx)
    cy = float(cy)
    lo_x, hi_x = x0 + w * 0.5, x1 - w * 0.5
    lo_y, hi_y = y0 + h * 0.5, y1 - h * 0.5
    cx = min(hi_x, max(lo_x, cx))
    cy = min(hi_y, max(lo_y, cy))
    return (cx, cy, w, h)


def shape_defaults(kind, bounds):
    """默认形状：模型包围盒居中、占 70%。"""
    x0, x1, y0, y1 = [float(v) for v in bounds]
    bw, bh = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    if kind == "rect":
        w, h = bw * 0.70, bh * 0.70
    else:
        w = h = min(bw, bh) * 0.70
    return clamp_shape(kind, cx, cy, w, h, bounds)


def initial_shape(kind, cx, cy, w, h, bounds):
    """已存形状有效则沿用（再钳制），否则给默认尺寸。"""
    if not (w and h and float(w) > 1e-6 and float(h) > 1e-6):
        return shape_defaults(kind, bounds)
    return clamp_shape(kind, cx, cy, w, h, bounds)


def shape_from_pointer(kind, cx, cy, px, py, bounds, min_size=MIN_SIZE_MM):
    """鼠标点 → 以形状中心为锚的新尺寸（矩形分别取 x/y，圆取半径，心形取方框）。"""
    dx = float(px) - float(cx)
    dy = float(py) - float(cy)
    if kind == "rect":
        w = 2.0 * abs(dx)
        h = 2.0 * abs(dy)
    elif kind == "circle":
        w = h = 2.0 * math.hypot(dx, dy)
    else:
        w = h = 2.0 * max(abs(dx), abs(dy))
    return clamp_shape(kind, cx, cy, w, h, bounds, min_size=min_size)


def interior_normals(points):
    """逆时针闭合折线各采样点的内法线（单位向量 (N,2)）。"""
    pts = np.asarray(points, dtype=np.float64)
    prev = np.roll(pts, 1, axis=0)
    nxt = np.roll(pts, -1, axis=0)
    tang = nxt - prev
    ln = np.hypot(tang[:, 0], tang[:, 1])
    ln[ln < 1e-12] = 1.0
    return np.stack([-tang[:, 1] / ln, tang[:, 0] / ln], axis=1)


# ---------------------------------------------------------------------------
# Blender 侧：棱柱 / 目标 / 布尔
# ---------------------------------------------------------------------------
def plate_targets(obj):
    """整件要一起切的对象：主对象 + 底板子对象（``cstack_part == "base"``）。"""
    out = [obj]
    try:
        for ch in obj.children_recursive:
            if (ch.type == "MESH" and ch.data is not None
                    and ch.get("cstack_part") == "base"
                    and ch.data is not obj.data):
                out.append(ch)
    except Exception:  # noqa: BLE001 —— 老对象没有 children_recursive
        pass
    return out


def _bounds_of_targets(targets):
    """一组网格对象的整件 XY 包围盒 + Z 范围。"""
    x0 = y0 = z0 = float("inf")
    x1 = y1 = z1 = float("-inf")
    found = False
    main = targets[0] if targets else None
    for t in targets:
        me = getattr(t, "data", None)
        if me is None or not me.vertices:
            continue
        n = len(me.vertices)
        co = np.empty(n * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(n, 3)
        # 物体若带变换，统一换算到世界（生成对象通常为单位矩阵）
        if t is not main and not t.matrix_world.is_identity:
            mw = np.array(t.matrix_world, dtype=np.float64)
            co = (co @ mw[:3, :3].T + mw[:3, 3]).astype(np.float32)
        x0 = min(x0, float(co[:, 0].min()))
        x1 = max(x1, float(co[:, 0].max()))
        y0 = min(y0, float(co[:, 1].min()))
        y1 = max(y1, float(co[:, 1].max()))
        z0 = min(z0, float(co[:, 2].min()))
        z1 = max(z1, float(co[:, 2].max()))
        found = True
    if not found:
        raise ValueError(I.t("模型网格为空"))
    return (x0, x1, y0, y1, z0, z1)


def plate_bounds(obj):
    """整件 XY 包围盒 + Z 范围：``(xmin, xmax, ymin, ymax, zmin, zmax)``。"""
    return _bounds_of_targets(plate_targets(obj))


def make_prism_mesh(name, poly, z0, z1):
    """把 XY 折线拉伸成 z0..z1 的闭合棱柱网格（封闭流形，全部三角化封顶）。"""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    n = len(poly)
    bot = [bm.verts.new((float(x), float(y), float(z0))) for x, y in poly]
    top = [bm.verts.new((float(x), float(y), float(z1))) for x, y in poly]
    for i in range(n):
        j = (i + 1) % n
        try:
            bm.faces.new((bot[i], bot[j], top[j], top[i]))
        except ValueError:
            pass
    f_bot = None
    f_top = None
    try:
        f_bot = bm.faces.new(list(reversed(bot)))
    except ValueError:
        pass
    try:
        f_top = bm.faces.new(top)
    except ValueError:
        pass
    caps = [f for f in (f_bot, f_top) if f is not None]
    if caps:
        bmesh.ops.triangulate(bm, faces=caps)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    me.update()
    return me


def _spawn_temp(target, me):
    coll = (target.users_collection[0] if target.users_collection
            else bpy.context.scene.collection)
    ob = bpy.data.objects.new(me.name, me)
    coll.objects.link(ob)
    return ob


def _remove_temp(ob):
    if ob is None:
        return
    me = ob.data
    try:
        bpy.data.objects.remove(ob, do_unlink=True)
    except Exception:  # noqa: BLE001
        pass
    if me is not None and me.users == 0:
        try:
            bpy.data.meshes.remove(me)
        except Exception:  # noqa: BLE001
            pass


def _boolean_intersect_keep(obj, cutter):
    """对 obj 做布尔 INTERSECT 并换上新网格；**保留旧网格**供失败回滚。

    与 lanyard._boolean_apply 同一套 depsgraph 求值方式（不经 bpy.ops，无头
    可跑），区别是不删除 old_me —— 校验不通过时要整体恢复。
    返回 ``(old_me, new_me)``。
    """
    view_layer = bpy.context.view_layer
    mod = obj.modifiers.new(name="CSTACK_SHAPECUT", type="BOOLEAN")
    mod.object = cutter
    mod.operation = "INTERSECT"
    mod.solver = "MANIFOLD"
    mod.show_viewport = True
    mod.show_render = True
    old_me = obj.data
    try:
        view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(dg)
        new_me = bpy.data.meshes.new_from_object(eval_obj)
        obj.data = new_me
    finally:
        leftover = obj.modifiers.get(mod.name)
        if leftover is not None:
            obj.modifiers.remove(leftover)
    return old_me, new_me


def _reassign_contour_materials(obj, snap, poly):
    """把布尔新生成的切割侧壁面材质回填为「被切到的那色壳」。"""
    verts, polys, mats = snap
    if not polys:
        return 0, 0
    bvh = BVHTree.FromPolygons(verts, polys, all_triangles=False)
    me = obj.data
    n = len(me.polygons)
    if n == 0:
        return 0, 0
    centers = np.empty(n * 3, dtype=np.float32)
    normals = np.empty(n * 3, dtype=np.float32)
    me.polygons.foreach_get("center", centers)
    me.polygons.foreach_get("normal", normals)
    centers = centers.reshape(n, 3)
    normals = normals.reshape(n, 3)
    idxs = np.nonzero(np.abs(normals[:, 2]) < 0.2)[0]
    if len(idxs) == 0:
        return 0, 0
    d2 = polyline_dist2(centers[idxs][:, :2], poly)
    sel = idxs[d2 <= CUT_FACE_TOL_MM * CUT_FACE_TOL_MM]
    if len(sel) == 0:
        return 0, 0
    changed = 0
    unresolved = 0
    tol = 0.08
    for fi in sel.tolist():
        p = me.polygons[fi]
        probe = p.center - p.normal * tol
        m = None
        for rad in SAMPLE_RADII:
            m = LAN._sample_material(bvh, mats, probe, rad)
            if m is not None:
                break
        if m is None:
            unresolved += 1
            continue
        if m != p.material_index:
            p.material_index = m
            changed += 1
    me.update()
    return changed, unresolved


def _clean_slivers(target, max_passes=4, weld_mm=SLIVER_WELD_MM):
    """清掉布尔求交产生的零面积/微面积三角片（清不干净就留给校验拦下）。

    【为什么不能直接用 lanyard._clean_zero_area】实测切心形时布尔会在水平层
    交界处留下面积 7.6e-6 mm² 的细长三角片（边长 3.6~5.5 µm），它并不"零面积"，
    dissolve_degenerate(dist=1e-6) 折不掉；强行三角化相邻面还会多出 1 条跨材质
    非流形边。这里只把「退化片自己的顶点」按 0.01mm 合并（远小于 0.05mm 层高 /
    0.21mm 最细线宽，不动正常几何），实测一次就清成 0 且边界/非流形仍为 0。
    迭代到没有退化片或达到最大轮数。
    """
    eps = float(C.EPS_AREA2) ** 0.5
    cleaned = 0
    for _ in range(int(max_passes)):
        bm = bmesh.new()
        bm.from_mesh(target.data)
        bad = [f for f in bm.faces if f.calc_area() <= eps]
        if not bad:
            bm.free()
            break
        cleaned += len(bad)
        # ① 微面积三角片（边长几微米）：合并它自己的近重合顶点
        vs = set()
        for f in bad:
            for v in f.verts:
                vs.add(v)
        try:
            bmesh.ops.remove_doubles(bm, verts=list(vs), dist=float(weld_mm))
        except Exception:  # noqa: BLE001
            pass
        # ② 共线三角片（三点在一条直线上、最长边两端之间夹一个点）：
        #    合并顶点救不了，溶掉「最长边对角」的那个中间顶点
        bad2 = [f for f in bm.faces if f.is_valid and f.calc_area() <= eps]
        if bad2:
            to_dissolve = set()
            for f in bad2:
                try:
                    le = max(f.edges, key=lambda e: e.calc_length())
                    opp = [v for v in f.verts if v not in le.verts]
                    if len(opp) == 1:
                        to_dissolve.add(opp[0])
                except Exception:  # noqa: BLE001
                    pass
            if to_dissolve:
                try:
                    bmesh.ops.dissolve_verts(bm, verts=list(to_dissolve))
                except Exception:  # noqa: BLE001
                    pass
        bm.to_mesh(target.data)
        bm.free()
        target.data.update()
    return cleaned


def _ray_hit(targets, x, y, z_from):
    """从 (x, y, z_from) 竖直向下射线，任一目标对象命中即 True（世界坐标）。"""
    org = Vector((float(x), float(y), float(z_from)))
    direction = Vector((0.0, 0.0, -1.0))
    for t in targets:
        me = t.data
        if me is None:
            continue
        try:
            inv = t.matrix_world.inverted()
            o = inv @ org
            d = (inv.to_3x3() @ direction)
            ok, loc, _nrm, _idx = t.ray_cast(o, d)
            if not ok:
                continue
            wloc = t.matrix_world @ loc
            if wloc.z <= z_from + 1e-5:
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _mesh_stats(targets):
    """整件（主 + 底板）水密三项 + 零面积面，汇总。"""
    boundary = cross = pinch = degenerate = 0
    for t in targets:
        bm = bmesh.new()
        bm.from_mesh(t.data)
        b, c, p = MB.count_bad_edges(bm, split=True)
        boundary += b
        cross += c
        pinch += p
        try:
            degenerate += MB.count_degenerate_faces(bm, C.EPS_AREA2)
        finally:
            bm.free()
    return {"boundary": int(boundary), "nonmanifold": int(cross),
            "pinch": int(pinch), "degenerate": int(degenerate)}


def validate_cut(targets, poly, orig_bbox, orig_z, stats=None):
    """切割后校验：水密性 + 边框（轮廓完整 / 无旧轮廓残留 / 厚度不变）。

    返回 dict（含 ``watertight_ok`` / ``border_ok`` / ``ok``）。
    """
    if stats is None:
        stats = _mesh_stats(targets)
    x0, x1, y0, y1, z0, z1 = _bounds_of_targets(targets)
    pmin_x, pmax_x, pmin_y, pmax_y = poly_bounds(poly)
    bbox_ok = (
        abs(x0 - pmin_x) <= BORDER_BBOX_TOL_MM
        and abs(x1 - pmax_x) <= BORDER_BBOX_TOL_MM
        and abs(y0 - pmin_y) <= BORDER_BBOX_TOL_MM
        and abs(y1 - pmax_y) <= BORDER_BBOX_TOL_MM
    )
    # 切割只允许「削掉侧面/顶部凸起」，不能动到底面或凭空变厚：
    #   底面 z 不变、顶面不超过原最高点（浮雕最高柱若在切掉区域，顶面会降低）、
    #   且剩余厚度仍 > 0.2mm（不能把板切穿）。
    thickness_ok = (
        abs(z0 - orig_z[0]) <= BORDER_Z_TOL_MM
        and z1 <= orig_z[1] + BORDER_Z_TOL_MM
        and (z1 - z0) >= 0.2
    )
    pts = resample_polyline(poly, BORDER_SAMPLES)
    nrm = interior_normals(pts)
    probes = np.vstack([pts + nrm * BORDER_EPS_MM,
                        pts - nrm * BORDER_EPS_MM])
    z_probe = float(z1) + 1.0
    in_total = out_total = in_hit = out_hit = 0
    in_miss = out_bad = 0
    for i in range(len(probes)):
        px, py = float(probes[i, 0]), float(probes[i, 1])
        want = point_in_polygon(px, py, poly)
        got = _ray_hit(targets, px, py, z_probe)
        if want:
            in_total += 1
            if got:
                in_hit += 1
            else:
                in_miss += 1
        else:
            out_total += 1
            if got:
                out_hit += 1
                out_bad += 1
    # 心形顶部凹口这类内凹处：向外偏移 0.20mm 可能仍在形状内（几何上本就
    # 是实体），所以预期值按「该采样点是否在轮廓内」逐点判定，而不是一律
    # 假设外侧点必须在轮廓外。
    contour_ok = (in_miss == 0 and out_bad == 0)
    watertight_ok = (stats["boundary"] == 0
                     and stats["nonmanifold"] == 0
                     and stats["degenerate"] == 0)
    border_ok = bool(bbox_ok and thickness_ok and contour_ok)
    return {
        "ok": bool(watertight_ok and border_ok),
        "watertight_ok": bool(watertight_ok),
        "border_ok": border_ok,
        "stats": stats,
        "bbox": (x0, x1, y0, y1, z0, z1),
        "border": {
            "bbox_ok": bool(bbox_ok),
            "thickness_ok": bool(thickness_ok),
            "contour_ok": bool(contour_ok),
            "inside_hit": int(in_hit),
            "inside_total": int(in_total),
            "outside_hit": int(out_hit),
            "outside_total": int(out_total),
            "samples": len(pts),
            "eps_mm": BORDER_EPS_MM,
        },
    }


# ---------------------------------------------------------------------------
# 主入口：形状切割
# ---------------------------------------------------------------------------
def apply_shape_cut(obj, kind, cx=0.0, cy=0.0, w=0.0, h=0.0):
    """对已生成模型做形状切割；校验失败整体回滚并抛 ValueError。

    返回 info dict（切后尺寸 / 水密 / 边框校验结果 / 元数据）。
    """
    if obj is None:
        raise ValueError(I.t("请先生成模型"))
    if kind not in SHAPE_KINDS:
        raise ValueError(I.t("未知形状：%s") % kind)
    if obj.get("cstack_host_obj"):
        raise ValueError(I.t(
            "当前模型已贴合给定载体：形状切割会与载体开槽形状不一致。"
            "请先清除载体，或关闭贴合后重新生成再切割"))

    targets = plate_targets(obj)
    for t in targets:
        if t.type != "MESH" or t.data is None or not t.data.polygons:
            raise ValueError(I.t("模型网格为空"))
    bx0, bx1, by0, by1, bz0, bz1 = plate_bounds(obj)
    bounds = (bx0, bx1, by0, by1)
    cx, cy, w, h = initial_shape(kind, cx, cy, w, h, bounds)
    poly = shape_polygon(kind, cx, cy, w, h)
    pm = poly_bounds(poly)
    orig_bbox = (bx0, bx1, by0, by1)
    orig_z = (bz0, bz1)

    snaps = {t.name: LAN._snapshot(t) for t in targets}
    base_mi = {}
    for t in targets[1:]:
        try:
            base_mi[t.name] = int(t.data.polygons[0].material_index)
        except Exception:  # noqa: BLE001
            base_mi[t.name] = 0

    z0, z1 = bz0 - 1.0, bz1 + 1.0
    cutter_me = make_prism_mesh("CSTACK_SHAPECUT_PRISM", poly, z0, z1)
    cutter = None
    records = []
    try:
        cutter = _spawn_temp(obj, cutter_me)
        cutter_me = None          # 网格所有权已交给临时对象（_remove_temp 一并释放）
        for t in targets:
            old_me, new_me = _boolean_intersect_keep(t, cutter)
            records.append((t, old_me, new_me))
        _remove_temp(cutter)
        cutter = None

        fixed_total = 0
        unresolved_total = 0
        for t, _old_me, _new_me in records:
            if t is obj:
                f, u = _reassign_contour_materials(obj, snaps[t.name], poly)
                fixed_total += f
                unresolved_total += u
            else:
                mi = base_mi.get(t.name, 0)
                for p in t.data.polygons:
                    p.material_index = mi
                t.data.update()
        cleaned = 0
        for t, _old_me, _new_me in records:
            cleaned += int(_clean_slivers(t) or 0)

        val = validate_cut(targets, poly, orig_bbox, orig_z)
        if not val["ok"]:
            st = val["stats"]
            bd = val["border"]
            raise ValueError(
                I.t("切割校验未通过，已撤销切割："
                    "边界边 %d / 跨材质非流形 %d / 零面积面 %d；"
                    "边框：包围盒%s、厚度%s、轮廓%s（内侧 %d/%d，外侧命中 %d/%d）")
                % (st["boundary"], st["nonmanifold"], st["degenerate"],
                   "✓" if bd["bbox_ok"] else "✗",
                   "✓" if bd["thickness_ok"] else "✗",
                   "✓" if bd["contour_ok"] else "✗",
                   bd["inside_hit"], bd["inside_total"],
                   bd["outside_hit"], bd["outside_total"]))

        info = {
            "kind": kind,
            "label": SHAPE_LABELS[kind],
            "center": (round(cx, 3), round(cy, 3)),
            "size": (round(w, 3), round(h, 3)),
            "polygon_bounds": tuple(round(v, 3) for v in pm),
            "bounds": tuple(round(v, 3) for v in val["bbox"]),
            "thickness": round(float(val["bbox"][5] - val["bbox"][4]), 3),
            "orig_thickness": round(float(orig_z[1] - orig_z[0]), 3),
            "polygon_area_mm2": round(float(poly_area(poly)), 1),
            "targets": len(targets),
            "cut_faces_fixed": int(fixed_total),
            "unresolved_faces": int(unresolved_total),
            "degenerate_cleaned": int(cleaned),
            "stats": val["stats"],
            "watertight_ok": val["watertight_ok"],
            "border_ok": val["border_ok"],
            "border": val["border"],
            "ok": True,
        }
    except Exception:
        # 整体回滚：恢复每个对象的旧网格、删掉这次生成的新网格
        for t, old_me, new_me in records:
            try:
                t.data = old_me
                if new_me is not None and new_me.users == 0:
                    bpy.data.meshes.remove(new_me)
            except Exception:  # noqa: BLE001
                pass
        raise
    else:
        # 成功：清掉旧网格（没人引用时），写回元数据
        for _t, old_me, _new_me in records:
            if old_me is not None and old_me.users == 0:
                try:
                    bpy.data.meshes.remove(old_me)
                except Exception:  # noqa: BLE001
                    pass
        try:
            meta = json.loads(obj.get("cstack_meta", "") or "{}")
        except Exception:  # noqa: BLE001
            meta = {}
        meta["shape_cut"] = {
            "kind": info["kind"], "center": info["center"],
            "size": info["size"], "thickness": info["thickness"],
            "stats": info["stats"], "border": info["border"],
        }
        meta["stats"] = info["stats"]
        obj["cstack_meta"] = json.dumps(meta, ensure_ascii=False)
        return info
    finally:
        if cutter is not None:
            _remove_temp(cutter)
        elif cutter_me is not None and cutter_me.users == 0:
            try:
                bpy.data.meshes.remove(cutter_me)
            except Exception:  # noqa: BLE001
                pass
