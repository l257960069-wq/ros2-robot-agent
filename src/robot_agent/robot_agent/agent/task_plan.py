"""Type schemas for multi-step robot tasks."""
#制定数据结构
from typing import Annotated,Literal,TypeAlias
#Literal	限制变量只能取指定值
#Annotated	给类型附加额外信息
#TypeAlias	明确声明一个类型别名
from pydantic import BaseModel,ConfigDict,Field
#BaseModel	创建数据验证模型的基类
#ConfigDict	配置模型的验证规则
#Field	为字段添加约束和描述


#Pydantic 已经替我们实现了初始化逻辑
class NavigateStep(BaseModel):
     """定义机器人导航步骤。"""
     model_config=ConfigDict(
          extra="forbid", #禁止出现没有定义过的字段
          strict=True,    #开启严格类型检查
          str_strip_whitespace=True #自动去除字符串两端的空格
     )

     action:Literal["navigate_to_location"]  

     target:str=Field(
          min_length=1,
          description="Target location name."

     )

class WaitStep(BaseModel):
    """定义机器人导航步骤。"""
    model_config=ConfigDict(
        extra="forbid",
        strict=True ,
    )

    action: Literal['wait']

    duration_s: Annotated[  #给原本的类型附加约束
        int|float,
        Field(
            gt=0,
            allow_inf_nan=False,
            description="Positive waiting duration in seconds.",
        ),
    ]


TaskStep:TypeAlias=Annotated[
     NavigateStep|WaitStep,
     Field(descriminator="action"),  
]
#字典可以作为创建 TaskPlan 实例的输入
class TaskPlan(BaseModel):
     """定义一份完整的机器人任务计划"""
     model_config=ConfigDict(
          extra="forbid",
          strict=True
     )
     #steps 是一个列表，里面的每个元素都必须符合 TaskStep 类型
     steps:list[TaskStep]=Field(
          min_length=1,
          max_length=5,
          description="ordered task steps,executed sequentially"
     )