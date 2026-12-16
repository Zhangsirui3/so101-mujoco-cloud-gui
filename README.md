# SO-101 机械臂云端仿真台

在云端运行 MuJoCo 动力学和逆运动学，在浏览器里控制夹爪末端。无需桌面窗口、服务器 GPU 或外部前端 CDN。三维视图需要浏览器支持 WebGL 2。

![SO-101 浏览器控制面板](static/preview.png)

[与 LeRobot 官方 Tabletop 的对照和演示步骤](COMPARISON.md) · [开发上下文](CLAUDE.md)

## 在 VS Code 中打开

解压当前版本的源码 ZIP，进入包含 `server.py` 的目录。仿真所需的模型、网格和前端依赖已包含在内。若使用 Git，请确认已切换到包含 `recording.py` 和 `dataset.py` 的版本。

```bash
code .
```

如果终端没有 `code` 命令，使用 VS Code 的「文件 → 打开文件夹」选择仓库根目录。在此目录启动 Claude Code，即可加载 [CLAUDE.md](CLAUDE.md) 中的开发上下文。用 `/memory` 可检查已加载的项目指令。

### 云端运行（GitHub Codespaces）

1. 在 GitHub 仓库点 **Code → Codespaces → 选择当前开发分支并创建 Codespace**。首次创建时，开发容器安装 Python 3.12 环境和项目依赖。使用 Codespaces 会消耗 GitHub 的计算和存储配额。
2. 安装完成后，打开 VS Code 命令面板，执行 `Tasks: Run Task`，选择 `SO-101: Run GUI`。
3. 在 **Ports** 面板找到端口 `3000`，保持 **Private**，点击 **Open in Browser**。结束时停止 Codespace，避免持续消耗计算时间。

### 本地运行（Python 3.12）

在根目录打开终端。Linux 和 macOS 执行以下命令。

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
.venv/bin/python server.py
```

Windows PowerShell 可直接使用虚拟环境中的解释器，无需修改执行策略。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe server.py
```

打开 <http://127.0.0.1:3000/>，用 Ctrl+C 停止。初始化后也可以在 VS Code 命令面板中运行 `SO-101: Test` 或 `SO-101: Run GUI`。本地和云端使用同一份界面与仿真代码。

### 在 Codex Cloud 中预览

在已安装依赖的环境运行以下命令。若使用上面的虚拟环境，将 `python` 换成 `.venv/bin/python`。

```bash
python server.py --host 0.0.0.0 --port 3000
```

在当前任务的 **HTTP Previews** 下打开端口 **3000**。预览仅对环境所有者开放。若遇到 `401 Sign in required`，使用登录同一 ChatGPT 账号的浏览器，从任务内重新打开。若环境休眠后出现连接失败，检查服务是否仍在监听，必要时重新运行启动命令。浏览器仅显示数值时，请检查 WebGL 2 支持。GitHub 仓库页面和 GitHub Pages 无法直接执行 Python 物理后端。

这是单用户演示，同一服务的所有标签页共享一条机械臂。应用自身没有认证，控制接口和源码下载都应放在受信的网络或有身份验证的反向代理后面。默认服务不连接硬件。Linux 上的双相机与导出需要可用的 EGL 实现，开发容器已配置 Mesa。若之前设置了 `MUJOCO_GL=disable`，请移除该设置并重启，或使用 `MUJOCO_GL=egl`。

## 从示教到数据集

首次体验可以打开 **采集 → 录制抓取示例**。系统复位场景，夹取 30 mm 蓝色方块并移到绿色目标区，经过 8.2 秒仿真时间自动保存 82 帧。录制期间切换到「相机」可以看前视与腕部图像。慢速设备上的实际等待时间可能更长。

1. **检查动作**。点击片段旁的「回看」，拖动时间轴。前视、腕部图像、关节观测、实际执行器指令和方块高度来自同一仿真时刻。回看不会改变仿真状态。
2. **自定义录制**。先复位，输入描述本次动作的任务文本，点击「开始录制」。在控制页拖动末端或执行一段轨迹，完成后点击「结束并保存」。暂停会冻结采样。复位前请先结束录制。
3. **导出**。按需勾选深度图，点击「生成 LeRobot v3.0」，等进度结束后下载 ZIP。导出在后台重建相机帧。片段有变化后请重新生成。单个服务器最多保留 1,200 帧，约 120 秒。保存的片段和最近一次导出位于本机 `recordings/`，不进入 Git 或源码包。删除前先下载备份，已生成的本地 ZIP 可能仍保留旧片段。
4. **离线读回**。解压 ZIP，让 `data/` 和 `meta/` 位于同一目录。下面的命令使用独立的 Python 3.12 环境验证每帧。只运行网页无需安装 PyTorch 和 LeRobot。示例使用 Linux CPU 版 PyTorch，其他平台请按对应的 PyTorch 安装说明选择版本。

```bash
python3.12 -m venv .venv-check
.venv-check/bin/python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.8.0 torchvision==0.23.0
.venv-check/bin/python -m pip install "lerobot[dataset]==0.7.1" torchcodec==0.7.0
.venv-check/bin/python verify_dataset.py /path/to/unzipped-dataset
```

![回看一次抓取的观测和动作](static/review.png)

### 数据约定

程序按仿真时钟以 10 Hz 抽样，先更新执行器指令并采集当前观测，再积分。每帧的动作是采样时的绝对位置指令。控制器在相邻采样间仍以更高频率更新，因此将动作以 10 Hz 零阶保持重放不能精确复现原轨迹。

| 字段 | 约定 |
| --- | --- |
| `observation.state` 和 `action` | 依次为肩旋转、肩抬升、肘屈伸、腕俯仰、腕滚转、夹爪。前五项为度，夹爪按模型执行器范围线性换算为 0–100。界面显示的夹爪角度与此值不同 |
| `observation.images.front`、`observation.images.wrist` | 256×192 RGB，PNG 嵌入 Parquet，官方读取后张量形状为 3×192×256 |
| `observation.eef` | 末端实测 XYZ，毫米 |
| `observation.environment_state` | 方块 XYZ，米，随后是 wxyz 四元数 |
| `complementary_info.target` | 当前请求的 XYZ、俯仰、滚转、开度，单位为毫米和度 |
| `depth_mm/` | 可选独立目录，按片段、相机、帧号存放毫米深度，16 位 PNG |
| `meta/simulation.json` | 仿真来源和动作说明。数据集 `robot_type` 为 `so_follower` |

格式为 LeRobotDataset v3.0 图像模式。包含任务索引、片段索引、时间戳和统计量。当前只生成 train 划分。请在训练前检查任务文本、示范多样性和失败动作。程序不会自动上传至 Hugging Face。

### 轨迹与物理

拖动橙色圆点可改变末端目标，右下角选择 XY、XZ 或 YZ 平面。若选中平面与视线接近平行，请先转动视角。轨迹页最多保留 20 个点，执行时从当前目标开始，总规划时长不超过 30 秒。上拱圆弧要求端点在水平方向有间距，弧高不超过弦长的一半。每段采用五次时间插值，速度和加速度上限约束理想笛卡尔路径。关节限速、接触和执行器跟踪会让实测路径偏离规划值。

示例使用带自由关节的方块、桌面、摩擦和真实接触求解。成功条件为方块中心曾超过 40 mm，随后在目标中心 12 mm 内、中心高度小于 17 mm、速度小于 15 mm/s 且夹爪已张开。这里的成功判据只适用于当前任务。

### 本地 SO-101 桥接（实验性）

普通 `server.py` 仅做仿真。桥接需要在连接机械臂的本地电脑上运行，且仅监听回环地址。不要将桥接端口转发到公网、Codex 预览或 Codespaces。网页中的相机、状态和录制数据仍来自仿真。

- **先试模拟桥接**。停止占用 3000 端口的服务，再运行 `python bridge.py`。点击「读取位置」，将开度增加 1°，等待仿真稳定后点「向当前目标单步」。此模式不打开串口。
- **真机前提**。安装 `python -m pip install -r requirements-hardware.txt`，按 [LeRobot 官方文档](https://huggingface.co/docs/lerobot/so101) 完成从臂标定。确保设备 ID 对应本机标定文件，逐轴检查零点和正方向，支撑好机械臂，清空工作区，保持断电装置可及。连接和断开时电机力矩状态可能改变。
- **本地启用**。运行 `python bridge.py --live --serial /dev/ttyACM0 --id my_follower`，替换实际串口和 ID。在终端确认后才连接。此功能只做过模拟桥接和接口测试，没有实机验证。
- **操作边界**。读取后每点击一次，朝稳定的仿真目标发一次限幅指令，单轴最多 1° 或夹爪 1 个百分点。任一轴偏差大于 15、目标不可达、暂停、接触或轨迹运行时拒绝单步。拖动、复位和抓取演示本身不会向真机发送动作。网页暂停不会切断真机电源。软件限幅不保证真实环境无碰撞。

## 手动控制

1. 在 3D 视图右下角打开「轨迹」，再点「控制」页的「抬升」，观察夹爪末端标记与实测位置。选择「下探」，再试试「初始位」。
2. 用滑块调整 XYZ，或在数值框输入后按回车。示例目标为 X 320 mm、Y 60 mm、Z 180 mm、俯仰 35°、滚转 20°、开度 45°。坐标原点是底座的 baseframe，Z 轴朝上。橙色圆点标记当前 gripperframe，空心圆标记与当前点相距超过 2 mm 的目标。
3. 俯仰为肩部抬升、肘部屈伸和腕部俯仰三个角之和，水平为零，向下为正。滚转是腕关节角。开度是活动夹爪的关节角，数值越大开口越大。gripperframe 固定在夹爪主体上，开合时不会跟随两指中点移动。
4. 机械臂只有五个定位和定向关节，偏航随底座旋转。若提示「IK 无解」，可把目标移向底座或减小俯仰角。无解时保留上次有效指令，机械臂可能还在向该目标移动。「暂停」冻结物理状态，允许修改目标，「继续」执行新目标。「复位」直接恢复初始姿态并重启计时。

## 工作原理与边界

- `arm.py` 加载 MJCF 并添加桌面平面。在独立的 MjData 中先给定腕滚转和开度，再用 mj_jacSite 和俯仰约束构造 4×4 雅可比矩阵。阻尼最小二乘迭代结合关节限位、多个初值和终点接触检查求解。无解提示也可能由局部迭代未收敛引起。
- 解算成功后，按最大约 2.1 rad/s 的速率同步更新位置执行器指令，使用 mj_step 积分。位置误差来自仿真末端与请求目标的欧氏距离。直接调节时采用关节空间插值。轨迹模式会预检离散姿态和关节变化，保留动态物体接触，不保证全路径无碰撞。
- `server.py` 用 aiohttp 提供页面与压缩网格。前端轮询时按经过时间补算 5 ms 物理步，每次最多补 250 ms。200 Hz 是仿真步长对应的频率。长时间离线时不会积累物理步数。
- `static/` 用 Three.js 显示实际刚体变换。鼠标拖动旋转，滚轮缩放，右键平移。右下角可放大视图，Esc 退出。位置输入单位是毫米，角度单位是度。

## 接口与测试

以 JSON 格式向 `/api` 发送 POST 请求。空对象读取状态。也支持字段 `paused` 和 `reset`，值为布尔类型。以下命令改变目标位姿。

```bash
curl -sS -H 'Content-Type: application/json' \
  -d '{"target":[320,60,180,35,20,45]}' http://127.0.0.1:3000/api
```

`python -m unittest -v` 检查 5 个可达目标的位置和角度、无解保持、异常输入、暂停复位与 HTTP 接口。位置断言在每个目标推进 300 步后检查误差小于 0.5 mm，不能推断真实硬件精度。

## 上游来源

- [MuJoCo](https://github.com/google-deepmind/mujoco/tree/1e2ca7803a7ad023c42911334c91758f4cc58436) 的源码固定在 Git 子模块 `upstream/mujoco`。Git 用户可运行 `git submodule update --init --depth 1`。页面下载的 ZIP 包含运行所需的模型、程序、前端和测试，省略上游引擎源码，执行 `python get_mujoco.py` 可获取同一提交。实际运行使用 PyPI 的 MuJoCo 3.6.0 二进制包，不需要编译上游代码。
- [MuJoCo Menagerie 的 robotstudio_so101](https://github.com/google-deepmind/mujoco_menagerie/tree/c78175e250ba36b0c131b8886bdce64eb77bb22a/robotstudio_so101) 提供模型、引用的 STL 和说明，见 [Apache 2.0 许可证](model/LICENSE)。桌面平面在运行时添加。
- Three.js 0.180.0 和 OrbitControls 由 npm 包提供，见 [MIT 许可证](static/vendor/LICENSE)。
