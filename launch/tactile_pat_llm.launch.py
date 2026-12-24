# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause
"""Launch file for tactile_narrator, llm_responder, and optional simulator."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    """Generate the launch description for tactile_pat_llm."""
    use_simulator = LaunchConfiguration('use_simulator')
    pattern = LaunchConfiguration('pattern')
    backend = LaunchConfiguration('backend')
    language = LaunchConfiguration('language')
    model = LaunchConfiguration('model')
    api_url = LaunchConfiguration('api_url')

    return LaunchDescription([
        DeclareLaunchArgument(
            'use_simulator',
            default_value='true',
            description='Start the simulated head pressure publisher node.',
        ),
        DeclareLaunchArgument(
            'pattern',
            default_value='demo',
            description='Simulator pattern (demo, stroke, pat, rub, hold, poke, press, idle).',
        ),
        DeclareLaunchArgument(
            'backend',
            default_value='auto',
            description='LLM backend (auto, openai, gemini, ollama, rule).',
        ),
        DeclareLaunchArgument(
            'language',
            default_value='ja',
            description='Output language (ja or en).',
        ),
        DeclareLaunchArgument(
            'model',
            default_value='',
            description='Optional model name override for the selected LLM backend.',
        ),
        DeclareLaunchArgument(
            'api_url',
            default_value='',
            description='Optional API endpoint URL override.',
        ),
        Node(
            package='tactile_pat_llm',
            executable='tactile_narrator',
            name='tactile_narrator',
            output='screen',
            parameters=[{'language': language}],
        ),
        Node(
            package='tactile_pat_llm',
            executable='llm_responder',
            name='llm_responder',
            output='screen',
            parameters=[{
                'backend': backend,
                'language': language,
                'model': model,
                'api_url': api_url,
            }],
        ),
        Node(
            package='tactile_pat_llm',
            executable='pressure_simulator',
            name='pressure_simulator',
            output='screen',
            condition=IfCondition(use_simulator),
            parameters=[{'pattern': pattern}],
        ),
    ])
