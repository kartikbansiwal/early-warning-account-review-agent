"""Baseline prototype llm.py with DeepSeek support added solely so baseline can be benchmarked with DEEPSEEK_API_KEY."""
import json
import os
import sys
from dataclasses import dataclass, field

DEFAULT_MODEL = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4.1-mini",
    "deepseek": "deepseek-chat",
}
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-opus-5-5": (4.0, 20.0),
    "gpt-4.1-mini": (0.40, 1.60),
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
}


def _provider() -> str:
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


def _model(prov: str = None) -> str:
    p = (prov or _provider()).lower()
    return os.getenv("LLM_MODEL") or DEFAULT_MODEL.get(p, "")


def price() -> tuple:
    if os.getenv("LLM_PRICE_IN") and os.getenv("LLM_PRICE_OUT"):
        return float(os.environ["LLM_PRICE_IN"]), float(os.environ["LLM_PRICE_OUT"])
    m = _model()
    if m not in PRICES:
        print(f"warning: no price for {m}; cost_usd will be 0. Set LLM_PRICE_IN and LLM_PRICE_OUT.", file=sys.stderr)
    return PRICES.get(m, (0.0, 0.0))


@dataclass
class Turn:
    text: str = ""
    tool_calls: list = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


class Conversation:
    def __init__(self, system: str, tools: list):
        self.provider = _provider()
        self.model = _model(self.provider)
        self.system, self.tools, self.messages = system, tools, []
        if self.provider == "anthropic":
            import anthropic
            self.client = anthropic.Anthropic()
        elif self.provider == "openai":
            import openai
            self.client = openai.OpenAI()
            self.messages.append({"role": "system", "content": system})
        elif self.provider == "deepseek":
            import openai
            self.client = openai.OpenAI(
                api_key=os.environ["DEEPSEEK_API_KEY"],
                base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            )
            self.messages.append({"role": "system", "content": system})
        else:
            raise ValueError(f"Unknown LLM_PROVIDER {self.provider!r}")

    def user(self, text: str):
        self.messages.append({"role": "user", "content": text})

    def send(self, allow_tools: bool = True) -> Turn:
        return self._anthropic(allow_tools) if self.provider == "anthropic" else self._openai(allow_tools)

    def tool_results(self, results: list, extra_text: str = ""):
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
        r = self.client.messages.create(
            model=self.model, max_tokens=4096, system=self.system, messages=self.messages,
            tools=self.tools, tool_choice={"type": "auto" if allow_tools else "none"})
        self.messages.append({"role": "assistant", "content": r.content})
        turn = Turn(input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens)
        for b in r.content:
            if b.type == "text":
                turn.text += b.text
            elif b.type == "tool_use":
                turn.tool_calls.append((b.id, b.name, b.input))
        return turn

    def _openai(self, allow_tools: bool) -> Turn:
        tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                   "parameters": t["input_schema"]}} for t in self.tools]
        r = self.client.chat.completions.create(model=self.model, messages=self.messages, tools=tools,
                                                tool_choice="auto" if allow_tools else "none")
        m = r.choices[0].message
        self.messages.append(m.model_dump(exclude_none=True))
        turn = Turn(text=m.content or "", input_tokens=r.usage.prompt_tokens, output_tokens=r.usage.completion_tokens)
        for c in m.tool_calls or []:
            turn.tool_calls.append((c.id, c.function.name, json.loads(c.function.arguments or "{}")))
        return turn
