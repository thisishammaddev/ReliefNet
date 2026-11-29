
import os
def test_factory_falls_back_to_mock(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY",raising=False); monkeypatch.delenv("OPENROUTER_API_KEY",raising=False)
    from app.llm_factory import get_llm, llm_info
    assert get_llm().invoke("rescue plan").content
    assert llm_info()["provider"]=="mock-rule-based"
