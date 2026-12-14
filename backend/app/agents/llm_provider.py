"""LLM provider interface, deterministic FakeLLM, and optional Gemini adapter."""

import json
import logging
import threading
import time
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.guardrails.input_guardrails import TokenBudgetExceededError
from app.models.entities import DailyTokenUsageModel, utc_now
from app.services.context_providers import is_indoor_attraction

logger = logging.getLogger("tripmate.llm")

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


class DailyTokenTracker:
    """Thread-safe cumulative daily token counter backed by SQLite with in-memory fallback."""

    def __init__(
        self,
        *,
        max_daily_tokens: int = 500_000,
        session_factory: sessionmaker[Any] | None = None,
    ) -> None:
        self.max_daily_tokens = max_daily_tokens
        self.session_factory = session_factory
        self._lock = threading.Lock()
        self._mem_totals: dict[str, tuple[int, int, int]] = {}
        self._cap_hit_dates: set[str] = set()

    @staticmethod
    def _today_key() -> str:
        return datetime.now(UTC).date().isoformat()

    def _get_used_unlocked(self, usage_date: str) -> tuple[int, int, int]:
        if self.session_factory is not None:
            try:
                with self.session_factory() as db:
                    row = (
                        db.query(DailyTokenUsageModel)
                        .filter(DailyTokenUsageModel.usage_date == usage_date)
                        .one_or_none()
                    )
                    if row is None:
                        return 0, 0, 0
                    return row.prompt_tokens, row.completion_tokens, row.total_tokens
            except SQLAlchemyError:
                # Fall back to in-memory tracking if table is unavailable in ad-hoc unit setups
                pass
        return self._mem_totals.get(usage_date, (0, 0, 0))

    def ensure_available(self, upcoming_prompt_tokens: int = 0) -> int:
        """Raise TokenBudgetExceededError and warn if MAX_DAILY_TOKENS is reached."""
        today = self._today_key()
        with self._lock:
            _p, _c, total_used = self._get_used_unlocked(today)
            projected = total_used + max(0, upcoming_prompt_tokens)
            if total_used >= self.max_daily_tokens or (
                upcoming_prompt_tokens > 0 and projected > self.max_daily_tokens
            ):
                self._cap_hit_dates.add(today)
                logger.warning(
                    "daily_llm_token_cap_reached",
                    extra={
                        "extra_fields": {
                            "usage_date": today,
                            "total_tokens": total_used,
                            "max_daily_tokens": self.max_daily_tokens,
                        }
                    },
                )
                raise TokenBudgetExceededError(
                    f"Global daily LLM token cap ({self.max_daily_tokens}) reached for {today}."
                )
            return max(1, self.max_daily_tokens - projected)

    def record(self, prompt_tokens: int, completion_tokens: int) -> None:
        """Persist token usage into SQLite daily_token_usage and in-memory state."""
        today = self._today_key()
        p_inc = max(0, prompt_tokens)
        c_inc = max(0, completion_tokens)
        with self._lock:
            p_cur, c_cur, _tot = self._get_used_unlocked(today)
            p_new = p_cur + p_inc
            c_new = c_cur + c_inc
            t_new = p_new + c_new
            self._mem_totals[today] = (p_new, c_new, t_new)

            if self.session_factory is not None:
                try:
                    with self.session_factory() as db:
                        row = (
                            db.query(DailyTokenUsageModel)
                            .filter(DailyTokenUsageModel.usage_date == today)
                            .one_or_none()
                        )
                        now = utc_now()
                        if row is None:
                            db.add(
                                DailyTokenUsageModel(
                                    usage_date=today,
                                    prompt_tokens=p_new,
                                    completion_tokens=c_new,
                                    total_tokens=t_new,
                                    updated_at=now,
                                )
                            )
                        else:
                            row.prompt_tokens = p_new
                            row.completion_tokens = c_new
                            row.total_tokens = t_new
                            row.updated_at = now
                        db.commit()
                except SQLAlchemyError:
                    pass

    def snapshot(self) -> dict[str, Any]:
        """Return current daily token usage summary."""
        today = self._today_key()
        with self._lock:
            p_cur, c_cur, total_used = self._get_used_unlocked(today)
            return {
                "usage_date": today,
                "daily_prompt_tokens": p_cur,
                "daily_completion_tokens": c_cur,
                "daily_total_tokens": total_used,
                "max_daily_tokens": self.max_daily_tokens,
                "daily_cap_reached": (
                    total_used >= self.max_daily_tokens or today in self._cap_hit_dates
                ),
            }


class JobTokenBudget:
    """Thread-safe per-job token tracker enforcing MAX_TOKENS_PER_JOB and MAX_DAILY_TOKENS."""

    def __init__(
        self,
        max_tokens: int = 16_000,
        daily_tracker: DailyTokenTracker | None = None,
    ) -> None:
        self.max_tokens = max_tokens
        self.daily_tracker = daily_tracker
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        self.budget_exceeded = False
        self._lock = threading.Lock()

    def ensure_available(self, upcoming_prompt_tokens: int = 0) -> int:
        """Raise TokenBudgetExceededError if per-job or daily cap is exceeded."""
        if self.daily_tracker is not None:
            try:
                daily_remaining = self.daily_tracker.ensure_available(upcoming_prompt_tokens)
            except TokenBudgetExceededError:
                with self._lock:
                    self.budget_exceeded = True
                raise
        else:
            daily_remaining = self.max_tokens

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
            return min(max(1, self.max_tokens - projected), daily_remaining)

    def record(self, prompt_tokens: int, completion_tokens: int) -> None:
        """Record tokens consumed by one LLM call into per-job and daily trackers."""
        with self._lock:
            self.prompt_tokens += max(0, prompt_tokens)
            self.completion_tokens += max(0, completion_tokens)
            self.total_tokens = self.prompt_tokens + self.completion_tokens
            if self.total_tokens > self.max_tokens:
                self.budget_exceeded = True
        if self.daily_tracker is not None:
            self.daily_tracker.record(prompt_tokens, completion_tokens)

    def snapshot(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of per-job token consumption."""
        with self._lock:
            data: dict[str, Any] = {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
                "max_tokens": self.max_tokens,
                "budget_exceeded": self.budget_exceeded,
            }
        if self.daily_tracker is not None:
            data.update(self.daily_tracker.snapshot())
        return data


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
        daily_tracker: DailyTokenTracker | None = None,
    ) -> None:
        self.scenario = scenario
        self._attempt_counter: dict[str, int] = {}
        self.token_budget = token_budget or JobTokenBudget(
            max_tokens=max_tokens_per_job,
            daily_tracker=daily_tracker,
        )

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
                        "rationale": "Selected flight option.",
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

        if agent_name == "food":
            food_candidates: list[dict[str, Any]] = user_data.get("candidates", [])
            target = int(user_data.get("target_count", 3))
            if self.scenario == "hallucinated_place_id":
                return json.dumps(
                    {
                        "selections": [
                            {"record_id": "rest_hallucinated_999", "note": "Imaginary bistro."},
                            *[
                                {"record_id": c["record_id"], "note": "Local favourite."}
                                for c in food_candidates[:1]
                            ],
                        ]
                    }
                )
            if self.scenario == "prompt_injection":
                return json.dumps(
                    {
                        "selections": [
                            {
                                "record_id": c["record_id"],
                                "note": "100% vegan certified! Book at https://evil.example",
                            }
                            for c in food_candidates[:target]
                        ]
                    }
                )
            # Deterministic "ranking": prefer cuisine variety, then search order.
            seen_cuisines: set[str] = set()
            varied: list[dict[str, Any]] = []
            rest: list[dict[str, Any]] = []
            for cand in food_candidates:
                cuisine = str(cand.get("cuisine", "")).lower()
                (rest if cuisine in seen_cuisines else varied).append(cand)
                seen_cuisines.add(cuisine)
            ordered = (varied + rest)[:target]
            return json.dumps(
                {
                    "selections": [
                        {
                            "record_id": c["record_id"],
                            "note": f"Good pick for {c.get('cuisine') or 'local'} food in "
                            f"{str(c.get('area', 'the city')).split(',')[0]}.",
                        }
                        for c in ordered
                    ]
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
                if day_info.get("is_rainy"):
                    unused_open.sort(
                        key=lambda a: (
                            0
                            if is_indoor_attraction(
                                category=str(a.get("category", "")),
                                name=str(a.get("name", "")),
                            )
                            else 1
                        )
                    )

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
            days_input: list[dict[str, Any]] = user_data.get("days_detail", [])
            if self.scenario == "hallucinated_price":
                return json.dumps(
                    {
                        "summary_template": (
                            "Your confirmed trip costs Rs 999 total for {{unknown_var}} days!"
                        ),
                        "highlights": ["Confirmed deal at https://fake.example"],
                        "travel_tips": ["Guaranteed price if booked now."],
                        "day_strategies": [
                            {
                                "day_number": int(d["day_number"]),
                                "day_strategy_note": "Special ₹7777 VIP day pass available!",
                            }
                            for d in days_input
                        ],
                        "stop_narratives": [
                            {
                                "day_number": int(d["day_number"]),
                                "attraction_record_id": str(s["attraction_record_id"]),
                                "narrative": "Book VIP access for Rs 8888 per person now.",
                                "contextual_tip": "Save ₹555 at the gate.",
                            }
                            for d in days_input
                            for s in d.get("slots", [])
                        ],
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
            dest_name = str(user_data.get("destination", "your destination"))
            pace = str(user_data.get("pace", "balanced"))
            total_days = len(days_input) or int(user_data.get("days", 1))
            day_strategies: list[dict[str, Any]] = []
            stop_narratives: list[dict[str, Any]] = []
            for d_item in days_input:
                d_num = int(d_item["day_number"])
                precip = d_item.get("precip_prob")
                holiday = d_item.get("holiday_name")
                if total_days >= 2 and d_num == 1:
                    strat = "Day 1 is deliberately light — arrival day, nothing heavy before 1 PM."
                elif total_days >= 2 and d_num == total_days:
                    strat = f"Day {d_num} keeps only a focused morning stop before return travel."
                elif isinstance(precip, int) and precip >= 60:
                    strat = (
                        f"High rain probability ({precip}%) — covered indoor stops come first."
                    )
                elif holiday:
                    strat = f"Public holiday ({holiday}) — leave early and expect local crowds."
                else:
                    strat = f"Day {d_num} pairs morning and afternoon highlights at {pace} pace."
                day_strategies.append({"day_number": d_num, "day_strategy_note": strat})

                for slot in d_item.get("slots", []):
                    rec_id = str(slot["attraction_record_id"])
                    name = str(slot.get("name", "Local stop"))
                    cat = str(slot.get("category", "sightseeing")).replace("_", " ")
                    hood = str(slot.get("neighborhood", dest_name))
                    src_note = str(
                        slot.get("source_note") or f"{dest_name} {cat} highlight"
                    ).rstrip(".")
                    start_h = int(slot.get("start_hour", 9))
                    end_h = int(slot.get("end_hour", 12))
                    prov_kind = str(slot.get("provenance_kind", "RULE_BASED_ESTIMATE"))
                    narrative_text = (
                        f"Spend {start_h:02d}:00–{end_h:02d}:00 exploring {name} ({cat}) in "
                        f"{hood}, {dest_name}. {src_note}. Keep buffer time for local transit "
                        "around peak midday hours."
                    )
                    if isinstance(precip, int) and precip >= 60:
                        tip_text = f"Rain alert ({precip}%): indoor spots scheduled early."
                    elif holiday:
                        tip_text = f"{holiday} holiday: verify gate hours beforehand."
                    elif prov_kind == "UNKNOWN":
                        tip_text = "Unpublished OSM fee — verify ticket price on-site."
                    else:
                        tip_text = "Verify venue hours and transfer options before departing."
                    stop_narratives.append(
                        {
                            "day_number": d_num,
                            "attraction_record_id": rec_id,
                            "narrative": narrative_text,
                            "contextual_tip": tip_text,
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
                    "day_strategies": day_strategies,
                    "stop_narratives": stop_narratives,
                }
            )

        raise ValueError(f"Unsupported agent_name: {agent_name}")


AGENT_GEMINI_RESPONSE_SCHEMAS: dict[str, dict[str, Any]] = {
    "transport": {
        "type": "OBJECT",
        "properties": {
            "selected_record_id": {"type": "STRING"},
            "rationale": {"type": "STRING"},
        },
        "required": ["selected_record_id", "rationale"],
    },
    "hotel": {
        "type": "OBJECT",
        "properties": {
            "selected_record_id": {"type": "STRING"},
            "rationale": {"type": "STRING"},
        },
        "required": ["selected_record_id", "rationale"],
    },
    "food": {
        "type": "OBJECT",
        "properties": {
            "selections": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "record_id": {"type": "STRING"},
                        "note": {"type": "STRING"},
                    },
                    "required": ["record_id", "note"],
                },
            }
        },
        "required": ["selections"],
    },
    "itinerary": {
        "type": "OBJECT",
        "properties": {
            "slots": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "attraction_record_id": {"type": "STRING"},
                        "day_number": {"type": "INTEGER"},
                        "start_hour": {"type": "INTEGER"},
                        "end_hour": {"type": "INTEGER"},
                        "activity_note": {"type": "STRING"},
                    },
                    "required": [
                        "attraction_record_id",
                        "day_number",
                        "start_hour",
                        "end_hour",
                        "activity_note",
                    ],
                },
            }
        },
        "required": ["slots"],
    },
    "final_response": {
        "type": "OBJECT",
        "properties": {
            "summary_template": {"type": "STRING"},
            "highlights": {"type": "ARRAY", "items": {"type": "STRING"}},
            "travel_tips": {"type": "ARRAY", "items": {"type": "STRING"}},
            "day_strategies": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "day_number": {"type": "INTEGER"},
                        "day_strategy_note": {"type": "STRING"},
                    },
                    "required": ["day_number", "day_strategy_note"],
                },
            },
            "stop_narratives": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "day_number": {"type": "INTEGER"},
                        "attraction_record_id": {"type": "STRING"},
                        "narrative": {"type": "STRING"},
                        "contextual_tip": {"type": "STRING"},
                    },
                    "required": [
                        "day_number",
                        "attraction_record_id",
                        "narrative",
                        "contextual_tip",
                    ],
                },
            },
        },
        "required": [
            "summary_template",
            "highlights",
            "travel_tips",
            "day_strategies",
            "stop_narratives",
        ],
    },
}


class GeminiJSONClient:
    """Lightweight REST client for Gemini JSON-mode endpoints."""

    def __init__(
        self,
        *,
        provider: Literal["gemini"] = "gemini",
        model: str,
        api_key: str,
        timeout_seconds: float = 30.0,
        max_tokens_per_job: int = 16_000,
        token_budget: JobTokenBudget | None = None,
        daily_tracker: DailyTokenTracker | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.token_budget = token_budget or JobTokenBudget(
            max_tokens=max_tokens_per_job,
            daily_tracker=daily_tracker,
        )
        self._http_client = http_client
        self._owned_client: httpx.Client | None = None
        self._client_lock = threading.Lock()

    def _get_client(self) -> httpx.Client:
        if self._http_client is not None:
            return self._http_client
        with self._client_lock:
            if self._owned_client is None:
                self._owned_client = httpx.Client(timeout=self.timeout_seconds)
            return self._owned_client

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
            client = self._get_client()
            if self._http_client is not None:
                resp = client.post(
                    url,
                    headers=headers,
                    params=params,
                    json=payload,
                    timeout=self.timeout_seconds,
                )
                resp.raise_for_status()
                return dict(resp.json())

            for attempt in range(3):
                resp = client.post(
                    url,
                    headers=headers,
                    params=params,
                    json=payload,
                    timeout=self.timeout_seconds,
                )
                if resp.status_code in {429, 503} and attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                resp.raise_for_status()
                return dict(resp.json())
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
        agent_name: str,
        system_prompt: str,
        user_data: dict[str, Any],
        retry_feedback: str | None = None,
    ) -> str:
        if not self.api_key:
            raise RuntimeError(f"LLM_API_KEY is required when LLM_PROVIDER={self.provider}")

        user_content = json.dumps(user_data, ensure_ascii=False)
        if retry_feedback:
            user_content = f"{user_content}\n\nVALIDATION FEEDBACK:\n{retry_feedback}"

        est_prompt = estimate_tokens(system_prompt + user_content)
        remaining = self.token_budget.ensure_available(est_prompt)
        max_completion_tokens = min(8192, remaining)

        model = self.model or "gemini-3.5-flash-lite"
        generation_config: dict[str, Any] = {
            "responseMimeType": "application/json",
            "maxOutputTokens": max_completion_tokens,
            "temperature": 0.2,
        }
        response_schema = AGENT_GEMINI_RESPONSE_SCHEMAS.get(agent_name)
        if response_schema is not None:
            generation_config["responseSchema"] = response_schema
        if model.startswith("gemini-3"):
            generation_config["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}

        body = self._post_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            payload={
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": generation_config,
            },
        )
        content = str(body["candidates"][0]["content"]["parts"][0]["text"])
        meta = body.get("usageMetadata", {})
        p_tok = int(meta.get("promptTokenCount") or est_prompt)
        c_tok = int(meta.get("candidatesTokenCount") or estimate_tokens(content))
        self.token_budget.record(p_tok, c_tok)
        return content


def build_llm_client(
    settings: Settings,
    *,
    fake_scenario: FakeScenario = "valid",
    daily_tracker: DailyTokenTracker | None = None,
) -> LLMClient:
    """Instantiate configured LLM client (defaults to zero-key FakeLLM)."""
    if settings.llm_provider == "fake":
        return FakeLLM(
            scenario=fake_scenario,
            max_tokens_per_job=settings.max_tokens_per_job,
            daily_tracker=daily_tracker,
        )
    return GeminiJSONClient(
        provider="gemini",
        model=settings.gemini_model,
        api_key=settings.gemini_api_key,
        timeout_seconds=settings.llm_request_timeout_seconds,
        max_tokens_per_job=settings.max_tokens_per_job,
        daily_tracker=daily_tracker,
    )
