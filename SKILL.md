---
name: van-cinematic-gr-photo
description: "把用户照片后期成 van 偏好的电影画质 + 理光 GR 风格：实测 2.66:1 超宽银幕黑边（9:16 手机画布）与 2:1 Univisium 黑框两种横幅，另支持无框真竖屏 9:19.5 和 9:20，低调曝光、深黑、暖金高光与青蓝阴影、Positive/Negative Film 式浓郁或克制色彩、细颗粒、暗角与高光辉光；支持人物保色、背景全黑白与主体蒙版，含裁切、加黑边、扩图（outpaint）画布与蒙版、确定性调色脚本和验收清单。Use when van asks for 电影感/电影画质/上下黑边/理光GR风格/胶片感修图、扩图成宽银幕，或显式调用 $van-cinematic-gr-photo。"
---

# van 电影画质 · 理光 GR 照片风格

把一张普通照片做成 van 喜欢的那种画面：一眼是电影剧照，细看是理光 GR 的直出味道。核心是**明显的调色、低调曝光、冷暖分离、深黑不死黑、颗粒统一、人物保真**。

蒸馏来源：van 2026-12-20 提供的 20 张参考图实测（画幅与黑边为像素测量，见 references/style-dna.md）；同日 Drive《理光调色参考》两批共 141 张理光照片（A 73 张、B 68 张）逐张蒸馏场景调色逻辑（见 references/scene-grading.md，含逐张索引）。参考图只学风格，不复刻其具体内容、人物与地点。

## 铁律（不可违反）

1. **人物保真**：不换脸、不混脸、不美颜、不重组五官；脸型、表情、发际线、眼镜、服装、发型、肤色与皮肤纹理完整保留。生成式处理后必须与原图逐项对照，人脸漂移即返工；能用原图像素恢复的必须恢复。
2. **主体保真**：不重绘主体结构、透视、材质与真实反射。调色只动光色、明暗、对比与蒙版；扩图只补环境，不发明新人物、新文字、新招牌、新建筑主体或地标。
3. **不 HDR 化**：禁止提亮阴影到发灰、禁止清晰度/锐化光晕、禁止明信片式高饱和。只允许有意剪影接近全黑，暗衣、脸、车身与文字必须保留层次。
4. **颗粒最后统一**：先消除接缝和重影，再统一颗粒与暗角，禁止用颗粒遮掩缺陷，不能一半有颗粒一半干净。
5. 一轮只交付一个确定版本（用户要多版时除外）；交付前自己放大检查，不合格先返工再交。

### 扩图铁律

裁切会伤人物或画面主体时，先排除人脸、手、文字、复杂建筑所在的不可扩侧，双侧不可扩时锁住边缘主体，用小步、分区补背景，保持目标画幅。有可延展背景时优先保留全高扩图，尤其是玩偶耳朵、发丝、手脚、车轮贴边时。扩展必须合理、无缝融入场景，透视、消失点、地平线、光线方向、色温、景深、清晰度逐项连续。严禁新增人物、文字、招牌、地标。
扩图期间人物与画面主体不得有任何变化。贴回前先对齐原图位置与尺度，蒙版边缘留在背景并避开整个主体轮廓。调色前核对原区像素，100% 和 200% 放大切换原图与合成图，检查耳缘等细节及接缝。有残影、重影、漂移立即退回原片返工。操作见 references/prompt-templates.md 第三节。

## 画幅选择

| 格式 | 内容画幅 | 呈现画布 | 黑边 | 适用 |
|---|---|---|---|---|
| `xpan` 超宽银幕（第一批10张） | **2.66:1**（约8:3，比2.39更宽） | 默认横版，指定手机时竖屏 9:16，内容旋转90°横置 | 默认各 5.5%，手机模式上下（横看）各占画布高 **16.6%**，各约为内容高的24.9% | 人物、城市、骑行近景；冲击力最强 |
| `univisium` 2:1（第二批10张） | **1.99:1 ≈ 2:1** | 2:1 画布，四周均匀黑框；手机呈现为1:2竖画布旋转横置 | 四边各约 **5.3–5.5%** 深炭黑框 | 山野、风光、大场景；呼吸感强 |
| `portrait195` 真竖屏默认 | 9:19.5（6:13） | 正向，1080×2340 示例 | 无 | 街头、人物、未知手机 |
| `portrait20` 长屏 | 9:20 | 正向，1080×2400 示例 | 无 | 巷道、高楼、长屏设备 |

表中比例指加外框前的画布。crop 时影像铺满，pad 时保留照片自身比例，左右或上下补同色边。

选择规则：
- 原图是横图、主体在中景、上下有可裁空间 → `xpan`。
- 原图信息上下都重要、风光纵深大、或扩图量受限 → `univisium`。
- 原图是竖图且交付横幅：优先 `univisium` + 左右扩图；保持全高时新增宽度占比为 max(0, RH/W−1)（R 为目标画幅，2:1 就用 2），背景简单时直接补景，背景复杂时分区小步扩图。
- 默认横版薄边，手机全屏须明确指定。交付参数和示例见「脚本用法」。

### 真竖屏

用户要求真竖屏、竖版满屏或手机壁纸时，默认传 `--format portrait195`。需要 9:20 时用 `portrait20`。不传 format 仍是横版 xpan。两种竖屏只做 EXIF 转正，禁用 `--presentation phone`，默认 crop 铺满，无外框。已知设备可加 `--screen-size 1206x2622` 覆盖比例，仅决定形状。原生分辨率优先，另传 `--width` 只缩小。先确认旧框，再用 --strip-bars 或 --photo-rect 去除。

预览金线标出左右各 5%、上 10%、下 8% 的经验安全区，眼睛、字和塔尖尽量入内。实际刘海和锁屏时钟需另核。--grid none 隐藏金线和网格。正式成片仅在日志输出 safe_ltrb。先用智能裁框保人物，再看地标，横图先选能容纳主体的局部，避免整幅大扩。目标要求扩高时保宽扩高，目标高 round(W/R)，检查新增高度占原高的比例和主体占比。超长图保高扩宽。主体装不下立即保全原片并启动扩图。

```bash
python3 scripts/cinematic_frame.py input.jpg --format portrait195 --mode preview --smart-crop -o preview.png
python3 scripts/cinematic_frame.py input.jpg --format portrait20 --recipe cinema_green -o tall.jpg
python3 scripts/cinematic_frame.py input.jpg --format portrait195 --mode outpaint-canvas --top-frac 0.6 -o canvas.png
# 依据 canvas_prompt.txt 与蒙版生成同尺寸 generated.png
python3 scripts/cinematic_frame.py input.jpg --mode merge --meta canvas_meta.json --generated generated.png -o merged.png
python3 scripts/cinematic_frame.py merged.png --format portrait195 --seam-meta canvas_meta.json -o final.jpg
```

--top-frac 取 0 全补下方、1 全补上方，默认平分，奇数余量归下。--target-height 指定本轮高度，不能超过最终高度。v3 记录四边增量、原区起点、最终尺寸、屏幕比例和摘要。上下缝按转置方向检查，top/bottom 的 cols、unmatched_x 对应原图横坐标。每步 merge 验证原区及接缝，最后用 --seam-meta 在调色后按缩放后的照片坐标复查本轮缝，要求完整最终画布、相同格式及屏幕比例。多步扩图需另复查之前各缝。报警或缺少线段证据均须放大检查。

### 裁框与扩图

先 EXIF 转正、确认旧边并去边，再校正水平。以校正后的图重算坐标。若 W=round(H×R) 或 H=round(W/R)，直接保留全图。否则按下述方式计算。

先在校正图标出前景主体上下界（动态车要看到车窗、车身和运动方向）、地平线与霞带上下沿、招牌首尾字。目标比 R 取所选画幅宽高比。若原图宽高 W/H < R，内容高 C = floor(W/R)，可移动量 D = H−C。设所有必保区域最上、最下边界为 T、B（下界不含），裁框顶边 Y 应满足 max(0, B−C) ≤ Y ≤ min(T, D)。在区间内留出字顶和车身余量，取 --focal-y = Y/D，对乘积修正一个浮点步长后向下取整，复核 manual_crop 半开坐标。D 为零无需移动。不要把主体中心占图高的比例当作焦点。

过宽图交换横纵轴，用 floor(H×R) 和 --focal-x。先锁定用户点名的文字、脸和车。其余冲突时优先前景动作与关键天际带，再保招牌连续字段。无法兼顾就保留主体并启动扩图，不能补字、拉伸或只留车顶。三分线只作候选，保留引导线和有用的树影、护栏，避免把主体压成黑框。参看电影图 01、09 的近景和 11、15 的环境构图。

扩宽量按 max(0, RH/W−1) 算。沿用原流程的检查点（不是成功率预测）：≤60% 先查两侧，60%–120% 优先延续简单背景，复杂处切小步，超过 120% 保全高分步补景，最终比例不变。自动分步，逐次验接缝，见 references/prompt-templates.md。明确只裁切时不得扩图。

## 选配方

36 款全局配方含以下机内风格近似。Standard 用于中性对照，默认不附加风格效果。HDR Tone 在强反差逆光时可入选，避免锐化光晕。正片、负片、漂白默认用新参数，frame 和 preview 可加 `--legacy` 复现原三款暗调版。LUT 只烘当前默认版。三款分区曲线、色相和白平衡是视觉调校，未用同一 DNG 的机内 JPEG 拟合。

| 系列 | 脚本键 | 风格和使用场景 |
|---|---|---|
| III/IIIx | standard | Standard，检查原色与曝光 |
| III/IIIx | vivid | Vivid，晴天高彩 |
| III/IIIx | softmono | Soft Monotone，柔和灰阶 |
| III/IIIx | hicontrast | Hi-Contrast B&W，极黑极白的图形轮廓 |
| III/IIIx | hdrtone | HDR Tone，压缩全局反差、增强局部纹理 |
| IV | cinema_yellow | Cinema (Yellow)，暖黄叙事色 |
| IV | cinema_green | Cinema (Green)，冷绿环境色 |

先判断哪些细节必须看清（无前缀编号属 A），再看照亮主体的光。天空亮度、灯光面积只辅助判断。56 比 32 中位亮度更低，仍有靛蓝天光。单看亮度会选错。

| 判断线索 | 选择与反例 |
|---|---|
| 暗窗框内要看清雪山、机身或街景 | window（B06/45/49/57）。窗边人物优先 portrait，纯剪影用 bleach |
| 草地与远峰都需层次，日光下有冷暖明暗分区 | alpine（B13/21/22/59）。金光铺满草地用 golden，阴云低彩用 negative |
| 脸部表情、窗边肤色或室内暖桌是重点 | portrait（29/52/57）。阴雨环境以街景为主时选 negative（09/20） |
| 漫射光、低反差，重在街景或秋叶 | negative（01/09）。保留砖红或落叶，别把灰天染蓝。负片先改色相底子、不只是降饱和：红色从实亮退成褪色朱红（降明度、减蓝紫、略加橙），真绿色由偏黄转偏蓝（奶黄墙不转青），肤色排除在红层外；阴影与中间调是暖棕底（石材街道式褪色棕褐，不是青蓝阴影），天空可亮到接近过曝，玻璃/冷色主体保留部分蓝；positive 相反，红实亮、绿偏黄橄榄 |
| 晴空、清晰日影或车辆固有色主导 | positive（31/42/47）。已有蓝天上深下浅，保海天边界 |
| 低阳照亮墙、地面或大面积天空 | golden（22/43/65）。看受光面，别凭一条橙霞判定 |
| 天光仍冷，灯窗已亮或暖霞只占窄带 | bluehour（11/18/56）。保留暖反射和原有云带 |
| 人工光决定曝光，天空黑、不入画或影响很小 | neon（14/32/60）。湿地反光可有可无 |
| 逆光轮廓就是主体，允许丢失内部纹理 | bleach（33/54/70/73）。保留冷云、暖边。要读脸或车身时按上面各行重选 |
| 街头硬光、建筑线条、阴天低彩，感觉合适自动黑白 | hardmono（GR Hard Monotone，样本 02/34，A63 原为选红，仅借鉴明暗，不自动选红）；柔和灰阶用 mono |
| 怪色实验、青绿阴影+黄高光 | cross（GR Cross Process 正负逆冲） |
| 胶片复古、彩负印相、暖光街拍 | print400（冷影暖亮，保留色彩） |
| 复古褪色、奶白阴影 | retro（GR Retro，与 negative 暖棕底区分：retro 更淡更奶） |
| 闪光直打、前景亮背景黑 | flash（A66 原为特效，仅模拟明暗关系），暗角加倍，主体贴镜头 |

先找原片中最吸引视线的颜色或明暗关系。23/36 可突出红橙，31 靠海天蓝，26 保留墨绿。无需每张增加红色。黑白（mono/hardmono）与 cross 不用等 van 明确要求：处理时感觉合适就自动调用（街头硬光/建筑线条/阴天低彩适合 hardmono，怪色氛围适合 cross）；选择性色彩仍只按明确要求做。20 张电影图的亮度均值约 0.34，仅供参考。36 款配方数值、色彩蒙版和 141 条索引见 references/scene-grading.md，画幅实测见 references/style-dna.md。

### 四品牌新增 14 款与自动选配

使用同一解释器、裁框和宽度。保留默认 positive 与手动覆盖。需要自动出图时显式指定 auto。先看预览时直接读 recommended，复现时也可固定该名字。在 120×90 分析图上，取上方 60 行的逐行平均红蓝差，再找五行滑窗中位数的峰值。顶部 12 行红蓝差中位数低于 −0.10 时，暖带阈值从 0.175 降至 0.15，兼顾冷天光下的窄暖霞。单行橙色标牌无法独自满足该条件。楼宇间的暖霞可由局部连续亮暖区域补充判定。上半幅横向纹理密集时，蓝色占比不能单独证明是天空。详见 references/scene-grading.md。YOLOX 人物占比仅计算落在照片内的部分。场景不明确时对照 top3，特别留意大面积单色暖墙仍可能被判为日落。

```bash
PY="$HOME/.venvs/van-cinematic-gr-photo/bin/python"
"$PY" scripts/cinematic_frame.py input.jpg --mode preview --smart-crop --width 480 -o preview.jpg
"$PY" scripts/cinematic_frame.py input.jpg --recipe auto --smart-crop --width 480 -o auto.png
```

| 机型参考 | 配方与适用光线 | 拍摄建议 |
|---|---|---|
| [GR IV](https://www.ricoh-imaging.co.jp/english/support/qa/gr-4/index.html) | gr_snap 强光街拍，gr_mist 逆光柔负片，gr_night 暗街保暗阶。三款是自定义组合。 | 28mm 等效近拍，白天 f/5.6–8 预对焦兼顾前后层次，入夜 f/2.8 优先快门。柔光另试 --hdf 0.2。 |
| [Sony α1 II](https://helpguide.sony.net/ilc/2440/v1/en/contents/0411B_creative_look.html) | sony_fl 压整体彩度保蓝绿，sony_in 哑光抬黑，sony_sh 高调柔人像，sony_vv2 鲜彩轻反差。 | 运动抓拍拍到眼睛清晰为先，长焦 f/2.8 拉开人物与看台，白衣检查高光。 |
| [Canon EOS R1](https://cam.start.canon/fa/C018/manual/html/UG-03_Shooting-1_0110.html) | canon_portrait 暖肤提中调，canon_detail 中性分离纹理，canon_land 蓝绿风光。 | 85mm f/2–2.8 单人，合影收至 f/4–5.6 并尽量站在同一焦平面。细节款用阈值微锐化，LUT 只含颜色与曲线。 |
| [Fujifilm GFX100 II](https://app.fujifilm-dsc.com/en-int/manual/gfx100ii/gfx100ii_manual_en_s_f.pdf#page=158) | fuji_chrome 克制纪实，fuji_velvia 浓彩山野，fuji_eterna 低反差暮色，fuji_reala 自然硬调。 | 同构图下中画幅注意浅景深，环境人像从 f/4 起，山景 f/8 检查近景。 |

以上是自调 sRGB 近似，未使用厂家 LUT 或同景 RAW 标定。光圈为拍摄建议，脚本默认保留原景深。GR Night 暗部降色噪与 Detail 微锐化仅在预览及成片中生效。调色细节、模型依赖与评分见 references/scene-grading.md。

## 工作流程

1. **看原图**：判断横竖、主体位置、光线方向与色温、上下/左右可裁或可扩空间；确认是旧边框后再剥离，夜景先检查是否误切（脚本 `--strip-bars`）。
2. **定画幅与配方**：按上表选横幅或真竖屏，按光线从 37 个配方中选一个。
3. **先确定性、后生成式**：裁切、调色、颗粒、暗角、黑边一律用 `scripts/cinematic_frame.py` 或等效确定性处理，不靠生成模型猜。扩图才用生成：先用智能裁框自动生成四件套，手动分步时用 `--mode outpaint-canvas`，再把画布、蒙版与 references/prompt-templates.md 的扩图提示词交给图像模型，只生成蒙版白区。
4. **扩图后全图只做一次调色+颗粒**，让新旧区域同光、同色、同颗粒；原图主体区域的像素不得被生成结果覆盖，原区若有变化，按扩图铁律对齐后恢复并复验。
5. **验收**（逐项过，不过返工）：画幅比例与黑边百分比对不对；黑够不够深、亮部通不通透；原有冷暖层次是否保留；绿有没有发翠；颗粒是否全图统一；人脸/主体与原图对照无漂移；扩图区透视、地平线、光线方向、景深与原图连续，无新人物/文字/畸变建筑。
6. **交付**：保持原分辨率，只发成片原文件，说明画幅和配方。默认横版，不另旋转。已有竖屏成片保留呈现方向，避免重复加框或旋转。

蓝调和黄金时刻另查天空过渡、线缆边缘和暖路反光。树冠、码头可黑成框，暗车身须见反光层次。只允许小面积灯芯、窗光暖白溢出和轻辉光，放大核对原先可读的招牌、车牌笔画，天空颗粒不得出现彩点。

## 强度与返工

从原图同裁框比较，遮住黑边先看缩图，再用 100% 对照原本可辨的笔画与纹理。每次从未调色的输入重跑。下列是试调起点，不能靠黑位一个数判断滤镜。

| 原片 | --strength |
|---|---|
| 已低调且饱和，天空深、红牌接近溢色或暗衣层次少 | 0.9 |
| 普通曝光，或判断不清 | 1.0（默认） |
| 黑位浮、天空和主色都灰，排除雾、逆光及刻意低饱和后 | 先 1.0，仍淡才试 1.1 |

| 发现 | 返工动作 |
|---|---|
| 遮边后只见画幅变化 | 重查主光和配方，再按上表试强度 |
| 黑衣、车架或轮圈并成一片 | 降强度，边角主体试 --vignette 0.5 或 0。剪影只用于明确要轮廓的区域 |
| 暖霞变青、天空发紫或蓝墙变色 | 复核 golden / bluehour，降低强度，必要时局部回混原色 |
| 脸偏青、纹理被抹 | 对照原脸，改 portrait 或局部减弱，禁磨皮和重绘 |
| 草叶翠亮抢眼 | 仅压植被饱和与亮度，保护绿车、标志和衣服 |
| 招牌、车牌、车架字笔画粘连 | 原尺寸检查，取消缩小，减弱高光区域调色。只容许灯芯小范围溢出，不猜字 |
| 天空彩点或暗处粗糙 | 用 --grain 0 排查原噪声，避免二次加粒，再试 0.5 |
| 前景被截、招牌缺关键字 | 重算裁框可行区，装不下就保留完整主体并扩图 |

混合照明下先与原图比较。只有已知中性物和肤色同时偏色才考虑局部纠偏。橙光过重先减暖，绿光污染可局部微加洋红，保留现场灯色。不要按灯具名称自动套白平衡。手机灰片按上表检查，避免再提阴影。

## 脚本用法

```bash
python3 scripts/cinematic_frame.py input.jpg -o out.jpg --format xpan --recipe positive
python3 scripts/cinematic_frame.py input.jpg -o phone.jpg --format xpan --presentation phone
python3 scripts/cinematic_frame.py input.jpg -o canvas.png --mode outpaint-canvas --format xpan
# 生成结果须与画布等大且原区对齐
python3 scripts/cinematic_frame.py input.jpg --mode merge --generated generated.png --meta canvas_meta.json -o merged.png
python3 scripts/cinematic_frame.py merged.png --format xpan -o final.jpg
```

常用参数：`--fit crop|pad`（裁切填满或加边不裁，pad 的照片比例可能不同于目标画布）、`--focal-y 0.4`（纵向可移动量的 40%）、`--strength 1.0`（调色强度）、`--grain 1.0`（独立颗粒倍率）、`--vignette 1.0`（暗角倍率，随调色强度生效）、`--strip-bars`（先剥已有黑边）。

实测基础环境：Python 3.12.3、Pillow 10.2.0（含 LittleCMS）、NumPy 1.26.4。fresh clone 先在仓库根目录跑 `./setup.sh`（Windows `setup.ps1`）：建 `.venv`、装锁定依赖、下载模型与 CJK 字体、补齐 Linux EGL/GLES，并以 `--self-check` 加冒烟出图验收；`--core` 只装 Pillow+NumPy。解释器优先用仓库 `.venv/bin/python`，其次本机固定 venv，最后才用有 Pillow、NumPy 的 python3。没有环境时先装，不要跳过调色直接交图。

- XPan 默认横版，薄边各 5.5%。明确要旧版旋转横置才用 `--presentation phone`，脚本一次生成各 16.6% 厚边并右转 90°。Univisium 保持四边炭黑框。不要手动再转。

## 智能裁框与接缝实检

独立环境：fresh clone 用 `./setup.sh` 建的仓库 `.venv/`；本机固定环境为 `~/.venvs/van-cinematic-gr-photo/`（Python 3.12），两者等价，下文 `PY` 指按上序选出的解释器。在 skill 目录运行下列命令。优先在预览和正式裁切都加 `--smart-crop`，人工指定焦点时去掉它。原命令默认行为不变。

```bash
PY="$HOME/.venvs/van-cinematic-gr-photo/bin/python"
"$PY" scripts/cinematic_frame.py input.jpg --mode preview --smart-crop --format univisium -o preview.png
"$PY" scripts/cinematic_frame.py input.jpg --smart-crop --format univisium -o final.jpg
"$PY" scripts/cinematic_frame.py input.jpg --mode merge --generated generated.png --meta canvas_meta.json -o merged.png
```

- MediaPipe 1.5.0 在转正、去边、校平后定位脸和手（最多 8 手）。人脸框与每只手的关键点外框各向四边留 15% 余量，截到图内后作为硬约束。日志 `face`、`hand`、`smart_crop` 为左上右下像素坐标，右下不含。交集无解时直接生成扩图四件套并进入补景。原片太宽则补上下，太窄则补左右。小脸、遮挡、发型、全身、文字与地标仍要人工复核。手动焦点与 pad 不启用智能裁框。
- 智能裁框先把可裁轴转到纵向，再生成长边最多 512 px 的缩图，避免横竖两次缩放的舍入差改变裁框。返回坐标仍沿用校正后原图方向。沿可裁轴比较两侧色彩，横跨画面分成最多 8 区，取各区变化量中位数，再剔除平滑渐变。保留最多三个相距至少轴长 14% 的分界。色带仅表示视觉分层，无法识别景深与地标。
- 评分先限制在人脸、手等硬框允许的位置。按缩图大小调整两级模糊半径，压低微弱噪点，合并细节、区域反差与全局色差。奖励三分位置、居中和各层覆盖，尤其照顾保留最少的一层。覆盖分母取带宽与裁框跨度较小值。两端 8% 内的显著量、跨越切线的显著区域和密集纹理都会扣分。原图外边缘不算新增切线。选框时扣除所有内部切线共有的纹理风险，避免均匀纹理把裁框吸到原图边缘。复核仍看未扣除的风险。
- 预览和成片共用 `--smart-crop`，读取 stderr 的 `composition=` JSON。axis 为 y 时按上、下读，x 时按左、右读，无裁切时为空。bands 各项为 [起点, 终点, 保留像素数]，单位为校正后原图像素，终点不含。retained 表示显著量保留比例。cut_risk 两项是相对全图的切线风险，可大于 1。
- review 为真时按 reasons 对照原图。saliency 表示保留不足 55%，layer 表示任一层覆盖不足 10%，cut 表示任一切线风险超过 1.6，focal 表示软框未保全。核查山顶、前景、四肢和文字，重要内容丢失时用主体硬框重算，装不下自动扩图。提示本身不会改变输出模式。
- 参考 [Smartcrop](https://github.com/jwagner/smartcrop.js) 的窗口评分、[U²-Net](https://github.com/xuebinqin/U-2-Net) 的多尺度显著性思路。沿用 Pillow 与 NumPy，无新增模型。自动配方始终按实际裁后、调色前画面排名。用 `python3 scripts/test_composition.py` 检查层次和自动配方一致性。
- OpenCV contrib 4.11.0.86 在 merge 贴回后自动独立检查每条接缝两侧各最多 160 列。LSD 线段水平跨度至少 16 px、端点距缝不超过 6 px，外推交点差超过 4 px 或角度差超过 8° 且无其他匹配时输出 WARNING 和 unmatched_y。单独的线段告警记录后放行，交付前复查。窄区 skipped、无候选 NO_EVIDENCE 均不能判定连续，曲线、短线及近竖直线需放大检查。
- 模型在 venv 的 `models/`，文件为 `blaze_face_short_range.tflite`、`hand_landmarker.task`、`selfie_multiclass_256x256.tflite` 与 `face_detection_yunet_2023mar.onnx`，由 setup 按官方源下载并核对 SHA-256；YOLOX 模型随仓库在 `models/`。CJK 预览字体在 venv 的 `fonts/`（系统已有 Noto/苹方/微软雅黑时不下载）。Linux 缺 EGL/GLES 时 setup 把 libglvnd 库解包到 venv 的 `usr/lib/x86_64-linux-gnu/`。运行时本地推理，不下载模型。无 venv 时使用有 Pillow、NumPy 的 python3。缺 MediaPipe 或模型时告警，保留能用的检测器和显著性评分，必须手工核对必保区，必要时改手动焦点或扩图。缺 OpenCV 时保留 RGB 与清晰度检查，人工查线条。
- 基础复测用 `python3 scripts/test_vision.py`。完整复测用 `"$PY" scripts/test_vision.py 样图目录`，目录放来自 `https://storage.googleapis.com/mediapipe-assets/` 的 portrait.jpg、right_hands.jpg、woman_hands.jpg。另跑文末三项回归，重烘可在临时副本进行。

## 借鉴优化（2026-12-20，darktable 等高星项目）

- **Sigmoid 色调映射**：亮度分离压缩（darktable filmic/sigmoid 思路），高光滚降不发灰、饱和色不溢色，替代纯 S 曲线。
- **四路调色**：阴影青（teal）、中间调暖（mid）、高光暖（warm）独立控制，golden/portrait 中间调带琥珀不涨饱和。
- **Halation**：强高光红橙光晕（胶片基底反射），neon/bleach 最强，招牌灯牌边缘渗红。
- **颗粒升级**：1、3、7 像素三档混合、随亮度变幅，彩色配方另加 0.14 倍独立通道噪声，接近胶片。
- **3D LUT**：`luts/van-<配方>.cube`（33³，`scripts/bake_luts.py` 重烘），供剪辑软件作近似调色，未在剪辑软件实测；颗粒/暗角/halation/天空蒙版是空间操作，烘不进 LUT，视频里另加。
- **参数蒙版**：天空=上部+蓝>红+中亮度，肤色=红>绿>蓝+中低亮度，植被=绿>蓝红，定义统一在脚本 grade()，调阈值改一处。

## GR 拍法与机内维度（2026-12-20 补全）

- **影调键 Tone Key**：配方参数 `tk` 独立推高光/阴影支点（retro +0.08 奶白、hardmono −0.06 压黑），与曝光 ev 分开调；天空亮到过曝而阴影压得住靠它。
- **色相键 Hue Key**：negative 红退朱红、绿转偏蓝，cross 阴影青绿、高光黄，都是色相层而非全局饱和。
- **拍法构图**：28mm 广角现场感、前景大背景全清（深景深，不虚化背景讨好主体）、贴近拍、手持物/手指入镜是 GR 语言不是缺陷；裁切优先保前景与引导线。机内 35/50mm 裁切对应后期收窄视角，不拉伸。
- **高光重点测光**：宁欠勿过，亮部可溢出成白，暗部保层次；与低调曝光一致。
- 原 21 款配方：positive/negative/bleach/golden/bluehour/neon/portrait/alpine/window/mono/hardmono/cross/retro/flash/standard/vivid/softmono/hicontrast/hdrtone/cinema_yellow/cinema_green。

## HDF / 动态范围补偿 / 清晰度（2026-12-20 补全）

- `--hdf 0-1`：GR HDF 高光扩散，白色柔光晕。夜景灯光、演唱会、逆光人像叠 0.4–0.7；与 halation 红晕分开。
- `--drc 0-1`：动态范围补偿，自适应压高光抬阴影（按原图溢出/死黑比例缩放）。大光比逆光、夜景城市开 0.6–1.0。
- `--clarity 0-1`：中频对比，建筑/峭壁/街头纹理开 0.4–0.8；不是锐化，不出白边。人像慎用。
- 三者都是脚本确定性处理，可与任意配方叠加；LUT 不含这三项（空间操作）。

## 人物保色和黑白背景

第 37 款 `selective`（Selective Color / 主体保色）适合彩衣、低彩环境与轮廓明确的人像。默认让全图共用柔和的明暗曲线，人物保留色相，浓色适当收敛，背景严格中性。明确要原色时加 `--subject-original`。无损 PNG 中纯白蒙版处与相同构图、缩放后的 sRGB 输入逐像素相等，JPEG 边缘可能串色。

```bash
"$PY" scripts/cinematic_frame.py input.jpg --mode preview --smart-crop --subject-mask auto --grid none --width 960 -o compare.png
"$PY" scripts/cinematic_frame.py input.jpg --recipe selective --smart-crop --subject-mask auto --width 960 -o subject.png
"$PY" scripts/cinematic_frame.py input.jpg --recipe auto --smart-crop --subject-mask person.png --subject-original --width 960 -o exact.png
```

- 裸 `--recipe auto` 在构图后判断人物证据、前后景色差与蒙版覆盖。分割不可用、色差弱或背景杂乱时沿用全局推荐。只指定 `--recipe selective` 时在构图后推断人物。要预先保护全身，预览和成片都带 `--subject-mask auto --smart-crop`。
- 显式保色蒙版让 auto 优先选中此款。自动分割由 setup 安装的本地 MediaPipe 模型完成。显式请求失败须修正蒙版。人工蒙版用与去边校正后全图等大的 8 位 L PNG，须有纯白人物和纯黑背景，灰色过渡。人脸、发丝、手指、袖口、镜片和同行者逐一核对。只保留某个人时提供人工蒙版。
- 构图放不下时沿用下文扩图流程。原区锁定，外扩完成后将原蒙版按同一偏移贴到黑底新画布，再按合并图坐标复核。不要把扩图遮罩或景深蒙版当保色蒙版。
- 此款独立渲染，跳过 R+、F+、虚化、颗粒及其他调色效果。静态 LUT 无法区分同色的衣服和背景。仍交付默认与丰彩各 36 份，清单 spatial_only 说明第 37 款。四品牌 F+ 另按红橙、叶绿、蓝青、肤色分区，数值见 references/scene-grading.md。

## 配方预览与水平校正（2026-12-20 补全）

- 用户要求色彩丰富、鲜活或旗舰风格时，先按品牌和场景选配方，再对比 `--rich` 与默认版。选中 R+ 后预览与成片都带 `--rich`。默认 36 款不变，四款黑白和 standard 不增强。与 `--legacy`、`--original-gamut` 互斥。独立 LUT 见 luts/rich/，四品牌选片与复测见 references/scene-grading.md「丰彩 R+」。

- `--mode preview`：36 款全局配方，有保色蒙版时另加第 37 款和原图对照（同裁切同强度），选方向用；正式出图仍单配方精修。
- `--straighten 度数`：水平校正，角度由看图判断后传入，脚本旋转并裁掉黑角。自动检测实测不可靠（合成图准、真实照片差几度），已否掉，不假装自动。
- 放大锐化已 pass（van 定）：不放大充数；但 2.66:1 主体装不下时扩图照常可以，扩图≠放大锐化。

## 出图流程（2026-12-20 van 定）

单图：先给 van 看配方预览图（最多 37 款配方联系表，英文名后带中文），并说明最推荐、最适合的配方及理由，等 van 选或确认后再出正式原图。多图：不逐张预览，按判断合适的配方直接出。van 明说直接出/指定配方时可跳过预览。

## 扩图触发规则（2026-12-20 van 定）

若目标裁框无法完整容纳人物或主体，立即保留整张原片并启动扩图，自动分步补景，保持指定比例，不交付裁残的版本，也不用先问。主体优先级：人物第一，风景/地标第二——先保人物完整，其次保风景；两者冲突时按可扩侧规则保人物，风景可让步。人物主体指原图人物的全部特征：脸、五官、发型发色、表情、身体姿态、手臂手部、服装、配饰（眼镜/发圈/包/饰品等）、肤色纹理，扩图贴回与裁切都不得裁掉、改动或重绘其中任何一项。

## 扩图后检查（2026-12-20 van 定）

复用旧背景、局部重扩或手工拼接也必须按最终裁框重建无损基准和 meta。仅在新增区匹配色温、纹理尺度和清晰度，避开车窗等不同材质。不得在原区内羽化。所有路径都要走 merge、回读核对和接缝检查，调色后再按输出坐标复查。

扩图完成后必须检查有没有不和谐的地方：接缝（羽化残影、边缘错位）、透视/地平线断裂、光线方向与色温不一致、清晰度/颗粒不一致、建筑结构变形、重复元素、发明的新人物车辆文字招牌地标。发现问题先修复或重扩再交付；汇报时说明检查结果和优化建议（怎么改更好），不只报完成。

## 构图审美（2026-12-20 van 定）

出图要有构图审美，不只是装得下：人物优先且全部特征完整的前提下，用三分法/引导线/前景背景层次安排主体位置，人物与地标错开不重叠，视线方向留白，扩图幅度以构图需要为准、不过度扩导致主体变小；裁切与扩图后检查画面平衡、主体占比、边缘是否切到关键元素。扩图提示词须禁止复制已有车辆/人物/招牌，接缝避开主体与复杂纹理区，扩图区匹配原图清晰度与颗粒。

**全局构图优先（2026-12-21 van 纠正，雪山木屋图教训）**：定裁框前先看全局关系——前景、主体、背景、天空各占多少，层次是否完整——再定 focal/smart-crop 参数；不许只盯主体带裁切，把天空云、前景、山屋层次压扁。主体完整是底线，全局层次不被压扁才是构图；两者冲突时优先扩图保全局，不靠裁掉层次凑画幅。这是判断问题不是脚本问题，脚本参数执行无误不等于构图对。

构图分类借鉴 CADB（BMVC2021 构图评估数据集）的 13 类：中心、三分、黄金比例、三角、水平、垂直、对角、对称、曲线、放射、消失点、图案、充满画面——出图前先判断原图属于哪类构图，裁切/扩图顺着原构图走、不破坏它；人物图加头顶留白（headroom），脸不贴边；显著性优先：画面最抓眼的区域（人脸/地标/红色锚点）落在三分点或黄金点附近。参考：github.com/bcmi/Image-Composition-Assessment-Dataset-CADB、smart-collage-maker 的 face-aware crop + rule of thirds、imgforge 的构图网格（三分/黄金/对角/斐波那契）。

## 交付与杂项规则（2026-12-20 van 定，补漏）

- **滤镜必须看得出来**：除 Standard 对照外，原图已带滤镜也要明显加味，验收与原图并排对照，看不出变化即返工；只改画幅不算完成。
- **去水印默认保构图**：说“去除水印/字体”默认先去水印保留构图再调色（只补水印区、其余贴回原图），不是裁掉；只有明说“将下方的字裁切掉”才裁切。
- **输入压缩说明**：聊天上传图会被压缩（常见 1320 宽），成品上限随之受限；van 质疑清晰度时说明输入端+预览双压缩，并给 Drive/文件全分辨率路径，不用放大锐化方案。
- **脚本参数补全**：`--hdf/--drc/--clarity 0-1`、`--grid thirds|golden|diagonal` 构图网格检查、`--mode preview` 最多 37 款配方联系表（英文名后带中文）、`--straighten 度数` 水平校正。
- **改配方后重烘 LUT**：改任何配方参数后跑 `scripts/bake_luts.py` 重烘默认 36 份，再加 --rich 重烘丰彩 36 份。
- **同步**：skill 有改动同步源目录、Codex 两处（~/.codex/skills/ 与 ~/.agents/skills/）、GitHub 仓库并核对；理光 GR 风格空间内容不一致时同步更新。

## 防再犯：说“已加入/已同步”必须附验证证据（2026-12-21 van 纠正）

教训：构图审美只写进 SKILL.md 就汇报“已优化并同步”，脚本里其实没有 --grid，被 van 追问才补。根因：把“写了规则”当成“功能落地”，汇报前没验证。
以后凡声称新增/同步/完成，必须当场验证并附证据：新参数跑 `--help` 或实测出图，同步跑 diff/MD5 对比，规则 grep 计数。没验证不许报完成；规则与脚本是两件事，分别核对、分别汇报。

## 审计验收与复测

- 输出前检查原片、生成图、元数据和全部目标，拒绝输入别名和输出符号链接。已有普通文件须显式 `--overwrite`。先暂存，批量发布见下文。焦点、left-frac、HDF、DRC、clarity 取有限值 0–1，倍率非负；width 为 0 表示原尺寸，指定宽度须能形成至少一行。crop 超过裁后宽度退出 2，pad 只缩小或补边。source、content、canvas 分别是构图输入、有效内容和加框前画布尺寸。
- 原片与生成图转正后按嵌入 ICC 转到 sRGB，未标记按 sRGB 处理，无效配置报错。照片、预览与扩图 PNG 嵌入 sRGB，灰度蒙版除外。原区哈希和零差异以转换、去边及校正后的基准为准。旧配置基准不符时重建画布。
- 预览可用 VAN_CJK_FONT 指定字体路径列表（系统路径分隔符）。未设置时依次尝试 Noto、苹方、微软雅黑。缺字时查看 WARNING font 的双语对照。
- 预览和正式版共用裁框、宽度和调色，pad 在调色后补黑。预览仅缩小内容，不展示边框或手机旋转。默认叠三分网格，`--grid none` 看净图，另可选 golden、diagonal、fibonacci。正式版默认无网格。
- 联系表 TOP 1 按原片场景适配分 fit 排名，分数相同时依配方顺序。tone 对接近黑白截断的比例、均亮偏离 90 和标准差偏离 52 扣分。comp 用明暗反差重心到最近三分点的距离评分。两者仅作参考，人工复核主体、视线和裁边。
- 预览 TOP 1 与成片在补边前比较原图和调色图。8 位亮度低于 5 或高于 250 的面积若单侧净增至少 5 个百分点，stderr 输出 WARNING tone=shadow 或 highlight。检查脸、暗衣与文字，按需降低强度或暗角。原图本就很暗或亮时仍应目检。此提示不改变排序和保存。
- EXIF 自动转正后输出方向。竖图带成对侧边时提示 possible-phone。先看文字、人物和地平线判断朝向，提示不会自行决定左右转。
- 扩图强制 PNG。新增宽度占比 max(0, RH/W−1)，900×1600 到 2:1 增加 255.6%。`--left-frac 0` 全扩右侧，1 全扩左侧，默认平分。分步时首轮加 `--target-width 1800`，每轮 merge 验收后用该轮无损结果做下轮输入。最终宽度达标才 frame。
- merge 生成图尺寸必须与 meta 画布完全一致：生成时缩小过画布（如 2656×998），merge 前先把生成图放大回 meta 的 canvas 尺寸再 merge，否则报 invalid dimensions 直接拒绝（2026-12-21 实测）。
- merge 使用同一输入及相同去边、校正参数。检查尺寸、坐标、原区 SHA-256 和亮度对齐，全图、两侧各 32 列及紧邻接缝的 8 列按结构搜索最多 ±16 px，拒绝明显错位。低纹理或结构不确定时依 manual review 提示人工对齐。整块贴回并回读，changed_pixels 和 max_delta 必须同时为零。接缝各取最多 16 列，逐行 RGB 均值的平均绝对差大于 24 或横纵梯度强度差大于 12 打印 WARNING。跨缝跳变超过 36 且超过邻域中位梯度四倍、三列内回落并连续至少 8 行也报警，stripe_rows 为最长连续行数。按下文分级处置，未报警也要在 100% 和 200% 检查几何、重影和主体。
- DRC 限制黑位抬升，清晰度以当前亮度和邻域极值限幅，最后统一加粒。黑白配方以灰度混合。LUT 固定曝光适配，跳过空间操作。烘焙先逐节点验证乱序不变与文件回读。
- 在 skill 目录依次运行 `python3 scripts/bake_luts.py`、`python3 scripts/test_cinematic_frame.py`、`python3 scripts/test_audit.py`。最后一条可追加审计批次目录，按 scripts/batch.json 逐张检查，缺失及未列样本单报。固定图集按种子 7 和规则生成，无需另存原片。


### 第四轮验收说明

- 运行 `python3 scripts/cinematic_frame.py --self-check` 查 CMS、字体、模型、原生库。模型和 EGL/GLES 目录可用 VAN_MODEL_DIR 和 VAN_NATIVE_DIR 覆盖。缺 CMS 时帮助仍可用，处理拒绝。先把 I、I;16、F 灰度按明确的满量程和传递函数转换到 8 位 sRGB。非不透明像素须先合成。边长上限 32768、面积 5000 万像素，按每像素 40 字节另加 192 行每像素 480 字节估算，超过 2 GiB 先缩小。估算不保证进程峰值。strength、grain、vignette 上限 1000000，bar-scale 上限 32768。
- `--width` 控制 frame/preview 内容或 pad 画布，`--target-width` 只管本轮扩图。默认奇数多留右侧，显式 left-frac 按最近偶数舍入规则取整。900×1600 到 XPan 新增 372.9%。先排除不可扩侧，双侧不可扩时锁住边缘主体，用小步、分区补背景，保持目标画幅。按横向补宽 v2 或竖屏及上下补高 v3 meta 的 paste_x、paste_y 和本轮尺寸填写生成的双语模板，旧 meta 重建。merge 继承画幅，显式冲突拒绝，后续 frame 单独指定同一格式。原样画布拒绝，每侧近黑像素达一半提示人工复核。分块检查色度，重复纹理、缩放、超过 ±16 的偏移必须人工检查。16 行滑窗色差下四分位数超过 48 时另报 local_band 半开行段。
- 四件套的 _meta.json 和 LUT 的 manifest.json 最后发布。并发读取先取清单，再按 generation 读取同目录下隐藏版本目录中的文件并核对 files 摘要。平铺路径兼容旧调用，逐文件替换，普通异常回滚。勿并发写同一组路径。旧版本保留照片副本，确认无读取者后可清理过期版本。中断或磁盘故障请用完整版本恢复。
- `--smart-crop --require-protection` 要求人脸与手检测器都运行成功，零检出仍须人工复核。VAN_YUNET=1 仅在 MediaPipe 人脸失败时试用 YuNet，不能保手或全身。权重来自 [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)，文件 face_detection_yunet_2023mar.onnx，SHA-256 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4，MIT 许可随 venv 模型存放。无需在线推理。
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
- 36 份 LUT 的输入输出编码、强度、适用配方与排除项按文件名记录于 luts/manifest.json 的 profiles。多尺度颗粒和暖晕宽尾只在照片渲染时计算。单测 `python3 scripts/test_gh2.py` 已并入 run_tests.py。


## 接缝分级和重扩（2026-12-21）

merge 在写入前检查。最终 frame 加 `--seam-meta 本轮画布_meta.json` 再检查调色及缩放后的内容。请直接输入本轮 merge 的无损成片。先核对格式、屏幕参数、原区像素摘要与画布摘要，再按成片尺寸换算接缝。缩小到任一扩展侧不足一个输出像素时增大宽度。没有 meta 的普通 frame 不知道缝的位置。左右或上下独立记录到 stderr，批处理请保留日志。以最严重的一侧决定整张图。

- `severity=ok` 表示现有检测未触发。skipped、NO_EVIDENCE 仍要看图。
- `severity=minor` 保留 WARNING 并允许保存。包括单独的线段、局部带、宽带、均值差告警、清晰度差 (12,14] 且 jump≤12 及 8–39 行细条，若同时达到下列条件则升级。
- `severity=rework` 满足任一条件即退出 2，拒存且不覆盖旧文件。连续回落细条 ≥40 行，或清晰度差 >14，或清晰度差 >12 且 jump >12，或 RGB 带差 >24 且 jump >24，或下述沿缝错移证据成立。jump 取贴缝两像素三通道绝对差的均值，再沿缝取中位。竖图按列计，比较使用未舍入值。依据日志中的 side（seam=left/right/top/bottom）从上一轮无损基准重扩问题侧，再 merge 和复查。不要交付残留旧文件或通过省略 meta 绕过复查。

缝长至少 64 px、两侧各至少 3 px，且贴缝两列均有变化时，去掉两端各 8 px，在 ±8 px 内找误差最小的偏移。metric=mean 先对 RGB 求均值再取绝对差，rgb 先逐通道取绝对差，capped 将逐通道绝对差封顶为 12 再求均值。后两项能发现平均亮度近似的异色边界。每种指标的 gain 为 ±1 px 内最小误差除以全搜索最小误差（分母最低 1）。mean 或 rgb 在 |offset| 为 4–7 px 且 gain≥1.6 时拒存。capped 在 |offset| 为 4–8 px 且 gain≥1.3 时拒存。搜索边界的单独 mean 或 rgb 强信号仅报警，避免自然斜线误拒。日志优先显示触发拒存的指标，同级取 gain 最高者。重复栅格、单一斜边可能误报，平坦区域和短局部错移可能漏报。

复测 110 张原片，沿宽和高各取 1/4、1/2、3/4 位置。660 条自然切线的 RGB 带差、清晰度差、细条、jump 最大值为 64.22、13.07、37、23.33。原 12 单阈值误拒一条城市轮廓，现保留告警，结合 jump 决定是否拒存。自然误拒 0/660，模拟 +48 色阶、两像素白条、沿缝错移 4 px 的拒存分别为 660、659、520 条。校准仅统计拒存，未拒存仍可能报警。阈值按当前像素尺度定，细长栏杆、真实明暗分界、景深突变可能误拒。短断线、低对比重影、局部错位或羽化渐变可能漏拒，仍需 100% 和 200% 查看。用 `python scripts/accept_calibration.py 批次目录` 复测，另跑 `python scripts/test_gate.py`。

## 色彩兼容

原 35 款顺序保留，末尾追加 print400。预览、成片和 33³ LUT 共用新版色域压缩。用 `--original-gamut` 在预览和成片复现本次修改前的色彩。`--legacy` 仍复现更早的三款参数并使用旧色域限制。参数、依据和复测见 references/scene-grading.md 末节。

### 彩负印相与暗部复核

- 指定胶片复古、彩负冲印或暖灯街拍，优先比较 `print400` 与 `retro`。前者保留较深的冷色阴影、暖中高光和颗粒团簇，后者适合暖黄褪色和奶白阴影。400 是风格名，不代表测得的感光度。预览横幅排 2×18，竖屏排 6×6（列×行）。
- 理光 GR Night 先检查车厢和街灯，富士 Chrome、Velvia 看蓝天和深绿层次，佳能 Detail 看发丝与轮廓，索尼 FL 看冷影和肤色。14 款品牌配方在暗部丢层时可试 `--drc 0.5` 对照原强度。明确指定配方时尊重原选项。具体机型、传感器与厂商 JPEG 管线未经标定。
- `tight` 提示保护框靠近新裁边。先看手、头盔、肩肘，必要时补硬框启动扩图。出现 `flat_step` 时放大天空、水面或墙面检查明度和颜色跳变。无警告也需核对低纹理区域的结构连续性。

## 实片增强与必保主体（第五轮）

原有 36 款及默认参数保持不变。用户要旗舰感或浓郁色彩时，用同一裁框对照原版与 `--rich --finish`。R+ 管中间色，F+ 管亮暗层次、纹理和颗粒。需要原有黑位或柔调时分别关闭这两个开关。两者都不能跟 `--legacy` 或 `--original-gamut` 混用。F+ 跳过 standard 和 hicontrast，其他黑白款仍保持单色。建议先看以下预览，再按相同选项出一版。

```bash
PY="$HOME/.venvs/van-cinematic-gr-photo/bin/python"
"$PY" scripts/cinematic_frame.py input.jpg --mode preview --smart-crop --width 960 --grid none --rich --finish -o proof.png
"$PY" scripts/cinematic_frame.py input.jpg --recipe auto --smart-crop --width 960 --rich --finish -o result.png
```

- 裁切时用 `--smart-crop --subject-rect L T R B` 指定必须保住的头盔、发梢、车轮或多人全身，可重复。坐标按转正、去边和校平后的图像，右下界不含在内。可与人脸、手检测及软框并用。框的并集放不下就自动准备扩图，并继续下述补景流程。检测到脸不等于全身受保护。
- 默认保留景深。仅在有明确前景蒙版且确需浅景深时加 `--focus-mask subject.png`，预览和成片使用同一张 8 位单通道灰度 PNG，与校正后的完整照片等大。白色锁定，黑色虚化，灰色过渡。保住飞发、手、反光、车架缝隙和同焦平面物体。裁后须仍有纯黑纯白。切勿把扩图蒙版直接拿来虚化。扩图时保留 `--seam-meta`，虚化前后都会查缝。蒙版本身需人工核对。 
- 同一侧连续 16 行或列有同通道同向至少 14 级的低纹理跳变也提示 `flat_step`。保留原 32 行中 28 行至少 6 级的判据。提示时核对墙面、栏杆、海天线及局部纹理。发现异物或断线退回重扩。
- 交付前逐角检查平台字样、昵称、小图标与扩展边界。原片已带字时按用户要求处理，不能把真实招牌、纪念碑文字、字幕当成水印。核对最亮的白衣与天空，纯白原区无法从 JPEG 恢复纹理。
- 复测用 `"$PY" scripts/accept_finish.py 批次目录 新建结果目录` 及 `"$PY" scripts/accept_brands.py 批次目录 --enhanced`。前者强制验证完整模型和纯像素两条路径，后者核对 CLI 自动和手动结果。参数和边界见 references/scene-grading.md 末节。

### 放不下就保主体扩图

1. 用户没有指定只裁切或加边时，预览和成片默认用 `--smart-crop`。先看原图，用 `--subject-rect` 补全头发、手、衣角、车轮、人物所持物及指定文字。脚本把 YOLOX 人物候选（置信乘积大于 0.5、占画面至少 1%）的并集和脸、手、手工框共同保护。模型不可用、漏人或漏附件时以原图人工补框为准。不要拿普通中心裁切代替。
2. 读日志。看到 `status=outpaint-canvas pending_generation=1` 即进入扩图阶段。原定 `scene.jpg` 暂不写入，读取同目录的 `scene_outpaint.png`、`scene_outpaint_mask.png`、`scene_outpaint_prompt.txt`、`scene_outpaint_meta.json`。禁止交付空白画布或先前同名旧图。单侧保护框离边不足 4% 且对面空闲时，向对面补景。
3. **马上继续生成**。由执行技能的助手查看原片、画布和蒙版，把模板里的场景占位补成实景描述，调用当前环境的图像编辑工具（如 image_gen）补白区。不要只打印提示、改比例、加黑边代替补景或等用户再次下令。脚本自身不向网络传照片。大幅扩展分步生成，人物贴边时只延续周围环境，禁止推测画外肢体。每步用本轮原片和 meta 执行 merge 并看接缝，失败就重扩问题侧。工具不可用时保留四件套并明确告知未生成。
4. 最终轮用无损合成图执行 frame，带本轮 `--seam-meta` 和原定格式、调色、宽度。不要二次去边、校平、沿用旧坐标裁切或对主体重新生成。若使用景深蒙版，先平移至新画布，新增背景填黑。原区贴回零差、无新增人物文字、构图与接缝复核都通过后才交付。

**扩图后水印复查**。扩图会把原片四角移到画面内部。若用户要求去水印，先完成局部清理并核对主体，把清理过的图作为后续画布和 merge 的同一底本。贴回未清理的原图会把字带回来。每轮按 meta 的 paste_x、paste_y 平移原片四角位置，连同最终画布四角一起放大检查。不要因新的右下角干净就判定通过。
