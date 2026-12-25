# 预览和水平校正操作

## 配方预览与水平校正（2026-12-20 补全）

- 用户要求色彩丰富、鲜活或旗舰风格时，先按品牌和场景选配方，再对比默认丰彩与 `--no-rich` 普通版。预览与成片保持同一设置，`--rich` 仍可显式指定。37 款全局配方不变，四款黑白和 standard 不增强。与 `--legacy`、`--original-gamut` 互斥。独立 LUT 见 luts/rich/，四品牌选片与复测见 references/scene-grading.md「丰彩 R+」。

- `--mode preview`：37 款全局配方，有保色蒙版时另加 `selective` 和原图对照（同裁切同强度），选方向用；正式出图仍单配方精修。
- `--straighten 度数`：水平校正，角度由看图判断后传入，脚本旋转并裁掉黑角。自动检测实测不可靠（合成图准、真实照片差几度），已否掉，不假装自动。
- 放大锐化已 pass（van 定）：不放大充数；但 2.66:1 主体装不下时扩图照常可以，扩图≠放大锐化。

## 断点恢复

从标准错误解析 `result_json=` 后的 JSON。只有 pending_generation 且画布、蒙版、提示词、元数据齐全时才进入生成。next_canvas 需要继续扩图，ready_for_grade 可进入复验调色。自动扩图保留参数和蒙版校验值。最终合并后执行 `python scripts/resume_grade.py merged.png --meta 最后一轮_meta.json -o final.png`。外部蒙版、深度图、偏好文件沿用原参数再次提供，脚本核对哈希并按各轮偏移还原位置。预览任务可加 `--recipe` 指定已选配方。成片仍需逐边复查。

超预算时先看最终画布、加框尺寸及超限步骤。可在首次构图、后续合并及恢复时均加 `--narrow-bands`，把分带行数从 192 降到 24。仍受 5000 万像素、单边 32768 与内存估算限制。不会自动缩小原图。

联系表无蒙版时为 37 款全局效果、37 个槽位。有蒙版时增加 selective，共 38 款效果，另放原图对照，共 39 个槽位。

扩图的 review_reasons 由任务元数据与合成 PNG 的 van_reviews 文本块传递。首次主体轮廓分割失败或低置信的 silhouette_review 必须保留到最终恢复结果，并逐边目检发丝、手脚与配件。各轮直接使用无损输出，外部重存会丢失文本块，须另查每轮 result_json。review 为 true 时逐项复核，completed 只表示处理结束。恢复时 mask_source 为 auto_recomputed 表示重新推断。预览按输出内容尺寸选配，preview_trial_size、tile_size 和 tone_review_target 分别记录选配尺寸、渲染尺寸和质检配方。
