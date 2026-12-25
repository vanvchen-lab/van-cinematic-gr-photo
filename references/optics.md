# 有前后景的虚化

默认保持现场景深。只有需要浅景深才使用下面的参数。精确原色与主体保色单独出图，不能同时使用光学蒙版。自动选配时，明确使用景深会关闭自动主体保色。

1. --focus-mask person.png 单独使用时保留原有平面背景虚化。校正后全图等大的 8 位灰度 PNG，白锁住主体，黑为背景。
2. --depth-map depth.png 单独使用时采用人工深度。相同规格，0 最远，128 焦平面，255 最近。按距离分前后两侧，每侧四档圆形光圈，按近似线性光能混合。焦平面前后 3.5% 为清晰区。先缩放、再虚化、最后加颗粒。
3. 用 ./setup.sh --depth 安装可选模型。结合 --depth-map auto --focus-mask person.png 时，使用本地 MiDaS v2.1 Small 估计相对远近，以白区深度中位数定位焦点。白区强制回到焦平面。预览与正片必须同裁框、同宽、同蒙版。先检查头发、耳环、眼镜、透明杯、同行人和地面。深度不可靠时改用人工图或保持原景深。

```bash
"$PY" scripts/cinematic_frame.py source.png --smart-crop --recipe canon_portrait --finish --depth-map auto --focus-mask person.png -o portrait.png
```

扩图后将人物锁定图按 paste_x、paste_y 贴入全黑画布，再对合并照片估深。人工深度图的扩展区域应按实际透视延续深度。检查近物遮挡、发梢、桌沿、反光和同一平面的纹理连续性。相对深度无法确定真实焦距或物距，散景仅为模拟。亮点形态受输出分辨率与 64 像素半径上限影响。

[MiDaS 上游](https://github.com/isl-org/MiDaS)与[ONNX 预处理参考](https://github.com/isl-org/MiDaS/blob/master/tf/run_onnx.py)使用 256 方形输入。模型按需下载并核对 SHA-256，不打包权重。

`--depth-compose` 在智能裁切的可行范围内用 MiDaS 相对深度辅助保留前、中、远景。它本身不添加虚化。深度推理等比缩放并去掉填充。手动焦点蒙版也参与裁框保护。

恢复人工深度任务时，给 scripts/resume_grade.py 同时传原始 `--depth-map` 和最终合成图等大的单帧灰度 PNG `--extended-depth`。核对每轮偏移、桌沿及栏杆跨缝透视后传 `--confirm-depth`。程序逐像素核对原区，没有延伸图时暂停。自动估深仍传原焦点蒙版。
