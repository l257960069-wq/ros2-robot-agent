"""负责验证整份机器人任务计划是否合法"""

from collections.abc import Iterable   #可以用for遍历的对象
from typing import Any  #任意类型

from robot_agent.agent.action_validator import load_locations
from robot_agent.agent.task_plan import NavigateStep,TaskPlan



class PlanValidationError(ValueError):
    """当任务违反机器人执行规则时抛出异常"""


class PlanValidator:
    
    def __init__(
            self,
            allowed_locations:Iterable[str]|None=None,
    )-> None:
      #条件表达式
      source_locations=(
            load_locations()
            if allowed_locations is None
            else allowed_locations
        )
             # 防止错误地传入一个字符串，检查对象是不是str,bytes的类型
      if isinstance(source_locations, (str, bytes)):
            raise ValueError(
                "Allowed locations must be an iterable of names."
            )

      try:
            locations = tuple(source_locations) #把可迭代对象转变为元组，得到一个能够反复遍历的稳定序列；非可迭代对象时会报错
      except TypeError as exc:
            raise ValueError(
                "Invalid locations configuration."
            ) from exc #保留原始错误原因，方便以后调试。

        # 地点列表不能为空
      if not locations:
            raise ValueError(
                "The allowed locations list must not be empty."
            )

      normalized_locations = []

        # 检查每个地点是否为有效字符串
      for location in locations:
            #检验是否为合法非空字符串
            if not isinstance(location, str) or not location.strip():
                raise ValueError(
                    "Every allowed location must be a non-empty string."
                )

            normalized_locations.append(location.strip())

        # 保存不可变的地点白名单 集合，frozenset表示不可变集合
      self._allowed_locations = frozenset(normalized_locations)

#让方法以属性的形式被访问，把实例方法变成了属性访问接口
    @property
    def allowed_locations(self) -> frozenset[str]:
        """读取当前地点白名单。"""
        return self._allowed_locations

    def validate(
        self,
        plan: TaskPlan | dict[str, Any],
    ) -> TaskPlan:
        """完整验证计划，全部通过才返回 TaskPlan 对象。"""

        # 第一层：使用 Pydantic 检查数据结构
        if isinstance(plan, TaskPlan):
            validated_plan = plan
        else:
            validated_plan = TaskPlan.model_validate(plan) #python字典转变为模型实例

        # 第二层：检查计划中所有导航地点
        unknown_locations = []

        for index, step in enumerate(
            validated_plan.steps,
            start=1,
        ):
            if (
                isinstance(step, NavigateStep)
                and step.target not in self._allowed_locations
            ):
                unknown_locations.append(
                    (index, step.target)
                )

        # 只要发现非法地点，就拒绝整份计划
        if unknown_locations:
            details = ", ".join(
                f"step {index} -> {target!r}"
                for index, target in unknown_locations
            )
        #join 语法：“分隔符”.join(可迭代对象)
            allowed = ", ".join(
                sorted(self._allowed_locations)  #sorted排序
            )

            raise PlanValidationError(
                f"Unknown navigation target(s): {details}. "
                f"Allowed locations: [{allowed}]"
            )

        # 所有检查通过，返回合法任务计划
        return validated_plan
  