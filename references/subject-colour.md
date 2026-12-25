# 人物和物体的选色边界

## 人物保色和黑白背景

独立空间模式 `selective`（Selective Color / 主体保色）适合彩衣、低彩环境与轮廓明确的人像。默认让全图共用柔和的明暗曲线，人物保留色相，浓色适当收敛，背景严格中性。明确要原色时加 `--subject-original`。无损 PNG 中纯白蒙版处与相同构图、缩放后的 sRGB 输入逐像素相等，JPEG 边缘可能串色。

`--subject-style` 可选 natural 自然保色、cinema 电影柔调、editorial 明亮杂志、street 街头反差、original 原色。五种处理共用同一款 selective。要确保执行保色，请用 `--recipe selective --subject-mask auto` 或提供人工蒙版。只传风格给 auto 时仍可能选全局配方。original 与 `--subject-original` 等价。默认 natural 会根据背景色彩分布调整灰阶混合，压低艳色并保护暖调中间色。优先放大检查发丝、镜框内外、发饰、手指间及衣袖空隙，背景有彩斑就修正蒙版。配合 `--subject-mask auto` 或人工蒙版，追加 `--subject-trimap repair.png` 只修局部。修正图用与转正去边校平后全图等大的 8 位灰度 PNG，128 保持当前蒙版，0 强制黑白，255 强制保色。先补正再裁切，预览和成片用同一文件。

若只需补正小片残色，先按完整校正图定位，给 `--subject-mask auto` 或人工蒙版追加 `--gray-point X Y R` 去掉背景残色，或 `--colour-point X Y R` 补回漏掉的颜色。可重复指定。X、Y 为左上起算的像素坐标，R 为 1 到 1024 像素的半径上限。先处理去色点，再处理保色点，最后由 --subject-trimap 覆盖。算法只沿近色连通区扩展。肤色与背景相近时改用精细蒙版。局部改色后放大核对，若进入扩图，原区坐标要随画布平移。PNG 内检查纯黑蒙版处三通道相等，JPEG 仅作预览。

```bash
"$PY" scripts/cinematic_frame.py input.jpg --mode preview --studio --subject-mask auto --grid none --full-preview --width 960 -o compare.png
"$PY" scripts/cinematic_frame.py input.jpg --recipe selective --studio --subject-mask auto --width 960 -o subject.png
"$PY" scripts/cinematic_frame.py input.jpg --recipe auto --studio --subject-mask person.png --subject-original --width 960 -o exact.png
```

- 裸 `--recipe auto` 在构图后判断人物证据、前后景色差与蒙版覆盖。分割不可用、色差弱或背景杂乱时沿用全局推荐。使用 `--studio --recipe selective` 时自动在完整校正图上分割并保护主体。只传 `--recipe selective` 同样启用上述保护。显式使用 `--classic` 且未提供蒙版时在构图后分割。要预先保护全身，预览和成片都带 `--subject-mask auto --smart-crop`。
- 显式保色蒙版让 auto 选中此款。自动分割由 setup 安装的本地 MediaPipe 模型完成。显式请求失败须修正蒙版。人工蒙版用与去边校正后全图等大的 8 位 L PNG，须有纯白人物和纯黑背景，灰色过渡。人脸、发丝、手指、袖口、镜片和同行者逐一核对。只保留某个人时提供人工蒙版。
- 构图放不下时沿用上文扩图流程。原区锁定，外扩完成后将原蒙版按同一偏移贴到黑底新画布，再按合并图坐标复核。不要把扩图遮罩或景深蒙版当保色蒙版。
- 此款独立渲染，跳过 R+、F+、虚化、颗粒及其他调色效果。静态 LUT 无法区分同色的衣服和背景。仍交付默认与 rich-v3 各 37 份，`selective` 由清单 `spatial_only` 单独说明，不占 LUT 数量。四品牌 F+ 另按红橙、叶绿、蓝青、肤色分区，数值见 references/scene-grading.md。

- 发丝、手指间隙、眼镜或相邻花草需要更细边界时，可用 `./setup.sh --matting` 安装 MODNet。安装后自动蒙版使用两种模型交叉检查，人工蒙版始终优先。查看 `matte_review` 与 `review_components`，误差大时按上文用灰度修正图。模型版本和复测见 [技术与复测](verification.md)。

`--subject-style auto` 根据亮度、背景与人物色彩选择 natural、cinema、editorial 或 street。需要完全原色时明确选 original。自动推荐会把保色试片与全局候选比较，背景彩度高、前后景亮度差过大或剪切严重时降低保色排名。检查分割分歧区域和发丝边缘。仅凭预览出现保色格不能判断最终选择。静态 LUT 不包含人物分割、边缘处理或 F+ 局部效果。

当语义模型在已确认的配件上找到相连区域而人像精修漏掉其中一段时，脚本会参考置信度、连接范围与原图边缘恢复颜色。孤立的包、背景车辆和相邻行人不会仅凭配件类别被补色。检查日志中的 accessory_review，尤其注意透明镜片和皮肤之间的空隙。必要时仍应提供校正点或人工蒙版。

联系表无蒙版时为 37 款全局效果、37 个槽位。有蒙版时增加 selective，共 38 款效果，另放原图对照，共 39 个槽位。
