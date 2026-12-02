# DitMesh 采集适配器

适配器使用仓库锁定的 `tool/bootstrap_deps.dart` 和 Pub 锁文件。它把集成测试目标装入本轮隔离检出，并从 `DitmeshApp`、`StartupGate` 和实际页面入口进入每个场景。iPhone 使用指定的专用模拟器。macOS 为测试 App 分配独立包名，串行获取窗口焦点，并在完成后核查进程与应用容器。

`pilot.json` 声明发送失败、重试、传输层接受和对端回执的代表流程。`scenes-current.json` 声明当前版本已接入的图册帧。各帧经应用控件检查后由仓库的 `ShotHarness` 在原生应用进程中导出 Flutter 内容层。构建标识包含实际内核 SHA-256，运行承载的随机标识用于拦截 Flutter 对旧 Debug App 的回退。

状态由隔离的内存聊天后端和插件测试接口控制。真实 Tox 网络接收、磁盘耐久性以及系统通知、相机、文件分享等行为须用对应的系统证据验证。系统通知阻止单独渠道是 Android 行为，iPhone 图册展示 iOS 自身的授权状态。
