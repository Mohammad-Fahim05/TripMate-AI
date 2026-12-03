"""LLM provider interface, deterministic FakeLLM, and optional Gemini/Groq/Ollama adapters."""

import json
import threading
from typing import Any, Literal, Protocol

import httpx

from app.core.config import Settings
from app.guardrails.input_guardrails import TokenBudgetExceededError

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


def estimate_tokens(text: str) -> int:
    """Deterministic ~4 chars/token estimator used offline or when provider usage is omitted."""
    return max(1, (len(text) + 3) // 4) if text else 0


class JobTokenBudget:
    """Thread-safe per-job token tracker enforcing MAX_TOKENS_PER_JOB."""

    def __init__(self, max_tokens: int = 16_000) -> None:
        self.max_tokens = max_tokens
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        self.budget_exceeded = False
        self._lock = threading.Lock()

    def ensure_available(self, upcoming_prompt_tokens: int = 0) -> int:
        """Raise TokenBudgetExceededError if budget is exhausted or upcoming prompt exceeds cap."""
        with self._lock:
            projected = self.total_tokens + max(0, upcoming_prompt_tokens)
            if self.total_tokens >= self.max_tokens or (
                upcoming_prompt_tokens > 0 and projected > self.max_tokens
            ):
                self.budget_exceeded = True
                raise TokenBudgetExceededError(
                    f"Exceeded per-job token budget of {self.max_tokens} tokens "
                    f"(used={self.total_tokens}, upcoming={upcoming_prompt_tokens})."
                )
            return max(1, self.max_tokens - projected)

    def record(self, prompt_tokens: int, completion_tokens: int) -> None:
        """Record tokens consumed by one LLM call."""
        with self._lock:
            self.prompt_tokens += max(0, prompt_tokens)
            self.completion_tokens += max(0, completion_tokens)
            self.total_tokens = self.prompt_tokens + self.completion_tokens
            if self.total_tokens > self.max_tokens:
                self.budget_exceeded = True

    def snapshot(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of per-job token consumption."""
        with self._lock:
            return {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
                "max_tokens": self.max_tokens,
                "budget_exceeded": self.budget_exceeded,
            }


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

    def get_token_usage(self) -> dict[str, Any]: ...


class FakeLLM:
    """Zero-key deterministic LLM supporting valid output and guardrail fault scenarios."""

    def __init__(
        self,
        scenario: FakeScenario = "valid",
        *,
        max_tokens_per_job: int = 16_000,
        token_budget: JobTokenBudget | None = None,
    ) -> None:
        self.scenario = scenario
        self._attempt_counter: dict[str, int] = {}
        self.token_budget = token_budget or JobTokenBudget(max_tokens=max_tokens_per_job)

    def get_token_usage(self) -> dict[str, Any]:
        """Return accumulated token metrics for the current job."""
        return self.token_budget.snapshot()

    def generate_json(
        self,
        *,
        agent_name: str,
        system_prompt: str,
        user_data: dict[str, Any],
        retry_feedback: str | None = None,
    ) -> str:
        attempt = self._attempt_counter.get(agent_name, 0) + 1
        self._attempt_counter[agent_name] = attempt

        if self.scenario == "timeout":
            raise TimeoutError(f"FakeLLM simulated timeout for {agent_name}")

        serialized_prompt = system_prompt + json.dumps(user_data, ensure_ascii=False)
        if retry_feedback:
            serialized_prompt += retry_feedback
        prompt_tokens = estimate_tokens(serialized_prompt)
        self.token_budget.ensure_available(prompt_tokens)

        output_json = self._produce_output(
            agent_name=agent_name, attempt=attempt, user_data=user_data
        )
        self.token_budget.record(prompt_tokens, estimate_tokens(output_json))
        return output_json

    def _produce_output(
        self,
        *,
        agent_name: str,
        attempt: int,
        user_data: dict[str, Any],
    ) -> str:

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
        timeout_seconds: float = 15.0,
        max_tokens_per_job: int = 16_000,
        token_budget: JobTokenBudget | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.ollama_base_url = ollama_base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.token_budget = token_budget or JobTokenBudget(max_tokens=max_tokens_per_job)
        self._http_client = http_client

    def get_token_usage(self) -> dict[str, Any]:
        """Return accumulated token metrics for the current job."""
        return self.token_budget.snapshot()

    def _post_json(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            if self._http_client is not None:
                resp = self._http_client.post(
                    url,
                    headers=headers,
                    params=params,
                    json=payload,
                    timeout=self.timeout_seconds,
                )
                resp.raise_for_status()
                return dict(resp.json())

            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(url, headers=headers, params=params, json=payload)
                resp.raise_for_status()
                return dict(resp.json())
        except httpx.TimeoutException as exc:
            raise TimeoutError(
                f"LLM provider '{self.provider}' timed out after {self.timeout_seconds}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"LLM provider HTTP error ({self.provider}): {exc}") from exc

    def generate_json(
        self,
        *,
        agent_name: str,  # noqa: ARG002
        system_prompt: str,
        user_data: dict[str, Any],
        retry_feedback: str | None = None,
    ) -> str:
        if self.provider in {"groq", "gemini"} and not self.api_key:
            raise RuntimeError(f"LLM_API_KEY is required when LLM_PROVIDER={self.provider}")

        user_content = json.dumps(user_data, ensure_ascii=False)
        if retry_feedback:
            user_content = f"{user_content}\n\nVALIDATION FEEDBACK:\n{retry_feedback}"

        est_prompt = estimate_tokens(system_prompt + user_content)
        remaining = self.token_budget.ensure_available(est_prompt)
        max_completion_tokens = min(2048, remaining)

        if self.provider == "ollama":
            model = self.model or "llama3.1:8b"
            body = self._post_json(
                f"{self.ollama_base_url}/api/chat",
                payload={
                    "model": model,
                    "format": "json",
                    "stream": False,
                    "options": {"num_predict": max_completion_tokens},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_content},
                    ],
                },
            )
            content = str(body["message"]["content"])
            p_tok = int(body.get("prompt_eval_count") or est_prompt)
            c_tok = int(body.get("eval_count") or estimate_tokens(content))
            self.token_budget.record(p_tok, c_tok)
            return content

        if self.provider == "groq":
            model = self.model or "llama-3.1-8b-instant"
            body = self._post_json(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                payload={
                    "model": model,
                    "max_tokens": max_completion_tokens,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_content},
                    ],
                },
            )
            content = str(body["choices"][0]["message"]["content"])
            usage = body.get("usage", {})
            p_tok = int(usage.get("prompt_tokens") or est_prompt)
            c_tok = int(usage.get("completion_tokens") or estimate_tokens(content))
            self.token_budget.record(p_tok, c_tok)
            return content

        model = self.model or "gemini-2.0-flash"
        body = self._post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": self.api_key},
            payload={
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "maxOutputTokens": max_completion_tokens,
                },
            },
        )
        content = str(body["candidates"][0]["content"]["parts"][0]["text"])
        meta = body.get("usageMetadata", {})
        p_tok = int(meta.get("promptTokenCount") or est_prompt)
        c_tok = int(meta.get("candidatesTokenCount") or estimate_tokens(content))
        self.token_budget.record(p_tok, c_tok)
        return content


def build_llm_client(settings: Settings, *, fake_scenario: FakeScenario = "valid") -> LLMClient:
    """Instantiate configured LLM client (defaults to zero-key FakeLLM)."""
    if settings.llm_provider == "fake":
        return FakeLLM(
            scenario=fake_scenario,
            max_tokens_per_job=settings.max_tokens_per_job,
        )
    return OpenAICompatibleJSONClient(
        provider=settings.llm_provider,
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        ollama_base_url=settings.ollama_base_url,
        timeout_seconds=settings.llm_request_timeout_seconds,
        max_tokens_per_job=settings.max_tokens_per_job,
    )
