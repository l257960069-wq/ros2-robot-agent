import rclpy      #导入ROS2的Python库
import math       #导入数学库
import time       #程序进行的时间
from pathlib import Path  # [优化改动] 用于查找并加载 configs/semantic_map.yaml
import yaml               # [优化改动] 解析语义地图 YAML 文件
from rclpy import Future
from std_msgs.msg import String #std_msgs/msg/String data字段
from rclpy.action import ActionClient, ActionServer,CancelResponse #拿出ROS2的ActionClient
from  nav2_msgs.action import NavigateToPose #引入Action类
from rclpy.node import Node    #从rclpy.node导入node类
from action_msgs.msg import GoalStatus
from nav2_msgs.action import ComputePathToPose
from robot_skills_interfaces.action import NavigateSkill 

# [Bug修复-开始] NavigateSkill.action 中 error_code 类型为 uint16（0~65535），定义无符号错误码常量避免原代码中赋 -3 抛异常
ERROR_OK = 0
ERROR_UNKNOWN_LOCATION = 1001
ERROR_SKILL_BUSY = 1002
ERROR_CANCELED = 1003
ERROR_GOAL_REJECTED = 1004
# [Bug修复-结束]

# [优化改动-开始] 新增从 configs/semantic_map.yaml 读取目标点坐标的函数，找不到文件时回退默认字典
def load_poses_from_yaml(config_path: str | Path | None = None) -> dict[str, tuple[float, float, float]]:
    """优先从统一语义地图 semantic_map.yaml 加载坐标映射。"""
    candidates: list[Path] = []
    if config_path:
        candidates.append(Path(config_path))
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidates.append(parent / 'configs' / 'semantic_map.yaml')
    candidates.append(Path.home() / 'robot_agent_ws' / 'configs' / 'semantic_map.yaml')

    for path in candidates:
        if path.exists():
            with path.open('r', encoding='utf-8') as handle:
                raw = yaml.safe_load(handle) or {}
            locations = raw.get('locations', {})
            if isinstance(locations, dict) and locations:
                poses: dict[str, tuple[float, float, float]] = {}
                for name, meta in locations.items():
                    pose = meta.get('pose', {})
                    poses[str(name).strip()] = (
                        float(pose['x']),
                        float(pose['y']),
                        float(pose.get('yaw', 0.0)),
                    )
                return poses
    return {
        'kitchen': (2.0, 1.0, 0.0),
        'unreachable': (100.0, 100.0, 0.0),
        'blocked': (2.3794236, 2.16840243, -0.00143432617),
        'room': (0.8777634, -1.75424587, -0.0092468),
    }
# [优化改动-结束]

class NavigateToPoseSkill(Node): #定义一种对象类型，继承ROS2的node
   def __init__(self):             #定义一个函数，__init__特殊函数创建对象时自动执行；self是创建的对象在初始化完成之后传给node
     super ().__init__('navigate_to_pose_skill')#初始化node,节点的名字：navigate_to_pose
     # [优化改动] 声明 ROS 2 参数 semantic_map_path，供 launch 文件传入统一语义地图路径
     self.declare_parameter('semantic_map_path', '')
     self.command_sub=self.create_subscription(           #创建ROS2 Topic订阅者，属性保存订阅者对象 
        String,           #消息类型
        '/robot_skill/navigate',#topic名字
        self.command_callback,#收到消息以后，要调用哪个方法处理
        10                    #关于ROS的通讯质量
     )
     self.get_logger().info('NavigateToPose Skill started')#调用创建对象的get_logger方法输出日志

     self._action_server=   ActionServer(self,
                                         NavigateSkill,
                                         '/navigate_skill' , #运行时创建一个具体的action接口的名字，文件不需要提前存在，agent的名字
                                         self.execute_navigate_skill,  #也是一种callback
                                         cancel_callback=self.cancel_skill_callback   #收到取消请求时，调用这个回调函数

     )


     self._action_client=   ActionClient(self,             #前面的'_'
                                        #  是一种命名规则：表示这个成员给类内部使用；
                                         NavigateToPose,#创建一个ActionClient (属于那一个node，action类型,连接的Action Server)
                                         '/navigate_to_pose')# NAV2的名字
     
     self.get_logger().info('Waiting for /navigate_to_pose action server...')
     self._action_client.wait_for_server() #等待对应的action server
     self.get_logger().info('/navigate_to_pose action server in already')    #打印日志 
     # [优化改动] 优先从 configs/semantic_map.yaml 加载坐标映射，替代硬编码字典
     map_param = str(self.get_parameter('semantic_map_path').value).strip()
     self.locations = load_poses_from_yaml(map_param or None)               #创建字典
     self.max_retries= 1
     self.task_active = False
     self._skill_done_future=None 
     self._skill_goal_handle=None

    # 保存 Nav2 返回的 Goal Handle
     self._nav2_goal_handle = None
    # 是否已经有人请求取消导航
     self._nav2_cancel_requested = False
    # Nav2 是否确认以 CANCELED 状态结束
     self._nav2_cancel_confirmed = False
    # 用来跟踪取消响应的 Future
     self._nav2_cancel_future = None

   def command_callback(self,msg):    #msg是自己定义的参数变量
          place=msg.data.strip()   #局部变量
    
          self.get_logger().info(
             f'Received navigation command:{place}'
          )
          self.navigate(place)

   def navigate(self,place):

      if place not in self.locations:
         self.get_logger().error(f'Unknown location: {place}')
         return
      
      if self.task_active:
          self.get_logger().info(
              f'Navigation task already active ,ignoring:{place}'
          )
          return
      self.retry_count= 0
      self.feedback_count = 0
      self.nav2_recoveries = 0 
      self._nav2_goal_handle = None
      self._nav2_cancel_requested = False
      self._nav2_cancel_confirmed = False
      self._nav2_cancel_future = None

      self.task_start_time = time.monotonic()
      self.task_active=True
      x,y,yaw=self.locations[place]
      self.current_place=place
      self.current_goal=(x,y,yaw)
      self.navigate_to_pose(x,y,yaw)

     #初始化Goal
   def navigate_to_pose(self,x,y,yaw):
     goal_msg=NavigateToPose.Goal()
     goal_msg.pose.header.frame_id='map'
     goal_msg.pose.pose.position.x=x
     goal_msg.pose.pose.position.y=y
     goal_msg.pose.pose.position.z=0.0

     goal_msg.pose.pose.orientation.x =0.0
     goal_msg.pose.pose.orientation.y =0.0
     goal_msg.pose.pose.orientation.z = math.sin(yaw / 2.0)
     goal_msg.pose.pose.orientation.w = math.cos(yaw / 2.0)
     #把 Goal 发给 /navigate_to_pose
     self._send_goal_future=self._action_client.send_goal_async(goal_msg,feedback_callback=self.feedback_callback) #异步发送，执行后返回一个future，收到Goal的Feedback时执行提供的方法
     self._send_goal_future.add_done_callback(
        self.goal_response_callback
     )#调用future自己的add_done_callback()方法，Future 完成时，会把 Future 对象本身传给回调函数

     #/navigateskill server

   def goal_response_callback(self,future):     #self表明操作对象
           goal_handle=future.result()               #返回的对象类型，是 rclpy 的 ClientGoalHandle代表这次具体导航任务的句柄
           # 保存本次 Nav2 Goal Handle，供后续取消使用
           self._nav2_goal_handle = goal_handle
            # 如果取消请求比 Goal Handle 更早到达，现在补发取消
           if self._nav2_cancel_requested:
                self._send_nav2_cancel()

           if not goal_handle.accepted:
              self.get_logger().info('Goal rejected')
              self.task_active = False
              self.print_task_summary(False)
              self.finish_skill_action(False,'Nav2 goal rejected',ERROR_GOAL_REJECTED)  # [优化改动] 使用明确错误码 1004 区分成功码 0
              return 
           
           self.get_logger().info('Goal accepted')
           self._get_result_future=goal_handle.get_result_async()  #goal_handle 本身已经知道它代表的是哪一次导航任务，针对这个具体 Goal，异步请求它最终完成时的结果
           self._get_result_future.add_done_callback(
              self.get_result_callback
           )  
   def get_result_callback(self,future):
       result_response=future.result() #跟上一个future意义不同
       status=result_response.status   #是 ROS2 Action 通用状态，表示任务最后是成功、取消、终止之类
       result=result_response.result 
      #self.get_logger.info(f'status:{status}')  这是 f-string，作用就是把变量的值放进字符串里。
       if status == GoalStatus.STATUS_SUCCEEDED:
   
          if self.retry_count>0:
            self.get_logger().info( f'Navigation succeeded after '
            f'{self.retry_count} retry')
          else:
            self.get_logger().info('Navigation succeeded')
          self.task_active = False
          self.print_task_summary(True)  
          self.finish_skill_action(True,'Navigation Succeeded',ERROR_OK
                                     )
       elif status == GoalStatus.STATUS_CANCELED:
            self.get_logger().info('Navigation canceled')
            self.task_active = False
            self._nav2_goal_handle = None
            self._nav2_cancel_confirmed = True

            self.print_task_summary(False) 
            self.finish_skill_action(
            False,
            'Navigation canceled',
            ERROR_CANCELED  # [Bug修复] 原为 -3，违反 NavigateSkill.action 的 uint16 约束，改为无符号 1003
        )

       elif status == GoalStatus.STATUS_ABORTED:
            if self._nav2_cancel_requested:
                self.task_active = False
                self.finish_skill_action(
                    False,
                    "取消请求期间导航已终止",
                    result.error_code,
                )
                return
            self.get_logger().error(
            f'Navigation aborted: '
            f'error_code={result.error_code}, '
            f'error_msg={result.error_msg}')
        
            if not self.is_retryable_error(result.error_code):
             self.get_logger().error(
            'Non-retryable planner error, aborting task'
              )
             self.task_active = False
             self.print_task_summary(False)
             message = (
                result.error_msg
                if result.error_msg
                else f'Nav2 error code: {result.error_code}'
            )

             self.finish_skill_action(
                False,
                message,
                result.error_code
            )
             return
   
            self.retry_navigation(result.error_code,
            result.error_msg)

   def retry_navigation(self,error_code,error_msg):                           #重试
              
              if  self.retry_count<self.max_retries:              #允许重试
                  self.retry_count+=1
                  self.get_logger().info(f'Retrying navigate...{self.retry_count}/{self.max_retries}')
                  x,y,yaw=self.current_goal        #属性
                  self.navigate_to_pose(x,y,yaw)
              else:
                  self.get_logger().error('Maximmum retries reached,aborting task')
                  self.task_active=False
                  self.print_task_summary(False)
                  message = (error_msg
                  if error_msg
                  else f'Nav2 error code: {error_code}'
               )

                  self.finish_skill_action(
                    False,
                    message,
                    error_code
               )


   def finish_skill_action(self,success,message,error_code):
       if (
           self._skill_done_future is not None
           and not  self._skill_done_future.done()    #future还没结果_skill_done_future.done()=False
       ):
           # [Bug修复] 对 error_code 做 uint16 安全钳位，防止越界导致 rclpy 序列化异常
           safe_error_code = max(0, min(65535, int(error_code)))
           self._skill_done_future.set_result(
               (success,message,safe_error_code)
           )
#set rusult把结果放进去;future.result把结果拿出来
  
   def is_retryable_error(self, error_code):
         retryable_errors = [
         ComputePathToPose.Result.TF_ERROR,
         ComputePathToPose.Result.START_OCCUPIED,
         ComputePathToPose.Result.GOAL_OCCUPIED,
         ComputePathToPose.Result.TIMEOUT,
         ComputePathToPose.Result.NO_VALID_PATH 
        ]
         return error_code in retryable_errors 
   

   
   def feedback_callback(self, feedback_msg):
        feedback = feedback_msg.feedback

        self.feedback_count += 1
        self.nav2_recoveries = feedback.number_of_recoveries
        if self.feedback_count%10==0:
         self.get_logger().info(
        f'Distance remaining: {feedback.distance_remaining:.2f} m, '
        f'Nav2 recoveries: {self.nav2_recoveries}'
    )
        if(
            self._skill_goal_handle is not None
                   and self._skill_goal_handle.is_active       ):
             skill_feedback=NavigateSkill.Feedback()   #转换消息类型
             skill_feedback.distance_remaining=(
                 feedback.distance_remaining
             )
             skill_feedback.nav2_recoveries=(
                 feedback.number_of_recoveries
             )
             self._skill_goal_handle.publish_feedback(
                 skill_feedback
             )#通过 Skill ActionServer 发送给 Agent
   def print_task_summary(self,success):
      duration=time.monotonic()-self.task_start_time

      self.get_logger().info(
         f'Task summary: '
         f'success={success}, '
         f'place={self.current_place}, '
         f'duration={duration:.2f}s, '
         f'skill_retries={self.retry_count}, '
         f'nav2_recoveries={self.nav2_recoveries}'
      )   
#表示这个函数是一个协程函数，里面可以使用 await
   async def execute_navigate_skill(self,goal_handle):#ROS2给server的一个对象：当前这个具体 Action 任务的控制句柄
       place=goal_handle.request.place.strip()       #handle实际上是一个形参，rclpy 会按照这个 callback 的接口规定

       self.get_logger().info(
           f'Receive NavigateSkill goal:{place}')
       result=NavigateSkill.Result()        #创建自己定义的Result ROS2 Action Result消息对象

       if place not in self.locations:
          result.success=False
          result.message=f'Unknown location:{place}.'
          result.error_code=ERROR_UNKNOWN_LOCATION  # [优化改动] 使用明确错误码 1001 区分成功码 0
          goal_handle.abort()
          return result
       if self.task_active:
          result.success=False
          result.message='NavigateSkill is already active.'
          result.error_code=ERROR_SKILL_BUSY  # [优化改动] 使用明确错误码 1002 区分成功码 0
          goal_handle.abort()
          return result
        
       self._skill_done_future=Future()      #代表整个 NavigateSkill 任务，创建一个没有结果的Future
       self._skill_goal_handle=goal_handle
       self.navigate(place)
       success,message,error_code=await self._skill_done_future  #await取出了结果,await暂时让出线程，可以去执行另一个回调函数
       self._skill_goal_handle=None
       self._skill_done_future=None
       result.success=success
       result.message=message 
       result.error_code=error_code
       if self._nav2_cancel_confirmed and goal_handle.is_cancel_requested:
    # Nav2 确认取消，且当前 Skill Goal 收到了取消请求
           goal_handle.canceled()
       elif success :
           goal_handle.succeed()
       else:
           goal_handle.abort()
       return result
#set rusult把结果放进去;future.result把结果拿出来

   def cancel_skill_callback(self, goal_handle):
        """接收 RobotAgent 对当前 NavigateSkill Goal 的取消请求。"""

        # 确认当前确实有正在执行的 Skill Goal
        if self._skill_goal_handle is None or not self.task_active:
            return CancelResponse.REJECT

        # 避免取消到另一个任务
        if goal_handle.goal_id.uuid != self._skill_goal_handle.goal_id.uuid:
            return CancelResponse.REJECT

        # 记录：已经收到取消请求
        self._nav2_cancel_requested = True

        self.get_logger().info("收到 NavigateSkill 取消请求")

        # 如果 Nav2 已接受导航 Goal， 发送取消请求
        if self._nav2_goal_handle is not None:
            self._send_nav2_cancel()

        return CancelResponse.ACCEPT
   
   def _send_nav2_cancel(self) -> None:
        """通过当前 Nav2 Goal Handle 请求取消导航。"""

        if self._nav2_goal_handle is None:
            return

        # 防止对同一个 Goal 重复发送取消请求
        if self._nav2_cancel_future is not None:
            return

        # 异步向 Nav2 请求取消当前导航 Goal
        self._nav2_cancel_future = (
            self._nav2_goal_handle.cancel_goal_async()
        )

        # 注册取消响应回调
        self._nav2_cancel_future.add_done_callback(
            self._on_nav2_cancel_response
        )


   def _on_nav2_cancel_response(self, future) -> None:
        """处理 Nav2 对取消请求的响应。"""

        try:
            response = future.result()
        except Exception as exc:
            self.get_logger().error(f"Nav2 取消请求异常：{exc}")
            return

        if response.goals_canceling:
            self.get_logger().info("Nav2 已接受取消请求")
        else:
            self.get_logger().warning("Nav2 未接受取消请求")

def main(args=None):
    rclpy.init(args=args) #初始化通信环境

    node= NavigateToPoseSkill()#创建对象并且让对象指向node变量
    #node.navigate('room')
    #node.navigate_to_pose(2.0, 1.0, 0.0)
    rclpy.spin(node)#让node一直运行


    node.destroy_node()#销毁这个节点
    rclpy.shutdown()#关闭ROS2 Python环境

if __name__=='__main__':        #如果是主程序启动就开始执行main()
    main()