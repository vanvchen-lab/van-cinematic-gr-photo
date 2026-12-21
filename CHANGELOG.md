# 本地维护记录

## 人物保护与可恢复扩图

- 首次构图的显式编辑参数也启用主体保护。新增深度构图、窄带处理、扩图恢复与结构化结果。
- 36 款全局配方与两套 LUT 保持兼容。调整局部增强、自动保色试调和蒙版边缘。
- 新增本机环境检查与分级回归。以下为历史变更。

## 智能默认与模块整理

- 初始 frame 和 preview 在未指定编辑选项时使用 studio。旧批处理可指定 --classic。指定编辑选项时仍显式传 --studio 启用智能流程。
- cinematic_frame.py 保留命令入口和原函数导入。cli 解析选项，pipeline 组织处理，protection 与 composition 决定保护范围及裁框，canvas 和 seams 负责扩图及接缝，grading、preview、quality 分管调色、预览和质量检查。
- config 中的 recipes 保持原有顺序，brands 保留四品牌及增强参数。defaults 管理默认项与画幅。models 共用安装和调用信息。composition、protection、quality 存放居中惩罚、边缘保护比例和旧边框提示、明暗剪切和对齐误差阈值。
- 规则分册见 SKILL.md。修改参数后运行测试和 LUT 复烘核对。更新用户规则时须逐项审阅并同步更新保护测试。
