"""Offline tests for semantic map, multi-step executor, closed-loop replan, and trace logger."""

import json
from types import SimpleNamespace

import pytest

from robot_agent.agent.plan_validator import PlanValidator
from robot_agent.agent.task_executor import (
    ExecutionState,
    StepExecutionResult,
    TaskExecutor,
)
from robot_agent.agent.task_plan import (
    GetStatusStep,
    NavigateStep,
    TaskPlan,
    WaitStep,
)
from robot_agent.agent.trace_logger import TraceLogger
from robot_agent.config.semantic_map import (
    get_llm_allowed_locations,
    load_semantic_map,
)
from robot_agent.llm.task_planner import TaskPlanner


def test_semantic_map_filters_fault_injection_targets():
    """Verify semantic_map.yaml exposes all poses to Nav2 but hides test faults from LLM."""
    full_map = load_semantic_map()
    assert {"kitchen", "room", "blocked", "unreachable"}.issubset(full_map.keys())

    llm_allowed = set(get_llm_allowed_locations())
    assert llm_allowed == {"kitchen", "room"}
    assert "blocked" not in llm_allowed
    assert "unreachable" not in llm_allowed


def test_get_robot_status_step_validation():
    """Verify 3-skill multi-step plan including get_robot_status passes validation."""
    validator = PlanValidator(allowed_locations={"kitchen", "room"})
    plan = validator.validate({
        "steps": [
            {"action": "get_robot_status"},
            {"action": "navigate_to_location", "target": "kitchen"},
            {"action": "wait", "duration_s": 2},
        ]
    })

    assert isinstance(plan.steps[0], GetStatusStep)
    assert isinstance(plan.steps[1], NavigateStep)
    assert isinstance(plan.steps[2], WaitStep)


def test_executor_closed_loop_replan_recovers_and_logs_trace(tmp_path):
    """When step 2 fails, executor calls replan_handler and succeeds on revised plan."""
    initial_plan = TaskPlan.model_validate({
        "steps": [
            {"action": "get_robot_status"},
            {"action": "navigate_to_location", "target": "kitchen"},
        ]
    })
    revised_plan = TaskPlan.model_validate({
        "steps": [
            {"action": "navigate_to_location", "target": "room"},
            {"action": "wait", "duration_s": 1},
        ]
    })

    def fake_step_handler(step):
        if isinstance(step, NavigateStep) and step.target == "kitchen":
            return StepExecutionResult(
                success=False,
                message="Nav2 aborted: goal blocked (code 208)",
                error_code=208,
            )
        return StepExecutionResult(success=True, message="ok")

    replan_calls = []

    def fake_replan(user_command, completed_steps, failed_step, failure_reason):
        replan_calls.append((user_command, len(completed_steps), failed_step.action, failure_reason))
        return revised_plan

    trace_path = tmp_path / "traces.jsonl"
    logger = TraceLogger(trace_path)
    executor = TaskExecutor()

    ok = executor.execute_with_replan(
        user_command="先查状态再去厨房，去不了就回房间等1秒",
        initial_plan=initial_plan,
        step_handler=fake_step_handler,
        replan_handler=fake_replan,
        max_replan_attempts=2,
        trace_logger=logger,
    )

    assert ok is True
    assert executor.state == ExecutionState.SUCCEEDED
    assert executor.replan_attempts == 1
    assert executor.completed_steps == 3
    assert len(replan_calls) == 1
    assert "208" in replan_calls[0][3]

    # Verify JSONL trace record
    lines = trace_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["final_state"] == "succeeded"
    assert record["replan_attempts"] == 1
    assert len(record["steps"]) == 4


def test_executor_replan_circuit_breaker():
    """Executor must stop after max_replan_attempts instead of looping infinitely."""
    plan = TaskPlan.model_validate({
        "steps": [{"action": "navigate_to_location", "target": "kitchen"}]
    })

    def always_fail(_step):
        return StepExecutionResult(success=False, message="blocked", error_code=208)

    replan_count = 0

    def always_replan(_cmd, _completed, _failed, _reason):
        nonlocal replan_count
        replan_count += 1
        return plan

    executor = TaskExecutor()
    ok = executor.execute_with_replan(
        user_command="去厨房",
        initial_plan=plan,
        step_handler=always_fail,
        replan_handler=always_replan,
        max_replan_attempts=2,
    )

    assert ok is False
    assert executor.state == ExecutionState.FAILED
    assert replan_count == 2
    assert executor.replan_attempts == 2


def test_executor_cancel_mid_plan():
    """Requesting cancel during step 1 prevents step 2 from starting."""
    plan = TaskPlan.model_validate({
        "steps": [
            {"action": "wait", "duration_s": 1},
            {"action": "navigate_to_location", "target": "room"},
        ]
    })
    executor = TaskExecutor()
    executed = []

    def handler(step):
        executed.append(step.action)
        assert executor.request_cancel() is True
        return True

    ok = executor.execute(plan, handler)
    assert ok is False
    assert executor.state == ExecutionState.CANCELLED
    assert executed == ["wait"]


def test_task_planner_replan_returns_validated_plan(monkeypatch):
    """TaskPlanner.replan() parses and validates a revised plan from mocked LLM output."""
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy-key")
    planner = TaskPlanner()

    revised_payload = {
        "steps": [
            {"action": "navigate_to_location", "target": "room"},
        ]
    }
    fake_msg = SimpleNamespace(
        content=None,
        tool_calls=[
            SimpleNamespace(
                function=SimpleNamespace(
                    name="submit_task_plan",
                    arguments=json.dumps(revised_payload),
                )
            )
        ],
    )
    monkeypatch.setattr(planner, "request_replan", lambda **_kwargs: fake_msg)

    new_plan = planner.replan(
        user_command="去厨房，去不了就回房间",
        completed_steps=[GetStatusStep(action="get_robot_status")],
        failed_step=NavigateStep(action="navigate_to_location", target="kitchen"),
        failure_reason="Nav2 aborted: error_code=208",
        robot_status={"amcl_pose": {"x": 0.1, "y": 0.2}},
    )

    assert isinstance(new_plan, TaskPlan)
    assert len(new_plan.steps) == 1
    assert isinstance(new_plan.steps[0], NavigateStep)
    assert new_plan.steps[0].target == "room"
