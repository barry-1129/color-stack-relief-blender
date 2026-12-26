# 版本变更

当前版本 **v1.2.2**。更早版本不再在仓库中保留。

## v1.2.2（中英文文案与代码校准：系统词典回翻、窄栏截断、新模块报错未翻译）

### 问题（用户截图反馈：插件英文界面 + Blender 中文界面）

1. 第 2 步「生成预览图」按钮显示成中文「生成预览」：面板给 `operator(..., text=...)` 传了显式英文，但没带 `text_ctxt`，Blender 自带 zh_HANS 词典在 `Operator` 上下文把 `Generate Preview` 二次翻译回中文（实测同上下文还有 `Shape Cut → 形状切割`、`Clear Mask → 清除遮罩`）。
2. 窄侧栏里英文按钮 / 提示被截断：`Drag on the previ…ep; release to trim`、`Auto C…`、`Clear C…`。
3. v1.2.0 / v1.2.1 新增核心模块 `host_fit.py` / `shape_cut.py` 直接 `raise ValueError("中文…")`，`HF.summary()` 也直接输出中文，英文界面会露出中文报错与摘要。

### 修复

- `panels.py`：全部 109 处 `label / operator / prop` 的 `text=I.t(...)` 统一加 `text_ctxt=_TC`（`C.I18N_CONTEXT="cstack_ui"`），自定义上下文下 Blender 词典查不到，显式文本不再被回翻。
- `i18n.py`：
  - 三处算子标签改为不与系统词典碰撞的英文：`生成预览图 → Make Preview`、`形状切割 → Cut to Shape`、`清除抠图 → Clear Cut`（F3 搜索 / 界面按钮都不会再回翻成中文）。
  - 第 2 步按钮 / 提示压短：`Auto Cut`、`Brush Fix`、`Clear Cut`、`Drag a box; release crops`、`Outline on: keep inside only`、`Cutout: %.0f%% kept (no bg)`、`Auto Cut: subject only (no bg)`、`Brush Fix: erase; Shift restores`；裁切读数改为 `Trimmed T… B… L… R… | W×H`。
  - 其余 30+ 条面板长说明英文按短行加 `\n` 折行（`label` 不自动换行，只做中段省略），中文原文不变。
  - 新增 26 条贴合 / 形状切割报错与摘要译文；载体摘要拆成两行（`载体 … mm\n顶面 Z=…｜…`），不再被窄栏截断。
- `core/host_fit.py` / `core/shape_cut.py`：导入 `i18n`，所有用户可见的 `raise ValueError(...)` 与 `HF.summary()` 改经 `I.t(...)`。
- `README.md`：安装目录树补 `host_fit.py` / `shape_cut.py`，仓库表补 `samples/`（20mm 立方体样例 STL），版本号与示例安装包名同步 1.2.2。
- 探针同步：`t_probe_preprocess_v1021.py` 断言 `生成预览图 → Make Preview`；`t_probe_layout_v1019.py` 版本断言 1.2.2；`t_probe_blt_v161.py` 白名单覆盖 `(blank)` 等新值（`（空）→ (blank)` 避免 `(empty)` 碰撞）。
- 版本四处同步 1.2.2；打包 `叠色浮雕工坊_v1.2.2.zip`，归档轮换。

## v1.2.1（后处理形状切割：矩形 / 圆形 / 心形，拖拽调整并校验水密性与边框）

### 需求（用户 2026-12-26）

在后处理步骤中新增形状切割：① 形状有**矩形、圆形、心形**；② 所有形状**只能在生成的模型中拖拽调整大小**（面板不提供数值输入）；③ 切割后**校验水密性和边框**。

### 实现

- 新 `ColorStackRelief/core/shape_cut.py`：
  - 纯 2D 几何：三种轮廓逆时针、归一化到以 `(cx, cy)` 为中心的 `w × h` 包围盒（圆 96 段含四极值点、心形经典参数曲线归一化）；`clamp_shape` 把尺寸/中心钳制在模型 XY 包围盒内（最小 4mm，圆/心形强制宽=高）；`shape_from_pointer` 拖拽公式（矩形 `2|dx|/2|dy|`、圆 `2·hypot`、心形 `2·max`）。
  - `apply_shape_cut(obj, kind, cx, cy, w, h)` 对整件（主对象 + `cstack_part=="base"` 底板子对象）用拉伸贯穿棱柱做 `BOOLEAN(INTERSECT, MANIFOLD)`；刀口侧壁面按切前快照逐级半径（0.40 / 1.50 / 4.00 / 50.0 mm）回填原材质；`_clean_slivers` 清理布尔残留的 7.6e-6 级微片与共线三角片。
  - `validate_cut`：水密（边界边 0 / 跨材质非流形 0 / 零面积面 0）+ 边框（切后包围盒 == 轮廓包围盒 ±0.12mm、底面不变且顶面不超过原最高点、剩余厚度 ≥ 0.2mm、沿轮廓 64 点内外各偏 0.20mm 共 128 条竖直射线逐点校验命中）；失败整体回滚（恢复每个对象旧网格、删新网格）并抛 `ValueError`。
  - 已贴合给定载体的模型（`cstack_host_obj`）拒绝切割。
- `operators.py`：新算子 `CSTACK_OT_shape_cut`（`cstack.shape_cut`）—— 3D 视口 `invoke` 进入模态（左键拖动调大小、Shift+左键拖动平移、右键/回车应用、Esc 取消恢复原参数；橙色轮廓曲线 `show_in_front` 显示在模型上方）；非视口/后台走 `execute` 用已存参数直接切；无模型或贴合载体时拒绝并写状态文案；完成后回写 `shape_cut_*` 与详情（网格检查 / 边框校验 / 外形）。
- `props.py`：`shape_cut_kind`（矩形 / 圆形 / 心形）、`shape_cut_x / y / w / h`（进 `_PRESERVE_ATTRS`；尺寸属性不暴露在面板输入）。
- `panels.py`：第 4 步 · 后期处理面板新增形状切割区块（形状选择、只读「当前形状」或「形状大小只在生成的模型上拖拽调整」提示、执行按钮、操作提示）。
- `i18n.py`：新增 46 条中英译文（`I.t` 常量键 387，缺译 0、占位符不符 0）。
- `README.md` / `CHANGELOG.md` / `交付说明_v1.2.1.md`；版本四处同步 1.2.1。
- 新探针 `tests/t_probe_shape_cut_v121.py`（65 项）：纯几何（轮廓/钳制/拖拽/心形凹口）、三种形状端到端切割（五模式兼容性另由开发脚本实测）、水密与边框校验、刀口回填、回滚、贴合拒绝、算子成功/失败路径、属性/注册/i18n；注册进 `tests/runall.py`（`shape_cut_v121`）。

## v1.2.0（给定模型贴合：叠色平板嵌入开槽 / 外凸，导出整件）

### 需求（用户 2026-12-26）

给定一个**平面模型**，把叠色照片贴上去，支持**嵌入**（模型开槽，与表面齐平）与**不嵌入**
（外凸）两种方案；流程：① 导入模型 → ② 导入照片并确认位置 / 大小 / 是否嵌入 →
③ 照片建模生成 → ④ 导出整个模型。

### 实现

- 新 `ColorStackRelief/core/host_fit.py`：STL（二进制 / ASCII）与 OBJ 纯解析；载体包围盒、
  厚度、水平顶面面积质心 / 范围分析，顶面不平整时明确拒绝；导入预览对象（`cstack_host_preview`）。
- **外凸**：整块叠色板（主对象 + single 的 0.40 mm 白底板子对象）底面贴载体顶面；
  **嵌入**：载体顶面按整板外框用 `BOOLEAN`（`MANIFOLD`）开矩形槽，槽深 = 整件实际厚度、
  板顶与载体顶面齐平；槽深 ≥ 载体厚度 − 0.20 mm 或照片区域超出顶面时拒绝生成；
  开槽后 `boundary == 0` 校验。平移直接写进 mesh 顶点（导出读的是本地坐标）。
- `generation.generate()` 在 `_generate_impl` 后执行贴合并返回 `host` 统计；
  `export_all()` 把载体作为独立部件（追加 `HOST` 材质槽，单材质 = 一个耗材槽；
  3MF / OBJ 都带；不拆部件时并入主几何，不重复输出）。
- `exporters._emit_model_xml` 的板材居中把 extra parts 一并计入包围盒（载体比照片板大时
  整件不会偏出平台）。
- props：`host_enabled / host_file / host_embed / host_x / host_y / host_info`
  （进 `_PRESERVE_ATTRS` 与 `as_params()["host"]`）；新面板「给定模型贴合（可选）」；
  新算子 `cstack.host_import` / `cstack.host_clear`；`cstack.clear` 一并清除载体。
- i18n 新增 29 条中英文案；新探针 `tests/t_probe_hostfit_v120.py`（44 项）；
  版本四处同步 1.2.0。

## v1.1.1（12-20 梯度卡 Beer-Lambert 标定：CMYK 与 RYBW 呈色优化）

### 需求（用户 2026-12-24）

- 读取 `material-calibration/calibration_results.json`（2026-12-20 实拍白/黑底 ×
  5 色梯度卡反解的耗材 Beer-Lambert 参数），优化插件内 CMYK 与 RYBW 的标定颜色。

### 修法（解析映射，无新增拟合自由度）

- 源模型 `C(t) = E + (C0 - E)·exp(-k·t)`，RGB 顺序、linear RGB、t 单位 mm、源卡层高 0.08 mm；
  插件单层层高 0.10 mm。令 `q = exp(-k·0.10)`、`t = √q`、`s = E/C0_white·(1-q)`，
  并按单层反射不超过理想白纸封顶 `s ≤ 1-q`。插件反射模型对同一料 n 层给出
  `I_n = E/C0 + (1-E/C0)·q^n`，与 Beer-Lambert 前向逐通道等价（|ΔsRGB| < 1e-6）。
- `C0_white` 归一化：源卡零厚度白底实测约 0.55 线性（未过曝），插件白底反射 b=1，
  故 E 必须除以本料 `C0_white`；k 是比值不受影响。
- 更新 `_CMYK_FIT_T/S` 的 C/M/Y 与 `_RYBW_T/S` 的 R/Y/B（Y 与 CMYK 为同一卷黄料，数值一致）；
  W 无 12-20 新标定，沿用 11-15 值；`_CMYK_MEASURED_SRGB` 35 格镜像锚点表逐位不变
  （≤4 层镜像仍优先查该表）；生产链路 b=1.0 与所有几何、导出逻辑不变。

### 验证（12-20 白底梯度卡，ΔE76 均值/最大；sRGB→Lab 呈现域，与 `t_probe_r53.py` 同口径）

| 色组 | 色 | 11-15 旧表 | 12-20 新表 |
|---|---|---|---|
| CMYK | C | 16.07 / 18.33 | **7.07 / 9.97** |
| CMYK | M | 13.55 / 17.70 | **11.56 / 16.85** |
| CMYK | Y | 18.48 / 22.39 | **9.86 / 13.24** |
| RYBW | R | 26.40 / 29.84 | **8.50 / 10.79** |
| RYBW | Y | 22.87 / 27.57 | **9.86 / 13.24** |
| RYBW | B | 27.56 / 30.49 | **7.04 / 11.72** |

- 新增防漂移基准 `calib/calib_1220_st.json` 与裁判数据 `calib/gradcard_1220/*.csv`；
  `t_probe_r53.py` 16/16、`t_probe_r38.py`、`t_probe_basis_v109.py` 适配通过。
- 全量无头回归 54/54（tree 44 + inst 10，`[FAIL]`/Traceback 0）；i18n 审计 0 缺失。
- 默认保存目录统一（2026-12-25）：`DEFAULT_EXPORT_DIR` 与 `tests/pack.py` 交付落点
  从桌面「叠色浮雕工坊文件夹」改到 `D:\AI项目文件夹\叠色浮雕`（归档目录），
  打包自动把旧 `00_最新版_*` / `04_源码快照_*` 轮换到 `01_历史版本/`；同步
  operators / props / i18n / README 与导出落点、安装包探针的断言。
- 版本四处同步 1.1.1（manifest / `ADDON_VERSION` / `ADDON_VERSION_STR` / `bl_info`）。

## v1.1.0（GitHub 发布前审核校对：代码清理与文档一致性）

### 审核范围

- 入库内容 31 文件 / 约 1.43 MB（`.gitignore` 排除测试产物、标定素材、第三方源码与发布包）。
- 合规：无个人绝对路径、无实拍照片、无 `_*.cpp`、无密钥/令牌；`LICENSE`（GPL-3.0-or-later）
  与 `THIRD-PARTY-NOTICES.md`（Bambu 预设快照 AGPL-3.0 声明）齐全。
- 代码：20 个 Python 文件 AST 语法全通过；i18n 334 个字面量键 0 缺失、占位符不符 0。

### 修复

- 代码清理：移除 8 处未使用导入（`color_engine.py` 的 `permutations`/`BAND_INSET`/
  `BRIGHT_DROP`/`FULL_COVER_MM`、`operators.py` 的 `EX`、`panels.py` 的 `math`、
  `props.py` 的 `CE`）；修正 `props.py` 中「面板只暴露 1~10 档」过时注释（实际 1~12 档）
  与 `name`/`description` 同行混排。
- 文档一致性：README 抬头版本与安装说明同步 v1.1.0；修正「双面平板 0.8mm」→ 1.20mm、
  「单面色阶四倍」→ 两倍、「内存不足会提示」→ 不降档不提示（与后文及代码口径统一）；
  手动安装目录树补齐 `autocrop.py`/`matte.py`/`view_nav.py`；「仓库里有什么」补全许可证与
  配置文件；摘要段补充「主体勾线」；`THIRD-PARTY-NOTICES.md` 移除已不入库的
  `tests/`/`calib/`/`tools/`/`previews/` 归属描述。
- 版本四处同步 1.1.0（manifest / `ADDON_VERSION` / `ADDON_VERSION_STR` / `bl_info`）。

## v1.0.33（勾线抠图实拍修复：剥色 ref 改取勾线外背景 + 勾漏实时暗遮罩）

### 需求（用户 2026-12-23 实拍反馈）

- 「勾画后的抠图部分跟实际生成的不一致；另外主体勾画后，系统自动帮我把
  拐角处的角变成圆角」（Zelda 立牌实拍：生成的模型左臂/浅青水带/左下裙角
  整条丢失、勾线尖角被啃圆，与预览棋盘格抠图不一致）。

### 根因

- v1.0.32 勾线模式的剥色参考色从**勾线内侧一圈**取样（`_frontier(keep)`）。
  用户勾线贴主体较紧时，内侧一圈大量压在主体上，`_peak_cluster` 把**主体
  边缘色当背景 ref**，随后逐轮把「与前沿同色的主体部件」（浅色纱袖、浅青
  水带、细尖角）当残留背景剥掉——保留区剥完仍是主导块，织入闸门
  （「碎而无主导」判据）拦不住。被啃的蒙版拿去生成 = 与抠图预览不一致；
  尖角部件被啃圆 = 「自动变圆角」。

### 修法

- **剥色 ref 固定取勾线外侧 3px 环**（`_dilate³(ol) & ~ol`，那里必然是真
  背景）：ref 永不被主体污染；逐轮剥色都用这个 ref，只剥「与外圈背景同色」
  的残留。⚠ 实现坑：环必须写成 `dilate(ol) & ~ol`——`dilate(~ol) & ~ol`
  交出来是整个勾线外区域（dilate 不改变已 True 的像素）。
- **防呆闸门**：勾线画进主体内部时外圈也是主体色 → 单轮剥除 >60% 勾线面积
  即拒收（`stopped="outline-abnormal"`），主体零损伤。
- 勾线外背景颜色不可辨（杂色/渐变）→ `stopped="outline-ref"`，蒙版 = 勾线
  原样（残留背景交给画笔）；auto_matte 消息两条新分支。
- **勾线外实时暗遮罩**（勾漏可视化）：勾到 ≥3 个顶点后，勾线外区域以 1/8
  降采样光栅化并半透明盖黑（`_draw_shade`，顶点存图像像素坐标、
  `gpu.matrix` 仿射到屏幕，加/撤顶点时重建）——勾漏手臂/飘带当场可见，
  补点再闭合。HUD 第三行「暗色区域 = 勾线外，将被删除」。

### 探针与验证

- `t_probe_matte_v1023` **137/137**：1k 扩展 5 项（浅色臂/裙角整块保留不被啃
  / 躯干 ≥95% 恒真 / 残留环仍剥 / 勾线画进主体拒收 / 贴边勾线主体 100%）。
- i18n 新增 3 条；I.t 字面量键 334 条 0 缺失。
- 包 751,676 B / sha1 `800e58ec` / 28 条目 / 0 pyc，开包核 manifest/修复代码全在。

## v1.0.32（主体勾线：自动抠图前的手动轮廓约束）

### 需求（用户 2026-12-21）

- 「在自动抠图前面再加一个功能：主体勾线。手动先画出主体的轮廓，自动抠图
  应用这个手动勾画的主体进行抠图」。

### 方案

- 新增模态算子 `cstack.outline_draw`（「主体勾线」）：预览图上**左键逐点**
  加顶点围成任意多边形，Backspace / Z 撤销，回车 / 右键单击闭合保存（≥3 顶点），
  Esc 放弃；滚轮缩放 / 右键拖动平移复用 `_PreviewViewMixin`（`_px` 上移到
  mixin 与画笔共用）。保存后轮廓光栅化成 bool 蒙版存进 props
  （`outline_mask/outline_w/outline_h/outline_on`，进 `_PRESERVE_ATTRS`，
  存法与抠图蒙版相同）。新增 `cstack.outline_clear`（清除勾线）。
- `matte.rasterize_polygon()`：逐行扫描线 even-odd 填充（PNPOLY 的
  `(y1>y)!=(y2>y)` 判据天然处理顶点简并），纯 numpy 不 import bpy。
- `matte.auto_mask(..., outline=)`：勾线**外一律判背景**（keep 初始 = 勾线内），
  剥色第一轮种子改为勾线内侧边界（`_frontier`）——勾线不必严丝合缝，轮廓内
  残留背景靠常规判据继续剥（厚度/织入/min-keep 闸门全部保留，宁停勿啃）。
  勾线面积 < max(16, `OUTLINE_MIN_FRAC`(0.5%)×整图) 或尺寸不符 → ValueError。
- `cstack.auto_matte` 读取勾线并校验尺寸（不符自动作废，不留错位轮廓）；
  消息分支「已按勾线抠图…」。换图 / 框选裁切路径同步 `clear_outline()`；
  `_make_crop_preview` 里勾线尺寸不符同样作废。自动抠图**不清勾线**
  （可重复抠图，手动清除才作废）。

### 探针与验证

- `t_probe_matte_v1023` 新增 1j（`rasterize_polygon` 单元：矩形内部全 True /
  面积恒真上界 / 凹形缺口 / 空顶点 / 确定性回归）+ 1k（勾线抠图端到端：
  勾线外清除 / 勾线内 8px 背景环剥掉 / 太小与尺寸不符报错 / 不传 outline
  行为不变）+ props 往返 / 面板按钮 / 裁切作废断言，**129/129**。
- i18n：新增文案 24 条中英齐全；I.t 字面量键 331 条 0 缺失。

## v1.0.31（抠图残渣清理：细小碎块与大块残渣判非主体自动抠掉）

### 需求（用户 2026-12-19）

- 「抠图后，如果存在细小碎块是否直接判定为非主体，然后进行抠掉」——
  绿散景动漫人像剥色后保留区挂着小碎屑与散景残块（左上角、右侧）。

### 方案与关键取舍

- **纯按尺寸判定不安全**：孤立的真主体小件（发丝梢、耳坠）也是小碎块；
  **纯按颜色+贴主体判定也不安全**：主体内部的同色细条纹（实测束腰绿灰
  阴影条纹、头发橄榄色阴影）会被误删。最终判据 = 「颜色贴近已剥背景 +
  逐连通块看胖核与主体的接触方式 + 是否接触已剥区」三条件：
  ① 完全孤立（不贴主体色像素）且面积 ≤ RESIDUE_MAX_FRAC(2%) × 整图 → 清；
  ② 有胖核（腐蚀一次还在）、胖核不贴主体、且整块挂在已剥区里 → 清；
  ③ 其余一律保留 —— 主体内部同色细节靠「不接触已剥区」挡住，大块靠
    体积帽挡住，孤立真主体小件靠「颜色不贴已剥背景」挡住。
- 调参教训（实测三连跳）：2×tol 无接触判据 → 啃掉 17%（束腰阴影全毁）；
  1×tol → 只清 7px（形同虚设）；**2×tol + 接触已剥区判据** → 清 12728px
  （3.4%），主体逐字节无损。
- `RESIDUE_TOL=2.0`、`RESIDUE_MAX_FRAC=0.02`；新增 `_dilate()` 与
  `_residue_cleanup()`（独立纯函数，可脱离剥色动态直接单测）；
  `auto_mask` 结果新增 `residue_px` 字段。

### 实测（绿散景动漫人像）

- 130 块残渣被清（86 孤立 + 44 细缝粘连）、111 块主体内部同色阴影被
  接触判据正确保护、2 大块被体积帽拦下（画笔兜底）；主体完整无损。

### 探针与验证

- `t_probe_matte_v1023` 新增 1h（6 项单元级断言，直接调
  `_residue_cleanup`）+ 1i（端到端冒烟），**101/101**。
- i18n 审计：常量键 312 / 映射表 404 / 占位符不符 0（无新增文案）。

## v1.0.30（织入闸门误伤修复：主导块判据，散景动漫人像不再被拒收）

### 需求（用户 2026-12-19）

- 「抠图功能还是需要优化，这张简单但是被拒绝了」——绿散景动漫人像
  （背景是大片较均匀的绿色虚化），v1.0.29 第一轮就被织入闸门整层拒收
  （frac 0.524 均匀性达标、绿色 ref 正确，但剥层判定误触发）。

### 根因（实测量化）

- 剥掉背景后保留区的 13 个远色块里，**主体占 321102/330635 = 97%**，
  是一整块；其余 12 块全是发丝边缘的抗锯齿碎屑（色距 0.052~0.071，刚好
  压着容差线 0.05）。v1.0.29 只看「块数 > 8」，把这种正常形态误判成织入。
- 真·织入形态（暗外套贴暗背景）没有主导块：主体与碎块混杂、占比低
  （探针 1f 合成用例里最大块仅约 65%）。

### 修法（`core/matte.py`）

- 织入闸门判据升级：只数「远色块」（离 ref 明显不同的像素），且需
  **块数 > 8 且最大块占比 < INTERLEAVE_DOMINANT(0.90)** 才整层拒收；
  主体主导（如 97%）时放行照剥。
- 新增 `component_areas()`（游程并查集，返回降序面积列表）；
  `count_components()` 重构为共用 `_component_area_list()`，行为不变。
- 实测复验：动漫人像从「第 0 轮拒收、保留 100%」变为剥掉 3 层绿背景
  （refs 全绿色系）、保留 82.6%，最后在发丝缝隙处按「细线条」安全停手；
  主体完整无缺。真织入用例（1f）仍正确拒收。

### 探针与文档

- `t_probe_matte_v1023` 新增 1g「主导块放行」用例（大主体 + 12 块边缘
  碎屑 → 背景照剥、主体不啃），**94/94**。
- README 两处织入闸门说明同步 v1.0.30 口径。

## v1.0.29（抠图织入闸门：暗主体贴暗背景不再啃主体）

### 需求（用户 2026-12-19）

- 两张实拍/海报照片抠图测试「效果很糟糕」：
  1. **暗调人像（黑外套贴暗渐变背景）**——旧算法 4 轮啃掉 85%：暗渐变背景
     每轮都在 tol 内可剥一「带」（ref 0.039→0.118→0.196→0.286 一路爬升），
     且黑外套与背景在色彩空间连成一片，flood 直接游进外套；厚度闸门拦不住
     （外套是厚区域），最后只剩 15% 亮部，脸部还留斑块。
  2. **海报（白灰烟雾渐变底 + 红色标题字）**——外环含红泼溅与暗角，最密色簇
     只占 0.389 < 0.45，第一轮就判「不均匀」原样保留（这是「宁停勿啃」的
     设计行为，没有误删，只是没帮上忙）。

### 修法

- **织入闸门（`core/matte.py`）**：真背景层剥掉后主体仍是一整块（保留区连通块
  1~几个）；剥色织进主体后保留区碎成几十上百块。新增 `count_components()`
  （游程并查集，只遍历游程不逐像素；960×540 上 120 块 0.06s），剥层前数
  `keep & ~comp` 的连通块数（滤掉 <max(16, 0.005%图面积) 的碎屑），超过
  `INTERLEAVE_MAX=8` 就整层拒收（`stopped="interleaved"`）。
- 实测照片复验：暗调人像从「保留 15%」变为**第 0 轮整层拒收、保留 100%**；
  海报行为不变（不均匀停、保留 100%）。
- 算子文案：`interleaved` 时提示「背景与主体颜色太接近，自动剥色会啃到主体，
  已停下…用画笔修补手动处理」（新增 1 条 i18n）。

### 探针与文档

- `t_probe_matte_v1023` 新增 1f/1g：暗渐变背景 + 同族暗外套 + 亮脸 + 12 条
  亮条纹（13 个碎块 > 8）→ `interleaved` 且全图保留；探针 92/92。
- README 两处抠图说明补织入闸门口径。

### 验证

- 探针 92/92（matte）；全量回归见 `交付说明_v1.0.29.md`。
- i18n 审计：常量键 312 / 映射表 404 / 死条目 92 / 占位符不符 0。

## v1.0.28（删除未应用 / 旧兼容功能：代码、属性与说明一并清理）

### 需求（用户 2026-12-19）

- 「把未应用的功能所涉及的代码、说明都进行删除，并验证代码的准确性」——
  范围取「全部旧兼容 / 失效项」：面板已撤但仍躺在代码里的旧旋钮、属性已删但
  参数链仍在读的兼容分支、以及风格化残留。

### 删除范围

- **`props.py`**：删枚举回调 `_mix_model_items / _anchor_mode_items /
  _height_mode_items / _dither_items / _color_items`；删属性 `max_thickness_mm /
  base_mm / relief_mm / stack_bands / band_mm / color_count / mosaic_min_mm /
  mosaic_base_key / mix_model / dither_pattern / quantize_colors / despeckle /
  use_cyan..use_white / allowed_colors / base_key / band_ratio /
  use_bambu_palette / height_mode / brightness_weight / invert / gamma /
  anchor_mode / split_by_material / bambu_wall_loops`。`as_params()` 只保留
  仍生效的参数键（base_mm/relief_mm/stack_bands/band_mm/color_count 等由几何
  常量折算后输出，不再是可调属性）。
- **`core/generation.py`**：删 `build_relief_stacker / surface_quality_params /
  build_surface_mixer / compute_levels / interlock_core_bands` 与兼容模式
  分支；厚度走 `thickness_split` 常量；区域配色统一走 `build_stack_matcher`
  （整块上色）或 `build_card_stacker`（网点混色）。
- **`core/color_engine.py`**：删 `color_distance / region_plan / map_height /
  height_to_layer_index / h_to_z / color_at_height / region_present_color /
  color_for_pixel / layer_swatch_colors / linear_to_srgb_tuple /
  apply_white_gain / hue_band / hue_position / _unroll_angles / grid_anchors /
  mix_weights_near / _prune_seeded`。
- **`constants.py`**：删旧色组注释块与 `TRANSLUCENT_COLOR_GROUP /
  BAMBU_CMYK_PRESET / STACK_PRESETS / BAMBU_WALL_LOOPS_* /
  DEFAULT_OVERLAY_H / MAX_COLOR_LAYERS / DEFAULT_COLOR_COUNT /
  MIN_MOSAIC_MIN_MM / MAX_MOSAIC_MIN_MM / RELIEF_ANCHOR_MULTISET_DEPTH /
  RELIEF_ANCHOR_ORDER_CAP / DEFAULT_RELIEF_ANCHOR_ORDER / ANCHOR_NEAR_K /
  ANCHOR_MODE_KEYS / ANCHOR_MODES / DEFAULT_ANCHOR_MODE / FLAT_RELIEF_RATIO /
  BASE_COLOR_KEYS / CARD_SKIN_LAYERS / DEFAULT_MAX_THICKNESS_MM /
  DEFAULT_HEIGHT_MODE / HEIGHT_MODES` 等；`QUALITY_LEVELS` 去 `near_k /
  band_ratio` 键。
- **`operators.py` / `panels.py`**：删 `_dither_kw` 与旧旋钮接线；预览只经
  `_preview_dither_block / _preview_pixel_mm / _relief_preview_image`。
- **`i18n.py`**：按「仍被 `I.t` 引用」口径删 272 条真正无引用的死译文；保留下来的
  常量/动态键全部有译文（审计：缺译 0、占位符不符 0）。
- **`core/lanyard.py`**：本轮排查后确认不改（r39 孔壁闭合口径与 v1.0.27 一致）。

### 探针与文档

- 退役探针移入 `tests/out/_retired_probes/`：`t_probe_anchor_r7 / quality_r8 /
  r20 / r191 / mix_v180 / dither_v170 / dither_v172 / r43 / r44`（连同此前
  `bgrm_r9 / cutout_r10 / r34 / single_v177`）。
- 适配探针：`r24 / r27 / r28 / r29 / r30 / r32 / r35 / r36 / r37 / r38 / r39 /
  r40 / r41 / r42 / r45 / r46 / r47 / r48 / r54 / r65 / r66 / r67 / r68 / r69 /
  blt_v161 / layout_v1019 / post_v115 / panel_v176 / lumina_v173 / nozzle_v172 /
  mirror_v15 / card_v14 / t_run / t_install` —— 断言的旧属性改为「已从场景属性
  与 RNA 移除」，厚度断言改用 `front_total_mm` / 常量。
- `README.md`：版号、安装 zip 名、当前参数表重写为只列现存控件；
  `CHANGELOG.md` 顶部更新，风格化相关条目（v1.0.26）移除。

### 验证

- 全量回归 **54/54（tree 44 + inst 10）**（tree + inst，`[FAIL]` 0 / Traceback 0）。
- 受影响重点：`t_run` 22/22、`t_install` 全通过、`r39` 24/24、`r37` 24/24、
  `r54` 60/60、`mirror_v15` 27/27、`card_v14` 17/17、
  `nozzle_v172` 18/18、`lumina_v173` 47/47。
- i18n 审计：缺译 0、占位符不符 0。
- 包：`叠色浮雕工坊_v1.0.28.zip` · 28 条目 · 0 pyc（体积与 SHA-1 见 `交付说明_v1.0.28.md`）。


## v1.0.27（删除图片风格化，保留第 2 步改名「图片预处理」）

### 需求（用户 2026-12-19）

- 「把当前插件中的风格化删除吧」—— 评估确认 v1.0.26 的程序化算法只改颜色、不改人物结构，
  不是用户想要的「人物重绘」风格化，先整块下线；第 2 步改名与未载图提示保留。

### 改动

- 删除 `ColorStackRelief/core/stylize.py`（三档算法与常量）。
- **`props.py`**：删除 `style_id` / `style_applied` / `style_source` 三个属性与
  `_style_items` 枚举回调，`_PRESERVE_ATTRS` 同步移除三键。
- **`operators.py`**：删除 `CSTACK_OT_stylize` / `CSTACK_OT_style_clear`
  （含 `_style_label` / `_refresh_preview_after_style`）、`classes` 两行与 `_OP_L10N`
  两条；`CSTACK_OT_load_image` 恢复为只 `_replace_image` 并清裁切/抠图。
- **`panels.py`**：第 2 步删除风格化区块（下拉 / 执行 / 还原 / 状态句），顺序恢复为
  「生成预览图 → 自动抠图 / 画笔修补 / 清除抠图 → 抠图状态句 → 微调裁切」；
  保留标题「第 2 步 · 图片预处理」与未载图提示「先在第 1 步载入照片，再来处理图片」。
- **`i18n.py`**：删除风格化相关约 30 条译文，保留「第 2 步 · 图片预处理」与提示句译文。
- **版本四处** → **1.0.27**；`README.md` 删风格化说明、第 2 步说明顺序还原、安装示例 zip 名更新。
- **探针**：删除 `tests/t_probe_style_v1026.py`，`runall.py` 移除 `style_v1026` 条目；
  `preprocess_v1021` / `matte_v1023` / `t_install` / `layout_v1019` 同步为无风格化口径。

### 验证

- 受影响探针：`preprocess_v1021` 92/92、`matte_v1023` 90/90、`layout_v1019` 44/44、`crop_v1020` 47/47。
- 全量回归 **63/63**（tree 54 + inst 9，`[FAIL]` 0 / Traceback 0）。
- i18n 审计：缺译 0、占位符不符 0（`I.t` 常量键 387 / 映射表 675 / 死条目 288）。
- 包：`叠色浮雕工坊_v1.0.27.zip` · **803,569 B** · SHA-1 `5af0b63dfad95caf16d2faa7a402b8d807840524` · 28 条目 · 0 pyc。

## v1.0.26（历史：已整体移除；见 v1.0.27 删除风格化）

## v1.0.25（预览图 / 画笔修补：滚轮缩放 + 右键拖动平移；画笔三档大小）

### 需求（用户 2026-12-18）

1. 「在生成预览图和画笔修补时我想添加可以自由放大缩小图片的功能，可以是用滚轮，
   同时可以用右键拖拽照片」；
2. 「在画笔修补界面还想添加画笔的大小，一共分为三档」。

### 改动

- **新 `core/view_nav.py`**（纯数学、不 import bpy）：
  - 口径与 Blender 5.1.2 图像编辑器实测一致：`zoom` = 屏幕像素/图像像素，
    `pan` 以图像像素计，图像中心 = `(rw/2 - pan_x*zoom, rh/2 - pan_y*zoom)`；
    `view_pan(offset)` 按图像像素累加、换 zoom 时 Blender 保留 pan。
  - `view_rect / zoom_at（鼠标锚点为不变量）/ pan_by（中心钳在 region 内，拖不丢图）/
    uv_at / clamp_pan`。
  - 笔刷三档：`BRUSH_LEVELS=(0.025, 0.05, 0.09)`（短边比例，下限 2px）、
    默认中档；HUD 三按钮布局 `hud_chip_rect / hud_hit`。
- **`operators.py`**：
  - 新增 `_PreviewViewMixin`：`_reset_view`（fit 并读回 `sp.zoom_percentage`）、
    `_view_rect`（按当前 zoom/pan 换算）、`_apply_view`（`view_zoom_ratio` +
    `view_pan` 增量）、`_zoom_wheel`（鼠标锚点缩放，倍率 1.2/格）、`_pan_drag`。
    `CSTACK_OT_matte_brush` 与 `CSTACK_OT_crop_preview` 都继承它，删除各自重复的
    `_space/_win_region/_fit_view/_set_status/_add_draw/_view_rect`。
  - 两个模态：**滚轮 = 缩放**、**右键按下拖动 = 平移**；右键松开且位移
    < `PAN_CLICK_SLOP=4px` 才算单击（画笔：退出；预览：先取消拖框/退出），
    按 Enter/Esc 行为保留；框选裁切刷新预览后重新 fit（视图重置）。
  - 画笔模态：左上角 HUD（`blf + gpu`）三档按钮「细/中/粗」（当前档橙色高亮，可鼠标点选）
    + 当前缩放百分比 + 操作提示；数字键 1/2/3（含小键盘）切档；笔刷半径按档位比例
    × 图像短边重算（`_set_brush_level`）；滚轮不再调笔刷大小。
  - 状态栏提示与按钮说明同步改为「滚轮缩放 · 右键拖动平移 · 1/2/3 换笔刷」。
- **`i18n.py`**：新增细/中/粗、缩放百分比、提示句、新描述等译文（缺译 0）。
- **版本四处** → **1.0.25**。

### 验证

- 新探针 `t_probe_viewnav_v1025.py` **56/56**：view_rect 口径、zoom_at 鼠标锚点不变式、
  zoom 上下限、pan_by 方向与钳制、uv_at、三档半径/HUD 命中、混入类接线（假 region
  驱动 `_zoom_wheel`/`_pan_drag` 状态）、i18n。
- GUI 实测（Blender 5.1.2 窗口）：真实图像编辑器里调 `_reset_view` / `_zoom_wheel` /
  `_pan_drag` 后截图量分界线，与 `VN.view_rect` 预测逐像素一致（fit 12/489、zoom1
  R/G 527 中心 328.4、pan 567/353.4）；HUD 三按钮与中文 `blf` 绘制正常。
- 既有探针 `preprocess_v1021` **90/90**（断言随类签名更新）、`crop_v1020` 47/47、
  `matte_v1023` 90/90、`layout_v1019` 44/44；i18n 审计缺译 0、占位符不符 0。
- 全量回归 **63/63**（tree 54 + inst 9，`[FAIL]` 0 / Traceback 0）；`blt_v161` 允许清单补 HUD 英文档名 `Fine`/`Thick`（`blf` 直绘不走翻译管线，属预期碰撞）。

## v1.0.24（删除「自动去边框 / 还原边框」，「生成预览图」挪到抠图按钮下方）

### 需求（用户 2026-12-18 面板截图）

「自动去边框和还原边框的功能进行删除；把生成预览图放置在自动抠图的下面」。
v1.0.23 的第 2 步面板从上到下是：自动去边框 / 还原边框 → 生成预览图 → 提示 →
自动抠图 / 画笔修补 / 清除抠图 → 抠图状态句。用户已经改用抠图，不需要再看到
裁边按钮，且希望「生成预览图」紧挨抠图按钮。

### 改动

- **删除按钮与算子**（`panels.py` / `operators.py`）：面板不再绘制
  `cstack.autocrop`、`cstack.crop_reset`；两个算子类从源码和 `classes` 注册元组删除，
  `_OP_L10N` 里对应条目一并删除。`core/autocrop.py` 的底层算法保留（预览图框选
  `select_ratios` / `preview_array` 仍依赖该模块）。
- **调整顺序**（`panels.py`）：第 2 步现在是「自动抠图 / 画笔修补 / 清除抠图」→
  「生成预览图」→ 框选提示 → 抠图状态句 →（有裁切时）「微调裁切」四边滑杆。
  未载入图片时面板只给一句提示「先在第 1 步载入照片，再回来抠图」（旧提示里的
  「去边框」改为「抠图」）。
- **标题改名**：面板标题与 `_PANEL_LABEL_KEYS` →「第 2 步 · 预处理（抠图）」
  （英文 `Step 2 · Preprocess (Cutout)`）；裁切比例滑杆的说明改为
  「预览图框选写入，也可手动微调」；i18n 新增 3 条译文（缺译 0，旧译文保留兼容）。
- **探针更新**：`t_probe_preprocess_v1021` 按钮断言 89 → **90 项**（面板不再含两个裁边
  算子、`auto_matte` → `crop_preview` 顺序、假布局按钮列表）；`t_probe_matte_v1023`
  面板按钮列表、`t_probe_crop_v1020` 面板断言、`t_install` 算子清单与面板标题、
  `t_probe_r28` / `t_probe_layout_v1019` 的标题与版号断言同步更新。

### 验证

- `preprocess_v1021` 90/90、`matte_v1023` 90/90、`crop_v1020` 47/47、
  `layout_v1019` 44/44、`r28` 80/80；i18n 审计缺译 0、占位符不符 0。
- 全量回归 **62/62**（tree 53 + inst 9，`[FAIL]` 0 / Traceback 0）。

## v1.0.23（「去边框」升级为「抠图（去背景）」：自动抠 + 画笔修补，背景不建模）

### 起因与口径（用户 2026-12-17 截图 + 三问确认）

用户反馈：「去边框的效果不是我想要的，比如这张图片我要只保留中间的人物，
而不是去四边」。v1.0.20 的「去边框」只裁矩形边带（白框/黑边/拍立得白边），
蓝底等背景仍原样留在模型上。三问确认的口径：

1. **方式**：「自动抠 + 手动修补」——自动识别去掉背景，结果在预览图里查看，
   可再用画笔补回误删处 / 擦掉残留处；
2. **背景类型**：「两者都要」——纯色/色块背景求自动准确，复杂实景背景求能用、
   手动修补兜底；
3. **背景处理**：「透明不建模」——模型外轮廓 = 人物轮廓（异形板）。

### 自动抠图算法（新建 `core/matte.py`，纯 numpy，不 import bpy）

**逐层剥色，宁停勿啃**：每一轮只在「当前保留区的边界」上工作：

1. 种子 = 已剥背景内侧紧贴的一圈（第一轮 = 图像外框一圈，厚度 `RING_FRAC=1.5%` 短边）；
2. 取种子颜色的**最密色簇**当参考色 `ref`（`CLUSTER_TOL=0.08`，簇内逐通道中位数）；
   簇占比 `< PEAK_MIN(0.45)` 就停（`not-uniform`）——边界已经五颜六色，贴到主体了；
3. 把保留区中与 `ref` 差 ≤ `tol(0.05)` 且与种子连通的整块 `flood` 出来当候选层；
4. **厚度闸门**：候选层必须成片——腐蚀 2 次后仍剩 ≥ `THICK_MIN(0.25)`；细长线条
   （人物外轮廓线、发丝线）被拒 → 停（`thin`）；
5. 再查最小面积（`< 0.1%` 停 `tiny`）、连通性（`< 种子候选一半` 停 `disconnected`）、
   最小保留（`< MIN_KEEP(2%)` 停 `min-keep`），通过才整层剥掉；最多 `MAX_ROUNDS=8` 轮。

> 为什么要厚度闸门（试验记录）：用户图剥完 黑框 → 深蓝 → 浅蓝 三层后，边界只剩
> 人物外轮廓线（深棕黑、颜色很统一，众数占比 0.75），单看颜色占比会把它当「下一层
> 背景」整条剥掉并顺着 tol 吞掉斗篷（实测一次吞 38869 px）。轮廓线只有 1~3px 宽，
> 腐蚀 2 次残存率 0.07，而真背景层 0.87~0.93 —— 用厚度分开。

剥完再做一轮**封闭孤岛**清理（`ISLAND_FRAC=0.002`、`ISLAND_TOL=0.5`）：被主体围住、
与已剥背景色很近的色块也当背景（手臂与身体之间漏出的蓝底）。

- 纯色 / 多层色块背景（插画、动漫、证件照、商品图）→ 自动剥干净；
- 渐变 / 复杂实景背景 → 第一轮即判「不均匀」直接停、整张保留，用画笔兜底。

### 蒙版、画笔与预览

- **蒙版存法**（`props.py`）：`matte_mask` = `base64(zlib(packbits(mask)))`，配
  `matte_w/matte_h/matte_on`；`matte_array()/set_matte()/clear_matte()`，写进
  `as_params()` 的 `"matte"`（生成时 `MT.resize_nearest` 缩到网格尺寸）。
- **算子**（`operators.py`）：
  - `cstack.auto_matte`（自动抠图）——跑 `MT.auto_mask` 存蒙版 + 刷新预览 + 状态栏
    汇报「剥掉 N 层背景，保留主体 X%」；
  - `cstack.matte_brush`（画笔修补）——无蒙版时先建「全保留」蒙版；`invoke` 把 3D
    视口切到图像编辑器、居中贴图、加 `POST_PIXEL` 画笔圆环；modal：左键拖动 = 擦
    背景（不建模），Shift+左键 = 刷回主体，滚轮调笔刷大小（`BRUSH_FRAC=4.5%` 短边起
    ×1.15），回车/Esc/右键退出；每一步 `MT.paint_stroke` → `set_matte` →
    `MT.composite`（棋盘格）→ `IA.update_rgb_image` 原地刷像素；
  - `cstack.matte_clear`（清除抠图）——清蒙版，按整张图建模；
  - 所有裁切路径（载图 / 自动去边框 / 还原边框 / 框选裁切）都会 `clear_matte()`
    （裁切变了，旧蒙版坐标失效）；预览尺寸与蒙版尺寸不符也会自动作废。
- **预览图**：`_make_crop_preview` 有蒙版时叠 `MT.composite`，背景区显灰白棋盘格。

### 生成链路（背景不建模）

- `generation.py`：新增 `matte_grid_of(params, w, h)` / `_fill_matte_grid(grid, mg)`
  （`_prepare_grid` 里把背景格涂成主体最常见色，避免量化/去斑/配色被背景拉偏）；
  `_generate_impl` 得到 `keep2d`（numpy bool 网格列表），之后：
  - `relief`：背景格 `z_grid=0`，且**柱高下限/白色下沉/抬边都跳过背景格**（否则
    0 会被下限抬成 0.8mm，背景又长出来）；`build_relief` 本来就会 `continue` 零柱；
  - `card/single/mosaic`：`MB.build_stack_card(..., keep=keep2d)`，越界或 `keep=False`
    的格子不建柱、相邻面按「裸露外墙」封边；
  - `postcard`：`MB.build_engraved_back(..., keep=keep2d)` 背面凹刻也按蒙版收边；
  - 底板：新增 `MB.build_plate(bm, keep, size_x, size_y, z0, z1, mat, offset)` ——
    **异形底板**（每格上下两面 + 朝 False/画布外的竖墙，共享顶点缓存）。有 `keep2d`
    且 `_split_flat_base` 时用它替代 `build_box`；
  - 有蒙版 → `_rim_mm = 0.0`（不生成四周外框，外轮廓即主体轮廓）；
  - 成品尺寸 `_out_size` = 主体网格 XY 包围盒（无蒙版时仍是「主体+外框」）；
  - `cstack_meta` 与返回 dict 增 `"matte": {"kept_frac": ..., "grid": [w, h]}`。
- `_fill_matte_grid` 让「整块背景被抠掉后再聚类配色」，主体颜色数不被背景色占用。

### 面板与文案

- `panels.py`：第 2 步标题 →「第 2 步 · 预处理（去边框 / 抠图）」；在「生成预览图」下
  新增一行按钮：**自动抠图**（`IMAGE_ALPHA`）/ **画笔修补**（`BRUSH_DATA`）/
  **清除抠图**（`LOOP_BACK`）；下方状态句：有蒙版显示「抠图生效：保留主体 X%（背景
  不建模）」+ 操作提示，无蒙版显示「自动抠图：只保留主体，背景不建模（异形板）」。
- `i18n.py`：新增 ~30 条英文译文（缺译 0）。

### 验证

- 新探针 `tests/t_probe_matte_v1023.py`：**90/90**（算法合成图、画笔/编码、几何
  `build_plate` / `keep` 五模式、算子/面板假布局、生成链路 boundary 0 / 非流形 0 /
  外形=主体包围盒 / 底板同形、i18n）；
- 用户原图真机全链路：`auto_matte` 剥掉 3 层（黑框+深蓝+浅蓝）、保留 50.8%，
  relief 生成 `boundary=0 nonman=0`、尺寸 78.8×115.0mm（主体包围盒）；
- 既有探针更新后全过（`preprocess_v1021` 89/89、`crop_v1020` 47/47、`layout_v1019` 44/44）；
- 全量回归 **62/62**（tree 53 + inst 9，`[FAIL]` 0 / Traceback 0）。

## v1.0.22（修复第 2 步「预处理（去边框）」整块空白 / 底部 Python Traceback）

### 现象（用户 2026-12-16 实机截图）

导入照片后「第 2 步 · 预处理（去边框）」折叠标题下**一片空白**，看不到
「自动去边框 / 还原边框 / 生成预览图」任何按钮；Blender 底部状态栏报
`Python: Traceback (most recent call last): ... enum ...`（图标枚举名称不在合法列表内）。

### 根因

`CSTACK_PT_preprocess.draw` 里第一个按钮用了 `icon="CROP"`：

```python
row.operator("cstack.autocrop", icon="CROP", text=I.t("自动去边框"))
```

Blender 5.1 的图标枚举（1017 项）里**没有 `CROP`**（4.x 时代的图标名已被移除）。
面板 `draw()` 在第一个按钮处就抛 `TypeError: enum ... not found`，Blender 捕获后整块
面板内容不绘制 → 第 2 步空白 + 底部 Traceback。v1.0.21 的假布局探针不校验图标名，
所以当时 89/89 全过、没拦住。

### 修法

- `panels.py`：「自动去边框」图标 `CROP` → `MOD_MASK`（5.1 合法图标，语义=裁剪蒙版）；
  其余 21 个图标字面量逐个核对，全部合法。
- `tests/t_probe_preprocess_v1021.py` 新增 2 条断言：
  ① 扫 `ColorStackRelief/*.py` 全部 `icon="..."` 字面量，必须都在
  `bpy.types.UILayout...parameters["icon"].enum_items` 里；
  ② 去边框按钮用的是 `MOD_MASK` 且 5.1 无 `CROP`。探针 87 → **89 项**。

### 验证

探针 89/89；全量回归 **61/61**（tree 52 + inst 9，`[FAIL]`/Traceback 0）；i18n 审计缺译 0。

## v1.0.21（重排为五步：导入 → 预处理（去边框）→ 生成预览图 / 框选改裁切 → 参数 → 导出）

**用户口径**（2026-12-15）：「我没有看到去边框的功能键。我原来的设想是先导入照片
> 预处理（去边框）照片 > 生成预览图 > 修改预览图 > 设置参数」。

### 为什么之前"看不到"

v1.0.20 的去边框按钮塞在「第 1 步 · 导入照片」的 `if props.image is not None:`
分支里：未载入图片时整块不渲染，而且"去边框"本身不是"选图"的一部分。这次把它
独立成**第 2 步 · 预处理（去边框）**面板，按钮**始终绘制**（未载图只给一句提示），
并把「生成预览图 / 修改预览图」补成真正可操作的闭环。

### 改动面

- **面板重排（`panels.py`）**：新增 `CSTACK_PT_preprocess`（挂在主面板下、紧跟
  `CSTACK_PT_main`）；步骤顺延为 1 导入 → 2 预处理（去边框）→ 3 参数设置 →
  4 后期处理 → 5 导出；四边滑杆收进「微调裁切」开关内（有裁切才显示），
  读数 `已裁 上X% 下X% 左X% 右X% ｜ 剩 W × H` 保留；
- **新算子 `cstack.crop_preview`（生成预览图）**：
  - `EXEC_DEFAULT`：按当前裁切生成预览图数据块（固定名 `CSTACK_crop_preview`，
    长边 ≤ 1024px，最近邻步长抽样）并绑到 `props.crop_preview`；同名重写不堆 `.001`；
  - `INVOKE_DEFAULT`：非后台时把所在 3D 视口切到 **图像编辑器**，居中贴合预览图，
    叠加 `draw_handler` 黄色框选线框，进入模态 —— 拖动框选保留区域、**松开鼠标即
    裁切并刷新预览图**，可继续拖框再裁；**回车**返回 3D 视口，**ESC / 右键**先取消
    拖框再退出；滚轮 / 中键被吞掉（避免缩放破坏居中贴合换算）；
- **纯逻辑（`core/autocrop.py`）**：新增 `select_ratios(crop, x0, y0, x1, y1)`（把
  预览图上的归一化框选叠加到旧裁切，再按单边 45% / 合计 90% 收敛）、
  `preview_array(rgb, crop=None, max_px=1024)`、`MIN_SELECT = 0.02`、
  `PREVIEW_MAX_PX`、`PREVIEW_IMAGE_NAME`；
- **`core/image_analysis.py`**：新增 `write_rgb_image(rgb, name)`（sRGB top-aligned
  数组 → bpy Image，同名先删旧图、尺寸随数组变）；
- **`props.py`**：新增 `crop_preview`（PointerProperty，指向预览图数据块），
  进 `_PRESERVE_ATTRS`（切语言保留）；
- **i18n**：新增第 2–5 步面板标题与预处理/预览模态全部文案的英文译文（缺译 0、
  占位符不符 0）。

### 验证

新增 `tests/t_probe_preprocess_v1021.py`（87 项，全合成图 + 固定数值）：
`select_ratios` 多例含恒真式与超限收敛、`preview_array` 裁切与下采样、
`write_rgb_image` 朝向与同名替换、面板顺序/标题/`_PANEL_LABEL_KEYS`、
预处理面板假布局实画（未载图/已载图/有裁切+微调展开）、
`bpy.ops.cstack.crop_preview('EXEC_DEFAULT')` 真生成裁后预览图（中心主体色、
四角非白边、同名替换、无裁切回整图、无图给错误提示并取消）、英文文案。

同时更新受步骤重编号影响的旧探针：`t_install.py`（操作符/面板清单 + 第 2/3/5 步
标题）、`t_probe_post_v115.py`、`t_probe_panel_v176.py`、`t_probe_r28.py`
（面板数 7→8）、`t_probe_blt_v161.py`（英文 `bl_label` 清单）、
`t_probe_layout_v1019.py`（版本号 1.0.21）。
全量回归 **61/61**（tree 52 + inst 9，`[FAIL]`/Traceback 0）；i18n 审计缺译 0。


## v1.0.20（照片去边框：只裁四周连续边带，不做抠图）

**用户口径**（2026-12-14）：「继续开发照片去边框功能」；识别对象选「非主体的
内容」，交互要「一键自动 + 可微调」，只做正面图。

### 为什么不是当年那个「去背景」

v1.12.0–v1.13.0 内置过去背景（背景做成透明），v1.14.0 移除，README 留的结论
是：抠图判据对**羽化边**与**贴边主体**先天误判，会把主体边缘啃掉一块。
这次改成**裁切**：从四条边分别往内数"连续的同色带"，遇到第一个不是边带的
像素行就停。主体内部的背景原样保留；主体贴着某条边时，那一侧根本不存在
"边带"，结构上就不可能被啃 —— 旧算法的死因被绕开，而不是靠调阈值。

### 判据（`core/autocrop.py`，纯 numpy，不 import bpy）

1. 参考色 = 最外 2% 条带的逐通道**中位数**（吸收 1px 的 JPEG 脏边/扫描黑线）；
   该条带必须"多数像素贴着参考色"（内点比例 ≥ 0.6），否则这条边无边框；
2. 逐行/列判定：与参考色的平均通道差 ≤ 0.06 **且** 行内标准差 ≤ 0.12；
3. 允许跨过 **1** 条脏行，但脏行**不计入带长**；
4. 带长 ≥ 3px 才算边框；带内侧若与带"同色同纹理"，判定为画面内容、不裁；
5. 单边上限 45%，四边同时触顶再按 90% 收敛，有效区域不小于 8×8。

### 改动面

- 新增 `core/autocrop.py`（detect / crop_box / crop_size / ratios / apply_crop）；
- `image_analysis`：新增 `read_source_rgb`（整图 sRGB，供检测）与 `effective_size`
  （裁后尺寸），`read_image_grid(..., crop=)` 在降采样**前**裁源像素；
  读图只经 `_source_array` + `_to_rgb` 一处，检测与采样不会看到两份不同数据；
- `generation._prepare_grid` 传 crop；`_grid_of` 用**裁后**长宽比（否则裁掉白边
  后画面会被拉宽填满）；
- `operators`：新增 `cstack.autocrop` / `cstack.crop_reset`；`_fit_output_size`
  按裁后尺寸换算；**换图自动清零裁切**（旧比例套到新照片会静默裁错）；
- `props`：`crop_left/right/top/bottom`（0~45%，subtype PERCENTAGE）+ `crop_tweak`，
  全部进 `_PRESERVE_ATTRS`；`as_params()["crop"]` 是全链路唯一来源；
- `panels`：第 1 步加「自动去边框 / 还原边框」+ `已裁 … ｜ 剩 W × H` 读数 +
  「微调裁切」四个滑杆；「预估像素柱」改按裁后尺寸算；
- i18n 新增 19 条（361 键 / 620 译 / 缺译 0 / 占位符不符 0）。

### 验证

新增 `tests/t_probe_crop_v1020.py`（47 项，全合成图 + 固定 seed）：
白框 8px 四边、上白下黑、拍立得白框、满图纹理、贴边主体、木纹底、
全白图（判 0 而不是裁 45%）、上限封顶、脏边、矩形换算、
`read_image_grid` 真的按 crop 采样（裁后首格是主体色、不传 crop 首格是白边）、
`as_params` 链路、主面板 draw 真跑一遍、英文文案。


## v1.0.19（面板版式：悬停说明取消 / 参数在上说明在下 / 质量等级精简）

**用户口径**（2026-11-28，三条截图 + 一张手绘版式）：

1. 鼠标扫过「模型选择」下拉时弹的说明框**全部取消**，五种模式都要取消；
2. 「模型与尺寸」重排成：模型选择 → 分辨率 → 最长边尺寸 → 外框层数
   → 这个模型的特点 → 最长边读数 → 总厚读数；
3. 质量等级去掉标题里的「（三选一）」和「档位越低越省料 …」那一行。

### ① 下拉悬停说明整块取消

`props.mode` 的 `description` 与 `_mode_items()` 里 5 个枚举项的第三列**全部置空**
（Blender 对空 description 不弹提示）。理由：这段文字在鼠标扫过下拉时糊住半个
面板，而同样的信息本来就以 INFO 行的形式常驻在参数下方 —— 属于重复展示。

副作用（预期内）：`_mode_items` 不再拼接每项的长描述，i18n 里对应的 5 条英文
长描述变成死条目（保留不删，避免误伤动态取键）。

### ② 「模型与尺寸」改成"先参数、后说明"

旧版顺序是「模型选择 → 1~2 行说明 → 分辨率 → 最长边 → 外框 → 外框读数 → 总厚」，
说明夹在中间，把三个真正要调的参数推到面板下半屏。新顺序：

| 位置 | 内容 |
|---|---|
| ① | 模型选择（下拉） |
| ② | 分辨率 / 最长边尺寸 / 外框层数（三个参数连成一组，明信片的厚度与反面图紧跟其后） |
| ③ | 这个模型的特点（1~2 行 INFO，文案一字未改，只下移） |
| ④ | 最长边读数：`最长边 100.80 mm（设定 100.00 ＋ 外框 2×0.40）｜ 长边约 96 格 · 约 26,688 个像素柱` |
| ⑤ | 总厚读数：`总厚 1.20 mm ｜ 叠色层 0.80 ＋ 底板 0.40` |

- ④ 由旧版**两行**（外框换算 + 总厚里的像素数）合成一行：成品尺寸、外框算法、
  格数、像素柱数一次看全；外框 0 层时不写括注。
- ⑤ 按用户手绘例图补回"钱花在哪"的构成，全部取自 `C.thickness_split()`
  （唯一厚度链路），面板不自己算：

| 模式 | 读数 |
|---|---|
| 全色平板 | 总厚 2.00 mm ｜ 叠色层 1.60 ＋ 底板 0.40 |
| 叠色浮雕 | 总厚 2.80 mm ｜ 叠色层 2.40 ＋ 底板 0.40 |
| 明信片浮雕 | 总厚 2.80 mm ｜ 正面 1.80 ＋ 反面白 1.00 |
| 双面平板 | 总厚 1.20 mm ｜ 叠色层 1.20（两面各 0.60） |
| 单面平板 | 总厚 1.20 mm ｜ 叠色层 0.80 ＋ 底板 0.40 |

- 明信片的说明原写「正反两种厚度在下面分开设」，厚度项上移后改成「上面」。

### ③ 质量等级精简

标题 `质量等级（三选一）` → `质量等级`（下拉本身就是单选）；
`档位越低越省料：色块更大、换色更少、细节更少` 整行删除 —— 上一行已经在报
当前档的换色次数与平均色差，档位越高越费料是常识。

### 回归

新增 `layout_v1019`（44 项）：用**录制式假布局**把五种模式各画一遍，核对
参数顺序、说明是否在参数之后、读数顺序、外框 0 层、总厚与 `thickness_split`
逐位一致、英文界面无残留中文。`t_probe_r27` 的"模式长描述有英文"改为
"枚举描述必须为空"，`t_probe_r61` 的 D2 改为校验新的两行读数。

## v1.0.18（修导出内存耗尽 / 失败不再留残包）

**用户反馈**（2026-11-24）：点「一键生成并导出」后弹窗只有「导出失败」四个字，
底下的提示栏写着「报告: 错误」，现场留下一个 **615 字节的 `111.3mf`**。

### 根因

那个 615 字节的包里只有 `[Content_Types].xml` 与 `_rels/.rels`，**模型主体没写进去**
—— 失败发生在写 `3D/3dmodel.model` 这一步。而抛出的异常消息是空的
（`str(MemoryError()) == ""`），`_fail` 里 `"%s" % exc` 拼出空串，界面上就只剩标题。

内存为什么会爆：旧实现先把上千万个 `<vertex>/<triangle>` 小片段堆进 list，
再 `"".join` 成**一整个 XML 字符串**，`zipfile.writestr` 又 UTF-8 编码出**同样大的
一份 bytes**。峰值约为 XML 体积的 3~4 倍：

| 网格规模 | 模型 XML | 旧实现 Python 峰值 | 新实现 |
|---|---|---|---|
| 18 万三角 | 17 MB | 0.12 GB | 0.06 GB |
| 392 万三角 | **364 MB** | **2.69 GB** | **1.28 GB** |

本机 15.7 GB 内存，生成完模型后只剩 4.5 GB 可用，导出时再要 2.7 GB 就撞墙。

### 改法

1. **流式写 XML**（`exporters._XmlEmitter`）：片段攒到 256 KB 就交给 `zipfile` 的
   成员句柄，不再拼整串、不再多一份编码副本。同一份 392 万三角网格，
   **模型 XML 与旧实现逐字节相同**（364,014,641 B），`model_settings` /
   `project_settings` 也逐字节相同 —— 只省内存，不改产物。
2. **不用的顶点块不再预拼**：`v_block` 以前无论拆不拆部件都会先拼一遍，
   "按颜色拆部件"（拓竹模式默认）根本用不到它，纯属白占内存。
3. **`.part` + 原子改名**：先写 `xxx.3mf.part`，全部成功才 `os.replace`。
   中途失败不会留下切片器打不开的残包，也不会破坏已经存在的旧 3mf。
4. **错误消息不再为空**：`MemoryError` 单独提示「内存不足，导出已中止（不会留下
   残缺文件）…分辨率调低 1~2 档后再试，模型不用重新生成」；其它异常若消息为空，
   至少显示异常类型名。
5. 新增回归 `export_atomic_v1018`（8 项）：写一半失败不留残包、不破坏旧文件、
   异常必须透传、空网格报可读错误。

## v1.0.17（删掉全部内存提醒 / 分辨率悬停改口径 / 中英文全量校对）

**用户口径**（2026-11-22，三条）：① 删掉参数面板里的红色「内存较紧」警示语；
② 分辨率悬停说明改成「分辨率越高，细节越高；生成模型时耗费更多的时间和系统内存」；
③ 生成结果里也不要出现「内存较紧」等字样 —— 别人的电脑可能内存更多，不需要提醒。
最后要求**全量校对代码与中英文文本**。

### ① 面板不再有任何内存警示

`panels.py` 里「内存较紧：预计 X GB，本机预算 Y GB / 仍按第 N 档生成」整块删除。
预算与峰值估算仍在（`C.est_peak_bytes`），但只写进 `res["mem"]` 供调试，**不上屏**。

### ② 分辨率悬停说明只留一句代价

删掉四行档位表 + 「11、12 档内存吃紧也不降档」的辩解，改成：
「分辨率越高，细节越高；生成模型时耗费更多的时间和系统内存」。
档位与格数的对应关系不再塞进悬停（下拉里逐个档位已经写清「第 N 档：长边约 X 格」）。

### ③ 生成结果不再提内存

`operators.py` 里那条 `⚠ 内存较紧：预计峰值 … 不会降档` 的 `detail_text` 与
`report(WARNING)` 一并删除；`generation.py` 里对应的控制台提示
`[cstack] 注意：预计峰值 …` 也删掉。`over_budget` 字段保留（内部诊断），
不再有任何用户可见输出。

### ④ 中英文全量校对

写脚本按 AST 扫全部 `I.t(<常量>)` 调用（345 个键）与 `_ZH2EN`（589 条）比对：

- **缺英文翻译 0 条**（此前 38 条：v1.0.14/15 改写模式说明、面板提示、
  底板/厚度/凹刻等悬停文案时只改了中文，英文表没跟上，英文界面会露中文）；
- **占位符不一致 0 条**（逐条比对 `%d/%s/%.2f` 的类型与顺序）；
- 已删除功能的旧文案（内存警示、墙层数旋钮、混色模型固定、1000 格上限）
  在**仍在使用的键**里 0 残留；
- 补上两处**不走 `I.t` 的运行时文案**：`raise ValueError` 的「图片没有有效像素」、
  质量报告里手动拼接的「边界边 / 非流形边 / 零面积面」缺陷行 —— 这两句此前英文
  界面会直接露中文；
- `status_text` 的默认值原本写死中文「尚未生成」（`StringProperty` 的默认值不经
  `I.t`，英文界面会露中文），改为空串，由面板用 `I.t("尚未生成")` 兜底；
- 映射表里另有 244 条**已无任何源码引用的历史条目**（改名/删功能留下的），
  不再被任何界面命中，保留不影响运行，未做批量删除以免误伤运行时拼接的键。

### ⑤ 发布合规

- 新增 `THIRD-PARTY-NOTICES.md`：说明 `resources/bambu_a1_template.json`
  是从 **Bambu Studio（AGPL-3.0）** 导出的工艺预设快照，AGPL v3 第 13 条允许
  与 GPLv3 组合作品分发；同时声明与 Bambu Lab / 拓竹无隶属关系、商标归其所有者；
- 安装包随附 `LICENSE` 与 `THIRD-PARTY-NOTICES.md`（分发含 AGPL 文件时
  必须附许可文本），zip 条目 23 → **25**。
