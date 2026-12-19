# BandBuddy Stage

[下载 Windows x64 便携版](https://github.com/dourgey/bandbuddy-stage/releases/latest) · [使用说明](native/score-film/使用说明.txt) · [开发与构建](native/score-film/README.md) · [English](#english)

把 Guitar Pro 乐谱变成一段乐队演奏视频。将谱子拖入窗口，选择要拍的乐器或交给自动分镜，预览后导出 MP4。编辑、音频合成与视频渲染在本机完成。

![BandBuddy Stage 使用内置练习曲 Midnight Drive 预览琴身漆面](docs/stage.png)

## 快速开始

1. 在 [Releases](https://github.com/dourgey/bandbuddy-stage/releases/latest) 下载文件名以 `-win64.zip` 结尾的压缩包，完整解压，保留 `_internal` 目录，双击 `BandBuddyStage.exe`。
2. 按空格试听内置的四轨练习曲 *Midnight Drive*，或拖入自己的 GTP、GP3、GP4、GP5、GPX、GP 文件。
3. 在「场景设置」选择单镜头、分区合奏或同台全景。打开「同步谱面」查看品位谱或五线鼓谱。在「乐器与声音」按轨选择是否入画、琴型、漆面、失真和混音。
4. 在时间线上选中小节，按 **M** 插入镜头。按 **Ctrl+S** 保存工程，按 **Ctrl+E** 导出视频。工程引用原谱，移动时请保留其相对位置。

便携版适用于 Windows x64，需要支持 OpenGL 3.3 的显卡和驱动。无需另装 Python、Node.js、FFmpeg、CUDA Toolkit 或 Blender。发布包未签名，可根据同一版本的 `SHA256SUMS.txt` 核验下载文件。

## 镜头与演奏

| 吉他和贝斯 | 鼓组 |
| --- | --- |
| ![演奏区跟随、指型音阶和谱面](docs/fretboard.png) | ![鼓手视角与同步五线鼓谱](docs/kit.png) |
| 弦振、推弦、滑音与音符同步。局部音阶按当前及相邻小节估算，支持切换成发光提示或关闭。 | 按实际击打选择鼓件和特写机位。五线谱保留声部、时值和休止。 |

- **6 款模型，44 种漆面。** 包含四种六弦电吉他、一种四弦贝斯和一套鼓。超出模型弦数的指位可能无法完整呈现。
- **按乐句切镜。** 自动分镜会考虑入场、停奏、延音、推弦和鼓过门。手动分镜优先，也可固定机位。
- **乐队同屏。** 分区合奏为每轨安排独立机位，同台全景让所有乐器共用舞台。按 **M** 可安排两种画面在同一视频中按小节切换。镜头焦点、读谱和独听可以各选一轨。勾选「同步谱面」后，在「读谱轨道」选择「多轨浮谱」即可同时查看所有入画轨的透明乐谱。
- **横竖版输出。** 支持 720p、1080p 和 4K，24 至 60 fps。输出 H.264 MP4，可混音、独听、静音或逐轨导出。分区合奏时可在「输出」勾选「同时导出各入画乐器的单独视频」，一次生成合奏片和各轨全画幅视频。程序自动选择显卡编码路径，必要时回退到 CPU 编码。场景渲染始终需要 OpenGL。
- **可复现的素材。** 仓库包含 [Blender 建模脚本](scripts/guitar-models/README.md)、内嵌贴图的模型、乐谱解析代码和 [采样库构建脚本](native/score-film/prepare_bank.py)。音频使用单音采样合成，仅处理吉他、贝斯和鼓组。

## 从源码运行

推荐 Python 3.12 x64 和 Node.js 24。以下命令使用解压后的便携版作为采样库和 FFmpeg 的来源。也可以按 [构建说明](native/score-film/README.md) 从上游获取采样并自行构建。

```powershell
Set-Location native/score-film
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
$runtime = 'C:\Tools\BandBuddyStage\_internal'  # 改成实际解压目录
$env:BB_STAGE_BANK = Join-Path $runtime 'bank'
$env:BB_STAGE_FFMPEG = Join-Path $runtime 'bin\ffmpeg.exe'
$env:BB_STAGE_NVENC = Join-Path $runtime 'bin\stage_nvenc.dll'
& $python -m unittest discover
& $python main.py
```

## English

BandBuddy Stage is an offline Windows x64 editor that renders Guitar Pro scores as animated guitar, bass and drum performances. Download the **win64 ZIP** from [Releases](https://github.com/dourgey/bandbuddy-stage/releases/latest), extract the entire folder and open `BandBuddyStage.exe`. Press Space to play the bundled exercise. Import a score, pick a track or let the camera follow the band, then export a landscape or portrait MP4. The editor UI is in Chinese. An OpenGL 3.3 driver is required.

## 许可与来源

BandBuddy Stage 从 [BandBuddy](https://github.com/dourgey/BandBuddy) 独立整理，项目自有代码和素材沿用 [Apache-2.0](LICENSE)。各第三方组件使用各自许可，详见 [第三方组件说明](native/score-film/NOTICE.txt) 和便携包内的 `Licenses`、`_internal/bank`。品牌名称用于说明造型和配色参考，项目与相关厂商无隶属或代言关系。
