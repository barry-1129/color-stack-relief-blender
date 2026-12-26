# -*- coding: utf-8 -*-
"""插件属性定义（PropertyGroup）。

界面文案随语言选择切换（v1.15.0 起）：所有 EnumProperty 统一用**动态 items
回调**（(self, context) 两参、default 用整数下标 —— 项目硬约束 19：
同一文件里静态/动态两种写法不能混，本文件自 v1.15.0 起全部为动态写法），
回调在每次重绘时经 ``i18n.t`` 出当前语言的文案。

【PropertyGroup 的 name/description 是注册期写入、RNA 层只读】
切语言必须**重建并重新注册**本类（见 ``retranslate``），且重建前保存用户已调的
参数值、重建后写回，避免清空用户调参。v1.15.0 因未处理这一点而把悬停提示推迟到
本版（v1.16.0）统一接入翻译。
"""

import bpy
from bpy.props import (
    BoolProperty, EnumProperty, FloatProperty, IntProperty,
    PointerProperty, StringProperty,
)

from . import constants as C
from . import i18n as I

# 【v1.16.1 BLT 免疫】所有属性统一声明 translation_context=_TC：
# 用户 Blender 界面语言为简体中文时，Blender 自带词典会把我们的英文属性名/
# 悬停描述/枚举项二次翻译（如 Resolution→分辨率、Balanced→均衡）。换了自定义
# 上下文后查不到自带词典条目，界面显示的就是我们产出的原文。
_TC = C.I18N_CONTEXT


# 切语言时保存/恢复的属性清单（保持用户已调参数，避免重建类时清空）
#
# 清单必须与属性声明逐项对齐：切语言重建类后按本清单写回用户已调参数，
# 漏一项该参数就会静默回到出厂值。新加属性时别忘了往这里也加一条。
_PRESERVE_ATTRS = (
    "language", "image_path", "image",
    "crop_left", "crop_right", "crop_top", "crop_bottom",
    "crop_tweak", "crop_preview",
    "matte_mask", "matte_w", "matte_h", "matte_on",
    "outline_mask", "outline_w", "outline_h", "outline_on",
    "mode", "resolution", "detail_level", "size_mm", "rim_layers",
    "nozzle_mm", "quality",
    "relief_side_own", "sampling", "auto_palette",
    "mix_group", "color_basis", "color_match",
    "lanyard", "lanyard_inner_r_mm", "lanyard_outer_r_mm",
    "lanyard_thickness_mm",
    "shape_cut_kind", "shape_cut_x", "shape_cut_y",
    "shape_cut_w", "shape_cut_h",
    "host_enabled", "host_file", "host_embed", "host_x", "host_y", "host_info",
    "export_dir", "file_stem", "export_3mf", "export_obj",
    "back_image", "back_image_path", "back_mirror",
    "post_front_mm", "post_engrave_mm",
    "status_text", "detail_text", "risk_text", "preview_image",
    "bambu_mode",
    "last_grams", "last_polys", "last_swaps", "last_volume_cm3",
)


# ---------------------------------------------------------------------------
# 枚举项（全部动态回调：参数 (self, context)，文案经 i18n.t 切语言）
# ---------------------------------------------------------------------------
def _color_match_items(self, context):
    """上色方式两档（v1.30.0）：整块上色 / 网点混色。"""
    items = []
    for key in C.COLOR_MATCH_KEYS:
        d = C.COLOR_MATCH_MODES[key]
        items.append((key, I.t(d["cn"]), I.t_desc(d["desc"], d["desc_en"])))
    return items


def _quality_items(self, context):
    """质量等级三档（名称用档位自带的 cn 字段，长描述用 t_desc 切语言）。"""
    items = []
    for key in C.QUALITY_KEYS:
        lv = C.QUALITY_LEVELS[key]
        items.append((key, I.t(lv["cn"]), I.t_desc(lv["desc"], lv["desc_en"])))
    return items


def _mode_items(self, context):
    """五种生成模式。

    中文名统一从 constants.MODE_CN 取（唯一来源）。

    顺序按用户列举的 ① 全色平板 ② 叠色浮雕 ③ 双面平板 排列 ——
    面板下拉的可读顺序就是用户的思考顺序，不给"要先理解技术分类"的负担。

    【v1.0.19】第三列（描述）恒为空串：用户要求鼠标悬停在模型下拉上时
    不再弹说明框（5 种模式都要取消）。每项的特点说明改由面板
    「模型与尺寸」里常驻的 INFO 行承担，不重复。
    """
    return [(mid, I.t_desc(C.MODE_CN[mid], C.MODE_EN[mid]), "")
            for mid in ("mosaic", "relief", "postcard", "card", "single")]


def _mix_group_items(self, context):
    """四档混色色组（v1.23.0）。每档直接说明"要几卷、代价是什么"。"""
    out = []
    for key in C.COLOR_GROUP_KEYS:
        g = C.COLOR_GROUPS[key]
        out.append((key, I.t(g["cn"]),
                    I.t_desc(g["desc"], g.get("desc_en", g["desc"]))))
    return out


def _color_basis_items(self, context):
    """配色依据（v1.0.9）：按色板实测 / 按理论计算。"""
    return [(k, I.t(C.COLOR_BASES[k]["cn"]),
             I.t(C.COLOR_BASES[k]["desc"]))
            for k in C.COLOR_BASIS_KEYS]


def _nozzle_items(self, context):
    return [
        ("0.2", I.t("0.2 喷嘴"),
         I.t("挤出线宽按 %.2f mm 计，面板柱宽提醒也用这一档")
         % C.NOZZLE_LINE_WIDTH_MM["0.2"]),
        ("0.4", I.t("0.4 喷嘴"),
         I.t("挤出线宽按 %.2f mm 计，面板柱宽提醒也用这一档")
         % C.NOZZLE_LINE_WIDTH_MM["0.4"]),
    ]


def _sampling_items(self, context):
    return [
        ("area", I.t("面积平均（照片）"),
         I.t("源图分辨率通常远高于柱子数，一格盖住几十个像素；取整块平均就是"
             "「这一小块整体看上去的颜色」。线稿上会抹掉细线")),
        ("nearest", I.t("最近邻（线稿 / 像素画）"),
         I.t("只取格心那一个源像素，不做抗锯齿 —— 细线和纯色块不会被冲淡。"
             "照片用它会出现边缘毛刺（逐格随机偏色）")),
    ]


def _lanyard_items(self, context):
    return [
        ("none", I.t("无"), I.t("不添加挂绳孔")),
        ("external", I.t("外置挂绳孔"),
         I.t("外置：圆环凸出在模型顶边外，与模型融合成一体")),
        ("internal", I.t("内置挂绳孔"),
         I.t("内置：在模型内打通一个竖直圆孔")),
    ]


def _shape_cut_items(self, context):
    """后处理形状切割三档（v1.2.1）：矩形 / 圆形 / 心形。"""
    return [
        ("rect", I.t("矩形"), I.t("按矩形轮廓裁切模型")),
        ("circle", I.t("圆形"), I.t("按圆形轮廓裁切模型")),
        ("heart", I.t("心形"), I.t("按心形轮廓裁切模型")),
    ]


def _language_items(self, context):
    # 语言名保持双语原样（选择器本身就是切换文案的开关，无需翻译）
    return [
        ("zh_CN", "简体中文 / Chinese", "界面使用简体中文"),
        ("en_US", "English / 英语", "Use English for the interface"),
    ]


# ---- 拓竹模式（v1.39.0：面板只留「墙层数」一个旋钮）----
# 层高/填充/Brim/支撑/擦料塔/温度都改由 constants.BAMBU_FIXED 固定写入，
# 不再做选择器 —— 用户口径："去掉红框内的说明和功能键"。
# 唯一保留的是墙层数：它直接决定模型外圈有几圈实墙，是本功能里用户唯一
# 凭肉眼能验证效果的旋钮。

def _on_language_change(self, context):
    """语言下拉的 update：切 i18n 全局 + 延迟重注册面板/算子/属性组。"""
    if I.LANG == self.language:
        return  # v1.16.1：值没变不重注册（load_post 恢复路径不触发 update，
                # 但防御性跳过可以避免多余的类重建）
    I.set_lang(self.language)
    I.request_retranslate()


def _clamp_lanyard_radii(props):
    """滑杆联动：保证「外环半径 ≥ 内孔半径 + 最小壁厚」（v1.48.0 / R65）。

    【为什么要有】这两个滑杆原先完全独立。用户把内孔拖到比外环还大时，
    外置圆环会按"外圈比内圈小"建面 —— 四条边反向外翻，切出来是堵死的实心饼
    （实测体积反而变大）或者一堆零面积面。算子层已会抛错兜底，但那时用户已经
    点了「生成挂绳孔」才看到报错；在滑杆这一层直接拉正，用户根本走不到错误态。

    内置孔的「外环半径」只是孔心离顶边的距离基准，同样取这个下限：
    孔顶就不会冲出模型顶边（把边啃成缺口），方向是安全的。
    """
    try:
        r_in = float(props.lanyard_inner_r_mm)
        r_out = float(props.lanyard_outer_r_mm)
    except (AttributeError, TypeError, ValueError):
        return
    need = r_in + float(C.LANYARD_MIN_WALL_MM)
    if r_out < need - 1e-9:
        # 只往上钳，不往回拖内孔 —— 用户刚拖的那个滑杆要留在原地
        props.lanyard_outer_r_mm = min(need, 10.0)


def _on_lanyard_inner_change(self, context):
    _clamp_lanyard_radii(self)


def _on_lanyard_outer_change(self, context):
    _clamp_lanyard_radii(self)


def _on_detail_level_change(self, context):
    """v1.0.14：只要用户动过档位，就以档位为准，同步写回 resolution。

    【为什么需要】旧工程只设过 resolution（比如 455），detail_level 仍是默认 4。
    as_params 为了不偷偷降采样会沿用 455；但如果不同步，用户把滑杆拖到 5
    再拖回 4，as_params 又会落回"旧格数 455"，面板却显示第 4 档 —— 档位失效。
    读文件恢复属性不会触发 update，所以旧工程的 455 仍然安全。
    """
    try:
        self.resolution = C.detail_level_res(self.detail_level)
    except Exception:  # noqa: BLE001 —— 面板回调绝不能把界面弄崩
        pass


# ---------------------------------------------------------------------------
# 属性组构造（用当前语言 I.LANG 生成 —— 切语言时整类重建）
# ---------------------------------------------------------------------------
def _make_props_class():
    """构造 CSTACK_Properties 类，name/description 取当前语言的译文。"""

    class CSTACK_Properties(bpy.types.PropertyGroup):

        # ---------------- 语言（v1.15.0，置于一切之前） ----------------
        language: EnumProperty(
            translation_context=_TC,
            name=I.t("语言选择"),
            description="切换整个插件界面的显示语言 / Switch the whole add-on UI",
            items=_language_items,
            default=0,
            update=_on_language_change,
        )

        # ---------------- 输入 ----------------
        image: PointerProperty(
            translation_context=_TC,
            name=I.t("图片"),
            description=I.t("选择一张已载入 Blender 的图片作为输入"),
            type=bpy.types.Image,
        )

        image_path: StringProperty(
            translation_context=_TC,
            name=I.t("图片文件"),
            description=I.t("从磁盘载入图片"),
            subtype="FILE_PATH",
            default="",
        )

        # ---- 照片去边框（v1.0.20）----
        # 四个比例（0..CROP_MAX_FRAC），相对**原图**宽 / 高。用比例而不是
        # 像素：同一份参数在 1~12 档分辨率下含义一致，换原图尺寸也不会失效。
        # v1.0.24 起只由「预览图框选」写入，滑杆只做微调。
        crop_left: FloatProperty(
            translation_context=_TC,
            name=I.t("左边裁切"),
            description=I.t("从左侧裁掉的比例（占原图宽度）。预览图框选写入，也可手动微调"),
            default=0.0, min=0.0, max=C.CROP_MAX_FRAC, subtype="PERCENTAGE",
        )

        crop_right: FloatProperty(
            translation_context=_TC,
            name=I.t("右边裁切"),
            description=I.t("从右侧裁掉的比例（占原图宽度）"),
            default=0.0, min=0.0, max=C.CROP_MAX_FRAC, subtype="PERCENTAGE",
        )

        crop_top: FloatProperty(
            translation_context=_TC,
            name=I.t("上边裁切"),
            description=I.t("从上方裁掉的比例（占原图高度）"),
            default=0.0, min=0.0, max=C.CROP_MAX_FRAC, subtype="PERCENTAGE",
        )

        crop_bottom: FloatProperty(
            translation_context=_TC,
            name=I.t("下边裁切"),
            description=I.t("从下方裁掉的比例（占原图高度）"),
            default=0.0, min=0.0, max=C.CROP_MAX_FRAC, subtype="PERCENTAGE",
        )

        # 面板折叠用：没裁切时不显示四个滑杆，免得第 1 步被撑长。
        crop_tweak: BoolProperty(
            translation_context=_TC,
            name=I.t("微调裁切"),
            description=I.t("显示四边裁切滑杆，手动修正自动判定的结果"),
            default=False,
        )

        # ---- 明信片浮雕的反面图（v1.44.0 / R54）----
        # 只有 postcard 模式用得到。留空时背面是平的（只打背板），不报错 ——
        # 用户可能只想先看正面效果。
        back_image: PointerProperty(
            translation_context=_TC,
            name=I.t("反面图片"),
            description=I.t("明信片浮雕的反面图案（文字/邮戳/二维码等）。"
                            "越暗的地方刻得越深；留空则背面是平的"),
            type=bpy.types.Image,
        )

        back_image_path: StringProperty(
            translation_context=_TC,
            name=I.t("反面图片文件"),
            description=I.t("从磁盘载入明信片反面的图片"),
            subtype="FILE_PATH",
            default="",
        )

        # v1.45.2 / R58：反面图左右镜像（用户点名要的按钮）。
        # 反面是"纸的背面"：拿现成的邮戳/文字图直接刻，字常是反的；
        # 或者想让反面和正面图案左右对称。给一个开关，别让用户去 PS 里翻。
        back_mirror: BoolProperty(
            translation_context=_TC,
            name=I.t("反面图左右镜像"),
            description=I.t("把反面图片绕竖直中轴线左右翻转后再凹刻。"
                            "字是反的、或想和正面图案左右对称时打开"),
            default=False,
        )

        # ---------------- 模型 ----------------
        # v1.0.19（用户 2026-11-28 截图点名）：模型下拉的**悬停说明全部取消** ——
        # 属性描述与 5 个枚举项的长描述都置空（Blender 对空 description 不弹提示）。
        # 理由：这段说明在鼠标扫过下拉时糊住半个面板，而同样的信息已经以
        # "模型特点"的形式常驻在参数下方，属于重复展示。
        mode: EnumProperty(
            translation_context=_TC,
            name=I.t("生成模式"),
            description="",
            items=_mode_items,
            default=C.MODE_IDS.index(C.DEFAULT_MODE),
        )

        resolution: IntProperty(
            translation_context=_TC,
            name=I.t("模型精细度"),
            description=I.t("图片最长边采成多少个格子 —— 格子越密细节越多，"
                            "面数和生成时间按平方增长。\n"
                            "但颜色能细到多少由喷嘴决定：0.4 喷嘴一条挤出线"
                            "约 0.42mm（100mm 长边约 238 个色点），0.2 喷嘴"
                            "约 0.22mm（约 454 个）。超过这个数只会让模型更重，"
                            "画面不会更细。\n"
                            "（它也不决定「用几卷耗材」—— 耗材卷数由质量等级"
                            "和混色组决定）"),
            default=C.DEFAULT_RES,
            min=C.MIN_RES,
            max=C.MAX_RES,
            # 软上限刻意停在 400（v1.7.4 之前的硬上限）——滑块拖到这儿就够日常用了，
            # 再往上要手输数值，避免手一滑拖出百万柱把机器卡住。
            soft_min=16,
            soft_max=400,
        )

        # ---- 分辨率档位（v1.0.14，用户 2026-11-20）----
        # 面板暴露 1~12 档；旧的 resolution（格数）保留，供旧工程/旧脚本。
        detail_level: IntProperty(
            translation_context=_TC,
            name=I.t("分辨率"),
            description=I.t("分辨率越高，细节越高；生成模型时耗费更多的时间和系统内存"),
            default=C.DEFAULT_DETAIL_LEVEL,
            min=1,
            max=C.MAX_DETAIL_LEVEL,
            update=_on_detail_level_change,
        )

        size_mm: FloatProperty(
            translation_context=_TC,
            name=I.t("最长边尺寸 (mm)"),
            description=I.t("模型最长边的实际打印尺寸，另一边按图片比例自动换算"),
            default=C.DEFAULT_SIZE_MM,
            min=C.MIN_SIZE_MM,
            max=C.MAX_SIZE_MM,
            soft_min=20.0,
            soft_max=220.0,
        )

        # ---- 外框层数（v1.0.14，用户 2026-11-20）----
        # 位置紧跟在「最长边尺寸」下面（面板绘制顺序见 panels）。
        # 1 层 = 0.40mm（一个 0.1mm 打印层高的 4 倍），不再是固定 1.5mm。
        rim_layers: IntProperty(
            translation_context=_TC,
            name=I.t("外框层数"),
            description=I.t("模型四周的物理外框层数：每层 0.40mm。\n"
                            "1 层 = 0.40mm，2 层 = 0.80mm，0 = 不加外框。\n"
                            "成品最长边 = 最长边尺寸 + 2×层数×0.40mm。\n"
                            "（这是模型外框，不是切片器里的墙圈数）"),
            default=C.MODEL_RIM_LAYERS_DEFAULT,
            min=0,
            max=C.MODEL_RIM_MAX_LAYERS,
        )

        # ---- 明信片浮雕的两项厚度（v1.44.0 / R54，仅 postcard 模式显示）----
        # 【为什么正面用"总厚"而不是"起伏层厚"】用户说的是"正面叠色浮雕的最大
        # 厚度" —— 他关心的是"正面这一层有多厚"，不是内部怎么拆。0.40 底板
        # 是固定结构，起伏层 = 这个值 − 0.40，与 relief 完全同一条公式。
        post_front_mm: FloatProperty(
            translation_context=_TC,
            name=I.t("正面叠色浮雕厚度 (mm)"),
            description=I.t("明信片正面这一层的总厚（柱顶色膜 + 能上下起伏的层）。"
                            "反面已经是白板，所以正面不再垫白底板。"
                            "越厚起伏越大、画面越有立体感，也越费料和时间；"
                            "1.2mm 只有色膜（平板），3mm 有 1.8mm 落差"),
            default=C.POST_FRONT_MM,
            min=C.POST_FRONT_MIN_MM,
            max=C.POST_FRONT_MAX_MM,
            step=10,
            precision=2,
            subtype="DISTANCE",
        )

        post_engrave_mm: FloatProperty(
            translation_context=_TC,
            name=I.t("反面凹刻深度 (mm)"),
            description=I.t("明信片反面文字/图案刻下去的最大深度。"
                            "越深摸起来越明显、侧光下越清楚；"
                            "但每加深 0.1mm，整件就要多 0.1mm 背板，"
                            "太深会让正面起伏变薄"),
            default=C.POST_ENGRAVE_MM,
            min=C.POST_ENGRAVE_MIN_MM,
            max=C.POST_ENGRAVE_MAX_MM,
            step=5,
            precision=2,
            subtype="DISTANCE",
        )

        # 喷嘴档位（v1.7.4）：面板上「0.2 喷嘴」「0.4 喷嘴」两个键各设一档并对齐。
        # 它**不参与建模**，所以不进 as_params() —— 只决定对齐目标与面板的柱宽提醒。
        nozzle_mm: EnumProperty(
            translation_context=_TC,
            name=I.t("喷嘴档位"),
            description=I.t("当前切片用的喷嘴孔径。只影响「对齐喷嘴」的目标柱宽与面板的"
                           "柱宽提醒，不参与建模；换喷嘴后点一下对应按钮即可"),
            items=_nozzle_items,
            default=("0.2", "0.4").index(C.DEFAULT_NOZZLE),
        )

        # v1.32.0（R39）：浮雕的竖墙（高低落差那面）用什么颜色。
        relief_side_own: BoolProperty(
            translation_context=_TC,
            name=I.t("侧面跟着自己的颜色"),
            description=I.t("浮雕起伏的侧面（高低落差那一面）用这块图案自己的颜色，"
                           "而不是底板白。关掉的话落差大的地方会露出白色竖条、"
                           "细的彩色线条会发白；代价是每一层都要换 2~4 次料，"
                           "耗材和打印时间都会增加"),
            default=C.DEFAULT_RELIEF_SIDE_OWN,
        )

        # ---------------- 质量等级 ----------------
        quality: EnumProperty(
            translation_context=_TC,
            name=I.t("质量等级"),
            description=I.t("一次设定色彩还原与换色次数的整体取舍。\n"
                           "极致 = 优先色彩还原；均衡 = 两者兼顾；像素 = 优先减少换色"),
            items=_quality_items,
            default=C.QUALITY_KEYS.index(C.DEFAULT_QUALITY),
        )

        # 四档混色色组（v1.23.0 / R28）：②③ 专用，① 全色平板不画这一项。
        # 色组是**硬约束**（生成侧不再自动挑色）：用户买了几卷什么色，就按那几卷算。
        mix_group: EnumProperty(
            translation_context=_TC,
            name=I.t("混色色组"),
            description=I.t("叠色浮雕 / 双面平板用哪几卷耗材。\n"
                            "CMYK = 青 / 品红 / 黄 / 白（减色混合）\n"
                            "RYBW = 红 / 黄 / 蓝 / 白（视觉叠色）\n"
                            "CMYWGK = 青 / 品红 / 黄 / 白 / 绿 / 黑\n"
                            "8色MAX = 青 / 品红 / 黄 / 白 / 红 / 绿 / 蓝 / 黑"),
            items=_mix_group_items,
            default=C.COLOR_GROUP_KEYS.index(C.DEFAULT_COLOR_GROUP),
        )

        # v1.0.9：配色**依据**（用户 2026-11-15 要求加在混色色组里）。
        # 它只决定"用不用实拍反解出来的参数表"，不影响选哪几卷料。
        color_basis: EnumProperty(
            translation_context=_TC,
            name=I.t("计算依据"),
            description=I.t("按色板计算：用打印出来的标定板实拍反解参数，"
                            "跟手上这批耗材最接近（推荐）。\n"
                            "按理论计算：完全按上面色组给定的颜色做理想减色叠加，"
                            "不套用任何实拍修正 —— 换色组或改色值都能算，"
                            "但与实物的偏差没有校正。"),
            items=_color_basis_items,
            default=C.COLOR_BASIS_KEYS.index(C.DEFAULT_COLOR_BASIS),
        )

        # 【v1.30.0 / R37 新增】上色方式。
        # 实拍发现旧链路（逐像素凸包投影 + 有序抖动）在 0.4mm 喷嘴上根本站不住：
        # 每个色点周边都会溢料，满图色点互相污染 → 远看彩噪、近看碎渣。
        # 「整块上色」改成：整图先按可打印叠法做最近邻匹配，再把小于
        # min_feature_mm 的碎色块并给邻近大块，一个点内不再混色 ——
        # 打印路径连续、换色少、边界干净，与 Lumina Studio 的做法一致。
        color_match: EnumProperty(
            translation_context=_TC,
            name=I.t("上色方式"),
            description=I.t("同一片区域里的颜色怎么落到点上：\n"
                           "整块上色 = 一块区域只叠一种颜色，边界清楚、不撒碎点；"
                           "近看是干净的色块，最接近实拍的干净观感。推荐。\n"
                           "网点混色 = 相邻点用不同叠法交错排列，远看混出新颜色；"
                           "近看是密密麻麻的色点，0.4mm 喷嘴会把色点边缘糊在一起，"
                           "实测容易发脏、发彩噪。\n"
                           "「全色平板」不用混色，本项对它无效"),
            items=_color_match_items,
            default=C.COLOR_MATCH_KEYS.index(C.DEFAULT_COLOR_MATCH),
        )

        sampling: EnumProperty(
            translation_context=_TC,
            name=I.t("采样方式"),
            description=I.t("一个格子怎么代表它盖住的那块源像素\n"
                           "面积平均 = 取整块平均，接近人眼在观看距离上的空间积分，"
                           "照片/插画用这个\n"
                           "最近邻 = 取格心那一个源像素，不抗锯齿。线稿、像素画用这个："
                           "面积平均会把 1 像素宽的细线冲淡到几乎全白，最近邻能把原色保住"),
            items=_sampling_items,
            default=("area", "nearest").index(C.DEFAULT_SAMPLING),
        )

        # ---------------- 配色（自由配色：颜色没有层序要求） ----------------
        auto_palette: BoolProperty(
            translation_context=_TC,
            name=I.t("自动挑选颜色"),
            description=I.t("统计图片的色相分布，在允许的颜色里自动挑出还原最好的一套。"
                           "关闭后严格按下面勾选的颜色使用"),
            default=True,
        )

        # ---------------- 后处理（v1.15.0 起） ----------------
        lanyard: EnumProperty(
            translation_context=_TC,
            name=I.t("挂绳孔"),
            description=I.t("在照片顶部居中加一个挂绳孔。外置 = 圆环凸出在模型顶边外"
                           "并融合成一体，环底与浮雕底面齐平；内置 = 在模型内打通"
                           "一个竖直圆孔。内孔 / 外环 / 厚度可在下方微调"),
            items=_lanyard_items,
            default=0,
        )

        # 挂绳孔几何参数（v1.16.0：从常量提升为可调，覆盖默认值）
        # v1.48.0（R65）：两个半径滑杆联动 —— 外环必须比内孔大至少
        # LANYARD_MIN_WALL_MM，否则圆环会自己压住自己（详见 _clamp_lanyard_radii）
        lanyard_inner_r_mm: FloatProperty(
            translation_context=_TC,
            name=I.t("内孔半径 (mm)"),
            description=I.t("挂绳孔的内孔半径。外置=圆孔内缘、内置=圆孔半径"),
            default=float(C.LANYARD_INNER_R_MM),
            min=0.5,
            max=6.0,
            soft_min=1.0,
            soft_max=3.0,
            update=_on_lanyard_inner_change,
        )
        lanyard_outer_r_mm: FloatProperty(
            translation_context=_TC,
            name=I.t("外环半径 (mm)"),
            description=I.t("挂绳孔的外环半径（外置圆环的外缘；"
                           "内置时作孔心到顶边的距离基准）"),
            default=float(C.LANYARD_OUTER_R_MM),
            min=1.0,
            max=10.0,
            soft_min=1.5,
            soft_max=5.0,
            update=_on_lanyard_outer_change,
        )
        lanyard_thickness_mm: FloatProperty(
            translation_context=_TC,
            name=I.t("挂绳孔厚度 (mm)"),
            description=I.t("挂绳孔轴向厚度（仅外置生效：外置圆环的高度；内置孔始终贯通）。"
                           "0 或大于模型厚度则取模型厚度"),
            default=float(C.LANYARD_DEFAULT_THICKNESS_MM),
            min=0.0,
            max=10.0,
            soft_min=1.0,
            soft_max=5.0,
        )

        # ---- 形状切割（v1.2.1）----
        # 尺寸 / 中心只由「在模型上拖拽」更新；面板不提供数值输入框
        shape_cut_kind: EnumProperty(
            translation_context=_TC,
            name=I.t("形状"),
            description=I.t("形状切割使用的轮廓：矩形 / 圆形 / 心形"),
            items=_shape_cut_items,
            default=0,
        )
        shape_cut_x: FloatProperty(
            translation_context=_TC,
            name=I.t("形状中心 X (mm)"),
            description=I.t("形状中心在模型坐标系里的 X（在模型上拖拽后写入）"),
            default=0.0,
            soft_min=-500.0,
            soft_max=500.0,
        )
        shape_cut_y: FloatProperty(
            translation_context=_TC,
            name=I.t("形状中心 Y (mm)"),
            description=I.t("形状中心在模型坐标系里的 Y（在模型上拖拽后写入）"),
            default=0.0,
            soft_min=-500.0,
            soft_max=500.0,
        )
        shape_cut_w: FloatProperty(
            translation_context=_TC,
            name=I.t("形状宽 (mm)"),
            description=I.t("轮廓宽度（圆形 / 心形宽高相等；在模型上拖拽后写入）"),
            default=0.0,
            min=0.0,
            soft_max=500.0,
        )
        shape_cut_h: FloatProperty(
            translation_context=_TC,
            name=I.t("形状高 (mm)"),
            description=I.t("轮廓高度（圆形 / 心形宽高相等；在模型上拖拽后写入）"),
            default=0.0,
            min=0.0,
            soft_max=500.0,
        )

        # ---------------- 导出 ----------------
        export_dir: StringProperty(
            translation_context=_TC,
            name=I.t("导出目录"),
            description=I.t("3MF / OBJ 的保存位置。留空则导出时落到 D 盘"
                           "「AI项目文件夹\\叠色浮雕」并自动创建"),
            subtype="DIR_PATH",
            default="",
        )

        file_stem: StringProperty(
            translation_context=_TC,
            name=I.t("文件名"),
            description=I.t("导出文件的基础名（不含扩展名）。留空则使用默认名"),
            default="",
        )

        export_3mf: BoolProperty(
            translation_context=_TC,name=I.t("导出 3MF"), default=True)
        export_obj: BoolProperty(
            translation_context=_TC,name=I.t("导出 OBJ"), default=True)

        # v1.39.0：OBJ 材质开关并入「导出 OBJ」—— OBJ 本体不存颜色，颜色只能
        # 由同名 .mtl 承载。分两个开关的结果就是"导出了 OBJ 却没有颜色"，
        # 所以只要勾了导出 OBJ 就必然写 .mtl（见 generation.export_all）。

        # ---------------- 拓竹模式（v1.38.0） ----------------
        # 【设计口径】开 = 3MF 按颜色拆成独立部件、每个部件绑一个耗材槽，并写入
        # 切片参数；关 = 只输出几何 + 颜色，耗材与参数一个字都不写，切片器用它
        # 自己的预设。用户要的是"能不能让插件替我配好拓竹"，不是"再来一堆旋钮"。
        bambu_mode: BoolProperty(
            translation_context=_TC,
            name=I.t("拓竹模式"),
            description=I.t("开启后：3MF 按颜色拆成独立部件，每个部件绑定一个耗材槽，"
                           "并把下面的切片参数写进文件 —— 拓竹打开就能直接切片。\n"
                           "关闭后：3MF 只带几何与颜色，不写耗材分配、不写切片参数，"
                           "切片器完全用它自己的预设（多色需要你自己分配耗材）"),
            default=True,
        )

        # ---------------- 状态（只读展示） ----------------
        status_text: StringProperty(
            translation_context=_TC, default="")
        # v1.0.17：默认值改成空串 —— 原来写死中文「尚未生成」，英文界面会露中文。
        # 空占位由面板用 I.t("尚未生成") 补，跟着语言走。
        detail_text: StringProperty(
            translation_context=_TC,default="")
        risk_text: StringProperty(
            translation_context=_TC,default="")

        preview_image: PointerProperty(
            translation_context=_TC,
            name=I.t("配色预览图"),
            description=I.t("按当前配色估算出的呈现色对照图"),
            type=bpy.types.Image,
        )

        # v1.0.21：预处理（去边框）的裁后照片预览图（「生成预览图」的产物）
        crop_preview: PointerProperty(
            translation_context=_TC,
            name=I.t("裁边预览图"),
            description=I.t("去边框后生成的裁边预览图（在图像编辑器里查看）"),
            type=bpy.types.Image,
        )

        # ---- 照片抠图蒙版（v1.0.23）----
        # 用户 2026-12-17：「去边框的效果不是我想要的，我要只保留中间的人物」。
        # 蒙版在**预览分辨率**下存成 bool 网格，经 base64(zlib(packbits)) 放进
        # 字符串属性 —— 随 .blend 自动持久化，切语言重建属性类也在保留清单里。
        matte_mask: StringProperty(
            translation_context=_TC,
            name=I.t("抠图蒙版"),
            description=I.t("主体蒙版数据（白=保留）。由「自动抠图」写入，可用画笔修补"),
            default="",
        )

        matte_w: IntProperty(
            translation_context=_TC, name=I.t("蒙版宽"), default=0, min=0)

        matte_h: IntProperty(
            translation_context=_TC, name=I.t("蒙版高"), default=0, min=0)

        matte_on: BoolProperty(
            translation_context=_TC,
            name=I.t("只保留主体（抠图）"),
            description=I.t("打开时生成异形板：蒙版外（背景）不建模，"
                            "模型外轮廓就是主体轮廓"),
            default=False,
        )

        # ---- 主体勾线（v1.0.32）----
        # 用户 2026-12-21：「自动抠图前面再加一个功能：主体勾线，手动先画出
        # 主体的轮廓，自动抠图应用这个手动勾画的主体进行抠图」。
        # 勾线 = 抠图的硬约束：勾线外一律判背景，勾线内正常剥色。
        # 存法与抠图蒙版完全相同（预览分辨率 + base64(zlib(packbits))）。
        outline_mask: StringProperty(
            translation_context=_TC,
            name=I.t("主体勾线"),
            description=I.t("手动勾画的主体轮廓数据（勾线内=主体）。"
                            "由「主体勾线」写入，「自动抠图」按它约束剥色范围"),
            default="",
        )

        outline_w: IntProperty(
            translation_context=_TC, name=I.t("勾线宽"), default=0, min=0)

        outline_h: IntProperty(
            translation_context=_TC, name=I.t("勾线高"), default=0, min=0)

        outline_on: BoolProperty(
            translation_context=_TC,
            name=I.t("已勾画主体轮廓"),
            description=I.t("打开时「自动抠图」只保留勾线内的内容（勾线外一律判背景）"),
            default=False,
        )

        # ---- 上一版生成的代价（v1.25.0，只读展示）----
        # 用户的原话："每个参数要能一眼看出代价（换色次数／耗材卷数／打印时间）"。
        # 生成完立刻把这三个数摆在参数面板上，不用去切片器里才发现要打 10 小时。
        last_grams: FloatProperty(
            translation_context=_TC, default=0.0,
            description=I.t("上一版模型的耗材重量（按实心体积 × 1.24 g/cm³ 算，"
                            "不含擦料塔）"))
        last_polys: IntProperty(
            translation_context=_TC, default=0,
            description=I.t("上一版模型的三角面数（越多切片越慢）"))
        last_swaps: IntProperty(
            translation_context=_TC, default=0,
            description=I.t("上一版模型预计的换色次数（每次换色要擦料，"
                            "约多花 1 分钟）"))
        last_volume_cm3: FloatProperty(
            translation_context=_TC, default=0.0,
            description=I.t("上一版模型的实体体积"))

        # ---- 给定模型贴合（v1.2.0）----
        # 用户流程：导入模型 → 照片位置/大小/嵌入开关 → 生成 → 导出整件。
        # 照片大小沿用「模型与尺寸」的 size_mm；这里只管位置与嵌入。
        host_enabled: BoolProperty(
            translation_context=_TC,
            name=I.t("贴合到给定模型"),
            description=I.t("打开后，生成时把叠色平板贴到导入的载体模型上，"
                            "导出时载体一起输出"),
            default=False,
        )

        host_file: StringProperty(
            translation_context=_TC,
            name=I.t("载体模型文件"),
            description=I.t("STL / OBJ 模型文件（平面模型：顶面须为水平平面）"),
            subtype="FILE_PATH",
            default="",
        )

        host_embed: BoolProperty(
            translation_context=_TC,
            name=I.t("嵌入（开槽齐平）"),
            description=I.t("打开：在载体顶面开槽，叠色板嵌入后与顶面齐平；"
                            "关闭：不开槽，叠色板直接凸出在顶面上"),
            default=False,
        )

        host_x: FloatProperty(
            translation_context=_TC,
            name=I.t("照片中心 X 偏移 (mm)"),
            description=I.t("照片区域中心相对载体顶面中心的 X 偏移"),
            default=0.0, soft_min=-500.0, soft_max=500.0,
        )

        host_y: FloatProperty(
            translation_context=_TC,
            name=I.t("照片中心 Y 偏移 (mm)"),
            description=I.t("照片区域中心相对载体顶面中心的 Y 偏移"),
            default=0.0, soft_min=-500.0, soft_max=500.0,
        )

        host_info: StringProperty(
            translation_context=_TC,
            name=I.t("载体信息"),
            description=I.t("导入载体后显示的尺寸与顶面信息"),
            default="",
        )

        # ---- 抠图蒙版读写（v1.0.23）----
        def matte_array(self):
            """解码出 (h, w) bool 蒙版；没有抠图 / 数据损坏 → None。"""
            if not self.matte_on or not self.matte_mask:
                return None
            from .core import matte as _MT
            return _MT.decode_mask(self.matte_mask, self.matte_w, self.matte_h)

        def set_matte(self, mask):
            """把 (h, w) bool 蒙版（True=保留）编码写回属性。"""
            from .core import matte as _MT
            if mask is None:
                self.clear_matte()
                return
            self.matte_w = int(mask.shape[1])
            self.matte_h = int(mask.shape[0])
            self.matte_mask = _MT.encode_mask(mask)
            self.matte_on = True

        def clear_matte(self):
            """清空抠图（回到整张图都建模）。"""
            self.matte_mask = ""
            self.matte_w = 0
            self.matte_h = 0
            self.matte_on = False

        # ---- 主体勾线读写（v1.0.32）----
        def outline_array(self):
            """解码出 (h, w) bool 勾线蒙版；没有勾线 / 数据损坏 → None。"""
            if not self.outline_on or not self.outline_mask:
                return None
            from .core import matte as _MT
            return _MT.decode_mask(self.outline_mask, self.outline_w,
                                   self.outline_h)

        def set_outline(self, mask):
            """把 (h, w) bool 勾线蒙版（True=勾线内/主体侧）编码写回属性。"""
            from .core import matte as _MT
            if mask is None:
                self.clear_outline()
                return
            self.outline_w = int(mask.shape[1])
            self.outline_h = int(mask.shape[0])
            self.outline_mask = _MT.encode_mask(mask)
            self.outline_on = True

        def clear_outline(self):
            """清空主体勾线（自动抠图恢复常规剥色）。"""
            self.outline_mask = ""
            self.outline_w = 0
            self.outline_h = 0
            self.outline_on = False

        # ---- 拓竹模式：覆盖层构造（导出器只消费这一个方法） ----
        def bambu_process_overrides(self):
            """面板 → ``project_settings.config`` 的工艺覆盖值。

            v1.0.15（用户 2026-11-20 第 9 条）：**停止覆盖 wall_loops**。
            模型四周的物理墙由「外框层数」实现，切片器自己的墙层数应当回到
            用户预设 / 模板值 —— 面板上那个旋钮已经删除，再偷偷写一个值进去
            就是"面板没有、文件里有"，最难排查的一类分叉。
            其余键仍由 :data:`constants.BAMBU_FIXED` 写死（值与出厂默认相同），
            剩下 560+ 键由 ``resources/bambu_a1_template.json`` 提供。
            """
            return dict(C.BAMBU_FIXED)

        @property
        def quality_level(self):
            """当前质量等级的参数包（供面板只读展示）。"""
            return C.QUALITY_LEVELS.get(self.quality) or C.QUALITY_LEVELS[C.DEFAULT_QUALITY]

        def as_params(self):
            """打包成 generation.generate 需要的参数字典。

            【厚度只在这里折算一次】总厚由 ``C.auto_thickness_total`` 按模式
            算固定值，再交给唯一公式 ``C.thickness_split`` 拆分。生成 / 预览 /
            质量报告读的都是同一份 as_params，口径不会分叉。

            【全色平板的色块数】由质量等级决定（``C.MOSAIC_QUALITY``），
            这里就地写进 color_count / mosaic_min_mm，下游不必再判断。
            """
            auto_total = C.auto_thickness_total(self.mode)
            if self.mode == "postcard":
                split = C.thickness_split(
                    self.mode, self.post_front_mm, C.DEFAULT_STACK_BANDS,
                    self.post_engrave_mm)
            else:
                split = C.thickness_split(self.mode, auto_total)
            _front_total = (split["base_mm"] + split["relief_mm"]
                            if self.mode == "postcard" else split["total_mm"])
            mq = C.MOSAIC_QUALITY.get(self.quality) \
                or C.MOSAIC_QUALITY[C.DEFAULT_QUALITY]
            return {
                "image": self.image,
                "crop": (self.crop_left, self.crop_right,
                         self.crop_top, self.crop_bottom),
                "matte": self.matte_array(),
                "mode": self.mode,
                "resolution": (
                    int(self.resolution)
                    if (int(self.detail_level) == C.DEFAULT_DETAIL_LEVEL
                        and int(self.resolution) != C.DEFAULT_RES)
                    else C.detail_level_res(self.detail_level)),
                "detail_level": int(self.detail_level),
                "size_mm": self.size_mm,
                "rim_layers": int(self.rim_layers),
                "base_mm": split["base_mm"],
                "relief_mm": split["relief_mm"],
                "stack_bands": split["stack_bands"] or C.DEFAULT_STACK_BANDS,
                "band_mm": split["band_mm"] or C.DEFAULT_BAND_MM,
                "back_image": self.back_image,
                "back_mirror": bool(self.back_mirror),
                "back_depth_mm": float(self.post_engrave_mm),
                "post_front_mm": float(self.post_front_mm),
                "post_engrave_mm": float(self.post_engrave_mm),
                "front_total_mm": _front_total,
                "auto_thickness_mm": split["total_mm"],
                "color_count": int(mq["color_count"]),
                "mosaic_min_mm": float(mq["min_mm"]),
                "quality": self.quality,
                "mix_group": self.mix_group,
                "color_basis": self.color_basis,
                "color_match": self.color_match,
                "relief_side_own": self.relief_side_own,
                "min_feature_mm": float(
                    C.QUALITY_LEVELS.get(self.quality,
                                         C.QUALITY_LEVELS[C.DEFAULT_QUALITY])
                    .get("min_feature_mm", C.MIN_PRINT_FEATURE_MM)),
                "nozzle_mm": self.nozzle_mm,
                "sampling": self.sampling,
                "quantize_colors": (int(mq["color_count"])
                                    if self.mode == "mosaic"
                                    else int(C.DEFAULT_QUANTIZE_COLORS)),
                "despeckle": bool(C.DEFAULT_DESPECKLE),
                "allowed_colors": list(C.ALL_COLOR_KEYS),
                "base_key": ("W" if self.mode in ("mosaic", "postcard")
                             else "C"),
                "auto_palette": self.auto_palette,
                "lanyard": self.lanyard,
                "lanyard_inner_r_mm": self.lanyard_inner_r_mm,
                "lanyard_outer_r_mm": self.lanyard_outer_r_mm,
                "lanyard_thickness_mm": self.lanyard_thickness_mm,
                # v1.2.0：给定模型贴合（关闭或没选文件时为 None，生成不变）
                "host": ({"file": self.host_file,
                          "embed": bool(self.host_embed),
                          "x": float(self.host_x),
                          "y": float(self.host_y)}
                         if (self.host_enabled and self.host_file) else None),
            }

    CSTACK_Properties.__name__ = "CSTACK_Properties"
    CSTACK_Properties.__qualname__ = "CSTACK_Properties"
    return CSTACK_Properties


# 模块导入即构造（默认语言），保证测试/探针在 register 之前也能取到类。
CSTACK_Properties = _make_props_class()
classes = (CSTACK_Properties,)


def register():
    """注册属性组；类在模块导入时按当前语言构造，这里直接注册。"""
    global CSTACK_Properties, classes
    # 幂等保护：若之前已注册则先退出
    for cls in classes:
        try:
            bpy.utils.unregister_class(cls)
        except Exception:  # noqa: BLE001
            pass
    if hasattr(bpy.types.Scene, "cstack"):
        try:
            del bpy.types.Scene.cstack
        except Exception:  # noqa: BLE001
            pass
    CSTACK_Properties = _make_props_class() if CSTACK_Properties is None else CSTACK_Properties
    classes = (CSTACK_Properties,)
    bpy.utils.register_class(CSTACK_Properties)
    bpy.types.Scene.cstack = PointerProperty(
            translation_context=_TC,
        type=CSTACK_Properties,
        name=I.t("叠色浮雕工坊"),
    )


def unregister():
    if hasattr(bpy.types.Scene, "cstack"):
        del bpy.types.Scene.cstack
    for cls in classes:
        try:
            bpy.utils.unregister_class(cls)
        except Exception:  # noqa: BLE001
            pass


def retranslate():
    """语言切换后重建属性组类，保留用户已调参数。

    RNA 的 name/description 是只读的，只能在类（重新）定义时写入 —— 因此切语言
    必须整类重建；重建前把用户已设值存下来、重建后写回，避免清空调参。
    """
    global CSTACK_Properties, classes
    sc = getattr(bpy.context, "scene", None)
    saved = {}
    old = getattr(sc, "cstack", None) if sc is not None else None
    if old is not None:
        for attr in _PRESERVE_ATTRS:
            try:
                saved[attr] = getattr(old, attr)
            except Exception:  # noqa: BLE001
                pass

    # 退出旧类 + 旧指针
    try:
        bpy.utils.unregister_class(CSTACK_Properties)
    except Exception:  # noqa: BLE001
        pass
    if hasattr(bpy.types.Scene, "cstack"):
        try:
            del bpy.types.Scene.cstack
        except Exception:  # noqa: BLE001
            pass

    # 重建（此时 I.LANG 已是目标语言）
    CSTACK_Properties = _make_props_class()
    classes = (CSTACK_Properties,)
    bpy.utils.register_class(CSTACK_Properties)
    bpy.types.Scene.cstack = PointerProperty(
            translation_context=_TC,
        type=CSTACK_Properties,
        name=I.t("叠色浮雕工坊"),
    )

    # 写回用户值
    new = getattr(bpy.context.scene, "cstack", None)
    if new is not None:
        for attr, val in saved.items():
            try:
                setattr(new, attr, val)
            except Exception:  # noqa: BLE001
                pass
