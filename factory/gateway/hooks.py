"""The request fixes of the factory's gateway. The config loads them: `callbacks: hooks.fixes`.

Two fixes, both for a local model behind an OpenAI-style server (vLLM):

1. One system message, first. Some chat templates (Qwen) refuse more than one system message,
   or one that is not first. Claude Code sends several system blocks; Codex sends developer
   items inside `input`. All of them are folded into one leading system message.
2. The effort. A model may take only some efforts, and answer 500 on another one. The effort a
   tool sends is changed to the one in the map of that model (LOCAL_EFFORT_CODING and
   LOCAL_EFFORT_FAST in .factory/local.env). null switches thinking off. A model with no map,
   and an effort the map does not name, pass unchanged.

The maps are read from the config file the factory wrote (`model_info.factory_effort`). This
file is mounted into the container read-only. It holds no key, no address and no model name.

It also writes the gateway's own log of each call, for `make trial`: one `factory-call` line
when a call comes in (the model name asked, unchanged) and one when it is answered (the
model the gateway called, the model the answer names, tokens, the output cap) or fails. Never
a prompt or an answer's text. The lines name models; `make trial` saves roles instead.
"""
from __future__ import annotations

import json
import os
import time

try:
    from litellm.integrations.custom_logger import CustomLogger
except ImportError:     # the factory's tests run without the gateway's own packages
    class CustomLogger:  # type: ignore[no-redef]
        pass

CONFIG = os.environ.get("GATEWAY_CONFIG", "/app/config.yaml")
SYSTEM_ROLES = ("system", "developer")


def text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return ""


def fold_messages(messages: list) -> list:
    """Every system or developer message, merged into one system message at the start."""
    system = [m for m in messages if isinstance(m, dict) and m.get("role") in SYSTEM_ROLES]
    if not system or (len(system) == 1 and messages[0] is system[0]
                      and system[0].get("role") == "system"):
        return messages
    merged = {"role": "system", "content": "\n\n".join(text(m.get("content")) for m in system)}
    return [merged, *(m for m in messages if not any(m is s for s in system))]


def fold_input(data: dict) -> dict:
    """A Responses request (Codex): its system and developer items become its instructions."""
    items = data.get("input")
    if not isinstance(items, list):
        return data
    system = [i for i in items if isinstance(i, dict) and i.get("role") in SYSTEM_ROLES]
    if not system:
        return data
    parts = [data.get("instructions"), *(text(i.get("content")) for i in system)]
    data["instructions"] = "\n\n".join(part for part in parts if part)
    data["input"] = [i for i in items if not any(i is s for s in system)]
    return data


def tables(config: dict) -> dict[str, dict]:
    """The effort map of each model, by the model as the config names it (provider/id)."""
    found = {}
    for entry in config.get("model_list") or []:
        model = (entry.get("litellm_params") or {}).get("model")
        table = (entry.get("model_info") or {}).get("factory_effort")
        if model and isinstance(table, dict):
            found[model] = table
    return found


def table_for(model: str, maps: dict[str, dict]) -> dict | None:
    """The map of this model. The model may come with its provider in front, or without."""
    for name, table in maps.items():
        if model == name or model == name.split("/", 1)[-1]:
            return table
    return None


def map_effort(kwargs: dict, maps: dict[str, dict]) -> dict:
    effort = kwargs.get("reasoning_effort")
    table = table_for(str(kwargs.get("model") or ""), maps)
    if effort is None or table is None:
        return kwargs
    asked = effort.get("effort") if isinstance(effort, dict) else effort
    if asked not in table:
        return kwargs
    wanted = table[asked]
    if wanted is None:
        kwargs.pop("reasoning_effort", None)
        extra = dict(kwargs.get("extra_body") or {})
        extra["chat_template_kwargs"] = {**(extra.get("chat_template_kwargs") or {}),
                                         "enable_thinking": False}
        kwargs["extra_body"] = extra
    else:
        kwargs["reasoning_effort"] = {**effort, "effort": wanted} if isinstance(effort, dict) \
            else wanted
    return kwargs


def read_tables(path: str) -> dict[str, dict]:
    try:
        import yaml
        with open(path, encoding="utf-8") as file:
            return tables(yaml.safe_load(file) or {})
    except Exception:   # no map: every effort passes unchanged, and the gateway still starts
        return {}


MARK = "factory-call"


def _field(item: object, name: str) -> object:
    if item is None:
        return None
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def asked_record(data: dict, now: float) -> dict:
    return {"id": data.get("litellm_call_id"), "asked": data.get("model"), "at": now}


def answer_record(kwargs: dict, response: object, now: float) -> dict:
    found = kwargs.get("standard_logging_object") or {}
    params = found.get("model_parameters") or {}
    details = _field(_field(response, "usage"), "completion_tokens_details")
    return {"id": kwargs.get("litellm_call_id") or found.get("litellm_call_id"),
            "group": found.get("model_group"), "deployment": found.get("model"),
            "answered": _field(response, "model"),
            "completion_tokens": found.get("completion_tokens"),
            "reasoning_tokens": _field(details, "reasoning_tokens"),
            "max_tokens": params.get("max_tokens") or params.get("max_completion_tokens"),
            "at": now}


def failure_record(kwargs: dict, now: float) -> dict:
    found = kwargs.get("standard_logging_object") or {}
    error = (found.get("error_information") or {}).get("error_class") or "failed"
    return {"id": kwargs.get("litellm_call_id") or found.get("litellm_call_id"),
            "group": found.get("model_group") or None, "error": str(error), "at": now}


def write(record: dict) -> None:
    """One log line. A line that cannot be written is dropped: the call goes on."""
    try:
        print(f"{MARK} {json.dumps(record, default=str)}", flush=True)
    except Exception:
        pass


class Fixes(CustomLogger):
    def __init__(self, maps: dict[str, dict]) -> None:
        super().__init__()
        self.maps = maps

    async def async_pre_call_deployment_hook(self, kwargs, call_type):
        """The last call to the model server, for every kind of request."""
        kwargs = map_effort(kwargs, self.maps)
        if isinstance(kwargs.get("messages"), list):
            kwargs["messages"] = fold_messages(kwargs["messages"])
        return kwargs

    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        """A request as it arrives: a Responses request still has its `input`."""
        write(asked_record(data, time.time()))
        return fold_input(data)

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        write(answer_record(kwargs, response_obj, time.time()))

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        write(failure_record(kwargs, time.time()))

    async def async_post_call_failure_hook(self, request_data, original_exception,
                                           user_api_key_dict, traceback_str=None):
        """A call the gateway refused before any model was called, as an unknown name."""
        write({"id": request_data.get("litellm_call_id"), "asked": request_data.get("model"),
               "error": type(original_exception).__name__, "at": time.time()})


fixes = Fixes(read_tables(CONFIG))
