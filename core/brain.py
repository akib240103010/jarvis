from collections.abc import Callable
from datetime import datetime
import re

from google import genai
from google.genai import types

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    MAX_HISTORY_TURNS,
    SYSTEM_PROMPT,
)
from memory.store import get_all_facts
from tools.app_launcher import close_app, open_app, open_website, search_web
from tools.productivity import (
    add_note,
    delete_note,
    delete_reminder,
    forget_fact,
    get_notes,
    get_weather,
    list_memories,
    list_reminders,
    remember_fact,
    set_reminder,
)
from tools.system_ops import (
    get_brightness,
    get_system_stats,
    get_volume,
    lock_screen,
    mute_volume,
    power_action,
    set_brightness,
    set_volume,
    take_screenshot,
)

# Register every Python function Gemini is allowed to call
TOOL_FUNCTIONS: list[Callable] = [
    # System controls
    get_volume,
    set_volume,
    mute_volume,
    get_brightness,
    set_brightness,
    get_system_stats,
    take_screenshot,
    lock_screen,
    power_action,
    # App & web controls
    open_app,
    close_app,
    open_website,
    search_web,
    # Long-term memory, notes, reminders & weather
    remember_fact,
    forget_fact,
    list_memories,
    add_note,
    get_notes,
    delete_note,
    set_reminder,
    list_reminders,
    delete_reminder,
    get_weather,
]
TOOL_MAP: dict[str, Callable] = {fn.__name__: fn for fn in TOOL_FUNCTIONS}

RISKY_TOOLS = {"power_action"}
MAX_TOOL_ROUNDS = 5


def _clean_for_speech(text: str) -> str:
    """Strip stray markdown formatting so TTS reads cleanly."""
    cleaned = re.sub(r"[*_`#]+", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


class JarvisBrain:
    def __init__(
        self,
        confirm_callback: Callable[[str], bool] | None = None,
    ) -> None:
        if not GEMINI_API_KEY or GEMINI_API_KEY == "paste_your_real_api_key_here":
            raise ValueError(
                "Missing GEMINI_API_KEY in .env. Add your key from Google AI Studio."
            )

        self.client = genai.Client(api_key=GEMINI_API_KEY)
        self.history: list[types.Content] = []
        self.confirm_callback = confirm_callback

    def clear_memory(self) -> None:
        """Wipe short-term conversation history (keeps SQLite long-term memory)."""
        self.history.clear()

    def _build_system_instruction(self) -> str:
        now = datetime.now().strftime("%A, %B %d, %Y at %I:%M %p")
        instruction = f"{SYSTEM_PROMPT}\nCurrent local date and time: {now}."

        facts = get_all_facts()
        if facts:
            facts_block = "\n".join(f"- {k}: {v}" for k, v in facts.items())
            instruction += f"\n\nSaved long-term memories about the user:\n{facts_block}"

        return instruction

    def _execute_tool(self, name: str, raw_args: dict | None) -> str:
        """Validate, guard risky calls, and run a local tool."""
        func = TOOL_MAP.get(name)
        if func is None:
            return f"Unknown tool: {name}"

        args = dict(raw_args or {})
        print(f"[Tool Call] {name}({args})")

        if name in RISKY_TOOLS:
            action_label = str(args.get("action", name))
            question = (
                f"Are you sure you want to {action_label} your computer? "
                "Say yes to confirm."
            )
            approved = self.confirm_callback(question) if self.confirm_callback else False
            if not approved:
                result = f"Cancelled by user: do not {action_label} the computer."
                print(f"[Safety Guard] {result}")
                return result
            args["confirmed"] = True

        try:
            result = str(func(**args))
        except Exception as e:
            result = f"Tool {name} failed with error: {e}"

        print(f"[Tool Result] {result}")
        return result

    def think(self, user_text: str) -> str:
        """Process user speech, run any needed tools, and return a spoken reply."""
        user_msg = types.Content(
            role="user",
            parts=[types.Part.from_text(text=user_text)],
        )
        turn_contents = self.history + [user_msg]

        config = types.GenerateContentConfig(
            system_instruction=self._build_system_instruction(),
            temperature=0.7,
            tools=TOOL_FUNCTIONS,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                disable=True
            ),
        )

        try:
            for _ in range(MAX_TOOL_ROUNDS):
                response = self.client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=turn_contents,
                    config=config,
                )

                if response.function_calls:
                    if response.candidates and response.candidates[0].content:
                        turn_contents.append(response.candidates[0].content)

                    tool_parts: list[types.Part] = []
                    for call in response.function_calls:
                        tool_name = call.name or ""
                        output = self._execute_tool(tool_name, call.args)
                        tool_parts.append(
                            types.Part.from_function_response(
                                name=tool_name,
                                response={"result": output},
                            )
                        )

                    turn_contents.append(types.Content(role="user", parts=tool_parts))
                    continue

                raw_reply = (response.text or "").strip()
                reply = _clean_for_speech(raw_reply)
                if not reply:
                    return "Done."

                model_msg = types.Content(
                    role="model",
                    parts=[types.Part.from_text(text=reply)],
                )
                self.history.extend([user_msg, model_msg])

                max_messages = MAX_HISTORY_TURNS * 2
                if len(self.history) > max_messages:
                    self.history = self.history[-max_messages:]

                return reply

            return "I reached the maximum number of tool steps for that request."

        except Exception as e:
            print(f"[Brain Error] {e}")
            raise