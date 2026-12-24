# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause
"""Unit tests for tactile_analyzer and prediction error calculation."""

import math

from tactile_pat_llm.tactile_analyzer import (
    format_tactile_description,
    parse_pressure_grid,
    TactileWindowAnalyzer,
)


def _gaussian_frame(
    rows: int,
    cols: int,
    center_r: float,
    center_c: float,
    amplitude: float = 0.6,
    sigma: float = 0.7,
) -> list[float]:
    """Generate a synthetic 2D Gaussian pressure frame."""
    values: list[float] = []
    for r_idx in range(rows):
        for c_idx in range(cols):
            dist_sq = (r_idx - center_r) ** 2 + (c_idx - center_c) ** 2
            values.append(amplitude * math.exp(-dist_sq / (2.0 * sigma * sigma)))
    return values


def test_parse_pressure_grid_shapes_and_sanitization() -> None:
    """Parse explicit, inferred, empty, and noisy pressure arrays safely."""
    grid, rows, cols = parse_pressure_grid(
        [0.1, -2.0, float('nan'), float('inf'), 0.5, 1.8],
        layout_dims=[2, 3],
    )
    assert (rows, cols) == (2, 3)
    assert grid[0] == [0.1, 0.0, 0.0]
    assert grid[1] == [0.0, 0.5, 1.8]

    grid_sq, r_sq, c_sq = parse_pressure_grid([0.2] * 9)
    assert (r_sq, c_sq) == (3, 3)
    assert len(grid_sq) == 3

    grid_prime, r_p, c_p = parse_pressure_grid([0.0, 0.4, 0.6, 0.0, 0.0])
    assert (r_p, c_p) == (1, 5)
    assert len(grid_prime[0]) == 5

    empty_grid, r_e, c_e = parse_pressure_grid([])
    assert empty_grid == []
    assert (r_e, c_e) == (0, 0)

    single_grid, r_s, c_s = parse_pressure_grid([0.7])
    assert (r_s, c_s) == (1, 1)
    assert single_grid == [[0.7]]


def test_idle_and_single_shot_touch() -> None:
    """Stay idle without contact and react to a single-frame touch."""
    analyzer = TactileWindowAnalyzer()
    ev_idle = analyzer.update([0.0] * 16, timestamp=0.0, rows=4, cols=4)
    assert ev_idle.gesture == 'idle'
    assert ev_idle.surprise == 0.0
    assert format_tactile_description(ev_idle, 'ja') == ''

    ev_touch = analyzer.update(
        [0.0, 0.0, 0.0, 0.0,
         0.0, 0.4, 0.4, 0.0,
         0.0, 0.4, 0.4, 0.0,
         0.0, 0.0, 0.0, 0.0],
        timestamp=0.5,
        rows=4,
        cols=4,
    )
    assert ev_touch.is_surprising is True
    assert ev_touch.surprise >= analyzer.surprise_threshold
    assert '触れ' in format_tactile_description(ev_touch, 'ja')
    assert 'touch' in format_tactile_description(ev_touch, 'en').lower()


def test_stroke_direction_and_prediction_error() -> None:
    """Detect front-to-back stroke with high onset and low steady surprise."""
    analyzer = TactileWindowAnalyzer(surprise_threshold=0.22)
    surprises: list[float] = []
    last_ev = None
    for i in range(12):
        t = i * 0.1
        cr = 0.2 + (2.6 * i / 11.0)
        frame = _gaussian_frame(4, 4, cr, 1.5, amplitude=0.5, sigma=0.8)
        last_ev = analyzer.update(frame, timestamp=t, rows=4, cols=4)
        surprises.append(last_ev.surprise)

    assert last_ev is not None
    assert last_ev.gesture == 'stroke'
    assert last_ev.direction == 'front_to_back'
    assert surprises[0] >= 0.22
    assert min(surprises[4:]) < 0.22
    assert '前から後ろ' in format_tactile_description(last_ev, 'ja')
    assert 'front to back' in format_tactile_description(last_ev, 'en')


def test_left_to_right_stroke() -> None:
    """Detect horizontal left-to-right stroking motion."""
    analyzer = TactileWindowAnalyzer()
    ev = None
    for i in range(10):
        cc = 0.2 + (2.6 * i / 9.0)
        frame = _gaussian_frame(4, 4, 1.5, cc, amplitude=0.5, sigma=0.8)
        ev = analyzer.update(frame, timestamp=i * 0.1, rows=4, cols=4)
    assert ev is not None
    assert ev.gesture == 'stroke'
    assert ev.direction == 'left_to_right'


def test_rub_detection() -> None:
    """Detect back-and-forth rubbing motion from high path, low displacement."""
    analyzer = TactileWindowAnalyzer()
    ev = None
    for i in range(20):
        t = i * 0.1
        cc = 1.5 + 1.1 * math.sin(2.0 * math.pi * 1.2 * t)
        frame = _gaussian_frame(4, 4, 1.5, cc, amplitude=0.55, sigma=0.7)
        ev = analyzer.update(frame, timestamp=t, rows=4, cols=4)
    assert ev is not None
    assert ev.gesture == 'rub'
    assert 'わしゃわしゃ' in format_tactile_description(ev, 'ja')


def test_pat_detection() -> None:
    """Detect repeated patting pulses within the sliding window."""
    analyzer = TactileWindowAnalyzer()
    ev = None
    for i in range(15):
        t = i * 0.1
        active = (i % 6) in (1, 2)
        amp = 0.45 if active else 0.0
        frame = _gaussian_frame(4, 4, 1.5, 1.5, amplitude=amp, sigma=0.8)
        ev = analyzer.update(frame, timestamp=t, rows=4, cols=4)
    assert ev is not None
    assert ev.gesture == 'pat'
    assert ev.pulse_count >= 2
    assert 'ポンポン' in format_tactile_description(ev, 'ja')


def test_press_poke_hold_and_release_with_surprise_spike() -> None:
    """Detect press, poke, hold, release, and sudden pressure spikes."""
    # Hold then sudden strong press -> surprise spike.
    analyzer = TactileWindowAnalyzer()
    ev = None
    for i in range(10):
        frame = _gaussian_frame(4, 4, 1.5, 1.5, amplitude=0.4, sigma=0.9)
        ev = analyzer.update(frame, timestamp=i * 0.1, rows=4, cols=4)
    assert ev is not None
    assert ev.gesture == 'hold'

    strong = _gaussian_frame(4, 4, 1.5, 1.5, amplitude=1.0, sigma=1.2)
    ev_press = analyzer.update(strong, timestamp=1.0, rows=4, cols=4)
    assert ev_press.gesture == 'press'
    assert ev_press.is_surprising is True
    assert '急に、' in format_tactile_description(ev_press, 'ja')

    ev_release = analyzer.update([0.0] * 16, timestamp=1.1, rows=4, cols=4)
    assert ev_release.gesture == 'release'
    assert ev_release.is_surprising is True
    assert '離れ' in format_tactile_description(ev_release, 'ja')

    # Narrow single-cell touch -> poke.
    poke_analyzer = TactileWindowAnalyzer()
    poke_frame = [0.0] * 16
    poke_frame[5] = 0.5
    ev_poke = poke_analyzer.update(poke_frame, timestamp=0.0, rows=4, cols=4)
    assert ev_poke.gesture == 'poke'
    assert 'つつかれ' in format_tactile_description(ev_poke, 'ja')


def test_repeated_strokes_with_lift_never_misclassify() -> None:
    """Keep repeated long strokes separated by lifts from turning into rub or pat."""
    analyzer = TactileWindowAnalyzer()
    gestures: list[str] = []
    for i in range(90):
        t = i * 0.1
        cycle = t % 3.0
        if cycle < 1.8:
            cr = (cycle / 1.8) * 3.0
            amp = 0.55
        else:
            cr = 0.0
            amp = 0.0
        frame = _gaussian_frame(4, 4, cr, 1.5, amplitude=amp, sigma=0.85)
        ev = analyzer.update(frame, timestamp=t, rows=4, cols=4)
        gestures.append(ev.gesture)

    assert 'stroke' in gestures
    assert 'rub' not in gestures
    assert 'pat' not in gestures
