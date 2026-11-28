"""
agent/llm.py — Centralized OpenRouter LLM provider setup.
"""
import os
from functools import lru_cache
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()


def is_model_configured() -> bool:
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    return bool(key) and not key.startswith("sk-or-v1-your-key")


@lru_cache(maxsize=2)
def get_llm(temperature: float = 0.0) -> ChatOpenAI:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    model = os.getenv("MODEL", "openai/gpt-4o-mini").strip()
    if not api_key:
        raise RuntimeError(
            "OPENROUTER_API_KEY is not set. Add it to .env to enable email extraction."
        )
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url="https://openrouter.ai/api/v1",
        temperature=temperature,
        max_retries=2,
        timeout=30,
    )