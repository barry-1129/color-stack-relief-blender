# -*- coding: utf-8 -*-
"""给定模型贴合（v1.2.0）—— 把平面叠色照片板贴到用户给定的「平面模型」上。

用户流程（2026-12-26）：
  1. 导入模型（STL / OBJ，本模块纯解析，不依赖 bpy.ops 导入器）
  2. 照片板的位置 / 大小 / 嵌入开关
  3. 照片建模（现有 single / mosaic / card 平板生成结果原样复用）
  4. 导出整件（载体作为独立部件进 3MF / OBJ，单材质槽）

两种贴合：
  * **外凸（embed=False）**：叠色板底面贴载体顶面，整块板凸出。
  * **嵌入（embed=True）**：载体顶面按整板外框开矩形槽（深 = 板实际厚度），
    板嵌入后顶面与载体顶面齐平；槽底不可切穿载体（留 0.20 mm 余量）。

【为什么只支持"平面模型"】贴合与开槽都按 Z 轴算（水平顶面）。曲面需要
「水平层 ∩ 随形壳」的切层改造（坡角 > 25° 层宽低于 0.21 mm 线宽），
不在本版范围；顶面不是水平平面时明确拒绝，不静默给错结果。

【坐标系】载体保留文件原坐标；叠色板（生成器已居中、z 从 0 起）平移到
「载体顶面面积质心 + (host_x, host_y)」。平移**直接写进顶点**，不靠
object.location —— export_all 读的是 mesh 本地坐标，两者必须同一口径。

【导出】载体是单材质对象：export_all 把它当 extra part 传入，材质槽在
主材质表末尾追加一项 "HOST"（载体）。载体本身的顶点/面在导出时重新
extract，所以不依赖它是否还在场景里被移动。
"""

import os
import struct

import numpy as np
import bmesh
import bpy

from .. import i18n as I

# 载体材质（视口与 3MF 槽名）。中性灰，便于和照片色区分。
HOST_KEY = "HOST"
# 材质/部件名用 ASCII —— OBJ 的 _obj_safe_name 会把中文全变成 "material"
# （与其它色名撞车），Host 能在 MTL 里区分出来；3MF 部件名也叫 Host。
HOST_NAME = "Host"
HOST_SRGB = (0.75, 0.76, 0.78)
# 嵌入时槽底到载体底面的最小余量（mm）—— 小于它视为会切穿。
EMBED_MIN_WALL = 0.20
# 顶面平面判定：顶面三角形（水平朝上、位于最高 z）总面积 / XY 包围盒面积
FLAT_TOP_MIN_RATIO = 0.25
# 顶点 z 贴近最高点的容差系数
TOP_EPS_REL = 1e-5


# ---------------------------------------------------------------------------
# 文件解析：STL（二进制 / ASCII）与 OBJ
# ---------------------------------------------------------------------------
def _read_stl(data):
    """解析 STL 字节 → (verts (V,3) float64, tris (M,3) int)。
    先按文件长度判二进制（84 + 50*n），再退回 ASCII —— 二进制 STL 也有
    以 "solid" 开头的（CAD 导出），只看开头会误判。
    """
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if n > 0 and len(data) == 84 + 50 * n:
            rec = np.frombuffer(data, dtype=np.uint8, offset=84).reshape(n, 50)
            # 每 50 字节：normal(12) + v1(12) + v2(12) + v3(12) + attr(2)
            body = np.ascontiguousarray(rec[:, 12:48]).tobytes()
            tri = np.frombuffer(body, dtype="<f4").reshape(n, 3, 3).astype(np.float64)
            verts, inv = np.unique(tri.reshape(-1, 3), axis=0, return_inverse=True)
            return verts, inv.reshape(n, 3).astype(np.int64)
    return _read_stl_ascii(data)


def _read_stl_ascii(data):
    verts = []
    faces = []
    cur = []
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001
        text = data.decode("latin-1", errors="ignore")
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("vertex "):
            continue
        parts = s.split()
        if len(parts) < 4:
            continue
        cur.append((float(parts[1]), float(parts[2]), float(parts[3])))
        if len(cur) == 3:
            faces.append((len(verts), len(verts) + 1, len(verts) + 2))
            verts.extend(cur)
            cur = []
    if not faces:
        raise ValueError(I.t("STL 文件里没有三角面（可能是空文件或格式不受支持）"))
    return np.asarray(verts, dtype=np.float64), np.asarray(faces, dtype=np.int64)


def _read_obj(text):
    verts = []
    faces = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        t = s.split()
        if t[0] == "v" and len(t) >= 4:
            verts.append((float(t[1]), float(t[2]), float(t[3])))
        elif t[0] == "f" and len(t) >= 4:
            idx = []
            nv = len(verts)
            for tok in t[1:]:
                k = int(tok.split("/")[0])
                k = k - 1 if k > 0 else nv + k
                if k < 0 or k >= nv:
                    raise ValueError(I.t("OBJ 面索引越界：%s") % tok)
                idx.append(k)
            for i in range(1, len(idx) - 1):
                faces.append((idx[0], idx[i], idx[i + 1]))
    if not verts or not faces:
        raise ValueError(I.t("OBJ 文件里没有可用的顶点/面"))
    return np.asarray(verts, dtype=np.float64), np.asarray(faces, dtype=np.int64)


def read_mesh(path):
    """读 STL / OBJ → (verts (V,3) float64, tris (M,3) int)。"""
    path = str(path)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".stl":
        with open(path, "rb") as fh:
            return _read_stl(fh.read())
    if ext == ".obj":
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            return _read_obj(fh.read())
    raise ValueError(I.t("只支持 STL / OBJ 模型文件（得到 %s）")
                     % (ext or I.t("无扩展名")))


# ---------------------------------------------------------------------------
# 载体几何分析（纯 numpy，可脱离 bpy 单测）
# ---------------------------------------------------------------------------
def analyze(verts, tris):
    """计算载体包围盒、厚度、水平顶面区域与面积质心。

    返回 dict：
      min/max/size: (3,) 包围盒
      thickness: 最大最小 z 之差
      top_z: 最高 z；顶面 = 法向朝上（nz>0.9）且三顶点都在 top_z 的面
      top_area: 顶面总面积；flat: 是否判定为「平面模型」
      top_cx/top_cy: 顶面面积质心（没有顶面时退回包围盒中心）
      top_extent: (minx, maxx, miny, maxy) 顶面顶点范围
    """
    v = np.asarray(verts, dtype=np.float64)
    f = np.asarray(tris, dtype=np.int64)
    if v.size == 0 or f.size == 0:
        raise ValueError(I.t("载体网格为空"))
    mn = v.min(axis=0)
    mx = v.max(axis=0)
    size = mx - mn
    thickness = float(size[2])
    top_z = float(mx[2])
    eps = max(1e-6, TOP_EPS_REL * max(1.0, abs(top_z), float(size[2])))

    p0 = v[f[:, 0]]
    p1 = v[f[:, 1]]
    p2 = v[f[:, 2]]
    n = np.cross(p1 - p0, p2 - p0)
    nlen = np.linalg.norm(n, axis=1)
    area = 0.5 * nlen
    # 水平朝上：法向 z 分量占优（> 0.9），且顶点都在最高 z 附近
    up = ((nlen > 1e-12)
          & (n[:, 2] > 0.9 * np.maximum(nlen, 1e-12))
          & (np.abs(p0[:, 2] - top_z) <= eps)
          & (np.abs(p1[:, 2] - top_z) <= eps)
          & (np.abs(p2[:, 2] - top_z) <= eps))
    top_area = float(area[up].sum())
    bbox_area = max(1e-9, float(size[0] * size[1]))
    flat = top_area >= FLAT_TOP_MIN_RATIO * bbox_area
    if top_area > 0:
        c = (p0[up] + p1[up] + p2[up]) / 3.0
        w = area[up]
        top_cx = float((c[:, 0] * w).sum() / top_area)
        top_cy = float((c[:, 1] * w).sum() / top_area)
        tv = np.unique(np.concatenate([f[up, 0], f[up, 1], f[up, 2]]))
        tmin = v[tv].min(axis=0)
        tmax = v[tv].max(axis=0)
        top_extent = (float(tmin[0]), float(tmax[0]),
                      float(tmin[1]), float(tmax[1]))
    else:
        top_cx = float((mn[0] + mx[0]) * 0.5)
        top_cy = float((mn[1] + mx[1]) * 0.5)
        top_extent = (float(mn[0]), float(mx[0]), float(mn[1]), float(mx[1]))
    return {
        "min": mn, "max": mx, "size": size,
        "thickness": thickness, "top_z": top_z,
        "top_area": top_area, "flat": bool(flat),
        "top_cx": top_cx, "top_cy": top_cy,
        "top_extent": top_extent,
        "bbox_area": bbox_area,
        "tri_count": int(len(f)), "vert_count": int(len(v)),
    }


def summary(info):
    """给面板显示的两行摘要（中英随插件语言切换）。"""
    sx, sy, sz = (float(x) for x in info["size"])
    return (I.t("载体 %.1f × %.1f × %.1f mm\n顶面 Z=%.2f mm｜%s")
            % (sx, sy, sz, info["top_z"],
               I.t("顶面平整 ✓") if info["flat"] else I.t("顶面不平整 ✗")))


# ---------------------------------------------------------------------------
# Blender 侧：载体对象与贴合
# ---------------------------------------------------------------------------
def _host_material():
    mat = bpy.data.materials.get("CSTACK_" + HOST_KEY)
    if mat is None:
        mat = bpy.data.materials.new("CSTACK_" + HOST_KEY)
    mat.use_nodes = True
    lin = tuple(0.0 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                for c in HOST_SRGB)
    bsdf = None
    nt = mat.node_tree
    if nt is not None:
        for nd in nt.nodes:
            if nd.type == "BSDF_PRINCIPLED":
                bsdf = nd
                break
    if bsdf is not None:
        bc = bsdf.inputs.get("Base Color")
        if bc is not None:
            bc.default_value = (lin[0], lin[1], lin[2], 1.0)
    mat.diffuse_color = (lin[0], lin[1], lin[2], 1.0)
    return mat


def remove_hosts():
    """删除场景里所有载体对象（预览态与生成结果关联的）。"""
    names = [o.name for o in bpy.data.objects
             if o.get("cstack_host") or o.get("cstack_host_preview")]
    for nm in names:
        ob = bpy.data.objects.get(nm)
        if ob is not None:
            bpy.data.objects.remove(ob, do_unlink=True)


def remove_previews():
    """只删除「导入预览」载体，不动已生成模型关联的载体。

    「清除模型」按钮 / 重新导入时用这个：已生成的叠色板上还记着它自己的
    载体对象名，删掉会让它导出时缺载体。
    """
    names = [o.name for o in bpy.data.objects
             if o.get("cstack_host_preview")]
    for nm in names:
        ob = bpy.data.objects.get(nm)
        if ob is not None:
            bpy.data.objects.remove(ob, do_unlink=True)


def _make_host_object(verts, tris, name="CSTACK_载体"):
    me = bpy.data.meshes.new(name)
    me.from_pydata(np.asarray(verts).tolist(), [],
                   np.asarray(tris).tolist())
    me.update()
    me.materials.append(_host_material())
    ob = bpy.data.objects.new(name, me)
    coll = (bpy.context.scene.collection
            if bpy.context.scene is not None else None)
    coll.objects.link(ob)
    ob["cstack_host"] = True
    for p in me.polygons:
        p.material_index = 0
    return ob


def import_host(path, preview=True):
    """读取载体文件、校验平面顶面、在场景里建预览对象。返回 (obj, info)。"""
    verts, tris = read_mesh(path)
    info = analyze(verts, tris)
    if not info["flat"]:
        raise ValueError(I.t(
            "载体顶面不是水平平面（当前只支持平面模型："
            "顶面须为水平平面，如平板 / 方块）"))
    remove_previews()
    ob = _make_host_object(verts, tris, name="CSTACK_载体_预览")
    ob["cstack_host_src"] = os.path.abspath(str(path))
    if preview:
        ob["cstack_host_preview"] = True
    return ob, info


def _mesh_bbox(me):
    n = len(me.vertices)
    if n == 0:
        raise ValueError(I.t("网格没有顶点"))
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(n, 3)
    return co.min(axis=0), co.max(axis=0)


def _plate_meshes(plate_obj):
    """叠色板整件包含的所有网格：主对象 + 子对象（single 的 0.40 mm 白底板）。

    【为什么必须带上子对象】single 模式的底板（`cstack_part == "base"`）是
    独立子对象：主对象只是 0.80 mm 色膜。开槽深度 / 齐平 / 平移必须按整件
    算，否则槽只切 0.80、底板留在原地，整件错位 0.40 mm。
    """
    out = []
    seen = set()
    cand = [plate_obj]
    try:
        cand += list(plate_obj.children_recursive)
    except Exception:  # noqa: BLE001
        pass
    for ob in cand:
        if ob.type == "MESH" and ob.data is not None and ob.data.name not in seen:
            seen.add(ob.data.name)
            out.append(ob.data)
    return out


def _plate_bbox(plate_obj):
    mn = mx = None
    for me in _plate_meshes(plate_obj):
        a, b = _mesh_bbox(me)
        mn = a if mn is None else np.minimum(mn, a)
        mx = b if mx is None else np.maximum(mx, b)
    if mn is None:
        raise ValueError(I.t("叠色板没有可用的网格"))
    return mn, mx


def _translate_mesh(me, dx, dy, dz):
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(n, 3)
    co[:, 0] += dx
    co[:, 1] += dy
    co[:, 2] += dz
    me.vertices.foreach_set("co", co.ravel())
    me.update()


def _count_boundary(me):
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
        bm.edges.ensure_lookup_table()
        return sum(1 for e in bm.edges if len(e.link_faces) != 2)
    finally:
        bm.free()


def _boolean_apply(obj, cutter, operation="DIFFERENCE"):
    """对 obj 应用布尔修改器并落成实网格（无头可跑，与 lanyard 同法）。"""
    view_layer = bpy.context.view_layer
    mod = obj.modifiers.new(name="CSTACK_HOST", type="BOOLEAN")
    mod.object = cutter
    mod.operation = operation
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
    # 布尔结果若没继承材质槽（载体必须仍是单材质 0 号槽），补上
    if len(obj.data.materials) == 0:
        obj.data.materials.append(_host_material())
    for p in obj.data.polygons:
        p.material_index = 0
    if old_me.users == 0:
        bpy.data.meshes.remove(old_me)
    return obj.data


def _temp_collection():
    sc = bpy.context.scene
    return sc.collection if sc is not None else bpy.context.collection


def _make_cutter_box(x0, x1, y0, y1, z0, z1):
    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
             (2, 3, 7, 6), (1, 2, 6, 5), (3, 0, 4, 7)]
    me = bpy.data.meshes.new("CSTACK_HOST_CUTTER")
    me.from_pydata(verts, [], faces)
    me.update()
    for p in me.polygons:
        p.material_index = 0
    ob = bpy.data.objects.new("CSTACK_HOST_CUTTER", me)
    _temp_collection().objects.link(ob)
    return ob


def _remove_obj(ob):
    me = ob.data
    bpy.data.objects.remove(ob, do_unlink=True)
    if me is not None and me.users == 0 and me.name in bpy.data.meshes:
        bpy.data.meshes.remove(me)


def apply(plate_obj, host_params, plate_label=None):
    """把生成好的叠色平板贴到载体上（并可选开槽）。返回统计 dict。

    host_params: {"file": 路径, "embed": bool, "x": mm, "y": mm}
    """
    if plate_obj is None:
        raise ValueError(I.t("没有可贴合的叠色板对象"))
    path = (host_params or {}).get("file") or ""
    if not path or not os.path.isfile(str(path)):
        raise ValueError(I.t("未设置载体模型文件，或文件不存在：%s")
                         % (path or I.t("（空）")))
    embed = bool((host_params or {}).get("embed"))
    off_x = float((host_params or {}).get("x") or 0.0)
    off_y = float((host_params or {}).get("y") or 0.0)

    verts, tris = read_mesh(path)
    info = analyze(verts, tris)
    if not info["flat"]:
        raise ValueError(I.t("载体顶面不是水平平面（当前只支持平面模型）"))

    me = plate_obj.data
    pmin, pmax = _plate_bbox(plate_obj)
    pw, ph, pt = (float(pmax[0] - pmin[0]), float(pmax[1] - pmin[1]),
                  float(pmax[2] - pmin[2]))

    # 位置：板（含外框）中心对齐 载体顶面质心 + 偏移
    cx = info["top_cx"] + off_x
    cy = info["top_cy"] + off_y
    dx = cx - float(pmin[0] + pmax[0]) * 0.5
    dy = cy - float(pmin[1] + pmax[1]) * 0.5
    tx0, tx1, ty0, ty1 = info["top_extent"]
    bx0, bx1, by0, by1 = (pmin[0] + dx, pmax[0] + dx,
                          pmin[1] + dy, pmax[1] + dy)
    outside = (bx0 < tx0 - 1e-3 or bx1 > tx1 + 1e-3
               or by0 < ty0 - 1e-3 or by1 > ty1 + 1e-3)

    if embed:
        if pt >= info["thickness"] - EMBED_MIN_WALL:
            raise ValueError(
                I.t("嵌入深度 %.2f mm 超过载体厚度 %.2f mm（需保留 %.2f mm 底壁）。"
                    "请换更厚的载体，或改用「外凸（不开槽）」。")
                % (pt, info["thickness"], EMBED_MIN_WALL))
        if outside:
            raise ValueError(
                I.t("照片区域超出载体顶面范围：板 %.1f×%.1f mm 放在顶面 "
                    "(%.1f×%.1f mm) 内放不下（嵌入需要完整槽壁）。")
                % (pw, ph, tx1 - tx0, ty1 - ty0))
        dz = info["top_z"] - float(pmax[2])      # 板顶齐平载体顶面
    else:
        dz = info["top_z"] - float(pmin[2])      # 板底贴载体顶面

    # 重建载体：删掉预览体（导入时那个）与同名旧载体；别的叠色板的载体不动
    host_name = "%s_载体" % plate_obj.name
    remove_previews()
    for o in [x for x in bpy.data.objects
              if x.get("cstack_host") and x.name == host_name]:
        bpy.data.objects.remove(o, do_unlink=True)
    host_obj = _make_host_object(verts, tris, name=host_name)
    host_obj["cstack_host_src"] = os.path.abspath(str(path))
    host_boundary_before = _count_boundary(host_obj.data)

    slot = None
    host_boundary_after = host_boundary_before
    if embed:
        cutter = _make_cutter_box(bx0, bx1, by0, by1,
                                  info["top_z"] - pt, info["top_z"] + 1.0)
        try:
            _boolean_apply(host_obj, cutter, "DIFFERENCE")
        finally:
            _remove_obj(cutter)
        host_boundary_after = _count_boundary(host_obj.data)
        slot = [float(info["top_z"] - pt), float(info["top_z"])]

    for _me in _plate_meshes(plate_obj):
        _translate_mesh(_me, dx, dy, dz)
    plate_z = [float(pmin[2] + dz), float(pmax[2] + dz)]
    plate_obj["cstack_host_obj"] = host_obj.name

    warnings = []
    if outside and not embed:
        warnings.append("照片区域超出载体顶面范围（外凸允许悬空，边缘无依托）。")
    if host_boundary_before > 0:
        warnings.append("载体模型本身不封闭（边界边 %d），开槽布尔可能失败。"
                        % host_boundary_before)
    if embed and host_boundary_after > 0:
        warnings.append("开槽后载体出现边界边 %d（布尔未闭合），请检查载体网格。"
                        % host_boundary_after)

    return {
        "file": os.path.abspath(str(path)),
        "embed": embed,
        "host_obj": host_obj.name,
        "thickness": float(pt),
        "plate_size": [pw, ph],
        "plate_center": [float(cx), float(cy)],
        "plate_z": plate_z,
        "top_z": float(info["top_z"]),
        "slot": slot,
        "host_thickness": float(info["thickness"]),
        "host_boundary_before": int(host_boundary_before),
        "host_boundary_after": int(host_boundary_after),
        "host_triangles": int(len(host_obj.data.polygons)),
        "outside": bool(outside),
        "warnings": warnings,
    }


def export_part(host_name, materials):
    """为 export_all 生成载体 extra part；并把载体材质槽追加进 materials。

    返回 (part_dict or None, new_materials)。part 的 ``mat`` 指向追加的槽位。
    载体单材质（材质索引 0）→ 一个部件一个耗材槽。
    """
    if not host_name:
        return None, materials
    ob = bpy.data.objects.get(host_name)
    if ob is None or ob.type != "MESH" or ob.data is None:
        return None, materials
    from . import exporters as _EX
    bm = bmesh.new()
    try:
        bm.from_mesh(ob.data)
        verts, tris, _mats = _EX.extract_mesh_data(bm)
    finally:
        bm.free()
    if not tris:
        return None, materials
    mats = list(materials or [])
    idx = None
    for i, m in enumerate(mats):
        if m.get("key") == HOST_KEY:
            idx = i
            break
    if idx is None:
        idx = len(mats)
        mats.append({"key": HOST_KEY, "name": HOST_NAME, "srgb": HOST_SRGB})
    part = {
        "name": HOST_NAME,
        "obj_name": "host_model",
        "verts": verts,
        "tris": tris,
        "mat": idx,
    }
    return part, mats
