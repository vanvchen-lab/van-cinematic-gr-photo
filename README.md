# van-cinematic-gr-photo

**电影画质 + 理光 GR 风格的照片后期 Skill**：确定性调色脚本负责裁切、黑边、调色与颗粒，扩图（outpaint）流程只补环境——一眼是电影剧照，细看是理光 GR 的直出味道。

风格蒸馏自 20 张电影画幅参考图的像素实测，以及 141 张理光照片的逐张场景调色分析（索引见 `references/scene-grading.md`）。参考图只学风格，不复刻其具体内容、人物与地点。

## 核心特点

- **横竖画幅**：`xpan` 超宽银幕内容 2.66:1（比影院 2.39:1 更宽），横版默认上下薄黑边各约 5.5%，手机竖屏全屏呈现时各 16.6%；`univisium` 内容 2:1，四边约 5.5% 深炭黑框，适合山野风光与上下信息都重要的照片；`portrait195` 真竖屏 9:19.5（默认）与 `portrait20` 9:20，无黑边、不旋转，适合手机满屏与壁纸。
- **35 种配方，按主光选**：理光线 `positive`（正片）、`negative`（负片）、`bleach`（漂白旁路）、`standard`、`vivid`、`softmono`、`hicontrast`、`hdrtone`、`cinema_yellow`、`cinema_green`、`gr_snap`、`gr_night`、`gr_mist`；场景线 `golden`（黄金时刻）、`bluehour`（蓝调时刻）、`neon`（夜景人工光）、`portrait`（人像）、`alpine`（高山草场）、`window`（暗框透景）、`mono`（柔和黑白）、`hardmono`（硬黑白）、`cross`（正负逆冲）、`retro`（复古褪色）、`flash`（闪光直打）；品牌色彩线富士 `fuji_velvia`/`fuji_chrome`/`fuji_eterna`/`fuji_reala`、佳能 `canon_portrait`/`canon_land`/`canon_detail`、索尼 `sony_fl`/`sony_in`/`sony_sh`/`sony_vv2`。先看照亮主体的光，再选配方，不是一键滤镜套所有照片。
- **负片色相底子**：`negative` 不只是降饱和——红色从实亮退成褪色朱红，真绿色由偏黄转偏蓝，肤色排除在红层外；`positive` 相反，红实亮、绿偏黄橄榄。
- **胶片式调色引擎**：sigmoid 色调映射（高光滚降不发灰、饱和色不溢色）、阴影/中间调/高光四路调色、halation 高光红晕、随亮度变幅的细颗粒与暗角；另有 `--hdf` 高光扩散、`--drc` 动态范围补偿、`--clarity` 中频对比可叠加任意配方。
- **33³ 3D LUT**：35 种配方各一份 `luts/van-<配方>.cube`，可导入剪映、Premiere、达芬奇给视频套同一调色（颗粒、暗角、halation 等空间操作不进 LUT，视频里另加；LUT 为近似调色，未在剪辑软件逐一实测）。
- **构图审美与检查**：按 CADB 13 类构图判断原图结构，裁切顺原构图走；`--grid thirds|golden|diagonal|fibonacci` 网格检查主体位置；`--mode preview` 生成 35 配方联系表先选方向再精修。
- **扩图保主体**：裁切会伤主体时保留全高左右扩，生成画布 + 蒙版只补背景；贴回时原区像素逐项核对，主体零变化，接缝自动检查并报警。
- **人物保真铁律**：不换脸、不混脸、不美颜、不重组五官；不重绘主体结构与材质；拒绝 HDR 提亮与明信片式高饱和；颗粒最后全图统一。

## 安装

作为 Codex Skill 使用（克隆到技能目录，调用时显式写 `$van-cinematic-gr-photo`）：

```bash
git clone https://github.com/vanvchen-lab/van-cinematic-gr-photo.git ~/.codex/skills/van-cinematic-gr-photo
```

脚本也可独立运行，依赖 Python 3 + Pillow + NumPy：

```bash
pip install Pillow numpy
```

## 用法

单图先看 35 配方预览、选定方向再出正式图；多图可按判断的配方直接出：

```bash
# 35 配方联系表预览（同裁切同强度）
python3 scripts/cinematic_frame.py input.jpg --mode preview --format xpan -o preview.png

# 正式出图：超宽银幕 + 正片
python3 scripts/cinematic_frame.py input.jpg -o out.jpg --format xpan --recipe positive

# 2:1 黑框 + 负片
python3 scripts/cinematic_frame.py input.jpg -o out.jpg --format univisium --recipe negative

# 手机竖屏全屏呈现（厚黑边，自动旋转）
python3 scripts/cinematic_frame.py input.jpg -o phone.jpg --format xpan --presentation phone

# 构图网格检查
python3 scripts/cinematic_frame.py input.jpg -o check.jpg --format xpan --recipe golden --grid thirds
```

常用参数：`--fit crop|pad`（裁切填满或加边不裁）、`--focal-y 0.4`（裁框纵向位置）、`--strength 1.0`（调色强度）、`--grain 1.0`（颗粒倍率）、`--vignette 1.0`（暗角倍率）、`--strip-bars`（先剥已有黑边）、`--straighten 度数`（水平校正）。

扩图流程（主体装不进画幅时）：

```bash
# 生成扩图画布 + 蒙版 + 提示词，交给图像模型只生成蒙版白区
python3 scripts/cinematic_frame.py input.jpg -o canvas.png --mode outpaint-canvas --format xpan

# 生成图与画布等大对齐后贴回并核对原区
python3 scripts/cinematic_frame.py input.jpg --mode merge --generated generated.png --meta canvas_meta.json -o merged.png

# 全图统一调色收口
python3 scripts/cinematic_frame.py merged.png --format xpan -o final.jpg
```

改配方参数后重烘 LUT：

```bash
python3 scripts/bake_luts.py
```

## 仓库结构

```
SKILL.md                  Skill 主文件：铁律、画幅、选配方、出图与验收流程
references/
  style-dna.md            20 张参考图画幅与色彩像素实测
  scene-grading.md        141 张理光参考逐张索引与 35 种配方参数
  prompt-templates.md     扩图提示词模板
scripts/
  cinematic_frame.py      确定性调色 / 裁切 / 黑边 / 预览 / 扩图画布与贴回
  bake_luts.py            35 种配方 33³ LUT 烘焙
luts/                     van-<配方>.cube × 35
agents/openai.yaml        Agent 元数据
```

## 许可证

MIT
