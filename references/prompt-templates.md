# 提示词模板（扩图与生成式修图）

确定性调色/裁切/黑边不用提示词，走 scripts/cinematic_frame.py。只有扩图、或用户明确要生成式改图时用下面模板。把方括号换成原图实际内容；禁止删减保真约束。

## 一、扩图（outpaint）中文模板

把这张照片按下列增量扩展成{width}x{height} 像素（左 {left_px}，右 {right_px}，上 {top_px}，下 {bottom_px}，起点 {paste_x},{paste_y}），只生成蒙版白色区域，黑色区域一个像素都不许改。

原图内容：[场景、主体位置、光线方向与时间、天气、地平线高度]。
扩展区域只能延续原有环境：[天空与云层/山体走向/路面与路肩/海面/草地/建筑立面]，透视、地平线、消失点、光线方向、色温、景深、清晰度与原图完全连续，像同一台相机同一瞬间拍下的完整画面。
匹配原片现有色彩和噪声，不预加调色、颗粒、暗角或黑边。
禁止：新增人物、车辆、动物、文字、招牌、地标、重复轮廓、logo；改变原有主体、人脸、服装、建筑结构；HDR提亮；过度锐化；新区域比原图更清晰或更干净。

## 二、扩图英文模板（模型英文更稳时）

Outpaint this photo to {width}x{height} pixels (left {left_px}, right {right_px}, top {top_px}, bottom {bottom_px}, paste at {paste_x},{paste_y}). Generate ONLY the white mask area; do not alter a single pixel of the black area.
Scene: [subject, position, light direction, time of day, weather, horizon height].
The extension must continue the existing environment only: [sky and clouds / mountain ridge / road and shoulder / sea / grassland / building facade], with identical perspective, horizon, vanishing point, light direction, color temperature, depth of field and sharpness, as if shot with this framing in the same instant on the same camera.
Match the original color and noise. Do not add grading, grain, vignette or borders.
Forbidden: new people, vehicles, animals, text, signs, landmarks, duplicated contours, logos; changing the subject, faces, clothing or architecture; HDR shadow lifting; oversharpening; extension cleaner or sharper than the original.

## 三、合成与收尾

1. 横幅通常向左右补环境。真竖屏按需向上补天空、向下补路面，超长图改补左右。使用 PNG 画布，记录正向原图 W、H 与画布宽高。左上角只读本轮 meta 的 paste_x、paste_y，禁止重新居中。使用脚本注入本轮尺寸的 _prompt.txt。
2. 合成前确认返回尺寸、尺度与位置。以固定背景线和主体边缘叠图核准；错位、缩放、变形时重新生成，禁止扭曲主体去迁就背景。
3. 优先整块恢复原图，蒙版边界放在背景，羽化仅限新增背景。玩偶耳尖、绒毛、耳间空隙与邻近背景整体保护。生成区若出现第二道耳缘，清退该次结果，重新限定背景；禁止沿耳朵描边贴回。
4. 调色前逐像素比对原图区（差值应全零），再以100%和200%交替查看原图与合成图，沿两侧接缝、耳廓、发丝、手指、文字及反射检查。原区零差仍需排除扩区重复轮廓。任何残影、重影、漂移都要返工。
5. 检查透视和接缝后，最终合成图只跑一次 frame，配方和黑边按 SKILL.md。

## 四、扩图量决策

- 上下扩图按新增高度与原高的比例同样分级。先排除不可扩侧，双侧不可扩时锁住边缘主体，用小步、分区补背景，保持目标画幅。需扩宽度 ≤ 原图宽的60%：先查两侧是否适合延展。
- 60%–120%：优先延续天空、海、山、路、草地，复杂背景分段补齐；扩后重点查接缝与透视。
- >120%（常见于竖图扩2.66:1）：保全高，保持最终比例，自动分步扩（先扩到中间比例、检查、再扩到目标），每步都保原图区不动。 可先用 univisium 画布，再对合成图用 xpan。若最终目标就是 2:1，优先另制中间宽度的蒙版。
- 扩图区含人脸/手/文字/复杂建筑：先扩另一侧，必要时沿背景分小区块补景，原片整区锁定。

## 五、自动分流

触发 `pending_generation=1` 时直接使用已生成的四件套进入补景，不要求用户另选比例。过宽的横图若需手动分段向上下扩，可用 `--target-height` 指定本轮高度，上限为 round(W/R)。扩图只延续现有背景。处理完成后按本轮 meta 在合成图内部复查原片四角。
