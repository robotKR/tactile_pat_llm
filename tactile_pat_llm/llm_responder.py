# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause
"""ROS 2 node subscribing to tactile descriptions and generating LLM replies."""

import math

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Float32, String

from tactile_pat_llm.llm_client import (
    LLMClient,
    LLMConfig,
    resolve_backend,
    TriggerGate,
)


class LLMResponderNode(Node):
    """Generate robot responses from tactile descriptions using an LLM."""

    def __init__(self) -> None:
        """Initialize ROS 2 parameters, LLM client, trigger gate, and topics."""
        super().__init__('llm_responder')

        self.declare_parameter('backend', 'auto')
        self.declare_parameter('model', '')
        self.declare_parameter('api_url', '')
        self.declare_parameter('api_key_env', '')
        self.declare_parameter('system_prompt', '')
        self.declare_parameter('language', 'ja')
        self.declare_parameter('timeout_sec', 15.0)
        self.declare_parameter('fallback_to_rule', True)
        self.declare_parameter('max_history', 6)
        self.declare_parameter('surprise_threshold', 0.22)
        self.declare_parameter('cooldown_sec', 0.3)
        self.declare_parameter('keepalive_interval_sec', 4.5)

        config = LLMConfig(
            backend=str(self.get_parameter('backend').value),
            model=str(self.get_parameter('model').value),
            api_url=str(self.get_parameter('api_url').value),
            api_key_env=str(self.get_parameter('api_key_env').value),
            system_prompt=str(self.get_parameter('system_prompt').value),
            language=str(self.get_parameter('language').value),
            timeout_sec=float(self.get_parameter('timeout_sec').value),
            fallback_to_rule=bool(self.get_parameter('fallback_to_rule').value),
            max_history=int(self.get_parameter('max_history').value),
        )
        self._client = LLMClient(config)
        self._gate = TriggerGate(
            surprise_threshold=float(self.get_parameter('surprise_threshold').value),
            cooldown_sec=float(self.get_parameter('cooldown_sec').value),
            keepalive_interval_sec=float(
                self.get_parameter('keepalive_interval_sec').value
            ),
        )
        self._latest_surprise = 0.0

        self._pub = self.create_publisher(String, '/robot_response', 10)
        self._desc_sub = self.create_subscription(
            String,
            '/tactile_description',
            self._on_description,
            10,
        )
        self._surprise_sub = self.create_subscription(
            Float32,
            '/tactile_surprise',
            self._on_surprise,
            10,
        )

        active = resolve_backend(config.backend, config.api_key_env)
        self.get_logger().info(
            'llm_responder started (backend=%s, language=%s, keepalive=%.1fs)'
            % (active, config.language, self._gate.keepalive_interval_sec)
        )

    def _on_surprise(self, msg: Float32) -> None:
        """Record the latest sanitized scalar tactile prediction error."""
        value = float(msg.data)
        if not math.isfinite(value):
            self._latest_surprise = 0.0
        else:
            self._latest_surprise = max(0.0, min(1.0, value))

    def _on_description(self, msg: String) -> None:
        """Evaluate the trigger gate and publish a generated robot reply."""
        text = str(msg.data)
        now_sec = self.get_clock().now().nanoseconds * 1e-9
        should_call, reason = self._gate.should_trigger(
            text=text,
            timestamp=now_sec,
            latest_surprise=self._latest_surprise,
        )
        if not should_call:
            return

        reply, used_backend, warning = self._client.generate(text)
        if warning:
            self.get_logger().warning(warning)

        out_msg = String()
        out_msg.data = reply
        self._pub.publish(out_msg)
        self.get_logger().info(
            '[%s|%s] %s -> %s' % (reason, used_backend, text.strip(), reply)
        )


def main(args=None) -> None:
    """Run the llm_responder node."""
    rclpy.init(args=args)
    node = LLMResponderNode()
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
