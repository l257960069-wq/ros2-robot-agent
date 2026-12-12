"""连接多步骤任务执行器与 ROS2 RobotAgent。"""

import json
import time
import uuid
from typing import Any

import rclpy
from geometry_msgs.msg import PoseWithCovarianceStamped  # [优化改动] 订阅 /amcl_pose 用于状态查询与重规划上下文
from rclpy.node import Node
from std_msgs.msg import String

from robot_agent.agent.task_executor import StepExecutionResult  # [优化改动] 返回结构化步骤执行结果
from robot_agent.agent.task_plan import (
    GetStatusStep,  # [优化改动] 支持 get_robot_status 步骤
    NavigateStep,
    TaskStep,
    WaitStep,
)


class RosBridge(Node):
    """通过 ROS2 执行导航和等待步骤。"""

    def __init__(self) -> None:
        """创建 ROS2 通信接口。"""

        # 初始化 ROS2 节点
        super().__init__("task_executor_bridge")

        # 保存当前正在等待结果的导航任务编号
        self._pending_task_id: str | None = None

        # 保存当前导航任务收到的最终结果
        self._last_result: dict[str, Any] | None = None

        # [优化改动-开始] 保存最近一次 AMCL 定位与已到达地点，供 get_robot_status 与 Replan 使用
        self._latest_pose: dict[str, float] | None = None
        self._last_reached_location: str | None = None
        # [优化改动-结束]

        # 向 RobotAgent 发布导航命令
        self.command_pub = self.create_publisher(
            String,
            "/agent/command",
            10,
        )

        # 订阅 RobotAgent 发布的任务结果
        self.result_sub = self.create_subscription(
            String,
            "/agent/task_result",
            self._on_result,
            10,
        )

        # [优化改动-开始] 订阅 /amcl_pose 获取机器人实时定位
        self.pose_sub = self.create_subscription(
            PoseWithCovarianceStamped,
            "/amcl_pose",
            self._on_pose,
            10,
        )
        # [优化改动-结束]

    # [优化改动-开始] AMCL 位姿回调与状态查询方法
    def _on_pose(self, msg: PoseWithCovarianceStamped) -> None:
        pose = msg.pose.pose
        self._latest_pose = {
            "x": round(float(pose.position.x), 3),
            "y": round(float(pose.position.y), 3),
            "qz": round(float(pose.orientation.z), 3),
            "qw": round(float(pose.orientation.w), 3),
        }

    def get_robot_status(self) -> dict[str, Any]:
        """收集当前机器人定位与连接状态，供状态查询技能与重规划使用。"""
        rclpy.spin_once(self, timeout_sec=0.05)
        return {
            "robot_agent_connected": self.count_subscribers("/agent/command") > 0,
            "last_reached_location": self._last_reached_location,
            "amcl_pose": self._latest_pose,
        }
    # [优化改动-结束]

    def _on_result(self, msg: String) -> None:
        """接收并筛选当前任务的执行结果。"""

        # 把收到的 JSON 字符串转换为 Python 对象
        try:
            data = json.loads(msg.data)
        except json.JSONDecodeError:
            self.get_logger().warning("收到无法解析的任务结果")
            return

        # 确保收到的是字典
        if not isinstance(data, dict):
            return

        # 当前没有等待中的导航任务，直接忽略
        if self._pending_task_id is None:
            return

        # 只接受当前任务编号对应的结果
        if data.get("task_id") != self._pending_task_id:
            return

        # 保存当前任务的结果
        self._last_result = data

    # [优化改动-开始] 新增返回结构化 StepExecutionResult 的导航方法，向 Replan 暴露 error_code 与失败原因
    def navigate_to_detailed(
        self,
        target: str,
        timeout_sec: float = 180.0,
    ) -> StepExecutionResult:
        """发送导航指令并返回结构化执行结果。"""

        # 防止同时启动两个导航任务
        if self._pending_task_id is not None:
            raise RuntimeError("已有导航任务正在等待结果")

        # 给这次导航创建唯一编号
        task_id = uuid.uuid4().hex

        self._pending_task_id = task_id
        self._last_result = None
        start = time.monotonic()

        try:
            # 等待 RobotAgent 的命令订阅者出现
            ready_deadline = time.monotonic() + 10.0

            while self.count_subscribers("/agent/command") == 0:
                if time.monotonic() >= ready_deadline:
                    return StepExecutionResult(
                        success=False,
                        message="RobotAgent 尚未连接",
                        error_code=1005,
                        duration_s=round(time.monotonic() - start, 3),
                    )

                rclpy.spin_once(self, timeout_sec=0.1)

            # 构造与 W1 一致的命令格式
            payload = {
                "command": f"go to {target}",
                "task_id": task_id,
            }

            # 把字典编码成 JSON 字符串
            msg = String()
            msg.data = json.dumps(payload, ensure_ascii=False)

            # 真正发布 ROS2 导航命令
            self.command_pub.publish(msg)

            self.get_logger().info(
                f"已发送导航命令：{target}，task_id={task_id}"
            )

            # 等待导航最终结果，最多 timeout_sec 秒
            deadline = time.monotonic() + timeout_sec

            while self._last_result is None:
                remaining = deadline - time.monotonic()

                if remaining <= 0:
                    return StepExecutionResult(
                        success=False,
                        message=f"导航到 {target} 超时，未收到最终结果",
                        error_code=1006,
                        duration_s=round(time.monotonic() - start, 3),
                    )

                # 处理 ROS2 订阅回调
                rclpy.spin_once(
                    self,
                    timeout_sec=min(0.5, remaining),
                )

            # 已收到与当前 task_id 匹配的结果
            result = self._last_result

            # 只有明确返回 True，才判定导航成功
            if result.get("success") is True:
                self._last_reached_location = target
                return StepExecutionResult(
                    success=True,
                    message=str(result.get("message", "navigation succeeded")),
                    error_code=int(result.get("error_code", 0)),
                    duration_s=float(
                        result.get("duration_s", round(time.monotonic() - start, 3))
                    ),
                    data=result,
                )

            # 保存具体失败原因，交给 TaskExecutor 处理
            reason = result.get("message", "未知原因")
            return StepExecutionResult(
                success=False,
                message=f"导航到 {target} 失败：{reason}",
                error_code=int(result.get("error_code", 1)),
                duration_s=float(
                    result.get("duration_s", round(time.monotonic() - start, 3))
                ),
                data=result,
            )

        finally:
            # 无论成功、失败或超时，都清理本次等待记录
            self._pending_task_id = None
            self._last_result = None
    # [优化改动-结束]

    def navigate_to(
        self,
        target: str,
        timeout_sec: float = 180.0,
    ) -> bool:
        """发送导航指令，并等待机器人返回最终结果。"""
        # [优化改动] 复用 navigate_to_detailed，保持原有 bool 返回值与异常行为不变
        result = self.navigate_to_detailed(target, timeout_sec=timeout_sec)
        if result.success:
            return True
        if result.error_code == 1006:
            raise TimeoutError(result.message)
        raise RuntimeError(result.message)

    # [优化改动-开始] 新增支持三类技能并返回 StepExecutionResult 的步骤执行方法
    def execute_step_detailed(self, step: TaskStep) -> StepExecutionResult:
        """根据步骤类型执行导航、等待或状态查询，返回结构化结果。"""
        if isinstance(step, NavigateStep):      #instance(对象，类型)
            return self.navigate_to_detailed(step.target)

        if isinstance(step, WaitStep):
            start = time.monotonic()
            time.sleep(step.duration_s)
            return StepExecutionResult(
                success=True,
                message=f"waited {step.duration_s}s",
                duration_s=round(time.monotonic() - start, 3),
            )

        if isinstance(step, GetStatusStep):
            status = self.get_robot_status()
            return StepExecutionResult(
                success=True,
                message="robot status retrieved",
                data=status,
            )

        raise TypeError(f"不支持的任务步骤类型：{type(step)}")
    # [优化改动-结束]

    def execute_step(self, step: TaskStep) -> bool:
        """根据步骤类型执行导航或等待动作。"""

        if isinstance(step, NavigateStep):      #instance(对象，类型)
            return self.navigate_to(step.target)

        if isinstance(step, WaitStep):
            time.sleep(step.duration_s)
            return True

        # [优化改动] 支持 GetStatusStep
        if isinstance(step, GetStatusStep):
            self.get_robot_status()
            return True

        raise TypeError(f"不支持的任务步骤类型：{type(step)}")