# 2026-12-23 工作区整理记录

整理基于 `main` 的 `c6e4aea`。应用版本仍为 [v0.2.1](../releases/v0.2.1.md)，此次未更换模型、修改数据库结构或重发便携包。

## 文件去向

| 原位置 | 当前位置与用途 |
| --- | --- |
| 根目录的线稿评测包 | `datasets/lineart/model-package-2026-11-13/`。整体移动，保留输入、标注、清单、比较图与当时的权重。其他机器的迁移方法见[数据集说明](../../datasets/README.md)。 |
| `frontend/next/` 和 `frontend/next-v2-backup-20261110/` | 两份早期草稿保留原目录名，移入 `design/local/`。正式版 `frontend/next-v2/` 与旧版 `frontend/index.html` 均保留。 |
| `scripts/` 下的八个专项检查脚本 | 移入 [scripts/validation/](../../scripts/validation/)，同步根目录定位、打包清单与复现命令。启动、备份、回填、服务配置及 Windows 打包脚本保留原入口。 |
| `dist/` 根目录的 v0.2.0 ZIP 和校验清单 | 一起移入 `dist/v0.2.0/`，与 `dist/v0.2.1/` 并列。打包脚本按项目版本创建输出目录，遇到已有同名 ZIP 时停止。 |
| 空的安装与测试临时目录、空日志、v0.2.0 预审 ZIP | 移入本机 `build/retired-20261223/`，保留原相对路径。正式包已覆盖预审包的全部文件名，部分内容不同。此次只归集，未物理删除。 |

评测包和设计草稿由 Git 忽略，并在离线快照清单中列为排除项。测试夹具与本机旧验证脚本已同步输入路径。其他机器更新代码时，Git 不会移动其本机文件。

活动素材库仍在 `storage/api/`，个人设置在 `storage/settings.json`。演示项目放在 `storage/demo/`，实验报告、输入对照图和中间结果按原实验保留在 `storage/validation/`。这些目录各有自己的索引或脚本引用。旧实验结果不计入固定样本验收。

## 专项验证入口

从仓库根目录运行。浏览器检查需要 Node.js、对应的浏览器和装有项目依赖的 Python 3.11。运行前留意同名历史报告，部分脚本会覆盖固定输出目录中的文件。

| 脚本（位于 `scripts/validation/`） | 用途与前提 |
| --- | --- |
| `check_contrast.py` | 读取正式前端颜色令牌，检查对比度 |
| `validate_c_vector.py`、`compare_c_vector.py` | 生成合成矢量样本与独立栅格比较。后者依赖可选的 `resvg-py`，见 [C 交接记录](c-implementation-status.md#复现) |
| `validate_a_browser.mjs`、`validate_v2_integration.mjs` | 旧版与正式版浏览器验证。正式版可用 `--entry-only` 检查工作台恢复，完整流程另需本地模型与 GPU |
| `validate_system_editing.mjs` | SVG 编辑与叠加验证，依赖本机评测包中的三张标注图 |
| `validate_local_repair.py` | LeftRefill 本地验证，需要 CUDA、基础权重和新的输出目录 |
| `validate_cloud_lineart.py` | 真实云端修复与线稿验证，会上传素材并可能计费。调用前须单独确认样本和次数或费用上限 |

## 文档校正与验证

- 两套前端共享可写 API。正式单图流程先提取 PNG，再进行矢量化。旧接口与批次预设的连续处理见[工作流契约](../contracts/a-interface-contract.md#本地一键处理)。
- 仅改文件名不改变内容标识。许可声明与许可核实分开记录，本地导出保留未确认状态。详见[数据契约](../contracts/data-contract-p0.md)与[批量导出](../contracts/batch-workbench-contract.md#批量导出)。
- Python 3.11 下 32 项定向测试通过，覆盖数据集、质量分级、来源、元数据、静态入口、快照排除与恢复、批量导出。扩展了现有备份测试。矢量验证脚本首次运行缺少后端导入路径，修正后在临时目录生成 42 组合成结果，均无处理错误。
- 三个浏览器脚本语法检查、颜色对比度和隔离 Chrome 的 `--entry-only` 检查通过。核对了评测夹具所需的三条文件路径、Git 忽略范围及 Windows 打包文件清单。
- 未运行独立栅格比较、私有样本 SVG 浏览器测试、GPU 推理、付费云端、完整回归或重新打包。固定样本保真度与可编辑性仍按[行动方案](collaboration-action-plan.md#8-验收与测试)另行验收。
