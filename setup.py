# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause

from glob import glob
import os

from setuptools import find_packages, setup

package_name = 'tactile_pat_llm'

setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'),
            glob('launch/*.launch.py')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Kaito Kondo',
    maintainer_email='kaikairobot@hotmail.com',
    description=(
        'Convert head pressure sensor array input into natural language '
        'tactile descriptions for LLM-based robot responses.'
    ),
    license='BSD-3-Clause',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'tactile_narrator = tactile_pat_llm.tactile_narrator:main',
            'llm_responder = tactile_pat_llm.llm_responder:main',
            'pressure_simulator = tactile_pat_llm.pressure_simulator:main',
        ],
    },
)
