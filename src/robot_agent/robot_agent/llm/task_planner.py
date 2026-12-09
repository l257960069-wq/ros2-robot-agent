"""定义 DeepSeek 多步骤任务规划所需的工具。"""

from robot_agent.agent.task_plan import TaskPlan
import os
import json
from openai import OpenAI,OpenAIError
from pydantic import ValidationError
from robot_agent.agent.task_plan import TaskPlan
from robot_agent.agent.plan_validator import PlanValidator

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

    def __init__(self) -> None:
        """初始化 DeepSeek 客户端和任务验证器。"""

        self.client = OpenAI(
            api_key=os.environ["DEEPSEEK_API_KEY"],
            base_url="https://api.deepseek.com",
            timeout=30.0,
        )

        self.validator = PlanValidator()

    def request_plan(self, user_command: str):
        """向 DeepSeek 请求任务计划，返回原始回复消息。"""

        # 检查用户指令是否为空
        if not user_command.strip():
            raise ValueError("用户指令不能为空")

        # 读取机器人当前允许导航的地点
        allowed = ", ".join(
            sorted(self.validator.allowed_locations)
        )

        # 构造发送给 DeepSeek 的消息
        messages = [
            {
                "role": "system",
                "content": (
                    "你是机器人多步骤任务规划器。"
                    "你只负责生成计划，不执行任何动作。"
                    "允许的动作只有 navigate_to_location 和 wait。"
                    f"允许导航的地点只有：{allowed}。"
                    "每份计划只能包含1到5个步骤。"
                    "能规划时使用 submit_task_plan 工具提交计划。"
                    "如果指令不明确或无法规划，请用文字说明原因，"
                    "不要编造步骤。"
                ),
            },
            {
                "role": "user",
                "content": user_command,
            },
        ]

        # 向 DeepSeek 发送请求
        response = self.client.chat.completions.create(
            model="deepseek-flash",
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


    def generate_plan(self, user_command: str) -> TaskPlan:
        """调用 DeepSeek 并返回经过验证的任务计划。"""

        # 1. 复用已经写好的方法，请求 DeepSeek
        message = self.request_plan(user_command)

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