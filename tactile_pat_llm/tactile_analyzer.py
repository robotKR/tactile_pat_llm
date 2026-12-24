# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause
"""Spatiotemporal tactile analyzer with prediction error estimation."""

from collections import deque
from dataclasses import dataclass
import math
from typing import Deque, List, Optional, Sequence, Tuple


def _sanitize_value(value: float) -> float:
    """Replace non-finite or negative pressure readings with zero."""
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(numeric) or numeric < 0.0:
        return 0.0
    return numeric


def _infer_grid_shape(
    length: int,
    rows: int = 0,
    cols: int = 0,
    layout_dims: Optional[Sequence[int]] = None,
) -> Tuple[int, int]:
    """Infer 2D grid shape from metadata, parameters, or length."""
    if layout_dims is not None and len(layout_dims) >= 2:
        dim_r = int(layout_dims[0])
        dim_c = int(layout_dims[1])
        if dim_r > 0 and dim_c > 0 and dim_r * dim_c == length:
            return dim_r, dim_c

    if rows > 0 and cols > 0 and rows * cols == length:
        return rows, cols

    root = int(math.isqrt(length))
    for candidate in range(root, 0, -1):
        if length % candidate == 0:
            return candidate, length // candidate
    return 1, length


def parse_pressure_grid(
    data: Sequence[float],
    rows: int = 0,
    cols: int = 0,
    layout_dims: Optional[Sequence[int]] = None,
) -> Tuple[List[List[float]], int, int]:
    """Convert flat pressure readings into a sanitized 2D grid."""
    if not data:
        return [], 0, 0

    cleaned = [_sanitize_value(v) for v in data]
    grid_rows, grid_cols = _infer_grid_shape(
        len(cleaned),
        rows=rows,
        cols=cols,
        layout_dims=layout_dims,
    )
    grid = [
        cleaned[r * grid_cols:(r + 1) * grid_cols]
        for r in range(grid_rows)
    ]
    return grid, grid_rows, grid_cols


def _classify_region(
    cop_row: float,
    cop_col: float,
    active_ratio: float,
) -> str:
    """Map normalized center of pressure and active area to a head region."""
    if active_ratio >= 0.72:
        return 'whole'
    if cop_row < 0.33:
        return 'front'
    if cop_row > 0.67:
        return 'back'
    if cop_col < 0.33:
        return 'left'
    if cop_col > 0.67:
        return 'right'
    return 'crown'


def _classify_intensity(norm_peak: float, norm_mean: float) -> str:
    """Classify contact strength from normalized peak and mean pressure."""
    score = 0.65 * norm_peak + 0.35 * norm_mean
    if score < 0.25:
        return 'gentle'
    if score < 0.55:
        return 'moderate'
    if score < 0.78:
        return 'firm'
    return 'strong'


def _classify_area(active_ratio: float) -> str:
    """Classify contact area from the ratio of active cells."""
    if active_ratio <= 0.25:
        return 'small'
    if active_ratio <= 0.60:
        return 'medium'
    return 'wide'


def _classify_direction(delta_row: float, delta_col: float) -> str:
    """Classify dominant movement direction across the head grid."""
    if abs(delta_row) >= abs(delta_col):
        if delta_row >= 0.0:
            return 'front_to_back'
        return 'back_to_front'
    if delta_col >= 0.0:
        return 'left_to_right'
    return 'right_to_left'


@dataclass
class FrameFeatures:
    """Summary features extracted from a single pressure array frame."""

    timestamp: float
    active_ratio: float
    mean_pressure: float
    peak_pressure: float
    cop_row: float
    cop_col: float
    region: str
    in_contact: bool


@dataclass
class TactileEvent:
    """High-level tactile interpretation and prediction error summary."""

    gesture: str
    region: str
    direction: str
    intensity: str
    area: str
    duration_sec: float
    pulse_count: int
    mean_pressure: float
    peak_pressure: float
    surprise: float
    is_surprising: bool


class TactileWindowAnalyzer:
    """Analyze pressure sequences with a simple prediction-error model."""

    def __init__(
        self,
        window_sec: float = 2.5,
        contact_threshold: float = 0.05,
        max_pressure: float = 1.0,
        surprise_threshold: float = 0.22,
    ) -> None:
        """Initialize sliding window and prediction thresholds."""
        self.window_sec = max(0.2, float(window_sec))
        self.contact_threshold = max(0.0, float(contact_threshold))
        self.max_pressure = max(1e-6, float(max_pressure))
        self.surprise_threshold = max(0.01, float(surprise_threshold))

        self._history: Deque[FrameFeatures] = deque()
        self._prev_frame: Optional[FrameFeatures] = None
        self._prev_vel: Tuple[float, float] = (0.0, 0.0)
        self._was_in_contact = False
        self._last_active_event: Optional[TactileEvent] = None

    def extract_features(
        self,
        grid: Sequence[Sequence[float]],
        timestamp: float,
    ) -> FrameFeatures:
        """Extract center of pressure, area, and pressure metrics."""
        if not grid or not grid[0]:
            return FrameFeatures(
                timestamp=timestamp,
                active_ratio=0.0,
                mean_pressure=0.0,
                peak_pressure=0.0,
                cop_row=0.5,
                cop_col=0.5,
                region='crown',
                in_contact=False,
            )

        rows = len(grid)
        cols = len(grid[0])
        total_cells = rows * cols
        total_pressure = 0.0
        peak_pressure = 0.0
        active_cells = 0
        weighted_row = 0.0
        weighted_col = 0.0

        for r_idx, row in enumerate(grid):
            norm_r = r_idx / (rows - 1) if rows > 1 else 0.5
            for c_idx, val in enumerate(row):
                norm_c = c_idx / (cols - 1) if cols > 1 else 0.5
                total_pressure += val
                if val > peak_pressure:
                    peak_pressure = val
                if val >= self.contact_threshold:
                    active_cells += 1
                weighted_row += val * norm_r
                weighted_col += val * norm_c

        active_ratio = active_cells / total_cells
        mean_pressure = total_pressure / total_cells
        in_contact = (
            peak_pressure >= self.contact_threshold and active_cells > 0
        )
        if total_pressure > 0.0:
            cop_row = weighted_row / total_pressure
            cop_col = weighted_col / total_pressure
        else:
            cop_row = 0.5
            cop_col = 0.5

        region = _classify_region(cop_row, cop_col, active_ratio)
        return FrameFeatures(
            timestamp=timestamp,
            active_ratio=active_ratio,
            mean_pressure=mean_pressure,
            peak_pressure=peak_pressure,
            cop_row=cop_row,
            cop_col=cop_col,
            region=region,
            in_contact=in_contact,
        )

    def _compute_surprise(self, frame: FrameFeatures) -> float:
        """Estimate prediction error against persistence and velocity."""
        if self._prev_frame is None:
            if not frame.in_contact:
                return 0.0
            norm_peak = min(1.0, frame.peak_pressure / self.max_pressure)
            return min(1.0, max(self.surprise_threshold, 0.5 + 0.5 * norm_peak))

        prev = self._prev_frame
        dt = max(0.0, min(0.5, frame.timestamp - prev.timestamp))

        # Predict the next frame stays near the previous contact state.
        pred_mean = prev.mean_pressure
        pred_area = prev.active_ratio
        pred_row = max(0.0, min(1.0, prev.cop_row + self._prev_vel[0] * dt))
        pred_col = max(0.0, min(1.0, prev.cop_col + self._prev_vel[1] * dt))

        contact_jump = 0.55 if frame.in_contact != prev.in_contact else 0.0
        mean_err = min(1.0, abs(frame.mean_pressure - pred_mean) / self.max_pressure)
        peak_err = min(1.0, abs(frame.peak_pressure - prev.peak_pressure) / self.max_pressure)
        area_err = min(1.0, abs(frame.active_ratio - pred_area))

        if frame.in_contact and prev.in_contact:
            cop_err = min(
                1.0,
                math.hypot(frame.cop_row - pred_row, frame.cop_col - pred_col),
            )
        else:
            cop_err = 0.0

        raw_error = (
            contact_jump
            + 0.45 * mean_err
            + 0.40 * peak_err
            + 0.30 * area_err
            + 0.65 * cop_err
        )
        return min(1.0, max(0.0, raw_error))

    def _update_predictor(self, frame: FrameFeatures) -> None:
        """Update stored previous frame and smoothed CoP velocity."""
        if self._prev_frame is not None:
            dt = frame.timestamp - self._prev_frame.timestamp
            if dt > 1e-3 and frame.in_contact and self._prev_frame.in_contact:
                inst_vr = (frame.cop_row - self._prev_frame.cop_row) / dt
                inst_vc = (frame.cop_col - self._prev_frame.cop_col) / dt
                # Clamp extreme spikes so single noisy frames do not diverge.
                inst_vr = max(-2.5, min(2.5, inst_vr))
                inst_vc = max(-2.5, min(2.5, inst_vc))
                alpha = 0.5
                self._prev_vel = (
                    alpha * inst_vr + (1.0 - alpha) * self._prev_vel[0],
                    alpha * inst_vc + (1.0 - alpha) * self._prev_vel[1],
                )
            else:
                self._prev_vel = (0.0, 0.0)
        self._prev_frame = frame

    def _prune_window(self, now: float) -> None:
        """Discard frames older than the sliding analysis window."""
        cutoff = now - self.window_sec
        while self._history and self._history[0].timestamp < cutoff:
            self._history.popleft()

    def _current_episode_frames(self) -> List[FrameFeatures]:
        """Return contiguous active contact frames from the end of history."""
        episode: List[FrameFeatures] = []
        for item in reversed(self._history):
            if not item.in_contact:
                break
            episode.append(item)
        episode.reverse()
        return episode

    def _count_short_pulses(self, max_pulse_sec: float = 0.55) -> int:
        """Count short discrete contact pulses inside the current window."""
        pulses = 0
        start_time: Optional[float] = None
        last_contact_time: Optional[float] = None
        for item in self._history:
            if item.in_contact:
                if start_time is None:
                    start_time = item.timestamp
                last_contact_time = item.timestamp
            elif start_time is not None and last_contact_time is not None:
                if last_contact_time - start_time <= max_pulse_sec:
                    pulses += 1
                start_time = None
                last_contact_time = None
        if start_time is not None and last_contact_time is not None:
            if last_contact_time - start_time <= max_pulse_sec:
                pulses += 1
        return pulses

    def _compute_motion_metrics(
        self,
        contact_frames: Sequence[FrameFeatures],
    ) -> Tuple[float, float, float, float]:
        """Return net displacement, path length, delta row, and delta col."""
        if len(contact_frames) < 2:
            return 0.0, 0.0, 0.0, 0.0

        first = contact_frames[0]
        last = contact_frames[-1]
        delta_row = last.cop_row - first.cop_row
        delta_col = last.cop_col - first.cop_col
        net_disp = math.hypot(delta_row, delta_col)

        path_length = 0.0
        for prev_f, curr_f in zip(contact_frames, contact_frames[1:]):
            path_length += math.hypot(
                curr_f.cop_row - prev_f.cop_row,
                curr_f.cop_col - prev_f.cop_col,
            )
        return net_disp, path_length, delta_row, delta_col

    def _compute_episode_duration(self) -> float:
        """Return duration of the current continuous contact episode."""
        if not self._history or not self._history[-1].in_contact:
            return 0.0
        end_time = self._history[-1].timestamp
        start_time = end_time
        for item in reversed(self._history):
            if not item.in_contact:
                break
            start_time = item.timestamp
        return max(0.0, end_time - start_time)

    def update(
        self,
        data: Sequence[float],
        timestamp: float,
        rows: int = 0,
        cols: int = 0,
        layout_dims: Optional[Sequence[int]] = None,
    ) -> TactileEvent:
        """Process one pressure array message and return a tactile event."""
        grid, _, _ = parse_pressure_grid(
            data,
            rows=rows,
            cols=cols,
            layout_dims=layout_dims,
        )
        frame = self.extract_features(grid, timestamp)
        surprise = self._compute_surprise(frame)
        is_surprising = surprise >= self.surprise_threshold

        self._history.append(frame)
        self._prune_window(timestamp)
        self._update_predictor(frame)

        # Case 1: No contact in the current frame.
        if not frame.in_contact:
            if self._was_in_contact:
                self._was_in_contact = False
                self._last_active_event = None
                return TactileEvent(
                    gesture='release',
                    region=frame.region,
                    direction='none',
                    intensity='none',
                    area='none',
                    duration_sec=0.0,
                    pulse_count=0,
                    mean_pressure=0.0,
                    peak_pressure=0.0,
                    surprise=surprise,
                    is_surprising=True,
                )
            return TactileEvent(
                gesture='idle',
                region=frame.region,
                direction='none',
                intensity='none',
                area='none',
                duration_sec=0.0,
                pulse_count=0,
                mean_pressure=0.0,
                peak_pressure=0.0,
                surprise=surprise,
                is_surprising=False,
            )

        # Case 2: Active contact in the current frame.
        self._was_in_contact = True
        episode_frames = self._current_episode_frames() or [frame]
        short_pulses = self._count_short_pulses()
        duration_sec = self._compute_episode_duration()

        mean_p = sum(f.mean_pressure for f in episode_frames) / len(episode_frames)
        peak_p = max(f.peak_pressure for f in episode_frames)
        avg_area = sum(f.active_ratio for f in episode_frames) / len(episode_frames)

        norm_peak = min(1.0, frame.peak_pressure / self.max_pressure)
        norm_mean = min(1.0, frame.mean_pressure / self.max_pressure)
        intensity = _classify_intensity(norm_peak, norm_mean)
        area = _classify_area(avg_area)

        net_disp, path_len, d_row, d_col = self._compute_motion_metrics(episode_frames)
        straightness = net_disp / path_len if path_len > 1e-4 else 1.0

        direction = 'none'
        if short_pulses >= 2 and net_disp < 0.25:
            gesture = 'pat'
        elif path_len >= 0.35 and straightness < 0.55:
            gesture = 'rub'
        elif net_disp >= 0.18 and straightness >= 0.55:
            gesture = 'stroke'
            direction = _classify_direction(d_row, d_col)
        elif norm_peak >= 0.75 and path_len < 0.25:
            gesture = 'press'
        elif duration_sec >= 0.6 and path_len < 0.25:
            gesture = 'hold'
        elif frame.active_ratio < 0.25 and duration_sec < 0.6:
            gesture = 'poke'
        else:
            gesture = 'touch'

        event = TactileEvent(
            gesture=gesture,
            region=frame.region,
            direction=direction,
            intensity=intensity,
            area=area,
            duration_sec=duration_sec,
            pulse_count=short_pulses if gesture == 'pat' else 0,
            mean_pressure=mean_p,
            peak_pressure=peak_p,
            surprise=surprise,
            is_surprising=is_surprising,
        )

        # Keep the previous active state when prediction error stays low
        # so the output remains stable until something meaningfully changes.
        if not is_surprising and self._last_active_event is not None:
            prev_ev = self._last_active_event
            if gesture == 'touch':
                gesture = prev_ev.gesture
                direction = prev_ev.direction
            if event.gesture == 'pat' or prev_ev.gesture in ('stroke', 'rub', 'pat'):
                if path_len >= 0.18 or short_pulses >= 2:
                    event.gesture = gesture
                else:
                    event.gesture = prev_ev.gesture
                if event.direction == 'none':
                    event.direction = prev_ev.direction

        self._last_active_event = event
        return event


_REGION_JA = {
    'front': '前頭部',
    'crown': '頭頂部',
    'back': '後頭部',
    'left': '頭の左側',
    'right': '頭の右側',
    'whole': '頭全体',
}

_REGION_EN = {
    'front': 'the forehead',
    'crown': 'the top of the head',
    'back': 'the back of the head',
    'left': 'the left side of the head',
    'right': 'the right side of the head',
    'whole': 'the entire head',
}

_DIRECTION_JA = {
    'front_to_back': '頭の前から後ろへ',
    'back_to_front': '頭の後ろから前へ',
    'left_to_right': '頭の左から右へ',
    'right_to_left': '頭の右から左へ',
}

_DIRECTION_EN = {
    'front_to_back': 'from front to back',
    'back_to_front': 'from back to front',
    'left_to_right': 'from left to right',
    'right_to_left': 'from right to left',
}

_INTENSITY_JA = {
    'gentle': 'そっと',
    'moderate': 'やさしく',
    'firm': 'しっかり',
    'strong': '強く',
}

_INTENSITY_LABEL_JA = {
    'gentle': '弱い',
    'moderate': 'ほどよい',
    'firm': 'しっかりめ',
    'strong': '強い',
}

_INTENSITY_EN = {
    'gentle': 'softly',
    'moderate': 'gently',
    'firm': 'firmly',
    'strong': 'strongly',
}

_AREA_JA = {
    'small': '指先で',
    'medium': '手のひらで',
    'wide': '手のひら全体で',
}

_AREA_LABEL_JA = {
    'small': '狭い',
    'medium': '中程度',
    'wide': '広い',
}

_AREA_EN = {
    'small': 'a narrow spot',
    'medium': 'a palm-sized area',
    'wide': 'a wide area',
}


def format_tactile_description(event: TactileEvent, language: str = 'ja') -> str:
    """Format a TactileEvent as a natural language description."""
    if event.gesture == 'idle':
        return ''

    lang = 'en' if language.lower().startswith('en') else 'ja'
    if lang == 'en':
        return _format_en(event)
    return _format_ja(event)


def _format_ja(event: TactileEvent) -> str:
    """Build a natural Japanese tactile description."""
    if event.gesture == 'release':
        return '頭から手が離れました。'

    prefix = '急に、' if event.is_surprising else ''
    region = _REGION_JA.get(event.region, '頭頂部')
    direction = _DIRECTION_JA.get(event.direction, '')
    intensity = _INTENSITY_JA.get(event.intensity, 'やさしく')
    intensity_label = _INTENSITY_LABEL_JA.get(event.intensity, 'ほどよい')
    area = _AREA_JA.get(event.area, '手のひらで')
    area_label = _AREA_LABEL_JA.get(event.area, '中程度')
    dur_text = f'{event.duration_sec:.1f}秒間' if event.duration_sec >= 0.3 else ''

    if event.gesture == 'stroke':
        place = direction if direction else region
        body = f'{place}、{area}{intensity}{dur_text}なでられています。'
    elif event.gesture == 'rub':
        body = f'{region}を{area}{intensity}{dur_text}わしゃわしゃとこすられています。'
    elif event.gesture == 'pat':
        body = (
            f'{region}を{area}{intensity}'
            f'{event.pulse_count}回ポンポンとたたかれています。'
        )
    elif event.gesture == 'press':
        body = f'{region}を{area}{intensity}{dur_text}押さえられています。'
    elif event.gesture == 'hold':
        body = f'{region}に{area}{intensity}{dur_text}手を添えられています。'
    elif event.gesture == 'poke':
        body = f'{region}を{area}{intensity}つつかれました。'
    else:
        body = f'{region}を{area}{intensity}触れられています。'

    return (
        f'{prefix}{body}'
        f'（強さ: {intensity_label}、接触範囲: {area_label}）'
    )


def _format_en(event: TactileEvent) -> str:
    """Build a natural English tactile description."""
    if event.gesture == 'release':
        return 'The hand left the head.'

    prefix = 'Suddenly, ' if event.is_surprising else ''
    region = _REGION_EN.get(event.region, 'the top of the head')
    direction = _DIRECTION_EN.get(event.direction, '')
    intensity = _INTENSITY_EN.get(event.intensity, 'gently')
    area = _AREA_EN.get(event.area, 'a palm-sized area')
    dur_text = f' for {event.duration_sec:.1f} seconds' if event.duration_sec >= 0.3 else ''

    if event.gesture == 'stroke':
        dir_text = f' {direction}' if direction else ''
        body = f'the head is being stroked {intensity}{dir_text}{dur_text}.'
    elif event.gesture == 'rub':
        body = f'{region} is being rubbed {intensity}{dur_text}.'
    elif event.gesture == 'pat':
        body = f'{region} is being patted {intensity} {event.pulse_count} times.'
    elif event.gesture == 'press':
        body = f'{region} is being pressed {intensity}{dur_text}.'
    elif event.gesture == 'hold':
        body = f'a hand is resting {intensity} on {region}{dur_text}.'
    elif event.gesture == 'poke':
        body = f'{region} was poked {intensity}.'
    else:
        body = f'{region} is being touched {intensity}.'

    sentence = f'{prefix}{body}'
    return sentence[0].upper() + sentence[1:] + f' (intensity: {event.intensity}, area: {area})'
