"""One-command launch file starting NavigateToPoseSkill and RobotAgent."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    semantic_map_arg = DeclareLaunchArgument(
        "semantic_map_path",
        default_value="",
        description="Optional path to configs/semantic_map.yaml",
    )
    semantic_map_path = LaunchConfiguration("semantic_map_path")

    navigate_skill_node = Node(
        package="robot_skills",
        executable="navigate_to_pose",
        name="navigate_to_pose_skill",
        output="screen",
        parameters=[{"semantic_map_path": semantic_map_path}],
    )

    robot_agent_node = Node(
        package="robot_agent",
        executable="agent_node",
        name="robot_agent",
        output="screen",
        parameters=[{"semantic_map_path": semantic_map_path}],
    )

    return LaunchDescription([
        semantic_map_arg,
        navigate_skill_node,
        robot_agent_node,
    ])
