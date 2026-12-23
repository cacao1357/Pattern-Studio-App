# 项目文档

安装、启动与日常操作见[项目 README](../README.md)。离线评测包与原图归档见[数据集目录](../datasets/README.md)，脚本分类和本机迁移见[工作区整理记录](collaboration/maintenance-2026-12-23.md)。

接口契约描述当前请求与数据格式。带日期的协作和验证记录保留当时的行为，模型版本与实测范围以对应发布记录为准。

## 使用与验证

- [前端接入](guides/frontend-integration.md)说明正式界面、旧版入口、会话和接口映射。
- [本地处理上限](guides/local-processing-limits.md)记录各工序的像素边界、测量条件与结果。
- [线稿、轮廓与数据集](guides/p1-lineart-dataset.md)说明算法入口、数据集审计与清单下载。
- [v0.2.1 线稿模型与发布记录](releases/v0.2.1.md)记录模型来源、推理参数和验收范围。
- [配色决定记录](guides/palette-review.md)保存当前正式界面的视觉决策与验证依据。

## 接口契约

- [公共设置与工作流](contracts/a-interface-contract.md)
- [批量工作台与纹样库](contracts/batch-workbench-contract.md)
- [数据体检、来源与清单](contracts/data-contract-p0.md)
- [SVG 编辑与结果核验](contracts/svg-editing-contract.md)

## 协作与交接

- [三人协作行动方案](collaboration/collaboration-action-plan.md)
- [A 实施与交接记录](collaboration/a-implementation-status.md)
- [C 矢量化实施与交接记录](collaboration/c-implementation-status.md)
- [2026-12-23 工作区与数据集整理记录](collaboration/maintenance-2026-12-23.md)
- [2026-11-22 项目整理记录](collaboration/maintenance-2026-11-22.md)

正式前端的结构和页面路由见[新版前端 README](../frontend/next-v2/README.md)，设计交接材料见[设计目录](../design/README.md)。个人报告可放入本机的 `docs/local/`。
