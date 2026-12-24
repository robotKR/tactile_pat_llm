#!/bin/bash
# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause

set -u

export LC_ALL=C.UTF-8
export LANG=C.UTF-8
export PYTHONIOENCODING=utf-8
export PYTHONUNBUFFERED=1
export NO_PROXY="127.0.0.1,localhost"
export no_proxy="127.0.0.1,localhost"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
TMP_WS="$(mktemp -d)"
PIDS=()

stop_pids() {
  for pid in "${PIDS[@]:-}"; do
    if [ -n "${pid}" ] && kill -0 "${pid}" 2>/dev/null; then
      kill -INT -"${pid}" 2>/dev/null || kill -INT "${pid}" 2>/dev/null || true
    fi
  done
  sleep 1.0
  for pid in "${PIDS[@]:-}"; do
    if [ -n "${pid}" ] && kill -0 "${pid}" 2>/dev/null; then
      kill -TERM -"${pid}" 2>/dev/null || kill -TERM "${pid}" 2>/dev/null || true
      wait "${pid}" 2>/dev/null || true
    fi
  done
  if command -v pkill >/dev/null 2>&1; then
    pkill -TERM -f "lib/tactile_pat_llm/(tactile_narrator|llm_responder|pressure_simulator)" 2>/dev/null || true
  fi
  PIDS=()
}

cleanup() {
  stop_pids
  rm -rf "${TMP_WS}"
}
trap cleanup EXIT

fail() {
  echo "FAIL: $1" >&2
  exit 1
}

echo "=== 1. Check SPDX headers on all code and script files ==="
python3 - "${PKG_DIR}" <<'EOF' || fail "SPDX header check failed"
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
targets = []
for pattern in ("*.py", "*.cfg", "*.bash"):
    for path in root.rglob(pattern):
        rel_parts = path.relative_to(root).parts
        if any(part.startswith(".") or part in ("build", "install", "log", "__pycache__") for part in rel_parts):
            continue
        targets.append(path)

assert targets, "No source files found"
for path in sorted(targets):
    head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:5])
    if "SPDX-FileCopyrightText: 2026 Kaito Kondo" not in head:
        raise SystemExit(f"Missing SPDX-FileCopyrightText in {path}")
    if "SPDX-License-Identifier: BSD-3-Clause" not in head:
        raise SystemExit(f"Missing SPDX-License-Identifier in {path}")
print(f"OK: {len(targets)} files have matching SPDX headers")
EOF

echo "=== 2. Build package in isolated ROS 2 Jazzy workspace ==="
mkdir -p "${TMP_WS}/src"
cp -a "${PKG_DIR}" "${TMP_WS}/src/tactile_pat_llm"
rm -rf "${TMP_WS}/src/tactile_pat_llm/.git"

set +u
source /opt/ros/jazzy/setup.bash
set -u

cd "${TMP_WS}"
colcon build --packages-select tactile_pat_llm || fail "colcon build failed"

set +u
source "${TMP_WS}/install/setup.bash"
set -u

echo "=== 3. Run Python unit tests ==="
cd "${PKG_DIR}"
python3 -m pytest test/test_tactile_analyzer.py test/test_llm_client.py -v \
  || fail "pytest failed"

echo "=== 4. Run ROS 2 lint checks ==="
ament_copyright "${PKG_DIR}/tactile_pat_llm" "${PKG_DIR}/launch" "${PKG_DIR}/test" "${PKG_DIR}/setup.py" \
  || fail "ament_copyright failed"
ament_flake8 "${PKG_DIR}/tactile_pat_llm" "${PKG_DIR}/launch" "${PKG_DIR}/test" "${PKG_DIR}/setup.py" \
  || fail "ament_flake8 failed"
ament_pep257 "${PKG_DIR}/tactile_pat_llm" "${PKG_DIR}/launch" "${PKG_DIR}/test" \
  || fail "ament_pep257 failed"

echo "=== 5. Integration test: ros2 launch full pipeline (stroke, rule) ==="
export ROS_DOMAIN_ID=42
export ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST

SURPRISE_LOG="${TMP_WS}/surprise.log"
DESC_LOG="${TMP_WS}/desc.log"
RESP_LOG="${TMP_WS}/resp.log"

timeout --signal=INT 15s ros2 topic echo --full-length /tactile_surprise std_msgs/msg/Float32 > "${SURPRISE_LOG}" 2>&1 &
PIDS+=($!)
timeout --signal=INT 15s ros2 topic echo --full-length /tactile_description std_msgs/msg/String > "${DESC_LOG}" 2>&1 &
PIDS+=($!)
timeout --signal=INT 15s ros2 topic echo --full-length /robot_response std_msgs/msg/String > "${RESP_LOG}" 2>&1 &
PIDS+=($!)
sleep 1.5

setsid ros2 launch tactile_pat_llm tactile_pat_llm.launch.py \
  pattern:=stroke backend:=rule language:=ja > "${TMP_WS}/launch.log" 2>&1 &
PIDS+=($!)

for _ in $(seq 1 20); do
  if grep -q "なで" "${DESC_LOG}" && grep -q "data:" "${RESP_LOG}" && grep -q "data:" "${SURPRISE_LOG}"; then
    break
  fi
  sleep 0.5
done
stop_pids

grep -q "data:" "${SURPRISE_LOG}" || { cat "${SURPRISE_LOG}"; cat "${TMP_WS}/launch.log"; fail "No /tactile_surprise output"; }
grep -q "なで" "${DESC_LOG}" || { cat "${DESC_LOG}"; cat "${TMP_WS}/launch.log"; fail "No stroking description on /tactile_description"; }
grep -q "data:" "${RESP_LOG}" || { cat "${RESP_LOG}"; cat "${TMP_WS}/launch.log"; fail "No /robot_response output"; }
echo "OK: launch pipeline produced surprise, description, and response"

echo "=== 6. Integration test: ros2 run with unexpected inputs ==="
export ROS_DOMAIN_ID=43
DESC_EDGE="${TMP_WS}/desc_edge.log"
RESP_EDGE="${TMP_WS}/resp_edge.log"

setsid ros2 run tactile_pat_llm tactile_narrator > "${TMP_WS}/narrator_edge.log" 2>&1 &
NARR_PID=$!
PIDS+=("${NARR_PID}")
setsid ros2 run tactile_pat_llm llm_responder --ros-args -p backend:=rule > "${TMP_WS}/resp_node.log" 2>&1 &
RESP_PID=$!
PIDS+=("${RESP_PID}")

timeout --signal=INT 20s ros2 topic echo --full-length /tactile_description std_msgs/msg/String > "${DESC_EDGE}" 2>&1 &
PIDS+=($!)
timeout --signal=INT 20s ros2 topic echo --full-length /robot_response std_msgs/msg/String > "${RESP_EDGE}" 2>&1 &
PIDS+=($!)
sleep 2.0

# Empty array must not crash narrator.
ros2 topic pub --once /head_pressure std_msgs/msg/Float32MultiArray "{data: []}" > /dev/null
sleep 0.5
kill -0 "${NARR_PID}" 2>/dev/null || fail "tactile_narrator crashed on empty array"

# Non-square 5-element array with negative and >1.0 values.
ros2 topic pub --once /head_pressure std_msgs/msg/Float32MultiArray "{data: [-1.0, 0.0, 2.5, 0.0, 0.0]}" > /dev/null
sleep 1.0
kill -0 "${NARR_PID}" 2>/dev/null || fail "tactile_narrator crashed on non-square/out-of-range array"

# Flat 4-element array without layout.dim.
ros2 topic pub --once /head_pressure std_msgs/msg/Float32MultiArray "{data: [0.0, 0.8, 0.6, 0.0]}" > /dev/null
sleep 1.0

# Direct arbitrary string to /tactile_description.
ros2 topic pub -r 2 -t 3 /tactile_description std_msgs/msg/String "{data: '未知のテスト入力123'}" > /dev/null
for _ in $(seq 1 10); do
  if grep -q "未知のテスト入力123" "${RESP_EDGE}"; then
    break
  fi
  sleep 0.5
done
stop_pids

grep -q "data:" "${DESC_EDGE}" || { cat "${DESC_EDGE}"; fail "No edge-case /tactile_description output"; }
grep -q "未知のテスト入力123" "${RESP_EDGE}" || { cat "${DESC_EDGE}"; cat "${RESP_EDGE}"; cat "${TMP_WS}/resp_node.log"; fail "llm_responder did not handle arbitrary string"; }
echo "OK: nodes handled empty, out-of-range, non-square, and arbitrary inputs"

echo "=== 7. Integration test: live mock OpenAI HTTP server ==="
export ROS_DOMAIN_ID=44
MOCK_PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')"
python3 - "${MOCK_PORT}" > "${TMP_WS}/mock_http.log" 2>&1 <<'EOF' &
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

port = int(sys.argv[1])

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        _ = self.rfile.read(length)
        payload = {"choices": [{"message": {"content": "mock-llm-reply-ok"}}]}
        data = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        return

HTTPServer(("127.0.0.1", port), Handler).serve_forever()
EOF
PIDS+=($!)
sleep 0.5

RESP_MOCK="${TMP_WS}/resp_mock.log"
setsid ros2 run tactile_pat_llm llm_responder --ros-args \
  -p backend:=openai \
  -p api_url:="http://127.0.0.1:${MOCK_PORT}/v1/chat/completions" \
  > "${TMP_WS}/llm_mock.log" 2>&1 &
PIDS+=($!)
timeout --signal=INT 12s ros2 topic echo --full-length /robot_response std_msgs/msg/String > "${RESP_MOCK}" 2>&1 &
PIDS+=($!)
sleep 2.0

ros2 topic pub -r 2 -t 3 /tactile_description std_msgs/msg/String "{data: '頭をやさしくなでられています。'}" > /dev/null
for _ in $(seq 1 12); do
  if grep -q "mock-llm-reply-ok" "${RESP_MOCK}"; then
    break
  fi
  sleep 0.5
done
stop_pids

grep -q "mock-llm-reply-ok" "${RESP_MOCK}" || { cat "${RESP_MOCK}"; cat "${TMP_WS}/llm_mock.log"; fail "llm_responder did not receive mock OpenAI reply"; }
echo "OK: llm_responder verified with live mock OpenAI HTTP server"

echo "=== 8. Integration test: English narration mode ==="
export ROS_DOMAIN_ID=45
DESC_EN="${TMP_WS}/desc_en.log"
setsid ros2 run tactile_pat_llm tactile_narrator --ros-args -p language:=en > "${TMP_WS}/narrator_en.log" 2>&1 &
PIDS+=($!)
timeout --signal=INT 12s ros2 topic echo --full-length /tactile_description std_msgs/msg/String > "${DESC_EN}" 2>&1 &
PIDS+=($!)
sleep 2.0

ros2 topic pub -r 2 -t 3 /head_pressure std_msgs/msg/Float32MultiArray \
  "{data: [0.0, 0.0, 0.0, 0.0, 0.0, 0.5, 0.5, 0.0, 0.0, 0.5, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0]}" > /dev/null
for _ in $(seq 1 10); do
  if grep -qi "head" "${DESC_EN}"; then
    break
  fi
  sleep 0.5
done
stop_pids

grep -qi "head" "${DESC_EN}" || { cat "${DESC_EN}"; fail "English narration mode did not output expected text"; }
echo "OK: English narration mode passed"

echo "ALL TESTS PASSED"
