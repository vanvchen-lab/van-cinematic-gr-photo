# 安装与诊断

使用 CPython 3.12 64 位，解压到全新目录。完整档固定 MediaPipe 0.10.21 官方轮子，支持 Linux x86_64 glibc 2.28+、Windows x64；macOS x86_64/arm64 存在同版官方轮子，但本次不宣称已验证。其他架构或 Python 3.13/3.14 不自动换包。在包含 SKILL.md 的根目录运行。安装器创建独立环境，核对模型、字体、依赖和随包 LUT，再进行推理、严格自检与出图。不要移植其他操作系统或旧版本的虚拟环境。既有解释器可用 `--venv` 指定，先用 `--inspect` 检查。遇到已安装的不同 OpenCV 发行包时改用新的环境目录。

## Linux

```bash
PYTHON=python3.12 ./setup.sh --matting --depth
PY=.venv/bin/python
"$PY" -B scripts/cinematic_frame.py --self-check --strict --full-models
"$PY" -B scripts/verify_luts.py --distribution
"$PY" -B scripts/check_rule_sync.py
```

如果解压工具丢掉了脚本执行位，可用 `PYTHON=python3.12 sh setup.sh --matting --depth`。通过 `VAN_ASSET_CACHE` 可指定已下载并核验的同名权重、许可、字体和 Linux 库包。pip 依赖另需下载或平台对应的离线 wheel。使用默认设置时不需要参考图库、开发用脚本或 GitHub 项目路径。普通安装需要联网下载指定依赖及校验资产；推理使用本地模型。官方声明输入照片不上传，但后续 MediaPipe SDK 存在遥测，本项目不以该声明代替实际离线核验。

## Windows PowerShell

在目标盘解压，用该盘上的独立虚拟环境，临时目录和下载缓存也可放在同一盘。直接运行 `python setup_env.py --matting --depth`，或调用 `./setup.ps1 --matting --depth`。使用 `$env:PYTHON` 指定启动解释器。安装后执行 `& .\.venv\Scripts\python.exe -B scripts/cinematic_frame.py --self-check --strict --full-models`。其他命令只需替换解释器。

## 隐私优先安装与验证

旧版官方轮子静态核查无已知 Clearcut/Play 遥测字串，候选锁定 `mediapipe==0.10.21`、`jax==0.4.38`、`jaxlib==0.4.38`、`ml-dtypes==0.5.1`、`scipy==1.15.3`、`protobuf==4.25.9`，保持 Pillow/NumPy/OpenCV 原固定版本。不要向已有新版 MediaPipe 环境静默降级；改用新 venv。直接运行 CLI 同样在载入 MediaPipe 之前检查发行包版本，发现非固定版时拒绝启动该 SDK，保留明确诊断，严格视觉模式不得跳过。上游在 [#6291](https://github.com/google-ai-edge/mediapipe/issues/6291) 明确新版遥测没有关闭 API，支持从公开源码构建或阻断主机；[官方隐私条款](https://developers.google.com/edge/mediapipe/legal/tos) 区分本地输入和遥测。这不是对所有旧版或新版本的绝对零联网担保。

先在获准联网的独立下载阶段从官方 PyPI 准备对应平台的全部 wheel 和使用固定 SHA-256 验证的模型/字体/系统库缓存。Linux 示例：

```bash
export VAN_ASSET_CACHE=/path/to/verified/assets
PYTHON=python3.12 ./setup.sh --venv .venv-private --offline --wheelhouse /path/to/wheels
```

Windows PowerShell：

```powershell
$env:VAN_ASSET_CACHE = 'D:/verified-assets'
./setup.ps1 --venv .venv-private --offline --wheelhouse 'D:/verified-wheels'
```

离线安装器使用 `--no-index`、仅本地 wheel，校验 wheelhouse 中 MediaPipe 官方轮子的 SHA；缺必需依赖或模型明确失败，不回退到网络或其他 SDK 版本。对应平台的官方 CPython 3.12 文件：

| 平台/官方 wheel | SHA-256 |
| --- | --- |
| Linux x86_64 `mediapipe-0.10.21-cp312-cp312-manylinux_2_28_x86_64.whl` | `956eb1ebc275c629e61b085b2cab89c3a5b9e93bad1bb107348d98dafb5a4bb5` |
| Windows x64 `mediapipe-0.10.21-cp312-cp312-win_amd64.whl` | `d07b5e69308411161286ea4e48be2ea3e9ab62745143fcb0cb4acced0517e341` |

Windows 只核对了官方 wheel 元数据及接口兼容范围，并未本机执行 Windows 安装/推理。支持 Linux x86_64 glibc≥2.28 与 Windows x64，macOS 存在同版本官方轮子但同样需当地复验；不自动换用不支持的架构、Python 3.13/3.14 或 Windows ARM。普通联网安装遵循 pip 当前来源配置；严格来源/隐私验收必须另备可信的官方 wheelhouse、按哈希核验并采用新鲜独立环境，不能凭版本号认定旧环境来源。选装 MODNet/MiDaS 时预先备齐对应模型和 ONNX 依赖。核心档保持与 HEIF 原降级规则一致。安装与推理验收阶段还应在 OS/VM 级可靠禁止所有外连并监测原生套接字：`--offline` 只控制本安装器的 pip/资产下载路径，不能拦截第三方原生二进制网络请求。不得把禁用代理、无日志或 Python socket mock 当作原生网络隔离证明。

### Muse 已有生产环境的无破坏迁移

如果原先 `.venv` 已装 MediaPipe 1.5.0，保留该目录与已核验的只读模型副本，不在其中执行卸载/降级或启动旧检测器。为 `.venv-private` 安装上述固定依赖；可用 `VAN_MODEL_DIR` 指向原本已校验的本地模型目录，或由预先校验的缓存复制到新的模型目录。完成后在可靠隔离断网的环境运行下列检查（选装模型时相应加 `--matting --depth` 与 `--full-models`）：

```bash
# 已安装后，只检查新 venv。VAN_MODEL_DIR 必须与安装时一致。
PYTHON=python3.12 ./setup.sh --venv .venv-private --inspect --offline
PY="$PWD/.venv-private/bin/python"
"$PY" -B -m pip check
"$PY" -B scripts/cinematic_frame.py --self-check --strict
"$PY" -B scripts/verify_luts.py --distribution
"$PY" -B scripts/check_rule_sync.py
```

完成脸/手/分割阳性实拍、空图、边界保护和原图处理的对照，并继续在同一断网环境观察运行、等待和退出。模型/遮罩/构图结果变化、网络尝试、未知环境一律先报告而非放行。仅在可重复验证完成后称本地视觉流程通过，并由接收方明确切换到新解释器：Linux `export VAN_PYTHON="$PWD/.venv-private/bin/python"`，Windows PowerShell `$env:VAN_PYTHON = (Resolve-Path '.venv-private/Scripts/python.exe').Path`；后续所有运行/预览/验收命令都用该解释器。保留原环境以便回到此前交付版本负责的运行配置，不应在新包内重新启用未验收的旧检测器。不自动改生产入口、不删除旧 venv。

当前 Linux CPython 3.12 的固定版本已用SHA-256 与官方记录一致的缓存离线安装、`pip check`、独立网络 namespace（仅 loopback，无外路由）与 seccomp 硬阻断所有 socket/create/connect/sendmsg/网络发送相关系统调用的双重隔离完成严格自检，三项 MediaPipe 视觉模型、YuNet、YOLOX 成功；这项实测仅涵盖已执行路径，不能替所有部署环境作无限范围的零联网担保。

## 能力与故障处理

- 默认模式提供基础与智能流程、验收依赖。`--no-acceptance` 省去仅用于色彩和图像质量验收的附加库，保留照片运行环境。两者均可选装 `--matting` 的 MODNet 和 `--depth` 的 MiDaS。两项均装好才加 `--full-models`。默认环境使用 `--self-check --strict`。
- `--core` 安装 Pillow、NumPy 和可选的 pillow-heif 解码器；安装与 `--inspect --core` 均要求核心版本、LittleCMS、FreeType、PNG/JPEG 带 ICC 的像素往返检查通过，不加载人脸/手/人体检测模型。HEIF 缺失只警告。可独立运行 `scripts/core_check.py` 检查。可显式 `--classic --rich` 作手动试色与取景，不能代替 Studio 严格主体保护。检测不可用时的像素保护不能定位整张脸、手或饰物。若严格检测失败，请修复环境后再运行。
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

## 资源与可重现性

大图按原分辨率、现有2GiB预算与额外余量执行。默认最多2个渲染工作者，VAN_RENDER_WORKERS 可显式设1..4，VAN_NUMERIC_THREADS 可设1..8；低资源环境自动回退串行。运行时不修改系统线程配置、不擅自缩小画面。验收记录需绑定真实解释器包版本、活动模型/字体、默认和显式 native 库、活跃LUT与源码；独立新旧venv不参与源码目录递归，以免证据被第三方文件误污染。
