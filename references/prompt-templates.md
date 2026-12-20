# 提示词模板（扩图与生成式修图）

确定性调色/裁切/黑边不用提示词，走 scripts/cinematic_frame.py。只有扩图、或用户明确要生成式改图时用下面模板。把方括号换成原图实际内容；禁止删减保真约束。

## 一、扩图（outpaint）中文模板

把这张照片向[左/右/左右]扩展成[2.66:1超宽银幕/2:1]画幅，只生成蒙版白色区域，黑色区域一个像素都不许改。

原图内容：[场景、主体位置、光线方向与时间、天气、地平线高度]。
扩展区域只能延续原有环境：[天空与云层/山体走向/路面与路肩/海面/草地/建筑立面]，透视、地平线、消失点、光线方向、色温、景深、清晰度与原图完全连续，像同一台相机同一瞬间拍下的更宽画面。
风格：电影画质，理光GR质感，低调曝光，深黑压实，暖金高光与青蓝阴影，[Positive Film浓郁正片/Negative Film克制负片]色彩，细腻胶片颗粒，轻微暗角，深景深。
禁止：新增人物、车辆、动物、文字、招牌、logo；改变原有主体、人脸、服装、建筑结构；HDR提亮；过度锐化；新区域比原图更清晰或更干净。

## 二、扩图英文模板（模型英文更稳时）

Outpaint this photo to a [2.66:1 ultra-wide cinematic / 2:1 Univisium] frame. Generate ONLY the white mask area; do not alter a single pixel of the black area.
Scene: [subject, position, light direction, time of day, weather, horizon height].
The extension must continue the existing environment only: [sky and clouds / mountain ridge / road and shoulder / sea / grassland / building facade], with identical perspective, horizon, vanishing point, light direction, color temperature, depth of field and sharpness, as if shot wider in the same instant on the same camera.
Look: cinematic still, Ricoh GR rendering, low-key exposure, deep crushed blacks, warm amber highlights against teal-blue shadows, [Positive Film dense slide color / Negative Film muted print color], fine luminance grain, slight vignette, deep focus.
Forbidden: new people, vehicles, animals, text, signs, logos; changing the subject, faces, clothing or architecture; HDR shadow lifting; oversharpening; extension cleaner or sharper than the original.

## 三、生成式整体改图（仅当确定性调色做不到时）

把这张照片后期成电影剧照质感：[2.66:1/2:1]画幅、上下纯黑黑边（各占画布高16.6%，2:1时四边约5.5%深炭黑框），低调曝光约-1EV，深黑压实，高光暖金带轻微辉光，阴影与天空青蓝，地面赭石土黄，植被压暗成橄榄绿，理光GR [Positive/Negative] Film色彩，细颗粒，轻暗角，深景深。
严格保留：所有人物的人脸、表情、发型、眼镜、服装、站位与比例，主体结构、透视、材质与反射；不换脸、不美颜、不新增或删除任何元素、不加文字。
禁止：HDR、阴影发灰、翠绿、霓虹饱和、天空死白、磨皮、锐化光晕。

## 四、扩图量决策

- 需扩宽度 ≤ 原图宽的60%：直接扩，风险低。
- 60%–120%：可扩，背景须简单连续（天空、海、山、路、草地）；扩后重点查接缝与透视。
- >120%（常见于竖图扩2.66:1）：先建议改2:1或裁切构图；用户坚持时分两步扩（先扩到中间比例、检查、再扩到目标），每步都保原图区不动。
- 扩图区含人脸/手/文字/复杂建筑：不扩该侧，改裁切或换画幅。
