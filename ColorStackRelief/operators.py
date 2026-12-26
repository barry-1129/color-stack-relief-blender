# -*- coding: utf-8 -*-
"""操作符 —— 插件所有按钮的逻辑。"""

import os
import json
import traceback

import bpy
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper as _ImportHelper
from mathutils import Matrix as _Matrix

from . import constants as C
from . import i18n as I
from .core import autocrop as AC
from .core import color_engine as CE
from .core import generation as GEN
from .core import host_fit as HF
from .core import image_analysis as IA
from .core import lanyard as LAN
from .core import mesh_builder as MB
from .core import matte as MT
from .core import view_nav as VN
from .core import mosaic as MO
from .core import shape_cut as SC


# ---------------------------------------------------------------------------
# 公共助手
# ---------------------------------------------------------------------------
def _props(context):
    return context.scene.cstack


def _crop_of(props):
    """面板上的去边框参数 → ``(left, right, top, bottom)`` 比例。

    **唯一取值口**：分析 / 生成 / 预览 / 读数都走这里，避免哪一处忘了读
    裁切值、按原图比例算格数（那样两边的格数会对不上）。
    """
    return (float(getattr(props, "crop_left", 0.0)),
            float(getattr(props, "crop_right", 0.0)),
            float(getattr(props, "crop_top", 0.0)),
            float(getattr(props, "crop_bottom", 0.0)))


def _reset_crop(props):
    """把四边裁切清零（换图 / 点"还原"都要走这里）。"""
    for attr in ("crop_left", "crop_right", "crop_top", "crop_bottom"):
        try:
            setattr(props, attr, 0.0)
        except Exception:  # noqa: BLE001
            pass


def _replace_image(props, attr, new_img):
    """把 ``props.<attr>`` 换成 new_img，并释放上一张没人用的图（v1.48.0 / R65）。

    【为什么】载入图片原先只是 `props.image = img`，旧图仍留在
    ``bpy.data.images`` 里（0 用户但不释放）。反复换图/换反面图后，内存里会
    堆一摞不再使用的整图缓冲 —— 一张 4000×3000 的图约 48MB，换十次就是 480MB，
    而这些图对象在界面上完全看不见，用户只会觉得"插件越用越卡"。

    只删 ``users == 0`` 的旧图：如果它还被别处引用（例如预览、其他对象），
    删了会变成悬空指针，那比多占点内存糟得多。
    """
    old = getattr(props, attr, None)
    setattr(props, attr, new_img)
    if old is None or old == new_img:
        return
    try:
        if old.users == 0:
            bpy.data.images.remove(old)
    except Exception:  # noqa: BLE001
        # 释放失败只是多占内存，绝不能因此让"载入图片"这个操作失败
        pass


def _has_window():
    """当前是否有**真实 GUI 窗口**（--background / 批处理脚本下没有）。

    这一步不能省：没有真实窗口时调 popup_menu 会在 C 层触发
    EXCEPTION_ACCESS_VIOLATION（段错误），Python 的 try/except 完全拦不住，
    整个 Blender 进程直接挂掉（实测退出码 11）。

    【踩过的坑】不能用 ``len(window_manager.windows) > 0`` 来判断 —— Blender 5.1.2
    在 --background 下依然报告 windows 数 = 1，但那个 window 没有真实 GUI，
    popup 照样崩。唯一可靠的判据是 ``bpy.app.background``。
    """
    if getattr(bpy.app, "background", False):
        return False
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return False
    try:
        return len(wm.windows) > 0
    except Exception:  # noqa: BLE001
        return False


def _popup(title, message, icon="ERROR"):
    if not _has_window():
        return
    def draw(menu, ctx):
        for line in message.split("\n"):
            menu.layout.label(text=line)
    try:
        bpy.context.window_manager.popup_menu(draw, title=title, icon=icon)
    except Exception:
        pass


def _fail(op, title, message):
    # v1.0.18：异常消息可能是空串（最典型的是 MemoryError，str() 就是 ""），
    # 那样弹窗里只剩「导出失败」四个字，等于什么都没说 —— 2026-11-24 用户
    # 反馈的导出失败就是这样。空消息一律补一句能看懂的话。
    msg = (message or "").strip() or I.t("未知错误（系统没有给出错误信息）")
    op.report({"ERROR"}, msg)
    _popup(title, msg, icon="ERROR")
    return {"CANCELLED"}



def _preview_dither_block(w, h, props):
    """预览链路的块状抖动块边长 —— 与生成侧同一口径（GEN.dither_block_for）。"""
    size_mm = float(props.size_mm)
    if w >= h:
        sx, sy = size_mm, size_mm * h / float(w)
    else:
        sy, sx = size_mm, size_mm * w / float(h)
    return GEN.dither_block_for(w, h, sx, sy,
                                nozzle=getattr(props, "nozzle_mm", None))


def _preview_pixel_mm(w, h, props):
    """预览链路的单格物理边长 —— 与生成侧 ``min(size_x/w, size_y/h)`` 同一算法。

    「整块上色」的碎色块合并阈值是按毫米给的，换算成格数必须用**同一个**
    pixel_mm；预览这边算错一点，预览里看着够大的色块在实物上就会被并掉。
    """
    size_mm = float(props.size_mm)
    if w >= h:
        return size_mm / float(w)
    return size_mm / float(h)


def _stack_preview_image(grid, w, h, props, prof, single=False):
    """叠色卡（单面 / 双面）的配色预览图：与 ``GEN.generate`` 同一套堆叠模型。

    构造统一走 ``GEN.build_stack_matcher`` / ``GEN.build_card_stacker``（预览与
    生成唯一构造处），把**真实 stack_grid** 喂给 ``make_preview_image``，按同一
    呈色模型算呈现色。
    """
    gkey = getattr(props, "mix_group", C.DEFAULT_COLOR_GROUP)
    if gkey not in C.COLOR_GROUPS:
        gkey = C.DEFAULT_COLOR_GROUP
    pal = C.color_group_palette(
        gkey, basis=getattr(props, "color_basis", C.DEFAULT_COLOR_BASIS))
    keys = list(C.color_group_keys(gkey))
    dblk = _preview_dither_block(w, h, props)
    if single:
        # 单面叠色：层数固定 C.SINGLE_BANDS（8），白隔离归零
        bands = int(C.SINGLE_BANDS)
        below = ("W",) * int(C.SINGLE_WHITE_LAYERS)
        _, seq = GEN.compute_card_plan(
            grid, w, h, keys, bands, palette=pal,
            weight_levels=float(prof.get("weight_levels", 0.0)),
            merge_below=float(prof.get("merge_below", 0.0)),
            dither_size=int(prof.get("dither", CE.DEFAULT_DITHER_SIZE)),
            white_snap=float(prof.get("white_snap", 1.01)),
            base_key="W", mirror=False,
            max_components=int(prof.get("max_components", 0) or 0),
            dither_block=dblk,
            color_match=str(getattr(props, "color_match",
                                    C.DEFAULT_COLOR_MATCH)),
            min_feature_mm=float(prof.get("min_feature_mm",
                                          C.MIN_PRINT_FEATURE_MM)),
            block_px=int(prof.get("block_px", 1) or 1),
            max_stacks=int(prof.get("max_stacks", 0) or 0),
            min_width_mm=float(prof.get("min_width_mm", C.MIN_PRINT_WIDTH_MM)),
            pixel_mm=_preview_pixel_mm(w, h, props),
            below=below,
            base_first=bool(C.SINGLE_WHITE_AS_LAYER), pad_to=bands)
        return GEN.make_preview_image(
            grid, w, h, keys, None, palette=pal,
            stack_grid=seq, stack_mirror=False, stack_below=below)
    # 双面卡固定每面 6 层、白可排到彩膜外侧 —— 与 generate 的 card 分支同参。
    bands = max(C.MIN_STACK_BANDS, min(C.MAX_STACK_BANDS,
                                      C.CARD_BANDS_PER_SIDE))
    if str(getattr(props, "color_match", C.DEFAULT_COLOR_MATCH)) == "solid":
        matcher = GEN.build_stack_matcher(
            keys, pal, prof, bands, grid=grid, w=w, h=h, base_key="W",
            mirror=True, pixel_mm=_preview_pixel_mm(w, h, props),
            progress=None, white_outer=True)
        return GEN.make_preview_image(
            grid, w, h, keys, None,
            palette=CE.resolve_palette(keys, pal),
            stack_grid=matcher._picks, stack_mirror=True,
            stack_bands=bands, white_outer=True)
    stacker = GEN.build_card_stacker(keys, pal, prof, bands,
                                     base_key="W", mirror=True,
                                     dither_block=dblk,
                                     white_outer=True)
    return GEN.make_preview_image(grid, w, h, keys, None,
                                  card_stacker=stacker)


def _mosaic_quality(props):
    """当前质量档对应的全色平板参数（色块数 / 最小色块 mm）。"""
    return (C.MOSAIC_QUALITY.get(getattr(props, "quality", C.DEFAULT_QUALITY))
            or C.MOSAIC_QUALITY[C.DEFAULT_QUALITY])


def _mosaic_preview_image(grid, w, h, props, prof):
    """平整色块板（mosaic）的配色预览图 —— **不需要任何呈色模型**。

    打出来的就是被分配的那个耗材色，所以预览 = 分区网格本身。整条链路上唯一
    可能"预览一套、打印另一套"的地方是**分区构造**（聚类 + 最小色块合并），
    因此这里必须走 ``MO.plan_for_params`` —— 与 ``GEN.generate`` 同一入口、
    同一 pixel_mm 换算，合并阈值算错一格都会让预览里的色块在实物上不存在。
    """
    size_mm = float(props.size_mm)
    if w >= h:
        sx, sy = size_mm, size_mm * h / float(w)
    else:
        sy, sx = size_mm, size_mm * w / float(h)
    pixel_mm = min(sx / float(w), sy / float(h))
    mq = _mosaic_quality(props)
    keys, palette, key_grid, _st = MO.plan_for_params(
        grid, w, h, pixel_mm, float(mq["min_mm"]))
    mgrid = [[palette[k] for k in line] for line in key_grid]
    return GEN.make_preview_image(grid, w, h, keys, None, mosaic_grid=mgrid)


def _mosaic_plan_for(props, grid, w, h):
    """给面板/分析用的分区结果 —— 与生成侧同一入口（``MO.plan_for_params``）。"""
    size_mm = float(props.size_mm)
    if w >= h:
        sx, sy = size_mm, size_mm * h / float(w)
    else:
        sy, sx = size_mm, size_mm * w / float(h)
    pixel_mm = min(sx / float(w), sy / float(h))
    mq = _mosaic_quality(props)
    return MO.plan_for_params(grid, w, h, pixel_mm, float(mq["min_mm"]))


def _mosaic_n(props):
    """当前设置的色块数（质量档决定）。"""
    return max(C.MIN_COLOR_COUNT,
               min(C.MAX_COLOR_COUNT, int(_mosaic_quality(props)["color_count"])))


def _mosaic_analysis_lines(props, grid, raw, w, h, qstats):
    """平整色块板的「色块 + 全色域」分析文本。

    分四段：① 要几卷耗材；② 色号清单（用户照着装槽）；③ 碎块合并情况；
    ④ 全色域分析（照片原色 vs N 色还原的误差分布 + 色彩构成）+ 建议色块数。
    """
    keys, _palette, _kg, st = _mosaic_plan_for(props, grid, w, h)
    # v1.0.14：底板色固定白（功能已删），分析文案照实报白。
    base_cn = I.t(C.BASE_COLORS.get("W", {}).get("cn", "白色"))
    shares = st.get("shares") or {}
    out = [I.t("色块分析（平整色块板）"),
           I.t("需要耗材：%d 卷彩色 + 1 卷底板色（%s）") % (len(keys), base_cn),
           I.t("换色次数约 %d 次（每层按色块数走一遍）")
           % max(0, len(keys) - 1),
           "",
           I.t("色号清单（按用量从多到少，照此装槽即可）：")]
    for i, k in enumerate(keys):
        out.append("   %2d. #%s   %5.1f%%" % (i + 1, k,
                                              float(shares.get(k, 0.0)) * 100.0))
    out.append("")
    out.append(I.t("最小色块 %.1f mm（判据 %d 格）｜已合并 %d 格")
               % (float(st.get("min_mm") or 0.0), int(st.get("min_px") or 0),
                  int(st.get("merged_px") or 0)))
    g = MO.gamut_report(raw, grid, qstats) if raw is not None else {}
    if g:
        out.append("")
        out.append(I.t("全色域分析（照片原色 vs %d 色还原）：") % len(keys))
        out.append(I.t("   色差 ΔE：中位 %.2f ｜ p90 %.2f ｜ 最大 %.2f")
                   % (g.get("dE_med", 0.0), g.get("dE_p90", 0.0),
                      g.get("dE_max", 0.0)))
        out.append(I.t("   覆盖率：ΔE≤1 %.0f%% ｜ ≤2 %.0f%% ｜ ≤3 %.0f%% ｜ ≤5 %.0f%%")
                   % (g.get("cover_1", 0.0) * 100.0, g.get("cover_2", 0.0) * 100.0,
                      g.get("cover_3", 0.0) * 100.0, g.get("cover_5", 0.0) * 100.0))
        out.append(I.t("   色彩构成：亮度中位 L*%.0f（p10 %.0f / p90 %.0f）")
                   % (g.get("lab_L_med", 0.0), g.get("lab_L_p10", 0.0),
                      g.get("lab_L_p90", 0.0)))
        out.append(I.t("   彩度中位 %.1f ｜ 中性色（灰黑白）占 %.0f%%")
                   % (g.get("lab_chroma_med", 0.0),
                      g.get("neutral_frac", 0.0) * 100.0))
        out.append(I.t("   量化：%d 种目标色 → %d 簇（平均损失 %.2f ΔE）")
                   % (int(g.get("unique_in", 0)), len(keys),
                      g.get("quant_dE_mean", 0.0)))
        hist = g.get("hue_hist") or []
        if hist:
            names = MO.hue_hist_labels()
            top = sorted(range(len(hist)), key=lambda i: -hist[i])[:4]
            out.append(I.t("   主色调（色相分布前四）：%s")
                       % "，".join("%s° %.0f%%" % (names[i], hist[i] * 100.0)
                                   for i in top))
    sug = MO.suggest_color_count(raw) if raw is not None else None
    if sug:
        out.append("")
        out.append(I.t("建议色块数：%d（再加色的覆盖率增益已 <0.5 个百分点）") % sug)
    return out


def _show_in_image_editor(img):
    """把图像编辑器切到指定图像（没有 GUI / 没有编辑器就静默跳过）。"""
    try:
        if bpy.context.screen is not None:
            for area in bpy.context.screen.areas:
                if area.type == "IMAGE_EDITOR":
                    area.spaces.active.image = img
                    break
    except Exception:
        pass


def _relief_preview_image(grid, w, h, props, prof, keys):
    """叠色浮雕 / 明信片正面的配色预览图 —— 与生成同一套镜像堆叠配色器。

    逐像素跑与 ``generate`` 相同的 ``compute_region`` 规划，拿真实 ``stack_grid``
    走 ``CE.stack_present_mirror``（正面 bands 层 + 回文，白点增益一致）；色板
    决议收敛到 ``GEN.geometry_palette``，与生成侧不会分叉。
    """
    params = props.as_params()
    pal = GEN.geometry_palette(params)
    order = list(CE.expand_order(keys))
    if C.RELIEF_SUBSTRATE_KEY not in order:
        order.append(C.RELIEF_SUBSTRATE_KEY)
    dblk = _preview_dither_block(w, h, props)
    bands = int(params.get("stack_bands", C.DEFAULT_STACK_BANDS))
    if str(getattr(props, "color_match", C.DEFAULT_COLOR_MATCH)) == "solid":
        stacker = GEN.build_stack_matcher(
            order, pal, prof, bands, grid=grid, w=w, h=h,
            base_key=C.RELIEF_SUBSTRATE_KEY, mirror=True,
            pixel_mm=_preview_pixel_mm(w, h, props), progress=None,
            white_outer=True)
    else:
        stacker = GEN.build_card_stacker(
            order, pal, prof, bands, base_key=C.RELIEF_SUBSTRATE_KEY,
            mirror=True, dither_block=dblk, white_outer=True)
    pal_resolved = CE.resolve_palette(order, pal)
    _zg, _kg, sgrid = GEN.compute_region(
        grid, w, h,
        float(params.get("base_mm", C.DEFAULT_BASE_MM)),
        float(params.get("relief_mm", C.DEFAULT_RELIEF_MM)),
        stacker=stacker, layer_mm=C.RELIEF_LAYER_MM,
        empty_key=C.RELIEF_SUBSTRATE_KEY)
    return GEN.make_preview_image(grid, w, h, order, None,
                                  palette=pal_resolved, stack_grid=sgrid,
                                  stack_mirror=True, stack_bands=bands,
                                  white_outer=True)


def _fit_output_size(image, res, crop=None):
    """按图片宽高把目标分辨率换算成采样网格 (ow, oh)。

    【为什么必须有 ensure_image + 显式防御】图片文件失联、选到「渲染结果 /
    查看器节点」这类空图像、或图片尚未加载完时，``image.size`` 返回 (0, 0)，
    直接拿它当分母会抛 ``float division by zero``（2026-09-13 实机报错）。
    这里先 ensure_image 尝试重载并给出中文指引，防御失败再抛可读的
    ValueError，而不是让裸的 ZeroDivisionError 冒给用户。

    ``crop``（v1.0.20）：去边框的比例。必须用**裁后**尺寸算比例 —— 否则
    分析/预览按原图比例分格、生成按裁后比例分格，两边格数对不上。
    """
    image = IA.ensure_image(image)
    iw, ih = int(image.size[0]), int(image.size[1])
    if iw <= 0 or ih <= 0:
        raise ValueError(I.t("图片没有有效像素（%d × %d），请重新载入图片。")
                         % (iw, ih))
    iw, ih = IA.effective_size(image, crop)
    if iw >= ih:
        return res, max(C.MIN_RES, int(round(res * ih / float(max(1, iw)))))
    return max(C.MIN_RES, int(round(res * iw / float(max(1, ih))))), res


def _info(op, message):
    op.report({"INFO"}, message)


def _is_ascii(path):
    try:
        str(path).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _default_export_dir():
    """导出目录的兜底值：D:\\AI项目文件夹\\叠色浮雕。

    【v1.7.7 改口径】此前这里是"若已打开 .blend 就落在 .blend 旁边，否则桌面"。
    于是同一个插件在不同会话里会把文件吐到两个地方：用户存过工程文件之后，
    导出的 3MF/OBJ 就悄悄跑到工程目录去了，桌面那个文件夹反而空了。
    【v1.1.1 / 2026-12-25】归档已迁到 D:\\AI项目文件夹\\叠色浮雕，默认落点随之
    统一；现在这条路径是**唯一**的默认落点，与 .blend 在哪、有没有打开工程都无关。
    （面板上的「导出目录」仍可手改，那是用户显式选择，当然尊重。）
    """
    return C.DEFAULT_EXPORT_DIR


def _focus_object(obj):
    """把视图对准生成结果（纯装饰，失败绝不能影响主流程）。"""
    try:
        for o in bpy.context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
    except Exception:
        pass
    try:
        if bpy.context.screen is not None:
            for area in bpy.context.screen.areas:
                if area.type == "VIEW_3D":
                    for space in area.spaces:
                        if space.type == "VIEW_3D":
                            space.shading.type = "MATERIAL"
                            space.overlay.show_overlays = True
                    break
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 载入图片
# ---------------------------------------------------------------------------
class CSTACK_OT_load_image(Operator):
    bl_idname = "cstack.load_image"
    bl_label = "载入图片"
    bl_description = "从磁盘读取图片作为叠色建模的输入"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = _props(context)
        raw = props.image_path
        if not raw:
            return _fail(self, I.t("载入图片"), I.t("请先选择一张图片文件。"))
        path = bpy.path.abspath(raw)
        try:
            img = IA.load_image_from_path(path)
        except Exception as exc:  # noqa: BLE001
            return _fail(self, I.t("载入图片失败"), "%s" % exc)
        _replace_image(props, "image", img)
        # v1.0.20：换图必须清零裁切 —— 上一张的白框比例套到新照片上，
        # 会静默裁掉新图的一块内容，而面板上只看到四个百分数，无从察觉。
        _reset_crop(props)
        props.clear_matte()
        props.clear_outline()    # v1.0.32：换图必须清勾线（旧轮廓套新图 = 静默裁错）
        try:
            w, h = int(img.size[0]), int(img.size[1])
        except Exception:
            w, h = 0, 0
        props.status_text = I.t("已载入图片：%s（%d × %d）") % (img.name, w, h)
        _info(self, I.t("已载入 %s") % img.name)
        return {"FINISHED"}


class CSTACK_OT_load_back_image(Operator):
    """浮雕明信片的反面图（v1.44.0 / R54）。与正面图完全分开的两份数据。"""

    bl_idname = "cstack.load_back_image"
    bl_label = "载入反面图片"
    bl_description = "从磁盘读取明信片反面的图片（文字 / 邮戳 / 二维码）"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = _props(context)
        raw = props.back_image_path
        if not raw:
            return _fail(self, I.t("载入反面图片"),
                         I.t("请先选择一张图片文件。"))
        path = bpy.path.abspath(raw)
        try:
            img = IA.load_image_from_path(path)
        except Exception as exc:  # noqa: BLE001
            return _fail(self, I.t("载入反面图片失败"), "%s" % exc)
        _replace_image(props, "back_image", img)
        try:
            w, h = int(img.size[0]), int(img.size[1])
        except Exception:
            w, h = 0, 0
        props.status_text = I.t("已载入反面图片：%s（%d × %d）") % (img.name, w, h)
        _info(self, I.t("已载入反面图 %s") % img.name)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 照片抠图（v1.0.23）：自动抠 + 画笔修补
# ---------------------------------------------------------------------------
class CSTACK_OT_auto_matte(Operator):
    """自动抠图：从外向内逐层剥掉纯色/近色背景，只保留主体。

    判据与实现在 ``core/matte.py``（逐层取边界最密色簇 + 厚度闸门，宁停勿啃）。
    蒙版按**预览分辨率**存进 props（``matte_mask`` 字符串），生成时再按网格
    最近邻缩放；背景格在建几何时整列跳过（异形板）。
    """

    bl_idname = "cstack.auto_matte"
    bl_label = "自动抠图"
    bl_description = "自动识别并去掉背景，只保留主体（之后可用「画笔修补」修边）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("自动抠图"), I.t("请先指定一张图片。"))
        try:
            img = IA.ensure_image(props.image)
            rgb = IA.read_source_rgb(img)
            arr = AC.preview_array(rgb, _crop_of(props))
            # 主体勾线（v1.0.32）：勾线外一律判背景，勾线内正常剥色。
            ol = props.outline_array()
            if ol is not None and tuple(ol.shape) != (
                    int(arr.shape[0]), int(arr.shape[1])):
                # 勾线与当前预览尺寸不符（例如刚换了裁切）→ 作废，不留错位的勾线
                props.clear_outline()
                ol = None
            mask, info = MT.auto_mask(arr, outline=ol)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return _fail(self, I.t("自动抠图失败"),
                         "%s" % (exc or I.t("未知错误（系统没有给出错误信息）")))
        props.set_matte(mask)
        keep_pct = float(info.get("kept_frac", 0.0)) * 100.0
        rounds = int(info.get("rounds") or 0)
        if ol is not None:
            if rounds <= 0:
                if info.get("stopped") == "interleaved":
                    msg = I.t("背景与主体颜色太接近，自动剥色会啃到主体，已停下（保留 %.0f%%）；可用「画笔修补」手动处理") % keep_pct
                elif info.get("stopped") == "outline-ref":
                    msg = I.t("勾线外背景颜色不均匀，已按勾线原样保留（%.0f%%）；勾线内的残留背景可用「画笔修补」擦除") % keep_pct
                elif info.get("stopped") == "outline-abnormal":
                    msg = I.t("剥色会啃掉勾线内大半区域，已停下（保留 %.0f%%）；请确认勾线画在主体外围的背景上，可用「画笔修补」手动处理") % keep_pct
                else:
                    msg = I.t("勾线内没找到可剥的纯色背景（保留 %.0f%%）；勾线外已全部去除，可用「画笔修补」再修边") % keep_pct
            else:
                msg = I.t("已按勾线抠图：剥掉 %d 层背景，保留主体 %.0f%%（预览里可画笔修补）") % (
                    rounds, keep_pct)
        elif rounds <= 0:
            if info.get("stopped") == "interleaved":
                msg = I.t("背景与主体颜色太接近，自动剥色会啃到主体，已停下（保留 %.0f%%）；可用「画笔修补」手动处理") % keep_pct
            else:
                msg = I.t("没找到可剥的纯色背景（保留 %.0f%%）；可用「画笔修补」手动擦掉背景") % keep_pct
        else:
            msg = I.t("已抠图：剥掉 %d 层背景，保留主体 %.0f%%（预览里可画笔修补）") % (
                rounds, keep_pct)
        props.status_text = msg
        try:
            _make_crop_preview(props)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        _info(self, msg)
        return {"FINISHED"}


class CSTACK_OT_matte_clear(Operator):
    """清除抠图蒙版，回到整张图都建模。"""

    bl_idname = "cstack.matte_clear"
    bl_label = "清除抠图"
    bl_description = "清除抠图，按整张图建模（背景也建材料）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = _props(context)
        props.clear_matte()
        props.status_text = I.t("已清除抠图：恢复整张图建模")
        if props.image is not None:
            try:
                _make_crop_preview(props)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        _info(self, props.status_text)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 预览图模态共用（v1.0.25）：滞轮缩放（鼠标锚点）+ 右键拖动平移
# ---------------------------------------------------------------------------

class _PreviewViewMixin:
    """「生成预览图」与「画笔修补」两个模态共用的视图导航。

    *_zoom / _pan_x / _pan_y* 是唯一状态：每次变化都按实测口径同步给
    IMAGE_EDITOR（``view_zoom_ratio`` 换 zoom，``view_pan`` 增量平移）。
    """

    def _space(self):
        try:
            for sp in self._area.spaces:
                if sp.type == "IMAGE_EDITOR":
                    return sp
        except Exception:  # noqa: BLE001
            pass
        return None

    def _win_region(self):
        try:
            for rg in self._area.regions:
                if rg.type == "WINDOW":
                    return rg
        except Exception:  # noqa: BLE001
            pass
        return None

    def _set_status(self, context, msg):
        try:
            context.workspace.status_text_set(msg)
        except Exception:  # noqa: BLE001
            pass

    def _add_draw(self):
        cls = (getattr(bpy.types, "SpaceImageEditor", None)
               or getattr(bpy.types, "SpaceImage", None))
        if cls is not None and hasattr(cls, "draw_handler_add"):
            self._draw_handle = cls.draw_handler_add(
                self._draw, (), "WINDOW", "POST_PIXEL")

    def _reset_view(self):
        """适应窗口（fit）：pan 归零，并把实际缩放读回状态。"""
        self._zoom = 1.0
        self._pan_x = 0.0
        self._pan_y = 0.0
        self._fit_zoom = 1.0
        self._zmin = 0.05
        self._zmax = VN.MAX_ZOOM
        try:
            rg = self._win_region()
            if rg is None:
                return
            with bpy.context.temp_override(area=self._area, region=rg):
                bpy.ops.image.view_all(fit_view=True)
                sp = self._space()
                if sp is not None:
                    z = float(sp.zoom_percentage) / 100.0
                    if z > 1e-6:
                        self._zoom = z
                        self._fit_zoom = z
                        self._zmin = max(0.01, z * VN.MIN_ZOOM_REL)
        except Exception:  # noqa: BLE001
            pass

    def _view_rect(self, rg):
        """预览图在 region 里的显示矩形：返回 (iw, ih, zoom, left, bottom)。

        ``left/bottom`` 是图像左下角相对 region 左下角的偏移（可负 = 超出
        窗口），与 ``event.mouse_x - rg.x`` 同口径；缩放/平移后依然成立。
        """
        if rg is None or self._img is None:
            return None
        rw, rh = float(rg.width), float(rg.height)
        iw, ih = float(self._img.size[0]), float(self._img.size[1])
        if rw <= 1 or rh <= 1 or iw <= 0 or ih <= 0:
            return None
        left, bottom, _w, _h = VN.view_rect(
            self._zoom, self._pan_x, self._pan_y, rw, rh, iw, ih)
        return iw, ih, self._zoom, left, bottom

    def _apply_view(self, rg, z_new, px_new, py_new):
        """把新状态写给 Blender 图像编辑器并更新自身状态。"""
        try:
            with bpy.context.temp_override(area=self._area, region=rg):
                if abs(float(z_new) - float(self._zoom)) > 1e-9:
                    bpy.ops.image.view_zoom_ratio(ratio=float(z_new))
                dx = float(px_new) - float(self._pan_x)
                dy = float(py_new) - float(self._pan_y)
                if abs(dx) > 1e-9 or abs(dy) > 1e-9:
                    bpy.ops.image.view_pan(offset=(dx, dy))
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        self._zoom = float(z_new)
        self._pan_x = float(px_new)
        self._pan_y = float(py_new)

    def _zoom_wheel(self, rg, event, factor):
        """滚轮缩放：以鼠标在图像上的位置为锚点。"""
        if rg is None or self._img is None:
            return
        rw, rh = float(rg.width), float(rg.height)
        iw, ih = float(self._img.size[0]), float(self._img.size[1])
        mx = float(event.mouse_x) - float(rg.x)
        my = float(event.mouse_y) - float(rg.y)
        z1, px1, py1 = VN.zoom_at(
            self._zoom, self._pan_x, self._pan_y, factor,
            mx, my, rw, rh, iw, ih, zmin=self._zmin, zmax=self._zmax)
        self._apply_view(rg, z1, px1, py1)

    def _pan_drag(self, rg, event, dx, dy):
        """右键拖动平移（dx/dy = 自上次移动的屏幕位移）。"""
        if rg is None:
            return
        rw, rh = float(rg.width), float(rg.height)
        px1, py1 = VN.pan_by(self._pan_x, self._pan_y, dx, dy,
                             self._zoom, rw, rh)
        self._apply_view(rg, self._zoom, px1, py1)

    def _px(self, rg, event):
        """鼠标 → 预览图像素坐标 (x 列, y 行自上而下)。画笔 / 勾线共用。"""
        view = self._view_rect(rg)
        if view is None:
            return None
        iw, ih, s, ox, oy = view
        mx = float(event.mouse_x) - float(rg.x)
        my = float(event.mouse_y) - float(rg.y)
        u = (mx - ox) / max(1e-6, iw * s)
        v = (my - oy) / max(1e-6, ih * s)
        u = min(1.0, max(0.0, u))
        v = min(1.0, max(0.0, v))
        x = u * iw
        y = (1.0 - v) * ih
        return x, y


# 数字键 1/2/3（含小键盘）切画笔三档
_BRUSH_KEYS = {
    "ONE": 0, "TWO": 1, "THREE": 2,
    "NUMPAD_1": 0, "NUMPAD_2": 1, "NUMPAD_3": 2,
}


def _draw_brush_hud(rg, active_level, zoom):
    """画笔模态左上角 HUD：三档笔刷按钮（当前档高亮）+ 缩放比例 + 操作提示。"""
    try:
        import blf
        import gpu
        from gpu_extras.batch import batch_for_shader
        rw, rh = float(rg.width), float(rg.height)
        font = 0
        size = 14
        blf.size(font, size)
        labels = [I.t(s) for s in VN.BRUSH_LABELS]
        zoom_txt = I.t("缩放 %d%%") % int(round(float(zoom) * 100.0))
        hint_txt = I.t("滚轮缩放 · 右键拖动平移 · 1/2/3 换笔刷")
        zw, zh = blf.dimensions(font, zoom_txt)
        hw, hh = blf.dimensions(font, hint_txt)
        x_chips0 = VN.HUD_X
        x_chips1 = x_chips0 + (VN.HUD_CHIP_W + VN.HUD_CHIP_GAP) * 3 - VN.HUD_CHIP_GAP
        y_row1 = rh - VN.HUD_Y_GAP - VN.HUD_CHIP_H
        x_zoom = x_chips1 + 10.0
        y_zoom = y_row1 + (VN.HUD_CHIP_H - zh) * 0.5
        y_hint = y_row1 - 6.0 - hh
        # 半透明底框
        bx0 = 8.0
        by0 = y_hint - 6.0
        bx1 = max(x_zoom + zw, VN.HUD_X + hw) + 8.0
        by1 = rh - 6.0
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        prev_blend = None
        try:
            prev_blend = gpu.state.blend_get()
        except Exception:  # noqa: BLE001
            pass
        try:
            gpu.state.blend_set("ALPHA")
            _tri(shader, batch_for_shader, bx0, by0, bx1 - bx0, by1 - by0,
                 (0.0, 0.0, 0.0, 0.5))
            for i, label in enumerate(labels):
                x0, y0, w, h = VN.hud_chip_rect(i, rw, rh)
                col = ((1.0, 0.55, 0.12, 0.95) if i == int(active_level)
                       else (0.12, 0.12, 0.12, 0.72))
                _tri(shader, batch_for_shader, x0, y0, w, h, col)
                tw, th = blf.dimensions(font, label)
                blf.color(font, 1.0, 1.0, 1.0, 1.0)
                blf.position(font, x0 + (w - tw) * 0.5,
                             y0 + (h - th) * 0.5, 0.0)
                blf.draw(font, label)
            blf.color(font, 1.0, 0.92, 0.70, 1.0)
            blf.position(font, x_zoom, y_zoom, 0.0)
            blf.draw(font, zoom_txt)
            blf.color(font, 0.92, 0.92, 0.92, 1.0)
            blf.position(font, VN.HUD_X, y_hint, 0.0)
            blf.draw(font, hint_txt)
        finally:
            if prev_blend is not None:
                try:
                    gpu.state.blend_set(prev_blend)
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass


def _tri(shader, batch_for_shader, x, y, w, h, rgba):
    """用 UNIFORM_COLOR 画一个实心矩形（HUD 用）。"""
    try:
        shader.uniform_float("color", rgba)
    except Exception:  # noqa: BLE001
        pass
    pos = [(x, y), (x + w, y), (x + w, y + h),
           (x, y), (x + w, y + h), (x, y + h)]
    batch = batch_for_shader(shader, "TRIS", {"pos": pos})
    batch.draw(shader)

# ---------------------------------------------------------------------------
# 主体勾线（v1.0.32）：手动轮廓 → 自动抠图的硬约束
# ---------------------------------------------------------------------------
class CSTACK_OT_outline_draw(Operator, _PreviewViewMixin):
    """主体勾线：在预览图上逐点勾出主体轮廓，自动抠图按勾线约束剥色。

    * 左键点击 = 加一个轮廓顶点（多次点击围成任意多边形）；
    * Backspace / Z = 撤销上一个顶点；
    * 回车 / 右键单击 = 闭合勾线并保存（至少 3 个顶点）；
    * Esc = 放弃本次勾线；滚轮缩放（鼠标锚点）、右键拖动平移。
    勾线外一律判背景、勾线内正常剥色：用户勾的线不必严丝合缝，
    轮廓内残留的纯色背景由自动抠图继续剥（剥不动就停，交给画笔）。
    """

    bl_idname = "cstack.outline_draw"
    bl_label = "主体勾线"
    bl_description = ("在预览图上逐点勾出主体轮廓（左键加顶点，回车或右键单击闭合）；"
                      "「自动抠图」将只保留勾线内的内容，勾线外一律判背景")
    bl_options = {"REGISTER", "UNDO"}

    _MIN_PTS = 3

    def execute(self, context):
        """无界面调用（后台/脚本）：勾线必须在预览图上交互完成。"""
        return _fail(self, I.t("主体勾线"),
                     I.t("请在 Blender 界面里点「主体勾线」，在预览图上勾画轮廓。"))

    def invoke(self, context, event):
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("主体勾线"), I.t("请先指定一张图片。"))
        area = getattr(context, "area", None)
        if (bpy.app.background or area is None
                or getattr(area, "type", "") != "VIEW_3D"):
            return self.execute(context)
        try:
            import numpy as _np
            self._np = _np
            rgb = IA.read_source_rgb(IA.ensure_image(props.image))
            self._base = AC.preview_array(rgb, _crop_of(props))
            self._props = props
            self._pts = []               # 轮廓顶点 (x, y)（预览图像素，y 自上而下）
            self._mouse = None
            self._shade_top = None       # 勾线外遮罩顶点（v1.0.33）
            self._shade_batch = None
            self._pan_down = False
            self._pan_last = None
            self._pan_moved = 0.0
            self._draw_handle = None
            self._area = area
            self._orig_type = area.type
            img = _make_crop_preview(props)
            self._img = img
            area.type = "IMAGE_EDITOR"
            sp = self._space()
            if sp is None:
                raise RuntimeError("no image editor space")
            sp.image = img
            self._reset_view()
            self._add_draw()
            self._set_status(context, self._hint())
            context.window_manager.modal_handler_add(self)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            self._cleanup(context, restore=True)
            return self.execute(context)
        return {"RUNNING_MODAL"}

    # ---- 界面辅助 -----------------------------------------------------
    def _hint(self):
        return I.t("左键=加顶点 · Backspace/Z=撤销 · 回车或右键单击=闭合保存 · Esc=放弃"
                   " · 滚轮缩放 · 右键拖动平移")

    def _screen_pt(self, rg, pt):
        """预览图像素坐标 → region 屏幕坐标 (x, y)。"""
        view = self._view_rect(rg)
        if view is None:
            return None
        iw, ih, s, ox, oy = view
        return (ox + float(pt[0]) * s,
                oy + (float(ih) - float(pt[1])) * s)

    # ---- 绘制轮廓 -----------------------------------------------------
    # ---- 勾线外暗遮罩（v1.0.33）：勾漏可视化 --------------------------
    _SHADE_CELL = 8          # 遮罩降采样格边长（预览图像素）
    _SHADE_ALPHA = 0.40

    def _rebuild_shade(self):
        """按当前顶点重建"勾线外"遮罩顶点（图像像素坐标，y 自上而下）。

        1/8 降采样光栅化（描线是视觉提示，精度足够）；只在加/撤顶点时重建。
        """
        self._shade_top = None
        self._shade_batch = None
        pts = list(getattr(self, "_pts", []))
        base = getattr(self, "_base", None)
        if len(pts) < 3 or base is None:
            return
        import numpy as np
        hh, ww = int(base.shape[0]), int(base.shape[1])
        d = self._SHADE_CELL
        gw, gh = max(1, -(-ww // d)), max(1, -(-hh // d))
        m = MT.rasterize_polygon([(x / d, y / d) for (x, y) in pts], gw, gh)
        ys, xs = np.nonzero(~m)
        if len(xs) == 0:
            return
        x0 = xs.astype(np.int64) * d
        y0 = ys.astype(np.int64) * d
        x1 = np.minimum(x0 + d, ww)
        y1 = np.minimum(y0 + d, hh)
        n = len(xs)
        vx = np.empty((n, 6), dtype=np.float64)
        vy = np.empty((n, 6), dtype=np.float64)
        vx[:, 0] = x0; vy[:, 0] = y0
        vx[:, 1] = x1; vy[:, 1] = y0
        vx[:, 2] = x1; vy[:, 2] = y1
        vx[:, 3] = x0; vy[:, 3] = y0
        vx[:, 4] = x1; vy[:, 4] = y1
        vx[:, 5] = x0; vy[:, 5] = y1
        self._shade_top = np.stack([vx.ravel(), vy.ravel()], axis=1)

    def _draw_shade(self, rg, shader):
        """半透明盖住勾线外区域（batch 存图像坐标，gpu.matrix 仿射到屏幕）。"""
        top = getattr(self, "_shade_top", None)
        if top is None:
            return
        view = self._view_rect(rg)
        if view is None:
            return
        iw, ih, s, ox, oy = view
        import gpu
        try:
            gpu.state.blend_set("ALPHA")
            gpu.matrix_push()
            try:
                # 图像像素坐标 (x, y_top) → region 像素：X = ox + x*s，
                # Y = oy + (ih - y_top)*s（y 翻转为 GL 向上）。
                gpu.matrix.multiply_matrix(_Matrix((
                    (float(s), 0.0, 0.0, float(ox)),
                    (0.0, -float(s), 0.0, float(oy) + float(ih) * float(s)),
                    (0.0, 0.0, 1.0, 0.0),
                    (0.0, 0.0, 0.0, 1.0))))
                shader.uniform_float("color", (0.0, 0.0, 0.0,
                                               self._SHADE_ALPHA))
                batch = getattr(self, "_shade_batch", None)
                if batch is None:
                    from gpu_extras.batch import batch_for_shader
                    self._shade_batch = batch_for_shader(
                        shader, "TRIS", {"pos": top})
                    batch = self._shade_batch
                batch.draw(shader)
            finally:
                gpu.matrix_pop()
        except Exception:  # noqa: BLE001
            pass

    def _draw(self):
        try:
            rg = self._win_region()
            if rg is None:
                return
            self._draw_hud(rg)
            pts = list(getattr(self, "_pts", []))
            mouse = getattr(self, "_mouse", None)
            if not pts and mouse is None:
                return
            import gpu
            from gpu_extras.batch import batch_for_shader
            shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            if len(pts) >= 3:
                self._draw_shade(rg, shader)
            try:
                gpu.state.line_width_set(2.0)
            except Exception:  # noqa: BLE001
                pass
            scr = []
            for p in pts:
                sp = self._screen_pt(rg, p)
                if sp is not None:
                    scr.append(sp)
            try:
                shader.uniform_float("color", (1.0, 0.85, 0.25, 1.0))
            except Exception:  # noqa: BLE001
                pass
            if len(scr) >= 2:
                batch = batch_for_shader(shader, "LINE_STRIP", {"pos": scr})
                batch.draw(shader)
            # 最后一点 → 鼠标的闭合预览线（虚化用低透明度）
            if len(scr) >= 1 and mouse is not None and rg is not None:
                mx = float(mouse[0]) - float(rg.x)
                my = float(mouse[1]) - float(rg.y)
                try:
                    shader.uniform_float("color", (1.0, 0.85, 0.25, 0.55))
                except Exception:  # noqa: BLE001
                    pass
                batch = batch_for_shader(shader, "LINES",
                                         {"pos": [scr[-1], (mx, my)]})
                batch.draw(shader)
            # 顶点小方块
            try:
                shader.uniform_float("color", (1.0, 0.45, 0.35, 1.0))
            except Exception:  # noqa: BLE001
                pass
            r = 3.0
            sq = []
            for (x, y) in scr:
                sq += [(x - r, y - r), (x + r, y - r), (x + r, y + r),
                       (x - r, y - r), (x + r, y + r), (x - r, y + r)]
            if sq:
                batch = batch_for_shader(shader, "TRIS", {"pos": sq})
                batch.draw(shader)
        except Exception:  # noqa: BLE001
            pass

    def _draw_hud(self, rg):
        """左上角 HUD：顶点数 + 操作提示（半透明底框）。"""
        try:
            import blf
            import gpu
            from gpu_extras.batch import batch_for_shader
            n = len(getattr(self, "_pts", []))
            font = 0
            size = 14
            blf.size(font, size)
            line1 = I.t("已勾 %d 个顶点（至少 %d 个后闭合）") % (n, self._MIN_PTS)
            if n >= 3:
                line2 = I.t("暗色区域 = 勾线外，将被删除（勾漏了就补点）")
                line3 = self._hint()
            else:
                line2 = self._hint()
                line3 = None
            w1, h1 = blf.dimensions(font, line1)
            w2, h2 = blf.dimensions(font, line2)
            w3, h3 = blf.dimensions(font, line3 or "")
            shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            prev_blend = None
            try:
                prev_blend = gpu.state.blend_get()
            except Exception:  # noqa: BLE001
                pass
            try:
                gpu.state.blend_set("ALPHA")
                bx0, by1 = 8.0, float(rg.height) - 6.0
                bx1 = 16.0 + max(w1, w2, w3) + 8.0
                by0 = by1 - h1 - h2 - (h3 + 8.0 if line3 else 0.0) - 24.0
                _tri(shader, batch_for_shader, bx0, by0,
                     bx1 - bx0, by1 - by0, (0.0, 0.0, 0.0, 0.5))
                blf.color(font, 1.0, 0.92, 0.70, 1.0)
                blf.position(font, 16.0, by1 - h1 - 8.0, 0.0)
                blf.draw(font, line1)
                blf.color(font, 1.0, 0.62, 0.45, 1.0)
                blf.position(font, 16.0, by1 - h1 - h2 - 16.0, 0.0)
                blf.draw(font, line2)
                if line3:
                    blf.color(font, 0.92, 0.92, 0.92, 1.0)
                    blf.position(font, 16.0,
                                 by1 - h1 - h2 - h3 - 24.0, 0.0)
                    blf.draw(font, line3)
            finally:
                if prev_blend is not None:
                    try:
                        gpu.state.blend_set(prev_blend)
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001
            pass

    # ---- 保存 / 清理 --------------------------------------------------
    def _finish(self, context):
        pts = list(getattr(self, "_pts", []))
        base = getattr(self, "_base", None)
        try:
            if len(pts) < self._MIN_PTS or base is None:
                msg = I.t("勾线至少需要 %d 个顶点，已取消") % self._MIN_PTS
            else:
                hh, ww = int(base.shape[0]), int(base.shape[1])
                mask = MT.rasterize_polygon(pts, ww, hh)
                n = int(mask.sum())
                if n < max(16, int(MT.OUTLINE_MIN_FRAC * ww * hh)):
                    msg = I.t("勾线区域太小，请勾住整个主体后再闭合")
                else:
                    self._props.set_outline(mask)
                    pct = float(n) / float(ww * hh) * 100.0
                    msg = I.t("勾线完成：主体轮廓占 %.0f%%；点「自动抠图」将只保留勾线内的内容") % pct
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            msg = I.t("勾线保存失败：%s") % exc
        props = getattr(self, "_props", None)
        if props is not None:
            props.status_text = msg
        _info(self, msg)
        self._cleanup(context, restore=True)

    def _cleanup(self, context, restore=False):
        try:
            cls = (getattr(bpy.types, "SpaceImageEditor", None)
                   or getattr(bpy.types, "SpaceImage", None))
            if getattr(self, "_draw_handle", None) is not None and cls is not None:
                try:
                    cls.draw_handler_remove(self._draw_handle, "WINDOW")
                except Exception:  # noqa: BLE001
                    pass
        finally:
            self._draw_handle = None
        self._pts = []
        self._mouse = None
        self._shade_top = None
        self._shade_batch = None
        self._pan_down = False
        self._pan_last = None
        self._pan_moved = 0.0
        try:
            context.workspace.status_text_set(None)
        except Exception:  # noqa: BLE001
            pass
        if restore and getattr(self, "_area", None) is not None:
            try:
                if getattr(self._area, "type", "") != self._orig_type:
                    self._area.type = self._orig_type
            except Exception:  # noqa: BLE001
                pass
        self._area = None
        self._img = None
        self._base = None

    def cancel(self, context):
        self._cleanup(context, restore=True)

    # ---- 模态事件 -----------------------------------------------------
    def modal(self, context, event):
        try:
            area = self._area
            if area is None or getattr(area, "type", "") != "IMAGE_EDITOR":
                self._cleanup(context, restore=False)
                return {"FINISHED"}
            rg = self._win_region()
            et = event.type
            if et == "MOUSEMOVE":
                self._mouse = (event.mouse_x, event.mouse_y)
                if self._pan_down and rg is not None:
                    dx = float(event.mouse_x) - float(self._pan_last[0])
                    dy = float(event.mouse_y) - float(self._pan_last[1])
                    self._pan_last = (event.mouse_x, event.mouse_y)
                    if abs(dx) > 0.0 or abs(dy) > 0.0:
                        self._pan_moved += abs(dx) + abs(dy)
                        self._pan_drag(rg, event, dx, dy)
                    area.tag_redraw()
                elif rg is not None:
                    area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et == "LEFTMOUSE" and event.value == "PRESS":
                px = self._px(rg, event)
                if px is not None:
                    self._pts.append((px[0], px[1]))
                    self._rebuild_shade()
                    area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et == "RIGHTMOUSE":
                if event.value == "PRESS":
                    # 右键按下先当"准备拖动平移"：松开时没怎么动 = 单击闭合保存
                    self._pan_down = True
                    self._pan_last = (event.mouse_x, event.mouse_y)
                    self._pan_moved = 0.0
                    return {"RUNNING_MODAL"}
                if event.value == "RELEASE":
                    if self._pan_down:
                        self._pan_down = False
                        self._pan_last = None
                        if self._pan_moved < VN.PAN_CLICK_SLOP:
                            self._finish(context)
                            return {"FINISHED"}
                    return {"RUNNING_MODAL"}
                return {"RUNNING_MODAL"}
            if et in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
                self._finish(context)
                return {"FINISHED"}
            if et == "ESC" and event.value == "PRESS":
                msg = I.t("已取消勾线（未保存）")
                props = getattr(self, "_props", None)
                if props is not None:
                    props.status_text = msg
                self._cleanup(context, restore=True)
                return {"FINISHED"}
            if et in {"BACK_SPACE", "Z"} and event.value == "PRESS":
                if self._pts:
                    self._pts.pop()
                    self._rebuild_shade()
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
                f = (VN.ZOOM_STEP if et == "WHEELUPMOUSE"
                     else 1.0 / VN.ZOOM_STEP)
                self._zoom_wheel(rg, event, f)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et in {"MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM",
                      "MOUSEZOOM", "MOUSEPAN"}:
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            try:
                self._cleanup(context, restore=True)
            except Exception:  # noqa: BLE001
                pass
            return {"FINISHED"}


class CSTACK_OT_outline_clear(Operator):
    """清除主体勾线。"""

    bl_idname = "cstack.outline_clear"
    bl_label = "清除勾线"
    bl_description = "清除手动勾画的主体轮廓，自动抠图恢复从图像四周剥色"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = _props(context)
        props.clear_outline()
        props.status_text = I.t("已清除勾线：自动抠图恢复常规剥色")
        _info(self, props.status_text)
        return {"FINISHED"}



class CSTACK_OT_matte_brush(Operator, _PreviewViewMixin):
    """画笔修补抠图：图像编辑器里直接涂抹蒙版。

    * 左键拖动 = 擦掉（当背景，不建模）；Shift+左键拖动 = 刷回（当主体）；
    * 滚轮缩放（以鼠标位置为锚点）；右键拖动平移；
    * 笔刷三档（细/中/粗）：左上角按钮点选，或数字键 1/2/3；
    * 回车 / Esc / 右键单击退出。
    没有蒙版时以"全保留"起步 —— 复杂实景背景可以完全手动擦。
    """

    bl_idname = "cstack.matte_brush"
    bl_label = "画笔修补"
    bl_description = ("在预览图上用画笔修补抠图：左键拖动擦背景，"
                      "Shift+左键刷回主体；滚轮缩放、右键拖动平移；"
                      "左上角按钮或 1/2/3 切换三档笔刷；回车返回")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        """无界面调用：没有蒙版就建一张"全保留"蒙版（只改参数，不弹编辑器）。"""
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("画笔修补"), I.t("请先指定一张图片。"))
        try:
            m = props.matte_array()
            if m is None:
                import numpy as _np
                img = _make_crop_preview(props)
                hh, ww = int(img.size[1]), int(img.size[0])
                props.set_matte(_np.ones((hh, ww), dtype=bool))
                img = _make_crop_preview(props)
            else:
                img = _make_crop_preview(props)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return _fail(self, I.t("画笔修补失败"),
                         "%s" % (exc or I.t("未知错误（系统没有给出错误信息）")))
        msg = I.t("蒙版已就绪：点「画笔修补」可在预览图上涂抹（左键擦背景 / Shift+左键刷回）")
        props.status_text = msg
        _info(self, msg)
        return {"FINISHED"}

    # ---- 交互模式 -----------------------------------------------------
    def invoke(self, context, event):
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("画笔修补"), I.t("请先指定一张图片。"))
        area = getattr(context, "area", None)
        if (bpy.app.background or area is None
                or getattr(area, "type", "") != "VIEW_3D"):
            return self.execute(context)
        try:
            import numpy as _np
            self._np = _np
            rgb = IA.read_source_rgb(IA.ensure_image(props.image))
            base = AC.preview_array(rgb, _crop_of(props))     # 未合成棋盘格的底图
            hh, ww = int(base.shape[0]), int(base.shape[1])
            mask = props.matte_array()
            if mask is None or tuple(mask.shape) != (hh, ww):
                mask = _np.ones((hh, ww), dtype=bool)         # 全保留起步
                props.set_matte(mask)
                mask = props.matte_array()
            self._props = props
            self._base = base
            self._mask = mask.astype(bool).copy()
            self._area = area
            self._orig_type = area.type
            self._brush_level = VN.DEFAULT_BRUSH_LEVEL
            self._brush = VN.brush_radius(self._brush_level, ww, hh)
            self._painting = False
            self._paint_val = False
            self._last_px = None
            self._mouse = None
            self._pan_down = False
            self._pan_last = None
            self._pan_moved = 0.0
            self._draw_handle = None
            img = _make_crop_preview(props)
            self._img = img
            area.type = "IMAGE_EDITOR"
            sp = self._space()
            if sp is None:
                raise RuntimeError("no image editor space")
            sp.image = img
            self._reset_view()
            self._add_draw()
            self._set_status(context, self._hint())
            context.window_manager.modal_handler_add(self)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            self._cleanup(context, restore=True)
            return self.execute(context)
        return {"RUNNING_MODAL"}

    # ---- 界面辅助 -----------------------------------------------------
    def _hint(self):
        return I.t("左键拖动=擦掉背景 · Shift+左键=刷回主体 · 滚轮缩放 · 右键拖动平移 · 1/2/3 换笔刷 · 回车完成")

    def _set_brush_level(self, level):
        """切换笔刷三档（0 细 / 1 中 / 2 粗）。"""
        self._brush_level = max(0, min(len(VN.BRUSH_LEVELS) - 1, int(level)))
        hh, ww = self._mask.shape
        self._brush = VN.brush_radius(self._brush_level, ww, hh)

    # ---- 绘制笔刷光标 -------------------------------------------------
    def _draw(self):
        try:
            rg = self._win_region()
            if rg is None:
                return
            _draw_brush_hud(rg, getattr(self, "_brush_level", 0),
                            getattr(self, "_zoom", 1.0))
            view = self._view_rect(rg)
            if view is None or self._mouse is None:
                return
            iw, ih, s, ox, oy = view
            import math as _m
            import gpu
            from gpu_extras.batch import batch_for_shader
            shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            try:
                gpu.state.line_width_set(2.0)
            except Exception:  # noqa: BLE001
                pass
            try:
                col = ((0.35, 0.85, 1.0, 1.0) if self._painting and self._paint_val
                       else ((1.0, 0.45, 0.35, 1.0) if self._painting
                             else (1.0, 0.85, 0.25, 1.0)))
                shader.uniform_float("color", col)
            except Exception:  # noqa: BLE001
                pass
            cx = float(self._mouse[0]) - float(rg.x)
            cy = float(self._mouse[1]) - float(rg.y)
            rad = max(1.0, float(self._brush) * float(s))
            pts = [(cx + rad * _m.cos(2.0 * _m.pi * i / 20.0),
                    cy + rad * _m.sin(2.0 * _m.pi * i / 20.0))
                   for i in range(20)]
            batch = batch_for_shader(shader, "LINE_LOOP", {"pos": pts})
            batch.draw(shader)
        except Exception:  # noqa: BLE001
            pass

    # ---- 蒙版同步 -----------------------------------------------------
    def _sync(self, area):
        """把内存蒙版写回 props + 刷新预览图（原地刷像素，不重建数据块）。"""
        try:
            self._props.set_matte(self._mask)
            comp = MT.composite(self._base, self._mask)
            IA.update_rgb_image(self._img, comp)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        try:
            area.tag_redraw()
        except Exception:  # noqa: BLE001
            pass

    # ---- 模态事件 -----------------------------------------------------
    def modal(self, context, event):
        try:
            area = self._area
            if area is None or getattr(area, "type", "") != "IMAGE_EDITOR":
                self._cleanup(context, restore=False)
                return {"FINISHED"}
            rg = self._win_region()
            et = event.type
            if et == "MOUSEMOVE":
                self._mouse = (event.mouse_x, event.mouse_y)
                if self._pan_down and rg is not None:
                    dx = float(event.mouse_x) - float(self._pan_last[0])
                    dy = float(event.mouse_y) - float(self._pan_last[1])
                    self._pan_last = (event.mouse_x, event.mouse_y)
                    if abs(dx) > 0.0 or abs(dy) > 0.0:
                        self._pan_moved += abs(dx) + abs(dy)
                        self._pan_drag(rg, event, dx, dy)
                        area.tag_redraw()
                    return {"RUNNING_MODAL"}
                if self._painting and self._last_px is not None:
                    px = self._px(rg, event)
                    if px is not None:
                        MT.paint_stroke(self._mask, self._last_px[0],
                                        self._last_px[1], px[0], px[1],
                                        self._brush, self._paint_val)
                        self._last_px = px
                        self._sync(area)
                else:
                    area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et == "LEFTMOUSE":
                if event.value == "PRESS":
                    if rg is not None:
                        mx = float(event.mouse_x) - float(rg.x)
                        my = float(event.mouse_y) - float(rg.y)
                        hit = VN.hud_hit(mx, my, float(rg.width),
                                         float(rg.height))
                        if hit >= 0:
                            # 点左上角三档笔刷按钮：切档，不落笔
                            self._set_brush_level(hit)
                            self._set_status(context, self._hint())
                            area.tag_redraw()
                            return {"RUNNING_MODAL"}
                    px = self._px(rg, event)
                    if px is not None:
                        # Shift 按下 = 刷回主体；不按 = 擦掉背景
                        self._paint_val = bool(getattr(event, "shift", False))
                        self._painting = True
                        self._last_px = px
                        self._mouse = (event.mouse_x, event.mouse_y)
                        MT.paint_disk(self._mask, px[0], px[1], self._brush,
                                      self._paint_val)
                        self._sync(area)
                    return {"RUNNING_MODAL"}
                if event.value == "RELEASE":
                    if self._painting:
                        self._painting = False
                        self._last_px = None
                        self._sync(area)
                    return {"RUNNING_MODAL"}
                return {"RUNNING_MODAL"}
            if et == "RIGHTMOUSE":
                if event.value == "PRESS":
                    # 右键按下先当"准备拖动平移"：松开时没怎么动才算单击退出
                    self._pan_down = True
                    self._pan_last = (event.mouse_x, event.mouse_y)
                    self._pan_moved = 0.0
                    return {"RUNNING_MODAL"}
                if event.value == "RELEASE":
                    if self._pan_down:
                        self._pan_down = False
                        self._pan_last = None
                        if self._pan_moved < VN.PAN_CLICK_SLOP:
                            self._finish(context)
                            return {"FINISHED"}
                    return {"RUNNING_MODAL"}
                return {"RUNNING_MODAL"}
            if et in {"RET", "NUMPAD_ENTER", "ESC"} and event.value == "PRESS":
                self._finish(context)
                return {"FINISHED"}
            lv = _BRUSH_KEYS.get(et)
            if lv is not None and event.value == "PRESS":
                self._set_brush_level(lv)
                self._set_status(context, self._hint())
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
                f = (VN.ZOOM_STEP if et == "WHEELUPMOUSE"
                     else 1.0 / VN.ZOOM_STEP)
                self._zoom_wheel(rg, event, f)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et in {"MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM",
                      "MOUSEZOOM", "MOUSEPAN"}:
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            try:
                self._finish(context)
            except Exception:  # noqa: BLE001
                pass
            return {"FINISHED"}

    def _finish(self, context):
        try:
            pct = float(MT.kept_fraction(self._mask)) * 100.0
            msg = I.t("画笔修补完成：保留主体 %.0f%%") % pct
            props = getattr(self, "_props", None)
            if props is not None:
                props.status_text = msg
            _info(self, msg)
        except Exception:  # noqa: BLE001
            pass
        self._cleanup(context, restore=True)

    def _cleanup(self, context, restore=False):
        try:
            cls = (getattr(bpy.types, "SpaceImageEditor", None)
                   or getattr(bpy.types, "SpaceImage", None))
            if getattr(self, "_draw_handle", None) is not None and cls is not None:
                try:
                    cls.draw_handler_remove(self._draw_handle, "WINDOW")
                except Exception:  # noqa: BLE001
                    pass
        finally:
            self._draw_handle = None
        self._painting = False
        self._last_px = None
        self._mouse = None
        self._pan_down = False
        self._pan_last = None
        self._pan_moved = 0.0
        try:
            context.workspace.status_text_set(None)
        except Exception:  # noqa: BLE001
            pass
        if restore and getattr(self, "_area", None) is not None:
            try:
                if getattr(self._area, "type", "") != self._orig_type:
                    self._area.type = self._orig_type
            except Exception:  # noqa: BLE001
                pass
        self._area = None
        self._img = None
        self._base = None
        self._mask = None

    def cancel(self, context):
        self._cleanup(context, restore=True)


# ---------------------------------------------------------------------------
# 预处理预览（v1.0.21）：裁边后的照片预览图 + 在预览图上框选裁切
# ---------------------------------------------------------------------------
def _make_crop_preview(props):
    """按当前裁切生成裁后预览图并绑到 ``props.crop_preview``，返回 Image。

    预览图只用于人眼确认裁边效果；用 ``AC.preview_array`` 裁切并按整数步长
    限量下采样（最长边 ≤ ``AC.PREVIEW_MAX_PX``），不参与颜色分析。
    """
    if props.image is None:
        raise ValueError(I.t("请先在第 1 步载入图片。"))
    rgb = IA.read_source_rgb(IA.ensure_image(props.image))
    arr = AC.preview_array(rgb, _crop_of(props))
    # v1.0.23 抠图：有蒙版时预览里把背景盖成棋盘格（所见即所建：棋盘格处没有材料）
    m = props.matte_array()
    if m is not None:
        if tuple(m.shape) != (int(arr.shape[0]), int(arr.shape[1])):
            # 蒙版与当前预览尺寸不符（例如刚换了裁切）→ 作废，不留错位的蒙版
            props.clear_matte()
        else:
            try:
                arr = MT.composite(arr, m)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
    # v1.0.32 勾线：与当前预览尺寸不符 → 同样作废（坐标系已变，留着必错）
    _ol = props.outline_array()
    if _ol is not None and tuple(_ol.shape) != (
            int(arr.shape[0]), int(arr.shape[1])):
        props.clear_outline()
    # write_rgb_image 会移除同名旧图 —— 先把 props 里的旧引用摘干净
    props.crop_preview = None
    img = IA.write_rgb_image(arr, AC.PREVIEW_IMAGE_NAME)
    props.crop_preview = img
    return img


def _crop_msg(props):
    """裁切读数（面板 / 状态栏 / 退出提示共用同一组数字与句子）。"""
    _c = _crop_of(props)
    if not AC.has_crop(_c):
        return ""
    try:
        nw, nh = IA.effective_size(props.image, _c)
    except Exception:  # noqa: BLE001
        return ""
    return I.t("已裁 上%.1f%% 下%.1f%% 左%.1f%% 右%.1f%% ｜ 剩 %d × %d") % (
        float(props.crop_top) * 100.0, float(props.crop_bottom) * 100.0,
        float(props.crop_left) * 100.0, float(props.crop_right) * 100.0,
        nw, nh)


class CSTACK_OT_crop_preview(Operator, _PreviewViewMixin):
    """生成裁边后的照片预览图；在预览图上拖动即可框选保留区域。

    * ``execute``（无界面 / 脚本调用）：只生成预览图并绑到 ``props.crop_preview``；
    * ``invoke``（界面点击）：先切到图像编辑器显示预览图，再进入模态 —
      在图上拖动框选要保留的区域（松手即裁切并刷新预览），回车/右键单击返回
      3D 视图，Esc 先取消当前拖框、再按一次退出；
    * 滚轮缩放（鼠标锚点）、右键拖动平移（v1.0.25）；框选坐标实时按当前
      zoom/pan 换算，缩放平移后框选依然对齐。
    """

    bl_idname = "cstack.crop_preview"
    bl_label = "生成预览图"
    bl_description = ("生成裁边后的照片预览图并在图像编辑器里查看；"
                      "在图上拖动可框选保留区域、松开即裁切；"
                      "滚轮缩放、右键拖动平移，回车返回")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        """只生成预览图（无界面环境 / 脚本调用 / invoke 降级都走这里）。"""
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("生成预览图失败"),
                         I.t("请先在第 1 步载入图片。"))
        try:
            img = _make_crop_preview(props)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return _fail(self, I.t("生成预览图失败"),
                         "%s" % (exc or I.t("未知错误（系统没有给出错误信息）")))
        msg = I.t("已生成预览图：%s（在图像编辑器里查看）") % img.name
        props.status_text = msg
        _info(self, msg)
        # 若界面里已经有图像编辑器，直接把它切到这张预览图
        try:
            for area in context.screen.areas:
                if area.type != "IMAGE_EDITOR":
                    continue
                for sp in area.spaces:
                    if sp.type == "IMAGE_EDITOR":
                        sp.image = img
                        break
        except Exception:  # noqa: BLE001
            pass
        return {"FINISHED"}

    # ------------------------------------------------------------------
    # 交互模式（invoke → modal）：图像编辑器里显示预览 + 叠加拖框
    # ------------------------------------------------------------------
    def invoke(self, context, event):
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("生成预览图失败"),
                         I.t("请先在第 1 步载入图片。"))
        area = getattr(context, "area", None)
        if (bpy.app.background or area is None
                or getattr(area, "type", "") != "VIEW_3D"):
            return self.execute(context)
        try:
            img = _make_crop_preview(props)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return _fail(self, I.t("生成预览图失败"),
                         "%s" % (exc or I.t("未知错误（系统没有给出错误信息）")))
        self._props_obj = props
        self._area = area
        self._orig_type = area.type
        self._img = img
        self._dragging = False
        self._start = None
        self._cur = None
        self._pan_down = False
        self._pan_last = None
        self._pan_moved = 0.0
        self._draw_handle = None
        try:
            area.type = "IMAGE_EDITOR"
            sp = self._space()
            if sp is None:
                raise RuntimeError("no image editor space")
            sp.image = img
            self._reset_view()
            self._add_draw()
            self._set_status(context,
                             I.t("拖动框选保留区域（松开即裁切）· 滚轮缩放 · 右键拖动平移 · 回车返回"))
            context.window_manager.modal_handler_add(self)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            self._cleanup(context, restore=True)
            return self.execute(context)
        return {"RUNNING_MODAL"}

    # ---- 界面辅助 -----------------------------------------------------
    def _uv(self, rg, event):
        """鼠标窗口坐标 → 预览图归一化坐标 (u, v)，v 自下而上（0 底 1 顶）。"""
        view = self._view_rect(rg)
        if view is None:
            return None
        iw, ih, s, ox, oy = view
        mx = float(event.mouse_x) - float(rg.x)
        my = float(event.mouse_y) - float(rg.y)
        u = (mx - ox) / max(1e-6, iw * s)
        v = (my - oy) / max(1e-6, ih * s)
        return (min(1.0, max(0.0, u)), min(1.0, max(0.0, v)))

    # ---- 绘制选框 -----------------------------------------------------
    def _draw(self):
        try:
            if not self._dragging or self._start is None or self._cur is None:
                return
            rg = self._win_region()
            view = self._view_rect(rg)
            if view is None:
                return
            iw, ih, s, ox, oy = view
            u0, u1 = sorted((self._start[0], self._cur[0]))
            v0, v1 = sorted((self._start[1], self._cur[1]))
            x0 = ox + u0 * iw * s
            x1 = ox + u1 * iw * s
            y0 = oy + v0 * ih * s
            y1 = oy + v1 * ih * s
            import gpu
            from gpu_extras.batch import batch_for_shader
            shader = gpu.shader.from_builtin("UNIFORM_COLOR")
            try:
                gpu.state.line_width_set(2.0)
            except Exception:  # noqa: BLE001
                pass
            try:
                shader.uniform_float("color", (1.0, 0.78, 0.18, 1.0))
            except Exception:  # noqa: BLE001
                pass
            batch = batch_for_shader(
                shader, "LINE_LOOP",
                {"pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]})
            batch.draw(shader)
        except Exception:  # noqa: BLE001
            pass

    # ---- 模态事件 -----------------------------------------------------
    def modal(self, context, event):
        try:
            area = self._area
            if area is None or getattr(area, "type", "") != "IMAGE_EDITOR":
                self._cleanup(context, restore=False)
                return {"FINISHED"}
            rg = self._win_region()
            et = event.type
            if et == "MOUSEMOVE":
                if self._pan_down and rg is not None:
                    dx = float(event.mouse_x) - float(self._pan_last[0])
                    dy = float(event.mouse_y) - float(self._pan_last[1])
                    self._pan_last = (event.mouse_x, event.mouse_y)
                    if abs(dx) > 0.0 or abs(dy) > 0.0:
                        self._pan_moved += abs(dx) + abs(dy)
                        self._pan_drag(rg, event, dx, dy)
                        area.tag_redraw()
                    return {"RUNNING_MODAL"}
                if self._dragging:
                    uv = self._uv(rg, event)
                    if uv is not None:
                        self._cur = uv
                        area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et == "LEFTMOUSE":
                if event.value == "PRESS":
                    uv = self._uv(rg, event)
                    if uv is not None:
                        self._dragging = True
                        self._start = uv
                        self._cur = uv
                        area.tag_redraw()
                    return {"RUNNING_MODAL"}
                if event.value == "RELEASE":
                    if self._dragging:
                        uv = self._uv(rg, event)
                        if uv is not None:
                            self._cur = uv
                        self._dragging = False
                        self._apply_box(context)
                        area.tag_redraw()
                    return {"RUNNING_MODAL"}
                return {"RUNNING_MODAL"}
            if et in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
                self._finish(context)
                return {"FINISHED"}
            if et == "ESC" and event.value == "PRESS":
                if self._dragging:
                    # 第一次 Esc：取消当前正在拖的框，留在预览里
                    self._dragging = False
                    self._start = None
                    self._cur = None
                    area.tag_redraw()
                    return {"RUNNING_MODAL"}
                self._finish(context)
                return {"FINISHED"}
            if et == "RIGHTMOUSE":
                if event.value == "PRESS":
                    if self._dragging:
                        # 正在拖框：右键先取消当前框，留在预览里
                        self._dragging = False
                        self._start = None
                        self._cur = None
                        area.tag_redraw()
                        return {"RUNNING_MODAL"}
                    # 右键按下先当"准备拖动平移"：松开时几乎没动才算单击退出
                    self._pan_down = True
                    self._pan_last = (event.mouse_x, event.mouse_y)
                    self._pan_moved = 0.0
                    return {"RUNNING_MODAL"}
                if event.value == "RELEASE":
                    if self._pan_down:
                        self._pan_down = False
                        self._pan_last = None
                        if self._pan_moved < VN.PAN_CLICK_SLOP:
                            self._finish(context)
                            return {"FINISHED"}
                    return {"RUNNING_MODAL"}
                return {"RUNNING_MODAL"}
            if et in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
                f = (VN.ZOOM_STEP if et == "WHEELUPMOUSE"
                     else 1.0 / VN.ZOOM_STEP)
                self._zoom_wheel(rg, event, f)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            if et in {"MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM",
                      "MOUSEZOOM", "MOUSEPAN"}:
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            try:
                self._finish(context)
            except Exception:  # noqa: BLE001
                pass
            return {"FINISHED"}

    def _apply_box(self, context):
        """把拖出来的框（对当前预览图）叠加到裁切上并刷新预览。"""
        props = self._props_obj
        if self._start is None or self._cur is None or props is None:
            return
        u_min, u_max = sorted((self._start[0], self._cur[0]))
        v_min, v_max = sorted((self._start[1], self._cur[1]))
        # 预览图坐标 (u, v 自下而上) → select_ratios 口径 (x 左→右, y 顶→下)
        x0, x1 = u_min, u_max
        y0, y1 = 1.0 - v_max, 1.0 - v_min
        old = _crop_of(props)
        l, r, t, b = AC.select_ratios(old, x0, y0, x1, y1)
        self._start = None
        self._cur = None
        if (abs(l - old[0]) < 1e-9 and abs(r - old[1]) < 1e-9
                and abs(t - old[2]) < 1e-9 and abs(b - old[3]) < 1e-9):
            # 框太小 / 无效框：不改裁切
            return
        props.crop_left, props.crop_right = l, r
        props.crop_top, props.crop_bottom = t, b
        props.clear_matte()      # 裁切变了 → 旧蒙版作废（尺寸/位置不再对应）
        props.clear_outline()    # v1.0.32：旧勾线同样作废（坐标系已变）
        try:
            img = _make_crop_preview(props)
            self._img = img
            sp = self._space()
            if sp is not None:
                sp.image = img
            self._reset_view()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        msg = _crop_msg(props)
        if msg:
            props.status_text = msg
            self._set_status(context,
                             msg + I.t(" ｜ 可继续拖框 · 滚轮缩放 · 右键拖动平移 · 回车返回"))

    def _finish(self, context):
        self._cleanup(context, restore=True)

    def _cleanup(self, context, restore=False):
        try:
            cls = (getattr(bpy.types, "SpaceImageEditor", None)
                   or getattr(bpy.types, "SpaceImage", None))
            if self._draw_handle is not None and cls is not None:
                try:
                    cls.draw_handler_remove(self._draw_handle, "WINDOW")
                except Exception:  # noqa: BLE001
                    pass
        finally:
            self._draw_handle = None
        self._dragging = False
        self._start = None
        self._cur = None
        self._pan_down = False
        self._pan_last = None
        self._pan_moved = 0.0
        try:
            context.workspace.status_text_set(None)
        except Exception:  # noqa: BLE001
            pass
        if restore and self._area is not None:
            try:
                if getattr(self._area, "type", "") != self._orig_type:
                    self._area.type = self._orig_type
            except Exception:  # noqa: BLE001
                pass
        self._area = None

    def cancel(self, context):
        self._cleanup(context, restore=True)


# ---------------------------------------------------------------------------
# 分析配色
# ---------------------------------------------------------------------------
class CSTACK_OT_analyze(Operator):
    bl_idname = "cstack.analyze"
    bl_label = "分析图片配色"
    bl_description = "统计图片的颜色构成，推荐用哪几种颜色参与配色，并显示各色用量占比"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("分析配色"), I.t("请先指定一张图片。"))

        try:
            res = max(C.MIN_RES, min(C.MAX_RES, int(props.resolution)))
            ow, oh = _fit_output_size(props.image, res, _crop_of(props))
            params = props.as_params()
            is_mosaic = (props.mode == "mosaic")
            # 色块板的分析要拿"照片原始色 vs N 色还原色"逐格比（误差分布才是
            # 观感来源），所以走带原始网格的入口；其余模式走 4 元组入口。
            if is_mosaic:
                grid, w, h, qstats, raw = GEN.prepare_grid_raw(
                    props.image, ow, oh, params)
            else:
                grid, w, h, qstats = GEN.prepare_grid(
                    props.image, ow, oh, params)
                raw = None
            keys, prof, info = ((None, None, None) if is_mosaic
                                else GEN.resolve_palette(grid, params))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return _fail(self, I.t("分析配色失败"), "%s" % exc)

        if is_mosaic:
            lines = _mosaic_analysis_lines(props, grid, raw, w, h, qstats)
            props.detail_text = "\n".join(lines)
            props.status_text = I.t("色块分析完成：%d 个色块。") % _mosaic_n(props)
            _popup(I.t("色块与全色域分析"), "\n".join(lines), icon="INFO")
            try:
                props.preview_image = _mosaic_preview_image(grid, w, h, props, prof)
            except Exception:
                pass
            return {"FINISHED"}

        if info.get("group"):
            # 四档混色组（v1.23.0）：色组是硬约束，没有"用量占比 / 色相覆盖"
            # 这类自动选色的指标可讲 —— 直接说清"这组是几卷、哪几卷"。
            g = C.COLOR_GROUPS[info["group"]]
            lines = [I.t("配色分析（%s 等级）") % prof["cn"]]
            lines.append(I.t("混色色组：%s，固定 %d 卷耗材")
                         % (I.t(g["cn"]), len(keys)))
            lines.append(I.t("这 %d 卷：%s")
                         % (len(keys),
                            "、".join(I.t(C.BASE_COLORS[k]["cn"]) for k in keys)))
            lines.append(I.t("色组由你选定：买了几卷什么色，就按那几卷算"))
            lines.append("")
            lines.append(info.get("note", ""))
        else:
            shares = info.get("shares", {})
            lines = [I.t("配色分析（%s 等级）") % prof["cn"]]
            lines.append(I.t("各色用量占比（仅供参考，选色不按用量）："))
            for k in keys:
                cn = I.t(C.BASE_COLORS[k]["cn"])
                lines.append(I.t("   %s：%.1f%%") % (cn, shares.get(k, 0.0) * 100.0))
            lines.append("")
            lines.append(I.t("实际使用：%s（%d 种）")
                         % (" + ".join(I.t(C.BASE_COLORS[k]["cn"]) for k in keys),
                            len(keys)))
            lines.append(I.t("可用色上限：%d 种（三档都是 4 色）") % prof["max_palette"])
            wl = prof.get("weight_levels", 0.0)
            lines.append(I.t("混色档位：%s")
                         % (I.t("连续（最准）") if not wl
                            else I.t("1/%.0f（色相接近就并档，少换色）") % round(1.0 / wl)))
            lines.append(I.t("色相覆盖估算：%.0f%%") % (info.get("coverage") or 0.0))
            lines.append("")
            lines.append(info.get("note", ""))

        props.detail_text = "\n".join(lines)
        props.status_text = I.t("配色分析完成：使用 %s 共 %d 种颜色。") % (
            "、".join(I.t(C.BASE_COLORS[k]["cn"]) for k in keys), len(keys))
        _popup(I.t("配色分析"), "\n".join(lines), icon="INFO")

        # 顺带刷新一张配色预览图（纯附加功能，失败不影响主流程）
        try:
            if props.mode in ("card", "single"):
                props.preview_image = _stack_preview_image(
                    grid, w, h, props, prof, single=(props.mode == "single"))
            else:
                props.preview_image = _relief_preview_image(
                    grid, w, h, props, prof, keys)
        except Exception:
            pass
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 给定模型贴合（v1.2.0）：导入载体模型 / 清除载体
# ---------------------------------------------------------------------------
class CSTACK_OT_host_import(Operator, _ImportHelper):
    bl_idname = "cstack.host_import"
    bl_label = "导入模型"
    bl_description = "导入给定的平面模型（STL / OBJ）作为贴合载体"

    bl_options = {"REGISTER", "UNDO"}
    filename_ext = ".stl"
    filter_glob: bpy.props.StringProperty(
        default="*.stl;*.obj;*.STL;*.OBJ", options={"HIDDEN"})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        props = _props(context)
        path = getattr(self, "filepath", "") or ""
        path = bpy.path.abspath(path) if path else ""
        if not path and props.host_file:
            path = bpy.path.abspath(props.host_file)
        if not path:
            return _fail(self, I.t("导入模型失败"), I.t("请选择模型文件。"))
        try:
            _ob, info = HF.import_host(path)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return _fail(self, I.t("导入模型失败"), "%s" % exc)
        props.host_file = path
        props.host_enabled = True
        props.host_info = HF.summary(info)
        props.status_text = I.t("已导入载体：%s") % props.host_info
        _info(self, props.status_text)
        return {"FINISHED"}


class CSTACK_OT_host_clear(Operator):
    bl_idname = "cstack.host_clear"
    bl_label = "清除模型"
    bl_description = "清除已导入的载体模型与贴合设置"

    def execute(self, context):
        props = _props(context)
        # 只删导入预览的载体：已生成的叠色板还记着它自己的载体对象名，
        # 删了导出就缺载体（由「清除所有生成结果」统一清）。
        HF.remove_previews()
        props.host_file = ""
        props.host_info = ""
        props.host_enabled = False
        props.status_text = I.t("已清除载体模型。")
        _info(self, props.status_text)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 生成模型
# ---------------------------------------------------------------------------
class CSTACK_OT_generate(Operator):
    bl_idname = "cstack.generate"
    bl_label = "生成模型"
    bl_description = "读取图片，分析颜色，按叠色原理生成可打印的 3D 模型"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("生成模型"),
                         I.t("请先指定一张图片（可在上方选择或点“载入图片”）。"))

        params = props.as_params()
        try:
            result = GEN.generate(params)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return _fail(self, I.t("生成失败"), "%s" % exc)

        obj = result["object"]
        _focus_object(obj)

        # v1.31.0：模型已写入顶点色 = 打出来的颜色。把视口切过去，否则用户
        # 看到的还是四卷耗材的本色拼贴（白/青/品红/黄），根本判断不了像不像。
        if result.get("display_faces"):
            try:
                GEN.show_true_colors(context)
            except Exception:  # noqa: BLE001  纯显示，失败不影响结果
                pass

        # v1.25.0：把"这一版打出来要多少料"摆到面板上（确定性口径）。
        # 用户之前要跑到切片器里才发现 200mm/2.4mm 要 10 小时——参数和代价
        # 脱节。这里只在生成后回写，预览/分析不动它（避免显示上一次的数字）。
        try:
            props.last_grams = float(result.get("grams", 0.0))
            props.last_polys = int(result.get("polygons", 0))
            props.last_swaps = int(result.get("swaps", 0))
            props.last_volume_cm3 = float(result.get("volume_mm3", 0.0)) / 1000.0
        except Exception:  # noqa: BLE001  纯展示，失败不影响生成
            pass

        props.status_text = (
            I.t("已生成：%s｜网格 %d×%d｜顶点 %d｜面 %d｜用时 %.2f 秒")
            % (C.ADDON_NAME, result["grid"][0], result["grid"][1],
               result["vertices"], result["polygons"], result["seconds"])
        )
        defects = []
        if result["boundary"]:
            defects.append(I.t("边界边 %d") % result["boundary"])
        if result["nonmanifold"]:
            defects.append(I.t("非流形边 %d") % result["nonmanifold"])
        if result["degenerate"]:
            defects.append(I.t("零面积面 %d") % result["degenerate"])
        if defects:
            props.detail_text = I.t("⚠ 网格存在缺陷：") + "、".join(defects)
            props.detail_text += I.t(
                "\n建议降低采样精度或调整叠色层厚度后重试。")
        else:
            props.detail_text = I.t(
                "✓ 网格检查通过：水密、无边界边、无非流形边、无零面积面。")
        # v1.32.0（R39）：「同材质台阶对角相碰」的棱不计入缺陷（它不产生孔洞，
        # 每色壳仍封闭、边界边 0），但如实报出来 —— 打开"侧面跟着自己的颜色"
        # 后这类棱会变多（同一张图 54 → 171 条），不说明会被当成新毛病。
        if result.get("pinch"):
            props.detail_text += I.t(
                "\n说明：另有 %d 条棱属于「同色台阶斜对角相碰」，不产生孔洞、"
                "每色壳仍封闭，切片不受影响。") % result["pinch"]
        if result.get("lanyard_note"):
            props.detail_text += "\n" + result["lanyard_note"]
        # v1.2.0：贴合给定模型的结果（方式 / 板厚 / 顶面高度 / 警告）
        _host = result.get("host")
        if _host:
            _how = (I.t("嵌入（开槽齐平，槽深 %.2f mm）")
                    % float(_host.get("thickness", 0.0))
                    if _host.get("embed") else I.t("外凸（不开槽）"))
            props.detail_text += "\n" + (
                I.t("已贴合载体：%s｜板厚 %.2f mm｜顶面 Z=%.2f mm")
                % (_how, float(_host.get("thickness", 0.0)),
                   float(_host.get("top_z", 0.0))))
            for _w in (_host.get("warnings") or []):
                props.detail_text += "\n⚠ " + _w
        if result.get("display_faces"):
            props.detail_text += I.t(
                "\n已切到「打出来的颜色」显示：视口里就是成品顶面的颜色"
                "（视图变换 Standard）。要回到按耗材分色的视图，"
                "把 3D 视图右上角的着色方式改回 Material。")
        elif result.get("lanyard"):
            _l = result["lanyard"]
            props.detail_text += (
                "\n" + I.t("挂绳孔") + "：%s（%.1f / %.1f mm）"
                % (I.t("外置挂绳孔") if _l["kind"] == "external"
                   else I.t("内置挂绳孔"),
                   _l["inner_r"], _l["outer_r"]))
        # v1.7.3：量化摘要（做了什么、损失多少），让"颜色量化"这个参数看得见
        _q = result.get("quant_note") or ""
        if _q:
            props.detail_text += "\n" + _q
        if result.get("sampling") == "nearest":
            props.detail_text += "\n" + I.t("采样方式：最近邻（线稿 / 像素画适用）")

        # v1.0.17（用户 2026-11-22）：**生成结果不再输出任何内存提示**。
        # 内存预算是按本机物理内存估的，换台机器结论就变；提示既不可操作，
        # 还会让人误以为自己的机器不行。耗时/内存的代价改由「分辨率」的
        # 悬停文字统一说清。res["mem"] 里的估算值仍保留（调试用），不展示。

        _info(self, props.status_text)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------
class CSTACK_OT_export(Operator):
    bl_idname = "cstack.export"
    bl_label = "导出可打印文件"
    bl_description = "把生成的模型导出为 3MF / OBJ"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = _props(context)

        obj = None
        for o in context.selected_objects:
            if "cstack_meta" in o.keys():
                obj = o
                break
        if obj is None:
            for o in bpy.data.objects:
                if "cstack_meta" in o.keys():
                    obj = o
                    break
        if obj is None:
            return _fail(self, I.t("导出失败"),
                         I.t("还没有生成模型，请先点击“生成模型”。"))

        # v1.16.2：导出目录不再预填默认路径（面板默认留空）。为空时落到桌面
        # 「叠色浮雕工坊文件夹」兜底，但不写回面板 —— 保持用户看到的空白状态。
        out_dir = props.export_dir or _default_export_dir()
        out_dir = bpy.path.abspath(out_dir)
        # v1.7.5：目录缺失时自动创建（默认目录就是桌面「叠色浮雕工坊文件夹」，
        # 首次导出即建好，用户不必手动建目录）
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as exc:  # noqa: BLE001
            return _fail(self, I.t("导出失败"),
                         I.t("无法创建导出目录：\n%s\n%s") % (out_dir, exc))

        formats = []
        if props.export_3mf:
            formats.append("3mf")
        if props.export_obj:
            formats.append("obj")
        if not formats:
            return _fail(self, I.t("导出失败"),
                         I.t("请至少勾选一种导出格式（3MF 或 OBJ）。"))

        try:
            res = GEN.export_all({
                "object": obj,
                "output_dir": out_dir,
                "file_stem": props.file_stem or "叠色浮雕",
                "formats": formats,
                "mode": props.mode,
                # v1.38.0 拓竹模式：关掉时**不传**任何覆盖层，导出器连
                # model_settings / project_settings 都不会写。
                "bambu_mode": bool(props.bambu_mode),
                "bambu_settings": (props.bambu_process_overrides()
                                   if props.bambu_mode else None),
            })
        except MemoryError:
            # v1.0.18：内存不足单独说清 —— 这是导出最常见的失败原因，而
            # MemoryError 的 str() 是空的，不特判就只剩一个没有正文的弹窗。
            # 导出已改成先写 .part 再改名，这里失败不会留下残缺 3MF。
            traceback.print_exc()
            return _fail(self, I.t("导出失败"),
                         I.t("内存不足，导出已中止（不会留下残缺文件）。\n"
                             "请把「分辨率」调低 1~2 档后再试；模型不用重新生成，"
                             "直接再点一次导出即可。"))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            detail = ("%s" % exc).strip() or type(exc).__name__
            return _fail(self, I.t("导出失败"), detail)

        outs = res.get("outputs", {})
        lines = []
        for key, info in outs.items():
            lines.append("%s → %s" % (key.upper(), info.get("path", "")))
            lines.append(I.t("   顶点 %d / 三角面 %d")
                         % (info.get("vertices", 0), info.get("triangles", 0)))
        warnings = []

        # v1.38.0：把"拓竹模式到底做了什么"写清楚 —— 用户要能一眼看出
        # 这次导出带没带耗材分配与切片参数。
        _b3 = outs.get("3mf")
        if _b3 is not None:
            if _b3.get("bambu_mode"):
                # v1.0.15：墙层数旋钮已按用户要求删除（外框层数接管了"墙"的
                # 职责），覆盖层不再写 wall_loops —— 报告也就不能再声称"墙 N 圈
                # 已写入"，否则是假话。现在只说固定项。
                lines.append(
                    I.t("拓竹模式：开 — %d 个颜色部件，每个绑一个耗材槽；"
                        "层高 %s mm 等固定参数已写入；墙圈数用切片器预设")
                    % (int(_b3.get("objects", 0)),
                       C.BAMBU_FIXED["layer_height"]))
            else:
                lines.append(I.t("拓竹模式：关 — 只输出几何与颜色，"
                                 "不写耗材分配、不写切片参数"))
                warnings.append(I.t("⚠ 拓竹模式已关闭：3MF 里没有耗材槽分配，"
                                    "切片器会按单色处理，多色需要你自己配。"))

        for key, info in outs.items():
            if info.get("bytes", 0) <= 0:
                warnings.append(I.t("⚠ %s 文件大小为 0，请检查。") % key.upper())

        # v1.39.0：OBJ 材质不再是可关的开关 —— 颜色只能存在同名 .mtl 里。
        # 中文目录 + 材质行会踩拓竹 OBJ 导入器的递归崩溃，所以这里必须提示。
        _bo = outs.get("obj")
        if _bo is not None and _bo.get("bambu_risk"):
            warnings.append(I.t("⚠ 导出目录含中文：拓竹导入这个 OBJ 可能闪退。"
                                "OBJ 的颜色存在同名 .mtl 里，要带颜色就换成英文"
                                "目录；或者直接用 3MF（不受影响）。"))

        props.status_text = I.t("导出完成：%d 个文件 → %s") % (len(outs), out_dir)
        props.risk_text = "\n".join(warnings)
        props.detail_text = "\n".join(lines)

        msg = props.status_text
        if warnings:
            msg += "\n\n" + "\n\n".join(warnings)
        # 注意：Blender 5.1 的图标枚举里没有 "WARNING"，带警告时用 "ERROR" 吸引注意
        _popup(I.t("导出完成"), msg, icon="ERROR" if warnings else "INFO")
        _info(self, props.status_text)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 一键生成并导出
# ---------------------------------------------------------------------------
class CSTACK_OT_generate_and_export(Operator):
    bl_idname = "cstack.generate_and_export"
    bl_label = "一键生成并导出"
    bl_description = "分析图片 → 建模 → 直接导出为可打印文件"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        r1 = bpy.ops.cstack.generate()
        if "FINISHED" not in r1:
            return {"CANCELLED"}
        r2 = bpy.ops.cstack.export()
        if "FINISHED" not in r2:
            return {"CANCELLED"}
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 预览
# ---------------------------------------------------------------------------
class CSTACK_OT_preview(Operator):
    bl_idname = "cstack.preview"
    bl_label = "生成配色预览图"
    bl_description = "按当前配色估算打印后的呈现色，生成一张对照预览图"
    bl_options = {"REGISTER"}

    def execute(self, context):
        props = _props(context)
        if props.image is None:
            return _fail(self, I.t("预览失败"), I.t("请先指定一张图片。"))
        try:
            res = max(C.MIN_RES, min(C.MAX_RES, int(props.resolution)))
            ow, oh = _fit_output_size(props.image, res, _crop_of(props))
            grid, w, h, _qstats = GEN.prepare_grid(props.image, ow, oh,
                                                   props.as_params())
            if props.mode == "mosaic":
                # 色块板的预览不需要任何呈色模型（=分区网格本身），
                # 所以解析四色板这一步对它也没意义。
                img = _mosaic_preview_image(grid, w, h, props, None)
            else:
                keys, prof, _ = GEN.resolve_palette(grid, props.as_params())
                if props.mode in ("card", "single"):
                    img = _stack_preview_image(
                        grid, w, h, props, prof,
                        single=(props.mode == "single"))
                else:
                    img = _relief_preview_image(grid, w, h, props, prof, keys)
            props.preview_image = img
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return _fail(self, I.t("预览失败"), "%s" % exc)

        props.status_text = I.t("已生成预览图：%s（可在图像编辑器里查看）") % img.name
        try:
            if bpy.context.screen is not None:
                for area in bpy.context.screen.areas:
                    if area.type == "IMAGE_EDITOR":
                        area.spaces.active.image = img
                        break
        except Exception:
            pass
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 质量报告
# ---------------------------------------------------------------------------
class CSTACK_OT_report(Operator):
    bl_idname = "cstack.report"
    bl_label = "查看模型质量报告"
    bl_description = "查看当前生成模型的水密性、非流形与零面积面检查结果"
    bl_options = {"REGISTER"}

    def execute(self, context):
        obj = None
        for o in bpy.data.objects:
            if "cstack_meta" in o.keys():
                obj = o
                break
        if obj is None:
            return _fail(self, I.t("质量报告"), I.t("还没有生成模型。"))

        import json
        meta = {}
        try:
            meta = json.loads(obj.get("cstack_meta", "{}"))
        except Exception:
            pass
        stats = meta.get("stats", {})
        grid = meta.get("grid", [0, 0])
        size = meta.get("size_mm", [0, 0])
        swaps = meta.get("swap_heights", [])
        palette = meta.get("palette", [])
        qcn = meta.get("quality_cn", "?")
        band = meta.get("band_mm", 0.0)
        swapstat = meta.get("swaps", {})
        mo = meta.get("mosaic") or {}
        is_mosaic = (meta.get("mode") == "mosaic")

        lines = [
            I.t("模型：%s") % obj.name,
            I.t("生成模式：%s") % I.t_desc(
                C.MODE_CN.get(meta.get("mode", ""), meta.get("mode", "?")),
                C.MODE_EN.get(meta.get("mode", ""), meta.get("mode", "?"))),
        ]
        if is_mosaic:
            # 色块板没有"质量等级/共用底带"这些叠色概念 —— 照抄会误导。
            # 换成它真正要讲的三件事：几个色块、每块多大、还原到什么程度。
            cols = list(mo.get("colors") or [])
            sh = mo.get("shares") or {}
            lines.append(I.t("色块数：%d 个") % len(cols))
            lines.append(I.t("底板色：%s")
                         % I.t(C.BASE_COLORS.get(meta.get("base_key", "W"), {})
                               .get("cn", "?")))
            lines.append(I.t("色号清单（按用量）："))
            for i, k in enumerate(cols):
                lines.append("   %2d. #%s   %5.1f%%"
                             % (i + 1, k, float(sh.get(k, 0.0)) * 100.0))
            lines.append(I.t("最小色块：%.1f mm ｜ 已合并 %d 格")
                         % (float(mo.get("min_mm") or 0.0),
                            int(mo.get("merged_px") or 0)))
            g = mo.get("gamut") or {}
            if g:
                lines.append(I.t("全色域分析：ΔE 中位 %.2f / p90 %.2f / 最大 %.2f；"
                                 "覆盖 ΔE≤3 达 %.0f%%")
                             % (g.get("dE_med", 0.0), g.get("dE_p90", 0.0),
                                g.get("dE_max", 0.0),
                                g.get("cover_3", 0.0) * 100.0))
        else:
            lines.append(I.t("质量等级：%s") % I.t(qcn))
            lines.append(I.t("参与配色：%s")
                         % ("、".join(I.t(C.BASE_COLORS.get(k, {}).get("cn", k))
                                      for k in palette) or "?"))
            lines.append(I.t("底色：%s")
                         % I.t(C.BASE_COLORS.get(meta.get("base_key", "W"), {})
                               .get("cn", "?")))
            lines.append(I.t("共用底带：%.2f mm") % float(band or 0.0))
        lines += [
            I.t("采样网格：%d × %d") % (grid[0], grid[1]),
            I.t("外形尺寸：%.2f × %.2f mm") % (size[0], size[1]),
            I.t("当前网格：顶点 %d / 面 %d")
            % (len(obj.data.vertices), len(obj.data.polygons)),
            "",
            I.t("换色代价："),
            I.t("   预计换色次数：%s 次") % swapstat.get("estimate", "?"),
            I.t("   单层最多用色：%s 种") % swapstat.get("max_per_layer", "?"),
        ]
        if is_mosaic:
            # 色块板整件只有一个色层，"色带切换高度"不存在；换色发生在 XY 平面。
            lines.append(I.t("   （色块板的换色发生在同一层内，不按 Z 高度换料）"))
        # v1.25.0：颜色还原度 —— 用户问"像不像"时唯一的量化答案。
        # 必须翻成人话：用户明确说过不懂色彩术语，不能直接抛 ΔE。
        # v1.26.0：改成「远看」口径（3×3 格平均）—— 逐像素会把抖动档判得比
        # 像素档更差，方向是反的（详见 GEN.estimate_color_fidelity 的说明）。
        fid = meta.get("fidelity")
        if fid:
            lines.append("")
            lines.append(I.t("颜色还原度（远看，按 3×3 格取平均）："))
            lines.append(I.t("   整体：%s（ΔE 中位 %.1f）")
                         % (I.t(GEN.fidelity_word(fid.get("dE_med", 0.0))),
                            float(fid.get("dE_med", 0.0))))
            if float(fid.get("dE_pix_med", 0.0)) > float(fid.get("dE_med", 0.0)) + 1.0:
                lines.append(I.t("   近看每颗色点都有偏差，一臂距离看才是上面的效果"))
            if float(fid.get("dark_share", 0.0)) >= 0.02:
                lines.append(I.t("   暗部（占画面 %.0f%%）：%s（ΔE 中位 %.1f）")
                             % (float(fid.get("dark_share", 0.0)) * 100.0,
                                I.t(GEN.fidelity_word(
                                    fid.get("dE_dark_med", 0.0))),
                                float(fid.get("dE_dark_med", 0.0))))
                lines.append(I.t("   暗部偏色是四色叠色的物理上限：四卷料叠到底也"
                                 "到不了纯黑，深色会偏紫。"))
                lines.append(I.t("   要更深的黑得加黑色耗材（8色MAX 组），"
                                 "但那一组还没有实拍标定数据。"))
        lines += [
            "",
            I.t("几何检查："),
            I.t("   边界边（应为 0）：%s") % stats.get("boundary", "?"),
            I.t("   非流形边（应为 0）：%s") % stats.get("nonmanifold", "?"),
            I.t("   零面积面（应为 0）：%s") % stats.get("degenerate", "?"),
        ]
        if not is_mosaic:
            lines.append("")
            lines.append(I.t("色带切换高度（色带叠色模式在切片软件里按这些 Z 值换料）：")
                         )
            for i, z in enumerate(swaps):
                lines.append(I.t("   第 %d 次换色：%.2f mm") % (i + 1, z))
            if not swaps:
                lines.append(I.t("   （无）"))

        text = "\n".join(lines)
        props = _props(context)
        props.detail_text = text
        _popup(I.t("模型质量报告"), text, icon="INFO")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 清空历史生成物
# ---------------------------------------------------------------------------
class CSTACK_OT_clear(Operator):
    bl_idname = "cstack.clear"
    bl_label = "清除所有生成结果"
    bl_description = "删除插件此前生成的所有模型对象（图片与材质保留）"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        removed = 0
        # v1.0.15：**先存名字、再按名字重取**。底板是子对象，删父对象时 Blender
        # 会连带把它删掉；若直接遍历 `list(bpy.data.objects)` 的快照，快照里那些
        # 已被连带删除的对象再取 `.keys()` 会抛
        # `ReferenceError: StructRNA of type Object has been removed`
        # （实测 t_install 在「清空后重新生成」这一步整脚本中断）。
        names = [o.name for o in bpy.data.objects
                 if "cstack_meta" in o.keys() or o.get("cstack_host")]
        for nm in names:
            o = bpy.data.objects.get(nm)
            if o is None:
                continue
            # 底板/色膜拆成父子两层，底板没有 meta —— 跟着父对象删。
            for ch in list(o.children_recursive):
                if ch.name in bpy.data.objects:
                    bpy.data.objects.remove(ch, do_unlink=True)
                    removed += 1
            bpy.data.objects.remove(o, do_unlink=True)
            removed += 1
        props = _props(context)
        props.status_text = I.t("已清除 %d 个生成对象。") % removed
        props.detail_text = ""
        props.risk_text = ""
        _info(self, props.status_text)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 挂绳孔生成（v1.16.0）：在已生成的模型上直接加孔，不重新生成
# ---------------------------------------------------------------------------
class CSTACK_OT_lanyard(Operator):
    bl_idname = "cstack.lanyard"
    bl_label = "生成挂绳孔"
    bl_description = ("在已生成的模型上直接添加挂绳孔（使用下方设置的半径与厚度）")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        props = _props(context)
        if props.lanyard == "none":
            return _fail(self, I.t("生成挂绳孔"),
                        I.t("请先在「后处理」选择挂绳孔类型（外置 / 内置）"))

        # 找已生成的模型（优先选中对象）
        obj = None
        for o in context.selected_objects:
            if "cstack_meta" in o.keys():
                obj = o
                break
        if obj is None:
            for o in bpy.data.objects:
                if "cstack_meta" in o.keys():
                    obj = o
                    break
        if obj is None:
            return _fail(self, I.t("生成挂绳孔"),
                        I.t("还没有生成模型，请先点击“生成模型”。"))

        # 解析已有 meta（用于回写；v1.16.3 起三种模式都支持挂绳孔）
        meta = {}
        try:
            meta = json.loads(obj.get("cstack_meta", "{}"))
        except Exception:  # noqa: BLE001
            pass

        import bmesh
        try:
            info = LAN.apply_lanyard(obj, props.lanyard,
                                    props.lanyard_inner_r_mm,
                                    props.lanyard_outer_r_mm,
                                    props.lanyard_thickness_mm)
            _focus_object(obj)
            bm2 = bmesh.new()
            bm2.from_mesh(obj.data)
            boundary, nonmanifold, pinch = MB.count_bad_edges(bm2, split=True)
            degenerate = MB.count_degenerate_faces(bm2, C.EPS_AREA2)
            bm2.free()
        except Exception as exc:  # noqa: BLE001 —— 后处理失败不阻塞
            traceback.print_exc()
            return _fail(self, I.t("生成挂绳孔"), "%s" % exc)

        # 回写 meta（lanyard 信息 + 最终水密三项）
        meta["lanyard"] = info
        meta["stats"] = {"boundary": boundary, "nonmanifold": nonmanifold,
                         "degenerate": degenerate, "pinch": pinch}
        obj["cstack_meta"] = json.dumps(meta, ensure_ascii=False)

        props.status_text = I.t("挂绳孔添加成功（内孔 %.1fmm ／ 外环 %.1fmm）") % (
            info["inner_r"], info["outer_r"])
        _hole_ok = bool(info.get("open", True))
        props.detail_text = (
            I.t("✓ 网格检查通过：水密、无边界边、无非流形边、无零面积面。")
            if not (boundary or nonmanifold or degenerate) else
            I.t("⚠ 网格存在缺陷：") + " " + I.t("边界边 %d / 非流形边 %d / 零面积面 %d")
            % (boundary, nonmanifold, degenerate))
        # v1.32.0（R39）：把「孔是不是真的通了」直接报出来 —— 用户报过
        # "切片后孔还是堵的"，那时只能靠肉眼在切片软件里找。现在生成时就用
        # 射线穿过孔心自检；不通会明确提示。
        props.detail_text += (
            "\n" + I.t("✓ 挂绳孔已贯通（射线穿过孔心无阻挡）") if _hole_ok
            else "\n" + I.t("⚠ 挂绳孔可能被堵：射线穿过孔心时打到了实体"))
        _info(self, props.status_text)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 形状切割（v1.2.1）：后处理按矩形 / 圆形 / 心形裁出外形
# ---------------------------------------------------------------------------
_SHAPE_CN = {"rect": "矩形", "circle": "圆形", "heart": "心形"}


def _shape_cut_find_obj(context):
    """找已生成的模型（优先选中对象，其次场景中第一个带 cstack_meta 的）。"""
    for o in context.selected_objects:
        if "cstack_meta" in o.keys():
            return o
    for o in bpy.data.objects:
        if "cstack_meta" in o.keys():
            return o
    return None


def _shape_outline_create(poly, z):
    """在 3D 视口里建一条橙色轮廓曲线（模型上方、置前显示）。"""
    cu = bpy.data.curves.new("CSTACK_SHAPECUT_OUTLINE", 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = float(SC.OUTLINE_BEVEL_MM)
    cu.bevel_resolution = 1
    cu.use_fill_caps = True
    sp = cu.splines.new('POLY')
    sp.points.add(len(poly) - 1)
    for i, (x, y) in enumerate(poly):
        sp.points[i].co = (float(x), float(y), float(z), 1.0)
    sp.use_cyclic_u = True
    mat = bpy.data.materials.get("CSTACK_SHAPECUT_VIEW")
    if mat is None:
        mat = bpy.data.materials.new("CSTACK_SHAPECUT_VIEW")
        mat.diffuse_color = (1.0, 0.42, 0.05, 1.0)
    try:
        cu.materials.append(mat)
    except Exception:  # noqa: BLE001
        pass
    ob = bpy.data.objects.new("CSTACK_SHAPECUT_OUTLINE", cu)
    try:
        bpy.context.scene.collection.objects.link(ob)
    except Exception:  # noqa: BLE001
        pass
    ob.show_in_front = True
    ob.hide_select = True
    ob.hide_render = True
    return ob


def _shape_outline_update(ob, poly, z):
    if ob is None or ob.data is None:
        return
    cu = ob.data
    sp = cu.splines[0] if cu.splines else None
    if sp is None or len(sp.points) != len(poly):
        try:
            cu.splines.clear()
        except Exception:  # noqa: BLE001
            pass
        sp = cu.splines.new('POLY')
        sp.points.add(len(poly) - 1)
        sp.use_cyclic_u = True
    for i, (x, y) in enumerate(poly):
        sp.points[i].co = (float(x), float(y), float(z), 1.0)
    cu.update_tag()


def _shape_outline_remove(ob):
    if ob is None:
        return
    cu = ob.data
    try:
        bpy.data.objects.remove(ob, do_unlink=True)
    except Exception:  # noqa: BLE001
        pass
    if cu is not None and cu.users == 0:
        try:
            bpy.data.curves.remove(cu)
        except Exception:  # noqa: BLE001
            pass


class CSTACK_OT_shape_cut(Operator):
    """形状切割：在已生成的模型上拖拽调整矩形 / 圆形 / 心形大小并切割。

    * 左键按住拖动 = 调整大小（矩形分别跟 x/y，圆 = 半径，心形 = 包围方框）；
    * Shift + 左键拖动 = 平移形状中心（尺寸不变）；
    * 右键 / 回车 = 应用切割（布尔求交 + 水密性 / 边框校验，失败自动回滚）；
    * Esc = 取消，不改模型也不改原有形状参数。
    所有形状被钳制在模型包围盒内（只能在模型范围内拖拽）。
    """

    bl_idname = "cstack.shape_cut"
    bl_label = "形状切割"
    bl_description = ("在已生成模型上拖拽调整矩形 / 圆形 / 心形大小并切割；"
                      "切割后自动校验水密性与边框")
    bl_options = {"REGISTER", "UNDO"}

    # ---- 公共：找模型 / 写回状态 ----
    def execute(self, context):
        """无界面调用（后台/脚本）或从非 3D 视口触发：用已存形状参数直接切。"""
        props = _props(context)
        obj = _shape_cut_find_obj(context)
        if obj is None:
            props.status_text = I.t("还没有生成模型，请先点击“生成模型”。")
            return _fail(self, I.t("形状切割"), props.status_text)
        if obj.get("cstack_host_obj"):
            props.status_text = I.t(
                "当前模型已贴合给定载体：形状切割会与载体开槽形状不一致。"
                "请先清除载体，或关闭贴合后重新生成再切割")
            return _fail(self, I.t("形状切割"), props.status_text)
        kind = str(props.shape_cut_kind)
        try:
            info = SC.apply_shape_cut(
                obj, kind,
                float(props.shape_cut_x), float(props.shape_cut_y),
                float(props.shape_cut_w), float(props.shape_cut_h))
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            props.status_text = I.t("形状切割失败：%s") % ("%s" % exc)
            return _fail(self, I.t("形状切割失败"), "%s" % exc)
        self._report(props, info)
        _focus_object(obj)
        return {"FINISHED"}

    def _store_shape_props(self):
        props = getattr(self, "_props", None)
        if props is None:
            return
        try:
            props.shape_cut_kind = self._kind
            props.shape_cut_x = float(self._cx)
            props.shape_cut_y = float(self._cy)
            props.shape_cut_w = float(self._w)
            props.shape_cut_h = float(self._h)
        except Exception:  # noqa: BLE001
            pass

    def _report(self, props, info):
        try:
            props.shape_cut_x = float(info["center"][0])
            props.shape_cut_y = float(info["center"][1])
            props.shape_cut_w = float(info["size"][0])
            props.shape_cut_h = float(info["size"][1])
            props.shape_cut_kind = str(info["kind"])
        except Exception:  # noqa: BLE001
            pass
        label = I.t(_SHAPE_CN.get(info["kind"], info["kind"]))
        props.status_text = I.t("形状切割完成（%s %.1f × %.1f mm）") % (
            label, float(info["size"][0]), float(info["size"][1]))
        props.detail_text = I.t(
            "✓ 网格检查通过：水密、无边界边、无非流形边、无零面积面。")
        if info.get("border_ok"):
            props.detail_text += "\n" + I.t(
                "✓ 边框校验通过：切割轮廓闭合、侧壁整圈完整、厚度未变（%.2f mm）"
            ) % float(info.get("thickness", 0.0))
        st = info.get("stats") or {}
        if st.get("pinch"):
            props.detail_text += I.t(
                "\n说明：另有 %d 条棱属于「同色台阶斜对角相碰」，不产生孔洞、"
                "每色壳仍封闭，切片不受影响。") % int(st["pinch"])
        if info.get("unresolved_faces"):
            props.detail_text += "\n⚠ " + I.t(
                "有 %d 个刀口面未能回填颜色，请检查模型") % int(
                    info["unresolved_faces"])
        props.detail_text += "\n" + I.t(
            "切割后外形：%.1f × %.1f mm｜中心 (%.1f, %.1f)") % (
            float(info["size"][0]), float(info["size"][1]),
            float(info["center"][0]), float(info["center"][1]))

    # ---- 3D 视口交互 ----
    def invoke(self, context, event):
        props = _props(context)
        obj = _shape_cut_find_obj(context)
        if obj is None:
            props.status_text = I.t("还没有生成模型，请先点击“生成模型”。")
            return _fail(self, I.t("形状切割"), props.status_text)
        area = getattr(context, "area", None)
        if (bpy.app.background or area is None
                or getattr(area, "type", "") != "VIEW_3D"):
            return self.execute(context)
        try:
            if obj.get("cstack_host_obj"):
                raise ValueError(
                    "当前模型已贴合给定载体：形状切割会与载体开槽形状不一致。"
                    "请先清除载体，或关闭贴合后重新生成再切割")
            bnd = SC.plate_bounds(obj)
            bounds = (bnd[0], bnd[1], bnd[2], bnd[3])
            kind = str(props.shape_cut_kind)
            cx, cy, w, h = SC.initial_shape(
                kind, props.shape_cut_x, props.shape_cut_y,
                props.shape_cut_w, props.shape_cut_h, bounds)
            self._props = props
            self._obj = obj
            self._area = area
            self._kind = kind
            self._bounds = bounds
            self._cx, self._cy, self._w, self._h = cx, cy, w, h
            self._orig = (kind, float(props.shape_cut_x),
                          float(props.shape_cut_y),
                          float(props.shape_cut_w),
                          float(props.shape_cut_h))
            self._z_plane = float(bnd[5]) + 0.30
            self._drag = None
            self._overlay = None
            self._store_shape_props()
            self._refresh_overlay()
            context.window_manager.modal_handler_add(self)
            self._set_bar(context)
            area.tag_redraw()
            return {"RUNNING_MODAL"}
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._cleanup(context, restore=True)
            return _fail(self, I.t("形状切割"), "%s" % exc)

    def _refresh_overlay(self):
        poly = SC.shape_polygon(self._kind, self._cx, self._cy,
                                self._w, self._h)
        if getattr(self, "_overlay", None) is None:
            self._overlay = _shape_outline_create(poly, self._z_plane)
        else:
            _shape_outline_update(self._overlay, poly, self._z_plane)

    def _set_bar(self, context):
        try:
            msg = I.t(
                "形状切割（%s %.1f × %.1f mm）：左键拖动调整大小 · "
                "Shift+左键拖动移动 · 右键/回车应用 · Esc 取消") % (
                I.t(_SHAPE_CN.get(self._kind, self._kind)),
                self._w, self._h)
            context.workspace.status_text_set(msg)
        except Exception:  # noqa: BLE001
            pass

    def _cleanup(self, context, restore=False):
        try:
            _shape_outline_remove(getattr(self, "_overlay", None))
        except Exception:  # noqa: BLE001
            pass
        self._overlay = None
        props = getattr(self, "_props", None)
        if restore and props is not None and hasattr(self, "_orig"):
            try:
                kind, x, y, w, h = self._orig
                props.shape_cut_kind = kind
                props.shape_cut_x = x
                props.shape_cut_y = y
                props.shape_cut_w = w
                props.shape_cut_h = h
            except Exception:  # noqa: BLE001
                pass
        try:
            context.workspace.status_text_set(None)
        except Exception:  # noqa: BLE001
            pass

    def _pointer_xy(self, context, event):
        """鼠标 → 模型顶面上方 z_plane 平面上的 (x, y)。"""
        area = getattr(self, "_area", None)
        if area is None:
            return None
        region = None
        for rg in area.regions:
            if rg.type == "WINDOW":
                region = rg
                break
        if region is None:
            return None
        rv3d = None
        try:
            for sp in area.spaces:
                if sp.type == "VIEW_3D" and getattr(sp, "region_3d", None):
                    rv3d = sp.region_3d
                    break
        except Exception:  # noqa: BLE001
            rv3d = None
        if rv3d is None:
            return None
        try:
            from bpy_extras import view3d_utils
            mx = float(event.mouse_region_x)
            my = float(event.mouse_region_y)
            origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
            vec = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my))
        except Exception:  # noqa: BLE001
            return None
        if abs(float(vec.z)) < 1e-6:
            return None
        t = (float(self._z_plane) - float(origin.z)) / float(vec.z)
        if t <= 0.0:
            return None
        p = origin + vec * t
        return (float(p.x), float(p.y))

    def _apply_drag(self, xy):
        drag = getattr(self, "_drag", None)
        if drag is None or xy is None:
            return
        mode, start = drag
        if mode == "move":
            sx, sy, scx, scy, sw, sh = start
            cx = scx + (xy[0] - sx)
            cy = scy + (xy[1] - sy)
            cx, cy, w, h = SC.clamp_shape(self._kind, cx, cy, sw, sh,
                                          self._bounds)
        else:
            cx, cy, w, h = SC.shape_from_pointer(
                self._kind, self._cx, self._cy, xy[0], xy[1], self._bounds)
        self._cx, self._cy, self._w, self._h = cx, cy, w, h
        self._store_shape_props()
        self._refresh_overlay()

    def _confirm(self, context):
        props = self._props
        try:
            info = SC.apply_shape_cut(
                self._obj, self._kind, self._cx, self._cy, self._w, self._h)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            try:
                props.status_text = I.t("形状切割失败：%s") % ("%s" % exc)
            except Exception:  # noqa: BLE001
                pass
            self._cleanup(context, restore=False)
            _fail(self, I.t("形状切割失败"), "%s" % exc)
            return False
        self._report(props, info)
        self._cleanup(context, restore=False)
        return True

    def modal(self, context, event):
        try:
            area = getattr(self, "_area", None)
            if area is None or getattr(area, "type", "") != "VIEW_3D":
                self._cleanup(context, restore=True)
                return {"FINISHED"}
            et = event.type
            if et == "MOUSEMOVE":
                if getattr(self, "_drag", None) is not None:
                    self._apply_drag(self._pointer_xy(context, event))
                    self._set_bar(context)
                    _shape_cut_redraw(area)
                return {"RUNNING_MODAL"}
            if et == "LEFTMOUSE" and event.value == "PRESS":
                xy = self._pointer_xy(context, event)
                if xy is not None:
                    if getattr(event, "shift", False):
                        self._drag = ("move", (xy[0], xy[1],
                                               self._cx, self._cy,
                                               self._w, self._h))
                    else:
                        self._drag = ("resize", (xy[0], xy[1],
                                                 self._cx, self._cy,
                                                 self._w, self._h))
                return {"RUNNING_MODAL"}
            if et == "LEFTMOUSE" and event.value == "RELEASE":
                self._drag = None
                return {"RUNNING_MODAL"}
            if et == "RIGHTMOUSE" and event.value == "PRESS":
                return ({"FINISHED"} if self._confirm(context)
                        else {"CANCELLED"})
            if et in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
                return ({"FINISHED"} if self._confirm(context)
                        else {"CANCELLED"})
            if et == "ESC" and event.value == "PRESS":
                props = getattr(self, "_props", None)
                self._cleanup(context, restore=True)
                if props is not None:
                    try:
                        props.status_text = I.t("已取消形状切割（未改动模型）")
                    except Exception:  # noqa: BLE001
                        pass
                return {"FINISHED"}
            if et in {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE",
                      "TRACKPADPAN", "TRACKPADZOOM"}:
                return {"RUNNING_MODAL"}
            return {"PASS_THROUGH"}
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            try:
                self._cleanup(context, restore=True)
            except Exception:  # noqa: BLE001
                pass
            return {"FINISHED"}


def _shape_cut_redraw(area):
    try:
        area.tag_redraw()
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# 对齐喷嘴（v1.7.4：拆成 0.2 / 0.4 两档）
# ---------------------------------------------------------------------------
class _AlignNozzleBase(Operator):
    """把采样精度设成「一根柱子 ≈ 一条挤出线宽」，让每个色点都打得出来。

    ⚠ 这是**共用实现**，不是可注册算子（故意不写 bl_idname）—— classes 元组
    里只登记下面两个具体算子。以后加档位只需再继承一个、改一行 nozzle。
    """

    bl_options = {"REGISTER", "UNDO"}
    nozzle = C.DEFAULT_NOZZLE        # 子类覆盖

    def execute(self, context):
        props = _props(context)
        nozzle = str(self.nozzle)

        # 柱宽 = 最长边 ÷ 采样精度（长边方向采样 resolution 个像素）。
        # 目标：柱宽 ≈ 喷嘴挤出的线宽 —— 再细切片器也走不出来，只会把相邻
        # 柱子糊成一片，色点没打出来却白白多出几十万面网格。
        width = C.nozzle_width(nozzle)
        size = max(1e-6, float(props.size_mm))
        target = int(round(size / width))
        target = max(C.MIN_RES, min(C.MAX_RES, target))
        old = max(1, int(props.resolution))
        props.resolution = target
        # 记住这次点的是哪一档 → 面板的柱宽读数与提醒都跟着它走
        try:
            props.nozzle_mm = nozzle
        except Exception:      # 属性缺失（旧场景）也不该影响对齐本身
            pass
        new_mm = size / float(target)

        if target == old:
            msg = I.t("采样精度已是 %d，柱宽 %.2f mm —— 已按 %s 喷嘴对齐。") % (
                target, new_mm, nozzle)
        else:
            msg = I.t("采样精度 %d → %d：柱宽 %.3f → %.2f mm"
                      "（%s 喷嘴挤出线宽按 %.2f mm 计）。"
                      "现在每个色点都是一条走得出的挤出线。") % (
                old, target, size / float(old), new_mm, nozzle, width)
        _popup(I.t("%s 喷嘴对齐") % nozzle, msg, icon="INFO")
        return {"FINISHED"}


class CSTACK_OT_align_nozzle(_AlignNozzleBase):
    """0.4 喷嘴。**沿用原 idname**，旧脚本/旧探针调用它仍按 0.4 档工作。"""

    bl_idname = "cstack.align_nozzle"
    bl_label = "0.4 喷嘴"
    bl_description = ("采样精度对齐到 0.4 喷嘴的挤出线宽（%.2f mm），"
                      "让每根柱子都是一条走得出的挤出线"
                      % C.nozzle_width("0.4"))
    nozzle = "0.4"


class CSTACK_OT_align_nozzle_n02(_AlignNozzleBase):
    """0.2 喷嘴（v1.7.4 新增）。线宽更细 → 同样尺寸下采样精度翻倍。"""

    bl_idname = "cstack.align_nozzle_n02"
    bl_label = "0.2 喷嘴"
    bl_description = ("采样精度对齐到 0.2 喷嘴的挤出线宽（%.2f mm）。"
                      "0.2 喷嘴线宽只有 0.4 的一半，同样尺寸下能打到约两倍的"
                      "采样精度，代价是打印时间大幅上升"
                      % C.nozzle_width("0.2"))
    nozzle = "0.2"


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
classes = (
    CSTACK_OT_load_image,
    CSTACK_OT_load_back_image,
    CSTACK_OT_crop_preview,
    CSTACK_OT_outline_draw,
    CSTACK_OT_outline_clear,
    CSTACK_OT_auto_matte,
    CSTACK_OT_matte_clear,
    CSTACK_OT_matte_brush,
    CSTACK_OT_analyze,
    CSTACK_OT_host_import,
    CSTACK_OT_host_clear,
    CSTACK_OT_generate,
    CSTACK_OT_export,
    CSTACK_OT_generate_and_export,
    CSTACK_OT_preview,
    CSTACK_OT_report,
    CSTACK_OT_clear,
    CSTACK_OT_lanyard,
    CSTACK_OT_shape_cut,
    CSTACK_OT_align_nozzle,
    CSTACK_OT_align_nozzle_n02,
)

# 注册期文案的翻译键：bl_idname → (label 原文, description 原文)
_OP_L10N = {
    "cstack.load_image": ("载入图片", "从磁盘读取图片作为叠色建模的输入"),
    "cstack.load_back_image": ("载入反面图片",
                               "从磁盘读取明信片反面的图片（文字 / 邮戳 / 二维码）"),
    "cstack.outline_draw": ("主体勾线",
                            "在预览图上逐点勾出主体轮廓（左键加顶点，回车或右键单击闭合）；"
                            "自动抠图将只保留勾线内的内容，勾线外一律判背景"),
    "cstack.outline_clear": ("清除勾线", "清除手动勾画的主体轮廓"),
    "cstack.auto_matte": ("自动抠图",
                          "自动识别并去掉背景，只保留主体（之后可用画笔修补）"),
    "cstack.matte_clear": ("清除抠图", "清除抠图蒙版，按整张图建模"),
    "cstack.matte_brush": ("画笔修补",
                           "在预览图上用画笔修补抠图：左键擦背景 / Shift+左键刷回主体"),
    "cstack.crop_preview": ("生成预览图",
                            "生成裁边后的照片预览图；在图像编辑器里拖动可框选保留区域、松开即裁切"),
    "cstack.analyze": ("分析图片配色", "统计图片的颜色构成，推荐用哪几种颜色参与配色，并显示各色用量占比"),
    "cstack.host_import": ("导入模型", "导入给定的平面模型（STL / OBJ）作为贴合载体"),
    "cstack.host_clear": ("清除模型", "清除已导入的载体模型与贴合设置"),
    "cstack.generate": ("生成模型", "读取图片，分析颜色，按叠色原理生成可打印的 3D 模型"),
    "cstack.export": ("导出可打印文件", "把生成的模型导出为 3MF / OBJ"),
    "cstack.generate_and_export": ("一键生成并导出", "分析图片 → 建模 → 直接导出为可打印文件"),
    "cstack.preview": ("生成配色预览图", "按当前配色估算打印后的呈现色，生成一张对照预览图"),
    "cstack.report": ("查看模型质量报告", "查看当前生成模型的水密性、非流形与零面积面检查结果"),
    "cstack.clear": ("清除所有生成结果", "删除插件此前生成的所有模型对象（图片与材质保留）"),
    "cstack.lanyard": ("生成挂绳孔", "在已生成的模型上直接添加挂绳孔（使用下方设置的半径与厚度）"),
    "cstack.shape_cut": ("形状切割",
                         "在已生成模型上拖拽调整矩形 / 圆形 / 心形大小并切割；"
                         "切割后自动校验水密性与边框"),
}
_OP_BY_ID = {cls.bl_idname: cls for cls in classes}


def _apply_labels():
    """按当前语言重写算子类属性（注册前调用）。"""
    for idname, (label, desc) in _OP_L10N.items():
        cls = _OP_BY_ID[idname]
        cls.bl_label = I.t(label)
        cls.bl_description = I.t(desc)


def retranslate():
    """语言切换后调用：重注册算子让 bl_label / bl_description 生效。"""
    for cls in classes:
        try:
            bpy.utils.unregister_class(cls)
        except Exception:  # noqa: BLE001
            pass
    _apply_labels()
    for cls in classes:
        try:
            bpy.utils.register_class(cls)
        except Exception:  # noqa: BLE001
            pass


def register():
    _apply_labels()
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
