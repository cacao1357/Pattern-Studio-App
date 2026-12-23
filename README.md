# Pattern Studio · 纹样工作台

在本机把平面纹样照片处理成透明线稿 PNG 和可编辑 SVG。可以从整张图开始，裁取局部、修正蒙版、移动或删除 SVG 色块，最后平铺检查接缝，按原图分组导出。原图、已保存版本和任务历史保存在自己的电脑上。

[Windows 便携包](https://github.com/cacao1357/Pattern-Studio-App/releases/tag/v0.2.1) · [源码运行](#从源码运行) · [数据集目录](datasets/README.md) · [文档与接口](docs/README.md) · [v0.2.1 实测记录](docs/releases/v0.2.1.md)

便携包用户可在 [GitHub 项目主页](https://github.com/cacao1357/Pattern-Studio-App) 查看下文引用的源码目录和完整文档。

## Windows 快速开始

1. 在 [v0.2.1 下载页](https://github.com/cacao1357/Pattern-Studio-App/releases/tag/v0.2.1) 的 **Assets** 中选择 **Pattern-Studio-0.2.1-windows-x64.zip**。这是完整的 Windows 64 位便携包，内置 Python 3.11、CPU 推理环境、TGS-Net v3 与 C2F 精修权重和 LeftRefill 微调提示向量。GitHub 的 **Source code** 是供开发用的源码快照。
2. 将 ZIP **完整解压**到路径较短、当前用户可写的目录，例如 `D:\Apps`。进入 `Pattern-Studio`，双击 **Start.cmd** 并保持终端打开。
3. 用浏览器打开 [本地工作台](http://127.0.0.1:8765/)。点「添加纹样」或上传自己的 PNG/JPEG。第一次可用一张背景干净的小图，在「提取」选「本地模型」，生成线稿后进入「矢量」，保存并导出 SVG。

便携包的本地流程可离线使用，无需另装 Python、Node.js、Git LFS 或配置 API Key。关闭服务时在启动终端按 Ctrl+C。默认端口被其他程序占用时，在解压目录打开 PowerShell，执行 `.\Start.cmd --port 8876`，再打开 [备用端口地址](http://127.0.0.1:8876/)。服务仅监听本机。

## 工作台操作

| 目标 | 操作 |
| --- | --- |
| 提取纹样 | 在「来源」导入原图，可先裁切。直接进入「提取」可选本地模型、OpenCV 或颜色提取。模型输出保持输入尺寸的透明底黑线 PNG。 |
| 修复破损 | 在「修复」选择路线。本地 LeftRefill 使用 512×512 裁切、缺损框和已保存的参考图，安装见下节。检查候选后点接受，局部结果回填原画布。 |
| 修改线稿与 SVG | 在「蒙版」修正透明 PNG，再到「矢量」生成 SVG。按填色连通区域选择、移动或删除，保存产生新版本。滑动对照和透明叠加用于核对原图。 |
| 检查并导出 | 在「平铺」做 2×2 或 3×3 接缝预览。批量导出可选原图、PNG、SVG，ZIP 按原图分组并保留来源和已登记的许可。 |
| 继续或批量处理 | 首页可恢复上次工作，也可开始新的选入列表。纹样库保存各图与版本。批次在需裁切、修复或人工确认处暂停，进度可在任务中心查阅。 |

批量导出每次最多 500 个版本、合计 128 MiB。不同工序有独立像素和时间限制，大图可先显式创建工作副本。处理质量请结合原图检查，尤其是实物照片中的细线、孔洞和低对比区域。各环节的限制见[本地处理上限](https://github.com/cacao1357/Pattern-Studio-App/blob/v0.2.1/docs/guides/local-processing-limits.md)。密集线条即使在像素上限内也可能触发内存保护。可保留已生成的 PNG，缩小工作副本或改用轮廓模式，随后复核细线和孔洞。

## 本地线稿模型

工作台的「本地模型」使用训练项目推荐的 TGS-Net v3 平衡档。`model/model.pt` 和 `model/inference.json` 来自训练运行 `v3_warm_prod-seed42`，`model/refiner.pt` 来自与之配对的 `c2f-refiner-v3prod12k`。平衡档的阈值为 0.5，纹理抑制和纹样保护增益均为 1.0。

输入长边 ≤ 1024 像素时，系统以 512×512 窗口、256 像素步长在原始像素坐标上推理。长边 > 1024 像素时，系统使用全图 512×512 先验和步长 384 的 C2F 瓦片精修。两种路线均输出与输入同尺寸的透明底黑线 PNG。直接矢量化上限为 100 万像素，超过上限时先显式创建工作副本。便携包默认使用 CPU，支持通过下述方式启用 NVIDIA GPU 加速。

### GPU 加速与 LeftRefill 局部修复

使用兼容 CUDA 12.8 的 NVIDIA 驱动，在便携包根目录打开 PowerShell。以下命令用内置 Python 创建独立的 GPU 环境，首次安装需要联网和数 GB 可用磁盘空间。

```powershell
.\python\python.exe -m venv .venv-gpu
.\.venv-gpu\Scripts\python.exe -m pip install torch==2.9.1 torchvision==0.24.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-gpu\Scripts\python.exe -m pip install ".[leftrefill]" segmentation-models-pytorch==0.5.0 timm==1.0.31
.\.venv-gpu\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

结果显示 `True` 后即可用该环境加速线稿。要启用 **LeftRefill**，从[完整基础权重发布页](https://github.com/cacao1357/Pattern-Studio-App/releases/tag/leftrefill-textile-step1108) 下载 **leftrefill-sd2-unet.zip** 和 **leftrefill-sd2-components.zip**，按该页的 SHA256SUMS 核对。将两个 ZIP 解压到同一父目录，会得到 `leftrefill-sd2`。其中应同时有 `scheduler`、`text_encoder`、`unet`、`vae` 四个目录以及许可和转换说明。两个包合计约 2.4 GiB，微调提示向量已随主包提供。

停止 CPU 服务后，用同一 PowerShell 指向解压目录并启动 GPU 服务。下次新开终端需重新设置该变量，也可将上述四个子目录和许可文件直接放在 `model/leftrefill/base/`。

```powershell
$env:PATTERN_STUDIO_LEFTREFILL_BASE_MODEL = 'D:\Models\leftrefill-sd2'
.\.venv-gpu\Scripts\python.exe -B scripts/serve_api.py
```

LeftRefill 使用 CUDA FP16，显存不足会报告错误。SD2 基础权重适用随权重分发的 CreativeML Open RAIL++-M 许可。模型输入、微调和评估说明见 [LeftRefill 文档](model/leftrefill/README.md)。

## 数据集与素材库

| 需要做什么 | 在哪里操作 |
| --- | --- |
| 整理离线样本、标注与许可 | 按[数据集说明](datasets/README.md)放入 `datasets/`。仓库只跟踪该目录的说明，运行工作台无需评测包。 |
| 管理工作中的图片 | 在工作台导入，在「纹样库」编辑来源和评级。服务管理 `storage/api/` 中的数据库和素材文件，请保留完整目录。 |
| 查看数据统计 | 在「纹样库」点「下载数据清单」。CSV 按登记的原图列出来源、许可、评级和划分。离线文件需要先导入才会出现在清单中。 |
| 导出作品 | 选择需要的版本并打包。ZIP 的 `manifest.json` 记录选中版本及来源，未登记的许可显示为“未确认”。对外分发前请核实使用许可。 |

正式入口和[旧版页面](http://127.0.0.1:8765/legacy/)都能写入同一素材库、任务记录和设置。清空工作台选入列表会保留纹样库中的图片，删除原图组则会影响已保存的数据。

## 备份、升级与云端设置

- **工作数据**位于解压目录下的 `storage/api/`。升级时先完成或取消活动批次，再停止旧服务。将新版本解压到独立目录，复制旧版完整的 `storage/api/` 到新目录的同一位置后启动。先保留旧目录，核对纹样库、历史和导出结果。停服后可用 `scripts/backup_restore.py` 创建、校验和恢复离线快照。快照含已登记素材，需要妥善保管。离线样本、个人设置和模型权重需另行保留。
- **个人设置**位于 `storage/settings.json`。Windows 下保存的密钥由当前用户的 DPAPI 保护。换机或换账户后，在「设置」重新配置自己的密钥。空白便携包首次启动使用新素材库。
- **云端功能**可用于线稿、候选分层和局部修复。在「设置」填写自己的火山方舟模型 ID 与 API Key，并在需要时开启「允许云端计费调用」。提交会上传所选素材并可能产生费用。遇到结果未知的任务，请先在任务中心和服务商账单核对。
- **排查启动问题**时先看启动终端，再打开 [默认端口健康检查](http://127.0.0.1:8765/api/v1/health)。它报告数据库、写入、worker 和模型前置条件；一次实际提取可检验推理是否成功。

## 从源码运行

以下命令面向 Windows x64、Python 3.11 和 Git LFS，在克隆后的仓库根目录执行。示例使用 CPU 版 PyTorch。前端由 FastAPI 直接提供，无需 Node.js 构建。没有 `py` 启动器时，可用现有 Python 3.11 解释器的路径代替 `py -3.11`。

```powershell
git lfs pull --include="model/model.pt,model/refiner.pt" --exclude=""
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install torch==2.9.1 torchvision==0.24.1 --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install . segmentation-models-pytorch==0.5.0 timm==1.0.31
.\.venv\Scripts\python.exe -B scripts/serve_api.py
```

启动后打开 [本地工作台](http://127.0.0.1:8765/)。开发环境安装 `.[dev]` 后可运行以下检查。前端测试需要 Node.js 22+。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q
node --test frontend/tests/*.test.mjs
```

## 仓库目录

| 路径 | 内容 |
| --- | --- |
| `backend/app/` | FastAPI 接口、任务、模型推理、图像处理与存储 |
| [frontend/next-v2/](frontend/next-v2/README.md) | 正式工作台。旧版入口保留在 `frontend/index.html` |
| [design/](design/README.md) | 设计原型、交互模板与交接材料 |
| [datasets/](datasets/README.md) · `model/` | 离线数据集归档约定与运行时模型。两者分开维护 |
| `tests/` · `backend/tests/` · `frontend/tests/` | 数据与算法、后端业务及浏览器夹具、前端模块测试 |
| `scripts/` · `scripts/validation/` | 启动、备份、数据维护和打包入口。专项检查集中在 [validation](scripts/validation/) |
| [docs/](docs/README.md) | 使用指南、接口契约、协作记录与版本实测 |
| `storage/` · `build/` · `dist/` | 本机工作数据与验证产物、构建中间文件、按版本保存的便携包，均由 Git 忽略 |

专项验证的依赖与输入见[整理记录](docs/collaboration/maintenance-2026-12-23.md)。真实云端脚本可能上传图片并计费，请先确认样本、次数与费用上限。

## 构建 Windows 便携包

发布包使用 [python-build-standalone 20261110](https://github.com/astral-sh/python-build-standalone/releases/tag/20261110) 的 CPython 3.11.18 Windows x64 运行时及项目依赖的二进制发行包。Python 和依赖的许可文件随运行时保留。维护者在 Windows 上备好 Git LFS 权重与 uv 后，可用 `python scripts/package_windows.py <运行时.tar.gz>` 从工作区构建便携包，产物位于 `dist/v<版本号>/`。构建时需联网获取依赖，同名 ZIP 已存在时脚本会停止。
