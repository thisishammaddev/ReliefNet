import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError

# Hard cap on any single real-LLM call. A slow/hanging free provider must never
# stall a simulation tick: on timeout we fall back to the rule-based message.
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "20"))
_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="llm-call")
_events = []  # human-readable LLM fallback events, drained by the coordination layer


def _record_event(msg):
    _events.append(msg)


def pop_llm_events():
    """Return (and clear) LLM timeout/error fallback events since the last call."""
    ev = list(_events)
    _events.clear()
    return ev


class MockLLM:
    name = "mock-rule-based"

    def invoke(self, prompt):
        # Routing order matters: the coordinator prompt mentions the other
        # teams, so it is matched first. All messages are written in super
        # simple everyday English so anyone can understand the activity feed.
        p = str(prompt).lower()
        if "coordinat" in p:
            msg = "I am sending rescue teams first to the places with the most very sick people."
        elif "rescue" in p:
            msg = "I rescue the most sick people first, then the people closest to us."
        elif "supply" in p:
            msg = "I give food, water and medicine first to the people who need them most, and I keep a little saved for emergencies."
        elif "hospital" in p:
            msg = "I give hospital beds to the most sick people, at the nearest hospital with free beds."
        elif "fair" in p or "monitor" in p:
            msg = "I check that every place gets its fair share of help, and I ask the team to fix the plan if one place is left behind."
        else:
            msg = "I help the rescue, supply and hospital teams work together on this step."
        class R:
            pass
        r = R()
        r.content = msg
        return r


def get_llm():
    """Gemini -> OpenRouter -> Mock. Never requires a key."""
    if os.getenv("GOOGLE_API_KEY"):
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
            return ChatGoogleGenerativeAI(model=os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"), google_api_key=os.getenv("GOOGLE_API_KEY"), temperature=0.2)
        except Exception:
            pass
    if os.getenv("OPENROUTER_API_KEY"):
        try:
            from langchain_openai import ChatOpenAI
            return ChatOpenAI(model=os.getenv("OPENROUTER_MODEL", "openrouter/free"), api_key=os.getenv("OPENROUTER_API_KEY"), base_url="https://openrouter.ai/api/v1", temperature=0.2)
        except Exception:
            pass
    return MockLLM()


def llm_info():
    if os.getenv("GOOGLE_API_KEY"):
        return {"provider": "google-gemini", "model": os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"), "free": True}
    if os.getenv("OPENROUTER_API_KEY"):
        return {"provider": "openrouter", "model": os.getenv("OPENROUTER_MODEL", "openrouter/free"), "free": True}
    return {"provider": "mock-rule-based", "model": "deterministic-offline", "free": True}


def _clean_text(content, limit=300):
    """Normalise provider output to one short plain-text line.

    Gemini 3.x returns a list of content blocks ([{'type':'text','text':...}]);
    extract the text, collapse whitespace, and cap the length so agent log
    entries stay readable in the dashboard and state stays small.
    """
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(str(b.get("text", "")))
            elif isinstance(b, str):
                parts.append(b)
        content = " ".join(parts)
    text = " ".join(str(content).split())
    return text[:limit].rstrip() + ("…" if len(text) > limit else "")


def llm_text(prompt, timeout=None, agent_style=True):
    """One LLM call with a hard timeout and graceful rule-based fallback.

    Mock/offline mode answers instantly. Real providers run in a worker thread;
    if they exceed `timeout` seconds (default LLM_TIMEOUT_SECONDS, 20s) or raise,
    the deterministic MockLLM message for the same prompt is returned instead and
    a fallback event is recorded (see pop_llm_events) so the UI log can show it.

    agent_style=True (default, used by the coordination agents) appends the
    one-short-sentence agent instruction. The dashboard CHAT passes
    agent_style=False: that instruction ("say WHAT you did and WHERE") pushed
    chat answers toward first-person agent strategy sentences, which is wrong
    for a chatbot answering questions.
    """
    llm = get_llm()
    if isinstance(llm, MockLLM):
        return llm.invoke(prompt).content
    timeout = LLM_TIMEOUT_SECONDS if timeout is None else timeout
    if agent_style:
        prompt = (str(prompt) + "\n\nIMPORTANT — how to reply: Use SUPER SIMPLE everyday English, like "
              "talking to a 12-year-old. Reply in ONE short sentence, max 20 words. "
              "Never use hard or technical words like: acuity, prioritize, allocate, utilize, "
              "distribute, resource, optimal, essential, requirements, immediate, facility, inventory. "
              "Use simple words instead: 'very sick' not 'high acuity', 'give first' not 'prioritize', "
              "'use' not 'utilize'. Say WHAT you did and WHERE, with numbers if you know them. "
              "Good example: 'I gave hospital beds to the most sick people first, so they get care fast.' "
              "No lists, no headings, no essay, no follow-up questions.")
    fut = _executor.submit(llm.invoke, prompt)
    try:
        r = fut.result(timeout=timeout)
        return _clean_text(getattr(r, "content", str(r)))
    except FuturesTimeoutError:
        _record_event(f"The AI brain was too slow (timeout after {timeout:.0f} seconds), so the simple rules were used for this job instead.")
        return MockLLM().invoke(prompt).content
    except Exception as e:
        _record_event(f"The AI brain had a problem ({type(e).__name__}), so the simple rules were used for this job instead.")
        return MockLLM().invoke(prompt).content
