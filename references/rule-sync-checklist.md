# 规则同步核对清单

这份清单用于修改会影响成片解释、默认值、画幅、交付方向、配方数量或安装能力的规则。它的目的在于防止 `SKILL.md`、配置、脚本、交接记忆和发布包出现不同口径。

## 规则来源

`config/defaults.json` 是运行时默认值和画幅交付集合的唯一脚本来源。`SKILL.md`、`references/user-rules.md`、`references/verification.md` 和交接记忆负责说明同一规则，不能各自定义另一套默认值。脚本不得重复硬编码旋转格式、旋转角度或 rich 默认值。

## 修改前

- [ ] 明确本次变化影响的规则名、旧行为、新行为和兼容参数。
- [ ] 确认不删除 37 款配方、四种画幅和 `selective` 空间模式。
- [ ] 确认人物保真、不 HDR 化、可见滤镜、绿不发翠和默认 `rich-v3` 仍然成立。
- [ ] 确认不会覆盖原图、成品图、历史 staging、历史 LUT 或历史 ZIP。

## 同步修改

- [ ] 先更新 `config/defaults.json` 的单一来源。
- [ ] 同步 `SKILL.md` 的执行口径和画幅表。
- [ ] 同步 `references/user-rules.md`、`references/verification.md` 及相关技术记录。
- [ ] 同步 CLI、pipeline、resume/recovery 和测试中的默认读取逻辑。
- [ ] 同步交接记忆或当次交付 Markdown，写清旧规则、新规则和兼容开关。
- [ ] 配方显示名必须覆盖全部 37 款，功能标签不能因为显示名补全而改变调色语义。
- [ ] 安装说明要区分完整安装、`--no-acceptance`、`--core`、可选 MODNet 和可选 MiDaS 的能力边界。

## 翻转规则专项

- [ ] `xpan` 2.66:1 默认向右旋转 90 度交付。
- [ ] `univisium` 2:1 默认向右旋转 90 度交付。
- [ ] `portrait195` 9:19.5 不旋转。
- [ ] `portrait20` 9:20 不旋转。
- [ ] `--no-deliver-rotate` 能保留横向文件。
- [ ] `--deliver-rotate` 和恢复任务沿用同一配置语义。
- [ ] 日志明确记录 `deliver_rotate=yes|no`。
- [ ] 实测至少一张 `xpan`，确认输出宽高交换并且内容方向为顺时针旋转后的竖屏呈现。

## 验证和发布

- [ ] 运行 `python scripts/check_rule_sync.py`。
- [ ] 运行 `python scripts/cinematic_frame.py --self-check --strict`。
- [ ] 运行 `python scripts/test_contract.py` 和受影响的回归测试。
- [ ] 修改配方参数后运行 `python scripts/bake_luts.py` 以及 `python scripts/bake_luts.py --rich`。
- [ ] 运行普通与 rich LUT 的 manifest、generation 和 readback 验证，确认各为 37 份且与配方一致。
- [ ] 对人物、高彩背景、植被、逆光、夜景和四种画幅做实拍抽样，检查肤色、纹理、深黑和绿色情况。
- [ ] 只把清理后的完整目录打包，排除 `.venv`、`__pycache__`、`.pyc`、日志和测试输出。
- [ ] 在详细 Markdown 中记录改了什么、为什么改、验证结果、跳过项和已知限制。
