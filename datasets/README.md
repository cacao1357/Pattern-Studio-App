# 离线数据集

项目中的离线样本统一放在 `datasets/<用途>/<批次>/`。仓库在这里仅跟踪本说明。克隆后没有样本也能启动工作台、导入图片并使用本地功能。

## 线稿评测包

已有 2026-11-13 交付包的工作区使用以下目录。迁移时从仓库根目录整体移动 `model-package-2026-11-13/`，保留包内名称和相对路径。如果目标已经存在，先核对两份清单，不要直接覆盖。

```text
datasets/lineart/model-package-2026-11-13/
├── README.md
├── samples-manifest.json
├── inputs/
│   ├── INDEX.md
│   ├── manifest.json
│   ├── complex/
│   ├── composite/
│   ├── electronic/
│   ├── pattern1600/
│   └── relic/
├── images/
└── weights/
```

- 从 `inputs/INDEX.md` 和 `inputs/manifest.json` 查找原图与标注配对。人工标注和伪标注应分别记录。裁片、参考图、标注文件都可能对应同一原图，文件数不能直接当作样本数。
- `images/` 保留交付时的对照图。`weights/` 属于该次交付，工作台运行时使用仓库根目录 `model/` 下的 [v0.2.1 权重](../docs/releases/v0.2.1.md)。
- [SVG 编辑浏览器验证](../scripts/validation/validate_system_editing.mjs)通过[后端夹具](../backend/tests/browser_fixture_system.py)读取 `inputs/electronic/` 中的三张标注图。缺少私有样本时可运行普通模块测试，不能将其结果记作该项验证通过。

## 新增与使用

1. 新批次按用途和版本建目录。保留原始交付结构与许可文件，在批次内记录来源、采集日期、允许用途以及输入与标注的对应关系。
2. 开发样例和[固定验收集](../docs/collaboration/collaboration-action-plan.md#8-验收与测试)分开维护。按实验保存到 `storage/validation/<实验名>/` 的对照图、报告和中间结果应与对应实验一起保留。
3. 工作台只统计主动导入的图片。通过「纹样库 → 下载数据清单」导出 [CSV](../docs/guides/p1-lineart-dataset.md)，或查看[数据审计](http://127.0.0.1:8765/api/v1/datasets/audit)。CSV 的 `split` 按内容标识计算，无需移动文件来创建训练、验证和测试目录。
4. `datasets/` 需单独备份。导入后，已登记的原图与派生版本会随素材库快照保存。不要手工改名、移动或按内容去重 `storage/api/assets/` 中的文件。
