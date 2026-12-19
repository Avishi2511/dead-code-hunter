"""Regression: code reached through objects of unknown type must not be reported as dead.

Shaped after a real FastAPI gateway whose cleanup patch deleted its whole request path: the
route called ``request.app.state.service.handle_chat(...)``, which cannot be typed statically,
so ``handle_chat`` and everything it called looked unreachable.
"""

from __future__ import annotations

README = """
    # Gateway

    ```bash
    pip install -r requirements.txt
    uvicorn app.main:get_app --factory --reload
    ```
"""
PROCFILE = "web: uvicorn app.main:get_app --factory\n"

GATEWAY = {
    "requirements.txt": "fastapi\nuvicorn[standard]\nrequests\n",
    "app/__init__.py": "",
    "app/errors.py": """
        class GatewayError(Exception):
            pass

        class RequestTooLargeError(GatewayError):
            pass

        class InputBlockedError(GatewayError):
            pass
    """,
    "app/aliases.py": """
        def resolve_alias(alias):
            return alias.upper()
    """,
    "app/service.py": """
        from dataclasses import dataclass

        from app.aliases import resolve_alias
        from app.errors import InputBlockedError, RequestTooLargeError


        def enforce_limits(body):
            if len(body) > 10:
                raise RequestTooLargeError()


        @dataclass
        class _Outcome:
            status: str = "success"


        class GatewayService:
            def __init__(self, provider):
                self.provider = provider

            async def handle_chat(self, body):
                outcome = _Outcome()
                return await self._process(body, outcome)

            async def _process(self, body, outcome):
                enforce_limits(body)
                if body == "blocked":
                    raise InputBlockedError()
                return self.provider.complete(resolve_alias(body))
    """,
    "app/providers.py": """
        def _approx_tokens(text):
            return max(1, len(text) // 4)


        class MockProvider:
            def complete(self, text):
                return {"text": text, "tokens": _approx_tokens(text)}
    """,
    "app/chat.py": """
        from fastapi import APIRouter, Request

        router = APIRouter()


        @router.post("/v1/chat")
        async def chat(body: str, request: Request):
            return await request.app.state.service.handle_chat(body)
    """,
    "app/main.py": """
        from fastapi import FastAPI

        from app import chat
        from app.providers import MockProvider
        from app.service import GatewayService


        def create_app():
            app = FastAPI()
            app.state.service = GatewayService(MockProvider())
            app.include_router(chat.router)
            return app


        def get_app():
            return create_app()
    """,
}


def test_request_path_behind_untyped_app_state_is_live(scan):
    s = scan({**GATEWAY, "Procfile": PROCFILE})
    assert not [f for f in s.result.findings if f.file.startswith("app/")]
    reported = {f.name for f in s.result.findings}
    for name in (
        "GatewayService.handle_chat",
        "GatewayService._process",
        "enforce_limits",
        "_Outcome",
        "resolve_alias",
        "RequestTooLargeError",
        "InputBlockedError",
        "MockProvider.complete",
        "_approx_tokens",
    ):
        assert name not in reported, f"{name} is used but was reported as dead"


def test_readme_server_command_is_an_entry_point_and_a_dependency_use(scan):
    s = scan({**GATEWAY, "README.md": README})
    assert not s.result.warnings  # the README command is found as the entry point
    assert "get_app" not in s.names("unused_function")
    unused_deps = s.names("unused_dependency")
    assert "uvicorn" not in unused_deps
    assert "requests" in unused_deps  # `pip install` in a README is not a use


def test_untyped_call_does_not_revive_methods_of_unused_classes(scan):
    s = scan(
        {
            "app.py": """
            class Used:
                def run(self):
                    return 1

            class Unused:
                def run(self):
                    return 2

            def make():
                return Used()

            def main():
                return make().run()

            if __name__ == "__main__":
                main()
            """
        }
    )
    assert s.names("unused_class") == {"Unused"}
    assert "Used.run" not in s.names("unused_method")


def test_callees_inherit_doubt_from_a_doubtful_dead_caller(scan):
    s = scan(
        {
            "app.py": """
            from somelib import register


            def main():
                return 1


            @register
            def handler():
                return _helper()


            def _helper():
                return 2


            def truly_dead():
                return _other()


            def _other():
                return 3


            if __name__ == "__main__":
                main()
            """
        }
    )
    helper = s.find(name="_helper")[0]
    assert helper.level != "high"
    assert "doubtful_dead_caller" in {e.code for e in helper.evidence}
    other = s.find(name="_other")[0]  # its only caller has nothing that suggests it is used
    assert other.level == "high"
    assert "doubtful_dead_caller" not in {e.code for e in other.evidence}
