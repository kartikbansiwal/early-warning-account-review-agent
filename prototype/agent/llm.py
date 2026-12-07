"""Multi-provider LLM wrapper supporting Anthropic, OpenAI, and DeepSeek.

Provider selection order:
  1. Explicit LLM_PROVIDER env var ("anthropic", "openai", or "deepseek")
  2. Auto-detect: if DEEPSEEK_API_KEY is set (and ANTHROPIC_API_KEY is not), use "deepseek"
  3. Auto-detect: if OPENAI_API_KEY is set (and ANTHROPIC_API_KEY is not), use "openai"
  4. Default: "anthropic"

Override the model with LLM_MODEL, and pricing with LLM_PRICE_IN / LLM_PRICE_OUT.
"""
import json
import os
import sys
import time
from dataclasses import dataclass, field

DEFAULT_MODEL = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4.1-mini",
    "deepseek": "deepseek-chat",
}

# US$ per million tokens (input, output). Override with LLM_PRICE_IN / LLM_PRICE_OUT.
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o-mini": (0.15, 0.60),
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
}

DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
MAX_RETRIES = 3
REQUEST_TIMEOUT_S = 60.0


def get_provider() -> str:
    explicit = os.getenv("LLM_PROVIDER", "").strip().lower()
    if explicit:
        return explicit
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.getenv("DEEPSEEK_API_KEY"):
        return "deepseek"
    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    return "anthropic"


def get_model(provider: str = None) -> str:
    prov = (provider or get_provider()).lower()
    return os.getenv("LLM_MODEL") or DEFAULT_MODEL.get(prov, "")


def price(model: str = None) -> tuple:
    if os.getenv("LLM_PRICE_IN") and os.getenv("LLM_PRICE_OUT"):
        return float(os.environ["LLM_PRICE_IN"]), float(os.environ["LLM_PRICE_OUT"])
    m = model or get_model()
    if m not in PRICES:
        print(
            f"warning: no price for {m}; cost_usd will be 0. Set LLM_PRICE_IN and LLM_PRICE_OUT.",
            file=sys.stderr,
        )
    return PRICES.get(m, (0.0, 0.0))


@dataclass
class Turn:
    text: str = ""
    tool_calls: list = field(default_factory=list)   # [(id, name, args)]
    input_tokens: int = 0
    output_tokens: int = 0


def _retry(fn, max_retries: int = MAX_RETRIES):
    last_err = None
    for attempt in range(max_retries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last_err = e
            err_name = type(e).__name__.lower()
            err_str = str(e).lower()
            transient = any(
                k in err_name or k in err_str
                for k in ("ratelimit", "timeout", "connection", "502", "503", "504", "500", "overloaded", "429")
            )
            if not transient or attempt + 1 == max_retries:
                raise
            time.sleep(1.5 * (2 ** attempt))
    raise last_err


def _make_client(provider: str):
    if provider == "anthropic":
        import anthropic
        return anthropic.Anthropic(timeout=REQUEST_TIMEOUT_S)
    if provider == "openai":
        import openai
        return openai.OpenAI(timeout=REQUEST_TIMEOUT_S)
    if provider == "deepseek":
        import openai
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise ValueError("DEEPSEEK_API_KEY environment variable is not set.")
        base_url = os.getenv("DEEPSEEK_BASE_URL", DEFAULT_DEEPSEEK_BASE_URL)
        return openai.OpenAI(api_key=api_key, base_url=base_url, timeout=REQUEST_TIMEOUT_S)
    raise ValueError(f"Unknown LLM_PROVIDER {provider!r}. Expected 'anthropic', 'openai', or 'deepseek'.")


def complete_json(system: str, user_text: str) -> Turn:
    """Single-turn deterministic JSON completion across Anthropic, OpenAI, and DeepSeek."""
    provider = get_provider()
    model = get_model(provider)
    client = _make_client(provider)

    if provider == "anthropic":
        def _call():
            return client.messages.create(
                model=model,
                max_tokens=2048,
                temperature=0,
                system=system,
                messages=[{"role": "user", "content": user_text}],
            )
        r = _retry(_call)
        text = "".join(b.text for b in r.content if getattr(b, "type", None) == "text")
        return Turn(text=text, input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens)

    # OpenAI and DeepSeek (OpenAI-compatible Chat Completions API)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user_text},
    ]

    def _call_openai():
        kwargs = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 2048,
        }
        # deepseek-reasoner does not support response_format=json_object in all versions
        if "reasoner" not in model:
            kwargs["response_format"] = {"type": "json_object"}
        return client.chat.completions.create(**kwargs)

    r = _retry(_call_openai)
    msg = r.choices[0].message
    in_tok = getattr(r.usage, "prompt_tokens", 0) or 0
    out_tok = getattr(r.usage, "completion_tokens", 0) or 0
    return Turn(text=msg.content or "", input_tokens=in_tok, output_tokens=out_tok)


class Conversation:
    """Keeps provider-specific message history behind one tool-calling interface."""

    def __init__(self, system: str, tools: list):
        self.provider = get_provider()
        self.model = get_model(self.provider)
        self.system, self.tools, self.messages = system, tools, []
        self.client = _make_client(self.provider)
        if self.provider in ("openai", "deepseek"):
            self.messages.append({"role": "system", "content": system})

    def user(self, text: str):
        self.messages.append({"role": "user", "content": text})

    def send(self, allow_tools: bool = True) -> Turn:
        if self.provider == "anthropic":
            return self._anthropic(allow_tools)
        return self._openai_compat(allow_tools)

    def tool_results(self, results: list, extra_text: str = ""):
        """results: [(tool_call_id, text)]"""
        if self.provider == "anthropic":
            content = [{"type": "tool_result", "tool_use_id": i, "content": t} for i, t in results]
            if extra_text:
                content.append({"type": "text", "text": extra_text})
            self.messages.append({"role": "user", "content": content})
        else:
            for i, t in results:
                self.messages.append({"role": "tool", "tool_call_id": i, "content": t})
            if extra_text:
                self.messages.append({"role": "user", "content": extra_text})

    def _anthropic(self, allow_tools: bool) -> Turn:
        r = _retry(
            lambda: self.client.messages.create(
                model=self.model,
                max_tokens=4096,
                temperature=0,
                system=self.system,
                messages=self.messages,
                tools=self.tools,
                tool_choice={"type": "auto" if allow_tools else "none"},
            )
        )
        self.messages.append({"role": "assistant", "content": r.content})
        turn = Turn(input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens)
        for b in r.content:
            if b.type == "text":
                turn.text += b.text
            elif b.type == "tool_use":
                turn.tool_calls.append((b.id, b.name, b.input))
        return turn

    def _openai_compat(self, allow_tools: bool) -> Turn:
        oai_tools = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["input_schema"],
                },
            }
            for t in self.tools
        ]
        r = _retry(
            lambda: self.client.chat.completions.create(
                model=self.model,
                temperature=0,
                messages=self.messages,
                tools=oai_tools,
                tool_choice="auto" if allow_tools else "none",
            )
        )
        m = r.choices[0].message
        self.messages.append(m.model_dump(exclude_none=True))
        turn = Turn(
            text=m.content or "",
            input_tokens=getattr(r.usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(r.usage, "completion_tokens", 0) or 0,
        )
        for c in m.tool_calls or []:
            turn.tool_calls.append((c.id, c.function.name, json.loads(c.function.arguments or "{}")))
        return turn
