# -*- coding: utf-8 -*-
"""照片抠图（去背景 → 只保留主体）+ 画笔修补（v1.0.23）。

【口径】用户 2026-12-17：「去边框的效果不是我想要的，我要只保留中间的人物」。
v1.0.20 的「去边框」只裁矩形边带，蓝色背景原样留在模型上；这里改成真正的
**背景抠除**：mask=False 的格子在建模时整列跳过（异形板，背景处没有材料）。

【自动判据（逐层剥色，宁停勿啃）】
每一轮只在"当前保留区的边界"上工作：
  1. 种子 = 已剥背景内侧紧贴的一圈（第一轮 = 图像外框一圈）；
  2. 取这片种子颜色的**最密色簇**（两两比较的平均通道差 ≤ CLUSTER_TOL 的众数，
     中位数取簇内中位色）当参考色 ref，簇占比 < PEAK_MIN 就停 —— 边界已经
     五颜六色，说明贴到主体轮廓了；
  3. 把 keep 中与 ref 差 ≤ tol、且与种子连通的整块 flood 出来当候选层；
  4. **厚度闸门**：候选层必须"成片"（腐蚀 2 次后仍剩 ≥ THICK_MIN），细长线条
     （人物外轮廓线、发丝线）被拒 → 停；
  5. 再查最小面积 / 最小保留面积，通过才整层剥掉，进入下一轮。

为什么加"厚度闸门"（v1.0.23 试验记录）：这图剥完 黑框 → 深蓝 → 浅蓝 三层后，
边界上只剩人物外轮廓线；轮廓线颜色很统一（深棕黑），众数占比甚至高达 0.75，
单看颜色占比会把它当"下一层背景"整条剥掉，再顺着 tol 把斗篷本体也吞进来
（实测一次吞掉 38869 像素）。但轮廓线是 1~3 像素宽的细条，腐蚀 2 次就没了
（残存率 0.07），而真正的背景层残存率 0.87~0.93 —— 用厚度就能分开。
最终用户这张图：3 轮剥掉 黑框 + 两层蓝底，人物（含斗篷下摆）完整保留，


所以：
  * 纯色 / 多层色块背景（插画、动漫、证件照、商品图）→ 自动能剥干净；
  * 渐变 / 复杂实景背景 → 边界颜色不是一个定值，第一轮就判"不均匀"直接停
    （绝不乱啃），整张图原样保留；此时用预览图里的手动画笔擦背景
    （左键 擦掉背景，Shift+左键 刷回主体）兜底。

**织入闸门（v1.0.29，v1.0.30 强化）**：暗主体贴暗背景（或白发贴白墙）时，
外环可能恰好"均匀"，剥色会顺着同色区域一路织进主体 —— 实测照片（黑外套贴
暗渐变背景）四轮啃到只剩 15% 亮区。判据：真背景层剥掉后主体仍是一整块；
织进主体后"明显不同于背景"的像素碎成几十上百块、且没有主导块。用游程并查
集数剥层后保留区远色块的块数与最大块占比（滤掉碎屑），块数超过
INTERLEAVE_MAX **且** 最大块占比 < INTERLEAVE_DOMINANT 才整层拒收 ——
v1.0.30 加占比判据，是因为正常主体的抗锯齿边缘也会挂十几块小碎屑
（实测绿散景动漫人像：主体占远色像素 97%，此前被误拒）。

剥完后再做一轮「封闭孤岛」：与已剥背景色很近（严格 0.5×tol）、被主体
围住、且连通块面积 ≥ 0.2% 的色块也当背景（比如手臂与身体之间漏出的蓝底）。

全部函数只依赖 numpy（不 import bpy），方便直接单测。
"""

try:
    import numpy as _np
except Exception:  # pragma: no cover - Blender 一定带 numpy
    _np = None


DEFAULT_TOL = 0.05        # 与参考色的平均通道差阈值（sRGB 0..1）
CLUSTER_TOL = 0.08        # 种子颜色找"最密色簇"的邻域半径
PEAK_MIN = 0.45           # 最密色簇至少占种子的比例，否则认为边界已贴到主体
THICK_MIN = 0.25          # 候选层腐蚀 2 次后的残存比例下限（细线条 → 拒）
RING_FRAC = 0.015         # 第一轮外框取样厚度（相对短边）
MAX_ROUNDS = 8            # 最多剥几层（黑边 / 外框 / 背景 …）
MIN_KEEP = 0.02           # 最多剥到只剩 2% 面积（绝不能整张剥光）
ISLAND_FRAC = 0.002       # 封闭孤岛的最小面积（相对整图）
ISLAND_TOL = 0.5          # 孤岛判定的容差折扣（严格一些，防误伤主体近似色）
INTERLEAVE_MAX = 8        # 织入闸门：剥掉一层后保留区远色连通块数上限（v1.0.29）
INTERLEAVE_DOMINANT = 0.90  # 远色块里最大块占比下限：低于它才算"碎成一地"（v1.0.30）
RESIDUE_TOL = 2.0         # 背景残渣清理：与已剥 ref 的色距放宽倍数（v1.0.31）
RESIDUE_MAX_FRAC = 0.02   # 背景残渣清理：单块面积上限（相对整图，防误啃主体）
OUTLINE_MIN_FRAC = 0.005  # 主体勾线的最小面积（相对整图，太小 = 明显画错，拒收）

MASK_IMAGE_NAME = "CSTACK_matte_mask"   # 主体蒙版图数据块名（白=保留）
BRUSH_FRAC = 0.045        # 画笔默认半径（相对预览图短边）
CHECKER_CELL = 14         # 预览图里"背景已去掉"的棋盘格边长（像素）
BG_A = (0.88, 0.88, 0.88)
BG_B = (0.70, 0.70, 0.70)


def _check():
    if _np is None:
        raise RuntimeError("抠图需要 numpy（Blender 自带），当前环境缺失")


# ---------------------------------------------------------------------------
# 连通域（扫描线填充，纯 numpy，不依赖 scipy）
# ---------------------------------------------------------------------------
def flood(candidate, seeds):
    """返回 ``candidate`` 中与 ``seeds`` 四邻接连通的分量（bool 数组）。

    ``candidate`` / ``seeds``：同形状 bool 数组。用逐行"游程"填充（每行只把
    整段连续 True 一次标完，再把上下两行的候选段起点压栈），
    比逐像素 BFS 快一到两个数量级，且没引 scipy。
    """
    _check()
    cand = _np.asarray(candidate, dtype=bool)
    out = _np.zeros(cand.shape, dtype=bool)
    h, w = cand.shape
    ys, xs = _np.nonzero(_np.asarray(seeds, dtype=bool) & cand)
    stack = list(zip(ys.tolist(), xs.tolist()))
    while stack:
        y, x = stack.pop()
        if out[y, x]:
            continue
        row = cand[y] & ~out[y]
        if not row[x]:
            continue
        # 向左右扩到本行连续段的边界
        x0 = x
        while x0 > 0 and row[x0 - 1]:
            x0 -= 1
        x1 = x
        while x1 < w - 1 and row[x1 + 1]:
            x1 += 1
        out[y, x0:x1 + 1] = True
        for yy in (y - 1, y + 1):
            if 0 <= yy < h:
                seg = cand[yy, x0:x1 + 1] & ~out[yy, x0:x1 + 1]
                if seg.any():
                    idx = _np.flatnonzero(seg)
                    prev = -2
                    for i in idx.tolist():
                        if i != prev + 1:
                            stack.append((yy, x0 + i))
                        prev = i
    return out


def label_large(mask, min_area):
    """``mask`` 里面积 ≥ ``min_area`` 的连通块并集（bool 数组）。"""
    _check()
    m = _np.asarray(mask, dtype=bool)
    out = _np.zeros(m.shape, dtype=bool)
    seen = _np.zeros(m.shape, dtype=bool)
    ys, xs = _np.nonzero(m)
    for y, x in zip(ys.tolist(), xs.tolist()):
        if seen[y, x]:
            continue
        seed = _np.zeros(m.shape, dtype=bool)
        seed[y, x] = True
        comp = flood(m & ~seen, seed)
        seen |= comp
        if int(comp.sum()) >= int(min_area):
            out |= comp
    return out


def _component_area_list(mask):
    """全部连通块面积（降序列表）。游程并查集，只遍历游程不逐像素。"""
    _check()
    m = _np.asarray(mask, dtype=bool)
    if not m.any():
        return []
    h, w = m.shape
    parent = []
    area = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    prev = []                     # 上一行的 (x0, x1, run_id)，x1 含端点
    for y in range(h):
        row = m[y]
        if not row.any():
            prev = []
            continue
        xs = _np.flatnonzero(row)
        br = _np.flatnonzero(_np.diff(xs) > 1)
        starts = xs[_np.concatenate((_np.zeros(1, xs.dtype), br + 1))]
        ends = xs[_np.concatenate((br, _np.full(1, xs.size - 1, xs.dtype)))]
        cur = []
        for s, e in zip(starts.tolist(), ends.tolist()):
            rid = len(parent)
            parent.append(rid)
            area.append(e - s + 1)
            cur.append((s, e, rid))
        pi = 0                    # 两指针合并与上一行重叠的游程（4 邻接）
        for s, e, rid in cur:
            while pi < len(prev) and prev[pi][1] < s:
                pi += 1
            j = pi
            while j < len(prev) and prev[j][0] <= e:
                s0, e0, r0 = prev[j]
                if s <= e0:       # x 区间重叠 → 上下相连
                    ri, rj = find(rid), find(r0)
                    if ri != rj:
                        parent[ri] = rj
                j += 1
        prev = cur

    total = {}
    for i in range(len(parent)):
        r = find(i)
        total[r] = total.get(r, 0) + area[i]
    return sorted(total.values(), reverse=True)


def count_components(mask, min_area=1, cap=0):
    """连通块计数（游程并查集，只遍历游程不逐像素，大图也快）。

    ``min_area``：小于该面积的块不计（滤抗锯齿碎屑）；``cap`` > 0 时数到
    ``cap`` 个就提前返回（调用方只关心"是否超过阈值"）。
    """
    n = 0
    for a_ in _component_area_list(mask):
        if a_ >= int(min_area):
            n += 1
            if cap and n >= int(cap):
                return n
    return n


def component_areas(mask, min_area=1):
    """各连通块面积（降序），只保留面积 ≥ ``min_area`` 的块。

    织入闸门用：需要"最大块占远色像素的比例"来判断主体是否仍是一整块。
    """
    return [a_ for a_ in _component_area_list(mask) if a_ >= int(min_area)]


# ---------------------------------------------------------------------------
# 自动抠图
# ---------------------------------------------------------------------------
def _border_ring(h, w, bw=None):
    """图像最外一圈（厚 ceil 短边×RING_FRAC），第一轮种子。"""
    if bw is None:
        bw = max(1, int(round(min(h, w) * RING_FRAC)))
    ring = _np.zeros((h, w), dtype=bool)
    ring[:bw, :] = True
    ring[h - bw:, :] = True
    ring[:, :bw] = True
    ring[:, w - bw:] = True
    return ring


def _frontier(keep):
    """keep 的内边界（一像素厚，四邻域）：与"已剥背景"直接相邻的保留像素。"""
    ero = _np.ones_like(keep)
    ero[1:, :] &= keep[:-1, :]
    ero[:-1, :] &= keep[1:, :]
    ero[:, 1:] &= keep[:, :-1]
    ero[:, :-1] &= keep[:, 1:]
    return keep & ~ero


def _erode(m):
    """四邻域腐蚀一次（图像外圈视为被腐蚀掉）。"""
    e = _np.zeros_like(m)
    if m.shape[0] < 3 or m.shape[1] < 3:
        return e
    e[1:-1, 1:-1] = (m[1:-1, 1:-1] & m[:-2, 1:-1] & m[2:, 1:-1]
                     & m[1:-1, :-2] & m[1:-1, 2:])
    return e


def _dilate(m):
    """四邻域膨胀一次。"""
    d = m.copy()
    d[1:, :] |= m[:-1, :]
    d[:-1, :] |= m[1:, :]
    d[:, 1:] |= m[:, :-1]
    d[:, :-1] |= m[:, 1:]
    return d


def _peak_cluster(cols, cluster_tol=CLUSTER_TOL, max_sample=1500):
    """在种子颜色 ``cols`` (n,3) 里找"最密色簇"。

    返回 ``(ref, frac)``：``ref`` 簇内逐通道中位色（3 个 float32），``frac``
    簇占全部种子的比例。先均匀抽最多 ``max_sample`` 个点当候选中心，算每个
    候选与全部种子的平均通道差，取邻域内最密者，再用邻域像素中位数当 ref
    （中位数抗抗锯齿混色像素的干扰）。
    """
    n = int(cols.shape[0])
    if n == 0:
        return None, 0.0
    if n > max_sample:
        idx = _np.linspace(0, n - 1, max_sample).astype(_np.int64)
        sub = cols[idx]
    else:
        sub = cols
    d = _np.abs(sub[:, None, :] - cols[None, :, :]).mean(axis=2)
    near = d <= cluster_tol
    counts = near.sum(axis=1)
    i = int(_np.argmax(counts))
    sel = near[i]
    ref = _np.median(cols[sel], axis=0).astype(_np.float32)
    return ref, float(sel.mean())


# ---------------------------------------------------------------------------
# 主体勾线（v1.0.32）：手动轮廓多边形 → bool 蒙版
# ---------------------------------------------------------------------------
def rasterize_polygon(pts, w, h):
    """顶点序列 ``pts``（图像像素坐标 ``(x, y)``，y 自上而下）→ bool (h, w)。

    逐行扫描线 even-odd 填充：每行求所有多边形边与该行扫描线的交点横坐标，
    排序后 even-odd 配对成区间整段填充（PNPOLY 的 ``(y1 > y) != (y2 > y)``
    判据天然处理"顶点恰好压在扫描线上"的简并）。顶点坐标钳在图内；
    顶点数 < 3 返回全 False。多边形边界上的像素算内部（True）。
    """
    _check()
    h, w = int(h), int(w)
    out = _np.zeros((h, w), dtype=bool)
    if len(pts) < 3 or h <= 0 or w <= 0:
        return out
    px = [min(w - 1.0, max(0.0, float(p[0]))) for p in pts]
    py = [min(h - 1.0, max(0.0, float(p[1]))) for p in pts]
    n = len(px)
    y0 = max(0, int(_np.floor(min(py))))
    y1 = min(h - 1, int(_np.ceil(max(py))))
    for y in range(y0, y1 + 1):
        xs = []
        for i in range(n):
            x1_, y1_ = px[i], py[i]
            x2_, y2_ = px[(i + 1) % n], py[(i + 1) % n]
            if (y1_ > y) != (y2_ > y):
                xs.append(x1_ + (y - y1_) / (y2_ - y1_) * (x2_ - x1_))
        if not xs:
            continue
        xs.sort()
        row = out[y]
        for i in range(0, len(xs) - 1, 2):
            xa = max(0, int(_np.floor(xs[i])))
            xb = min(w - 1, int(_np.ceil(xs[i + 1])))
            if xb >= xa:
                row[xa:xb + 1] = True
    return out


def auto_mask(rgb, tol=DEFAULT_TOL, max_rounds=MAX_ROUNDS, outline=None):
    """自动抠图：从外向内逐层剥掉纯色/近色背景。

    ``rgb``：(h, w, 3) sRGB 0..1（row 0 = 顶部）。
    ``outline``：主体勾线（v1.0.32），(h, w) bool，True = 勾线内（主体侧）。
    给出时勾线**外一律判背景**（keep 初始 = 勾线内），剥色从勾线内侧边界
    继续（第一轮种子 = ``_frontier``）—— 用户勾的线通常不会严丝合缝，轮廓
    内残留的纯色背景靠常规判据继续剥；剥不动就停（宁停勿啃），剩余交给
    画笔。v1.0.33：剥色参考色**固定取勾线外侧一圈**（真背景），不再从勾线
    内侧取样——内侧取样在勾线贴主体时会把主体边缘色当 ref，逐轮啃掉与
    前沿同色的主体部件。勾线外背景色不可辨（杂色）→ ``stopped="outline-ref"``，
    蒙版 = 勾线原样（残留背景交给画笔）。勾线面积 < max(16, OUTLINE_MIN_FRAC×整图)
    视为画错，直接报错。
    返回 ``(mask, info)``：
      * ``mask``：bool (h, w)，True = 保留（主体）；
      * ``info``：``{"rounds": 剥了几层, "refs": [各层参考色],
        "kept_frac": 保留占比, "stopped": 停止原因, "outline": 是否用了勾线}``。
    """
    _check()
    a = _np.asarray(rgb, dtype=_np.float32)
    if a.ndim != 3 or a.shape[2] < 3:
        raise ValueError("抠图需要 (h, w, 3) 的彩色数组")
    a = a[:, :, :3]
    h, w = int(a.shape[0]), int(a.shape[1])
    total = max(1, h * w)
    if outline is not None:
        ol = _np.asarray(outline, dtype=bool)
        if ol.shape != (h, w):
            raise ValueError("勾线蒙版与图像尺寸不一致")
        if int(ol.sum()) < max(16, int(OUTLINE_MIN_FRAC * total)):
            raise ValueError("勾线区域太小（不足整图 0.5%），请重新勾画主体轮廓")
        keep = ol.copy()
        _ol_sum = int(ol.sum())
        # v1.0.33：剥色参考色改从勾线**外**一圈取样（那里必然是真背景）。
        # v1.0.32 从勾线内侧取样——用户勾线贴主体较紧时内侧一圈大量压在
        # 主体上，_peak_cluster 会把主体边缘色当背景 ref，随后逐轮把"与前沿
        # 同色的主体部件"（浅色纱袖、浅青水带、细尖角）当残留背景啃掉；
        # 保留区剥完仍是主导块，织入闸门拦不住（实拍 Zelda 立牌左臂/水带
        # 整条丢失、勾线尖角被啃圆）。外圈全在勾线外 = 纯背景，ref 不受主体污染。
        # ⚠ 环 = dilate(ol) & ~ol（从勾线向外取）；不能写成 dilate(~ol) & ~ol
        # （~ol 本身是大区域，dilate 不改变已 True 的像素，交出来是整个外部）。
        outer = _dilate(_dilate(_dilate(ol))) & ~ol   # 勾线外贴边 3px 环
        outline_ref = None
        if int(outer.sum()) >= 16:
            outline_ref, _frac = _peak_cluster(a[outer])
            if outline_ref is None or _frac < PEAK_MIN:
                outline_ref = None     # 勾线外背景色不可辨 → 勾线即结果，不剥
    else:
        keep = _np.ones((h, w), dtype=bool)
        outline_ref = None
    refs = []
    tol = float(tol)
    stopped = "max_rounds"

    for rnd in range(max(0, int(max_rounds))):
        if not keep.any():
            stopped = "empty"
            break
        if rnd == 0 and outline is not None:
            seeds = _frontier(keep)      # 勾线模式：从勾线内侧边界起剥
        else:
            seeds = _border_ring(h, w) if rnd == 0 else _frontier(keep)
        if int(seeds.sum()) < 4:
            stopped = "seeds"
            break
        if outline is not None:
            ref = outline_ref            # 固定勾线外背景色（v1.0.33）
            if ref is None:
                stopped = "outline-ref"
                break
        else:
            ref, frac = _peak_cluster(a[seeds])
            if ref is None or frac < PEAK_MIN:
                stopped = "not-uniform"
                break                      # 边界已经五颜六色 → 贴到主体了
        d = _np.abs(a - ref).mean(axis=2)
        cand = keep & (d <= tol)
        comp = flood(cand, seeds & cand)
        n_removed = int(comp.sum())
        if outline is not None and n_removed > 0.6 * _ol_sum:
            stopped = "outline-abnormal"
            break          # 单轮就啃掉勾线内六成面积 = 勾线/ref 明显异常（v1.0.33 防呆）
        n_keep = int(keep.sum())
        if n_removed < max(8, int(0.001 * total)):
            stopped = "tiny"
            break                      # 只剩零星抗锯齿边 → 不啃
        if n_removed < int(0.5 * int((seeds & cand).sum())):
            stopped = "disconnected"
            break                      # 与边界没连成片 → 不是一层背景
        thick = _erode(_erode(comp))
        if float(thick.sum()) < THICK_MIN * float(n_removed):
            stopped = "thin"
            break                      # 细线条（轮廓线/发丝）→ 不是背景层
        # 织入闸门（v1.0.29 / v1.0.30 强化）：真背景层剥掉后主体仍是一整块
        # （保留区里"明显不同于背景"的像素集中在少数几块，且最大块占绝对
        # 多数）；若剥掉这层后远色块又多又碎、没有主导块，说明剥色已顺着
        # 同色区域织进主体（暗主体贴暗背景、白发贴白墙…实测照片旧算法啃到
        # 只剩 15% 亮部）。整层拒收，宁停勿啃。
        # v1.0.30：只数"远色块"（离 ref 明显不同的像素）——主体边缘的抗锯齿
        # 碎屑（发丝边、虚化光斑残留）会额外多出十几块小碎屑，但主体本身
        # 仍是一整块（实测占远色像素 97%），不算织入；加上"最大块占比 ≥
        # INTERLEAVE_DOMINANT 就放行"的判据后，绿散景动漫人像不再被误拒。
        inner = keep & ~comp
        if int(inner.sum()) >= 16:
            far = inner & (d > tol)
            if int(far.sum()) >= 16:
                areas = component_areas(
                    far, min_area=max(16, int(0.00005 * total)))
                if len(areas) > INTERLEAVE_MAX \
                        and areas[0] < INTERLEAVE_DOMINANT * float(sum(areas)):
                    stopped = "interleaved"
                    break
        if n_keep - n_removed < MIN_KEEP * total:
            stopped = "min-keep"
            break                      # 不能把整张图剥光
        keep &= ~comp
        refs.append((round(float(ref[0]), 4), round(float(ref[1]), 4),
                     round(float(ref[2]), 4)))

    # 封闭孤岛：被主体围住、颜色又与已剥背景很接近的连通块
    info_residue = 0
    if refs and keep.any():
        dmin = None
        for ref in refs:
            d = _np.abs(a - _np.asarray(ref, dtype=_np.float32)).mean(axis=2)
            dmin = d if dmin is None else _np.minimum(dmin, d)
        hole = keep & (dmin <= tol * ISLAND_TOL)
        if hole.any():
            big = label_large(hole, max(16, int(ISLAND_FRAC * total)))
            if big.any() and int(keep.sum() - big.sum()) >= MIN_KEEP * total:
                keep &= ~big
        keep, info_residue = _residue_cleanup(keep, dmin, tol, total)

    info = {"rounds": len(refs), "refs": refs, "stopped": stopped,
            "kept_frac": float(keep.sum()) / float(total),
            "outline": outline is not None}
    if refs:
        info["residue_px"] = info_residue
    return keep, info


def _residue_cleanup(keep, dmin, tol, total):
    """背景残渣清理（v1.0.31）。返回 ``(keep, removed_px)``。

    剥色停手后保留区里常挂着细小背景碎块（边界抗锯齿颗粒、小片渐变残
    壳）。逐连通块判定，只清"小"残渣：
      ① 完全不贴主体色像素（孤立在已剥区里）且面积 ≤
         RESIDUE_MAX_FRAC × 整图 → 残渣；
      ② 有"胖核"（腐蚀一次还在）、胖核不贴主体、且整块挂在已剥区里
         （只靠细缝粘在主体上）→ 残渣；
      ③ 其余一律保留 —— 大块残块可能是同色主体（实测散景绿与头发橄榄色
         阴影在 2×tol 下混同），体积上限是防误啃主体的硬闸；主体内部的
         同色细节（圆点、坠饰）不接触已剥区，②够不到；孤立的真主体小件
         （发丝梢、耳坠）颜色不贴已剥背景，①够不到。
    """
    _check()
    keep = _np.asarray(keep, dtype=bool)
    dmin = _np.asarray(dmin, dtype=_np.float32)
    near = keep & (dmin <= tol * RESIDUE_TOL)
    if not near.any():
        return keep, 0
    far = keep & ~near
    if not far.any():
        return keep, 0              # 整图都与背景同色 → 保守不动
    far_d = _dilate(far)
    removed_d = _dilate(~keep)      # 已剥区（含图像外圈）
    cap = max(64, int(RESIDUE_MAX_FRAC * total))
    residue = _np.zeros_like(near)
    seen = _np.zeros_like(near)
    ys, xs = _np.nonzero(near)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if seen[y0, x0]:
            continue
        seed = _np.zeros_like(near)
        seed[y0, x0] = True
        comp = flood(near & ~seen, seed)
        seen |= comp
        if int(comp.sum()) > cap:
            continue                             # 大块不动（防误啃）
        if not (comp & far_d).any():
            residue |= comp                      # ① 完全孤立
            continue
        er = _erode(comp)
        if er.any() and not (er & far_d).any() \
                and (comp & removed_d).any():
            residue |= comp                      # ② 细缝粘连的胖残块
    if not residue.any() or \
            int(keep.sum() - residue.sum()) < MIN_KEEP * total:
        return keep, 0
    return keep & ~residue, int(residue.sum())


# ---------------------------------------------------------------------------
# 蒙版持久化（props.StringProperty 里存 base64(zlib(packbits))）
# ---------------------------------------------------------------------------
def encode_mask(mask):
    """bool 蒙版 → base64 字符串（zlib 压缩的位图）。空/None → 空串。"""
    _check()
    m = _np.asarray(mask, dtype=bool)
    if m.ndim != 2 or m.size == 0:
        return ""
    import base64
    import zlib
    packed = _np.packbits(m.ravel()).tobytes()
    return base64.b64encode(zlib.compress(packed, 6)).decode("ascii")


def decode_mask(text, w, h):
    """base64 字符串 → (h, w) bool 蒙版；空串 / 尺寸不符 / 损坏 → None。"""
    _check()
    if not text:
        return None
    try:
        w, h = int(w), int(h)
    except Exception:  # noqa: BLE001
        return None
    if w <= 0 or h <= 0:
        return None
    try:
        import base64
        import zlib
        raw = zlib.decompress(base64.b64decode(str(text).encode("ascii")))
        bits = _np.unpackbits(_np.frombuffer(raw, dtype=_np.uint8))
    except Exception:  # noqa: BLE001
        return None
    if bits.size < w * h:
        return None
    return bits[: w * h].reshape(h, w).astype(bool)


def kept_fraction(mask):
    """保留占比（0..1）；空蒙版返回 0.0。"""
    _check()
    m = _np.asarray(mask, dtype=bool)
    if m.size == 0:
        return 0.0
    return float(m.sum()) / float(m.size)


# ---------------------------------------------------------------------------
# 画笔（单圆 / 线段扫过）
# ---------------------------------------------------------------------------
def paint_disk(mask, cx, cy, radius, value=True):
    """把 ``mask`` 里圆心 (cx, cy)、半径 ``radius`` 的圆内涂成 ``value``。

    ``mask``：bool 数组（原地修改）；``cx, cy, radius``：像素坐标 / 半径。
    返回被改动的像素数。
    """
    _check()
    h, w = mask.shape
    r = max(1.0, float(radius))
    x0 = max(0, int(_np.floor(cx - r)))
    x1 = min(w, int(_np.ceil(cx + r)) + 1)
    y0 = max(0, int(_np.floor(cy - r)))
    y1 = min(h, int(_np.ceil(cy + r)) + 1)
    if x0 >= x1 or y0 >= y1:
        return 0
    yy = _np.arange(y0, y1, dtype=_np.float32)[:, None] - float(cy)
    xx = _np.arange(x0, x1, dtype=_np.float32)[None, :] - float(cx)
    disk = (xx * xx + yy * yy) <= r * r
    sub = mask[y0:y1, x0:x1]
    before = int(sub.sum())
    sub[disk] = bool(value)
    after = int(sub.sum())
    return abs(after - before)


def paint_stroke(mask, x0, y0, x1, y1, radius, value=True):
    """从 (x0,y0) 到 (x1,y1) 沿线段连续盖章（快速拖动不留断点）。"""
    dx, dy = float(x1) - float(x0), float(y1) - float(y0)
    dist = float((dx * dx + dy * dy) ** 0.5)
    step = max(1.0, float(radius) * 0.35)
    n = max(1, int(_np.ceil(dist / step)))
    changed = 0
    for i in range(n + 1):
        t = i / float(n)
        changed += paint_disk(mask, x0 + dx * t, y0 + dy * t, radius, value)
    return changed


# ---------------------------------------------------------------------------
# 蒙版 / 预览辅助
# ---------------------------------------------------------------------------
def resize_nearest(mask, out_h, out_w):
    """bool 蒙版最近邻缩放到 (out_h, out_w)。"""
    _check()
    m = _np.asarray(mask, dtype=bool)
    h, w = m.shape
    out_h, out_w = int(out_h), int(out_w)
    ys = _np.clip(((_np.arange(out_h) + 0.5) * h / float(out_h)).astype(_np.int64),
                  0, h - 1)
    xs = _np.clip(((_np.arange(out_w) + 0.5) * w / float(out_w)).astype(_np.int64),
                  0, w - 1)
    return m[ys][:, xs]


def mask_to_rgb(mask):
    """bool 蒙版 → (h, w, 3) float32（白=保留，黑=背景），供写 bpy Image。"""
    _check()
    m = _np.asarray(mask, dtype=_np.float32)
    return _np.repeat(m[:, :, None], 3, axis=2)


def composite(rgb, mask, cell=CHECKER_CELL):
    """预览合成：mask=False 的区域用棋盘格盖掉（"这里没有材料"）。

    ``rgb`` (h, w, 3) 与 ``mask`` (h, w) bool 必须同尺寸；返回新的 RGB 数组。
    """
    _check()
    a = _np.asarray(rgb, dtype=_np.float32)
    m = _np.asarray(mask, dtype=bool)
    if a.ndim != 3 or a.shape[2] < 3:
        raise ValueError("composite 需要 (h, w, 3) 数组")
    if m.shape != a.shape[:2]:
        raise ValueError("composite: rgb 与 mask 尺寸不一致")
    if m.all():
        return a[:, :, :3].copy()
    h, w = m.shape
    yy, xx = _np.mgrid[0:h, 0:w]
    ck = (((yy // int(cell)) + (xx // int(cell))) % 2 == 0)
    out = a[:, :, :3].copy()
    bg_a = _np.asarray(BG_A, dtype=_np.float32)
    bg_b = _np.asarray(BG_B, dtype=_np.float32)
    out[~m] = _np.where(ck[~m][:, None], bg_a, bg_b)
    return out
