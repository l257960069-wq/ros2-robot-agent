from setuptools import find_packages, setup

package_name = 'robot_agent'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    package_data={'robot_agent':['config/*.yaml'],
        '': ['py.typed']},
    install_requires=['setuptools',
                      'pydantic>=2.0,<3.0',
                      'PyYAML>=6.0',],
    zip_safe=True,
    maintainer='zhengze',
    maintainer_email='zhengze@todo.todo',
    description='TODO: Package description',
    license='TODO: License declaration',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    #只有你希望作为命令直接启动的程序，通常才需要注册相应的入口。
    entry_points={
        'console_scripts': [ 'agent_node = robot_agent.agent_node:main','benchmark = robot_agent.benchmark:main',]
    },
)
