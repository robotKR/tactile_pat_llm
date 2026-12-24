# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause
"""ROS 2 node converting head pressure sensor arrays into natural language."""

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Float32, Float32MultiArray, String

from tactile_pat_llm.tactile_analyzer import (
    format_tactile_description,
    TactileWindowAnalyzer,
)


class TactileNarratorNode(Node):
    """Subscribe to head pressure arrays and publish descriptions and surprise."""

    def __init__(self) -> None:
        """Initialize ROS 2 parameters, analyzer, publisher, and subscriber."""
        super().__init__('tactile_narrator')

        self.declare_parameter('rows', 0)
        self.declare_parameter('cols', 0)
        self.declare_parameter('contact_threshold', 0.05)
        self.declare_parameter('max_pressure', 1.0)
        self.declare_parameter('window_sec', 2.5)
        self.declare_parameter('surprise_threshold', 0.22)
        self.declare_parameter('publish_interval_sec', 1.0)
        self.declare_parameter('language', 'ja')
        self.declare_parameter('publish_release', True)

        self._rows = int(self.get_parameter('rows').value)
        self._cols = int(self.get_parameter('cols').value)
        self._publish_interval = max(
            0.0,
            float(self.get_parameter('publish_interval_sec').value),
        )
        self._language = str(self.get_parameter('language').value)
        self._publish_release = bool(self.get_parameter('publish_release').value)

        self._analyzer = TactileWindowAnalyzer(
            window_sec=float(self.get_parameter('window_sec').value),
            contact_threshold=float(self.get_parameter('contact_threshold').value),
            max_pressure=float(self.get_parameter('max_pressure').value),
            surprise_threshold=float(self.get_parameter('surprise_threshold').value),
        )

        self._last_publish_time = -1.0
        self._last_signature = ('idle', 'none')
        self._last_description = ''

        self._desc_pub = self.create_publisher(String, '/tactile_description', 10)
        self._surprise_pub = self.create_publisher(Float32, '/tactile_surprise', 10)
        self._sub = self.create_subscription(
            Float32MultiArray,
            '/head_pressure',
            self._on_pressure,
            10,
        )

        self.get_logger().info(
            'tactile_narrator started (language=%s, surprise_threshold=%.2f)'
            % (self._language, self._analyzer.surprise_threshold)
        )

    def _on_pressure(self, msg: Float32MultiArray) -> None:
        """Analyze one incoming pressure frame and publish topics."""
        now_sec = self.get_clock().now().nanoseconds * 1e-9
        layout_dims = [dim.size for dim in msg.layout.dim] if msg.layout.dim else None

        event = self._analyzer.update(
            data=list(msg.data),
            timestamp=now_sec,
            rows=self._rows,
            cols=self._cols,
            layout_dims=layout_dims,
        )

        surprise_msg = Float32()
        surprise_msg.data = float(event.surprise)
        self._surprise_pub.publish(surprise_msg)

        if event.gesture == 'idle':
            self._last_signature = ('idle', 'none')
            self._last_description = ''
            return

        if event.gesture == 'release' and not self._publish_release:
            self._last_signature = ('idle', 'none')
            self._last_description = ''
            return

        if event.gesture == 'stroke':
            signature = (event.gesture, event.direction)
        else:
            signature = (event.gesture, event.region)
        state_changed = signature != self._last_signature
        elapsed = (
            float('inf')
            if self._last_publish_time < 0.0
            else now_sec - self._last_publish_time
        )

        should_publish = (
            event.is_surprising
            or event.gesture == 'release'
            or state_changed
            or elapsed >= self._publish_interval
        )
        if not should_publish:
            return

        description = format_tactile_description(event, language=self._language)
        if not description:
            return

        # Keep publishing the previous description when surprise is low and
        # the ongoing tactile gesture stays the same.
        if (
            not event.is_surprising
            and not state_changed
            and event.gesture != 'release'
            and self._last_description
        ):
            out_text = self._last_description
        else:
            out_text = description
            self._last_description = description

        out_msg = String()
        out_msg.data = out_text
        self._desc_pub.publish(out_msg)

        self._last_publish_time = now_sec
        self._last_signature = signature
        self.get_logger().info(
            '[surprise=%.2f] %s' % (event.surprise, out_text)
        )


def main(args=None) -> None:
    """Run the tactile_narrator node."""
    rclpy.init(args=args)
    node = TactileNarratorNode()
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
