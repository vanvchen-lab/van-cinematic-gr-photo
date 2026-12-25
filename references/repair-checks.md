# 分步扩图与局部清理验收

当智能裁框冲突时，脚本在原定路径旁生成带 _outpaint 后缀的首轮画布、提示词、黑白扩图遮罩及元数据。自动规划将每次增加的长或宽控制在当前相应尺寸约 60% 以内。remaining 列出后续目标长度。state 描述本轮画布发布时的状态。显式 --mode outpaint-canvas 保留原有自定尺寸方式。

每次只给图像编辑工具当前画布、当前遮罩和根据原图补全的提示词。保护区为黑色，不能修改人物。生成结果返回后用本轮输入执行 merge。第一次如果去边或校平，merge 也必须带同样参数。以下示例假设首次输入已校正。

```bash
"$PY" scripts/cinematic_frame.py source.png --mode merge --meta result_outpaint_meta.json --generated generated1.png -o merged1.png
"$PY" scripts/cinematic_frame.py merged1.png --mode outpaint-canvas --previous-meta result_outpaint_meta.json -o step2.png
"$PY" scripts/cinematic_frame.py merged1.png --mode merge --meta step2_meta.json --generated generated2.png -o merged2.png
```

读本次命令退出码和输出。status=next_canvas 时立即继续下一步，传上一轮无损合并图和上一轮元数据。不得再剥边、旋转或修改格式。status=ready_for_grade 后才运行最终 frame，--seam-meta 指向最后一轮元数据，--format 和 --screen-size 保持一致。自动配方将追溯校正后的第一张原图。所有旧接缝在最终缩放后重查，缩到原尺寸六成以下另查原尺寸。若原尺寸通过，缩图清晰度差明显但紧贴接缝的像素变化不超过相邻纹理、没有明显位移和连续细条，则保留 scale_dependent_detail 告警，必须放大复查。镜像、重复纹理、色温或光照异常需看 environment 输出。线段交点与角度只能提示透视疑点，仍须沿地平线、建筑和反射逐段复核。

## 去水印

原片带平台水印、昵称或小图标，默认先局部清理并保留构图，再调色或扩图。只有用户明确要求保留时才保留。真实招牌、场景文字和字幕不属于水印。 由助手主动判断叠印来源，不要求用户补指令或画蒙版。先锁定人物、真实文字、服装和器材图案，再只修正标记覆盖范围。蒙版需贴合字形，覆盖不透明和半透明笔画，不要用整块黑白矩形代替。使用转正后的完整 sRGB 图，修补结果须为无损 PNG。

```bash
"$PY" scripts/clean_overlay.py before.jpg --mask mark.png --protected people.png -o repaired.png
"$PY" scripts/inspection.py before.jpg repaired.png mark.png --protected people.png
```

对白色平台叠印，助手可先用以下命令生成候选笔画。L T R B 取转正后原图上人工确认的局部位置，右、下边界不含在内，笔画四周留几像素余量。可重复指定多个区域。不要照搬坐标或按整图角落猜测。只把确认为平台叠印的内容送入此步骤。

```bash
"$PY" scripts/clean_overlay.py before.jpg --white-roi "$L" "$T" "$R" "$B" -o draft.png
```

返回 `review_mask` 表示只生成了候选蒙版。仅用户目视确认的 ROI 存在粗亮中性内域时，候选白笔画检测的有界核按宽度适配；固定像素小角标维持旧核。候选不能授权写入、不扩大已审二值蒙版，蒙版外逐像素不变。把候选与转正原片叠看，确认没有漏掉描边、误选灯光或真实文字，再使用经检查的蒙版作为上方的 mark.png。白字若有抗锯齿边缘，可在清理步骤加 `--sample-border 1`，仅避开受污染的取样像素，不扩大实际写入范围。彩色、透明、复杂叠印交由助手按实际字形定位。脚本不做自动 OCR，直接执行 cinematic_frame.py 不能代替预检。底图与蒙版保留在工作目录，不作为成片发送。

助手先目视检查，合并平台标识、昵称、图标等覆盖笔画成 mark.png。脚本不靠文字位置猜测平台标识。清晰细字用本地 OpenCV 修复。复杂背景可用 `--candidate aligned.png` 提供同尺寸局部修复候选，脚本只取白色区域。没有保护区文件时省略两条命令的 `--protected`。与人物或真实文字重叠时先精修保护边界，不能安全还原就明确记录待复核，严禁凭空改脸或当作已清理。修复成功再用 repaired.png 预览、调色或发起扩图并原区贴回，禁止在最终成片上再次覆盖原始底图。

无标记、真实招牌及字幕沿用原图。用户明确保留时直接跳过修复，也可用 `--keep-watermark` 获取原图路径。保留分支不生成替代文件。若同时存在真实招牌和平台昵称，仅勾画昵称。不要改动历史照片。

mark 为二值灰度 PNG，白色为待清理笔画。people 为可选保护区，非零均禁止修改。标记之外必须逐像素不变，覆盖区至少 90% 的像素须有一个通道改变 3 级以上。浅色字与同色背景重叠可能误报，应重新精确划定笔画，禁止为通过测试故意涂抹。此检查不识别新字或全部残影。再看 100% 原图、合成图及扩图后旧四角，确保人脸、衣物、文字和图案没有损伤。
