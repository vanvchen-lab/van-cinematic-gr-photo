# 技术与复测

常用参数：`--fit crop|pad`（裁切填满或加边不裁，pad 的照片比例可能不同于目标画布）、`--focal-y 0.4`（纵向可移动量的 40%）、`--strength 1.0`（调色强度）、`--grain 1.0`（独立颗粒倍率）、`--vignette 1.0`（暗角倍率，随调色强度生效）、`--strip-bars`（先剥已有黑边）。

实测基础环境：Python 3.12.3、Pillow 10.2.0（含 LittleCMS）、NumPy 1.26.4。fresh clone 先在仓库根目录跑 `./setup.sh`（Windows `setup.ps1`）：建 `.venv`、装锁定依赖、下载已核验模型与 CJK 字体、补齐 Linux EGL/GLES，并以 `--self-check` 加冒烟出图验收；`--core` 装 Pillow、NumPy 与可选 pillow-heif；自检会单列 HEIF 状态。解释器优先用仓库 `.venv/bin/python`，其次本机固定 venv，最后才用有 Pillow、NumPy 的 python3。没有环境时先装，不要跳过调色直接交图。

- XPan 与 Univisium 默认向右旋转90°交付，便于手机竖屏全屏观看。`--no-deliver-rotate` 可保留横向文件，`--presentation phone` 仍表示厚黑边手机呈现。Portrait195 与 Portrait20 默认不旋转。不要在默认交付后手动再转。

## 智能裁框与接缝实检

独立环境：fresh clone 用 `./setup.sh` 建的仓库 `.venv/`；本机固定环境为 `~/.venvs/van-cinematic-gr-photo/`（Python 3.12），两者等价，下文 `PY` 指按上序选出的解释器。在 skill 目录运行下列命令。优先在预览和正式首次裁切都加 `--studio`，旧入口可用 `--smart-crop --require-protection`，人工指定焦点时去掉它。原命令默认行为不变。

- 参考 [Smartcrop](https://github.com/jwagner/smartcrop.js) 的窗口评分、[U²-Net](https://github.com/xuebinqin/U-2-Net) 的多尺度显著性思路。沿用 Pillow 与 NumPy，无新增模型。自动配方始终按实际裁后、调色前画面排名。用 `python3 scripts/test_composition.py` 检查层次和自动配方一致性。
- OpenCV contrib 4.11.0.86 在 merge 贴回后自动独立检查每条接缝两侧各最多 160 列。LSD 线段水平跨度至少 16 px、端点距缝不超过 6 px，外推交点差超过 4 px 或角度差超过 8° 且无其他匹配时输出 WARNING 和 unmatched_y。单独的线段告警记录后放行，交付前复查。窄区 skipped、无候选 NO_EVIDENCE 均不能判定连续，曲线、短线及近竖直线需放大检查。
- 模型在 venv 的 `models/`，文件为 `blaze_face_short_range.tflite`、`hand_landmarker.task`、`selfie_multiclass_256x256.tflite` 与 `face_detection_yunet_2023mar.onnx`，由 setup 按官方源下载并核对 SHA-256；YOLOX 模型随仓库在 `models/`。CJK 预览字体在 venv 的 `fonts/`（系统已有 Noto/苹方/微软雅黑时不下载）。Linux 缺 EGL/GLES 时 setup 把 libglvnd 库解包到 venv 的 `usr/lib/x86_64-linux-gnu/`。运行时本地模型推理，不下载模型；完整档 SDK 的版本/依赖/断网证据按 installation.md 独立核实。无 venv 时使用有 Pillow、NumPy 的 python3。缺 MediaPipe 或模型时告警，保留能用的检测器和显著性评分，必须手工核对必保区，必要时改手动焦点或扩图。缺 OpenCV 时保留 RGB 与清晰度检查，人工查线条。
- 基础复测用 `python3 scripts/test_vision.py`。完整复测用 `"$PY" scripts/test_vision.py 样图目录`，目录放来自 `https://storage.googleapis.com/mediapipe-assets/` 的 portrait.jpg、right_hands.jpg、woman_hands.jpg。另跑文末三项回归，重烘可在临时副本进行。

## 借鉴优化（2026-12-20，darktable 等高星项目）

- **Sigmoid 色调映射**：亮度分离压缩（darktable filmic/sigmoid 思路），高光滚降不发灰、饱和色不溢色，替代纯 S 曲线。
- **四路调色**：阴影青（teal）、中间调暖（mid）、高光暖（warm）独立控制，golden/portrait 中间调带琥珀不涨饱和。
- **Halation**：强高光红橙光晕（胶片基底反射），neon/bleach 最强，招牌灯牌边缘渗红。
- **颗粒升级**：参考宽 1590px 的 1、3、7 像素三档混合，当前空间滤镜按实际内容宽度缩放，随亮度变幅，彩色配方另加 0.14 倍独立染料纹理。用 scripts/test_spatial_resolution.py 及 [四宽空间验收](spatial-resolution.md) 验证，已接入 quick/full，legacy/original-gamut 不变。
- **3D LUT**：`luts/van-<配方>.cube`（33³，`scripts/bake_luts.py` 重烘），供剪辑软件作近似调色，未在剪辑软件实测；颗粒/暗角/halation/天空蒙版是空间操作，烘不进 LUT，视频里另加。
- **参数蒙版**：天空=上部+蓝>红+中亮度，肤色=红>绿>蓝+中低亮度，植被=绿>蓝红，定义统一在脚本 grade()，调阈值改一处。

## 大图性能等价与实拍约束

- 不降有效内容分辨率。RGB 三通道 max/min/ptp 用等价向量运算，非RGB形状保持原运算；行带并行不改变绝对坐标、种子、公式和空间蒙版。默认至多2个行带工作者，支持 VAN_RENDER_WORKERS=1..4，按 CPU、内存、2GiB预算及128MiB安全余量自动退让；内部数值线程 VAN_NUMERIC_THREADS=1..8，历史、原色域、静态 LUT 及 narrow-bands 仍串行。资源不足不缩图。
- Studio 阈值96轮廓外包围框只跳过数学上不可能影响锁的区域，模型输入、原图坐标、保护合同保持；完整 Selective 保留原分辨率边缘精修。人工蒙版与原区贴回不降采样、不重画。
- 相同实拍、同剪裁/画幅/宽度/模式/配方/强度/种子及可比计算负载，分别记录完整CLI时间、峰值内存、输出尺寸、解码RGB、审阅标记。经典固定裁框与Studio人物保护是两条不同验收路径，不把保护预算拒绝或跳过模型计为加速。运行 scripts/test_performance_contract.py 及同尺寸实拍回归，Film Grit 913/1320/1860/3286 颗粒尺度/强度不退化，LUT和普通/R+历史不变。
- 配方与肤色复验按场景源固定区域、全局光色、面部与颈手连续、衣物纹理和端点风险一起判断。彩色浓度、低调主体可读及复古材质均需独立盲评，而非仅判断平均饱和度或机械锁肤。

## 审计验收与复测

- 输出前检查原片、生成图、元数据和全部目标，拒绝输入别名和输出符号链接。已有普通文件须显式 `--overwrite`。先暂存，批量发布见下文。焦点、left-frac、HDF、DRC、clarity 取有限值 0–1，倍率非负；width 为 0 表示原尺寸，指定宽度须能形成至少一行。crop 超过裁后宽度退出 2，pad 只缩小或补边。source、content、canvas 分别是构图输入、有效内容和加框前画布尺寸。
- 原片与生成图转正后按嵌入 ICC 转到 sRGB，未标记按 sRGB 处理，无效配置报错。照片、预览与扩图 PNG 嵌入 sRGB，灰度蒙版除外。原区哈希和零差异以转换、去边及校正后的基准为准。旧配置基准不符时重建画布。
- 预览可用 VAN_CJK_FONT 指定字体路径列表（系统路径分隔符）。未设置时依次尝试 Noto、苹方、微软雅黑。缺字时查看 WARNING font 的双语对照。
- 预览和正式版共用裁框、宽度和调色，pad 在调色后补黑。预览仅缩小内容，不展示边框或手机旋转。默认叠三分网格，`--grid none` 看净图，另可选 golden、diagonal、fibonacci。正式版默认无网格。
- 联系表 TOP 1 按原图与构图联合推荐顺序显示，分数相同时依配方顺序。tone 对接近黑白截断的比例、均亮偏离 90 和标准差偏离 52 扣分。comp 用明暗反差重心到最近三分点的距离评分。两者仅作参考，人工复核主体、视线和裁边。
- 预览 TOP 1 与成片在补边前比较原图和调色图。8 位亮度低于 5 或高于 250 的面积若单侧净增至少 5 个百分点，stderr 输出 WARNING tone=shadow 或 highlight。检查脸、暗衣与文字，按需降低强度或暗角。原图本就很暗或亮时仍应目检。此提示不改变排序和保存。
- EXIF 自动转正后输出方向。竖图带成对侧边时提示 possible-phone。先看文字、人物和地平线判断朝向，提示不会自行决定左右转。
- 扩图强制 PNG。新增宽度占比 max(0, RH/W−1)，900×1600 到 2:1 增加 255.6%。`--left-frac 0` 全扩右侧，1 全扩左侧，默认平分。分步时首轮加 `--target-width 1800`，每轮 merge 验收后用该轮无损结果做下轮输入。最终宽度达标才 frame。
- merge 生成图尺寸必须与 meta 画布完全一致：生成时缩小过画布（如 2656×998），merge 前先把生成图放大回 meta 的 canvas 尺寸再 merge，否则报 invalid dimensions 直接拒绝（2026-12-21 实测）。
- merge 使用同一输入及相同去边、校正参数。检查尺寸、坐标、原区 SHA-256 和亮度对齐，全图、两侧各 32 列及紧邻接缝的 8 列按结构搜索最多 ±16 px，拒绝明显错位。低纹理或结构不确定时依 manual review 提示人工对齐。整块贴回并回读，changed_pixels 和 max_delta 必须同时为零。接缝各取最多 16 列，逐行 RGB 均值的平均绝对差大于 24 或横纵梯度强度差大于 12 打印 WARNING。跨缝跳变超过 36 且超过邻域中位梯度四倍、三列内回落并连续至少 8 行也报警，stripe_rows 为最长连续行数。按下文分级处置，未报警也要在 100% 和 200% 检查几何、重影和主体。
- DRC 限制黑位抬升，清晰度以当前亮度和邻域极值限幅，最后统一加粒。黑白配方以灰度混合。LUT 固定曝光适配，跳过空间操作。烘焙先逐节点验证乱序不变与文件回读。
- 配方族影调单独验收。GR/Positive 族检查扎实黑位、红橙密度和天空防偏紫，`film_grit` 检查抬黑、压高光、墨绿暗部、琥珀高光和粗颗粒可见度。人物复核优先看脸、颈部、手、发丝与服装纹理，不能只看全局统计。
- 在 skill 目录依次运行 `python3 scripts/bake_luts.py`、`python3 scripts/test_cinematic_frame.py`、`python3 scripts/test_audit.py`。最后一条可追加审计批次目录，按 scripts/batch.json 逐张检查，缺失及未列样本单报。固定图集按种子 7 和规则生成，无需另存原片。


### 第四轮验收说明

- 运行 `python3 scripts/cinematic_frame.py --self-check` 查 CMS、字体、模型、原生库。模型和 EGL/GLES 目录可用 VAN_MODEL_DIR 和 VAN_NATIVE_DIR 覆盖。缺 CMS 时帮助仍可用，处理拒绝。先把 I、I;16、F 灰度按明确的满量程和传递函数转换到 8 位 sRGB。非不透明像素须先合成。边长上限 32768、面积 5000 万像素，按每像素 40 字节另加 192 行每像素 480 字节估算，超过 2 GiB 先缩小。估算不保证进程峰值。strength、grain、vignette 上限分别为 3、8、4，bar-scale 上限 32768。
- `--width` 控制 frame/preview 内容或 pad 画布，`--target-width` 只管本轮扩图。默认奇数多留右侧，显式 left-frac 按最近偶数舍入规则取整。900×1600 到 XPan 新增 372.9%。先排除不可扩侧，双侧不可扩时锁住边缘主体，用小步、分区补背景，保持目标画幅。按横向补宽 v2 或竖屏及上下补高 v3 meta 的 paste_x、paste_y 和本轮尺寸填写生成的双语模板，旧 meta 重建。merge 继承画幅，显式冲突拒绝，后续 frame 单独指定同一格式。原样画布拒绝，每侧近黑像素达一半提示人工复核。分块检查色度，重复纹理、缩放、超过 ±16 的偏移必须人工检查。16 行滑窗色差下四分位数超过 48 时另报 local_band 半开行段。
- 四件套的 _meta.json 和 LUT 的 manifest.json 最后发布。并发读取先取清单，再按 generation 读取同目录下隐藏版本目录中的文件并核对 files 摘要。平铺路径兼容旧调用，逐文件替换，普通异常回滚。勿并发写同一组路径。旧版本保留照片副本，确认无读取者后可清理过期版本。中断或磁盘故障请用完整版本恢复。
- `--smart-crop --require-protection` 要求人脸、手和身体检测器都运行成功，零检出仍须人工复核。VAN_YUNET=1 仅在 MediaPipe 人脸失败时试用 YuNet，不能保手或全身。权重来自 [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)，文件 face_detection_yunet_2023mar.onnx，SHA-256 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4，MIT 许可随 venv 模型存放。无需在线推理。
- LUT 输入输出为全幅 sRGB 编码值 0–1，默认按 i/32 精确取样，float32 计算，输出保留六位小数；仅旧色域兼容烘焙沿用 8 位节点；不含暗片自适应、空间蒙版、辉光、颗粒、暗角、HDF、DRC、clarity。BT.709 限幅信号先还原全幅、逆传递到线性再编码 sRGB，套表后按目标反向转换。离线验收 `"$PY" scripts/accept_colour.py` 使用 colour-science 0.4.6、opencolorio 2.6.0、scikit-image 0.26.0。单独运行 `python3 scripts/test_revision.py`。测试须关闭 -O；设置 VAN_NO_ROTATION=1 可跳过涉及旋转的旧用例。

实片复测用 `python3 scripts/accept_composition.py 批次目录`，对所有 in-*.jpg 比较 2:1 裁框与转置后的 1:2 裁框及诊断，排除检测器差异。用 `"$PY" scripts/accept_brands.py 批次目录` 检查 480 px 输出的场景标签、自动与手选像素一致性及四张联系表首选。场景命中率只衡量标签一致性。

快速回归运行 `python3 scripts/test_rules.py` 和 `python3 scripts/test_composition.py`。品牌测试在临时目录分别重烘原色域和默认色域，验证历史哈希、当前 LUT 字节与清单内容，忽略随机生成的 generation 名称。统一复测入口为 `python3 scripts/run_tests.py --batch 批次目录 --venv-python "$PY" --fixtures 样图目录`。省略可选参数时明确列出跳过的套件。使用 VAN_NO_ROTATION=1 时仍检查已有手机样本的方向提示。


### 第五轮修复与复测

- `photo_ratio`、`canvas_ratio` 分别为照片和加框前画布的实测宽高比。XPan 补 RGB 0，Univisium 补 RGB 14。横版默认按手机档厚度乘 0.25。bar-scale 数值合法仍须满足最终画布预算。
- `margins_ltrb` 按交付方向给出左、上、右、下总边宽，`photo_rect` 是交付图的照片半开矩形。已确认旧框可用 `--photo-rect 328 54 1648 933` 精确还原旧 Z1 的照片区，坐标相对 EXIF 转正后、校平前。不能与 --strip-bars 同用。未知夜景保守判断，未剥离时提示人工确认。去边不能还原调色前像素。
- 对齐检查逐通道遇到完全相同的数组直接返回，亮度一致仍需检查色度。接缝另按 32 行窗口、16 行步长，在两侧跳过 12 或 30 列，各取 20 或 40 列并与同侧外带比较色度和纵向梯度。空间不足时跳过该尺度。wide_band 记录内容区半开行段。线段、色带、细条或清晰度任一报警，该侧最终均报 WARNING。自然纹理也可触发，未报警仍须看图。
- 新回归 `python3 scripts/test_fifth.py` 已接入 run_tests.py。指定 --batch 后汇总 ran、missing，缺样为 PARTIAL，追加 --strict-batch 后缺样退出非零。实片按清单合成图、三张指定夜景和最多六张匹配手机样本计数。

### 第二轮调研落地与复测

- 预览和正片均可用 `--smart-crop --focal-rect L T R B`，按转正、去边、校平后的全图半开像素坐标指定一个软框。先满足人脸与手硬框，只在距最高分不超过总显著量 0.5%（总量最低按 1）的候选内最大化交叠面积，同面积按原评分。缺省沿用旧评分，单一合法框不移动。手动 --focal-x/y 仍是行程比例。软框不能保护全身。
- `scripts/accept_seams.py` 仅对原片完整图块做离线破坏试验。例：在上述环境用 `"$PY" scripts/accept_seams.py input.jpg 260 680 --tool "$(dirname "$PY")/ssimulacra2"`。中心左右上下各留 160 px，选有纹理的区域。依次输出无损、右半下移 1/2/4 px、双影、局部模糊的分数与原报警。无损应接近 100，受损应低于无损，负分有效。无真值的实景扩图仍走 merge 和人工检查。运行回归前 `export VAN_SSIMULACRA2="$(dirname "$PY")/ssimulacra2"` 可启用合成线缆与建筑夹具，缺省明确跳过外部工具。
- 37 份普通 LUT 与 37 份 rich-v3 LUT 的输入输出编码、强度、适用配方与排除项按文件名记录于各自 luts/manifest.json 的 profiles。多尺度颗粒和暖晕宽尾只在照片渲染时计算。单测 `python3 scripts/test_gh2.py` 已并入 run_tests.py。


## 接缝分级和重扩（2026-12-21）

merge 在写入前检查。最终 frame 加 `--seam-meta 本轮画布_meta.json` 再检查调色及缩放后的内容。请直接输入本轮 merge 的无损成片。先核对格式、屏幕参数、原区像素摘要与画布摘要，再按成片尺寸换算接缝。缩小到任一扩展侧不足一个输出像素时增大宽度。没有 meta 的普通 frame 不知道缝的位置。左右或上下独立记录到 stderr，批处理请保留日志。以最严重的一侧决定整张图。

- `severity=ok` 表示现有检测未触发。skipped、NO_EVIDENCE 仍要看图。
- `severity=minor` 保留 WARNING 并允许保存。包括单独的线段、局部带、宽带、均值差告警、清晰度差 (12,14] 且 jump≤12 及 8–39 行细条，若同时达到下列条件则升级。
- `severity=rework` 满足任一条件即退出 2，拒存且不覆盖旧文件。连续回落细条 ≥40 行，或清晰度差 >14 且贴缝内带、相邻跳变或连续细条支持，或清晰度差 >12 且 jump >12，或 RGB 带差 >24 且 jump >24，或下述沿缝错移证据成立。jump 取贴缝两像素三通道绝对差的均值，再沿缝取中位。竖图按列计，比较使用未舍入值。依据日志中的 side（seam=left/right/top/bottom）从上一轮无损基准重扩问题侧，再 merge 和复查。不要交付残留旧文件或通过省略 meta 绕过复查。

缝长至少 64 px、两侧各至少 3 px，且贴缝两列均有变化时，去掉两端各 8 px，在 ±8 px 内找误差最小的偏移。metric=mean 先对 RGB 求均值再取绝对差，rgb 先逐通道取绝对差，capped 将逐通道绝对差封顶为 12 再求均值。后两项能发现平均亮度近似的异色边界。每种指标的 gain 为 ±1 px 内最小误差除以全搜索最小误差（分母最低 1）。mean 或 rgb 在 |offset| 为 4–7 px 且 gain≥1.6 时拒存。capped 在 |offset| 为 4–8 px 且 gain≥1.3 时拒存。搜索边界的单独 mean 或 rgb 强信号仅报警，避免自然斜线误拒。日志优先显示触发拒存的指标，同级取 gain 最高者。重复栅格、单一斜边可能误报，平坦区域和短局部错移可能漏报。

- 复测用 `"$PY" scripts/accept_finish.py 批次目录 新建结果目录` 及 `"$PY" scripts/accept_brands.py 批次目录 --enhanced`。前者强制验证完整模型和纯像素两条路径，后者核对 CLI 自动和手动结果。参数和边界见 references/scene-grading.md 末节。

缝长达到 240 像素时另检查左右各一对相邻列的纹理位移。只有两边斜率一致、跨缝相对位移至少 3 像素、匹配误差改善同时超过相对与绝对阈值时，才以 local 标记严重错位。沿纵轴扩图时交换行列。多轮和缩小情形见 [扩图复检](repair-checks.md)。

## 补充回归

以同一专用解释器执行。批次目录由本地原片组成，程序不上传照片。用 `scripts/accept_formats.py` 检查纯像素四幅原始意图与配方族，单列裁后识别。用 `scripts/accept_framing.py` 检验实际模型四幅流程，扩图待生成独立记录。用 `scripts/accept_history.py` 和 `scripts/accept_repair.py` 传入多个实拍文件，分别检查已知背景复原和人为标记的局部修复。测试不能代替真实生成结果的人工验收。

参考 [Smartcrop.js](https://github.com/jwagner/smartcrop.js) 的构图候选比较，MIT，调研快照 12,961 星。可选深度估计采用 [MiDaS](https://github.com/isl-org/MiDaS)，MIT，调研快照 5,406 星。星数会变化。未导入外部品牌 LUT。

## 严格自检与版本核对

- `--self-check` 可用于基础安装的诊断。完整工作流运行 `--self-check --strict`，按退出码判断。它检查 CMS、FreeType、中文预览字体，实际调用脸部、手部、YuNet、YOLOX、人物分割。发现 MiDaS 权重时一并推理。测试输入只验证模型可执行，零检测不保证照片里没有人。
- `--studio` 是初始处理入口。首次裁框时，检测器错误会终止严格模式。用户已指定只裁切时禁止调用生成工具，遇到 pending 状态须说明无法完整容纳主体，保留原图。明确要求加边时使用 `--fit pad`，不同时启用智能裁切。
- `python scripts/verify_luts.py --rebake` 在临时目录重烘 37 份默认和 37 份 rich-v3，按文件核对哈希、参数清单与活动快照。输出 inactive 只列出旧版本，不删除文件。发布包只带当前清单指向的快照。变更逐像素参数时先备份，重烘并发布两组，再做一致性核对。仅改空间效果时，临时重烘应与现版逐项相同。
- `WARNING local_clip` 以约 12×12 个区域比较新产生的亮度或单通道端点。局部亮度严重剪切比例达到 8% 或任一通道剪切像素达到 18% 时复查。区域有相互重叠的剪切时按像素去重。警告并非自动判定不合格，须对照原片看所涉主体和光源。

## 人物细节与可选依赖

以专用解释器运行 `python setup_env.py --venv /path/to/venv --matting` 或在默认环境使用 `./setup.sh --matting`。可和 --depth 同装，需要完整环境。安装会联网取 [MODNet 的 ONNX 转换](https://huggingface.co/Xenova/modnet) 及 onnxruntime 1.22.1，照片仅在本地处理。原项目 [MODNet](https://github.com/ZHKKKe/MODNet) 为 Apache-2.0，模型修订和 SHA-256 分别固定在 setup_env.py 和 scripts/matte_config.py。自检应有 modnet inference OK。没有权重时使用原有 MediaPipe。权重损坏要修复环境，不可忽略自检错误。

对自动分割的图片，在最长边 1024 的范围内用第二个模型复核。以两张蒙版各自超过半透明的像素为分母，交集占主蒙版不足 80% 或占细节蒙版不足 75% 时沿用主蒙版。局部覆盖不足 72% 的独立连通区保留初始判断，仍需逐人检查。两者都可能误收背景。对饰品、小物、孔洞和透明材质须回看原片，优先用 --subject-trimap 修正。指定人工主体蒙版时不走双模型推理。

复核顺序为严格自检、脚本单测、带模型的实际预览及成片、全量回归。用 `python scripts/test_matte.py` 检查主体遗漏、背景误收和预裁切保护。再用 `python scripts/accept_framing.py 批次目录` 按四种画幅统计，pending 单列。构图质量和品牌识别须另看隐藏名称的样片。单测与标签命中不能替代视觉检查。

`python scripts/verify_luts.py --rebake` 在临时目录独立复烘标准版和 rich 版，对照活动清单与文件哈希。可加 `--archive-to /外部目录/旧版本.zip` 将非活动快照另存到新压缩包并回读核对。不会覆盖已有压缩包，也不会删除快照。

## 测试断点续跑

quick、full 和 release 都可使用技能目录外的新目录保存每组日志与校验。先运行 `python scripts/run_tests.py --level quick --evidence ../van-quick-01`，中断后用原命令追加 `--resume`。运行环境、脚本、活动 LUT、测试素材或模型变化后，另建目录复测。恢复时仅复用退出码为零且日志校验匹配的项目。失败、缺失和损坏的记录重新执行。此前未保存证据的运行无法追加恢复。完整发布测试还要传入原图、模型测试素材、解释器路径，并为证据和中间图预留空间。

## v20 验收补充

- 安装与三张实拍回放见[安装与诊断](installation.md)。`scripts/check_rule_sync.py` 核对包内规则与运行时默认值，外部交接和记忆由人对照[核对清单](rule-sync-checklist.md)。
- 普通与 rich-v3 各含 37 张全局静态表，`selective` 依赖蒙版。当前 33³ 表用 float32 节点、六位小数、LF 换行。预览和成片直接运行脚本。渲染中的遮罩、亮度自适应、胶片光晕和颗粒无法放入静态表。旧 `original-gamut` 字节验证沿用历史格式。
- 开发时普通和 rich 均运行 `bake_luts.py`，再运行 `verify_luts.py --rebake`，在临时目录复烘并比对。分发时保留两个 manifest 分别指向的隐藏 `.generation-*` 目录。对解压包运行 `verify_luts.py --distribution`，该模式拒绝多余的历史快照。使用全新目录接收，不要把不同版本合并。
- 日间整体压暗、亮脸变化与有效蓝天色相按 `config/quality.json` 判定。运行时天空检查使用 Oklab。CIELAB 色相与 ΔE00 可作离线补充，两种色相角不能共用结论。遇到 `strength_review` 请查 `strength_regions` 和原图，处理后再交付。
- 接缝检查分别考虑纹理错位、整体曝光台阶、局部黑白条、连续边线及自然焦点过渡。小面积位移、沿真实亮边的局部曝光异常可能漏检，仍须人工检查。扩图日志 `added_ratio` 以原图面积为分母，`generated_share` 以扩后画布面积为分母。
- 统计回放须区分无需模型的像素裁切与严格保护的 Studio。后者的 `pending_generation` 只表示补景任务已生成。完整旧批次需要 `scripts/batch.json` 中的 15 张合成图、3 张夜景原片、6 张历史手机成片。缺少任意一张时不能签为完整通过。
- Windows 的 `accept_formats.py --checkpoint` 支持深层中文目录。临时记录和目标文件使用同一长路径，缓存继续核对输入与行内容的完整摘要。将证据目录放在 Skill 外。普通与 rich 回放分开记录，不混用。

## v21 复验

在含 OpenCV 的标准环境运行 quick、full 和 release，均纳入 overlay-portrait 测试。基础调色无模型降级另测。检查真实白字蒙版和复杂候选、显式保留、真实标识、主体冲突、蒙版外零改动、扩图后原区。检查带头盔、墨镜、逆光侧脸和无人的同色背景。只有真实 audit 日志、源文件清单与退出码齐全才可认定历史验收。test_evidence 用模拟数据检查验收流程。

## v22 安装交接

`scripts/accept_delivery.py` 支持 `--archive ZIP --archive-sha256 HEX --source-manifest SHA256SUMS`。用独立渠道确认的完整 ZIP 摘要和同源样本清单。清单按 SHA-256、两个空格、相对路径记录，文件名必须唯一。三张交接照片分别核对文件名和字节摘要，拒绝重复内容。未传清单不能据此证明同源。检查输出 `summary.json` 中的 `source_manifest_verified`、`archive_members_verified`、`review`、`pending`、`errors`。

待扩图会逐项检查四件套、活动快照、原图区像素与蒙版覆盖。交接脚本的 PASS 仅表示执行路径和已测约束通过。自动补景、接缝检查、人工审美和实际生产加载需要各自的证据。勿把临时画布列为成片。

固定配方、强度、取景、种子和身体手部证据时，`film_grit` 默认 `body_only`，增删脸框不得改变调色或颗粒。 检查 `colour_regions` 中的模式、人物证据和风险。比较同源蓝调、逆光、遮挡、多人、非真人及夜景，保留身体和手部保护。若有 `face_unassessed`，须独立检查肩背、手和颈部。

多文件发布按父目录串行。POSIX 用目录 flock，Windows 同一临时目录内使用路径摘要命名的字节锁。仅适用于配合该协议的本地写者。进程异常退出后先暂停写入，核对活动清单与快照，再检查 .van-stage-*/recovery.json 的目标顺序、新代号、原文件存在标志和 .old-N 备份。按最后完整清单校验后恢复平铺文件，保留故障目录以便复查。无清单或无备份时不要自动覆盖。选择记录单独锁住读改写全过程。
