# SO-101 MuJoCo GUI 开发上下文

本仓库是单用户的 SO-101 机械臂**仿真**应用。Python 负责物理和逆运动学，浏览器用 Three.js 绘制模型。主界面和 README 使用简体中文。默认入口不加载硬件。独立的 bridge.py 可以在本地单步驱动实体从臂，默认采用模拟读写。不要将 --live 用于自动测试。

## 开始工作

从仓库根目录运行。使用 Python 3.12，依赖见 `requirements.txt`。在 VS Code 打开整个仓库，选择工作区的 `.venv` 解释器。开发容器在创建时安装依赖。其他环境按 README 创建虚拟环境。

- Linux / macOS 运行 `.venv/bin/python -m unittest -v` 和 `.venv/bin/python server.py`。
- Windows PowerShell 使用 `.\.venv\Scripts\python.exe` 替换上述解释器路径。
- VS Code 的 `Tasks: Run Task` 提供 `SO-101: Test` 和 `SO-101: Run GUI`。
- 本地打开 http://127.0.0.1:3000/ 。Codespaces 使用 Ports 面板中的私有转发地址。Codex Cloud 的 HTTP 预览需要 `--host 0.0.0.0 --port 3000` 和已登录的环境所有者。只在受信网络或认证代理后监听外部地址。

## 改动入口

| 文件 | 职责 |
| --- | --- |
| `arm.py` | `load_model` 编译 MJCF 并添加桌面。先读 `Arm.command`、`solve`、`advance` 和 `state` 理解指令如何进入仿真。 |
| `server.py` | aiohttp 路由、二进制网格、按请求推进物理、源码 ZIP。新增运行文件时同步检查 `source_zip` 的收录范围。 |
| `static/app.js` | 输入、预设、轮询、关节仪表和连接状态。初始位姿及上下限来自 `/scene`。 |
| `static/scene.js` | 解码网格并在 WebGL 2 下渲染。场景物体位姿来自仿真返回的刚体数组。 |
| `static/index.html`、`static/style.css` | 中文面板结构、响应式布局和视角控件。 |
| `test_arm.py` | 动力学、IK、异常输入、暂停复位、HTTP 和源码下载回归测试。 |

`model/` 是随仓库分发的 SO-101 原始模型，`static/vendor/` 是 Three.js 依赖。保留上游许可证，更新版本时记录出处。可选的 `upstream/mujoco` 子模块仅供查阅引擎源码。运行使用 PyPI 的 MuJoCo 3.6.0，常规修改无需拉取或编译子模块。

## 坐标、限制与接口

- `POST /api` 接受 JSON。空对象读取共享状态。`target` 顺序是 `[x_mm, y_mm, z_mm, pitch_deg, roll_deg, jaw_deg]`。示例为 `[320,60,180,35,20,45]`。`paused`、`reset` 为布尔值。不要向用户正在操作的实例发送测试指令，可另起一个本地端口。
- 世界原点为 `baseframe`，Z 向上。目标点是固定在夹爪主体的 `gripperframe`。模型内部为米和弧度。俯仰向下为正，等于 J2+J3+J4。J5 为腕部滚转，J6 为夹爪开度。偏航由底座方向决定。
- 在独立的 `self.ik` 中求解，先设滚转和夹爪，再使用位置雅可比和俯仰约束求 J1–J4。解算失败时 `target` 仍显示请求值，`reachable` 为假，`goal` 保留上次有效关节指令。
- 正常运动通过限速更新 `ctrl` 和 `mj_step` 完成。复位时才直接设定仿真关节位置。终点接触检查不能保证整条路径无碰撞。
- 所有客户端共享一个 Arm。物理步长为 5 ms，每次请求最多追赶 250 ms。浏览器轮询频率与仿真步频不同。返回的 `actual` 和 `error` 单位为 mm，`angles` 为度，`bodies` 为米和 wxyz 四元数。Three.js 的四元数参数顺序是 xyzw。
- 修改 `/scene` 时同时更新前后端。传输使用 gzip，解压后先读小端 uint32 元数据字节数，再读补齐到 4 字节的 JSON，然后依次读取各网格的 float32 顶点和 uint32 三角形索引。

## 扩展模块

- `motion.py` 的 `segment` 和 `plan` 生成带限速、限加速度的路径，每 25 ms 求一次 IK。整条预检通过后才替换队列。修改模型、夹爪或摩擦后先跑 `test_studio.MotionTests.test_pick_place`。
- `arm.py` 运行时添加 30 mm 自由方块、桌面、目标区和 front 相机。qpos 前六维为机器人，后七维为方块的位置和 wxyz。不要把自由关节当作执行器。IK 用独立数据暂时把方块移远，实际物理接触仍在 mj_step 中求解。
- `cameras.py` 在专用线程上管理 OpenGL，复制采样姿态渲染 RGB 和深度。Linux 需要 EGL，避免全局设置 MUJOCO_GL=disable。
- `recording.py` 每 20 个物理步采样一次，片段存放在被 Git 忽略的 recordings/。每行依次为 qpos 13、SOFollower 状态 6、动作 6、末端 XYZ 3、请求目标 6。动作记录的是当前 ctrl。夹爪按执行器范围归一化至 0–100。
- `dataset.py` 负责 v3 图像模式的 Parquet 和元数据。更改任何字段后，用单独安装的官方 LeRobot 环境执行 `verify_dataset.py` 对下载的 ZIP 解压目录逐帧检查。注意数值、图像、任务与时间戳对齐。
- `bridge.py` 仅本机回环，普通服务不注册 /jog。实际执行需 CLI 显式开启、标定匹配和每次点击。测试使用干运行模式。录制只采集仿真数据。

## 验证

运行单元测试。跟踪用例覆盖五个目标，每个推进 300 步，要求末端位置误差小于 0.5 mm。若改动界面，在独立实例中验证「初始位 → 抬升 → 下探」、暂停和继续、超范围提示、夹爪、复位及手机宽度。测试时用浏览器加载服务根路径，直接双击 HTML 无法连接物理后端。更新控制字段时同步修改 README 示例、测试和面板。
