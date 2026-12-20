# 提示词模板（扩图与生成式修图）

确定性调色/裁切/黑边不用提示词，走 scripts/cinematic_frame.py。只有扩图、或用户明确要生成式改图时用下面模板。把方括号换成原图实际内容；禁止删减保真约束。

## 一、扩图（outpaint）中文模板

把这张照片向[左/右/左右]扩展成[2.66:1超宽银幕/2:1]画幅，只生成蒙版白色区域，黑色区域一个像素都不许改。

原图内容：[场景、主体位置、光线方向与时间、天气、地平线高度]。
扩展区域只能延续原有环境：[天空与云层/山体走向/路面与路肩/海面/草地/建筑立面]，透视、地平线、消失点、光线方向、色温、景深、清晰度与原图完全连续，像同一台相机同一瞬间拍下的更宽画面。
匹配原片现有色彩和噪声，不预加调色、颗粒、暗角或黑边。
禁止：新增人物、车辆、动物、文字、招牌、logo；改变原有主体、人脸、服装、建筑结构；HDR提亮；过度锐化；新区域比原图更清晰或更干净。

## 二、扩图英文模板（模型英文更稳时）

Outpaint this photo to a [2.66:1 ultra-wide cinematic / 2:1 Univisium] frame. Generate ONLY the white mask area; do not alter a single pixel of the black area.
Scene: [subject, position, light direction, time of day, weather, horizon height].
The extension must continue the existing environment only: [sky and clouds / mountain ridge / road and shoulder / sea / grassland / building facade], with identical perspective, horizon, vanishing point, light direction, color temperature, depth of field and sharpness, as if shot wider in the same instant on the same camera.
Match the original color and noise. Do not add grading, grain, vignette or borders.
Forbidden: new people, vehicles, animals, text, signs, logos; changing the subject, faces, clothing or architecture; HDR shadow lifting; oversharpening; extension cleaner or sharper than the original.

## 三、合成与收尾

每步使用 PNG 画布，按蒙版贴回原有区域。检查透视和接缝后，最终合成图只跑一次 frame，配方和黑边按 SKILL.md。

## 四、扩图量决策

- 需扩宽度 ≤ 原图宽的60%：先查两侧是否适合延展。
- 60%–120%：可扩，背景须简单连续（天空、海、山、路、草地）；扩后重点查接缝与透视。
- >120%（常见于竖图扩2.66:1）：先建议改2:1或裁切构图；用户坚持时分两步扩（先扩到中间比例、检查、再扩到目标），每步都保原图区不动。 可先用 univisium 画布，再对合成图用 xpan。若最终目标就是 2:1，先裁去不重要的上下区域或另制中间宽度的蒙版。
- 扩图区含人脸/手/文字/复杂建筑：不扩该侧，改裁切或换画幅。
