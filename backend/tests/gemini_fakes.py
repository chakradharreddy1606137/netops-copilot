"""A scripted stand-in for the google-genai client, built from the SDK's own
types, so the Gemini loop can be tested without network access or a key."""

from types import SimpleNamespace

from google.genai import errors, types

from .fakes import TIMER_DIAGNOSIS


def call(name, id_=None, **args):
    return types.Part(function_call=types.FunctionCall(name=name, args=args, id=id_), thought_signature=b"sig-" + name.encode())


def say(text):
    return types.Part(text=text)


def reply(*parts, finish="STOP"):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)), finish_reason=finish)],
        usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=900, candidates_token_count=150, thoughts_token_count=50),
        model_version="gemini-3.8-flash",
    )


def rate_limited(per_day=False):
    quota = "GenerateRequestsPerDayPerProjectPerModel-FreeTier" if per_day else "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"
    return errors.ClientError(429, {"error": {
        "code": 429, "status": "RESOURCE_EXHAUSTED", "message": "You exceeded your current quota.",
        "details": [
            {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": quota}]},
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "2s"},
        ],
    }})


class FakeGemini:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": list(contents), "config": config})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def gemini_timer_script():
    return [
        reply(say("Checking neighbors."), call("run_show_command", "g1", device="R1", command="show ip ospf neighbor")),
        reply(call("run_show_command", device="R1", command="show logging"), call("search_runbooks", query="hello timer standard")),
        reply(call("submit_diagnosis", "g4", **TIMER_DIAGNOSIS)),
    ]
