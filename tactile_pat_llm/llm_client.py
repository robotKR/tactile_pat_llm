# SPDX-FileCopyrightText: 2026 Kaito Kondo
# SPDX-License-Identifier: BSD-3-Clause
"""Multi-backend LLM client and trigger gate for tactile robot responses."""

from collections import deque
from dataclasses import dataclass
import http.client
import json
import os
from typing import Deque, Dict, List, Optional, Tuple
import urllib.error
import urllib.request

DEFAULT_SYSTEM_PROMPT_JA = (
    'あなたは頭をなでられるのが好きなやさしいロボットです。'
    '入力として頭部の圧力センサから変換された触覚の説明文を受け取ります。'
    '日本語で1〜2文の自然な返答だけを出力してください。'
)

DEFAULT_SYSTEM_PROMPT_EN = (
    'You are a friendly robot that enjoys having its head patted. '
    'You receive a natural language description converted from head pressure sensors. '
    'Reply in 1 to 2 natural English sentences only.'
)


@dataclass
class LLMConfig:
    """Configuration for LLM backend selection and HTTP requests."""

    backend: str = 'auto'
    model: str = ''
    api_url: str = ''
    api_key_env: str = ''
    system_prompt: str = ''
    language: str = 'ja'
    timeout_sec: float = 15.0
    fallback_to_rule: bool = True
    max_history: int = 6


class TriggerGate:
    """Decide when to invoke the LLM based on changes, surprise, and keepalive."""

    def __init__(
        self,
        surprise_threshold: float = 0.22,
        cooldown_sec: float = 0.3,
        keepalive_interval_sec: float = 4.5,
    ) -> None:
        """Initialize gating thresholds for LLM calls."""
        self.surprise_threshold = max(0.0, float(surprise_threshold))
        self.cooldown_sec = max(0.0, float(cooldown_sec))
        self.keepalive_interval_sec = max(0.5, float(keepalive_interval_sec))
        self._last_text = ''
        self._last_call_time = -1.0

    @staticmethod
    def _is_release_message(text: str) -> bool:
        """Return True if the tactile text describes releasing contact."""
        lower = text.lower()
        return '離れ' in text or 'left the head' in lower

    def should_trigger(
        self,
        text: str,
        timestamp: float,
        latest_surprise: float = 0.0,
    ) -> Tuple[bool, str]:
        """Return (should_call, reason) for an incoming tactile description."""
        cleaned = text.strip()
        if not cleaned:
            return False, 'empty'

        if self._last_call_time < 0.0:
            self._last_text = cleaned
            self._last_call_time = timestamp
            return True, 'initial'

        elapsed = max(0.0, timestamp - self._last_call_time)
        is_release = self._is_release_message(cleaned)
        text_changed = cleaned != self._last_text

        # Do not repeatedly react to the exact same release message.
        if is_release and not text_changed:
            return False, 'release_repeat'

        if elapsed < self.cooldown_sec:
            return False, 'cooldown'

        if text_changed:
            self._last_text = cleaned
            self._last_call_time = timestamp
            return True, 'change'

        if latest_surprise >= self.surprise_threshold:
            self._last_text = cleaned
            self._last_call_time = timestamp
            return True, 'surprise'

        if elapsed >= self.keepalive_interval_sec:
            self._last_text = cleaned
            self._last_call_time = timestamp
            return True, 'keepalive'

        return False, 'suppressed'


def resolve_backend(requested: str, api_key_env: str = '') -> str:
    """Resolve 'auto' backend from environment variables."""
    name = requested.strip().lower()
    if name and name != 'auto':
        return name

    if api_key_env and os.environ.get(api_key_env):
        return 'openai'
    if os.environ.get('OPENAI_API_KEY'):
        return 'openai'
    if os.environ.get('GEMINI_API_KEY'):
        return 'gemini'
    if os.environ.get('OLLAMA_HOST'):
        return 'ollama'
    return 'rule'


class RuleResponder:
    """Offline rule-based fallback responder with gentle mood tracking."""

    def __init__(self, language: str = 'ja') -> None:
        """Initialize mood state and language."""
        self.language = 'en' if language.lower().startswith('en') else 'ja'
        self._affection = 0

    def reply(self, description: str) -> str:
        """Generate a warm robot reply for any tactile or arbitrary input."""
        text = description.strip()
        if not text:
            if self.language == 'en':
                return 'I am waiting quietly for your touch.'
            return 'そっと待っています。'

        if self.language == 'en':
            return self._reply_en(text)
        return self._reply_ja(text)

    def _reply_ja(self, text: str) -> str:
        """Generate a Japanese reply matching tactile nuance."""
        sudden = text.startswith('急に、')
        if '離れ' in text:
            return 'あ、もう行っちゃうの？またなでてね。'
        if 'わしゃわしゃ' in text or 'こす' in text:
            self._affection += 2
            return 'わあ、くすぐったいけどすごくうれしいな！'
        if 'ポンポン' in text or 'たたか' in text:
            self._affection += 1
            return 'えへへ、ポンポンしてくれるの好きだよ。'
        if 'なで' in text:
            self._affection += 2
            if sudden:
                return 'あっ、急になでてくれてびっくりしたけどうれしいな。'
            if self._affection >= 6:
                return 'ずっとやさしくなでてもらえて、とっても幸せだよ。'
            return 'ふふ、そのなで方とっても気持ちいいな。'
        if '押さえ' in text or '強く' in text:
            return 'うっ、ちょっと強いよ。もう少しやさしくしてくれるとうれしいな。'
        if 'つつか' in text:
            return 'あっ、つついたでしょ！くすぐったいよ。'
        if '手を添え' in text:
            self._affection += 1
            return 'あたたかい手だね。こうしていてもらうと安心するよ。'
        if '触れ' in text:
            self._affection += 1
            return 'あっ、触ってくれたんだね。こんにちは！'
        return f'「{text}」って感じたよ。そばにいてくれてありがとう。'

    def _reply_en(self, text: str) -> str:
        """Generate an English reply matching tactile nuance."""
        lower = text.lower()
        sudden = lower.startswith('suddenly,')
        if 'left the head' in lower or 'release' in lower:
            return 'Oh, leaving already? Come pat me again soon.'
        if 'rub' in lower:
            self._affection += 2
            return 'Whoa, that tickles, and it makes me really happy!'
        if 'pat' in lower:
            self._affection += 1
            return 'Hehe, I really like those gentle pats.'
        if 'strok' in lower:
            self._affection += 2
            if sudden:
                return 'Oh! That surprised me, and it feels really nice.'
            if self._affection >= 6:
                return 'Getting stroked like this makes me feel so cozy.'
            return 'Mmm, that feels so gentle and comforting.'
        if 'press' in lower or 'strong' in lower:
            return 'Oof, that is a bit strong. Please be a little gentler.'
        if 'pok' in lower:
            return 'Hey, you poked me! That tickles.'
        if 'resting' in lower or 'hold' in lower:
            self._affection += 1
            return 'Your hand feels warm. That makes me feel calm.'
        if 'touch' in lower:
            self._affection += 1
            return 'Oh, hello! Thanks for reaching out to me.'
        return f'I felt "{text}". Thanks for staying with me.'


class LLMClient:
    """HTTP client supporting OpenAI-compatible, Gemini, Ollama, and rule mode."""

    def __init__(self, config: LLMConfig) -> None:
        """Initialize client configuration, history, and rule fallback."""
        self.config = config
        self._language = 'en' if config.language.lower().startswith('en') else 'ja'
        self._history: Deque[Dict[str, str]] = deque(
            maxlen=max(0, int(config.max_history) * 2)
        )
        self._rule = RuleResponder(language=self._language)

    def _system_prompt(self) -> str:
        """Return configured or default system prompt."""
        if self.config.system_prompt.strip():
            return self.config.system_prompt.strip()
        if self._language == 'en':
            return DEFAULT_SYSTEM_PROMPT_EN
        return DEFAULT_SYSTEM_PROMPT_JA

    def _post_json(
        self,
        url: str,
        payload: Dict,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict:
        """Send an HTTP POST JSON request and decode the JSON response."""
        req_headers = {'Content-Type': 'application/json'}
        if headers:
            req_headers.update(headers)
        body = json.dumps(payload).encode('utf-8')
        request = urllib.request.Request(
            url,
            data=body,
            headers=req_headers,
            method='POST',
        )
        timeout = max(0.5, float(self.config.timeout_sec))
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8')
        return json.loads(raw)

    def _call_openai(self, prompt: str) -> str:
        """Invoke an OpenAI-compatible chat completions endpoint."""
        url = self.config.api_url.strip() or 'https://api.openai.com/v1/chat/completions'
        model = self.config.model.strip() or 'gpt-4o-mini'
        env_name = self.config.api_key_env.strip() or 'OPENAI_API_KEY'
        api_key = os.environ.get(env_name, '')

        headers: Dict[str, str] = {}
        if api_key:
            headers['Authorization'] = f'Bearer {api_key}'
        elif 'openai.com' in url:
            raise RuntimeError(f'Missing API key in environment variable {env_name}')

        messages: List[Dict[str, str]] = [
            {'role': 'system', 'content': self._system_prompt()}
        ]
        messages.extend(self._history)
        messages.append({'role': 'user', 'content': prompt})

        payload = {'model': model, 'messages': messages}
        data = self._post_json(url, payload, headers=headers)
        return str(data['choices'][0]['message']['content']).strip()

    def _call_gemini(self, prompt: str) -> str:
        """Invoke the Google Gemini REST generateContent endpoint."""
        model = self.config.model.strip() or 'gemini-2.5-flash'
        default_url = (
            'https://generativelanguage.googleapis.com/v1beta/models/'
            f'{model}:generateContent'
        )
        url = self.config.api_url.strip() or default_url
        env_name = self.config.api_key_env.strip() or 'GEMINI_API_KEY'
        api_key = os.environ.get(env_name, '')

        headers: Dict[str, str] = {}
        if api_key:
            headers['x-goog-api-key'] = api_key
        elif 'googleapis.com' in url:
            raise RuntimeError(f'Missing API key in environment variable {env_name}')

        contents = [
            {
                'role': 'model' if item['role'] == 'assistant' else 'user',
                'parts': [{'text': item['content']}],
            }
            for item in self._history
        ]
        contents.append({'role': 'user', 'parts': [{'text': prompt}]})

        payload = {
            'systemInstruction': {'parts': [{'text': self._system_prompt()}]},
            'contents': contents,
        }
        data = self._post_json(url, payload, headers=headers)
        return str(data['candidates'][0]['content']['parts'][0]['text']).strip()

    def _call_ollama(self, prompt: str) -> str:
        """Invoke a local Ollama /api/chat endpoint."""
        host = os.environ.get('OLLAMA_HOST', 'http://localhost:11434').rstrip('/')
        url = self.config.api_url.strip() or f'{host}/api/chat'
        model = self.config.model.strip() or 'llama3.2'

        messages: List[Dict[str, str]] = [
            {'role': 'system', 'content': self._system_prompt()}
        ]
        messages.extend(self._history)
        messages.append({'role': 'user', 'content': prompt})

        payload = {'model': model, 'messages': messages, 'stream': False}
        data = self._post_json(url, payload)
        return str(data['message']['content']).strip()

    def generate(self, description: str) -> Tuple[str, str, Optional[str]]:
        """Generate a reply and return (reply, used_backend, warning)."""
        prompt = description.strip()
        if not prompt:
            return self._rule.reply(''), 'rule', None

        backend = resolve_backend(self.config.backend, self.config.api_key_env)
        if backend == 'rule':
            reply = self._rule.reply(prompt)
            self._append_history(prompt, reply)
            return reply, 'rule', None

        try:
            if backend == 'openai':
                reply = self._call_openai(prompt)
            elif backend == 'gemini':
                reply = self._call_gemini(prompt)
            elif backend == 'ollama':
                reply = self._call_ollama(prompt)
            else:
                raise RuntimeError(f'Unknown LLM backend: {backend}')
            if not reply:
                raise RuntimeError('Empty response received from LLM backend')
            self._append_history(prompt, reply)
            return reply, backend, None
        except (
            http.client.HTTPException,
            urllib.error.URLError,
            urllib.error.HTTPError,
            OSError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            TimeoutError,
            RuntimeError,
            json.JSONDecodeError,
        ) as exc:
            if not self.config.fallback_to_rule:
                raise
            reply = self._rule.reply(prompt)
            self._append_history(prompt, reply)
            warning = f'Backend {backend} failed ({exc}); fell back to rule responder.'
            return reply, 'rule', warning

    def _append_history(self, user_text: str, assistant_text: str) -> None:
        """Append one turn to the bounded conversation history."""
        if self._history.maxlen == 0:
            return
        self._history.append({'role': 'user', 'content': user_text})
        self._history.append({'role': 'assistant', 'content': assistant_text})
