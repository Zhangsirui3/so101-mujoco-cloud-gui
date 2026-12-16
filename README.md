# SO-101 机械臂云端仿真台

在云端运行 MuJoCo 动力学和逆运动学，在浏览器里控制夹爪末端。无需桌面窗口、服务器 GPU 或外部前端 CDN。三维视图需要浏览器支持 WebGL 2。

![SO-101 浏览器控制面板](static/preview.png)

## 运行

使用 Python 3.12，在项目根目录下执行以下命令。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
python server.py
```

本地访问 <http://127.0.0.1:3000/>。在 Codex Cloud 等已配置身份验证的环境中，用以下命令监听端口，随后打开环境提供的 3000 端口 HTTP 预览。

```bash
python server.py --host 0.0.0.0 --port 3000
```

这是单用户演示，同一服务的所有标签页共享一条机械臂。应用自身没有认证，控制接口和源码下载都应放在受信的网络或有身份验证的反向代理后面。仅用于仿真，不含实体机械臂通信。

## 试一试

1. 点击「轨迹」和「抬升」，观察夹爪末端标记与实测位置。选择「下探」，再试试「初始位」。
2. 用滑块调整 XYZ，或在数值框输入后按回车。示例目标为 X 320 mm、Y 60 mm、Z 180 mm、俯仰 35°、滚转 20°、开度 45°。坐标原点是底座的 baseframe，Z 轴朝上。橙色圆点标记当前 gripperframe，空心圆标记与当前点相距超过 2 mm 的目标。
3. 俯仰为肩部抬升、肘部屈伸和腕部俯仰三个角之和，水平为零，向下为正。滚转是腕关节角。开度是活动夹爪的关节角，数值越大开口越大。gripperframe 固定在夹爪主体上，开合时不会跟随两指中点移动。
4. 机械臂只有五个定位和定向关节，偏航随底座旋转。若提示「IK 无解」，可把目标移向底座或减小俯仰角。无解时保留上次有效指令，机械臂可能还在向该目标移动。「暂停」冻结物理状态，允许修改目标，「继续」执行新目标。「复位」直接恢复初始姿态并重启计时。

## 工作原理与边界

- `arm.py` 加载 MJCF 并添加桌面平面。在独立的 MjData 中先给定腕滚转和开度，再用 mj_jacSite 和俯仰约束构造 4×4 雅可比矩阵。阻尼最小二乘迭代结合关节限位、多个初值和终点接触检查求解。无解提示也可能由局部迭代未收敛引起。
- 解算成功后，按最大约 2.1 rad/s 的速率同步更新位置执行器指令，使用 mj_step 积分。位置误差来自仿真末端与请求目标的欧氏距离。运动为关节空间插值，不保证直线或全路径无碰撞。没有抓取物体或真实电机标定。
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
