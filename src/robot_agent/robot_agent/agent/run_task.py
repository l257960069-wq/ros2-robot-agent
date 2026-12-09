"""连接 DeepSeek 任务规划器、状态机和 ROS2 执行节点。"""

import rclpy
from openai import OpenAIError
from pydantic import ValidationError

from robot_agent.llm.task_planner import TaskPlanner
from robot_agent.agent.task_executor import TaskExecutor
from robot_agent.agent.ros_bridge import RosBridge


def main() -> None:
    """运行多步骤机器人任务执行程序。"""

    # 1. 创建 DeepSeek 任务规划器
    planner = TaskPlanner()

    # 2. 创建任务状态机
    executor = TaskExecutor()

    # 3. 初始化 ROS2
    rclpy.init()

    # 先设置为 None，防止节点创建失败时无法清理
    bridge: RosBridge | None = None

    try:
        # 4. 创建 ROS2 通信节点
        bridge = RosBridge()

        print("多步骤机器人任务执行程序已启动。")

        # 5. 持续接收用户输入
        while True:

            try:
                user_command = input(
                    "\n请输入机器人任务（输入退出结束）："
                ).strip()

            except (KeyboardInterrupt, EOFError):
                print("\n结束输入。")
                break

            # 用户主动退出
            if user_command.lower() in {"退出", "exit", "quit"}:
                break

            # 忽略空输入
            if not user_command:
                continue

            # 6. 使用 DeepSeek 生成任务计划
            try:
                plan = planner.generate_plan(user_command)

            except (ValueError, ValidationError, OpenAIError) as exc:
                print(f"任务规划失败：{exc}")
                continue

            # 7. 显示生成的步骤
            print("\nDeepSeek 生成的任务计划：")

            for index, step in enumerate(plan.steps, start=1):
                print(f"第 {index} 步：{step.model_dump()}")

            # 8. 把计划和 ROS2 执行方法传给状态机
            print("\n开始执行任务...")

            success = executor.execute(
                plan,
                bridge.execute_step,
            )

            # 9. 输出整个任务的最终结果
            print(f"\n任务是否成功：{success}")
            print(f"最终状态：{executor.state.value}")
            print(
                f"已完成步骤："
                f"{executor.completed_steps}/{len(plan.steps)}"
            )

            if not success:
                print(f"失败步骤：{executor.current_step_index}")
                print(f"失败原因：{executor.error_message}")

    finally:
        # 10. 退出程序时清理 ROS2 资源
        if bridge is not None:
            bridge.destroy_node()

        if rclpy.ok():
            rclpy.shutdown()

        print("程序已退出。")


if __name__ == "__main__":
    main()