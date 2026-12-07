import json
import sys

from aimm_configure import chat
from aimm_configure.agent import MAX_STEPS_WITHOUT_USER, find_ai, parse_reply, system_prompt

from .conftest import BASE, ScriptedAI, ScriptedUI

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def tool(name, **args):
    return json.dumps({"tool": name, "args": args})


def say(text):
    return json.dumps({"say": text})


def test_parse_reply():
    assert parse_reply('{"say": "hi"}') == {"say": "hi"}
    assert parse_reply('```json\n{"tool": "check", "args": {}}\n```') == {
        "tool": "check",
        "args": {},
    }
    # extra text around it, and a nested object
    text = 'Sure! {"tool": "update_section", "args": {"section": "item.a", "values": {"x": 1}}} ok'
    assert parse_reply(text) == {
        "tool": "update_section",
        "args": {"section": "item.a", "values": {"x": 1}},
    }
    # args beside the tool name
    assert parse_reply('{"tool": "guide", "kind": "item"}') == {
        "tool": "guide",
        "args": {"kind": "item"},
    }
    # plain text is a message; a broken call is not
    assert parse_reply("Hello there") == {"say": "Hello there"}
    assert "invalid" in parse_reply('{"tool": "check", ')
    assert "invalid" in parse_reply("")


def test_system_prompt_lists_the_tools():
    text = system_prompt()
    for name in ("list_sections", "update_section", "save", "finish"):
        assert f"- {name}:" in text
    assert "exactly one JSON object" in text


def test_find_ai(base):
    config = tomllib.loads(BASE)
    ai = find_ai(config)
    assert isinstance(ai, ScriptedAI) and ai.config.name == "scripted"
    config["ai"] = {"off": {"provider": "scripted", "enabled": False}, **config["ai"]}
    assert find_ai(config).config.name == "scripted"
    assert find_ai({"ai": {"bad": {"provider": "nothing"}}}) is None
    assert find_ai({}) is None


async def test_chat_adds_an_item(base, tenant):
    ScriptedAI.script.extend(
        [
            say("You search the demo marketplace. What would you like to watch for?"),
            tool("guide", kind="item"),
            tool(
                "update_section",
                section="item.iphone",
                values={
                    "search_phrases": ["iphone", "used iphone"],
                    "max_price": 300,
                    "description": "A used iPhone in good condition.",
                },
            ),
            tool("save"),
            say("Saved. Anything else?"),
            tool("finish", message="Bye!"),
        ]
    )
    ui = ScriptedUI(replies=["watch for a used iPhone under $300", "no"], confirms=[True])
    assert await chat(tenant, ui, base=base) is True
    data = tomllib.loads(tenant.read_text())
    assert data == {
        "item": {
            "iphone": {
                "search_phrases": ["iphone", "used iphone"],
                "max_price": 300,
                "description": "A used iPhone in good condition.",
            }
        }
    }
    assert base.read_text() == BASE
    said = ui.text()
    assert "You search the demo marketplace" in said and "Bye!" in said
    assert "still needs fixing: Config file does not contain a user section." in said
    # the AI saw the tool results, never the secret of the base
    systems = {s for s, _ in ScriptedAI.prompts}
    assert len(systems) == 1
    prompts = [p for _, p in ScriptedAI.prompts]
    assert all("sk-very-secret" not in p for p in prompts)
    assert "USER: watch for a used iPhone under $300" in prompts[1]
    assert "TOOL RESULT (guide)" in prompts[2]
    assert '"saved": true' in prompts[4]


async def test_invalid_answers_and_tool_errors_go_back_to_the_ai(base):
    ScriptedAI.script.extend(
        [
            '{"tool": "check", ',
            tool("show_section", section="item"),
            tool("finish"),
        ]
    )
    ui = ScriptedUI()
    assert await chat(base, ui) is False
    prompts = [p for _, p in ScriptedAI.prompts]
    assert "not one JSON object" in prompts[1]
    assert "Name the section" in prompts[2]


async def test_step_limit(base):
    ScriptedAI.script.extend([tool("check")] * (MAX_STEPS_WITHOUT_USER + 1) + [tool("finish")])
    await chat(base, ScriptedUI())
    assert "Too many tool calls" in ScriptedAI.prompts[-1][1]


async def test_leaving_drops_an_unsaved_change(base):
    ScriptedAI.script.extend(
        [
            tool("update_section", section="item.bike", values={"search_phrases": ["bike"]}),
            say("Shall I save it?"),
        ]
    )
    ui = ScriptedUI()  # the user leaves (EOF)
    assert await chat(base, ui) is False
    assert base.read_text() == BASE
    assert "dropped" in ui.text()


async def test_quit_offers_to_save(base):
    ScriptedAI.script.extend(
        [
            tool("update_section", section="item.bike", values={"search_phrases": ["bike"]}),
            say("Anything else?"),
        ]
    )
    ui = ScriptedUI(replies=["/quit"], confirms=[True])
    assert await chat(base, ui) is True
    assert "bike" in tomllib.loads(base.read_text())["item"]


async def test_failing_ai_falls_back_to_the_guided_flow(base):
    ScriptedAI.script.extend([RuntimeError("down"), RuntimeError("still down")])
    ui = ScriptedUI(replies=["5"])
    assert await chat(base, ui) is False
    said = ui.text()
    assert "The AI service failed: scripted: still down" in said
    assert "guided setup" in said


async def test_saying_how_to_run(base, tenant):
    base.write_text(BASE + "\n[user]\n")
    ScriptedAI.script.extend(
        [
            tool("update_section", section="item.bike", values={"search_phrases": ["bike"]}),
            tool("save"),
            tool("finish"),
        ]
    )
    ui = ScriptedUI(confirms=[True])
    assert await chat(tenant, ui, base=base) is True
    assert ui.said[-1] == (
        "success",
        f"Run `aimm run {tenant}` to start monitoring (a running aimm picks up the change).",
    )
