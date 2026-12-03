"""Connects to Claude.

On Azure we use Claude in Microsoft Foundry. The SDK reads these settings
from environment variables (on Azure App Service, they are "App settings"):

    ANTHROPIC_FOUNDRY_API_KEY   the key of your Foundry resource
    ANTHROPIC_FOUNDRY_RESOURCE  the resource name, e.g. "my-foundry"
                                (the part before .services.ai.azure.com)
    CLAUDE_MODEL                optional: your deployment name
                                (default "claude-opus-5-5")

For local testing you can instead set ANTHROPIC_API_KEY to use the
Claude API directly. Never put keys in code or commit them to GitHub.
"""

import os

import anthropic

DEFAULT_MODEL = "claude-opus-5-5"


def model_name() -> str:
    return os.environ.get("CLAUDE_MODEL", DEFAULT_MODEL)


def provider_name() -> str | None:
    """Which provider is configured, or None if nothing is set up yet."""
    if os.environ.get("ANTHROPIC_FOUNDRY_API_KEY") and (
        os.environ.get("ANTHROPIC_FOUNDRY_RESOURCE") or os.environ.get("ANTHROPIC_FOUNDRY_BASE_URL")
    ):
        return "Microsoft Foundry (Azure)"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "Claude API"
    return None


def make_client() -> anthropic.Anthropic | anthropic.AnthropicFoundry:
    provider = provider_name()
    if provider == "Microsoft Foundry (Azure)":
        return anthropic.AnthropicFoundry()  # reads the ANTHROPIC_FOUNDRY_* settings
    if provider == "Claude API":
        return anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    raise RuntimeError(
        "No model is configured. Set ANTHROPIC_FOUNDRY_API_KEY and "
        "ANTHROPIC_FOUNDRY_RESOURCE (see README.md)."
    )
