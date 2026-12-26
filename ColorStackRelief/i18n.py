# -*- coding: utf-8 -*-
"""i18n —— 插件界面双语（v1.15.0）。

【机制】源码内所有用户可见文案保持**简体中文原文**，本模块维护一张
中文 → 英文映射表；``t(原文)`` 在英文模式下返回译文、中文模式下原样返回。
语言选择（props.language 的 update 回调）改写本模块的 ``LANG`` 全局，并经
``bpy.app.timers`` 延迟调用 ``retranslate_ui()`` 重注册面板/算子 —— 让
``bl_label`` / ``bl_category`` 这类"注册期"文案跟着切换。

【为什么用自建映射而不是 bpy.app.translations】Blender 官方翻译机制只在
「Blender 界面语言 ≠ English」时才查表 —— 我们要的是**插件内部下拉开关**
（与 Blender 全局语言无关），官方机制做不到。

【范围（v1.15.0）】面板标题/分区/标签/按钮、算子按钮名与全部反馈消息、
质量报告、弹窗、枚举下拉项的**名称**全部双语；PropertyGroup 的属性
description（悬停提示）与枚举项的长描述暂仍为中文原文 —— 切语言需要重注册
PropertyGroup，会清空用户已调的参数值，权衡后下一版再处理（README 已注明）。
"""

LANG_DEFAULT = "zh_CN"
LANG = LANG_DEFAULT          # 当前语言："zh_CN" | "en_US"

# 面板/算子重注册的延迟执行标记（防止同一帧重复排队）
_TIMER_PENDING = {"v": False}


# ---------------------------------------------------------------------------
# 中文 → 英文映射表
# 键 = 源码里的中文原文（含格式化模板，%s/%d 等占位符两侧文案原样对应）。
# ---------------------------------------------------------------------------
_ZH2EN = {
    # ---- 面板骨架 ----
    "叠色浮雕": "ColorStack",
    "语言选择": "Language",
    "第 1 步 · 导入照片": "Step 1 · Import Photo",
    "第 2 步 · 参数设置": "Step 2 · Settings",
    # ---- v1.0.21：第 2 步 · 预处理（去边框）独立；原 2/3/4 步顺延为 3/4/5 ----
    "第 2 步 · 预处理（去边框）": "Step 2 · Preprocess (Crop Border)",
    # ---- v1.0.23：预处理并入抠图（只保留主体，背景不建模）----
    # ---- v1.0.24：删去边框两按钮，面板标题只留抠图 ----
    # ---- v1.0.26：第 2 步改名「图片预处理」----
    "第 2 步 · 图片预处理": "Step 2 · Image Preprocessing",
    "先在第 1 步载入照片，再来处理图片":
        "Load a photo in Step 1 first",
    "从左侧裁掉的比例（占原图宽度）。预览图框选写入，也可手动微调":
        "Fraction cut from the left edge (of the original width). Set by "
        "preview selection; you can also adjust it by hand",
    "自动抠图": "Auto Cut",
    "画笔修补": "Brush Fix",
    "清除抠图": "Clear Cut",
    "自动识别并去掉背景，只保留主体（之后可用画笔修补）":
        "Detect and remove the background, keeping only the subject "
        "(refine with Brush Fix)",
    "清除抠图蒙版，按整张图建模":
        "Clear the cutout mask and model the whole image",
    "在预览图上用画笔修补抠图：左键擦背景 / Shift+左键刷回主体":
        "Repair the cutout on the preview: left-drag erases background / "
        "Shift+left-drag restores the subject",
    "细": "Fine",
    "中": "Mid",
    "粗": "Thick",
    "缩放 %d%%": "Zoom %d%%",
    "滚轮缩放 · 右键拖动平移 · 1/2/3 换笔刷":
        "Wheel zoom · right-drag pan · 1/2/3 brush size",
    "左键拖动=擦掉背景 · Shift+左键=刷回主体 · 滚轮缩放 · 右键拖动平移 · 1/2/3 换笔刷 · 回车完成":
        "Left-drag = erase background · Shift+left-drag = restore subject · "
        "wheel = zoom · right-drag = pan · 1/2/3 = brush size · Enter to finish",
    "抠图生效：保留主体 %.0f%%（背景不建模）":
        "Cutout: %.0f%% kept (no bg)",
    "「画笔修补」里左键擦背景、Shift+左键刷回主体":
        "Brush Fix: erase; Shift restores",
    "自动抠图：只保留主体，背景不建模（异形板）":
        "Auto Cut: subject only (no bg)",
    "自动抠图失败": "Auto Cut Failed",
    "没找到可剥的纯色背景（保留 %.0f%%）；可用「画笔修补」手动擦掉背景":
        "No removable flat background found (%.0f%% kept); "
        "erase it manually with Brush Fix",
    "背景与主体颜色太接近，自动剥色会啃到主体，已停下（保留 %.0f%%）；可用「画笔修补」手动处理":
        "Background and subject colors are too close; auto peeling would "
        "eat into the subject, so it stopped (%.0f%% kept). "
        "Use Brush Fix to refine manually",
    "已抠图：剥掉 %d 层背景，保留主体 %.0f%%（预览里可画笔修补）":
        "Cutout done: removed %d background layer(s), kept %.0f%% of the "
        "subject (refine with Brush Fix in the preview)",
    "已清除抠图：恢复整张图建模":
        "Cutout cleared: modeling the whole image again",
    "画笔修补失败": "Brush Fix Failed",
    "蒙版已就绪：点「画笔修补」可在预览图上涂抹（左键擦背景 / Shift+左键刷回）":
        "Mask ready: use Brush Fix to paint on the preview "
        "(left-drag erases background / Shift+left-drag restores the subject)",
    "画笔修补完成：保留主体 %.0f%%":
        "Brush fix done: %.0f%% of the subject kept",
    "抠图蒙版": "Cutout Mask",
    "主体蒙版数据（白=保留）。由「自动抠图」写入，可用画笔修补":
        "Subject mask data (white = keep). Written by Auto Cut; "
        "refine with Brush Fix",
    "蒙版宽": "Mask Width",
    "蒙版高": "Mask Height",
    "只保留主体（抠图）": "Keep Subject Only (Cutout)",
    "打开时生成异形板：蒙版外（背景）不建模，模型外轮廓就是主体轮廓":
        "When on, builds a shaped plate: outside the mask (background) is "
        "not modeled, so the outline is the subject outline",
    # ---- v1.0.32：主体勾线（自动抠图前的手动轮廓约束）----
    "主体勾线": "Subject Outline",
    "清除勾线": "Clear Outline",
    "手动勾画的主体轮廓数据（勾线内=主体）。由「主体勾线」写入，「自动抠图」按它约束剥色范围":
        "Hand-drawn subject outline data (inside = subject). Written by "
        "Subject Outline; Auto Cut peels only within it",
    "勾线宽": "Outline Width",
    "勾线高": "Outline Height",
    "已勾画主体轮廓": "Subject Outlined",
    "打开时「自动抠图」只保留勾线内的内容（勾线外一律判背景）":
        "When on, Auto Cut keeps only what is inside the outline "
        "(everything outside is treated as background)",
    "在预览图上逐点勾出主体轮廓（左键加顶点，回车或右键单击闭合）；「自动抠图」将只保留勾线内的内容，勾线外一律判背景":
        "Trace the subject outline on the preview point by point "
        "(left-click adds a vertex, Enter or right-click closes); Auto "
        "Cutout will keep only what is inside the outline",
    "清除手动勾画的主体轮廓，自动抠图恢复从图像四周剥色":
        "Clear the hand-drawn subject outline; Auto Cut returns to "
        "peeling from the image border",
    "请在 Blender 界面里点「主体勾线」，在预览图上勾画轮廓。":
        "Click Subject Outline in the Blender UI and trace the outline on "
        "the preview.",
    "左键=加顶点 · Backspace/Z=撤销 · 回车或右键单击=闭合保存 · Esc=放弃 · 滚轮缩放 · 右键拖动平移":
        "Left-click = add vertex · Backspace/Z = undo · Enter or right-click "
        "= close & save · Esc = cancel · wheel = zoom · right-drag = pan",
    "已勾 %d 个顶点（至少 %d 个后闭合）":
        "%d vertex(es) placed (need at least %d before closing)",
    "勾线至少需要 %d 个顶点，已取消":
        "An outline needs at least %d vertices; cancelled",
    "勾线区域太小，请勾住整个主体后再闭合":
        "Outlined area is too small; enclose the whole subject before closing",
    "勾线完成：主体轮廓占 %.0f%%；点「自动抠图」将只保留勾线内的内容":
        "Outline saved: %.0f%% of the image enclosed; click Auto Cut to "
        "keep only what is inside the outline",
    "已取消勾线（未保存）": "Outline cancelled (nothing saved)",
    "勾线保存失败：%s": "Failed to save the outline: %s",
    "已按勾线抠图：剥掉 %d 层背景，保留主体 %.0f%%（预览里可画笔修补）":
        "Cutout by outline: removed %d background layer(s), kept %.0f%% of "
        "the subject (refine with Brush Fix in the preview)",
    "勾线内没找到可剥的纯色背景（保留 %.0f%%）；勾线外已全部去除，可用「画笔修补」再修边":
        "No removable flat background inside the outline (%.0f%% kept); "
        "everything outside was removed — refine with Brush Fix",
    "已勾线：自动抠图将只保留勾线内的内容":
        "Outline on: keep inside only",
    "已清除勾线：自动抠图恢复常规剥色":
        "Outline cleared: Auto Cut returns to normal peeling",
    "暗色区域 = 勾线外，将被删除（勾漏了就补点）":
        "Shaded area = outside the outline and will be removed "
        "(add vertices if a part is missed)",
    "勾线外背景颜色不均匀，已按勾线原样保留（%.0f%%）；勾线内的残留背景可用「画笔修补」擦除":
        "Background outside the outline is uneven; kept the outline as drawn "
        "(%.0f%%) — erase leftover background with Brush Fix",
    "剥色会啃掉勾线内大半区域，已停下（保留 %.0f%%）；请确认勾线画在主体外围的背景上，可用「画笔修补」手动处理":
        "Peeling would remove most of the outlined area; stopped (%.0f%% "
        "kept) — check the outline is drawn on the background around the "
        "subject, or use Brush Fix",
    "第 3 步 · 参数设置": "Step 3 · Settings",
    "第 4 步 · 后期处理": "Step 4 · Post-Process",
    "第 5 步 · 导出": "Step 5 · Export",
    "参数与质量": "Parameters & Quality",
    "模型与尺寸": "Model & Size",
    "混色与配色": "Mixing & Colors",
    "配色与高度": "Colors & Height",
    # 【v1.16.1】"Post-Processing" 会被 Blender 自带 zh_HANS 词典二次翻译成
    # "后期处理"，改用惰性表述 "Post-Process"（探针实测不在词典里）。
    "后处理": "Post-Process",
    "第 3 步 · 后期处理": "Step 3 · Post-Process",
    "第 4 步 · 导出": "Step 4 · Export",
    # ---- v1.44.0 明信片浮雕（R54）----
    "明信片浮雕": "Postcard Relief",
    "正面叠色浮雕厚度 (mm)": "Front Relief Thickness (mm)",
    "反面凹刻深度 (mm)": "Back Engraving Depth (mm)",
    "反面图片": "Back Image",
    "反面图片文件": "Back Image File",
    "载入反面图片": "Load Back Image",
    "载入反面图片失败": "Failed to load back image",
    "请先选择一张图片文件。": "Choose an image file first.",
    "已载入反面图 %s": "Loaded back image %s",
    "已载入反面图片：%s（%d × %d）": "Loaded back image: %s (%d × %d)",
    "厚度（正反分开设）": "Thickness (front / back)",
    "正面叠色浮雕厚度": "Front relief thickness",
    "反面凹刻深度": "Back engraving depth",
    "⚠ 低于 %.2f mm 建不出来（柱顶要放 %d 片 0.1mm 色膜），实际会按 %.2f mm 建":
        "Below %.2f mm cannot be built (needs %d x 0.1 mm films on top); "
        "it will be built at %.2f mm",
    "反面图案": "Back Artwork",
    # ---- v1.45.2 反面图左右镜像（R58）----
    "反面图左右镜像": "Mirror Back Image",
    "左右镜像（中轴线翻转）": "Mirror left/right",
    "把反面图片绕竖直中轴线左右翻转后再凹刻。"
    "字是反的、或想和正面图案左右对称时打开":
        "Flips the back image about its vertical center axis before engraving. "
        "Use it when the text comes out mirrored or you want the back to "
        "mirror the front",
    "未选：反面是平的（只打背板，不刻图案）":
        "Not set: back stays flat\n"
        "(plate only, no engraving)",
    "红色": "Red",
    "蓝色": "Blue",
    "明信片浮雕：正面叠色浮雕（明暗→起伏、柱顶混色），反面单色凹刻":
        "Relief postcard: stacked relief\n"
        "on the front, single-color\n"
        "engraved back",
    # ---- v1.23.0 新参数 ----
    "模型精细度": "Model Detail",
    "混色色组": "Color Group",
    # ---- v1.25.0 打印代价 ----
    "上一版用料：模型 %.1f g ＋ 换色擦料约 %.0f g ＝ 约 %.0f g":
        "Last build: model %.1f g + ~%.0f g flush = ~%.0f g",
    "参考打印时间约 %.1f 小时（0.1mm 层高、常规速度）":
        "Est. print time ~%.1f h (0.1 mm layers, normal speed)",
    "参考打印时间约 %d 分钟（0.1mm 层高、常规速度）":
        "Est. print time ~%d min (0.1 mm layers, normal speed)",
    "%.1f cm³ · 面数 %s · 换色 %d 次":
        "%.1f cm³ · %s triangles · %d color changes",
    # ---- v1.25.0 颜色还原度 ----
    "   整体：%s（ΔE 中位 %.1f）": "   Overall: %s (median ΔE %.1f)",
    "   暗部（占画面 %.0f%%）：%s（ΔE 中位 %.1f）":
        "   Dark areas (%.0f%% of frame): %s (median ΔE %.1f)",
    "   暗部偏色是四色叠色的物理上限：四卷料叠到底也到不了纯黑，深色会偏紫。":
        "   Dark color shift is a physical limit of 4-color stacking: four "
        "spools never reach pure black; dark areas turn purple.",
    "   要更深的黑得加黑色耗材（8色MAX 组），但那一组还没有实拍标定数据。":
        "   Deeper blacks need a black spool (8-color MAX group), which has "
        "no physical calibration yet.",
    "很像": "very close",
    "接近，细看有差": "close; differs on close look",
    "一眼能看出不同": "clearly different at a glance",
    "明显不像": "far off",
    "上一版模型的耗材重量（按实心体积 × 1.24 g/cm³ 算，不含擦料塔）":
        "Filament weight of the last build (solid volume × 1.24 g/cm³, "
        "excludes prime tower)",
    "上一版模型的三角面数（越多切片越慢）":
        "Triangle count of the last build (more = slower slicing)",
    "上一版模型预计的换色次数（每次换色要擦料，约多花 1 分钟）":
        "Estimated color changes of the last build (each flush costs ~1 min)",
    "上一版模型的实体体积": "Solid volume of the last build",
    "全色平板": "Full-color Flat",
    "双面平板": "Dual-sided Flat",
    "单面平板": "Single-sided Flat",
    "单面平板：正面叠 %d 层彩膜，下面是 0.40mm 白底板（正好 4 层白），反面纯白":
        "Single-sided stack: %d colour films on the front, a 0.40mm white "
        "base (exactly four white layers) underneath, plain white back",
    "层数固定，不用你算；每格只叠一种组合，不撒彩点":
        "Layer count is fixed; one stack\n"
        "per cell, no colour speckles",
    "青色": "Cyan",
    "红色": "Red",
    "绿色": "Green",
    "蓝色": "Blue",
    "黑色": "Black",
    "CMYK 四色": "CMYK (4)",
    "RYBW 四色": "RYBW (4)",
    "CMYWGK 六色": "CMYWGK (6)",
    "8 色 MAX": "8-color MAX",
    "⚠ 运行的仍是旧版 v%s！": "⚠ Still running old v%s!",
    "请完全退出并重启 Blender，新版本才生效":
        "Please fully quit and restart\n"
        "Blender to apply the new version",

    # ---- 第 1 步 ----
    "当前：%s（%d × %d）": "Current: %s (%d × %d)",
    "当前：%s": "Current: %s",
    "尚未选择图片": "No image selected",
    "载入图片": "Load Image",

    # ---- 参数与质量 ----
    "颜色所见即所得：预览就是实物，不做混色推算":
        "What you see is what prints:\n"
        "no color-mixing model involved",
    "颜色来源": "Color Source",
    "底板色": "Base Color",
    "分析色块与全色域": "Analyze Blocks & Gamut",
    "顶面全平（等高），一个色块就是一块材质区域":
        "Flat top (uniform height): one\n"
        "block = one material region",
    "预览图上的颜色就是实物会打出来的颜色":
        "Preview colors are exactly what\n"
        "will print",
    "色块数 = 耗材卷数 = 换色次数量级":
        "Color blocks = spools ≈\n"
        "number of filament changes",
    "尚未生成": "Nothing generated yet",
    "分辨率越高，细节越高；生成模型时耗费更多的时间和系统内存":
        "Higher resolution means finer detail, but generation takes more time "
        "and system memory",
    "最近邻：细线/纯色块保得住，照片会有边缘毛刺":
        "Nearest: keeps thin lines / solid\n"
        "blocks; photos get edge jaggies",
    "面积平均：一格取整块平均，接近人眼观感":
        "Area average: per-cell mean,\n"
        "close to what the eye sees",
    "0.2 喷嘴": "0.2 Nozzle",
    "0.4 喷嘴": "0.4 Nozzle",
    "质量等级": "Quality Level",
    "混色模型": "Color Model",
    # ---- v1.30.0 上色方式 ----
    "上色方式": "Color Placement",
    "网点混色": "Halftone dithering",
    # ---- v1.31.0 色块大小（三档真正分开）----
    "\n已切到「打出来的颜色」显示：视口里就是成品顶面的颜色"
    "（视图变换 Standard）。要回到按耗材分色的视图，"
    "把 3D 视图右上角的着色方式改回 Material。":
        "\nSwitched the viewport to the printed colour (view transform "
        "Standard). To go back to the per-filament colour view, set the 3D "
        "view shading back to Material.",
    # ---- v1.33.0 细缝（防两色之间的空隙） ----
    "细缝处理：窄于 %.2fmm 的色条已并给相邻颜色（共 %d 格）。":
        "Thin strips: colour bands thinner than %.2f mm were merged into "
        "the neighbouring colour (%d cells).",
    "细缝：窄于 %.2fmm（%d 格）的色条已并给邻区 %d 格 —— 再窄切片器印不出来，"
    "会在两色之间留空隙":
        "Thin strips: bands under %.2f mm (%d cells) merged into neighbours "
        "(%d cells) - anything thinner prints as a void between two colours",
    # ---- v1.34.0 色点（一条挤出线宽） ----
    "提示：色点已补到「一条挤出线宽」%.2fmm；再想更细只能放大模型或换 0.2 喷嘴"
    "（%.2fmm 线）。":
        "Note: colour dots were padded to one extrusion line (%.2f mm); for "
        "finer detail enlarge the model or switch to a 0.2 mm nozzle (%.2f mm line).",
    "整块上色：一块区域只叠一种颜色，不撒碎点":
        "Solid blocks: one stack per\n"
        "region, no speckle",
    # ---- v1.32.0 竖墙颜色 / 挂绳孔自检 ----
    "侧面跟着自己的颜色": "Sides take their own colour",
    "浮雕起伏的侧面（高低落差那一面）用这块图案自己的颜色，"
    "而不是底板白。关掉的话落差大的地方会露出白色竖条、"
    "细的彩色线条会发白；代价是每一层都要换 2~4 次料，"
    "耗材和打印时间都会增加":
        "Paint the vertical faces of the relief (the height steps) with each "
        "area's own colour instead of the white base. Turning it off leaves "
        "white vertical stripes at big steps and washes out thin coloured "
        "lines; it saves 2-4 filament changes per layer, so less material "
        "and time.",
    "竖墙用图案自己的颜色（落差处不再露白）":
        "Vertical faces use their own\n"
        "colour (no white at the steps)",
    "代价：每层可能换 2~4 次料，耗材与时间会增加":
        "Cost: 2-4 filament changes per\n"
        "layer — more material and time",
    "竖墙用底板白：省料，但落差处会露白条":
        "Vertical faces stay white:\n"
        "cheaper, but steps show stripes",
    "✓ 挂绳孔已贯通（射线穿过孔心无阻挡）":
        "Lanyard hole is through (a ray passes the centre unobstructed)",
    "⚠ 挂绳孔可能被堵：射线穿过孔心时打到了实体":
        "Lanyard hole may be blocked: a ray through the centre hit solid",
    "网点混色：相邻点交错叠色，近看是密集色点":
        "Halftone mixing: adjacent pixels\n"
        "differ; dense dots up close",
    "同一片区域里的颜色怎么落到点上：\n"
    "整块上色 = 一块区域只叠一种颜色，边界清楚、不撒碎点；"
    "近看是干净的色块，最接近实拍的干净观感。推荐。\n"
    "网点混色 = 相邻点用不同叠法交错排列，远看混出新颜色；"
    "近看是密密麻麻的色点，0.4mm 喷嘴会把色点边缘糊在一起，"
    "实测容易发脏、发彩噪。\n"
    "「全色平板」不用混色，本项对它无效":
        "How colours land on pixels:\n"
        "Solid blocks = one stack per region: crisp edges, no speckle, fewer "
        "colour changes, faster print. Recommended.\n"
        "Halftone = neighbouring pixels alternate stacks to fake in-between "
        "colours; grainy up close, and a 0.4 mm nozzle smears the dots.\n"
        "Ignored by Full-color Flat mode.",
    "关闭": "off",
    "去孤立点": "Despeckle",
    "目标色聚成 %d 簇后再投影（抖动照旧）":
        "Targets clustered into %d clusters before projection (dither unchanged)",

    # ---- 配色与高度 ----
    "自动挑选": "Auto pick",
    "说明：": "Notes:",

    # ---- 后处理 ----
    "挂绳孔": "Lanyard Hole",
    "无": "None",
    "外置挂绳孔": "External Lanyard Hole",
    "内置挂绳孔": "Internal Lanyard Hole",
    "外置：圆环凸出在模型顶边外，与模型融合成一体":
        "External: the ring protrudes beyond the top edge, fused with the model",
    "内置：在模型内打通一个竖直圆孔":
        "Internal: a vertical through-hole drilled inside the model",
    # ---- 第 3 步 ----
    "生成与导出": "Generate & Export",
    "生成模型": "Generate Model",
    "导出可打印文件": "Export Printable Files",
    "查看模型质量报告": "Quality Report",
    "一键生成并导出": "Generate & Export in One Click",
    "导出设置": "Export Settings",
    "分析图片配色": "Analyze Palette",
    "清除所有生成结果": "Clear Generated Objects",
    "生成结果": "Generation Result",

    # ---- 算子：载入图片 / 分析 ----
    "载入图片失败": "Load Image Failed",
    "请先选择一张图片文件。": "Select an image file first.",
    "已载入图片：%s（%d × %d）": "Loaded image: %s (%d × %d)",
    "已载入 %s": "Loaded %s",
    "分析配色": "Palette Analysis",
    "分析配色失败": "Palette Analysis Failed",
    "请先指定一张图片。": "Select an image first.",
    "配色分析（%s 等级）": "Palette analysis (%s level)",
    "各色用量占比（仅供参考，选色不按用量）：":
        "Per-color coverage (reference only; selection is not by coverage):",
    "   %s：%.1f%%": "   %s: %.1f%%",
    "实际使用：%s（%d 种）": "Actually used: %s (%d colors)",
    "可用色上限：%d 种（三档都是 4 色）":
        "Palette cap: %d colors (all levels: 4)",
    "混色档位：%s": "Mixing granularity: %s",
    "连续（最准）": "Continuous (most accurate)",
    "1/%.0f（色相接近就并档，少换色）":
        "1/%.0f (near hues merge, fewer changes)",
    "色相覆盖估算：%.0f%%": "Estimated hue coverage: %.0f%%",
    "配色分析完成：使用 %s 共 %d 种颜色。":
        "Palette analysis done: using %s (%d colors).",

    # ---- 算子：生成 ----
    "生成失败": "Generation Failed",
    "请先指定一张图片（可在上方选择或点“载入图片”）。":
        "Select an image first (choose above or click \"Load Image\").",
    "已生成：%s｜网格 %d×%d｜顶点 %d｜面 %d｜用时 %.2f 秒":
        "Generated: %s | grid %d×%d | verts %d | faces %d | %.2f s",
    "边界边 %d": "boundary edges %d",
    "非流形边 %d": "non-manifold edges %d",
    "零面积面 %d": "zero-area faces %d",
    "⚠ 网格存在缺陷：": "⚠ Mesh defects:",
    "\n建议降低采样精度或调整叠色层厚度后重试。":
        "\nTry lowering resolution or adjusting the layer thickness.",
    # v1.32.0（R39）：同材质台阶对角相碰（pinch）的说明 —— 不是缺陷
    "\n说明：另有 %d 条棱属于「同色台阶斜对角相碰」，不产生孔洞、"
    "每色壳仍封闭，切片不受影响。":
        "\nNote: %d more edges are same-color step corners meeting diagonally;"
        " they create no holes, every color shell stays closed, and slicing is"
        " unaffected.",
    "✓ 网格检查通过：水密、无边界边、无非流形边、无零面积面。":
        "✓ Mesh checks passed: watertight, no boundary / non-manifold /"
        " zero-area faces.",
    "采样方式：最近邻（线稿 / 像素画适用）":
        "Sampling: nearest (line art / pixel art)",

    # ---- 算子：导出 ----
    "导出": "Export",
    "还没有生成模型，请先点击“生成模型”。":
        "No generated model yet; click \"Generate Model\" first.",
    "无法创建导出目录：\n%s\n%s": "Cannot create export dir:\n%s\n%s",
    "请至少勾选一种导出格式（3MF 或 OBJ）。":
        "Pick at least one export format (3MF or OBJ).",
    "导出失败": "Export Failed",
    "   顶点 %d / 三角面 %d": "   verts %d / triangles %d",
    "⚠ %s 文件大小为 0，请检查。": "⚠ %s file is 0 bytes; please check.",
    "导出完成：%d 个文件 → %s": "Export done: %d file(s) → %s",
    "导出完成": "Export Complete",

    # ---- 算子：预览 / 报告 / 清除 / 对齐 ----
    "生成配色预览图": "Preview Colors",
    "预览": "Preview",
    "预览失败": "Preview Failed",
    "已生成预览图：%s（可在图像编辑器里查看）":
        "Preview ready: %s (see the Image Editor)",
    "质量报告": "Quality Report",
    "还没有生成模型。": "No generated model yet.",
    "模型质量报告": "Model Quality Report",
    "模型：%s": "Model: %s",
    "生成模式：%s": "Mode: %s",
    "质量等级：%s": "Quality: %s",
    "参与配色：%s": "Palette: %s",
    "底色：%s": "Base color: %s",
    "共用底带：%.2f mm": "Shared base band: %.2f mm",
    "采样网格：%d × %d": "Sampling grid: %d × %d",
    "外形尺寸：%.2f × %.2f mm": "Size: %.2f × %.2f mm",
    "当前网格：顶点 %d / 面 %d": "Mesh now: %d verts / %d faces",
    "换色代价：": "Color-change cost:",
    "   预计换色次数：%s 次": "   Estimated color changes: %s",
    "   单层最多用色：%s 种": "   Max colors per layer: %s",
    "几何检查：": "Geometry checks:",
    "   边界边（应为 0）：%s": "   Boundary edges (want 0): %s",
    "   非流形边（应为 0）：%s": "   Non-manifold edges (want 0): %s",
    "   零面积面（应为 0）：%s": "   Zero-area faces (want 0): %s",
    "色带切换高度（色带叠色模式在切片软件里按这些 Z 值换料）：":
        "Band change heights (for band mode, change filament at these Z in"
        " the slicer):",
    "   第 %d 次换色：%.2f mm": "   Change #%d: %.2f mm",
    "   （无）": "   (none)",
    "已清除 %d 个生成对象。": "Removed %d generated object(s).",
    "采样精度已是 %d，柱宽 %.2f mm —— 已按 %s 喷嘴对齐。":
        "Resolution already %d, pillar %.2f mm — aligned to %s nozzle.",
    "采样精度 %d → %d：柱宽 %.3f → %.2f mm"
    "（%s 喷嘴挤出线宽按 %.2f mm 计）。"
    "现在每个色点都是一条走得出的挤出线。":
        "Resolution %d → %d: pillar %.3f → %.2f mm"
        " (%s-nozzle line width = %.2f mm). Every color dot is now a"
        " printable extrusion line.",
    "%s 喷嘴对齐": "%s Nozzle Alignment",

    # ---- 枚举项名称 ----
    "分层浮雕": "Layered Relief",
    "平整色块板": "Flat Color Blocks",
    "双面叠色": "Dual-Side Card",
    "极致": "Ultimate",
    "均衡": "Balanced",
    "像素": "Pixel",
    "纯亮度": "Luminance Only",
    "面积平均（照片）": "Area Average (photos)",
    "最近邻（线稿 / 像素画）": "Nearest (line art / pixel art)",
    "有序方格": "Ordered Bayer",
    "白色": "White",
    "天蓝": "Cyan",
    "品红": "Magenta",
    "黄色": "Yellow",
    "生成模式": "Mode",
    "喷嘴档位": "Nozzle Preset",
    "采样方式": "Sampling",
    "底色": "Base Color",
    "配色与高度方式": "Color & Height Mode",
    "锚点模式": "Anchor Mode",
    "简体中文 / Chinese": "简体中文 / Chinese",
    "English / 英语": "English / 英语",
    "不添加挂绳孔": "No lanyard hole",

    # ---- 属性名（面板标签 / RNA 名）----
    "采样精度": "Resolution",
    "最长边尺寸 (mm)": "Longest Side (mm)",
    "叠色层数": "Layers per Side",
    "色块数": "Color Blocks",
    "每面层数": "Layers per Side",
    "质量等级": "Quality Level",
    "颜色量化": "Color Quantization",
    "去孤立点": "Despeckle",
    "明暗层次": "Brightness Levels",
    "对比度": "Contrast",
    "锚点模式": "Anchor Mode",
    "导出 3MF": "Export 3MF",
    "导出 OBJ": "Export OBJ",
    "OBJ 写入材质": "OBJ Write Materials",
    # ---- v1.38.0 拓竹模式 ----
    "拓竹模式": "Bambu Mode",
    "✓ 已启用：按颜色拆部件，拓竹打开即带耗材与参数":
        "On: split by color; Bambu Studio\n"
        "opens with filaments and settings",
    "已关闭：只输出几何与颜色，不调耗材、不调切片参数":
        "Off: geometry and colors only —\n"
        "no filament or slicer settings",
    "耗材槽顺序：%s": "Filament slot order: %s",
    "层高": "Layer Height",
    "墙层数": "Wall Loops",
    "擦料塔": "Prime Tower",
    "切片器会用它自己的预设；多色需你自己分配耗材":
        "The slicer uses its own presets;\n"
        "assign filaments yourself",
    # v1.0.15：墙层数旋钮删除，报告不再提"墙 N 圈"
    "拓竹模式：开 — %d 个颜色部件，每个绑一个耗材槽；"
    "层高 %s mm 等固定参数已写入；墙圈数用切片器预设":
        "Bambu Mode: on — %d color parts, one filament slot each; "
        "layer height %s mm and other fixed settings written; "
        "wall loops come from your slicer preset",
    "拓竹模式：关 — 只输出几何与颜色，不写耗材分配、不写切片参数":
        "Bambu Mode: off — geometry and colors only, no filament or settings",
    "⚠ 导出目录含中文：拓竹导入这个 OBJ 可能闪退。"
    "OBJ 的颜色存在同名 .mtl 里，要带颜色就换成英文"
    "目录；或者直接用 3MF（不受影响）。":
        "⚠ The export folder has non-ASCII characters: Bambu Studio may crash "
        "importing this OBJ. Its colors live in the matching .mtl — use an "
        "English folder to keep them, or export 3MF instead (unaffected).",
    "⚠ 拓竹模式已关闭：3MF 里没有耗材槽分配，切片器会按单色处理，"
    "多色需要你自己配。":
        "⚠ Bambu Mode is off: the 3MF has no filament assignment, so the slicer "
        "treats it as single-color. Assign filaments manually.",
    # v1.48.0 / R65：中文侧原写作 "15%%"、英文侧 "15%"，占位符口径不一致 ——
    # 若哪天这条被当成 %-格式串使用，英文侧会抛 "unsupported format character"。
    # 这条当前没有任何引用（纯文案），统一成不带转义的 "15%"。
    "图片": "Image",
    "图片文件": "Image File",
    "生成挂绳孔": "Add Lanyard Hole",

    # ---- 属性悬停说明（description）----
    "切换整个插件界面的显示语言": "Switch the entire add-on interface language",
    "选择一张已载入 Blender 的图片作为输入": "Pick an already-loaded Blender image as input",
    "从磁盘载入图片": "Load an image from disk",
    "模型最长边的实际打印尺寸，另一边按图片比例自动换算":
        "Actual print size of the longest side; the other side is derived from "
        "the image aspect ratio",
    "当前切片用的喷嘴孔径。只影响「对齐喷嘴」的目标柱宽与面板的柱宽提醒，"
    "不参与建模；换喷嘴后点一下对应按钮即可":
        "Nozzle bore used for slicing. Only affects the target pillar width of "
        "'Align Nozzle' and the panel's pillar-width hint; does not affect "
        "modeling. Click the matching button after changing nozzle",
    "一次设定色彩还原与换色次数的整体取舍。\n"
    "极致 = 优先色彩还原；均衡 = 两者兼顾；像素 = 优先减少换色":
        "One setting for the trade-off between color fidelity and color changes.\n"
        "Ultimate = fidelity first; Balanced = both; Pixel = fewest changes",
    "一个格子怎么代表它盖住的那块源像素\n"
    "面积平均 = 取整块平均，接近人眼在观看距离上的空间积分，照片/插画用这个\n"
    "最近邻 = 取格心那一个源像素，不抗锯齿。线稿、像素画用这个："
    "面积平均会把 1 像素宽的细线冲淡到几乎全白，最近邻能把原色保住":
        "How one cell represents the source pixels it covers\n"
        "Area Average = mean of the whole block, close to what the eye integrates "
        "at viewing distance — use for photos/illustrations\n"
        "Nearest = takes the single center source pixel, no anti-alias. Use for "
        "line art / pixel art: Area Average washes a 1px line to near-white, "
        "Nearest keeps the original color",
    "统计图片的色相分布，在允许的颜色里自动挑出还原最好的一套。"
    "关闭后严格按下面勾选的颜色使用":
        "Analyze the image's hue distribution and auto-pick the best-restoring "
        "set among allowed colors. Off = strictly use the colors ticked below",
    "在照片顶部居中加一个挂绳孔。外置 = 圆环凸出在模型顶边外并融合成一体，"
    "环底与浮雕底面齐平；内置 = 在模型内打通一个竖直圆孔。"
    "内孔 / 外环 / 厚度可在下方微调":
        "Add a lanyard hole centered at the photo top. External = a ring "
        "protruding past the top edge, fused into the model, with the ring "
        "bottom flush with the relief base; Internal = a vertical through-hole "
        "drilled inside. Inner/Outer/Thickness可调 below",
    "3MF / OBJ 的保存位置。留空则导出时落到 D 盘「AI项目文件夹\\叠色浮雕」并自动创建":
        "Where 3MF / OBJ are saved. If left empty, export falls back to "
        "D:\\AI项目文件夹\\叠色浮雕 (auto-created)",
    "导出文件的基础名（不含扩展名）。留空则使用默认名":
        "Base filename for exports (no extension). Uses the default name if empty",

    # ---- 枚举项说明（下拉项悬停）----
    "挤出线宽按 %.2f mm 计，面板柱宽提醒也用这一档":
        "Extrusion width counted as %.2f mm; the panel's pillar-width hint uses "
        "this tier too",
    "源图分辨率通常远高于柱子数，一格盖住几十个像素；取整块平均就是"
    "「这一小块整体看上去的颜色」。线稿上会抹掉细线":
        "Source resolution is usually far above pillar count; one cell covers "
        "dozens of pixels; block mean = the color this patch looks like overall. "
        "Washes out thin lines on line art",
    "只取格心那一个源像素，不做抗锯齿 —— 细线和纯色块不会被冲淡。"
    "照片用它会出现边缘毛刺（逐格随机偏色）":
        "Takes only the center source pixel, no anti-alias — thin lines and solid "
        "blocks stay crisp. On photos it gives edge jaggies (per-cell random tint)",

    # ---- 后处理 / 导出 说明文字（删除块但保留中性标签）----
    "外置：圆环凸出在模型顶边外，与模型融合成一体":
        "External: ring protrudes past the top edge, fused with the model",
    "内置：在模型内打通一个竖直圆孔": "Internal: a vertical through-hole inside",

    # ---- 挂绳孔参数名 / 说明（新增）----
    "内孔半径 (mm)": "Inner Radius (mm)",
    "外环半径 (mm)": "Outer Radius (mm)",
    "挂绳孔厚度 (mm)": "Hole Thickness (mm)",
    "挂绳孔的内孔半径。外置=圆孔内缘、内置=圆孔半径":
        "Lanyard inner radius. External = ring inner edge; Internal = bore radius",
    "挂绳孔的外环半径（外置圆环的外缘；内置时作孔心到顶边的距离基准）":
        "Lanyard outer radius (external ring outer edge; internal uses it as the "
        "hole-center-to-top-edge distance base)",
    "挂绳孔轴向厚度（仅外置生效：外置圆环的高度；内置孔始终贯通）。"
    "0 或大于模型厚度则取模型厚度":
        "Lanyard axial thickness (external ring height only; internal is always "
        "through). 0 or larger than model thickness → use model thickness",

    # ---- 属性名（面板标签 / RNA 名，v1.16.0 补齐）----
    "自动挑选颜色": "Auto Pick Colors",
    "文件名": "Filename",
    "导出目录": "Export Directory",
    "共用底带": "Shared Base Band",
    "配色预览图": "Palette Preview",
    "配色分析": "Palette Analysis",
    "叠色浮雕工坊": "ColorStack Relief",

    # ---- 长描述（v1.16.0 补齐）----
    # ⚠ v1.22.0 顺手清了一处**重复键**：「叠色层数。…」这条在"参数与质量"段
    # 与本段各写了一份，内容逐字相同。Python 字典字面量后者覆盖前者 ——
    # 只改一处等于没改（改完界面还是旧译文）。这里保留上面那一份，删掉本段副本。
    "按当前配色估算出的呈现色对照图": "Preview of the rendered colors under the current palette",

    # ---- 新增算子：挂绳孔生成功能键（v1.16.0）----
    "在已生成的模型上直接添加挂绳孔（使用下方设置的半径与厚度）":
        "Add the lanyard hole directly to the already-generated model (using the "
        "radii and thickness set below)",
    "请先在「后处理」选择挂绳孔类型（外置 / 内置）":
        "Select a lanyard hole type (External / Internal) under Post-Processing first",
    "挂绳孔添加成功（内孔 %.1fmm ／ 外环 %.1fmm）":
        "Lanyard hole added (inner %.1fmm / outer %.1fmm)",

    # ---- 平整色块板（v1.22.0）：属性长描述 ----

    # ---- 平整色块板（v1.22.0）：色块与全色域分析 ----
    "色块分析（平整色块板）": "Block Analysis (Flat Color Blocks)",
    "需要耗材：%d 卷彩色 + 1 卷底板色（%s）":
        "Spools needed: %d colored + 1 base (%s)",
    "换色次数约 %d 次（每层按色块数走一遍）":
        "≈ %d filament changes (each layer walks all blocks once)",
    "色号清单（按用量从多到少，照此装槽即可）：":
        "Color list (by usage, load your AMS in this order):",
    "最小色块 %.1f mm（判据 %d 格）｜已合并 %d 格":
        "Min block %.1f mm (criterion %d cells) | %d cells merged",
    "全色域分析（照片原色 vs %d 色还原）：":
        "Full-gamut analysis (photo colors vs %d-color reconstruction):",
    "   色差 ΔE：中位 %.2f ｜ p90 %.2f ｜ 最大 %.2f":
        "   ΔE: median %.2f | p90 %.2f | max %.2f",
    "   覆盖率：ΔE≤1 %.0f%% ｜ ≤2 %.0f%% ｜ ≤3 %.0f%% ｜ ≤5 %.0f%%":
        "   Coverage: ΔE≤1 %.0f%% | ≤2 %.0f%% | ≤3 %.0f%% | ≤5 %.0f%%",
    "   色彩构成：亮度中位 L*%.0f（p10 %.0f / p90 %.0f）":
        "   Composition: median L* %.0f (p10 %.0f / p90 %.0f)",
    "   彩度中位 %.1f ｜ 中性色（灰黑白）占 %.0f%%":
        "   Median chroma %.1f | neutral (gray/black/white) %.0f%%",
    "   量化：%d 种目标色 → %d 簇（平均损失 %.2f ΔE）":
        "   Quantization: %d target colors → %d clusters (mean loss %.2f ΔE)",
    "   主色调（色相分布前四）：%s":
        "   Dominant hues (top 4 bins): %s",
    "建议色块数：%d（再加色的覆盖率增益已 <0.5 个百分点）":
        "Suggested blocks: %d (further colors gain <0.5 pp coverage)",
    "色块分析完成：%d 个色块。": "Block analysis done: %d blocks.",
    "色块与全色域分析": "Blocks & Full-Gamut Analysis",
    "色块数：%d 个": "Color blocks: %d",
    "色号清单（按用量）：": "Color list (by usage):",
    "最小色块：%.1f mm ｜ 已合并 %d 格":
        "Min block: %.1f mm | %d cells merged",
    "全色域分析：ΔE 中位 %.2f / p90 %.2f / 最大 %.2f；覆盖 ΔE≤3 达 %.0f%%":
        "Full-gamut: ΔE median %.2f / p90 %.2f / max %.2f; ΔE≤3 coverage %.0f%%",
    "   （色块板的换色发生在同一层内，不按 Z 高度换料）":
        "   (Flat color blocks change filament within a layer, not by Z height)",

    # ---- v1.26.0（R32）：面板收缩 + 还原度改远看口径 ----
    "颜色还原度（远看，按 3×3 格取平均）：":
        "Color fidelity (viewed from a distance, 3×3 cells averaged):",
    "   近看每颗色点都有偏差，一臂距离看才是上面的效果":
        "   Up close every dot is slightly off; the value above is what you see "
        "at arm's length",

    # ---- v1.27.0（R34）：厚度改为自动 ----
    # ---- v1.0.6：双面卡改为每面固定 6 层 ----
    "双面平板：每面固定 6 层，两面同图，表面平整；白色可以叠在颜色外层，"
    "浅色更准":
        "Dual-side flat stack: 6 fixed\n"
        "layers per side, same image on\n"
        "both faces, perfectly flat; white\n"
        "can sit outside the color films\n"
        "for accurate pale tones",
    # ---- v1.0.13：颜色层总数 = 色膜 + 真起伏（用户口径）----
    "正面 %.2f（共 %d 层：色膜 %d 层 %.2f + 起伏 %d 层 %.2f，无白底板）＋ 反面白 %.2f（%d 层）｜ 整件 %.2f mm":
        "Front %.2f (%d layers: %d film %.2f + %d relief %.2f, no white base) "
        "+ back white %.2f (%d layers) | total %.2f mm",
    "⚠ 柱顶 %d 层色膜占 %.2f，画面实际只有 %.2f mm 落差（约 %d 层），接近平板":
        "Warning: %d color-film layers take %.2f; real relief is only "
        "%.2f mm (~%d layers), nearly flat",
    # ---- v1.29.0（R36）：色组描述只留用色 + 两个备注 ----
    "青 / 品红 / 黄 / 白（减色混合）":
        "Cyan / Magenta / Yellow / White (subtractive mixing)",
    "红 / 黄 / 蓝 / 白（视觉叠色）": "Red / Yellow / Blue / White (visual mixing)",
    "青 / 品红 / 黄 / 白 / 绿 / 黑": "Cyan / Magenta / Yellow / White / Green / Black",
    "青 / 品红 / 黄 / 白 / 红 / 绿 / 蓝（克莱因蓝 #002FA7）/ 黑":
        "C / M / Y / W / R / G / B (Klein blue #002FA7) / K",
    "叠色浮雕 / 双面平板用哪几卷耗材。\n"
    "CMYK = 青 / 品红 / 黄 / 白（减色混合）\n"
    "RYBW = 红 / 黄 / 蓝 / 白（视觉叠色）\n"
    "CMYWGK = 青 / 品红 / 黄 / 白 / 绿 / 黑\n"
    "8色MAX = 青 / 品红 / 黄 / 白 / 红 / 绿 / 蓝 / 黑":
        "Spools used by relief / two-sided card.\n"
        "CMYK = Cyan / Magenta / Yellow / White (subtractive mixing)\n"
        "RYBW = Red / Yellow / Blue / White (visual mixing)\n"
        "CMYWGK = C / M / Y / W / Green / Black\n"
        "8-color MAX = C / M / Y / W / R / G / B / K",
    # ---- v1.35.0（R42）：质量等级面板精简后的新文案 ----
    "%s ｜ %d 个色块 ｜ 小于 %.1fmm 的碎斑并入旁边":
        "%s | %d color blocks | specks under %.1f mm merged away",
    "色块数 ≈ 彩色耗材卷数；档位越高越像原图、越费料":
        "Block count ≈ color spools;\n"
        "higher levels look closer to the\n"
        "photo and use more material",
    "%s ｜ 换色约 %d 次 ｜ 平均色差 ΔE≈%.0f":
        "%s | about %d color changes | average ΔE≈%.0f",
    "整块上色：一块区域只叠一种颜色":
        "Solid blocks: one stack color per region",
    "整块上色：每 %d 格并一块；窄于 %.2fmm 的细线并入旁边":
        "Solid blocks: %d cells per block; lines under %.2f mm merge into the "
        "neighbouring color",
    "整块上色：每格一块；窄于 %.2fmm 的细线并入旁边":
        "Solid blocks: one cell per block; lines under %.2f mm merge into the "
        "neighbouring color",
    "网点混色：相邻点交错叠色，近看是颗粒":
        "Halftone mixing: adjacent dots\n"
        "alternate stacks; grainy up close",
    "图片最长边采成多少个格子 —— 格子越密细节越多，"
    "面数和生成时间按平方增长。\n"
    "但颜色能细到多少由喷嘴决定：0.4 喷嘴一条挤出线"
    "约 0.42mm（100mm 长边约 238 个色点），0.2 喷嘴"
    "约 0.22mm（约 454 个）。超过这个数只会让模型更重，"
    "画面不会更细。\n"
    "（它也不决定「用几卷耗材」—— 耗材卷数由质量等级"
    "和混色组决定）":
        "How many cells the long edge is sampled into — denser cells keep more "
        "detail, and face count grows with the square.\n"
        "How fine the colours can get is set by the nozzle: a 0.4 nozzle prints "
        "one extrusion line of about 0.42 mm (about 238 colour dots along "
        "100 mm), a 0.2 nozzle about 0.22 mm (about 454). Going past that only "
        "makes the model heavier, not sharper.\n"
        "(It does not decide how many spools you use — the quality level and "
        "colour group do.)",

    # ---- v1.0.14 分辨率档位 / 外框层数 / 删除的功能 ----
    "分辨率": "Resolution",
    "外框层数": "Rim layers",
    "混色模型：叠层混色（固定）": "Mixing model: stacked films (fixed)",
    "底板固定白色（与色膜分成两个对象，切片时可单独改色）":
        "Base is fixed white (separate\n"
        "object from the color films, so\n"
        "you can recolor it in the slicer)",
    # ---- v1.0.19（用户 2026-11-28）：「模型与尺寸」改成先参数后说明 ----
    "最长边 %.2f mm（设定 %.2f ＋ 外框 2×%.2f）":
        "Longest edge %.2f mm (set %.2f + rim 2×%.2f)",
    "最长边 %.2f mm": "Longest edge %.2f mm",
    " ｜ 长边约 %d 格 · 约 %s 个像素柱":
        " | about %d cells on the long edge · ≈ %s pixel columns",
    " ｜ 选图后显示预估像素柱":
        " | pick an image to see the estimated column count",
    "总厚 %.2f mm ｜ %s": "Total %.2f mm | %s",
    "叠色层 %.2f ＋ 底板 %.2f": "%.2f mm stacked layers + %.2f mm base",
    "叠色层 %.2f（两面各 %.2f）":
        "%.2f mm stacked layers (%.2f mm per face)",
    "叠色层 %.2f": "%.2f mm stacked layers",
    "正面 %.2f ＋ 反面白 %.2f": "front %.2f + white back %.2f",
    "正反两种厚度在上面分开设；反面图案另选一张图":
        "Set front and back thickness\n"
        "separately above; pick another\n"
        "image for the back pattern",
    # ---- v1.0.15（用户 2026-11-20）----
    "按色板：用标定板实拍反解的颜料参数":
        "Calibrated: pigment parameters\n"
        "back-solved from printed swatch",
    "按色板计算": "Calibrated",
    "按理论计算": "Theoretical",
    "整块上色": "Solid blocks",
    # ---- v1.0.17（用户 2026-11-22）：补齐 v1.0.14/15 改写后漏译的面板与悬停文案 ----
    '从磁盘载入明信片反面的图片': "Load the back-side image from disk",
    '全色平板：照片聚成 N 个色块，每块直接上色，顶面全平': "Full-color flat: the photo is\n"
        "clustered into N color blocks,\n"
        "each painted directly; flat top",
    '叠色浮雕：明暗变成高低起伏，顶面按颜色抖动混色': "Stacked relief: brightness becomes\n"
        "height, and the top surface mixes\n"
        "colors by dithering",
    '导出设置（3MF / OBJ）': "Export settings (3MF / OBJ)",
    '底板色：%s': "Base color: %s",
    '开启后：3MF 按颜色拆成独立部件，每个部件绑定一个耗材槽，并把下面的切片参数写进文件 —— 拓竹打开就能直接切片。\n关闭后：3MF 只带几何与颜色，不写耗材分配、不写切片参数，切片器完全用它自己的预设（多色需要你自己分配耗材）': "On: the 3MF is split into one part per color, each bound to a filament slot, with the slicer settings below written into the file — Bambu Studio can slice it right away.\nOff: the 3MF carries geometry and colors only — no filament assignment, no slicer settings; the slicer uses its own preset (you assign filaments yourself for multi-color)",
    '挂绳孔（默认放在模型上部）': "Lanyard hole (placed at the\n"
        "top of the model by default)",
    '按理论：直接用上面这几个颜色算，不做实测校正': "Theoretical: uses the colors\n"
        "above as-is, with no measured\n"
        "correction",
    '按色板计算：用打印出来的标定板实拍反解参数，跟手上这批耗材最接近（推荐）。\n按理论计算：完全按上面色组给定的颜色做理想减色叠加，不套用任何实拍修正 —— 换色组或改色值都能算，但与实物的偏差没有校正。': "Calibrated: back-solve the pigment parameters from photos of the printed swatch — closest to the filament you actually have.\nTheoretical: ideal subtractive stacking of the colors above with no measured correction — works for any color set or custom values, but is not calibrated against the real print.",
    '换了色组或改了色值也能算，但跟实物的偏差没有校正': "Works for any color set or\n"
        "custom values, but not calibrated\n"
        "against the real print",
    '明信片反面文字/图案刻下去的最大深度。越深摸起来越明显、侧光下越清楚；但每加深 0.1mm，整件就要多 0.1mm 背板，太深会让正面起伏变薄': "Maximum depth of the text/pattern engraved into the back. Deeper feels more pronounced and reads better in raking light; every extra 0.1 mm also adds 0.1 mm to the plate, and too deep leaves less room for the front relief",
    '明信片正面这一层的总厚（柱顶色膜 + 能上下起伏的层）。反面已经是白板，所以正面不再垫白底板。越厚起伏越大、画面越有立体感，也越费料和时间；1.2mm 只有色膜（平板），3mm 有 1.8mm 落差': "Total thickness of the front side (color films on the pillar tops plus the layers available for relief). The back is already a white plate, so the front needs no white under-layer. Thicker means deeper relief and more presence, at the cost of filament and time; 1.2 mm is films only (flat), 3 mm gives 1.8 mm of relief",
    '明信片浮雕的反面图案（文字/邮戳/二维码等）。越暗的地方刻得越深；留空则背面是平的': "Artwork for the back of the postcard relief (text / postmark / QR code). Darker areas are engraved deeper; leave it empty for a flat back",
    '模型四周的物理外框层数：每层 0.40mm。\n1 层 = 0.40mm，2 层 = 0.80mm，0 = 不加外框。\n成品最长边 = 最长边尺寸 + 2×层数×0.40mm。\n（这是模型外框，不是切片器里的墙圈数）': "Physical rim around the model, 0.40 mm per layer.\n1 layer = 0.40 mm, 2 layers = 0.80 mm, 0 = no rim.\nFinal longest edge = size + 2 × layers × 0.40 mm.\n(This is the model rim, not the slicer's wall loops)",
    '混色色组：%s，固定 %d 卷耗材': "Color set: %s, fixed %d spools",
    '画面自动聚成 N 个色块，每个色块用一卷对应颜色的耗材平打，不做混色推算': "The picture is clustered into N\n"
        "color blocks; each block is\n"
        "printed flat with one matching\n"
        "spool, no mixing involved",
    '碎色斑由质量档位里的「最小色块」自动合并': "Speckles are merged via\n"
        "\"Min block\" in the quality level",
    '色组由你选定：买了几卷什么色，就按那几卷算': "You pick the set: whatever spools you bought is what gets used",
    '计算依据': "Calculation basis",
    '这 %d 卷：%s': "These %d spools: %s",
    '这组要 %d 卷：%s': "This set needs %d spools: %s",
    # v1.0.17：两处此前漏翻译的运行时文案（异常消息 + 质量报告缺陷行）
    '图片没有有效像素（%d × %d），请重新载入图片。': "The image has no valid pixels (%d × %d). Please load it again.",
    '边界边 %d / 非流形边 %d / 零面积面 %d': "Boundary edges %d / non-manifold edges %d / zero-area faces %d",
    # v1.0.18：导出失败的两条兜底文案（MemoryError 的 str() 是空串）
    '未知错误（系统没有给出错误信息）':
        "Unknown error (the system gave no error message)",
    '内存不足，导出已中止（不会留下残缺文件）。\n'
    '请把「分辨率」调低 1~2 档后再试；模型不用重新生成，直接再点一次导出即可。':
        "Out of memory — export aborted (no partial file is left behind).\n"
        "Lower the resolution by 1-2 levels and try again. You do not need to "
        "regenerate the model, just export once more.",
    # ---- v1.0.20：照片去边框 ----
    "微调裁切": "Fine-tune crop",
    "左边裁切": "Trim left",
    "右边裁切": "Trim right",
    "上边裁切": "Trim top",
    "下边裁切": "Trim bottom",
    "从右侧裁掉的比例（占原图宽度）":
        "Fraction cut from the right edge (of the original width)",
    "从上方裁掉的比例（占原图高度）":
        "Fraction cut from the top edge (of the original height)",
    "从下方裁掉的比例（占原图高度）":
        "Fraction cut from the bottom edge (of the original height)",
    "显示四边裁切滑杆，手动修正自动判定的结果":
        "Show the four trim sliders to correct the automatic result",
    "去边框": "Trim border",
    "已裁 上%.1f%% 下%.1f%% 左%.1f%% 右%.1f%% ｜ 剩 %d × %d":
        "Trimmed T%.1f%% B%.1f%% L%.1f%% R%.1f%% | %d×%d",
    # ---- v1.0.21：预处理（去边框）预览图 + 预览图上框选裁切 ----
    "裁边预览图": "Trimmed Preview",
    "去边框后生成的裁边预览图（在图像编辑器里查看）":
        "Preview image after border trimming (view in the Image Editor)",
    "生成预览图": "Make Preview",
    "生成裁边后的照片预览图；在图像编辑器里拖动可框选保留区域、松开即裁切":
        "Generate a trimmed preview in the Image Editor; drag on it to pick "
        "the area to keep and release to trim",
    "预览图里拖动可框选保留区域，松开即裁切":
        "Drag a box; release crops",
    "生成预览图失败": "Preview Failed",
    "请先在第 1 步载入图片。": "Load an image in Step 1 first.",
    "已生成预览图：%s（在图像编辑器里查看）":
        "Preview ready: %s (see the Image Editor)",
    "拖动框选保留区域（松开即裁切）· 滚轮缩放 · 右键拖动平移 · 回车返回":
        "Drag to select the area to keep (release to trim) · wheel zoom · "
        "right-drag pan · Enter to return",
    " ｜ 可继续拖框 · 滚轮缩放 · 右键拖动平移 · 回车返回":
        " | Drag again to re-trim · wheel zoom · right-drag pan · "
        "Enter to return",
    # ---- v1.2.0：给定模型贴合（导入载体 / 嵌入齐平 / 外凸）----
    "给定模型贴合（可选）": "Host Model Fit (optional)",
    "贴合到给定模型": "Fit to Host Model",
    "打开后，生成时把叠色平板贴到导入的载体模型上，导出时载体一起输出":
        "When on, generation places the color stack plate onto the imported "
        "host model and export includes the host",
    "载体模型文件": "Host model file",
    "STL / OBJ 模型文件（平面模型：顶面须为水平平面）":
        "STL / OBJ model file (flat model: top face must be horizontal)",
    "嵌入（开槽齐平）": "Embed (flush slot)",
    "打开：在载体顶面开槽，叠色板嵌入后与顶面齐平；关闭：不开槽，叠色板直接凸出在顶面上":
        "On: cut a slot in the host top face so the plate sits flush. "
        "Off: no slot, the plate sits raised on the top face",
    "外凸（不开槽）": "Raised (no slot)",
    "照片中心 X 偏移 (mm)": "Photo center X offset (mm)",
    "照片区域中心相对载体顶面中心的 X 偏移":
        "X offset of the photo area center from the host top-face center",
    "照片中心 Y 偏移 (mm)": "Photo center Y offset (mm)",
    "照片区域中心相对载体顶面中心的 Y 偏移":
        "Y offset of the photo area center from the host top-face center",
    "载体信息": "Host info",
    "导入载体后显示的尺寸与顶面信息":
        "Size and top-face info shown after importing the host",
    "导入模型": "Import Model",
    "导入给定的平面模型（STL / OBJ）作为贴合载体":
        "Import a flat model (STL / OBJ) as the fit host",
    "清除模型": "Clear Model",
    "清除已导入的载体模型与贴合设置":
        "Clear the imported host model and fit settings",
    "导入模型失败": "Model Import Failed",
    "请选择模型文件。": "Please choose a model file.",
    "已导入载体：%s": "Host imported: %s",
    "已清除载体模型。": "Host model cleared.",
    "嵌入（开槽齐平，槽深 %.2f mm）": "Embedded (flush slot, %.2f mm deep)",
    "已贴合载体：%s｜板厚 %.2f mm｜顶面 Z=%.2f mm":
        "Fitted to host: %s | plate %.2f mm thick | top Z=%.2f mm",
    "照片大小沿用「模型与尺寸」的成品尺寸（含外框）":
        "Photo size follows Model & Size",
    # ---- v1.2.1：后处理形状切割（矩形 / 圆形 / 心形）----
    "矩形": "Rectangle",
    "圆形": "Circle",
    "心形": "Heart",
    "按矩形轮廓裁切模型": "Cut the model to a rectangular outline",
    "按圆形轮廓裁切模型": "Cut the model to a circular outline",
    "按心形轮廓裁切模型": "Cut the model to a heart outline",
    "形状": "Shape",
    "形状切割使用的轮廓：矩形 / 圆形 / 心形":
        "Outline used for the shape cut: rectangle / circle / heart",
    "形状中心 X (mm)": "Shape center X (mm)",
    "形状中心在模型坐标系里的 X（在模型上拖拽后写入）":
        "X of the shape center in model coordinates (written after dragging "
        "on the model)",
    "形状中心 Y (mm)": "Shape center Y (mm)",
    "形状中心在模型坐标系里的 Y（在模型上拖拽后写入）":
        "Y of the shape center in model coordinates (written after dragging "
        "on the model)",
    "形状宽 (mm)": "Shape width (mm)",
    "轮廓宽度（圆形 / 心形宽高相等；在模型上拖拽后写入）":
        "Outline width (circle / heart keep width == height; written after "
        "dragging on the model)",
    "形状高 (mm)": "Shape height (mm)",
    "轮廓高度（圆形 / 心形宽高相等；在模型上拖拽后写入）":
        "Outline height (circle / heart keep width == height; written after "
        "dragging on the model)",
    "形状切割": "Cut to Shape",
    "在已生成模型上拖拽调整矩形 / 圆形 / 心形大小并切割；切割后自动校验水密性与边框":
        "Drag on the generated model to resize a rectangle / circle / heart "
        "and cut; watertightness and border are validated afterwards",
    "当前模型已贴合给定载体：形状切割会与载体开槽形状不一致。请先清除载体，或关闭贴合后重新生成再切割":
        "This model is fitted to a host: a shape cut would not match the "
        "host slot. Clear the host, or turn off fitting and regenerate "
        "before cutting",
    "形状切割失败": "Shape Cut Failed",
    "形状切割失败：%s": "Shape cut failed: %s",
    "形状切割完成（%s %.1f × %.1f mm）":
        "Shape cut done (%s %.1f × %.1f mm)",
    "✓ 边框校验通过：切割轮廓闭合、侧壁整圈完整、厚度未变（%.2f mm）":
        "✓ Border check passed: closed outline, complete perimeter wall, "
        "unchanged thickness (%.2f mm)",
    "有 %d 个刀口面未能回填颜色，请检查模型":
        "%d cut faces could not be assigned a color; please check the model",
    "切割后外形：%.1f × %.1f mm｜中心 (%.1f, %.1f)":
        "Cut outline: %.1f × %.1f mm | center (%.1f, %.1f)",
    "形状切割（%s %.1f × %.1f mm）：左键拖动调整大小 · Shift+左键拖动移动 · 右键/回车应用 · Esc 取消":
        "Shape cut (%s %.1f × %.1f mm): left-drag to resize · Shift+left-drag "
        "to move · right-click/Enter to apply · Esc to cancel",
    "已取消形状切割（未改动模型）":
        "Shape cut cancelled (model unchanged)",
    "形状切割（矩形 / 圆形 / 心形）":
        "Shape Cut (rect / circle / heart)",
    "当前形状：%s %.1f × %.1f mm": "Shape: %s %.1f × %.1f mm",
    "形状大小只在生成的模型上拖拽调整":
        "Resize by dragging on the model",
    "在模型上拖拽调整并切割": "Drag on Model & Cut",
    "左键拖动调大小 · Shift+拖动移动 · 右键/回车切割":
        "Drag resize · Shift move · Enter cut",
    # ---- v1.2.2：贴合 / 形状切割的报错文案（核心模块经 i18n 抛出）----
    "STL 文件里没有三角面（可能是空文件或格式不受支持）":
        "STL file has no triangles (empty or unsupported format)",
    "OBJ 面索引越界：%s": "OBJ face index out of range: %s",
    "OBJ 文件里没有可用的顶点/面": "OBJ file has no usable vertices/faces",
    "只支持 STL / OBJ 模型文件（得到 %s）":
        "Only STL / OBJ model files are supported (got %s)",
    "无扩展名": "no extension",
    "载体网格为空": "Host mesh is empty",
    "载体顶面不是水平平面（当前只支持平面模型：顶面须为水平平面，如平板 / 方块）":
        "Host top is not horizontal (flat models only: the top face must "
        "be a horizontal plane, e.g. a slab or block)",
    "网格没有顶点": "Mesh has no vertices",
    "叠色板没有可用的网格": "Color plate has no usable mesh",
    "没有可贴合的叠色板对象": "No color plate object to fit",
    "未设置载体模型文件，或文件不存在：%s":
        "Host model file is not set or does not exist: %s",
    "（空）": "(blank)",
    "载体顶面不是水平平面（当前只支持平面模型）":
        "Host top is not horizontal (only flat models are supported)",
    "嵌入深度 %.2f mm 超过载体厚度 %.2f mm（需保留 %.2f mm 底壁）。请换更厚的载体，或改用「外凸（不开槽）」。":
        "Embed depth %.2f mm exceeds host thickness %.2f mm "
        "(need %.2f mm bottom wall). Use a thicker host or switch to "
        "Raised (no slot).",
    "照片区域超出载体顶面范围：板 %.1f×%.1f mm 放在顶面 (%.1f×%.1f mm) 内放不下（嵌入需要完整槽壁）。":
        "Photo area exceeds the host top face: plate %.1f×%.1f mm does "
        "not fit on top (%.1f×%.1f mm); embedding needs a full slot wall.",
    "载体 %.1f × %.1f × %.1f mm\n顶面 Z=%.2f mm｜%s":
        "Host %.1f × %.1f × %.1f mm\nTop Z=%.2f mm | %s",
    "顶面平整 ✓": "flat top ✓",
    "顶面不平整 ✗": "top not flat ✗",
    "未知形状：%s": "Unknown shape: %s",
    "形状尺寸必须大于 0": "Shape size must be greater than 0",
    "模型尺寸无效": "Invalid model size",
    "模型太小，无法做形状切割（至少 %.1f mm）":
        "Model too small for a shape cut (needs at least %.1f mm)",
    "模型网格为空": "Model mesh is empty",
    "请先生成模型": "Generate a model first",
    "切割校验未通过，已撤销切割：边界边 %d / 跨材质非流形 %d / 零面积面 %d；"
    "边框：包围盒%s、厚度%s、轮廓%s（内侧 %d/%d，外侧命中 %d/%d）":
        "Cut validation failed; cut reverted: boundary edges %d / "
        "cross-material non-manifold %d / zero-area faces %d; border: "
        "bbox %s, thickness %s, contour %s (inside %d/%d, outside hit %d/%d)",
}


def set_lang(lang):
    """设置当前语言（props.language 的 update 回调调用）。"""
    global LANG
    LANG = "en_US" if lang == "en_US" else LANG_DEFAULT


def t(s):
    """翻译一条文案：英文模式查表（查不到原样返回），中文模式原样返回。"""
    if LANG == "en_US":
        return _ZH2EN.get(s, s)
    return s


def t_desc(cn, en):
    """翻译一段同时带有中/英两版的说明（用于常量里已存好 en 的下拉项说明）。"""
    return en if LANG == "en_US" else cn


def retranslate_ui():
    """语言切换后重注册面板与算子，让注册期文案（bl_label / bl_category /
    bl_description）切换到目标语言。

    【必须经 bpy.app.timers 延迟调用】update 回调可能发生在 UI 交互过程中，
    直接改类注册表有崩溃风险；定时器回调在空闲态执行，安全。
    """
    from . import operators as _ops
    from . import panels as _panels
    from . import props as _props
    try:
        _panels.retranslate()
        _ops.retranslate()
        _props.retranslate()
    except Exception as e:  # noqa: BLE001 —— 界面刷新失败不影响数据
        print("[ColorStack Relief] retranslate failed: %s" % e)


def _ui_busy():
    """是否有模态算子在跑（文件选择对话框会把它调用的算子转成 modal）。"""
    import bpy
    try:
        wm = bpy.context.window_manager
        for win in wm.windows:
            for _op in win.modal_operators:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _retranslate_deferred():
    global _TIMER_PENDING
    # 【v1.16.1 崩溃护栏】文件选择对话框打开期间**绝对不能**重注册类：
    # 对话框把它调用的算子（如 cstack.load_image）挂在 window.modal_operators
    # 上，此时反注册/重注册会让对话框持有的算子类型悬空 —— 用户点"接受"时
    # Blender 野地址崩溃（2026-09-27 实机 crash log：EXCEPTION_ACCESS_VIOLATION
    # 于文件浏览器 Accept，前序操作 = 切语言）。忙时保持排队标记、0.5s 后重试。
    if _ui_busy():
        return 0.5
    _TIMER_PENDING["v"] = False
    retranslate_ui()
    return None


def request_retranslate():
    """排队一次延迟重注册（幂等：同一帧内只排一次）。"""
    import bpy
    if not _TIMER_PENDING["v"]:
        _TIMER_PENDING["v"] = True
        try:
            bpy.app.timers.register(_retranslate_deferred, first_interval=0.0)
        except Exception:
            _TIMER_PENDING["v"] = False
            retranslate_ui()
