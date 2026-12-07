"""Unit tests for LLM provider routing (DeepSeek, OpenAI, Anthropic) and pricing."""
import os
import unittest
from unittest.mock import patch

from agent import llm


class TestLLMConfig(unittest.TestCase):
    def test_autodetect_deepseek_when_key_set(self):
        env = {"DEEPSEEK_API_KEY": "sk-test-placeholder"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(llm.get_provider(), "deepseek")
            self.assertEqual(llm.get_model(), "deepseek-chat")
            self.assertEqual(llm.price(), (0.27, 1.10))

    def test_explicit_provider_overrides_autodetect(self):
        env = {"DEEPSEEK_API_KEY": "sk-test", "LLM_PROVIDER": "openai", "OPENAI_API_KEY": "sk-oai"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(llm.get_provider(), "openai")
            self.assertEqual(llm.get_model(), "gpt-4.1-mini")

    def test_anthropic_default_when_key_set(self):
        env = {"ANTHROPIC_API_KEY": "sk-ant-test"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(llm.get_provider(), "anthropic")
            self.assertEqual(llm.get_model(), "claude-sonnet-5-5")

    def test_price_env_override(self):
        env = {"LLM_PRICE_IN": "1.5", "LLM_PRICE_OUT": "3.0"}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(llm.price(), (1.5, 3.0))


if __name__ == "__main__":
    unittest.main()
