from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ToolContext:
    """Trusted, server-side facts about the current request. Never supplied by the model."""
    session_id: str


class Tool(ABC):
    name: str
    description: str
    input_schema: dict[str, Any]
    sensitive: bool = False   # True = arguments contain personal data and must not be logged

    @abstractmethod
    async def run(self, **kwargs: Any) -> dict[str, Any]:
        """Execute the tool and return a JSON-serialisable result.

        The registry also passes `context=` (a ToolContext). Tools that need it declare it;
        the others absorb it in **kwargs.
        """

    def to_llm_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }