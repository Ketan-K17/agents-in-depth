#!/usr/bin/env python3
"""
Exercise 2-6: Generate a presentation from a paper with Agent Skills
(a custom, isomorphic Skills mechanism)

This demo recreates the ideas from the "Agent Skills / Progressive Disclosure"
section of Chapter 2 of *Understanding AI Agents*. Because the Anthropic key is
invalid, it uses Azure OpenAI and a custom mechanism isomorphic to Anthropic
Skills. Its central idea is "Progressive Disclosure":

  Layer 1 (metadata): At startup, the agent's system prompt contains only each
                      Skill's name and description (a thin catalog of a few
                      hundred tokens), not its detailed procedure.
  Layer 2 (core procedure): When needed, the agent loads the full SKILL.md with
                            the read_skill tool.
  Layer 3 (details): The agent can use read_skill_file to read reference.md or
                     script source code.

The agent then calls the bundled scripts/generate_pptx.py through
run_skill_script to create a real .pptx with python-pptx, and reads it back to
verify the slide count and each slide title.

Run:
    export AZURE_OPENAI_CHAT_ENDPOINT=https://your-resource.openai.azure.com/
    export AZURE_OPENAI_CHAT_KEY=your-azure-openai-api-key
    export AZURE_OPENAI_CHAT_DEPLOYMENT_NAME=your-deployment-name
    export AZURE_OPENAI_CHAT_MODEL=gpt-5
    export AZURE_API_VERSION=your-api-version
    python demo.py
"""

import argparse
import json
import os
import sys
from pathlib import Path

from openai import AzureOpenAI
from pptx import Presentation

# ---------------------------------------------------------------------------
# Paths and configuration
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
SKILLS_DIR = ROOT / "skills"
PAPER_PATH = ROOT / "papers" / "sample_paper.md"
OUTPUT_DIR = ROOT / "output"

# Load Azure OpenAI configuration from a local .env or the repository-level
# agents/.env file (if python-dotenv is installed). A local file takes
# precedence because load_dotenv does not overwrite existing variables.
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT.parent.parent / ".env")
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

CHAT_DEPLOYMENT_NAME = os.environ.get("AZURE_OPENAI_CHAT_DEPLOYMENT_NAME", "")
CHAT_MODEL_NAME = os.environ.get("AZURE_OPENAI_CHAT_MODEL", "")
API_VERSION = os.environ.get("AZURE_API_VERSION", "")


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------------------
# 第一层：启动时扫描 skills/ 目录，只读取每个 SKILL.md 的 frontmatter
# （name + description），拼成薄目录注入 system prompt。这一步刻意「只看目录」。
# ---------------------------------------------------------------------------
def parse_frontmatter(skill_md: str) -> dict:
    """Parse the name and description from a SKILL.md YAML frontmatter block."""
    meta = {}
    if not skill_md.startswith("---"):
        return meta
    end = skill_md.find("---", 3)
    if end == -1:
        return meta
    for line in skill_md[3:end].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta


def scan_skill_catalog() -> dict:
    """Return {skill_name: {"description": ..., "dir": Path}} metadata only."""
    catalog = {}
    for skill_md in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        meta = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
        name = meta.get("name") or skill_md.parent.name
        catalog[name] = {
            "description": meta.get("description", ""),
            "dir": skill_md.parent,
        }
    return catalog


def build_system_prompt(catalog: dict) -> str:
    lines = [
        "You are an assistant that can use Agent Skills. You do not know every Skill's detailed procedure in advance.",
        "Below is only a thin catalog: each Skill's name and description (routing criteria).",
        "",
        "When a task requires a Skill, you must:",
        "  1) First use read_skill(name) to load its full SKILL.md (Layer 2: core procedure).",
        "  2) Use read_skill_file(name, path) for implementation or styling details in subdocuments or scripts (Layer 3).",
        "  3) Follow SKILL.md and use run_skill_script to call bundled scripts to complete the task.",
        "Do not guess how to invoke a Skill before using read_skill.",
        "",
        "== Installed Skills (thin catalog; metadata only) ==",
    ]
    for name, info in catalog.items():
        lines.append(f"- {name}: {info['description']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 工具实现：read_skill / read_skill_file / run_skill_script
# 这些是「渐进式披露」的通道——第二、三层内容只有被调用时才进入上下文。
# ---------------------------------------------------------------------------
def tool_read_skill(catalog: dict, name: str) -> str:
    info = catalog.get(name)
    if not info:
        return f"[error] Skill not found: {name}"
    content = (info["dir"] / "SKILL.md").read_text(encoding="utf-8")
    log(f"\n  >>> [Progressive Disclosure: Layer 2] Agent calls read_skill('{name}'), "
        f"loading the full SKILL.md ({len(content)} characters)")
    return content


def tool_read_skill_file(catalog: dict, name: str, rel_path: str) -> str:
    info = catalog.get(name)
    if not info:
        return f"[error] Skill not found: {name}"
    target = (info["dir"] / rel_path).resolve()
    # 防目录穿越：必须落在该 skill 目录内
    if not str(target).startswith(str(info["dir"].resolve())):
        return f"[error] Invalid path: {rel_path}"
    if not target.exists():
        return f"[error] File not found: {rel_path}"
    content = target.read_text(encoding="utf-8")
    log(f"  >>> [Progressive Disclosure: Layer 3] Agent calls read_skill_file('{name}', '{rel_path}'), "
        f"loading a supplementary document ({len(content)} characters)")
    return content


def tool_run_skill_script(catalog: dict, name: str, script: str, payload: str,
                          out_path: Path) -> str:
    info = catalog.get(name)
    if not info:
        return f"[error] Skill not found: {name}"
    scripts_dir = (info["dir"] / "scripts").resolve()
    script_path = (scripts_dir / script).resolve()
    # 防目录穿越：脚本会被直接执行，必须落在该 skill 的 scripts 目录内
    if not script_path.is_relative_to(scripts_dir):
        return f"[error] Invalid script path: {script}"
    if not script_path.exists():
        return f"[error] Script not found: {script}"

    # 动态载入捆绑脚本（它就是 Skill 的一部分）
    import importlib.util
    spec = importlib.util.spec_from_file_location("bundled_generator", script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    try:
        data = json.loads(payload) if isinstance(payload, str) else payload
    except json.JSONDecodeError as e:
        return f"[error] Payload is not valid JSON: {e}"

    log(f"  >>> [Run bundled script] run_skill_script('{name}', '{script}') "
        f"generating {out_path.name} ...")
    result = module.build_presentation(data, str(out_path))
    return json.dumps(result, ensure_ascii=False)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_skill",
            "description": "Load the complete SKILL.md for a Skill (core procedure; Layer 2 of progressive disclosure).",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "Skill name"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_skill_file",
            "description": "Read a supplementary document or script source from a Skill directory (details; Layer 3 of progressive disclosure).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string", "description": "Path relative to the Skill directory, such as reference.md or scripts/generate_pptx.py"},
                },
                "required": ["name", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_skill_script",
            "description": "Run a script bundled with a Skill to produce the requested output (for example, a pptx).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "script": {"type": "string", "description": "Script filename, such as generate_pptx.py"},
                    "payload": {"type": "string", "description": "JSON string passed to the script (the outline)"},
                },
                "required": ["name", "script", "payload"],
            },
        },
    },
]


def dispatch(catalog: dict, name: str, args: dict, out_path: Path) -> str:
    # 模型给的 arguments 可能缺字段（或根本不是合法 JSON，被上层回退成 {}）。
    # 缺参时返回 [error] 让 Agent 在下一轮自我纠正，而不是抛 KeyError 中断 loop。
    required = {
        "read_skill": ["name"],
        "read_skill_file": ["name", "path"],
        "run_skill_script": ["name", "script", "payload"],
    }
    if name not in required:
        return f"[error] Unknown tool: {name}"
    missing = [k for k in required[name] if k not in args]
    if missing:
        return f"[error] Tool {name} is missing parameters: {', '.join(missing)}"
    if name == "read_skill":
        return tool_read_skill(catalog, args["name"])
    if name == "read_skill_file":
        return tool_read_skill_file(catalog, args["name"], args["path"])
    return tool_run_skill_script(catalog, args["name"], args["script"],
                                 args["payload"], out_path)


# ---------------------------------------------------------------------------
# 一轮带工具的 Azure OpenAI 模型调用。
# ---------------------------------------------------------------------------
def chat_with_tools(client, deployment: str, messages: list):
    """Send one tool-enabled chat-completions request to an Azure deployment.

    For Azure OpenAI, the ``model`` field must be the *deployment name*, not the
    underlying model family name.  We intentionally avoid model-specific knobs
    such as ``reasoning_effort`` so this works with ordinary tool-capable Azure
    deployments (for example, a GPT-4.1 or GPT-4o deployment).
    """
    return client.chat.completions.create(
        model=deployment, messages=messages, tools=TOOLS
    )


# ---------------------------------------------------------------------------
# 主流程：agentic loop
# ---------------------------------------------------------------------------
def run_agent(paper_path: Path, deployment_name: str, model_name: str, out_path: Path,
              max_turns: int = 8) -> Path | None:
    required = (
        "AZURE_OPENAI_CHAT_ENDPOINT",
        "AZURE_OPENAI_CHAT_KEY",
        "AZURE_OPENAI_CHAT_MODEL",
        "AZURE_API_VERSION",
    )
    missing = [name for name in required if not os.environ.get(name)]
    if not deployment_name:
        missing.append("AZURE_OPENAI_CHAT_DEPLOYMENT_NAME (or --deployment)")
    if missing:
        log("Error: missing Azure OpenAI configuration: " + ", ".join(missing))
        log("Set AZURE_OPENAI_CHAT_ENDPOINT, AZURE_OPENAI_CHAT_KEY, "
            "AZURE_OPENAI_CHAT_DEPLOYMENT_NAME, AZURE_OPENAI_CHAT_MODEL, and AZURE_API_VERSION.")
        log("(Without Azure configuration, use --offline to generate a reproducible example pptx.)")
        sys.exit(1)

    # ``azure_endpoint`` must be the resource endpoint, e.g.
    # https://my-resource.openai.azure.com/ (not an /openai/deployments/... URL).
    client = AzureOpenAI(
        api_key=os.environ["AZURE_OPENAI_CHAT_KEY"],
        azure_endpoint=os.environ["AZURE_OPENAI_CHAT_ENDPOINT"],
        api_version=os.environ["AZURE_API_VERSION"],
        timeout=60.0,
        max_retries=3,
    )
    catalog = scan_skill_catalog()
    log(f"Using Azure deployment '{deployment_name}' for model '{model_name}'.")

    system_prompt = build_system_prompt(catalog)
    log("=" * 72)
    log("[Layer 1: Metadata] At startup, the agent sees only this thin Skill catalog (system prompt):")
    log("-" * 72)
    log(system_prompt)
    log("-" * 72)
    log(f"(The thin catalog is about {len(system_prompt)} characters / a few hundred tokens; detailed Skill procedures are not yet in context.)")
    log("=" * 72)

    paper = paper_path.read_text(encoding="utf-8")
    user_task = (
        "Turn the paper below into an 8-12 slide presentation, including a title slide, agenda, "
        "problem background, method overview, key results, limitations, and summary. The total must be 8-12 slides. "
        "First decide which Skill to use, then strictly follow its SKILL.md slide order and constraints.\n\n"
        "=== Full paper ===\n" + paper
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_task},
    ]

    log("\n[Task] The agent must generate a presentation from a paper. Observe its on-demand progressive disclosure:\n")

    final_result = None
    for turn in range(1, max_turns + 1):
        resp = chat_with_tools(client, deployment_name, messages)
        msg = resp.choices[0].message
        messages.append(msg.model_dump(exclude_none=True))
        log(f"mesages so far\n {messages}")

        if not msg.tool_calls:
            log(f"\n[Agent turn {turn}: final response]\n{msg.content}")
            break

        for tc in msg.tool_calls:
            fn = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            log(f"\n[Agent turn {turn}] tool call -> {fn}({', '.join(f'{k}={_short(v)}' for k, v in args.items())})")
            result = dispatch(catalog, fn, args, out_path)
            if fn == "run_skill_script" and not result.startswith("[error]"):
                final_result = json.loads(result)
                log(f"  >>> Generation result: {result}")
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })

    if final_result:
        return Path(final_result["path"])
    return None


# ---------------------------------------------------------------------------
# 离线复现：无 Azure OpenAI 配置时，用内置大纲（papers/sample_outline.json）确定性地
# 走完与在线完全相同的三层渐进式披露与工具通道（read_skill / read_skill_file /
# run_skill_script），从而在没有任何 API 访问权限时也能真实生成并校验 pptx。
# 唯一区别是「用哪个 Skill、大纲写什么」由预置脚本给定，而非模型即时决策。
# ---------------------------------------------------------------------------
OUTLINE_PATH = ROOT / "papers" / "sample_outline.json"


def run_offline(out_path: Path) -> Path | None:
    catalog = scan_skill_catalog()
    system_prompt = build_system_prompt(catalog)
    log("=" * 72)
    log("[Offline mode] Azure OpenAI is not called; an embedded outline deterministically reproduces the three layers of progressive disclosure.")
    log("[Layer 1: Metadata] At startup, only this thin Skill catalog (system prompt) is visible:")
    log("-" * 72)
    log(system_prompt)
    log("-" * 72)
    log(f"(The thin catalog is about {len(system_prompt)} characters; detailed Skill procedures are not yet in context.)")
    log("=" * 72)

    if not OUTLINE_PATH.exists():
        log(f"Error: embedded outline not found: {OUTLINE_PATH}")
        return None

    # 与在线 agentic loop 相同的工具通道，只是调用序列由脚本给定
    log("\n[Offline replay] Loading each layer and calling the bundled script as specified by SKILL.md:")
    dispatch(catalog, "read_skill", {"name": "pptx"}, out_path)
    dispatch(catalog, "read_skill_file",
             {"name": "pptx", "path": "reference.md"}, out_path)

    payload = OUTLINE_PATH.read_text(encoding="utf-8")
    result = dispatch(catalog, "run_skill_script",
                      {"name": "pptx", "script": "generate_pptx.py", "payload": payload},
                      out_path)
    if result.startswith("[error]"):
        log(f"  >>> Generation failed: {result}")
        return None
    log(f"  >>> Generation result: {result}")
    return Path(json.loads(result)["path"])


def _short(v, n=48):
    s = str(v).replace("\n", " ")
    return s if len(s) <= n else s[:n] + "…"


# ---------------------------------------------------------------------------
# 校验：用 python-pptx 重新打开生成的文件，读回页数与每页标题，证明是有效 pptx。
# ---------------------------------------------------------------------------
def verify_pptx(path: Path) -> None:
    log("\n" + "=" * 72)
    log("[Verification] Reopening the generated file with python-pptx and reading back the slide count and titles:")
    log("-" * 72)
    prs = Presentation(str(path))
    slides = list(prs.slides)
    log(f"File: {path}")
    log(f"Total slides: {len(slides)}")
    for i, slide in enumerate(slides, 1):
        first_text = "(empty)"
        for shp in slide.shapes:
            if shp.has_text_frame and shp.text_frame.text.strip():
                first_text = shp.text_frame.text.strip().splitlines()[0]
                break
        log(f"  Slide {i:>2} title: {first_text}")
    log("-" * 72)
    log(f"Verification passed: this is a valid .pptx that python-pptx / PowerPoint can open ({len(slides)} slides).")
    log("=" * 72)


def parse_args():
    p = argparse.ArgumentParser(
        description="Exercise 2-6: generate a presentation from a paper through Agent Skills' "
                    "progressive disclosure. The agent starts with only a thin Skill catalog, then "
                    "loads the pptx Skill procedure and scripts on demand to generate and verify output/presentation.pptx.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--paper", default=str(PAPER_PATH),
                   help="Input paper/outline (Markdown) path; defaults to papers/sample_paper.md.")
    p.add_argument("--output", "-o", default=str(OUTPUT_DIR / "presentation.pptx"),
                   help="Output .pptx path; defaults to output/presentation.pptx.")
    p.add_argument("--deployment", default=CHAT_DEPLOYMENT_NAME,
                   help="Azure OpenAI chat deployment name; defaults to AZURE_OPENAI_CHAT_DEPLOYMENT_NAME.")
    p.add_argument("--max-turns", type=int, default=8,
                   help="Maximum number of agentic-loop turns; defaults to 8.")
    p.add_argument("--offline", action="store_true",
                   help="Offline demo: do not call Azure OpenAI; use the embedded outline "
                        "(papers/sample_outline.json) to deterministically complete all three progressive-disclosure layers and generate a reproducible pptx (no API key needed).")
    return p.parse_args()


def main():
    args = parse_args()
    paper_path = Path(args.paper)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if args.offline:
        pptx_path = run_offline(out_path)
    else:
        if not paper_path.exists():
            log(f"Error: paper file not found: {paper_path}")
            sys.exit(1)
        pptx_path = run_agent(paper_path, args.deployment, CHAT_MODEL_NAME, out_path, args.max_turns)

    if pptx_path and pptx_path.exists():
        verify_pptx(pptx_path)
    else:
        log("\nNo pptx was generated. Check the logs above.")
        sys.exit(2)


if __name__ == "__main__":
    main()
