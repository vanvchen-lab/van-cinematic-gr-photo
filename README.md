# van-cinematic-gr-photo

**电影画质 + 理光 GR 风格的照片后期 Skill**：确定性调色脚本负责裁切、黑边、调色与颗粒，扩图（outpaint）流程只补环境——一眼是电影剧照，细看是理光 GR 的直出味道。

风格蒸馏自 20 张电影画幅参考图的像素实测，以及 141 张理光照片的逐张场景调色分析（索引见 `references/scene-grading.md`）。参考图只学风格，不复刻其具体内容、人物与地点。

当前版本口径：**37 款配方、36 份 33³ LUT、四种画幅**，与 `SKILL.md`、`agents/openai.yaml`、`luts/manifest.json` 一致。

## 核心特点

- **四种画幅**：

  | 格式 | 内容画幅 | 黑边 | 适用 |
  |---|---|---|---|
  | `xpan` 超宽银幕 | 2.66:1（比影院 2.39:1 更宽） | 横版默认上下薄边各约 5.5%；手机竖屏全屏呈现时各 16.6% 并自动旋转 | 人物、城市、骑行近景 |
  | `univisium` | 2:1 | 四边约 5.5% 深炭黑框 | 山野风光、上下信息都重要的照片 |
  | `portrait195` 真竖屏（默认竖屏） | 9:19.5 | 无黑边、不旋转 | 手机满屏、壁纸、街头人物 |
  | `portrait20` 真竖屏 | 9:20 | 无黑边、不旋转 | 巷道、高楼、长屏设备 |

- **37 款配方，按主光选**（也可 `--recipe auto` 按场景与主光自动选配）：
  - 理光线：`positive`（正片）、`negative`（负片）、`bleach`（漂白旁路）、`standard`、`vivid`、`softmono`、`hicontrast`、`hdrtone`、`cinema_yellow`、`cinema_green`、`gr_snap`、`gr_mist`、`gr_night`
  - 场景线：`golden`（黄金时刻）、`bluehour`（蓝调时刻）、`neon`（夜景人工光）、`portrait`（人像）、`alpine`（高山晴日）、`window`（暗框透景）、`mono`（柔和黑白）、`hardmono`（硬黑白）、`cross`（正负逆冲）、`retro`（复古褪色）、`print400`（彩负印相）、`flash`（闪光直打）
  - 品牌色彩线：富士 `fuji_chrome`/`fuji_velvia`/`fuji_eterna`/`fuji_reala`、佳能 `canon_portrait`/`canon_detail`/`canon_land`、索尼 `sony_fl`/`sony_in`/`sony_sh`/`sony_vv2`

  先看照亮主体的光，再选配方，不是一键滤镜套所有照片。品牌配方是自调 sRGB 近似，未使用厂家 LUT 或同景 RAW 标定。
- **负片色相底子**：`negative` 不只是降饱和——红色从实亮退成褪色朱红，真绿色由偏黄转偏蓝，肤色排除在红层外；`positive` 相反，红实亮、绿偏黄橄榄。`print400` 与 `retro` 区分：前者冷影暖亮、保留色彩，后者暖黄褪色、奶白阴影。
- **胶片式调色引擎**：sigmoid 色调映射（高光滚降不发灰、饱和色不溢色）、阴影/中间调/高光四路调色、halation 高光红晕、随亮度变幅的细颗粒与暗角；另有 `--hdf` 高光扩散、`--drc` 动态范围补偿、`--clarity` 中频对比可叠加任意配方。
- **33³ 3D LUT**：36 款全局配方各一份 `luts/van-<配方>.cube`（`selective` 人物保色为空间蒙版效果，不进 LUT）（清单与编码口径见 `luts/manifest.json`），可导入剪映、Premiere、达芬奇给视频套同一调色（颗粒、暗角、halation 等空间操作不进 LUT，视频里另加；LUT 为近似调色，未在剪辑软件逐一实测）。
- **构图审美与检查**：全局构图优先（前景/主体/背景/天空层次），按 CADB 13 类构图判断原图结构；`--smart-crop` 用人脸/手部检测做必保区硬约束加显著性评分；`--grid thirds|golden|diagonal|fibonacci` 网格检查；`--mode preview` 生成 37 配方联系表（英文名后带中文）先选方向再精修。
- **扩图保主体**：裁切会伤主体时保留全高扩图（横幅左右扩、真竖屏上下扩），生成画布 + 蒙版只补背景；贴回时原区像素逐项核对，主体零变化，接缝自动分级检查，严重错位拒存重扩。
- **`--studio` 统一入口**：自动选配、五档强度试调、主体保护与智能构图一并开启；单图先交 37 款中英双语联系表与首选理由，多图或指定配方直接出正式图。
- **人物保色 `selective`**：背景全黑白、人物主体保持色彩，五种保色风格（natural/cinema/editorial/street/original），双模型分割加局部修色，发丝与衣物边缘逐项核对。
- **增强叠加**：`--rich` 丰彩、`--finish` 品牌纹理与动态范围、`--focus-mask` 景深虚化，可与任意配方组合；默认与 rich 各 36 份 LUT。
- **人物保真铁律**：不换脸、不混脸、不美颜、不重组五官；不重绘主体结构与材质；拒绝 HDR 提亮与明信片式高饱和；颗粒最后全图统一。

## 安装（fresh clone 一键 setup）

需要 **Python 3.12**（锁定依赖在 3.12.3 实测；Debian/Ubuntu 若缺 venv 模块，先 `sudo apt install python3.12-venv`）。

```bash
git clone https://github.com/vanvchen-lab/van-cinematic-gr-photo.git
cd van-cinematic-gr-photo
./setup.sh            # Windows: .\setup.ps1
```

`setup.sh` 调用 `setup_env.py`，一次完成：

1. 在仓库内建 `.venv`（已存在则复用，不删除）；
2. 按 `requirements-acceptance.txt` 安装全部锁定依赖（见下表）；
3. 下载 MediaPipe 人脸/手部模型与 YuNet 模型到 `.venv/models/`，逐个核对 SHA-256，并核对仓库内 `models/` 的 YOLOX 模型；
4. 系统没有 CJK 字体时下载 Noto Sans SC 到 `.venv/fonts/`（预览联系表的中文标签用；已有 Noto CJK/苹方/微软雅黑则跳过）；
5. Linux 缺 `libEGL/libGLES`（无头机器常见，MediaPipe 需要）时，把 libglvnd 库解包到 `.venv/usr/lib/`；桌面系统一般已由图形栈提供，也可 `sudo apt install libegl1 libgles2`；
6. 跑 `--self-check` 验收（CMS、字体、模型、EGL、OpenCV、MediaPipe 版本），再冒烟出图：37 配方预览、`print400` 成片、`--smart-crop --require-protection` 自动选配成片。

可选档位：

```bash
./setup.sh --no-acceptance   # 完整照片功能，跳过离线验收库（colour-science 等）
./setup.sh --core            # 只装 Pillow + NumPy：调色/画幅/预览/LUT，不含智能裁框保护
PYTHON=python3.12 ./setup.sh # 指定 3.12 解释器
```

作为 Codex Skill 使用：克隆到技能目录后在该目录跑一次 setup，调用时显式写 `$van-cinematic-gr-photo`：

```bash
git clone https://github.com/vanvchen-lab/van-cinematic-gr-photo.git ~/.codex/skills/van-cinematic-gr-photo
cd ~/.codex/skills/van-cinematic-gr-photo && ./setup.sh
```

### 依赖清单

| 档位 | 文件 | 内容 | 用途 |
|---|---|---|---|
| 核心 | `requirements.txt` | Pillow 10.2.0、NumPy 1.26.4 | 调色、画幅、黑边、预览、扩图画布/贴回、LUT 烘焙。Pillow 须含 LittleCMS 与 FreeType（官方 wheel 自带） |
| 完整 | `requirements-full.txt` | 核心 + MediaPipe 1.5.0、OpenCV contrib 4.11.0.86 | 智能裁框人脸/手必保区、接缝线条检查、YOLOX/YuNet 辅助自动选配 |
| 验收 | `requirements-acceptance.txt` | 完整 + colour-science 0.4.6、OpenColorIO 2.6.0、scikit-image 0.26.0 | 离线色彩/配准验收套件，不影响出图 |

模型与字体（setup 下载，运行时本地推理、不联网）：

| 文件 | 位置 | 来源 | SHA-256 |
|---|---|---|---|
| `blaze_face_short_range.tflite` | `.venv/models/` | MediaPipe 官方模型仓 | `b4578f35…0b0152f` |
| `hand_landmarker.task` | `.venv/models/` | MediaPipe 官方模型仓 | `fbc2a300…cde1` |
| `face_detection_yunet_2023mar.onnx` | `.venv/models/` | OpenCV Zoo（MIT，许可证随附） | `8f2383e4…2552fa4` |
| `object_detection_yolox_2022nov.onnx` | 仓库 `models/`（随 clone） | OpenCV Zoo（授权见 `models/YOLOX.LICENSE`） | `c5c2d13e…8063` |
| `NotoSansSC.ttf` | `.venv/fonts/`（无系统 CJK 时） | Google Fonts（SIL OFL 1.1，许可证随附） | `a3041811…f0da` |

完整哈希在 `setup_env.py` 里，下载后逐个校验，不符即拒绝安装。可用环境变量覆盖位置：`VAN_MODEL_DIR`、`VAN_NATIVE_DIR`、`VAN_CJK_FONT`（路径列表，系统分隔符分隔）。可选外部工具 `ssimulacra2` 只用于离线接缝回归（`scripts/accept_seams.py`），setup 不安装，缺省时相关用例明确跳过。

## 用法

先选解释器（setup 建的 venv），单图先看 37 配方预览、选定方向再出正式图；多图可按判断的配方直接出：

```bash
PY=.venv/bin/python        # Windows: .venv\Scripts\python.exe

# 环境自检
"$PY" scripts/cinematic_frame.py --self-check

# 37 配方联系表预览（同裁切同强度）
"$PY" scripts/cinematic_frame.py input.jpg --mode preview --format xpan -o preview.png

# studio 统一入口（推荐）：自动选配 + 强度试调 + 主体保护
"$PY" scripts/cinematic_frame.py input.jpg --studio --format xpan -o out.jpg
"$PY" scripts/cinematic_frame.py input.jpg --studio --format xpan --mode preview --width 960 -o preview.png

# 正式出图：超宽银幕 + 正片 / 自动选配 + 智能裁框保人物
"$PY" scripts/cinematic_frame.py input.jpg -o out.jpg --format xpan --recipe positive
"$PY" scripts/cinematic_frame.py input.jpg -o out.jpg --format xpan --recipe auto --smart-crop

# 2:1 黑框 + 负片；真竖屏 9:19.5
"$PY" scripts/cinematic_frame.py input.jpg -o out.jpg --format univisium --recipe negative
"$PY" scripts/cinematic_frame.py input.jpg -o tall.jpg --format portrait195 --recipe cinema_green

# 手机竖屏全屏呈现（厚黑边，自动旋转）
"$PY" scripts/cinematic_frame.py input.jpg -o phone.jpg --format xpan --presentation phone

# 构图网格检查
"$PY" scripts/cinematic_frame.py input.jpg -o check.jpg --format xpan --recipe golden --grid thirds
```

常用参数：`--fit crop|pad`（裁切填满或加边不裁）、`--focal-y 0.4`（裁框纵向位置）、`--strength 1.0`（调色强度）、`--grain 1.0`（颗粒倍率）、`--vignette 1.0`（暗角倍率）、`--hdf/--drc/--clarity 0-1`、`--strip-bars`（先剥已有黑边）、`--straighten 度数`（水平校正）。

扩图流程（主体装不进画幅时）：

```bash
# 生成扩图画布 + 蒙版 + 提示词，交给图像模型只生成蒙版白区
"$PY" scripts/cinematic_frame.py input.jpg -o canvas.png --mode outpaint-canvas --format xpan

# 生成图与画布等大对齐后贴回并核对原区
"$PY" scripts/cinematic_frame.py input.jpg --mode merge --generated generated.png --meta canvas_meta.json -o merged.png

# 全图统一调色收口（带 --seam-meta 复查接缝）
"$PY" scripts/cinematic_frame.py merged.png --format xpan --seam-meta canvas_meta.json -o final.jpg
```

改配方参数后重烘 36 份全局 LUT；跑回归：

```bash
"$PY" scripts/bake_luts.py
"$PY" scripts/run_tests.py --venv-python "$PY"
```

## 仓库结构

```
SKILL.md                  Skill 主文件：铁律、四种画幅、37 款选配方、出图与验收流程
README.md                 本文件
setup.sh / setup.ps1      一键 setup 入口（调用 setup_env.py）
setup_env.py              建 .venv、装锁定依赖、下载模型/字体、补 EGL、验收冒烟
requirements.txt          核心依赖（Pillow + NumPy）
requirements-full.txt     完整依赖（+ MediaPipe + OpenCV）
requirements-acceptance.txt 验收依赖（+ colour-science/OpenColorIO/scikit-image）
CHANGELOG.md              版本变更记录
config/                   配方/品牌/构图/保护/质量等参数配置（JSON）
references/
  style-dna.md            20 张参考图画幅与色彩像素实测
  scene-grading.md        141 张理光参考逐张索引与 37 款配方参数
  brand-styles.md         理光/富士/佳能/索尼品牌倾向与手动选配
  composition.md          构图细则与真竖屏裁框
  workflow.md             预览联系表、网格与校平流程
  subject-colour.md       人物保色 selective 蒙版规则
  quality-control.md      强度、暗部、兼容与返工检查
  repair-checks.md        分步扩图与局部清理验收
  user-rules.md           用户原定规则（构图审美、扩图、交付）
  installation.md         安装与诊断、降级边界
  verification.md         检测器、接缝、LUT 与回归技术记录
  optics.md               镜头与景深边界
  prompt-templates.md     扩图提示词模板
scripts/
  cinematic_frame.py      确定性调色 / 裁切 / 黑边 / 预览 / 扩图画布与贴回入口
  cli.py / pipeline.py    命令行与处理管线
  protection.py           人脸/手/主体保护与蒙版
  matching.py             场景/主光自动选配（YOLOX 辅助）
  vision.py               智能裁框检测与接缝诊断（MediaPipe/OpenCV，可选导入）
  safeguards.py           输入预算、摘要与发布保护
  bake_luts.py            36 款全局配方 33³ LUT 烘焙
  run_tests.py            回归套件统一入口
  test_*.py / accept_*.py 单元与离线验收（实片批次为本地文件，不随仓库）
models/
  object_detection_yolox_2022nov.onnx  YOLOX 人体占比模型（随仓库）
  YOLOX.LICENSE           YOLOX 授权
luts/                     van-<配方>.cube × 36 + manifest.json
agents/openai.yaml        Agent 元数据
```

setup 下载的模型与字体落在 `.venv/models/`、`.venv/fonts/`，不进仓库（`.venv/` 已 gitignore）。

## 许可证

MIT（模型与字体各自授权见上表）
