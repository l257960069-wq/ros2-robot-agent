
"""定义机器人多步骤任务执行器及其运行状态。"""

from enum import Enum   #枚举类型
from collections.abc import Callable   #描述函数类型，必须是可执行的函数
from robot_agent.agent.task_plan import TaskPlan,TaskStep

#枚举类型：定义执行器有哪些状态
class ExecutionState(str, Enum):
    """表示多步骤任务执行器的当前状态。"""

    IDLE = "idle"   #任务尚未开始
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED="cancelled"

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
        # 记录是否有人请求取消当前任务
        self._cancel_requested = False

    def request_cancel(self) -> bool:
        """请求取消当前正在运行的任务。"""

        # 只有运行中的任务才允许请求取消
        if self.state != ExecutionState.RUNNING:
            return False

        # 设置取消标志
        self._cancel_requested = True

        # 表示取消请求已被接受
        return True
    def execute(
        self,
        plan: TaskPlan,
        step_handler: Callable[[TaskStep], bool], #Callable是类型注解中使用的类型（不参与实际运算），内层 [TaskStep]：函数的参数类型列表。后面的 bool：函数的返回值类型。外层 [...]：将参数类型和返回值类型组合起来。
    ) -> bool:
        """按顺序执行任务计划，并记录状态、进度和失败原因。"""

        # 1. 如果任务正在运行，就不能重复启动
        if self.state == ExecutionState.RUNNING:
            raise RuntimeError("当前已有任务正在执行，不能重复启动。")

        # 2. 保存新任务，并清空上一次任务的执行记录
        self.plan = plan
        self.current_step_index = None
        self.completed_steps = 0
        self.error_message = None
        self._cancel_requested = False

        # 3. 状态切换：开始执行
        self.state = ExecutionState.RUNNING

        # 4. 按照顺序遍历任务计划中的所有步骤
        for index, step in enumerate(plan.steps, start=1):
            # 如果已经收到取消请求，就不再开始下一步
            if self._cancel_requested:
                self.state = ExecutionState.CANCELLED
                self.current_step_index = None
                return False
            # 记录当前正在执行第几个步骤
            self.current_step_index = index

            # 5. 尝试执行当前步骤
            try:
                success = step_handler(step)

            except Exception as exc:
                # 执行过程中出现异常，任务失败
                self.state = ExecutionState.FAILED
                self.error_message = f"第 {index} 步执行异常：{exc}"
                return False

            # 6. 执行函数正常返回，但告诉我们任务失败
            if  success is not True:
                self.state = ExecutionState.FAILED
                self.error_message = f"第 {index} 步执行失败：{step.action}"
                return False
#return立即结束整个 execute() 方法，而不仅仅是结束本次循环。
            # 7. 只有当前步骤真正成功，才增加完成数量
            self.completed_steps += 1

        # 8. 能执行到这里，说明所有步骤都成功了
        self.current_step_index = None
        self.state = ExecutionState.SUCCEEDED

        return True
 
            