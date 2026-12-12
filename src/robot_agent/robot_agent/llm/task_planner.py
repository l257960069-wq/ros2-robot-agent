"""定义 DeepSeek 多步骤任务规划所需的工具。"""

from robot_agent.agent.task_plan import TaskPlan, TaskStep  # [优化改动] 补充导入 TaskStep 供重规划接口使用
import os
import json
from typing import Any  # [优化改动] 补充类型标注
from openai import OpenAI,OpenAIError
from pydantic import ValidationError
from robot_agent.agent.plan_validator import PlanValidator
# [优化改动] 引入语义地图 Prompt 格式化函数，将地点描述注入系统提示词
from robot_agent.config.semantic_map import format_locations_for_prompt

def build_plan_tool() -> dict:
    """生成提交任务计划的 DeepSeek 工具定义。"""

    return {
        "type": "function",
        "function": {
            "name": "submit_task_plan",
            "description": (
                "Generate an ordered robot task plan. "
                "Do not execute any actions."
            ),
            "parameters": TaskPlan.model_json_schema(),
            #根据你已经定义好的 TaskPlan 模型，自动生成一个描述数据结构的 JSON Schema 字典
        },
    }


class TaskPlanner:
    """调用 DeepSeek，把自然语言转换为机器人任务计划。"""

    def __init__(self, model: str | None = None) -> None:
        """初始化 DeepSeek 客户端和任务验证器。"""

        # [优化改动] 支持通过 DEEPSEEK_MODEL / DEEPSEEK_BASE_URL 环境变量配置模型与接口地址
        self.model = model or os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
        self.client = OpenAI(
            api_key=os.environ["DEEPSEEK_API_KEY"],
            base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            timeout=30.0,
        )

        self.validator = PlanValidator()

    # [优化改动-开始] 抽离系统提示词构建方法，注入 semantic_map.yaml 地点描述并加入 get_robot_status 动作说明
    def _build_system_prompt(self) -> str:
        # 读取机器人当前允许导航的地点
        allowed = ", ".join(
            sorted(self.validator.allowed_locations)
        )
        try:
            semantic_desc = format_locations_for_prompt()
        except FileNotFoundError:
            semantic_desc = allowed

        return (
            "你是机器人多步骤任务规划器。"
            "你只负责生成计划，不执行任何动作。"
            "允许的动作只有 navigate_to_location、wait 和 get_robot_status。"
            f"允许导航的地点只有：{allowed}。"
            f"语义地图参考：\n{semantic_desc}\n"
            "每份计划只能包含1到5个步骤。"
            "能规划时使用 submit_task_plan 工具提交计划。"
            "如果指令不明确或无法规划，请用文字说明原因，"
            "不要编造步骤。"
        )
    # [优化改动-结束]

    def request_plan(self, user_command: str):
        """向 DeepSeek 请求任务计划，返回原始回复消息。"""

        # 检查用户指令是否为空
        if not user_command.strip():
            raise ValueError("用户指令不能为空")

        # 构造发送给 DeepSeek 的消息
        messages = [
            {
                "role": "system",
                "content": self._build_system_prompt(),  # [优化改动] 复用统一系统提示词
            },
            {
                "role": "user",
                "content": user_command,
            },
        ]

        # 向 DeepSeek 发送请求
        response = self.client.chat.completions.create(
            model=self.model,  # [优化改动] 使用可配置模型名称，替代硬编码的 "deepseek-flash"
            messages=messages,
            tools=[build_plan_tool()],
            tool_choice="auto",
            extra_body={
                "thinking": {
                    "type": "disabled"
                }
            },
        )

        # 返回 DeepSeek 生成的消息对象
        return response.choices[0].message

    # [优化改动-开始] 新增失败重规划请求方法 request_replan()，将已完成步骤、失败原因与机器人状态回传给大模型
    def request_replan(
        self,
        user_command: str,
        completed_steps: list[dict[str, Any]],
        failed_step: dict[str, Any],
        failure_reason: str,
        robot_status: dict[str, Any] | None = None,
    ):
        """在执行失败后，将执行反馈回灌给 DeepSeek 请求重规划。"""
        feedback_payload = {
            "original_goal": user_command,
            "completed_steps": completed_steps,
            "failed_step": failed_step,
            "failure_reason": failure_reason,
            "robot_status": robot_status or {},
        }
        messages = [
            {
                "role": "system",
                "content": (
                    self._build_system_prompt()
                    + "\n当前处于失败重规划（Replan）模式：请结合已完成步骤与失败原因，"
                    "避免重复提交已失败的不可达目标，生成剩余可执行替代计划；"
                    "如果确实无法继续完成，请直接用文字说明原因，不要调用工具。"
                ),
            },
            {
                "role": "user",
                "content": (
                    "上一轮任务执行中断，请根据以下结构化反馈重新规划：\n"
                    + json.dumps(feedback_payload, ensure_ascii=False, indent=2)
                ),
            },
        ]
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=[build_plan_tool()],
            tool_choice="auto",
            extra_body={"thinking": {"type": "disabled"}},
        )
        return response.choices[0].message

    def _parse_and_validate_message(self, message) -> TaskPlan:
        """解析工具调用并经 PlanValidator 校验（供初始规划与重规划共用）。"""
        # 2. 检查模型是否调用了工具
        if not message.tool_calls:
            raise ValueError(
                f"DeepSeek 未提交任务计划：{message.content}"
            )

        # 3. 本阶段每次只接受一个工具调用
        if len(message.tool_calls) != 1:
            raise ValueError("每次只能提交一份任务计划")

        # 4. 取得唯一的工具调用对象
        tool_call = message.tool_calls[0]

        # 5. 检查工具名称是否正确
        if tool_call.function.name != "submit_task_plan":
            raise ValueError(
                f"未知规划工具：{tool_call.function.name}"
            )

        # 6. 获取 JSON 格式的字符串
        raw_arguments = tool_call.function.arguments

        # 7. 将 JSON 字符串转换为 Python 数据
        arguments = json.loads(raw_arguments)

        # 8. 验证数据，生成 TaskPlan 对象
        plan = self.validator.validate(arguments)

        # 9. 返回验证通过的任务计划
        return plan
    # [优化改动-结束]

    def generate_plan(self, user_command: str) -> TaskPlan:
        """调用 DeepSeek 并返回经过验证的任务计划。"""

        # 1. 复用已经写好的方法，请求 DeepSeek
        message = self.request_plan(user_command)
        # [优化改动] 复用统一的解析与校验逻辑
        return self._parse_and_validate_message(message)

    # [优化改动-开始] 新增 replan() 对外接口，返回经过 PlanValidator 校验的替代任务计划
    def replan(
        self,
        user_command: str,
        completed_steps: list[TaskStep],
        failed_step: TaskStep,
        failure_reason: str,
        robot_status: dict[str, Any] | None = None,
    ) -> TaskPlan:
        """根据执行失败反馈生成经过验证的替代任务计划。"""
        message = self.request_replan(
            user_command=user_command,
            completed_steps=[step.model_dump() for step in completed_steps],
            failed_step=failed_step.model_dump(),
            failure_reason=failure_reason,
            robot_status=robot_status,
        )
        return self._parse_and_validate_message(message)
    # [优化改动-结束]

def main() -> None:
    """从终端接收自然语言指令，生成并显示任务计划。"""

    # 1. 检查 API Key 是否存在
    if not os.environ.get("DEEPSEEK_API_KEY"):
        print("错误：没有设置 DEEPSEEK_API_KEY")
        return

    # 2. 创建任务规划器实例
    planner = TaskPlanner()

    # 3. 不断接收用户输入
    while True:
        user_command = input(
            "请输入机器人任务（输入退出结束）："
        ).strip()

        # 4. 判断用户是否想退出
        if user_command in {"退出", "exit", "quit"}:
            print("已退出任务规划器")
            break
            #跳出循环
        # 5. 跳过空指令
        if not user_command:
            continue
            #结束本轮循环，开启下一轮
        # 6. 调用 TaskPlanner 生成并验证计划
        try:
            plan = planner.generate_plan(user_command)

        except (ValueError, ValidationError, OpenAIError) as exc:
            print(f"任务规划失败：{exc}")
            continue

        # 7. 显示验证通过的任务计划
        print("\n生成的任务计划：")

        for index, step in enumerate(plan.steps, start=1):
            print(f"第{index}步：{step.model_dump()}")

    


# 8. 只有直接运行这个模块时，才执行 main(),导入时不会调用main:__name__
if __name__ == "__main__":
    main()