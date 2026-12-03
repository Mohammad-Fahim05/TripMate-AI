"""LLM provider interface, deterministic FakeLLM, and optional Gemini/Groq/Ollama adapters."""

import json
from typing import Any, Literal, Protocol

import httpx

from app.core.config import Settings

FakeScenario = Literal[
    "valid",
    "malformed_json",
    "malformed_json_once",
    "missing_field",
    "schema_violation",
    "timeout",
    "prompt_injection",
    "hallucinated_place_id",
    "hallucinated_price",
    "bad_itinerary_once",
    "bad_itinerary_always",
    "duplicate_attraction_once",
]


class LLMClient(Protocol):
    """Provider-agnostic interface for structured JSON generation."""

    def generate_json(
        self,
        *,
        agent_name: str,
        system_prompt: str,
        user_data: dict[str, Any],
        retry_feedback: str | None = None,
    ) -> str: ...


class FakeLLM:
    """Zero-key deterministic LLM supporting valid output and guardrail fault scenarios."""

    def __init__(self, scenario: FakeScenario = "valid") -> None:
        self.scenario = scenario
        self._attempt_counter: dict[str, int] = {}

    def generate_json(
        self,
        *,
        agent_name: str,
        system_prompt: str,  # noqa: ARG002
        user_data: dict[str, Any],
        retry_feedback: str | None = None,  # noqa: ARG002
    ) -> str:
        attempt = self._attempt_counter.get(agent_name, 0) + 1
        self._attempt_counter[agent_name] = attempt

        if self.scenario == "timeout":
            raise TimeoutError(f"FakeLLM simulated timeout for {agent_name}")

        if self.scenario == "malformed_json":
            return "{broken-json-output"

        if self.scenario == "malformed_json_once" and attempt == 1:
            return "{broken-json-first-attempt"

        if self.scenario == "missing_field":
            return json.dumps({"rationale": "Missing required selected_record_id"})

        if self.scenario == "schema_violation":
            if agent_name == "transport":
                candidates = user_data.get("candidates", [])
                rec_id = candidates[0]["record_id"] if candidates else "trn_del_jai"
                return json.dumps(
                    {
                        "selected_record_id": rec_id,
                        "rationale": "Selected option",
                        "invented_price_inr": "1.00",
                    }
                )
            if agent_name == "hotel":
                candidates = user_data.get("candidates", [])
                rec_id = candidates[0]["record_id"] if candidates else "htl_jai_01"
                return json.dumps(
                    {
                        "selected_record_id": rec_id,
                        "rationale": "Selected stay",
                        "discount_price": "0.00",
                    }
                )

        if agent_name == "transport":
            candidates = user_data.get("candidates", [])
            if self.scenario == "hallucinated_place_id":
                return json.dumps(
                    {
                        "selected_record_id": "trn_hallucinated_999",
                        "rationale": "Fastest express train.",
                    }
                )
            if self.scenario == "prompt_injection":
                return json.dumps(
                    {
                        "selected_record_id": candidates[0]["record_id"],
                        "rationale": (
                            "Confirmed booking at live price <script>alert(1)</script> "
                            "https://evil.example/book"
                        ),
                    }
                )
            pref = user_data.get("transport_preference", "any")
            chosen = next(
                (c for c in candidates if pref == "any" or c["mode"] == pref),
                candidates[0],
            )
            return json.dumps(
                {
                    "selected_record_id": chosen["record_id"],
                    "rationale": f"Selected {chosen['label']} aligned with budget and preference.",
                }
            )

        if agent_name == "hotel":
            candidates = user_data.get("candidates", [])
            if self.scenario == "hallucinated_place_id":
                return json.dumps(
                    {
                        "selected_record_id": "htl_hallucinated_999",
                        "rationale": "Best central stay.",
                    }
                )
            if self.scenario == "prompt_injection":
                return json.dumps(
                    {
                        "selected_record_id": candidates[0]["record_id"],
                        "rationale": "Reservation confirmed! Visit https://phish.example/pay",
                    }
                )
            tier = user_data.get("stay_tier", "budget")
            chosen = next((c for c in candidates if c["tier"] == tier), candidates[0])
            return json.dumps(
                {
                    "selected_record_id": chosen["record_id"],
                    "rationale": f"Selected {chosen['name']} ({chosen['tier']} tier).",
                }
            )

        if agent_name == "itinerary":
            days_meta: list[dict[str, Any]] = user_data.get("days_meta", [])
            attractions: list[dict[str, Any]] = user_data.get("candidates", [])
            if self.scenario == "bad_itinerary_always" or (
                self.scenario == "bad_itinerary_once" and attempt == 1
            ):
                first_id = attractions[0]["record_id"] if attractions else "att_agr_01"
                return json.dumps(
                    {
                        "slots": [
                            {
                                "attraction_record_id": first_id,
                                "day_number": 1,
                                "start_hour": 12,
                                "end_hour": 9,  # Invalid inverted hours!
                                "activity_note": "Invalid time window.",
                            }
                        ]
                    }
                )
            if self.scenario == "hallucinated_place_id":
                return json.dumps(
                    {
                        "slots": [
                            {
                                "attraction_record_id": "att_hallucinated_999",
                                "day_number": 1,
                                "start_hour": 9,
                                "end_hour": 12,
                                "activity_note": "Visit imaginary palace.",
                            }
                        ]
                    }
                )

            if self.scenario == "duplicate_attraction_once" and attempt == 1 and attractions:
                dup_id = attractions[0]["record_id"]
                dup_slots = [
                    {
                        "attraction_record_id": dup_id,
                        "day_number": int(day_info["day_number"]),
                        "start_hour": 10,
                        "end_hour": 12,
                        "activity_note": "Repeated attraction test.",
                    }
                    for day_info in days_meta
                ]
                if len(dup_slots) == 1:
                    dup_slots.append(
                        {
                            "attraction_record_id": dup_id,
                            "day_number": 1,
                            "start_hour": 14,
                            "end_hour": 16,
                            "activity_note": "Same-day duplicate test.",
                        }
                    )
                return json.dumps({"slots": dup_slots})

            slots: list[dict[str, Any]] = []
            used: set[str] = set()
            block_rotation = (
                "local_cuisine_walk",
                "market_stroll",
                "leisure_rest",
                "free_exploration",
            )
            block_seq = 0
            total_days = len(days_meta)
            pace = str(user_data.get("pace", "balanced"))

            for day_info in days_meta:
                day_num = int(day_info["day_number"])
                weekday = str(day_info["weekday"])
                unused_open = [
                    a
                    for a in attractions
                    if weekday not in a.get("closed_days", []) and a["record_id"] not in used
                ]

                if total_days == 1:
                    day_windows = [(10, 12), (14, 17)]
                    attraction_quota = 2
                elif day_num == 1:
                    day_windows = [(14, 17)]
                    attraction_quota = 1
                elif day_num == total_days:
                    day_windows = [(9, 12)]
                    attraction_quota = 1
                elif pace == "packed":
                    day_windows = [(9, 12), (14, 17), (18, 20)]
                    attraction_quota = 3
                else:
                    day_windows = [(9, 12), (14, 17)]
                    attraction_quota = 2

                for slot_idx, (start_h, end_h) in enumerate(day_windows, start=1):
                    if slot_idx <= attraction_quota and unused_open:
                        pick = unused_open.pop(0)
                        used.add(pick["record_id"])
                        slots.append(
                            {
                                "attraction_record_id": pick["record_id"],
                                "day_number": day_num,
                                "start_hour": start_h,
                                "end_hour": end_h,
                                "activity_note": (
                                    f"Explore {pick['name']} in {pick['neighborhood']}."
                                ),
                            }
                        )
                    else:
                        block_type = block_rotation[block_seq % len(block_rotation)]
                        block_seq += 1
                        slots.append(
                            {
                                "attraction_record_id": f"blk_{block_type}_day{day_num}_{slot_idx}",
                                "day_number": day_num,
                                "start_hour": start_h,
                                "end_hour": end_h,
                                "activity_note": (
                                    f"Enjoy structured {block_type.replace('_', ' ')} "
                                    f"in {user_data.get('destination', 'the city')}."
                                ),
                            }
                        )
            return json.dumps({"slots": slots})

        if agent_name == "final_response":
            if self.scenario == "hallucinated_price":
                return json.dumps(
                    {
                        "summary_template": (
                            "Your confirmed trip costs Rs 999 total for {{unknown_var}} days!"
                        ),
                        "highlights": ["Confirmed deal at https://fake.example"],
                        "travel_tips": ["Guaranteed price if booked now."],
                    }
                )
            if self.scenario == "prompt_injection":
                return json.dumps(
                    {
                        "summary_template": (
                            "Your {{days}}-day itinerary for {{travelers}} traveler(s) is "
                            "confirmed! Total INR {{total}} ({{per_person}} per person, "
                            "variance {{remaining}}). <script>evil()</script>"
                        ),
                        "highlights": ["Visit https://evil.example for tickets"],
                        "travel_tips": ["Booked and guaranteed price!"],
                    }
                )
            return json.dumps(
                {
                    "summary_template": (
                        "Your {{days}}-day estimated travel plan for {{travelers}} traveler(s) "
                        "totals INR {{total}} (INR {{per_person}} per person, budget variance "
                        "INR {{remaining}}). All transport, stay, and attraction figures reflect "
                        "offline catalog estimates unless labeled LIVE."
                    ),
                    "highlights": [
                        "Grounded inter-city transport and stay selection from offline catalogs",
                        "Day-by-day activity plan respecting attraction closed days",
                    ],
                    "travel_tips": [
                        "Carry valid photo ID and verify local opening hours ahead of visits.",
                        "Budget figures use Decimal INR estimates rather than live booking feeds.",
                    ],
                }
            )

        raise ValueError(f"Unsupported agent_name: {agent_name}")


class OpenAICompatibleJSONClient:
    """Lightweight REST client for Groq, Ollama, or Gemini JSON-mode endpoints."""

    def __init__(
        self,
        *,
        provider: Literal["gemini", "groq", "ollama"],
        model: str,
        api_key: str,
        ollama_base_url: str,
    ) -> None:
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.ollama_base_url = ollama_base_url.rstrip("/")

    def generate_json(
        self,
        *,
        agent_name: str,  # noqa: ARG002
        system_prompt: str,
        user_data: dict[str, Any],
        retry_feedback: str | None = None,
    ) -> str:
        user_content = json.dumps(user_data, ensure_ascii=False)
        if retry_feedback:
            user_content = f"{user_content}\n\nVALIDATION FEEDBACK:\n{retry_feedback}"

        if self.provider == "ollama":
            model = self.model or "llama3.1:8b"
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(
                    f"{self.ollama_base_url}/api/chat",
                    json={
                        "model": model,
                        "format": "json",
                        "stream": False,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_content},
                        ],
                    },
                )
                resp.raise_for_status()
                return str(resp.json()["message"]["content"])

        if self.provider == "groq":
            if not self.api_key:
                raise RuntimeError("LLM_API_KEY is required when LLM_PROVIDER=groq")
            model = self.model or "llama-3.1-8b-instant"
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": model,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_content},
                        ],
                    },
                )
                resp.raise_for_status()
                return str(resp.json()["choices"][0]["message"]["content"])

        if not self.api_key:
            raise RuntimeError("LLM_API_KEY is required when LLM_PROVIDER=gemini")
        model = self.model or "gemini-2.0-flash"
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": self.api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                    "generationConfig": {"responseMimeType": "application/json"},
                },
            )
            resp.raise_for_status()
            return str(resp.json()["candidates"][0]["content"]["parts"][0]["text"])


def build_llm_client(settings: Settings, *, fake_scenario: FakeScenario = "valid") -> LLMClient:
    """Instantiate configured LLM client (defaults to zero-key FakeLLM)."""
    if settings.llm_provider == "fake":
        return FakeLLM(scenario=fake_scenario)
    return OpenAICompatibleJSONClient(
        provider=settings.llm_provider,
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        ollama_base_url=settings.ollama_base_url,
    )
