# tactile_pat_llm

[![test](https://github.com/robotKR/tactile_pat_llm/actions/workflows/test.yml/badge.svg)](https://github.com/robotKR/tactile_pat_llm/actions/workflows/test.yml)

ロボットの頭部に配置した圧力センサアレイの時系列入力を自然言語の触覚描写へ変換し、LLM を用いてロボットの返答を生成する ROS 2 パッケージです。

## 概要

圧力センサの配列データから「場所」「強さ」「接触範囲」「動き（なでる・こする・ポンポンとたたく・手を添える・つつく・押さえる・手を離す）」を解析し、簡単な予測誤差（サプライズ度）を算出します。

- `tactile_narrator` は予測誤差が小さい間は直前の触覚描写を維持して流し続け、予測が外れた瞬間（触れ始め・動きや強さの急変・離脱）に新しい描写へ即座に切り替えます。
- `llm_responder` は描写の変化や予測誤差の急増時に即座に LLM を呼び出し、同じ触覚が続く間は `keepalive_interval_sec` ごとに自然な間隔で反応を返します。API キーや Ollama が未設定の場合は内蔵のルールベース応答へ自動的にフォールバックします。
- `pressure_simulator` を同梱しているため、実機の圧力センサがなくても動作確認できます。

```text
pressure_simulator (or real sensor)
  └── /head_pressure (std_msgs/msg/Float32MultiArray)
        ▼
tactile_narrator
  ├── /tactile_description (std_msgs/msg/String)
  └── /tactile_surprise (std_msgs/msg/Float32)
        ▼
llm_responder
  └── /robot_response (std_msgs/msg/String)
```

## 動作確認環境

- OS: Ubuntu 24.04
- ROS 2: Jazzy

GitHub Actions（`.github/workflows/test.yml`）でも上記と同一の Ubuntu 24.04 + ROS 2 Jazzy 環境で自動テストを実行しています。

## 必要なソフトウェア

ROS 2 パッケージ以外の追加 Python ライブラリ（`pip` 依存）は不要です。

- ROS 2 依存パッケージ（`package.xml` に記載）: `rclpy`、`std_msgs`、`launch`、`launch_ros`
- テスト・Lint 依存パッケージ: `ament_copyright`、`ament_flake8`、`ament_pep257`、`python3-pytest`
- LLM バックエンドを使う場合（任意）:
  - OpenAI 互換 API: 環境変数 `OPENAI_API_KEY`
  - Google Gemini API: 環境変数 `GEMINI_API_KEY`
  - Ollama（ローカル LLM）: ローカルで起動した Ollama サーバ（環境変数 `OLLAMA_HOST`、既定値 `http://localhost:11434`）

## ノードとトピック

### `tactile_narrator`

圧力センサアレイの時系列データを解析し、自然言語の触覚描写と予測誤差を配信するノードです。`layout.dim` が未指定の配列や非正方配列、空配列、`NaN`・負値を含む入力でも安全に動作します。

- サブスクライブするトピック
  - `/head_pressure`（`std_msgs/msg/Float32MultiArray`）: 2 次元圧力センサアレイを 1 次元化した値（行 = 前から後ろ、列 = 左から右）
- パブリッシュするトピック
  - `/tactile_description`（`std_msgs/msg/String`）: 現在の触覚を表す自然言語テキスト
  - `/tactile_surprise`（`std_msgs/msg/Float32`）: 直前フレームからの予測誤差スコア（`0.0`〜`1.0`）
- 主なパラメータ
  - `rows`（既定値: `0`）: グリッド行数（`0` の場合は `layout.dim` または要素数から自動推定）
  - `cols`（既定値: `0`）: グリッド列数（`0` の場合は自動推定）
  - `contact_threshold`（既定値: `0.05`）: 接触とみなす圧力の閾値
  - `max_pressure`（既定値: `1.0`）: 強さ判定に使う基準最大圧力
  - `window_sec`（既定値: `2.5`）: ジェスチャ解析のスライディングウィンドウ長（秒）
  - `surprise_threshold`（既定値: `0.22`）: 予測誤差が大きいと判定する閾値
  - `publish_interval_sec`（既定値: `1.0`）: 継続接触中に状態を流し続ける間隔（秒）
  - `language`（既定値: `ja`）: 出力言語（`ja` または `en`）
  - `publish_release`（既定値: `true`）: 手が離れた際に通知するかどうか

### `llm_responder`

自然言語の触覚描写と予測誤差を受け取り、LLM または内蔵ルールベース応答でロボットの返答を生成するノードです。

- サブスクライブするトピック
  - `/tactile_description`（`std_msgs/msg/String`）: 触覚の自然言語描写（任意の文字列にも対応）
  - `/tactile_surprise`（`std_msgs/msg/Float32`）: 予測誤差スコア
- パブリッシュするトピック
  - `/robot_response`（`std_msgs/msg/String`）: 生成されたロボットの返答
- 主なパラメータ
  - `backend`（既定値: `auto`）: `auto`、`openai`、`gemini`、`ollama`、`rule` のいずれか（`auto` は環境変数から自動選択）
  - `model`（既定値: `""`）: 使用するモデル名の上書き（空文字時はバックエンド既定値）
  - `api_url`（既定値: `""`）: API エンドポイント URL の上書き（OpenAI 互換サーバ利用時など）
  - `api_key_env`（既定値: `""`）: API キーを参照する環境変数名の上書き
  - `system_prompt`（既定値: `""`）: ロボットの口調・役割を指定するシステムプロンプト
  - `language`（既定値: `ja`）: 応答言語（`ja` または `en`）
  - `timeout_sec`（既定値: `15.0`）: HTTP 通信タイムアウト（秒）
  - `fallback_to_rule`（既定値: `true`）: API エラー時にルールベース応答へフォールバックするか
  - `max_history`（既定値: `6`）: LLM へ渡す直近の会話ターン数
  - `surprise_threshold`（既定値: `0.22`）: 即時呼び出しする予測誤差の閾値
  - `cooldown_sec`（既定値: `0.3`）: 連続呼び出しを抑える最短間隔（秒）
  - `keepalive_interval_sec`（既定値: `4.5`）: 同じ接触が継続している間に再応答する間隔（秒）

### `pressure_simulator`

実機なしで動作確認するための擬似的な 4×4 圧力センサアレイ配信ノードです。

- パブリッシュするトピック
  - `/head_pressure`（`std_msgs/msg/Float32MultiArray`）: 擬似圧力データ
- 主なパラメータ
  - `rows`（既定値: `4`）: グリッド行数
  - `cols`（既定値: `4`）: グリッド列数
  - `rate_hz`（既定値: `10.0`）: 配信周波数（Hz）
  - `pattern`（既定値: `demo`）: `demo`、`stroke`、`pat`、`rub`、`hold`、`poke`、`press`、`idle` のいずれか
  - `noise_std`（既定値: `0.01`）: 擬似ノイズの標準偏差

## 使い方

### 1. シミュレータ込みで一括起動する

```bash
$ ros2 launch tactile_pat_llm tactile_pat_llm.launch.py
```

出力例:

```text
[tactile_narrator-1] [INFO] [tactile_narrator]: [surprise=0.73] 急に、前頭部を手のひらでやさしく触れられています。（強さ: ほどよい、接触範囲: 中程度）
[llm_responder-2] [INFO] [llm_responder]: [initial|rule] 急に、前頭部を手のひらでやさしく触れられています。（強さ: ほどよい、接触範囲: 中程度） -> あっ、触ってくれたんだね。こんにちは！
```

特定の動作パターンを指定して起動する場合:

```bash
$ ros2 launch tactile_pat_llm tactile_pat_llm.launch.py pattern:=stroke backend:=rule
```

実機センサを使う場合（シミュレータ無効）:

```bash
$ ros2 launch tactile_pat_llm tactile_pat_llm.launch.py use_simulator:=false
```

### 2. 各ノードを個別に起動して手動入力する

別々のターミナルで `tactile_narrator` と `llm_responder` を起動し、`/head_pressure` に任意の配列を流します。

```bash
$ ros2 run tactile_pat_llm tactile_narrator
```

```bash
$ ros2 run tactile_pat_llm llm_responder --ros-args -p backend:=rule
```

```bash
$ ros2 topic pub --once /head_pressure std_msgs/msg/Float32MultiArray "{data: [0.0, 0.8, 0.6, 0.0]}"
```

出力は別ターミナルの `ros2 topic echo` で確認できます。

```bash
$ ros2 topic echo /tactile_description
```

出力例:

```text
data: '急に、頭頂部を手のひらでしっかり押さえられています。（強さ: しっかりめ、接触範囲: 中程度）'
---
```

```bash
$ ros2 topic echo /robot_response
```

出力例:

```text
data: うっ、ちょっと強いよ。もう少しやさしくしてくれるとうれしいな。
---
```

### 3. LLM バックエンドを切り替える

OpenAI API を使う場合:

```bash
$ export OPENAI_API_KEY="your-api-key"
$ ros2 run tactile_pat_llm llm_responder --ros-args -p backend:=openai -p model:=gpt-4o-mini
```

Google Gemini API を使う場合:

```bash
$ export GEMINI_API_KEY="your-api-key"
$ ros2 run tactile_pat_llm llm_responder --ros-args -p backend:=gemini -p model:=gemini-2.5-flash
```

ローカルの Ollama を使う場合:

```bash
$ ros2 run tactile_pat_llm llm_responder --ros-args -p backend:=ollama -p model:=llama3.2
```

英語出力に切り替える場合:

```bash
$ ros2 launch tactile_pat_llm tactile_pat_llm.launch.py language:=en pattern:=pat
```

### 4. テストを実行する

パッケージルートディレクトリで次のコマンドを実行すると、一時ワークスペースへのビルド、SPDX ヘッダ検査、単体テスト、`ament_copyright`、`ament_flake8`、`ament_pep257`、およびノード間通信テストが一括で実行されます。

```bash
$ bash ./test/test.bash
```

出力例:

```text
=== 1. Check SPDX headers on all code and script files ===
OK: 12 files have matching SPDX headers
...
ALL TESTS PASSED
```

## 著作権・ライセンス

このパッケージは 3 条項 BSD ライセンス（`BSD-3-Clause`）のもとで公開されています。詳細は [LICENSE](LICENSE) を参照してください。

- © 2026 Kaito Kondo
