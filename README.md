# van-cinematic-gr-photo

把普通照片后期成电影画质 + 理光 GR 风格的 Codex / Agent Skill。

蒸馏自 20 张参考图的像素实测：两种画幅、低调曝光、深黑、暖金高光与青蓝阴影、细颗粒与暗角，以及理光 GR 三种 Image Control 配方（Positive Film / Negative Film / Bleach Bypass）的场景映射。

## 两种画幅

- **xpan 超宽银幕**：内容 2.66:1（比影院 2.39:1 更宽）。横图交付默认上下薄黑边各约 5.5%；手机竖屏全屏呈现时上下黑边各 16.6%。
- **univisium 2:1**：内容 2:1，四边约 5.5% 深炭黑框，适合山野风光与上下信息都重要的照片。

## 安装（Codex）

把本仓库克隆到 Codex 技能目录，调用时显式写 `$van-cinematic-gr-photo`：

```bash
git clone https://github.com/vanvchen-lab/van-cinematic-gr-photo.git ~/.codex/skills/van-cinematic-gr-photo
```

## 脚本用法

确定性调色（裁切、黑边、颗粒、暗角）不靠生成模型猜，扩图才用生成式处理：

```bash
pip install Pillow numpy
python3 scripts/cinematic_frame.py input.jpg -o out.jpg --format xpan --recipe positive
python3 scripts/cinematic_frame.py input.jpg -o out.jpg --format univisium --recipe negative --presentation phone
python3 scripts/cinematic_frame.py input.jpg -o canvas.png --mode outpaint-canvas --format xpan
```

扩图模式同时产出 `canvas_mask.png`（白区待生成）与 `canvas_prompt.txt`，提示词模板见 `references/prompt-templates.md`，风格实测数据见 `references/style-dna.md、references/scene-grading.md（73 张理光参考图场景调色逻辑）`。

## 铁律

人物与主体保真：不换脸、不美颜、不重绘结构；扩图只补环境，不发明新人物与文字；拒绝 HDR 提亮与明信片式高饱和；颗粒最后全图统一收口。
