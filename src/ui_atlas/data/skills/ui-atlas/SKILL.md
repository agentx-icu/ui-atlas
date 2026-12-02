---
name: ui-atlas
description: Use when the user asks to generate the latest real screenshot atlas, 生成最新完整实拍图册并进行深入审核, or to review actual Flutter screens and recheck previous findings on phone or desktop.
---

# 实拍图册与深入审核

## 确定范围和运行目录

在应用工作区运行 `ui-atlas doctor` 和 `ui-atlas inventory`，两条命令均传 `--workspace "$workspace" --output "$output"`。使用同一组绝对路径执行后续命令。默认输出目录是工作区下的 `ui-atlas-output`，项目配置或 `--output` 可覆盖。

- 全量刷新用 `ui-atlas run --workspace "$workspace" --output "$output"`。默认锁定远端默认分支。用户选择本地改版时加 `--source worktree`，使用缓存版本时加 `--source offline`。离线模式要求本机已缓存相应主仓和子模块提交。交付时说明来源。
- 代表流程加 `--pilot`。专项加 `--app`、`--scene` 或 `--platform`，可重复指定。复查历史问题时，从旧轮 `review/findings.json` 按稳定问题 ID 读 `evidence`，将关联帧还原为应用、场景和平台，同时核对本轮 `inventory`。采集仍适用的场景，可用 `--baseline "$prior_run"` 对照同一输出目录里的旧轮。找不到现版对应入口时写明缺口。
- 采集过程中，从 CLI 打印的运行目录读取 `manifest.json`，汇报必拍分母、当前有证据的帧、失败与缺口。完成后以 `summary.json` 中的通过校验数为准。中断后执行 `ui-atlas resume "$run_id" --workspace "$workspace" --output "$output"`，输入已变更时新开一轮。已登记的驱动缺口保留在清单和报告中。

## 从首页复审实际画面

`ui-atlas open "$run_id" --workspace "$workspace" --output "$output" --path` 打印首页。用下面的命令导出待审清单。

```sh
ui-atlas review export "$run_id" --workspace "$workspace" --output "$output" > "$result"
```

从首页打开对应手机或桌面详情、补充帧和原图，再检查返回、筛选或下一场景。详情记录填写 `index.html#应用ID → details/实际文件名.html`，使用导出记录的 `path`。逐帧说明用户看到什么、提示依据和可执行的下一步。检查窄屏、键盘、宽窗口、安全区、换行、可读性和错误恢复。每个有效原图都需亲自查看，缩略图、OCR 与清单只用于定位。多应用审核按应用分工后，补充覆盖本轮各应用的跨应用核对，逐条引用至少两个应用的当前帧。

沿正式入口复验用户要执行的动作。分别核对备份取消、文件写盘、实际恢复、练习与挑战规则、发送排队、传输接受和对端收件。实际走到动作并查看当前轮的结果原图和证据后，填写 `next_action: verified`，将核对过的 `trace_candidate` 写入 `trace`。结果原图可以是同一设备详情中的后一帧。遇到未能复验的情况，填写 `next_action: unverified` 和 `trace: {"reason": "缺少的具体步骤或证据"}`。图注、控件出现和历史截图均不能单独支撑动作成功。

每项发现使用稳定 ID，并记录优先级、位置、预期、实见、影响、步骤、建议、核实状态和本轮帧引用。P0 用于关键风险，P1 用于主任务受阻或状态承诺错误，P2 用于仍可继续的可读性或一致性问题。根据用户授权决定是否另行修复产品问题。

## 提交部分审核和核验交付

部分审核只提交已实际访问的详情、原图和相应发现。删除尚未审阅的导出占位项。再次导入会替换本轮提交，续审时带上同一运行、图像哈希仍匹配的已核实记录。旧自由文本轨迹缺少当前帧的结构化绑定时保留为待核实。每次导入后重新打开报告。

同一轮补拍后，从 `review/coverage.json` 和 `review/findings.json` 读取仍通过校验的记录。重新查看被替换的原图，复验结果有变的操作，再与保留的记录一起提交。

```sh
ui-atlas review import "$run_id" "$result" --workspace "$workspace" --output "$output"
```

从 JSON 摘要分别检查 `capture_complete`、`review_complete`、`latest_complete` 和缺口计数。退出码 0 只反映该命令成功。专项或旧版本不得标为最新完整。交付首页、审核报告、前后对照和运行清单，并说明各源码版本、覆盖分母、待验证状态、产品问题和资源清理结果。`acceptance.html` 实际存在且 `navigation.json` 中的链接校验通过时提供验收链接。否则提供已有的校验、运行和资源清理记录。如果本轮仍有已拥有资源，使用 `ui-atlas cleanup "$run_id" --workspace "$workspace" --output "$output"` 并核对释放结果。清理会保留尚可续跑的分片原图、收据和输入副本。
