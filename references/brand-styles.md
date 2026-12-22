# 配方与品牌选择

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

先找原片中最吸引视线的颜色或明暗关系。23/36 可突出红橙，31 靠海天蓝，26 保留墨绿。无需每张增加红色。黑白（mono/hardmono）与 cross 不用等 van 明确要求：处理时感觉合适就自动调用（街头硬光/建筑线条/阴天低彩适合 hardmono，怪色氛围适合 cross）；物体局部选色按明确要求做。人物保色可由 auto 在满足 [人物保色条件](subject-colour.md) 时选中。20 张电影图的亮度均值约 0.34，仅供参考。36 款配方数值、色彩蒙版和 141 条索引见 references/scene-grading.md，画幅实测见 references/style-dna.md。

### 四品牌 14 款

| 机型参考 | 配方与适用光线 | 拍摄建议 |
|---|---|---|
| [GR IV](https://www.ricoh-imaging.co.jp/english/support/qa/gr-4/index.html) | gr_snap 强光街拍，gr_mist 逆光柔负片，gr_night 暗街保暗阶。三款是自定义组合。 | 28mm 等效近拍，白天 f/5.6–8 预对焦兼顾前后层次，入夜 f/2.8 优先快门。柔光另试 --hdf 0.2。 |
| [Sony α1 II](https://helpguide.sony.net/ilc/2440/v1/en/contents/0411B_creative_look.html) | sony_fl 压整体彩度保蓝绿，sony_in 哑光抬黑，sony_sh 高调柔人像，sony_vv2 鲜彩轻反差。 | 运动抓拍拍到眼睛清晰为先，长焦 f/2.8 拉开人物与看台，白衣检查高光。 |
| [Canon EOS R1](https://cam.start.canon/fa/C018/manual/html/UG-03_Shooting-1_0110.html) | canon_portrait 暖肤提中调，canon_detail 中性分离纹理，canon_land 蓝绿风光。 | 85mm f/2–2.8 单人，合影收至 f/4–5.6 并尽量站在同一焦平面。细节款用阈值微锐化，LUT 只含颜色与曲线。 |
| [Fujifilm GFX100 II](https://app.fujifilm-dsc.com/en-int/manual/gfx100ii/gfx100ii_manual_en_s_f.pdf#page=158) | fuji_chrome 克制纪实，fuji_velvia 浓彩山野，fuji_eterna 低反差暮色，fuji_reala 自然硬调。 | 同构图下中画幅注意浅景深，环境人像从 f/4 起，山景 f/8 检查近景。 |

以上是自调 sRGB 近似，未使用厂家 LUT 或同景 RAW 标定。光圈为拍摄建议，脚本默认保留原景深。GR Night 暗部降色噪与 Detail 微锐化仅在预览及成片中生效。调色细节、模型依赖与评分见 references/scene-grading.md。

## GR 拍法与机内维度（2026-12-20 补全）

- **影调键 Tone Key**：配方参数 `tk` 独立推高光/阴影支点（retro +0.08 奶白、hardmono −0.06 压黑），与曝光 ev 分开调；天空亮到过曝而阴影压得住靠它。
- **色相键 Hue Key**：negative 红退朱红、绿转偏蓝，cross 阴影青绿、高光黄，都是色相层而非全局饱和。
- **拍法构图**：28mm 广角现场感、前景大背景全清（深景深，不虚化背景讨好主体）、贴近拍、手持物/手指入镜是 GR 语言不是缺陷；裁切优先保前景与引导线。机内 35/50mm 裁切对应后期收窄视角，不拉伸。
- **高光重点测光**：宁欠勿过，只允许小面积灯芯或镜面反光溢出成白，暗部保层次；与低调曝光一致。
- 原 21 款配方：positive/negative/bleach/golden/bluehour/neon/portrait/alpine/window/mono/hardmono/cross/retro/flash/standard/vivid/softmono/hicontrast/hdrtone/cinema_yellow/cinema_green。

## HDF / 动态范围补偿 / 清晰度（2026-12-20 补全）

- `--hdf 0-1`：GR HDF 高光扩散，白色柔光晕。夜景灯光、演唱会、逆光人像叠 0.4–0.7；与 halation 红晕分开。
- `--drc 0-1`：动态范围补偿，自适应压高光抬阴影（按原图溢出/死黑比例缩放）。大光比逆光、夜景城市开 0.6–1.0。
- `--clarity 0-1`：中频对比，建筑/峭壁/街头纹理开 0.4–0.8；不是锐化，不出白边。人像慎用。
- 三者都是脚本确定性处理，主体保色会跳过这些效果；LUT 不含这三项（空间操作）。

## 印相响应

当前版以既有配方为基础，对中间调、肤色、白衣、深蓝和黄绿分别约束。正片保留红色密度并防止叶片转成棕色，负片减少中性亮部染黄。夜景在接近纯黑处逐步撤去暗部提亮。佳能人像减少橙色堆积，富士 Classic Chrome 给暗蓝留出层次，Velvia 控制草地和蓝天的饱和度，索尼暗部减少彩噪感。四款黑白保持通道一致。输出针对 sRGB 成片，不代表厂商固件或 RAW 色彩标定。实拍复核见[对照方法](field-workflow.md)。

### 本地印相响应

四组配方是基于 sRGB 的创作风格，未经相机同场标定。理光在街景冷暗部和暖光之间保留色差，佳能在人像中提亮肤色中间调并减少橙偏，富士分别调节染料密度和高饱和区域的彩度，索尼控制阴影色噪与近中性偏色。彩色配方对接近白色的区域逐渐回归原光色，保留有颜色的高光。标准、黑白和兼容路径不参与该调整。静态 LUT 只覆盖全局逐像素变换。

富士四款在默认与 rich 路径共用端点保护。源通道仍有层次时，接近边界的高彩像素沿同一色相温和收回，保留中间色与纯黑纯白。历史色域及 legacy 路径不启用。LUT 包含静态保护，后续颗粒、光学效果和额外增强调节仍可能带来剪切。
