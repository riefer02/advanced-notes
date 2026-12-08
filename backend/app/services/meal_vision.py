"""
AI Meal Photo Extraction using OpenAI vision.

Turns a photo of a meal (or a receipt) into a preview the client can drop into
the editable meal composer. The image is sent inline as a data URL and is never
stored; nothing here writes to the database.

Uses structured outputs with Pydantic models for reliable JSON responses, and
follows the same client/timeout conventions as ``vinyl_extractor`` and
``meal_extractor``.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field

from ..lib.clock import utc_today
from .meal_extractor import MealType
from .openai_provider import ChatJsonResult, chat_json, get_openai_client, vision_model

# Vision model lives in Config (OPENAI_VISION_MODEL, legacy MEAL_VISION_MODEL).
logger = logging.getLogger(__name__)


class ExtractedMealPhotoItem(BaseModel):
    """A food item identified in a meal or receipt photo."""

    name: str = Field(
        min_length=1,
        description="Name of the food or drink item (e.g., 'scrambled eggs', 'latte')",
    )
    portion: str | None = Field(
        default=None,
        description="Portion or quantity when visible (e.g., '2 slices', '1 bowl')",
    )


class MealPhotoExtractionResult(BaseModel):
    """Structured output for meal photo extraction."""

    meal_type: MealType = Field(
        description="Type of meal: breakfast, lunch, dinner, or snack"
    )
    meal_date: str | None = Field(
        default=None,
        description=(
            "ISO date (YYYY-MM-DD) only when the photo shows one (for example a "
            "receipt date); otherwise null so the caller uses today."
        ),
    )
    meal_time: str | None = Field(
        default=None,
        description="Time in HH:MM format only when the photo shows one",
    )
    items: list[ExtractedMealPhotoItem] = Field(
        default_factory=list,
        description="Distinct food and drink items visible in the photo or receipt",
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Overall confidence that the items were identified correctly (0.0-1.0)",
    )
    reasoning: str = Field(
        description="Brief explanation of what was recognized and any uncertainty"
    )


class MealVisionService:
    """OpenAI vision extraction for meal and receipt photos."""

    def __init__(
        self,
        client: OpenAI | None = None,
        model: str | None = None,
    ):
        self.client = client or get_openai_client()
        self.model = model or vision_model()

    def extract(
        self,
        image_data_url: str,
        current_date: str | None = None,
    ) -> MealPhotoExtractionResult:
        """Extract a meal preview, discarding usage metadata."""
        return self.extract_with_usage(image_data_url, current_date).parsed

    def extract_with_usage(
        self,
        image_data_url: str,
        current_date: str | None = None,
    ) -> ChatJsonResult[MealPhotoExtractionResult]:
        """Extract a structured meal preview from one inline image.

        Args:
            image_data_url: ``data:<mime>;base64,<payload>`` URL for the photo.
            current_date: Today's ISO date, used for meal-type and date context.

        Raises:
            ValueError: If the image or provider response is empty.
            OpenAIError: If the API call fails.
        """
        if not image_data_url:
            raise ValueError("An image is required")

        if current_date is None:
            current_date = utc_today().isoformat()

        try:
            completion = chat_json(
                MealPhotoExtractionResult,
                client=self.client,
                model=self.model,
                system=(
                    "You are an expert meal tracking assistant with strong "
                    "vision. Identify the food and drink in a photo of a meal, "
                    "plate, menu, or receipt and return structured data. Never "
                    "invent items that are not visible; lower confidence when "
                    "the photo is unclear."
                ),
                user=[
                    {"type": "text", "text": self._build_prompt(current_date)},
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
                temperature=0.2,
            )

            return completion

        except OpenAIError as e:
            logger.warning("OpenAI API error during meal photo extraction: %s", e)
            raise
        except Exception:
            logger.exception("Unexpected error during meal photo extraction")
            raise

    def _build_prompt(self, current_date: str) -> str:
        return f"""Analyze this photo and extract a structured meal preview.

CURRENT DATE: {current_date}

TASK:
1. Determine the MEAL TYPE (breakfast, lunch, dinner, or snack) from the food,
   setting, and any visible text.
2. Extract the MEAL DATE only if the photo clearly shows one (for example a
   printed receipt date); otherwise return null.
3. Extract the MEAL TIME only if the photo clearly shows one; otherwise null.
4. List each distinct FOOD OR DRINK ITEM. For a receipt, use the purchased line
   items and ignore tax, totals, tips, and store information.
5. Add a PORTION only when it is visible or unambiguous (e.g. "2 slices").
6. Give a confidence score (0.0-1.0) and a brief reasoning note.

GUIDELINES:
- Do not guess brand names or ingredients that are not visible.
- Collapse duplicate receipt lines into one item with a quantity portion.
- Set confidence high (0.8-1.0) for clear plates or readable receipts.
- Set confidence medium (0.5-0.7) when some items are partially hidden.
- Set confidence low (0.2-0.4) when the photo is blurry or ambiguous.
- Always return at least one item when any food or drink is visible.

Return structured JSON matching the MealPhotoExtractionResult schema."""


@lru_cache(maxsize=1)
def get_meal_vision_service() -> MealVisionService:
    """Lazily build the shared vision service (avoids client setup at import)."""
    return MealVisionService()
