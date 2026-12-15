# BandBuddy Stage

这是独立的 Windows x64 桌面渲染器。打开 [使用说明](使用说明.txt) 查看编辑器操作。程序用 Qt Widgets 和 WGL 离屏帧缓冲生成画面，预览与导出共享 3D 模型、分镜和谱面时钟。无需启动官网、浏览器、Electron、Blender 或 Unreal。

## 数据流

* `import.mjs` 在本地 Node 子进程中调用网站的 `score.js` 和 `music.js`。保留不同音轨共用的速度表、重复段、滑音和推弦，并预先固定快速滚奏的左右鼓棒分配。
* `concert.py` 按播放顺序索引小节和演奏事件。自动选轨权衡起音、近期出镜时长和推弦。手动镜头从指定小节持续到下一手动切点或区间末尾。工程引用原始 GP 谱，移动文件时请保持相对目录关系。
* `instruments.py` 和 `instrument_surface.py` 读取仓库内六个 GLB 模型。着色器绘制乐器、阴影、鼓毯和落点。动态琴弦与鼓件在模型坐标系中运动。
* `camera.py` 预先计算弦上运动范围，按当前镜头的击打选择鼓件特写。自动分镜按入场、停奏、延音和过门调整切点，手动分镜保持优先。`stage.py` 绘制光束、舞台、烟雾和反射。`optics.py` 从多重采样缓冲和深度重建景深，加辉光、暗角和可选的同步谱面。`drum_staff.py` 使用鼓谱原始声部、时值和休止符绘制五线谱。
* `fingering.py` 以当前轨的本小节为主、前后各一小节为辅，估算调性并选定一个四品范围的指型。每根弦最多两个参考音，最多四根相邻弦。`scale_overlay.py` 将这些音与实际演奏位置投影到画面上，换把时只淡入淡出变化的位置。
* `soundtrack.py` 用 48 kHz 采样和分块混音器渲染 WAV。`encoder.py` 按帧序号推进谱秒，将 RGBA 交给本地 FFmpeg，成功后才替换目标文件。画面向上取整至整帧，声轨保留原片段时长，差异小于一帧。
* `studio.py` 和 `widgets.py` 提供时间线、预览和导出任务。编辑器支持中文路径和拖放。

## 自动导出

`gpu_frames.py` 在显卡上合成电影模式的两次曝光。`nvenc_bridge.py` 将合成帧转换为 BT.709 限幅 NV12。`stage_nvenc.cpp` 在当前 WGL 设备上注册纹理，通过 CUDA 在显存内复制到 NVENC 注册的带行距缓冲，仅将压缩后的 H.264 交给 FFmpeg 封装。使用四个缓冲、固定帧率和无重排的 I/P 帧，保留全部原始输出帧。参考 [NVIDIA 编码接口](https://docs.nvidia.com/video-technologies/video-codec-sdk/13.0/nvenc-video-encoder-api-prog-guide/index.html)。

运行时按设备和目标尺寸实际创建会话。无法直连时使用异步 PBO 读回，按显卡类型优先试编码 NVENC、Quick Sync 或 AMF，最后使用 libx264。额外帧缓冲分配失败可用原来的同步路径。重试从片头重新生成同一临时输出，取消不会触发重试。成片保留 H.264 以便兼容现有剪辑流程。

## 漆面参考

配色来自 [Gibson Les Paul Standard](https://www.gibson.com/en-gb/products/gibson-les-paul-standard-50s-figured-top-heritage-cherry-sunburst)、[Fender 色卡](https://support.fender.com/hc/en-us/articles/42507330670363-Instrument-Finish-Color-Chart)、[PRS Custom 24](https://prsguitars.com/electrics/model/custom_24_2024)、[Ibanez JEM777 周年款报道](https://www.guitarworld.com/gear/namm-2017-ibanez-celebrates-jem-30th-anniversary-model) 和 [TAMA Starclassic](https://www.tama.com/usa/products/drum_kits/starclassic_performer_wb_drumkit.html)。不同系列的配色仅作视觉参考，几何、护板、硬件和原有磨损沿用现有模型。工程中 `finishes` 按轨道保存型号到漆面 ID 的映射，未指定时用 `original`。

## 开发环境

建议 Python 3.12 64 位、Node 24、支持 OpenGL 3.3 的厂商显卡驱动。FFmpeg 需包含 libx264、AAC 和 setts。下面的 PowerShell 示例在本目录执行。

```powershell
python -m venv .\dist\venv
$python = '.\dist\venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
& $python prepare_bank.py .\dist\archives .\dist\bank --download
$env:BB_STAGE_BANK = (Resolve-Path .\dist\bank).Path
$env:BB_STAGE_FFMPEG = (Get-Command ffmpeg.exe).Source
& $python main.py
& $python -m unittest discover
& $python sound_test.py $env:BB_STAGE_BANK
```

开发时要验证显存直连，可运行 `& $python build_nvenc.py .\dist\bridge`，再设置 `$env:BB_STAGE_TEST_GL='1'` 后运行测试。未编译 DLL 的源码开发环境仍可通过 FFmpeg 导出。

已有便携版时也可以直接将 `BB_STAGE_BANK` 指向 `_internal\bank`，将 `BB_STAGE_FFMPEG`、`BB_STAGE_NODE` 指向 `_internal\bin` 中对应的 EXE。构建采样库才需要 scipy。下载受限时，把采样档放在 archives 目录下的 gtr.zip、bass.zip、drums.zip，再省略 `--download`。原始地址见 `prepare_bank.py`。这些文件不会随 Git 提交。

## 命令行

```powershell
& $python main.py 'song.gp3' --render 'intro.mp4' --first 1 --last 16 --period 2 --style amber
& $python main.py 'song.gp3' --render 'solo.mp4' --shape tall --track 1 --view follow --mix solo --markers scale --tab --quality max
& $python main.py 'cut.bbstage' --render 'frame.png' --height 2160
```

省略输入参数时使用内置四轨示例。轨道序号以编辑器为准，从 1 开始，0 为自动选轨。可选 `--view auto|hero|follow|neck|body|macro|fixed`、`--style amber|blue|rose`、`--mix band|solo|mute`、`--shape wide|tall`、`--period 1|2|4|8`、`--height 720|1080|2160`、`--fps 24|25|30|50|60`、`--quality high|max`、`--[no-]tab`、`--markers glow|off|scale`。PNG 导出区间起始画面。工程内的手动镜头优先于全局机位设置。

播放中可直接切换视觉设置。发光提示会在同弦连拨时回弹，音阶显示只标临近把位，实际发声音单独高亮。旧工程的开关会映射为发光提示或不显示。同步谱面独立控制吉他和贝斯的品位谱、鼓组的五线谱。

便携版接受相同参数。由于它是无控制台的 GUI 程序，自动化任务可使用 `Start-Process -WindowStyle Hidden -Wait -PassThru` 获取退出码，同时传入 `--report status.json` 跟踪进度或错误。

## 生成本地便携版

把匹配版本的 Node LICENSE、GPLv3、LGPLv3 文本分别命名为 node-LICENSE.txt、GPL-3.0.txt、LGPL-3.0.txt，存入 dist\licenses。使用已验证的本地安装包构建，或复用已有版本的 Licenses 目录。

构建原生桥需要 MSVC x64、Windows SDK 和 CUDA Toolkit（本地验证版本 12.4）。`build_nvenc.py` 从 nv-codec-headers n12.1.14.0 取得单个头文件并核对 SHA-256。可提前把该头文件放入构建目录，或给 `build.py` 传入 `--bridge .\dist\bridge` 复用已有 DLL 和许可证。便携版运行时只依赖本机驱动。

```powershell
& $python build.py --out .\dist\portable --bank $env:BB_STAGE_BANK --licenses .\dist\licenses --ffmpeg $env:BB_STAGE_FFMPEG
```

输出为 `dist\portable\BandBuddyStage`，其中包含可替换的动态库、工具、模型和采样库。使用专用输出目录，构建会重建其中的同名程序目录。构建结果未签名。依赖与素材来源见 [第三方组件说明](NOTICE.txt)。
