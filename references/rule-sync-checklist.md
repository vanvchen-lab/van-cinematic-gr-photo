# 规则同步核对清单

这份清单用于修改会影响成片解释、默认值、画幅、交付方向、配方数量或安装能力的规则。它的目的在于防止 `SKILL.md`、配置、脚本、交接记忆和发布包出现不同口径。

## 规则来源

`config/defaults.json` 是运行时默认值和画幅交付集合的唯一脚本来源。`SKILL.md`、`references/user-rules.md`、`references/verification.md` 和交接记忆负责说明同一规则，不能各自定义另一套默认值。脚本不得重复硬编码旋转格式、旋转角度或 rich 默认值。

## 修改前

- [ ] 明确本次变化影响的规则名、旧行为、新行为和兼容参数。
- [ ] 确认不删除 37 款配方、四种画幅和 `selective` 空间模式。
- [ ] 确认人物保真、不 HDR 化、可见滤镜、绿不发翠和默认 `rich-v3` 仍然成立。
- [ ] 若调整配方族影调，明确记录 GR 族深黑合同与胶片族抬黑/压顶合同，避免把“深黑不死黑”误套到所有配方。
- [ ] 确认不会覆盖原图、成品图、历史 staging、历史 LUT 或历史 ZIP。

## 同步修改

- [ ] 先更新 `config/defaults.json` 的单一来源。
- [ ] 同步 `SKILL.md` 的执行口径和画幅表。
- [ ] 同步 `references/user-rules.md`、`references/verification.md` 及相关技术记录。
- [ ] 同步 CLI、pipeline、resume/recovery 和测试中的默认读取逻辑。
- [ ] 同步交接记忆或当次交付 Markdown，写清旧规则、新规则和兼容开关。
- [ ] 配方显示名必须覆盖全部 37 款，功能标签不能因为显示名补全而改变调色语义。
- [ ] 安装说明要区分完整安装、`--no-acceptance`、`--core`、可选 MODNet 和可选 MiDaS 的能力边界。

## 平台水印专项

- [ ] 原片带平台水印、昵称或小图标，默认先局部清理并保留构图，再调色或扩图。只有用户明确要求保留时才保留。真实招牌、场景文字和字幕不属于水印。
- [ ] 同步 SKILL.md、user-rules.md、repair-checks.md、quality-control.md、config/defaults.json 和 scripts/clean_overlay.py，并让 Muse 检查外部记忆。
- [ ] 分别测试平台叠印、显式保留、真实招牌和字幕、保护区冲突。调色、扩图、合并的底图一致，旧水印位置不复现，蒙版外改动为零。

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
- [ ] `film_grit` 至少检查一张近景人像、一张全身/半身人像和一张逆光或夜景人像，确认粗颗粒统一、暗部有层次、肤色与服装纹理未被墨绿吞掉。
- [ ] 只把清理后的完整目录打包，排除 `.venv`、`__pycache__`、`.pyc`、日志和测试输出。
- [ ] 在详细 Markdown 中记录改了什么、为什么改、验证结果、跳过项和已知限制。

## 交接复核

- [ ] 将记忆原文、当前用户指令、配置、说明表、实际日志和恢复任务逐项对照。外部记忆无法读取或更新时，在交接文档写清待核对项。不可声称脚本已核验外部记忆。
- [ ] 对比同一张实拍 PNG 的默认输出和 `--no-deliver-rotate` 输出。两种横幅逐像素等于顺时针转 90° 的对照，两种竖幅逐像素不变。再分开检查边框和内容比例。
- [ ] 从新 ZIP 解压，运行 `scripts/verify_luts.py --distribution`。普通和 rich 各一份活动快照，静态表与活动表逐个一致。禁止漏发点号目录或夹带历史快照。
- [ ] 在新环境用 `scripts/accept_delivery.py` 复查实际包、四画幅、自动与手选路径，区分成功出片、待扩图、人工复核、失败与缺样。接收方交回摘要、对应日志与原尺寸对照。

- [ ] 改动人物或颗粒规则后同步核对手选 pad、预览、自动试调和受保护恢复。按同源同尺寸、固定种子、关闭和开启颗粒复核，保留无脸、无人体与模型不可用的区分。
- [ ] 安装交接使用完整归档 SHA-256 和同源清单，复核同名异图、错误快照与蒙版越界的拒绝路径。分开记录待扩图、人工复核和已完成。

- [ ] 固定配方、强度、取景、种子和身体手部证据时，`film_grit` 默认 `body_only`，增删脸框不得改变调色或颗粒。 对照 `scene-grading.md`、质检、验证、入口和配置。人体与手部仍受保护。验证构图防裁、选配及质检仍读取脸框。

- [ ] 四宽 913/1320/1860/3286 同裁框对照；固定配方、强度及 seed，分别关闭/开启颗粒并统一 640/913px 手机预览。核对局部 RMS、自相关尺度、film_grit 非颗粒 RGB 和两 LUT、原区/水印保护、HEIF 直读。
