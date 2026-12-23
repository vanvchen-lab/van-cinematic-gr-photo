# 实拍复核和恢复

## 选色与预览

普通与 rich 模式共同使用 `scripts/colour_response.py` 和 `scripts/colour_balance.py`。Standard 仍是中性参照，原色域与历史兼容模式不套用新增印相曲线。黑白只改变亮度。主体保色用空间蒙版，不放进静态 LUT。

| 画面 | 优先比较 | 复查部位 |
| --- | --- | --- |
| 街头、建筑 | positive、gr_snap、fuji_chrome | 红车、绿色招牌、玻璃的蓝色倒影和深色门洞 |
| 室内暖灯 | negative、canon_portrait、fuji_reala | 白衣、肤色、木材和暖光之间的区别 |
| 山野、海面 | fuji_velvia、canon_land、sony_fl | 草地黄绿、远山和高亮蓝天 |
| 霓虹、低照 | gr_night、sony_vv2、neon | 发丝、黑衣纹理、彩灯边缘和深蓝暗部 |
| 强光黑白 | hardmono、hicontrast、mono | 暗部层次和云的纹理 |

人像与风景同框，先比眼周、唇、脸颊与手，再看天空、植被和衣物。自动模式按画面试色，可能给远景人物选风光风格。查看 `trials` 确认实际试过的配方。若天空灰白或隔窗拍摄，看远山和草地的色调过渡。夜景检查灯色与人物轮廓。明暗有变化但蓝天发紫、植被成了同一种亮绿，或肤色出现明显色块时，保留裁框、换用候选或从原图降低强度。不要把旧成片再次套入配方。核对日志中的 `top3`、`strength`、`grain` 以及 `face_count`。独立 LUT 没有空间保护，复现人像效果须使用脚本。

较长边超过 640 像素时，前三款额外比较最多七块原尺寸区域。优先取不同人脸，再检查纹理、高光、阴影和高饱和区域。相邻区域去重。局部试片检查虚化前的颜色，完整画面试调包含景深。指定宽度时按输出内容的分辨率执行。留意 `result_json` 的 review 和接缝等级。出现 `accessory_review` 时核对镜片、帽檐、背包及其缝隙。坐标来自分割缩略图，不能直接作为原图修正点。

## 本地偏好与独立评测

只有用户明确选择或拒绝某款后才记录。给单张预览命令加 `--choice-log` 并把标准错误保存到新的日志。日志包含原图 SHA-256，用于防止串图。以下示例中的配方须换成用户实际选择，未明确拒绝时省略 reject。

```bash
python scripts/cinematic_frame.py source.jpg --mode preview --choice-log -o preview.png 2>choice.log
python scripts/record_choice.py source.jpg choice.log --confirmed positive --reject negative -o preferences.json
python scripts/cinematic_frame.py another.jpg --preferences preferences.json -o another.png
```

按照片哈希去重，同场景偏好加减分限制在 5 分以内，每隔 80 条记录权重减半。自动推荐不回写偏好。类别不合适或分割不可靠时，不能用偏好强行启用主体保色。

独立评测先取得盲选标签，单独保存为 labels.json。每个样本另用同一张图的日志执行 `python scripts/record_choice.py source.jpg choice.log --prediction -o predictions.json`。最后执行 `python scripts/evaluate_choices.py labels.json predictions.json --preferences preferences.json`。没有训练记录时省略 preferences。不得把预测当标签或把评测照片用于偏好学习。

## 分块扩图

常规扩图流程见[扩图与验收](repair-checks.md)。当补景服务限制单张尺寸时，可将当前轮的原始画布拆成边缘分块。只把白色区域交给补景服务，黑色上下文保持原位。使用同一光线、透视、提示词和邻块参考。每轮用独立目录。

```bash
python scripts/expansion_tiles.py split canvas.png --meta canvas_meta.json --folder tiles --size 1536 --overlap 96
python scripts/expansion_tiles.py join canvas.png --meta canvas_meta.json --folder tiles -o generated.png
python scripts/cinematic_frame.py source.png --mode merge --generated generated.png --meta canvas_meta.json -o merged.png
```

split 生成编号图和同名 _mask.png。逐张生成同尺寸、不旋转的 sRGB RGB PNG，命名如 L0000_generated.png。join 只取外扩区域，按重叠区平滑融合，校验中央原图哈希并检查接缝。差异过大须重做相邻块。join 的结果仍须按原流程 merge 和复验。手动分轮时遵守原图尺寸与每轮元数据约束。分块限制单次生成范围，合并仍需整张画布，沿用 5000 万像素、单边 32768 和内存预检。单侧宽度加上下文超过分块上限时应增大分块或缩短该轮扩图距离。

## 检查安装与历史 LUT

执行 `python setup_env.py --inspect --venv ~/.venvs/van-cinematic-gr-photo --matting --depth` 检查目标依赖、模型哈希与实际推理。安装路径按机器调整。仅基础安装使用 --core。

`python scripts/lut_history.py` 核对标准快照并列出与活动版的差异。增强版加 --rich。要取回旧版，在命令后加 `--generation .generation-实际编号 --export 外部新目录`。会校验导出文件，保留来源清单。不会覆盖当前配方，也不会删除其他快照。

## 复核与异常输入

- 原尺寸长边超过 640 像素时，进入全局配方前三名的替补也要完成原尺寸局部检查。小脸框向外取整。人物保色继续走单独的蒙版检查。
- 人物、三值、焦点蒙版和深度图须为单帧、无透明色、方向已校正的灰度 PNG。先把旋转实际应用到像素，再导出与校正后原片对齐的控制图。手动构图也检查 result_json 中的 review。
- 分块补景使用单帧 RGB PNG。带 ICC 的生成块先转换为 sRGB，再检查重叠区和拼接。无 ICC 时按 sRGB 解释。损坏的配置要从生成端重新导出。
- 使用 --choice-log 和 --preferences 做盲测时，历史中每张图都应带原图 SHA-256。重复原图或无法识别来源的历史仍可用于日常推荐，但 record_choice.py --prediction 会拒绝该次记录。旧日志仍须用 evaluate_choices.py --preferences 独立排查训练集重合。
- release 将实拍组保存为 brands-real、composition-real 等独立记录。恢复时用相同环境、同一输入和 --resume，不能复用旧版结果。

## 构图与配方的审美复核

- 先保证保护框完整、视线留白、前中后景和安全切边。无保护框和人脸时，再用成对亮度区域识别对称结构，只有一个明显分界时比较三分位置。无明确视线的宽幅人脸区域按左右空间平衡。手动焦点不叠加这些偏好。
- composition 日志里 symmetry 是当前裁框的镜像相似程度，未参与计算时记 0。aesthetic_shift 是相对基础评分所选裁框沿可移动轴的偏移像素。它们只在有裁切的情况下出现。分界可能来自墙面、天空或其他区域，复核时须结合原图判断。
- trials 日志中 harmony 检查原有暖色和冷色区域的分离，modelling 检查人脸框明暗起伏，separation 检查中间调亮暗层次。数值越高表示偏离越大。配方和强度都比较这些代价。中性黑白跳过冷暖项。人物保色单独检查蒙版、灰度背景及色差。
- 对比接近的配方时，看脸颊侧光、暗衣纹理和天空到地面的过渡。原图有意雾化或剪影时保留气氛。先看同一构图、同一尺寸的实际出图，再按用户选择定稿。

## 比选、恢复与回归

- 同一张预览联系表中，金色 TOP 1 为首选，浅蓝色 TOP 2 和 TOP 3 为备选。保留原有配方排列。明确传入人物蒙版时只标记保色项。decision_json 的 score_gap 是前两名分差，只有一项时为空。分差不代表用户喜欢某配方的概率。
- 自动扩图会继承 --choice-log 设置。通过 resume_grade.py 恢复后，记录对应的是最后的无损合成底图。用该底图核对记录，不能拿扩图前的原片替代。必须先完成所有扩图步骤，恢复时沿用原任务的自动蒙版设置。
- 运行四画幅回归时可用 `python scripts/accept_formats.py 原图目录 --checkpoint ../format-checkpoints > ../results.csv`。中断后重新运行同一命令，每次输出完整 CSV，不追加旧行。相同输入只复用校验通过的记录，仍重新核对标签。release 模式自动在证据目录下保存逐图逐画幅记录，按原参数加 --resume 恢复。更换输入、运行环境或活动 LUT 后使用新证据目录。

## 跨照片审美与回归

本地原片用于诊断与检验，既有成片用于追查成因。不得将样本路径、文件名、分辨率组合、哈希或某张照片的检测结果写成生产配方或裁框特例。只在用户明确记录偏好时使用其本地选择。参考图、连拍、同一张图的去水印版和缩放版应归入同一组，不能分开充当独立盲测样本。

先看完整画面的视觉重心，再判断主体大小、视线留白和分界位置。近景人脸占比升高时减小侧向偏移，眼线适当下移。优先保留保护框和原有边缘。低饱和场景要检查彩色小主体，轻微偏色的近灰原片要核对灰阶。试调日志的 cast 项衡量中亮度近中性区域新增的色偏。彩色灯光、晚霞与原本有色的衣料不按白色处理。

验证时区分三种证据。历史标签检查兼容性，变换测试检查镜像、压缩与缩放的一致性，独立来源与用户盲选才用于判断泛化和个人喜好。测试通过不保证每张图的审美。标有 review、pending_generation 或无法可靠检测主体的图须按原规则复核。

### 暖光、低照度与取景

有明暗层次、上中下都偏暖、缺少冷天且暖带相对前景不突出时，降低把整片暖光当作晚霞的风险。普通场景沿用 street 等现有类别，不能据此断言实拍地点。暗场自动比较时按左右光量统一分析方向，焦点与深度跟随，自动蒙版回到原方向。手工主体蒙版沿用原方向。对比镜像时必须使用相同取景区域。
无共同视线时按人脸群跨度渐进调整左右留白，先满足主体安全、边缘和层次约束。选色时额外检查高彩区域新出现的通道剪切，避免一小块花朵或灯牌被全图均值忽略。
