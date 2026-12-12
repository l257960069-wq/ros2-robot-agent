
"""定义机器人多步骤任务执行器及其运行状态。"""

from enum import Enum   #枚举类型
from collections.abc import Callable   #描述函数类型，必须是可执行的函数
# [优化改动-开始] 新增结构化步骤结果、耗时统计、唯一 task_id 与 JSONL Trace 日志依赖
from dataclasses import dataclass, field
import time
from typing import Any
import uuid
from robot_agent.agent.trace_logger import TraceLogger
# [优化改动-结束]
from robot_agent.agent.task_plan import TaskPlan,TaskStep

#枚举类型：定义执行器有哪些状态
class ExecutionState(str, Enum):
    """表示多步骤任务执行器的当前状态。"""

    IDLE = "idle"   #任务尚未开始
    RUNNING = "running"
    REPLANNING = "replanning"  # [优化改动] 新增重规划中状态
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED="cancelled"


# [优化改动-开始] 定义单个步骤的结构化执行结果，支持传递 error_code、耗时与附加状态数据
@dataclass
class StepExecutionResult:
    """单个技能步骤的结构化执行结果。"""

    success: bool
    message: str = ""
    error_code: int = 0
    duration_s: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)


ReplanHandler = Callable[[str, list[TaskStep], TaskStep, str], TaskPlan]


def _normalize_step_result(
    raw: bool | StepExecutionResult,
    step: TaskStep,
    elapsed_s: float,
) -> StepExecutionResult:
    """将旧版 bool 返回值与新版 StepExecutionResult 统一封装，保持向后兼容。"""
    if isinstance(raw, StepExecutionResult):
        if raw.duration_s <= 0:
            raw.duration_s = round(elapsed_s, 3)
        return raw
    if raw is True:
        return StepExecutionResult(
            success=True,
            message=f"{step.action} succeeded",
            duration_s=round(elapsed_s, 3),
        )
    return StepExecutionResult(
        success=False,
        message=f"执行失败：{step.action}",
        error_code=1,
        duration_s=round(elapsed_s, 3),
    )
# [优化改动-结束]

#状态机：决定什么时候进入某个状态，以及什么条件下切换状态
class TaskExecutor:
    """负责按顺序执行 TaskPlan 中的多个步骤。"""

    def __init__(self) -> None:
        """初始化执行器的状态与执行进度。"""

        # 刚创建执行器时，任务尚未开始
        self.state = ExecutionState.IDLE
        # 当前正在执行的步骤序号
        # None 表示尚未开始执行任何步骤
        self.current_step_index: int | None = None
        # 已经成功完成的步骤数量
        self.completed_steps = 0
        # 当前保存的任务计划
        self.plan: TaskPlan | None = None
        # 保存执行失败时的原因
        self.error_message: str | None = None
        # [优化改动-开始] 新增重规划次数计数与步骤执行历史（用于 Trace 日志与可观测性）
        self.replan_attempts = 0
        self.step_history: list[dict[str, Any]] = []
        # [优化改动-结束]
        # 记录是否有人请求取消当前任务
        self._cancel_requested = False

    def request_cancel(self) -> bool:
        """请求取消当前正在运行的任务。"""

        # 只有运行中的任务才允许请求取消
        if self.state not in {ExecutionState.RUNNING, ExecutionState.REPLANNING}:  # [优化改动] 允许在重规划阶段响应取消请求
            return False

        # 设置取消标志
        self._cancel_requested = True

        # 表示取消请求已被接受
        return True
    def execute(
        self,
        plan: TaskPlan,
        step_handler: Callable[[TaskStep], bool | StepExecutionResult], #Callable是类型注解中使用的类型（不参与实际运算），内层 [TaskStep]：函数的参数类型列表。后面的 bool：函数的返回值类型。外层 [...]：将参数类型和返回值类型组合起来。
    ) -> bool:
        """按顺序执行任务计划，并记录状态、进度和失败原因。"""

        # [优化改动] 复用 execute_with_replan（关闭重规划），保持原 execute() 行为完全兼容
        return self.execute_with_replan(
            user_command="",
            initial_plan=plan,
            step_handler=step_handler,
            replan_handler=None,
            max_replan_attempts=0,
            trace_logger=None,
        )

    # [优化改动-开始] 新增闭环重规划执行方法：Plan -> Execute -> Observe -> Replan（含熔断上限与 JSONL Trace 记录）
    def execute_with_replan(
        self,
        user_command: str,
        initial_plan: TaskPlan,
        step_handler: Callable[[TaskStep], bool | StepExecutionResult],
        replan_handler: ReplanHandler | None = None,
        max_replan_attempts: int = 2,
        trace_logger: TraceLogger | None = None,
    ) -> bool:
        """按顺序执行任务计划，失败时按熔断上限触发闭环重规划并记录 Trace。"""

        # 1. 如果任务正在运行，就不能重复启动
        if self.state in {ExecutionState.RUNNING, ExecutionState.REPLANNING}:
            raise RuntimeError("当前已有任务正在执行，不能重复启动。")

        task_id = uuid.uuid4().hex[:12]
        task_start = time.monotonic()

        # 2. 保存新任务，并清空上一次任务的执行记录
        self.plan = initial_plan
        self.current_step_index = None
        self.completed_steps = 0
        self.error_message = None
        self.replan_attempts = 0
        self.step_history = []
        self._cancel_requested = False

        # 3. 状态切换：开始执行
        self.state = ExecutionState.RUNNING

        active_plan = initial_plan
        completed_step_objs: list[TaskStep] = []

        try:
            while True:
                failed_step: TaskStep | None = None
                failure_reason: str | None = None

                # 4. 按照顺序遍历任务计划中的所有步骤
                for index, step in enumerate(active_plan.steps, start=1):
                    # 如果已经收到取消请求，就不再开始下一步
                    if self._cancel_requested:
                        self.state = ExecutionState.CANCELLED
                        self.current_step_index = None
                        return False
                    # 记录当前正在执行第几个步骤
                    self.current_step_index = index
                    step_start = time.monotonic()

                    # 5. 尝试执行当前步骤
                    try:
                        raw_res = step_handler(step)
                        step_res = _normalize_step_result(
                            raw_res,
                            step,
                            time.monotonic() - step_start,
                        )
                    except Exception as exc:
                        # 执行过程中出现异常，任务失败
                        step_res = StepExecutionResult(
                            success=False,
                            message=f"第 {index} 步执行异常：{exc}",
                            error_code=500,
                            duration_s=round(time.monotonic() - step_start, 3),
                        )

                    self.step_history.append({
                        "attempt": self.replan_attempts,
                        "step_index": index,
                        "step": step.model_dump(),
                        "success": step_res.success,
                        "error_code": step_res.error_code,
                        "message": step_res.message,
                        "duration_s": step_res.duration_s,
                        "data": step_res.data,
                    })

                    # 6. 执行函数正常返回，但告诉我们任务失败
                    if not step_res.success:
                        failed_step = step
                        failure_reason = (
                            step_res.message
                            or f"第 {index} 步执行失败：{step.action}"
                        )
                        break

                    # 7. 只有当前步骤真正成功，才增加完成数量
                    self.completed_steps += 1
                    completed_step_objs.append(step)

                # 8. 能执行到这里且没有失败步骤，说明所有步骤都成功了
                if failed_step is None:
                    self.current_step_index = None
                    self.state = ExecutionState.SUCCEEDED
                    return True

                # 若未提供重规划器、已达最大重规划次数（熔断）或已取消，则终止任务
                if (
                    replan_handler is None
                    or self.replan_attempts >= max_replan_attempts
                    or self._cancel_requested
                ):
                    self.state = (
                        ExecutionState.CANCELLED
                        if self._cancel_requested
                        else ExecutionState.FAILED
                    )
                    self.error_message = failure_reason
                    return False

                # 触发高层 Replan 闭环
                self.state = ExecutionState.REPLANNING
                self.replan_attempts += 1

                try:
                    revised_plan = replan_handler(
                        user_command,
                        completed_step_objs,
                        failed_step,
                        failure_reason or "unknown error",
                    )
                except Exception as exc:
                    self.state = ExecutionState.FAILED
                    self.error_message = f"{failure_reason}（重规划失败：{exc}）"
                    return False

                active_plan = revised_plan
                self.plan = revised_plan
                self.state = ExecutionState.RUNNING

        finally:
            if trace_logger is not None:
                trace_logger.log_trace({
                    "task_id": task_id,
                    "user_command": user_command,
                    "initial_plan": initial_plan.model_dump(),
                    "final_plan": self.plan.model_dump() if self.plan else None,
                    "final_state": self.state.value,
                    "completed_steps": self.completed_steps,
                    "replan_attempts": self.replan_attempts,
                    "error_message": self.error_message,
                    "total_duration_s": round(time.monotonic() - task_start, 3),
                    "steps": self.step_history,
                })
    # [优化改动-结束]