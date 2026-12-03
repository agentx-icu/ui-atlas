# Flutter 适配器

项目配置中的单个应用类似下列结构。

```json
{
  "locale": "zh-Hans",
  "apps": {
    "sample": {"path": "sample", "adapter": "sample-adapter", "input_files": []}
  }
}
```

工作区相对路径 `sample` 必须指向 Git 仓库。适配器及额外参与构建的文件从配置文件所在目录解析。远端模式读取 `origin HEAD` 的分支与提交，工作树模式冻结当前文件和 Git 暂存区身份。

`scenes.json` 是已登记帧的数组。每个对象包括 `scene`、`platform`、`title`、`theme`、`frame`、`required`、`layer`、`expected` 和 `entry`。可选字段包括 `next_action`、`logical_size`、`pixel_size`、`historical_frame`、`label`、`driver` 和 `gap_reason`。尚无可执行驱动时设置 `driver: false`，写明缺少的状态或证据。Android 历史帧在对账清单中以适用性例外记录。

`capture.py REQUEST.json` 接收包含 `schema`、`run_id`、`app`、`source`、`source_record`、`output`、`jobs`、`locale`、`platform`、`device`、`workspace` 和 `input_files` 的 JSON。输入路径均为绝对路径。`input_files` 以配置中的绝对路径为键，值为本轮只读副本，适配器从副本读取。一次调用接收同一平台待采集帧。设备 UDID 由 CLI 创建并管理。桌面驱动必须通过可直接识别的窗口、进程和测试容器隔离产品，退出前释放其创建的资源。

原图写到 `images/<app>/<platform>/<scene>/<frame>.png`。深色等其它主题追加 `-<theme>`。驱动以原子替换写入 `evidence/<app>-<platform>.json`，每项包括以下字段。

| 字段 | 含义 |
|---|---|
| `key` | 原样返回请求中的帧标识 |
| `image` | 相对路径 |
| `layer` | Flutter 内容、原生窗口或系统屏幕 |
| `caption` | 画面显示的状态及关键条件 |
| `observed` | 通过的状态断言 |
| `conditions` | 测试数据、模拟或平台能力 |
| `steps` | 实际完成的交互及验证步骤 |
| `next_action_checked` | 有要求时给出通过的下一步断言 |
| `device`、`runtime` | 采集设备与运行时 |
| `logical_size` | 整数或小数的宽、高 |
| `build` | App 版本、源码提交与编译产物指纹 |

适配器按完成的帧更新证据可以保留部分成功结果。基础 CLI 会对原图字节和状态断言重新校验，并把证据与本轮源码绑定。无效的单帧元数据按帧返回结构化错误，其余帧继续校验。缺图、不同图层与无状态证据都会出现在报告中。

适配器若同时返回 `sha256`、`capture_attempt`、`input_fingerprint`、结构化的 `build_inputs.commit` 或帧身份字段，这些值须与原图和请求一致。CLI 记录采集驱动是否成功退出，以决定中断后是否需要重试。

历史平台例外可用 `basis_files` 记录从路径到 Git blob ID 的映射。复核新提交时会比较这些源码对象。依据文件变化或无法核实会保留该平台的覆盖缺口。

控件或数据状态需要与当前前台画面相符。前台和后台可能同时存在同名控件时，适配器还应核对当前帧的可见文字或系统图层。记录使用的测试文件和队列断言，说明验证到达本机、传输层还是对端。

## 审核记录

`review export` 返回本轮 `run_id`、独立的 `review_schema: 2`、对应详情相对路径和每张有效实拍的 SHA-256。运行清单的 `schema` 单独管理。部分审核导入只提交实际访问的条目，去掉导出中的空占位。再次导入会替换提交，续审时应保留同一运行中已经核对的记录。

- `details[]` 使用导出的 `id` 和 `path`。`route` 必须为 `index.html → details/实际文件名.html` 或 `index.html#应用ID → details/实际文件名.html`。首页跳转目标和详情路径应与条目属于同一应用及设备。填入具体 `notes`。
- `frames[]` 保留帧 `key` 和 `sha256`，填写 `status`（`seen`、`issue` 或 `unclear`）及逐帧 `notes`。需要复验的帧填写 `next_action`。确认后提交 `verified`，`trace` 使用 `frame`、`sha256`、`action`、`steps` 四个字段。它们必须和本轮结果原图及通过的动作记录一致。适配器可用场景字段 `next_action_evidence` 将动作绑定到同一详情中的结果帧角色。导出的 `trace_candidate` 提供对应的原始采集依据。复验未完成时填 `unverified`，并在 `trace.reason` 写明缺少的操作或证据。
- `findings[]` 使用稳定 `id`、`priority`、`status`（`confirmed` 或 `unverified`）、`title`、`expected`、`observed`、`impact`、`steps`、`suggestion`、`evidence`。其中 `steps` 为非空文字数组，`evidence` 为本轮已审帧键数组。多应用审核的 `cross_app[]` 以 `topic`、`notes` 和 `evidence` 记录跨应用结论，每条至少引用两个应用，合计覆盖所有参与应用。

既有无 `review_schema` 或版本 1 的提交可继续读取。本轮对应帧的指纹仍须匹配。旧导航采用带应用名的首页路线或在准确详情路径后补写“原图 PNG”和“返回场景列表”时可保留。旧详情缺少实际路径时，原条目保存在 `legacy_details_pending` 并仍待访问。旧 `verified` 步骤与同帧采集证据完全一致时才转换为结构化轨迹。其余文字保留为 `legacy_trace`，下一步回到 `unverified`，已审原图的记录仍在。重审时根据原始证据和实际访问补齐。

同一轮重拍后，报告保留仍与当前原图匹配的审核记录。依赖已替换原图的问题和跨应用核对需要重新复核。操作结果变更时，原触发图的审核可以保留，操作状态回到 `unverified`。续审时使用 `review/coverage.json` 的已核验记录和 `review/findings.json` 的问题。

续跑会在同一采集批次补拍跨帧复验的触发图和结果图。旧运行中，同一应用和平台有多次采集且缺少批次编号时，跨帧复验需要补拍。

以摘要中的 `capture_complete`、`review_complete`、`latest_complete` 和缺口判断交付状态。部分导入成功也可能有未审核条目。验收文件存在且通过导航校验时可从首页链接。
