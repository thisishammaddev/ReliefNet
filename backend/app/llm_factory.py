
import os
class MockLLM:
    name="mock-rule-based"
    def invoke(self, prompt):
        p=str(prompt).lower()
        if "rescue" in p: msg="MockLLM: prioritise highest severity, nearest victims first."
        elif "supply" in p: msg="MockLLM: allocate scarce supplies by severity, reserve 10% emergency stock."
        elif "hospital" in p: msg="MockLLM: assign critical victims to nearest hospital with free beds."
        elif "fair" in p or "monitor" in p: msg="MockLLM: rebalance aid toward the most underserved zone."
        else: msg="MockLLM: coordinate rescue, supply and hospital agents for this tick."
        class R: pass
        r=R(); r.content=msg; return r
def get_llm():
    """Gemini -> OpenRouter -> Mock. Never requires a key."""
    if os.getenv("GOOGLE_API_KEY"):
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
            return ChatGoogleGenerativeAI(model=os.getenv("GEMINI_MODEL","gemini-3.1-flash-lite"), google_api_key=os.getenv("GOOGLE_API_KEY"), temperature=0.2)
        except Exception: pass
    if os.getenv("OPENROUTER_API_KEY"):
        try:
            from langchain_openai import ChatOpenAI
            return ChatOpenAI(model=os.getenv("OPENROUTER_MODEL","openrouter/free"), api_key=os.getenv("OPENROUTER_API_KEY"), base_url="https://openrouter.ai/api/v1", temperature=0.2)
        except Exception: pass
    return MockLLM()
def llm_info():
    if os.getenv("GOOGLE_API_KEY"): return {"provider":"google-gemini","model":os.getenv("GEMINI_MODEL","gemini-3.1-flash-lite"),"free":True}
    if os.getenv("OPENROUTER_API_KEY"): return {"provider":"openrouter","model":os.getenv("OPENROUTER_MODEL","openrouter/free"),"free":True}
    return {"provider":"mock-rule-based","model":"deterministic-offline","free":True}
def llm_text(prompt):
    try:
        r=get_llm().invoke(prompt); return getattr(r,"content",str(r))
    except Exception: return MockLLM().invoke(prompt).content
