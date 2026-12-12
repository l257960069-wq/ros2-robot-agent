from glob import glob  # [优化改动] 用于安装 launch/*.launch.py 文件
import os              # [优化改动] 拼接 launch 安装目录路径
from setuptools import find_packages, setup

package_name = 'robot_agent'

setup(
    name=package_name,
    version='0.2.0',  # [优化改动] 更新版本号
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        # [优化改动] 安装一键启动 Launch 文件到 ROS 2 share 目录
        (os.path.join('share', package_name, 'launch'), glob('launch/*.launch.py')),
    ],
    package_data={'robot_agent':['config/*.yaml'],
        '': ['py.typed']},
    install_requires=['setuptools',
                      'openai>=1.0.0',       # [优化改动] 补全缺失的 openai 运行依赖
                      'pydantic>=2.0,<3.0',
                      'PyYAML>=6.0',],
    zip_safe=True,
    maintainer='zhengze',
    maintainer_email='zhengze@todo.todo',
    description='ROS 2 + Nav2 + LLM closed-loop multi-step robot agent',  # [优化改动] 补全包描述
    license='MIT',  # [优化改动] 补全开源协议声明
    extras_require={
        'test': [
            'pytest',
        ],
    },
    #只有你希望作为命令直接启动的程序，通常才需要注册相应的入口。
    entry_points={
        'console_scripts': [
            'agent_node = robot_agent.agent_node:main',
            'benchmark = robot_agent.benchmark:main',
            'run_task = robot_agent.agent.run_task:main',  # [优化改动] 注册 ros2 run robot_agent run_task 入口
        ]
    },
)
