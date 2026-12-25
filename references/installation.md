# 安装与诊断

使用 Python 3.12 64 位，解压到全新目录。在包含 SKILL.md 的根目录运行。安装器创建独立环境，核对模型、字体、依赖和随包 LUT，再进行推理、严格自检与出图。不要移植其他操作系统或旧版本的虚拟环境。既有解释器可用 `--venv` 指定，先用 `--inspect` 检查。遇到已安装的不同 OpenCV 发行包时改用新的环境目录。

## Linux

```bash
PYTHON=python3.12 ./setup.sh --matting --depth
PY=.venv/bin/python
"$PY" -B scripts/cinematic_frame.py --self-check --strict --full-models
"$PY" -B scripts/verify_luts.py --distribution
"$PY" -B scripts/check_rule_sync.py
```

如果解压工具丢掉了脚本执行位，可用 `PYTHON=python3.12 sh setup.sh --matting --depth`。通过 `VAN_ASSET_CACHE` 可指定已下载并核验的同名权重、许可、字体和 Linux 库包。pip 依赖另需下载或平台对应的离线 wheel。使用默认设置时不需要参考图库、开发用脚本或 GitHub 项目路径。安装可能需要网络，完成后本地调色与构图不向外发送照片。

## Windows PowerShell

在目标盘解压，用该盘上的独立虚拟环境，临时目录和下载缓存也可放在同一盘。直接运行 `python setup_env.py --matting --depth`，或调用 `./setup.ps1 --matting --depth`。使用 `$env:PYTHON` 指定启动解释器。安装后执行 `& .\.venv\Scripts\python.exe -B scripts/cinematic_frame.py --self-check --strict --full-models`。其他命令只需替换解释器。

## 能力与故障处理

- 默认模式提供基础与智能流程、验收依赖。`--no-acceptance` 省去仅用于色彩和图像质量验收的附加库，保留照片运行环境。两者均可选装 `--matting` 的 MODNet 和 `--depth` 的 MiDaS。两项均装好才加 `--full-models`。默认环境使用 `--self-check --strict`。
- `--core` 安装 Pillow、NumPy 和可选的 pillow-heif 解码器，可显式 `--classic --rich` 作手动试色与取景，不能代替 Studio 严格主体保护。检测不可用时的像素保护不能定位整张脸、手或饰物。若严格检测失败，请修复环境后再运行。
- `--inspect` 检查已有环境，例如 `PYTHON=python3.12 ./setup.sh --venv .venv --inspect --matting --depth`。先核实目标解释器、`VAN_MODEL_DIR`、`VAN_CJK_FONT` 与模型哈希。外部模型目录按只读处理。中文路径下的 YuNet、YOLOX 使用内存加载。安装器首先尝试系统库，在受支持的 Linux x86_64 环境按需校验、提取缺少的动态库到当前 venv。其他架构或不兼容系统按诊断安装原生库。
- 画布、蒙版与任务文件由脚本产生。补景需独立图像编辑工具或已生成的背景，须合并复验后才能算成片。

## HEIC / HEIF 直读

三档均包含 `pillow-heif==0.22.0`，保留原有 Pillow 10.2.0 调色环境。按内容识别，即使 iPhone 的 HEIF 扩展名误写成 `.jpg` 也无需转码。默认取主图、按容器/EXIF 方向显示，再沿用 JPEG 同一条 ICC → sRGB 路径；深度、缩略图、增益图不作为另一张照片。未携 ICC 时沿用原来的 RGB 解释，不宣称进行了 HDR 色调映射。仅有重复网格属性导致原生拒绝时，按字节折叠等价定义；不改原件、不解除解码限额。

一键脚本在缺少本平台解码 wheel 时会警告但继续安装 JPEG/PNG 功能；尝试读取 HEIF 会明确报错，不会生成替代图。用 `scripts/cinematic_frame.py --self-check` 查看 HEIF 状态。损坏、超预算、无法识别的格式明确失败。蒙版/深度图仍必须按既有规范提供。

## 接收方实拍回放

在技能目录下运行，替换路径并使用技能目录以外的全新输出目录。若未装增强模型，去掉 `--full-models` 并明确说明安装档位。

```bash
"$PY" -B scripts/accept_delivery.py --archive /path/skill.zip --full-models \
  --portrait /path/portrait.jpg --night /path/night.jpg \
  --landscape /path/landscape.jpg --out /path/new-review
```

脚本检查压缩包文件与安装位置是否一致、规则、LUT 和实际推理，输出四种画幅的同源方向对照、品牌和胶片样图、三次独立 Studio 处理。固定样图使用 pad 保全内容，Studio 使用默认智能取景。读 `summary.json` 查看每步命令、退出码和日志，区分 `pending` 与 `review`。脚本通过只表示检查成立，成片仍需按原尺寸核对。脚本不会上传文件。反馈时附必要的原图和输出、版本与错误记录，先确认日志路径和照片的分享范围。

常规维护可运行 `scripts/run_tests.py --level quick` 或 `--level full`。完整发布检查用 `scripts/run_tests.py --level release --batch 原图及旧样本目录 --fixtures 测试素材目录 --venv-python 目标解释器 --evidence 新证据目录`。该档还需要完整历史批次、验收依赖和 ssimulacra2。缺失、跳过和不通过分别记录。
