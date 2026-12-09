
"""测试 DeepSeek TaskPlanner 的计划生成和错误处理。"""

import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from robot_agent.agent.plan_validator import PlanValidationError
from robot_agent.agent.task_plan import NavigateStep, TaskPlan, WaitStep
from robot_agent.llm.task_planner import TaskPlanner


def make_message(
    raw_arguments: str,
    name: str = "submit_task_plan",
):
    """构造模拟的 DeepSeek 工具调用消息。"""

    # 模拟一个工具调用对象
    tool_call = SimpleNamespace(
        function=SimpleNamespace(
            name=name,
            arguments=raw_arguments,
        )
    )

    # 模拟 DeepSeek 返回的消息对象
    return SimpleNamespace(
        content=None,
        tool_calls=[tool_call],
    )

@pytest.fixture
def planner(monkeypatch) -> TaskPlanner:
    """创建测试规划器，不使用真实 API Key。"""

    # 临时设置一个测试专用的假密钥
    monkeypatch.setenv(
        "DEEPSEEK_API_KEY",
        "dummy-key-for-unit-tests"
    )

    return TaskPlanner()


def set_fake_reply(monkeypatch, planner, message):
    """让规划器返回指定的假消息，而不请求 DeepSeek。"""

    # 用我们自己编写的函数代替真实请求
    def fake_request_plan(user_command: str):
        return message

    monkeypatch.setattr(
        planner,
        "request_plan",
        fake_request_plan
    )
def test_generate_valid_plan(planner, monkeypatch):
    """测试 DeepSeek 提交合法三步计划的情况。"""

    # 模拟 DeepSeek 生成的任务数据
    plan_data = {
        "steps": [
            {
                "action": "navigate_to_location",
                "target": "kitchen",
            },
            {
                "action": "wait",
                "duration_s": 3,
            },
            {
                "action": "navigate_to_location",
                "target": "room",
            },
        ]
    }

    # 把字典转换为模拟的 JSON 参数字符串
    raw_arguments = json.dumps(plan_data)

    # 构造假回复
    message = make_message(raw_arguments)

    # 使用假回复代替真实 DeepSeek 请求
    set_fake_reply(monkeypatch, planner, message)

    # 调用我们真正需要测试的方法
    plan = planner.generate_plan(
        "先去厨房，等待3秒，然后去房间"
    )

    # 验证返回的是 TaskPlan 实例
    assert isinstance(plan, TaskPlan)

    # 验证任务一共有三个步骤
    assert len(plan.steps) == 3

    # 验证每个步骤的具体类型
    assert isinstance(plan.steps[0], NavigateStep)
    assert isinstance(plan.steps[1], WaitStep)
    assert isinstance(plan.steps[2], NavigateStep)

    # 验证等待时间
    assert plan.steps[1].duration_s == 3
def test_no_tool_call(planner, monkeypatch):
    """测试 DeepSeek 没有提交任务计划。"""

    message = SimpleNamespace(
        content="无法规划这条指令",
        tool_calls=None,
    )

    set_fake_reply(monkeypatch, planner, message)

    with pytest.raises(ValueError, match="未提交任务计划"):
        planner.generate_plan("去一个未知地点")


def test_multiple_tool_calls(planner, monkeypatch):
    """测试 DeepSeek 一次提交多个工具调用。"""

    message = make_message(
        '{"steps": [{"action": "wait", "duration_s": 3}]}'
    )

    # 故意模拟两个工具调用
    message.tool_calls.append(message.tool_calls[0])

    set_fake_reply(monkeypatch, planner, message)

    with pytest.raises(ValueError, match="只能提交一份"):
        planner.generate_plan("等待3秒")


def test_wrong_tool_name(planner, monkeypatch):
    """测试 DeepSeek 返回了错误的工具名称。"""

    message = make_message(
        '{"steps": [{"action": "wait", "duration_s": 3}]}',
        name="unknown_tool",
    )

    set_fake_reply(monkeypatch, planner, message)

    with pytest.raises(ValueError, match="未知规划工具"):
        planner.generate_plan("等待3秒")


def test_invalid_json(planner, monkeypatch):
    """测试工具参数不是合法 JSON。"""

    message = make_message("{invalid json")

    set_fake_reply(monkeypatch, planner, message)

    with pytest.raises(json.JSONDecodeError):
        planner.generate_plan("等待3秒")


def test_unknown_location(planner, monkeypatch):
    """测试计划中存在不允许的导航地点。"""

    plan_data = {
        "steps": [
            {
                "action": "navigate_to_location",
                "target": "mars",
            }
        ]
    }

    message = make_message(json.dumps(plan_data))

    set_fake_reply(monkeypatch, planner, message)

    with pytest.raises(PlanValidationError, match="mars"):
        planner.generate_plan("去火星")


def test_invalid_wait_duration(planner, monkeypatch):
    """测试等待时间不符合 TaskPlan 的规则。"""

    plan_data = {
        "steps": [
            {
                "action": "wait",
                "duration_s": -3,
            }
        ]
    }

    message = make_message(json.dumps(plan_data))

    set_fake_reply(monkeypatch, planner, message)

    with pytest.raises(ValidationError):
        planner.generate_plan("等待负3秒")

