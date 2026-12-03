# UI Atlas

UI Atlas 在本地锁定 Flutter 应用源码，运行指定的手机与桌面采集流程，并把原图、状态断言、审核记录与前后对照放到同一个可移植的目录中。

## 安装

准备 Python 3.11+、Flutter、Xcode、CocoaPods 和 iPhone 16 Pro 可用的 iOS Simulator 运行时。默认使用 iOS 26.4。三个预配应用各自需要 Git 读取权限和构建所需的依赖。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
ui-atlas doctor --workspace /path/to/chat-uikit
```

请在本仓库目录运行安装命令。Toxee 的系统面板采集需要允许运行工具的宿主访问辅助功能及屏幕录制。应用的原生构建依赖由各适配器调用仓库自己的引导命令准备。

## 采集与审核

```sh
ui-atlas inventory --workspace /path/to/chat-uikit --archive
ui-atlas run --workspace /path/to/chat-uikit --pilot
ui-atlas run --workspace /path/to/chat-uikit
ui-atlas run --workspace /path/to/chat-uikit --source worktree --app toxee
ui-atlas resume RUN_ID --workspace /path/to/chat-uikit
ui-atlas open RUN_ID --workspace /path/to/chat-uikit
ui-atlas review export RUN_ID --workspace /path/to/chat-uikit > review.json
ui-atlas review import RUN_ID review.json --workspace /path/to/chat-uikit
```

运行首页、逐页详情与审核报告的路径均与运行目录相对。可以复制整个运行目录做离线查看。审核导出用于记录实际访问的详情、已看的原图、复验与问题证据。删除尚未评审的占位记录再导入，报告会继续显示待审条目。续审时提交同一轮需要保留的审核结果，导入会替换上一份提交。

退出码 0 表示命令执行成功。采集或资源退出异常使用 2，必拍或覆盖不完整使用 3。JSON 摘要独立报告已确认的产品问题与审核进度。专项/试点路径在运行目录中公开，完整范围通过发布校验后才写入 `latest-complete.json`。

续跑会保留已通过校验的截图。若上次中断时尚未确认采集驱动成功退出，续跑会重试该批次。复制单次运行目录即可独立查看。若要复制整个输出目录，请保留顶层最新入口使用的符号链接。

## 预设和第三方接入

默认从工作区读取 `ui-atlas.json`，也可传 `--config`。文件可设置 `output`、`locale`、`device_type`、`runtime` 与 `timeout`。三个预置适配器支持简体中文（`zh-Hans`）。在 `apps` 下为应用设置 `path` 和可选 `adapter`。相对仓库路径从工作区解析，相对适配器路径从配置文件解析。用 `input_files` 登记明确参与构建的额外文件，驱动从请求中的 `input_files` 映射读取冻结后的副本。默认三仓地址为同级的 `toxee`、`morsecq` 和 `ditmesh`。

适配器包含 `scenes.json`、可选的 `pilot.json` 以及 `capture.py`。驱动接收一个请求 JSON 路径，见 [适配器接口](docs/adapter.md)。输出为原图和结构化证据。使用 `ui-atlas inventory` 先核对场景展开结果。

`--source offline` 从本机缓存读取默认分支的提交。已初始化的子模块也须缓存对应提交。工作树模式使用 PyYAML 解析 Flutter 的本地路径依赖，并将构建指向隔离副本。仓库内单独配置的图册输出目录会从构建快照中排除，输出目录与 Git 跟踪的文件须分开。

## Codex

使用仓库中的 [SKILL.md](src/ui_atlas/data/skills/ui-atlas/SKILL.md)。安装后可以说“生成最新完整实拍图册，并进行深入审核”，也可按具体场景复验。

复制技能目录后重新进入 Codex 会话即可加载。

```sh
mkdir -p ~/.codex/skills
cp -R src/ui_atlas/data/skills/ui-atlas ~/.codex/skills/
```

## 独立 Flutter 样例

样例生成器建立一个独立 Git 仓库，使用三个页面状态验证 macOS Flutter 原生采集。

```sh
python examples/flutter-form/create.py /tmp/ui-atlas-form
ui-atlas run --workspace /tmp/ui-atlas-form
```
