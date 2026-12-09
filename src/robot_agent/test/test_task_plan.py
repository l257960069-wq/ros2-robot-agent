
"""测试任务计划的数据结构和完整验证规则。"""

from typing import Any

import pytest
from pydantic import ValidationError

from robot_agent.agent.plan_validator import (
    PlanValidationError,
    PlanValidator,
)
from robot_agent.agent.task_plan import (
    NavigateStep,
    TaskPlan,
    WaitStep,
)


# 为测试自动创建一个地点验证器
@pytest.fixture
def validator() -> PlanValidator:
    return PlanValidator(
        allowed_locations={"kitchen", "room"}
    )


# 创建标准的三步骤任务计划
def make_three_step_plan() -> dict[str, Any]:
    return {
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


# 测试1：正常的三步骤任务
def test_valid_three_step_plan(validator):
    plan = validator.validate(make_three_step_plan())

    assert len(plan.steps) == 3
    assert isinstance(plan.steps[0], NavigateStep)
    assert isinstance(plan.steps[1], WaitStep)
    assert isinstance(plan.steps[2], NavigateStep)


# 测试2：允许单个导航步骤
def test_single_navigation():
    plan = TaskPlan.model_validate({
        "steps": [
            {
                "action": "navigate_to_location",
                "target": "kitchen",
            }
        ]
    })

    assert len(plan.steps) == 1


# 测试3：允许单个等待步骤
def test_single_wait():
    plan = TaskPlan.model_validate({
        "steps": [
            {
                "action": "wait",
                "duration_s": 3,
            }
        ]
    })

    assert plan.steps[0].duration_s == 3


# 测试4：允许五个步骤
def test_five_steps():
    plan = TaskPlan.model_validate({
        "steps": [
            {"action": "wait", "duration_s": 1}
            for _ in range(5)
        ]
    })

    assert len(plan.steps) == 5


# 测试5：不允许空计划
def test_empty_plan():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({"steps": []})


# 测试6：不允许超过五个步骤
def test_too_many_steps():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({
            "steps": [
                {"action": "wait", "duration_s": 1}
                for _ in range(6)
            ]
        })


# 测试7：不允许未知动作
def test_unknown_action():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({
            "steps": [
                {"action": "fly", "target": "kitchen"}
            ]
        })


# 测试8：导航步骤必须有 target
def test_missing_target():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({
            "steps": [
                {"action": "navigate_to_location"}
            ]
        })


# 测试9：导航步骤不能包含额外参数
def test_extra_step_parameter():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({
            "steps": [
                {
                    "action": "navigate_to_location",
                    "target": "kitchen",
                    "speed": 100,
                }
            ]
        })


# 测试10：TaskPlan 不能包含额外字段
def test_extra_plan_parameter():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({
            "steps": [
                {"action": "wait", "duration_s": 3}
            ],
            "priority": "high",
        })


# 测试11：不允许空白导航目标
def test_blank_target():
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({
            "steps": [
                {
                    "action": "navigate_to_location",
                    "target": "   ",
                }
            ]
        })


# 测试12：检查多种非法等待时间
@pytest.mark.parametrize(
    "duration_s",
    [
        0,
        -1,
        float("nan"),
        float("inf"),
        True,
        "3",
    ],
)
def test_invalid_wait_duration(duration_s):
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({
            "steps": [
                {
                    "action": "wait",
                    "duration_s": duration_s,
                }
            ]
        })


# 测试13：拒绝未知地点
def test_unknown_location(validator):
    with pytest.raises(
        PlanValidationError,
        match="mars",
    ):
        validator.validate({
            "steps": [
                {
                    "action": "navigate_to_location",
                    "target": "mars",
                }
            ]
        })


# 测试14：能够报告计划中的所有非法地点
def test_multiple_unknown_locations(validator):
    bad_plan = {
        "steps": [
            {
                "action": "navigate_to_location",
                "target": "mars",
            },
            {
                "action": "wait",
                "duration_s": 3,
            },
            {
                "action": "navigate_to_location",
                "target": "jupiter",
            },
        ]
    }

    with pytest.raises(PlanValidationError) as exc_info:
        validator.validate(bad_plan)

    assert "mars" in str(exc_info.value)
    assert "jupiter" in str(exc_info.value)


# 测试15：能够接收已经创建的 TaskPlan 对象
def test_existing_task_plan(validator):
    plan = TaskPlan.model_validate(
        make_three_step_plan()
    )

    result = validator.validate(plan)

    assert result is plan


# 测试16：默认读取 locations.yaml
def test_locations_yaml():
    validator = PlanValidator()

    assert validator.allowed_locations == {
        "kitchen",
        "room",
    }
