# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause
"""Simulated head pressure sensor array publisher for testing and demos."""

import math
import random
from typing import List, Tuple

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Float32MultiArray, MultiArrayDimension


def _gaussian_grid(
    rows: int,
    cols: int,
    center_r: float,
    center_c: float,
    amplitude: float,
    sigma: float,
    noise_std: float,
) -> List[float]:
    """Generate a flattened 2D Gaussian pressure map with optional noise."""
    values: List[float] = []
    denom = 2.0 * sigma * sigma
    for r_idx in range(rows):
        for c_idx in range(cols):
            dist_sq = (r_idx - center_r) ** 2 + (c_idx - center_c) ** 2
            val = amplitude * math.exp(-dist_sq / denom)
            if noise_std > 0.0:
                val += random.gauss(0.0, noise_std)
            values.append(float(max(0.0, min(1.0, val))))
    return values


class PressureSimulatorNode(Node):
    """Publish synthetic 2D pressure array patterns on /head_pressure."""

    def __init__(self) -> None:
        """Initialize parameters, publisher, and periodic timer."""
        super().__init__('pressure_simulator')

        self.declare_parameter('rows', 4)
        self.declare_parameter('cols', 4)
        self.declare_parameter('rate_hz', 10.0)
        self.declare_parameter('pattern', 'demo')
        self.declare_parameter('noise_std', 0.01)

        self._rows = max(1, int(self.get_parameter('rows').value))
        self._cols = max(1, int(self.get_parameter('cols').value))
        rate_hz = max(0.5, float(self.get_parameter('rate_hz').value))
        self._pattern = str(self.get_parameter('pattern').value).strip().lower()
        self._noise_std = max(0.0, float(self.get_parameter('noise_std').value))
        self._elapsed = 0.0
        self._period = 1.0 / rate_hz

        self._pub = self.create_publisher(Float32MultiArray, '/head_pressure', 10)
        self._timer = self.create_timer(self._period, self._on_timer)

        self.get_logger().info(
            'pressure_simulator started (%dx%d, %.1f Hz, pattern=%s)'
            % (self._rows, self._cols, rate_hz, self._pattern)
        )

    def _active_pattern(self) -> Tuple[str, float]:
        """Return (pattern_name, local_time_sec) for the current tick."""
        if self._pattern != 'demo':
            return self._pattern, self._elapsed

        schedule = [
            ('stroke', 3.0),
            ('idle', 1.2),
            ('pat', 3.0),
            ('idle', 1.2),
            ('rub', 3.0),
            ('idle', 1.2),
            ('hold', 3.0),
            ('idle', 1.5),
        ]
        total = sum(dur for _, dur in schedule)
        pos = self._elapsed % total
        for name, dur in schedule:
            if pos < dur:
                return name, pos
            pos -= dur
        return 'idle', 0.0

    def _generate_frame(self, name: str, t_sec: float) -> List[float]:
        """Create one flattened pressure frame for the requested pattern."""
        mid_r = (self._rows - 1) / 2.0
        mid_c = (self._cols - 1) / 2.0

        if name == 'idle':
            return _gaussian_grid(
                self._rows, self._cols, mid_r, mid_c, 0.0, 1.0, self._noise_std * 0.5
            )
        if name == 'stroke':
            cycle = t_sec % 3.0
            if cycle < 1.8:
                phase = cycle / 1.8
                cr = phase * max(0.0, self._rows - 1)
                amp = 0.55
            else:
                cr = 0.0
                amp = 0.0
            return _gaussian_grid(
                self._rows, self._cols, cr, mid_c, amp, 0.85, self._noise_std
            )
        if name == 'pat':
            cycle = t_sec % 0.6
            amp = 0.50 if cycle < 0.2 else 0.0
            return _gaussian_grid(
                self._rows, self._cols, mid_r, mid_c, amp, 0.85, self._noise_std
            )
        if name == 'rub':
            offset = mid_c * 0.8 * math.sin(2.0 * math.pi * 1.3 * t_sec)
            return _gaussian_grid(
                self._rows, self._cols, mid_r, mid_c + offset, 0.55, 0.75, self._noise_std
            )
        if name == 'hold':
            return _gaussian_grid(
                self._rows, self._cols, mid_r, mid_c, 0.45, 0.95, self._noise_std
            )
        if name == 'poke':
            amp = 0.50 if (t_sec % 1.2) < 0.25 else 0.0
            return _gaussian_grid(
                self._rows, self._cols, mid_r * 0.5, mid_c * 0.5, amp, 0.35, self._noise_std
            )
        if name == 'press':
            return _gaussian_grid(
                self._rows, self._cols, mid_r, mid_c, 1.0, 1.2, self._noise_std
            )
        return _gaussian_grid(
            self._rows, self._cols, mid_r, mid_c, 0.0, 1.0, self._noise_std * 0.5
        )

    def _on_timer(self) -> None:
        """Publish one simulated Float32MultiArray pressure message."""
        pat_name, local_t = self._active_pattern()
        data = self._generate_frame(pat_name, local_t)

        msg = Float32MultiArray()
        row_dim = MultiArrayDimension()
        row_dim.label = 'rows'
        row_dim.size = self._rows
        row_dim.stride = self._rows * self._cols

        col_dim = MultiArrayDimension()
        col_dim.label = 'cols'
        col_dim.size = self._cols
        col_dim.stride = self._cols

        msg.layout.dim = [row_dim, col_dim]
        msg.data = data
        self._pub.publish(msg)
        self._elapsed += self._period


def main(args=None) -> None:
    """Run the pressure_simulator node."""
    rclpy.init(args=args)
    node = PressureSimulatorNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
