"""LLM client: Ollama (local, free) or Claude Code CLI (uses your Claude subscription)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import requests

from .common import log


class LLM:
    def __init__(self, cfg: dict):
        c = cfg["llm"]
        self.provider = c.get("provider", "ollama")
        self.claude_model = c.get("claude_model", "sonnet")
        self.url = c["base_url"].rstrip("/") + "/api/chat"
        self.model = c["model"]
        self.options = {"num_ctx": c.get("num_ctx", 16384),
                        "temperature": c.get("temperature", 0.7)}
        self.think = c.get("think", False)

    def chat(self, system: str, user: str, *, json_mode: bool = False,
             temperature: float | None = None) -> str:
        if self.provider == "claude_code":
            return self._claude(system, user, json_mode)
        opts = dict(self.options)
        if temperature is not None:
            opts["temperature"] = temperature
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "stream": False,
            "options": opts,
            "think": self.think,
        }
        if json_mode:
            body["format"] = "json"
        try:
            r = requests.post(self.url, json=body, timeout=3600)
        except requests.ConnectionError as e:
            raise SystemExit(
                "Ollama'ya bağlanılamadı. Ollama'nın çalıştığından ve modelin indirildiğinden "
                f"emin ol (ollama pull {self.model}).") from e
        r.raise_for_status()
        text = r.json()["message"]["content"]
        # Strip any reasoning block some models emit
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()

    def _claude(self, system: str, user: str, json_mode: bool) -> str:
        exe = shutil.which("claude")
        if not exe:
            raise SystemExit("Claude Code bulunamadı. PowerShell'de kur: irm https://claude.ai/install.ps1 | iex , "
                             "sonra bir kez 'claude' yazıp aboneliğinle giriş yap.")
        if json_mode:
            user += "\n\nReply with ONLY the JSON object, no code fences, no commentary."
        # System prompt goes through stdin too: multi-line CLI args break on Windows .cmd shims
        user = f"<instructions>\n{system}\n</instructions>\n\n{user}"
        cmd = [exe, "-p", "--model", self.claude_model, "--output-format", "text", "--disallowedTools",
               "Bash,Edit,Write,Read,WebFetch,WebSearch,Glob,Grep,Task,NotebookEdit"]
        res = subprocess.run(cmd, input=user, capture_output=True, text=True, encoding="utf-8",
                             timeout=1800)
        if res.returncode != 0:
            raise RuntimeError(f"Claude Code hata verdi:\n{res.stderr[-2000:] or res.stdout[-2000:]}")
        text = res.stdout.strip()
        return re.sub(r"^```(?:json)?\s*|\s*```$", "", text) if json_mode else text

    def chat_json(self, system: str, user: str, retries: int = 2, **kw):
        last = None
        for attempt in range(retries + 1):
            raw = self.chat(system, user, json_mode=True, **kw)
            try:
                return json.loads(raw)
            except json.JSONDecodeError as e:
                m = re.search(r"\{.*\}", raw, re.S)
                if m:
                    try:
                        return json.loads(m.group(0))
                    except json.JSONDecodeError:
                        pass
                last = e
                log(f"LLM geçersiz JSON döndürdü, tekrar deneniyor ({attempt + 1})")
        raise RuntimeError(f"LLM JSON parse failed: {last}")
