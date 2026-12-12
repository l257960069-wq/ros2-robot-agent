# ROS 2 Robot Agent：基于 Nav2 与大模型的分层闭环自主导航机器人

[![Offline Unit Tests](https://github.com/l257960069-wq/ros2-robot-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/l257960069-wq/ros2-robot-agent/actions/workflows/ci.yml)

> 一个面向 **具身智能 / 机器人导航规控 / AI Agent 工程化** 的 ROS 2 闭环自主导航机器人项目。采用 **System 2（LLM 多步任务规划与重规划）+ System 1（ROS 2 Action + Nav2 运动控制与局部恢复）** 分层架构，结合统一语义地图、Pydantic v2 双层安全护栏、JSONL Trace 可观测性与自动化仿真 Benchmark。

<!-- 建议录制 20~30 秒 Gazebo + RViz2 + 终端任务执行 GIF 后放到 docs/demo.gif 并取消下行注释 -->
<!-- ![Demo](docs/demo.gif) -->

## 1. 核心特性

- **分层具身架构（System 2 ↔ System 1）**：大模型只负责语义意图理解与多步符号规划，绝不直接输出底层控制指令；所有动作经本地校验后通过 ROS 2 Action 交由 Nav2 执行。
- **统一语义地图 Grounding**：通过 `configs/semantic_map.yaml` 单一配置源同时驱动 LLM Prompt 语义注入、静态白名单校验（隔离 `blocked`/`unreachable` 等故障测试点）与 Nav2 目标位姿映射。
- **多步任务编排与安全护栏**：支持 `navigate_to_location`、`wait`、`get_robot_status` 三类技能；通过 Pydantic v2 严格 Schema（`extra="forbid"`, `strict=True`, `discriminator="action"`）与 `PlanValidator` 双层拦截幻觉地点和非法参数。
- **失败反馈与闭环重规划（Replan）**：区分底层 Nav2 局部恢复（`ComputePathToPose` 可重试错误 + 重试策略）与高层任务重规划；当目标阻塞或不可达时，`TaskExecutor` 自动将结构化错误码、已完成步骤与 `/amcl_pose` 状态回灌给 DeepSeek 生成替代计划，并配备 `max_replan_attempts` 熔断上限防止死循环。
- **可观测性与离线 CI**：每次任务自动落盘结构化 JSONL 执行轨迹（`logs/agent_traces.jsonl`）；全套核心规划、校验、重规划逻辑支持无 Gazebo / 无真实 API Key 的离线 `pytest` 自动化测试。

## 2. 系统架构

```mermaid
flowchart TD
    U[用户自然语言指令] --> P[TaskPlanner / DeepSeek Function Calling]
    M[(configs/semantic_map.yaml<br/>统一语义地图)] -.语义描述注入.-> P
    M -.白名单约束.-> V
    M -.位姿坐标映射.-> S

    P -->|TaskPlan JSON| V[Pydantic v2 + PlanValidator<br/>双层安全护栏]
    V -->|Validated TaskPlan| E[TaskExecutor 状态机<br/>Plan-Execute-Observe-Replan]
    E -->|StepExecutionResult| B[RosBridge Node]
    B -->|/agent/command + task_id| A[RobotAgent Node]
    A -->|/navigate_skill Action<br/>支持 Feedback & Cancel| S[NavigateToPoseSkill Server]
    S -->|/navigate_to_pose Action| N[Nav2 + Local Recovery]
    N --> G[TurtleBot3 / Gazebo]

    G --> N --> S --> A
    A -->|/agent/task_result + error_code| B
    B -->|结构化执行反馈 + /amcl_pose| E
    E -->|失败且未达熔断上限| P
    E -->|JSONL Trace| T[(logs/agent_traces.jsonl)]
```

## 3. 仓库结构

```text
ros2-robot-agent/
├── .github/workflows/ci.yml               # GitHub Actions 离线 pytest CI
├── requirements.txt                       # Python 核心依赖
├── configs/
│   ├── nav2_params_tb3.yaml               # TurtleBot3 Nav2 参数配置
│   └── semantic_map.yaml                  # 统一语义地图（地点描述、坐标、LLM 白名单开关）
├── benchmark_result/
│   └── benchmark_12_runs.csv              # Gazebo 仿真基准测试记录
└── src/
    ├── robot_agent/                       # Agent 规划、校验、状态机与 ROS 2 桥接（ament_python）
    │   ├── launch/
    │   │   └── robot_agent.launch.py      # 一键启动 NavigateToPoseSkill + RobotAgent
    │   ├── robot_agent/
    │   │   ├── agent_node.py              # RobotAgent ROS 2 节点（ActionClient + 重试 + 拒绝回执）
    │   │   ├── benchmark.py               # 自动化导航 Benchmark 节点
    │   │   ├── agent/
    │   │   │   ├── task_plan.py           # Pydantic v2 多步计划模型（Navigate/Wait/GetStatus）
    │   │   │   ├── plan_validator.py      # 整份计划双层安全校验器
    │   │   │   ├── action_validator.py    # 单步动作校验与地点加载
    │   │   │   ├── task_executor.py       # 闭环 Replan 状态机与熔断机制
    │   │   │   ├── trace_logger.py        # JSONL 结构化执行追踪日志
    │   │   │   ├── ros_bridge.py          # ROS 2 桥接节点（/agent/command, /amcl_pose）
    │   │   │   └── run_task.py            # 交互式多步任务与 Replan 主入口
    │   │   ├── config/
    │   │   │   ├── semantic_map.py        # 统一语义地图加载与 Prompt 格式化
    │   │   │   └── locations.yaml         # 兼容旧版的地点白名单
    │   │   └── llm/
    │   │       └── task_planner.py        # DeepSeek 任务规划与失败重规划器
    │   └── test/
    │       ├── test_action_validator.py
    │       ├── test_task_plan.py
    │       ├── test_task_planner.py
    │       └── test_task_executor_replan.py
    ├── robot_skills/                      # 机器人底层技能包（ament_python）
    │   └── robot_skills/
    │       └── navigate_to_pose.py        # /navigate_skill Action Server（封装 Nav2 + 取消 + 重试）
    └── robot_skills_interfaces/           # 自定义 ROS 2 Action 接口包（ament_cmake）
        └── action/
            └── NavigateSkill.action
```

## 4. 快速开始

### 4.1 构建 ROS 2 工作空间

```bash
source /opt/ros/lyrical/setup.bash
source ~/nav2_ws/install/setup.bash

cd ~/robot_agent_ws
colcon build --symlink-install
source install/setup.bash
```

### 4.2 安装 Python 依赖并配置 API Key

```bash
pip install -r requirements.txt
export DEEPSEEK_API_KEY="your_deepseek_api_key"
# 可选：自定义模型名称（默认 deepseek-chat）
export DEEPSEEK_MODEL="deepseek-chat"
```

### 4.3 启动系统（精简为 3 步）

1. **终端 1：启动 Gazebo + TurtleBot3 + Nav2**
   ```bash
   ros2 launch nav2_bringup tb3_simulation_launch.py \
     params_file:=$HOME/robot_agent_ws/configs/nav2_params_tb3.yaml \
     headless:=False
   ```
2. **终端 2：一键启动 NavigationSkill 与 RobotAgent**
   ```bash
   ros2 launch robot_agent robot_agent.launch.py \
     semantic_map_path:=$HOME/robot_agent_ws/configs/semantic_map.yaml
   ```
3. **终端 3：启动闭环多步 Agent 交互终端**
   ```bash
   ros2 run robot_agent run_task
   ```

### 4.4 运行离线单元测试（无需 Gazebo 与 API Key）

```bash
PYTHONPATH=src/robot_agent pytest \
  src/robot_agent/test/test_action_validator.py \
  src/robot_agent/test/test_task_plan.py \
  src/robot_agent/test/test_task_planner.py \
  src/robot_agent/test/test_task_executor_replan.py -v
```

## 5. 通信接口与错误码规范

| 接口名称 | 类型 | 作用 |
| --- | --- | --- |
| `/agent/command` | `std_msgs/msg/String` | 下发带 `task_id` 的 JSON 导航指令 |
| `/agent/task_result` | `std_msgs/msg/String` | 回传结构化执行结果（`success` / `error_code` / `duration_s`） |
| `/amcl_pose` | `geometry_msgs/msg/PoseWithCovarianceStamped` | 采集机器人实时位姿用于状态查询与 Replan 上下文 |
| `/navigate_skill` | `robot_skills_interfaces/action/NavigateSkill` | RobotAgent 调用底层导航技能（支持 Feedback 与 Cancel） |
| `/navigate_to_pose` | `nav2_msgs/action/NavigateToPose` | NavigationSkill 调用 Nav2 执行路径规划与跟踪 |

**自定义无符号错误码（`uint16` 兼容）**：`0` 成功、`208` Nav2 路径阻塞/目标被占、`1001` 未知地点、`1002` Agent/Skill 忙碌、`1003` 任务取消、`1004` Goal 被拒绝、`1005` Action Server 不可用、`1006` 等待超时。

## 6. 仿真基准测试结果（`benchmark_result/benchmark_12_runs.csv`）

在 Gazebo TurtleBot3 仿真环境中执行 10 次 `kitchen` / `room` 交替导航与 2 次 `blocked` 异常点注入测试：

| 评测维度 | 指标结果 | 说明 |
| --- | --- | --- |
| 正常导航任务成功率 | **10 / 10 (100%)** | `kitchen` 与 `room` 交替往返 |
| 正常导航平均耗时 | **14.89 s** | 单次范围 11.65 s – 17.52 s |
| 阻塞目标异常检出率 | **2 / 2 (100%)** | 均准确返回 Nav2 错误码 `208` |
| 任务终态回执完整率 | **12 / 12 (100%)** | 无悬空任务与状态死锁 |
| 离线安全护栏与闭环单测 | **38 / 38 Passed** | 覆盖 Schema、非法地点拦截、Replan 恢复与熔断 |
