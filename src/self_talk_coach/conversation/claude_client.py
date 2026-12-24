"""Claude API client (official Anthropic SDK) with the same `complete` shape as the gateway client."""

from __future__ import annotations

from typing import Any

from self_talk_coach.conversation.partner import PartnerFormatError

# Adaptive thinking counts against max_tokens; 400 (the gateway default) can cut the JSON off.
CLAUDE_MAX_TOKENS = 2000
# A conversation partner needs speed, not depth: low effort keeps the turn short.
CLAUDE_EFFORT = "low"


class ClaudeChatClient:
    """Calls the Claude API directly. The OpenAI-style system message becomes the `system` field.

    No sampling parameters: Claude Sonnet 5.5 rejects non-default temperature. No SDK retries:
    the Partner handles fallback itself, as with the gateway client.
    """

    def __init__(
        self, api_key: str | None = None, *, max_tokens: int = CLAUDE_MAX_TOKENS, sdk: Any | None = None
    ) -> None:
        if sdk is None:
            import anthropic

            sdk = anthropic.Anthropic(api_key=api_key, max_retries=0)
        self._sdk = sdk
        self._max_tokens = max_tokens

    def complete(self, model: str, messages: list[dict[str, str]], timeout: float) -> str:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        rest = [m for m in messages if m["role"] != "system"]
        resp = self._sdk.messages.create(
            model=model,
            max_tokens=self._max_tokens,
            system=system,
            messages=rest,
            output_config={"effort": CLAUDE_EFFORT},
            timeout=timeout,
        )
        if resp.stop_reason == "refusal":
            raise PartnerFormatError(f"{model}: refusal")
        return "".join(block.text for block in resp.content if block.type == "text")
