# 安装和诊断

在技能根目录运行。基础调色依赖 Pillow 和 NumPy。智能流程使用完整环境。完整安装时加 `--matting --depth` 安装 MODNet 和 MiDaS，默认安装可省略这两个可选模型。

Linux 或 macOS 使用 `./setup.sh --matting --depth`，Windows PowerShell 使用 `python setup_env.py --matting --depth`。新环境的解释器通常在 .venv/bin/python 或 .venv/Scripts/python.exe。本机使用 ~/.venvs/van-cinematic-gr-photo/bin/python。手动指定环境时给安装器传 `--venv`，之后始终使用同一解释器。

运行 `python scripts/cinematic_frame.py --self-check --strict --full-models` 验证两种增强模型和标准检测器。标准环境去掉 `--full-models`，缺少可选模型时会明确提示。推理失败先检查解释器、VAN_MODEL_DIR、依赖和权重校验，再重试。禁止静默切换到中心裁切。基础安装仅适用于显式选择的手动流程。

保护人物、扩图和交付仍须复核原片。模型推理通过只说明能调用。平台安装细节、版本和历史复测见[技术记录](verification.md)。

已有安装可运行 `python setup_env.py --inspect --venv ~/.venvs/van-cinematic-gr-photo` 查看目标解释器、环境和资源，再用目标 Python 做严格推理检查。quick 用于快速检查，full 为常规测试。完整发布检查用 `python scripts/run_tests.py --level release --batch 原图目录 --fixtures 测试素材目录 --venv-python 目标解释器 --evidence 新证据目录`。需要历史回归素材和外部质量工具。缺失或跳过的项目单独列出。
