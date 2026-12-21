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

用户要求去水印时，先锁定人物和真实文字，再只修正标记覆盖范围。蒙版需贴合字形，覆盖不透明和半透明笔画，不要用整块黑白矩形代替。使用转正后的完整 sRGB 图，修补结果须为无损 PNG。

```bash
"$PY" scripts/inspection.py before.jpg repaired.png mark.png --protected people.png
```

mark 为二值灰度 PNG，白色为待清理笔画。people 为可选保护区，非零均禁止修改。标记之外必须逐像素不变，覆盖区至少 90% 的像素须有一个通道改变 3 级以上。浅色字与同色背景重叠可能误报，应重新精确划定笔画，禁止为通过测试故意涂抹。此检查不识别新字或全部残影。再看 100% 原图、合成图及扩图后旧四角，确保人脸、衣物、文字和图案没有损伤。
