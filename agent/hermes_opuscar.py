#!/usr/bin/env python3
"""
Hermes Lemo-Opuscar Autonomous Video Production Agent
Runs inside GitHub Actions with OIDC-authenticated live streaming to Firestore (via Cloud Run),
full Lemo-Opuscar skill execution, optional Kie.ai image asset generation, multi-layer error
recovery & contingency plans, and Hugging Face dataset upload.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from huggingface_hub import HfApi

from fallback_renderer import write_fallback_film

APP_URL = (os.environ.get("APP_URL") or "").rstrip("/")
JOB_ID = (os.environ.get("JOB_ID") or "").strip()
LEMO_HOME = Path(os.environ.get("LEMO_OPUSCAR_HOME", os.path.expanduser("~/lemo-opuscar")))
HF_TOKEN = (os.environ.get("HF_TOKEN") or "").strip()
HF_DATASET_REPO = (os.environ.get("HF_DATASET_REPO") or "pearlyoscar/opuscar-studio-videos").strip()
GITHUB_RUN_ID = os.environ.get("GITHUB_RUN_ID_STR", os.environ.get("GITHUB_RUN_ID", ""))
GITHUB_RUN_URL = os.environ.get("GITHUB_RUN_URL", "")

QUALITY_MAP = {
    "720p24": {"scale": 0.6667, "fps": 24, "label": "720p · 24fps"},
    "1080p24": {"scale": 1.0, "fps": 24, "label": "1080p · 24fps"},
    "1080p30": {"scale": 1.0, "fps": 30, "label": "1080p · 30fps"},
    "1080p60": {"scale": 1.0, "fps": 60, "label": "1080p · 60fps"},
}

ASPECT_MAP = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_oidc_token(audience: str) -> str:
    req_url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    req_token = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not req_url or not req_token:
        raise RuntimeError("GitHub Actions OIDC environment variables are unavailable (missing id-token: write permission).")
    r = requests.get(
        f"{req_url}&audience={audience}",
        headers={"Authorization": f"bearer {req_token}"},
        timeout=20,
    )
    r.raise_for_status()
    token = r.json().get("value")
    if not token:
        raise RuntimeError("GitHub OIDC token response did not include a value.")
    return token


class LiveReporter:
    """Streams live progress %, renewing plan steps, and structured logs back to Firestore via Cloud Run OIDC."""

    def __init__(self, app_url: str, job_id: str):
        self.app_url = app_url
        self.job_id = job_id
        self.token_cache = ""
        self.token_at = 0.0
        self.plan_steps = [
            {"id": "init", "label": "Initialize Runner & Pre-Cached Lemo-Opuscar Stack", "status": "done", "detail": "Dependencies restored", "updatedAt": utc_now()},
            {"id": "skill", "label": "Load Lemo-Opuscar Style Guide & Rules", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "script", "label": "Plan Title, Script & Shot Timeline", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "compose", "label": "Hermes Agent: Author Deterministic Film Code", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "verify", "label": "Render Style Stills & Self-Check Frames", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "audio", "label": "Synthesize Soundtrack & Cues", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "render", "label": "Capture Frames & Master Audio (-14 LUFS)", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "upload", "label": "Upload Final MP4 & Poster to Hugging Face", "status": "pending", "detail": "", "updatedAt": utc_now()},
        ]

    def _token(self) -> str:
        if not self.token_cache or (time.time() - self.token_at) > 180:
            self.token_cache = get_oidc_token(self.app_url)
            self.token_at = time.time()
        return self.token_cache

    def set_step(self, step_id: str, status: str, detail: str = ""):
        now = utc_now()
        for step in self.plan_steps:
            if step["id"] == step_id:
                step["status"] = status
                if detail:
                    step["detail"] = detail[:180]
                step["updatedAt"] = now
                break

    def push(
        self,
        *,
        status: str | None = None,
        progress: int | None = None,
        current_stage: str | None = None,
        log_message: str | None = None,
        log_level: str = "info",
        extra: dict[str, Any] | None = None,
    ):
        if log_message:
            print(f"[{log_level.upper()}] ({progress if progress is not None else '-'}%) {log_message}", flush=True)
        payload: dict[str, Any] = {
            "jobId": self.job_id,
            "planSteps": self.plan_steps,
            "githubRunId": GITHUB_RUN_ID,
            "githubRunUrl": GITHUB_RUN_URL,
        }
        if status is not None:
            payload["status"] = status
        if progress is not None:
            payload["progress"] = max(0, min(100, int(progress)))
        if current_stage is not None:
            payload["currentStage"] = current_stage[:180]
        if log_message:
            payload["log"] = {
                "ts": utc_now(),
                "level": log_level,
                "stage": current_stage or status or "agent",
                "message": log_message[:400],
            }
        if extra:
            payload.update(extra)

        for attempt in range(3):
            try:
                r = requests.post(
                    f"{self.app_url}/api/runner/update",
                    headers={
                        "Authorization": f"Bearer {self._token()}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                    timeout=20,
                )
                if r.status_code == 401:
                    self.token_cache = ""
                    continue
                r.raise_for_status()
                return
            except Exception as exc:
                if attempt == 2:
                    print(f"[WARN] Live update failed after retries: {exc}", flush=True)
                time.sleep(1.5 * (attempt + 1))


def claim_job(app_url: str, job_id: str) -> dict[str, Any] | None:
    token = get_oidc_token(app_url)
    endpoint = f"{app_url}/api/runner/claim" if job_id else f"{app_url}/api/runner/claim-next"
    body = {"jobId": job_id, "githubRunId": GITHUB_RUN_ID, "githubRunUrl": GITHUB_RUN_URL}
    r = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json=body,
        timeout=25,
    )
    if r.status_code == 204:
        return None
    r.raise_for_status()
    data = r.json()
    return data.get("job")


def sanitize_api_key(raw: str) -> str:
    key = (raw or "").strip().strip('"').strip("'")
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    return re.sub(r"\s+", "", key)


def _is_responses_api(base_url: str) -> bool:
    u = (base_url or "").strip().lower().rstrip("/")
    if u.endswith("/responses"):
        return True
    if any(p in u for p in ("api.kie.ai/openai", "api.kie.ai/grok", "api.kie.ai/xai")):
        return not u.endswith("/chat/completions")
    return False


def _extract_responses_output_text(resp_obj: dict[str, Any]) -> tuple[str, str]:
    out_parts: list[str] = []
    reason_parts: list[str] = []
    if isinstance(resp_obj.get("output_text"), str) and resp_obj["output_text"]:
        out_parts.append(resp_obj["output_text"])
    for item in resp_obj.get("output") or []:
        if not isinstance(item, dict):
            continue
        itype = item.get("type")
        if itype == "message":
            for c in item.get("content") or []:
                if isinstance(c, dict) and c.get("type") in ("output_text", "text") and c.get("text"):
                    out_parts.append(str(c["text"]))
        elif itype == "reasoning":
            for s in item.get("summary") or []:
                if isinstance(s, dict) and s.get("text"):
                    reason_parts.append(str(s["text"]))
            for c in item.get("content") or []:
                if isinstance(c, dict) and c.get("text"):
                    reason_parts.append(str(c["text"]))
    return "".join(out_parts).strip(), "".join(reason_parts).strip()


def call_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model_id: str,
    messages: list[dict[str, str]],
    max_tokens: int = 4096,
    temperature: float = 0.45,
    reporter: LiveReporter | None = None,
    phase_label: str = "LLM",
) -> str:
    clean_base = base_url.rstrip("/")
    use_responses = _is_responses_api(clean_base)
    if use_responses:
        url = clean_base if clean_base.endswith("/responses") else f"{clean_base}/responses"
    else:
        url = clean_base if clean_base.endswith("/chat/completions") else f"{clean_base}/chat/completions"

    clean_key = sanitize_api_key(api_key)
    if not clean_key:
        raise RuntimeError("No API key provided.")

    if "integrate.api.nvidia.com" in url and not clean_key.startswith("nvapi-"):
        prefix = clean_key[:6] + "..." if len(clean_key) >= 6 else "(short)"
        raise RuntimeError(
            f"Provider is set to NVIDIA NIM (integrate.api.nvidia.com), which requires an 'nvapi-...' key from build.nvidia.com, "
            f"but the supplied key starts with '{prefix}'. Check your key or switch Provider Preset in API & Keys."
        )

    headers = {
        "Authorization": f"Bearer {clean_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream, application/json",
        "User-Agent": "OpuscarStudio/1.0",
    }

    is_nvidia = "integrate.api.nvidia.com" in url
    model_lower = model_id.lower()

    if use_responses:
        sys_chunks = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
        input_items = []
        for m in messages:
            if m.get("role") == "system":
                continue
            input_items.append(
                {
                    "role": m.get("role", "user"),
                    "content": [{"type": "input_text", "text": str(m.get("content", ""))}],
                }
            )
        payload: dict[str, Any] = {
            "model": model_id,
            "stream": True,
            "input": input_items,
        }
        if "deepseek" in model_lower:
            # Per Kie.ai DeepSeek V4.1 Flash docs: disable deep thinking so 100% of tokens go straight
            # into structured JSON / film.js instead of burning 80k+ internal thinking chars.
            payload["thinking"] = {"type": "disabled"}
        else:
            payload["reasoning"] = {"effort": "low"}
        if sys_chunks:
            payload["instructions"] = "\n\n".join(sys_chunks)
    else:
        use_disable_thinking = is_nvidia and any(
            k in model_lower for k in ("nemotron-3.5", "nemotron-3-", "qwen", "glm-5", "kimi", "deepseek")
        )
        payload = {
            "model": model_id,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if use_disable_thinking:
            # NVIDIA NIM reasoning models (e.g. Nemotron 3.5 Lightning / Super VL) default to unbounded
            # internal thinking and can burn 30k+ reasoning chars before emitting JSON/JS. Per NVIDIA NIM
            # docs, disabling thinking directs 100% of max_tokens and speed straight to structured output.
            payload["chat_template_kwargs"] = {"enable_thinking": False}

    last_err = None
    for attempt in range(4):
        t_start = time.time()
        last_hb = t_start
        try:
            r = requests.post(
                url,
                headers=headers,
                json=payload,
                stream=True,
                timeout=(20, 120),
            )
            if r.status_code in (400, 422) and "chat_template_kwargs" in payload:
                payload.pop("chat_template_kwargs", None)
                if reporter:
                    reporter.push(log_message=f"{phase_label}: model '{model_id}' ignored chat_template_kwargs; retrying standard payload...")
                continue
            if r.status_code in (400, 422) and use_responses and "thinking" in payload:
                payload.pop("thinking", None)
                payload["reasoning"] = {"effort": "none"}
                if reporter:
                    reporter.push(log_message=f"{phase_label}: retrying '{model_id}' with reasoning.effort=none...")
                continue
            if r.status_code in (400, 422) and use_responses and "reasoning" in payload:
                payload.pop("reasoning", None)
                continue
            if r.status_code in (400, 401, 403, 404, 422):
                body_snippet = (r.text or "").strip().replace("\n", " ")[:300]
                raise RuntimeError(f"Model '{model_id}' returned HTTP {r.status_code}: {body_snippet}")
            if r.status_code in (429, 500, 502, 503, 504):
                body_snippet = (r.text or "").strip().replace("\n", " ")[:300]
                last_err = f"Model '{model_id}' returned HTTP {r.status_code}: {body_snippet}"
                if reporter:
                    reporter.push(log_level="warn", log_message=f"{phase_label}: {last_err} — retrying once...")
                time.sleep(3 * (attempt + 1))
                continue
            r.raise_for_status()

            ctype = (r.headers.get("content-type") or "").lower()
            content_parts: list[str] = []
            reasoning_parts: list[str] = []
            completed_resp_obj: dict[str, Any] | None = None
            finish_reason = ""

            if "text/event-stream" in ctype:
                for raw_line in r.iter_lines(decode_unicode=True):
                    now = time.time()
                    elapsed = now - t_start
                    if elapsed > 3600:
                        raise RuntimeError(
                            f"Model '{model_id}' exceeded 1-hour (3600s) streaming limit ({sum(len(x) for x in content_parts)} output chars, "
                            f"{sum(len(x) for x in reasoning_parts)} reasoning chars)."
                        )
                    hb_interval = 15 if elapsed < 120 else 30
                    if reporter and (now - last_hb) >= hb_interval:
                        last_hb = now
                        c_len = sum(len(x) for x in content_parts)
                        r_len = sum(len(x) for x in reasoning_parts)
                        reporter.push(
                            log_message=f"{phase_label} streaming from {model_id} ({int(elapsed)}s): {c_len} output chars · {r_len} thinking chars..."
                        )
                    if not raw_line:
                        continue
                    line = raw_line.strip()
                    if line.startswith("{"):
                        # Kie.ai can return HTTP 200 JSON error body even when stream=true was requested
                        try:
                            err_obj = json.loads(line)
                            if isinstance(err_obj.get("code"), int) and err_obj["code"] != 200:
                                raise RuntimeError(f"Provider code {err_obj['code']}: {err_obj.get('msg') or err_obj}")
                            if err_obj.get("error"):
                                raise RuntimeError(f"Provider error: {err_obj['error']}")
                        except RuntimeError:
                            raise
                        except Exception:
                            pass
                        continue
                    if not line.startswith("data:"):
                        continue
                    payload_str = line[5:].strip()
                    if payload_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload_str)
                    except Exception:
                        continue

                    if isinstance(chunk.get("code"), int) and chunk["code"] != 200:
                        raise RuntimeError(f"Provider code {chunk['code']}: {chunk.get('msg') or chunk}")
                    if chunk.get("error"):
                        raise RuntimeError(f"Provider error: {chunk['error']}")

                    if use_responses:
                        ev_type = str(chunk.get("type") or "")
                        if ev_type == "response.output_text.delta" and chunk.get("delta"):
                            content_parts.append(str(chunk["delta"]))
                        elif ev_type in ("response.reasoning_text.delta", "response.reasoning_summary_text.delta") and chunk.get("delta"):
                            reasoning_parts.append(str(chunk["delta"]))
                        elif ev_type == "response.completed" and isinstance(chunk.get("response"), dict):
                            completed_resp_obj = chunk["response"]
                            finish_reason = str(completed_resp_obj.get("status") or "completed")
                        elif ev_type == "response.failed":
                            err_info = (chunk.get("response") or {}).get("error") or chunk
                            raise RuntimeError(f"Responses API failed for '{model_id}': {err_info}")
                    else:
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        c0 = choices[0]
                        if c0.get("finish_reason"):
                            finish_reason = str(c0["finish_reason"])
                        delta = c0.get("delta") or {}
                        if delta.get("content"):
                            content_parts.append(str(delta["content"]))
                        r_chunk = delta.get("reasoning_content") or delta.get("reasoning")
                        if r_chunk:
                            reasoning_parts.append(str(r_chunk))
            else:
                data = r.json()
                if isinstance(data.get("code"), int) and data["code"] != 200:
                    raise RuntimeError(f"Provider code {data['code']}: {data.get('msg') or data}")
                if data.get("error"):
                    raise RuntimeError(f"Provider error: {data['error']}")
                if use_responses or "output" in data:
                    out_t, reas_t = _extract_responses_output_text(data)
                    if out_t:
                        content_parts.append(out_t)
                    if reas_t:
                        reasoning_parts.append(reas_t)
                    finish_reason = str(data.get("status") or "completed")
                else:
                    c0 = (data.get("choices") or [{}])[0]
                    finish_reason = str(c0.get("finish_reason") or "")
                    msg = c0.get("message") or {}
                    if msg.get("content"):
                        content_parts.append(str(msg["content"]))
                    r_msg = msg.get("reasoning_content") or msg.get("reasoning")
                    if r_msg:
                        reasoning_parts.append(str(r_msg))

            content_text = "".join(content_parts).strip()
            reasoning_text = "".join(reasoning_parts).strip()

            if not content_text and completed_resp_obj:
                out_t, reas_t = _extract_responses_output_text(completed_resp_obj)
                if out_t:
                    content_text = out_t
                if reas_t and not reasoning_text:
                    reasoning_text = reas_t

            if content_text:
                return content_text
            if reasoning_text:
                if "window.render" in reasoning_text or ('"script"' in reasoning_text and "{" in reasoning_text):
                    return reasoning_text
            raise RuntimeError(
                f"Model '{model_id}' returned 0 output chars after {len(reasoning_text)} thinking chars "
                f"(finish_reason={finish_reason or 'unknown'}). "
                "The model exhausted its token budget thinking before emitting code."
            )
        except RuntimeError:
            raise
        except requests.exceptions.Timeout:
            last_err = (
                f"Provider stalled with no bytes for 120s on '{model_id}'. "
                "This endpoint appears overloaded—try another model in API & Keys."
            )
            if attempt == 0 and reporter:
                reporter.push(log_level="warn", log_message=f"{phase_label}: no bytes received for 120s from {model_id}; retrying once...")
            time.sleep(2)
        except Exception as exc:
            last_err = str(exc)
            time.sleep(2 * (attempt + 1))

    raise RuntimeError(f"LLM request failed for '{model_id}': {last_err}")


def extract_json_block(text: str) -> dict[str, Any]:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    raw = m.group(1) if m else text
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(raw[start : end + 1])
    raise ValueError("No valid JSON object found in model output")


def extract_code_block(text: str, lang: str = "js") -> str:
    # Prefer the largest closed fenced block defining render (avoid grabbing tiny inline snippets)
    blocks = [b.strip() for b in re.findall(rf"```(?:{lang}|javascript|html)?\s*\n(.*?)```", text, flags=re.S | re.I) if b.strip()]
    if blocks:
        render_blocks = [b for b in blocks if "render" in b and ("function" in b or "=>" in b)]
        if render_blocks:
            return max(render_blocks, key=len)
        return max(blocks, key=len)
    # Unclosed fenced block (e.g. if model hit max_tokens right near the end)
    m_open = re.search(rf"```(?:{lang}|javascript|html)?\s*\n(.*)$", text, flags=re.S | re.I)
    if m_open:
        return m_open.group(1).strip()
    if lang == "html" and ("<!doctype" in text.lower() or "<html" in text.lower()):
        idx = text.lower().find("<!doctype")
        if idx == -1:
            idx = text.lower().find("<html")
        return text[idx:].strip()
    return text.strip()


def generate_kie_images(
    *,
    kie_api_key: str,
    kie_model: str,
    prompts: list[str],
    aspect_ratio: str,
    out_dir: Path,
    reporter: LiveReporter,
) -> tuple[list[str], list[str]]:
    if not kie_api_key or not prompts:
        return [], []
    out_dir.mkdir(parents=True, exist_ok=True)
    saved_rel: list[str] = []
    remote_urls: list[str] = []
    headers = {"Authorization": f"Bearer {kie_api_key}", "Content-Type": "application/json"}

    for idx, prompt in enumerate(prompts[:2], start=1):
        try:
            reporter.push(
                log_message=f"Kie.ai ({kie_model}): creating illustration {idx}/{min(2, len(prompts))}...",
                current_stage="Generating Kie.ai visual assets",
            )
            create_r = requests.post(
                "https://api.kie.ai/api/v1/jobs/createTask",
                headers=headers,
                json={
                    "model": kie_model,
                    "input": {
                        "prompt": prompt,
                        "aspect_ratio": aspect_ratio,
                    },
                },
                timeout=30,
            )
            if create_r.status_code >= 400:
                reporter.push(
                    log_level="warn",
                    log_message=f"Kie.ai createTask returned {create_r.status_code}; falling back to procedural Lemo-Opuscar visuals.",
                )
                return saved_rel, remote_urls
            cj = create_r.json()
            task_id = (cj.get("data") or {}).get("taskId") or cj.get("taskId")
            if not task_id:
                continue
            img_url = None
            for _ in range(24):
                time.sleep(3)
                pr = requests.get(
                    f"https://api.kie.ai/api/v1/jobs/recordInfo?taskId={task_id}",
                    headers=headers,
                    timeout=20,
                )
                if pr.status_code >= 400:
                    break
                pj = pr.json()
                pdata = pj.get("data") or {}
                state = (pdata.get("state") or "").lower()
                if state == "success":
                    res_json = pdata.get("resultJson") or "{}"
                    if isinstance(res_json, str):
                        res_json = json.loads(res_json)
                    urls = res_json.get("resultUrls") or []
                    if urls:
                        img_url = urls[0]
                    break
                if state in ("fail", "failed", "error"):
                    break
            if img_url:
                ir = requests.get(img_url, timeout=30)
                if ir.status_code == 200 and ir.content:
                    fname = f"kie_{idx}.png"
                    (out_dir / fname).write_bytes(ir.content)
                    saved_rel.append(f"assets/{fname}")
                    remote_urls.append(img_url)
                    reporter.push(log_level="success", log_message=f"Saved Kie.ai asset {fname}")
        except Exception as exc:
            reporter.push(log_level="warn", log_message=f"Kie.ai asset {idx} skipped ({exc}); continuing with procedural artwork.")
    return saved_rel, remote_urls


def download_cached_kie_images(urls: list[str], out_dir: Path, reporter: LiveReporter) -> list[str]:
    if not urls:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    saved_rel: list[str] = []
    for idx, img_url in enumerate(urls[:2], start=1):
        try:
            ir = requests.get(img_url, timeout=30)
            if ir.status_code == 200 and ir.content:
                fname = f"kie_{idx}.png"
                (out_dir / fname).write_bytes(ir.content)
                saved_rel.append(f"assets/{fname}")
        except Exception as exc:
            reporter.push(log_level="warn", log_message=f"Cached Kie.ai asset {idx} re-download skipped ({exc}).")
    if saved_rel:
        reporter.push(log_level="success", log_message=f"Restored {len(saved_rel)} Kie.ai image asset(s) from checkpoint (0 extra credits spent).")
    return saved_rel


def run_cmd(cmd: list[str], cwd: Path, timeout: int = 900) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout


def upload_to_huggingface(mp4_path: Path, poster_path: Path | None, job_id: str, slug: str, reporter: LiveReporter) -> dict[str, Any]:
    if not HF_TOKEN:
        raise RuntimeError("HF_TOKEN secret is missing from GitHub Actions repository secrets.")
    api = HfApi(token=HF_TOKEN)
    # Ensure dataset repo exists
    try:
        api.create_repo(repo_id=HF_DATASET_REPO, repo_type="dataset", private=False, exist_ok=True)
    except Exception as exc:
        reporter.push(log_level="warn", log_message=f"Hugging Face create_repo check note: {exc}")

    remote_video_path = f"videos/{job_id}/{slug}.mp4"
    last_err = None
    for attempt in range(3):
        try:
            api.upload_file(
                path_or_fileobj=str(mp4_path),
                path_in_repo=remote_video_path,
                repo_id=HF_DATASET_REPO,
                repo_type="dataset",
                commit_message=f"Upload Opuscar Studio render {job_id} ({slug})",
            )
            last_err = None
            break
        except Exception as exc:
            last_err = exc
            time.sleep(3 * (attempt + 1))
    if last_err:
        raise RuntimeError(f"Hugging Face video upload failed: {last_err}")

    poster_url = ""
    if poster_path and poster_path.exists():
        remote_poster_path = f"videos/{job_id}/poster.jpg"
        try:
            api.upload_file(
                path_or_fileobj=str(poster_path),
                path_in_repo=remote_poster_path,
                repo_id=HF_DATASET_REPO,
                repo_type="dataset",
                commit_message=f"Upload poster for {job_id}",
            )
            poster_url = f"https://huggingface.co/datasets/{HF_DATASET_REPO}/resolve/main/{remote_poster_path}"
        except Exception as exc:
            reporter.push(log_level="warn", log_message=f"Poster upload skipped: {exc}")

    video_url = f"https://huggingface.co/datasets/{HF_DATASET_REPO}/resolve/main/{remote_video_path}"
    download_url = f"{video_url}?download=true"
    return {
        "videoUrl": video_url,
        "downloadUrl": download_url,
        "posterUrl": poster_url,
        "hfRepo": HF_DATASET_REPO,
        "hfPath": remote_video_path,
        "fileSizeBytes": mp4_path.stat().st_size,
    }


def main():
    if not APP_URL:
        print("APP_URL is required.", file=sys.stderr)
        sys.exit(1)

    job = claim_job(APP_URL, JOB_ID)
    if not job:
        print("No queued job available to claim. Exiting cleanly.")
        return

    job_id = job["jobId"]
    reporter = LiveReporter(APP_URL, job_id)
    try:
        style_slug = job.get("styleSlug") or "stick-explainer"
        style_name = job.get("styleName") or "Stick-figure Explainer"
        mode = job.get("mode") or "ai_auto"
        input_title = (job.get("inputTitle") or "").strip()
        input_script = (job.get("inputScript") or "").strip()
        input_prompt = (job.get("inputPrompt") or "").strip()
        duration_sec = float(job.get("durationSec") or 30)
        aspect_ratio = job.get("aspectRatio") or "16:9"
        quality = job.get("quality") or "1080p24"
        base_url = (job.get("baseUrl") or "https://integrate.api.nvidia.com/v1").strip()
        model_id = (job.get("modelId") or "deepseek-ai/deepseek-v4.1-flash").strip()
        api_key = (job.get("apiKey") or "").strip()
        kie_api_key = (job.get("kieApiKey") or "").strip()
        kie_model = (job.get("kieModelId") or "").strip()
        kie_enabled = bool(job.get("kieEnabled") and kie_api_key and kie_model)

        # Compute exact output resolution & FPS
        base_w, base_h = ASPECT_MAP.get(aspect_ratio, (1920, 1080))
        q_cfg = QUALITY_MAP.get(quality, QUALITY_MAP["1080p24"])
        out_w = int(round((base_w * q_cfg["scale"]) / 2) * 2)
        out_h = int(round((base_h * q_cfg["scale"]) / 2) * 2)
        fps = int(q_cfg["fps"])
        size_flag = f"{out_w}x{out_h}"

        # STEP 2: Load Lemo-Opuscar Style Guide
        reporter.set_step("skill", "in_progress", f"Loading styles/{style_slug}/STYLE.md")
        reporter.push(
            status="initializing",
            progress=14,
            current_stage=f"Loading Lemo-Opuscar skill ({style_name})",
            log_message=f"Claimed job {job_id} · {style_name} · {size_flag} @ {fps}fps · {duration_sec:.0f}s",
        )
        style_md_path = LEMO_HOME / "styles" / style_slug / "STYLE.md"
        style_md = style_md_path.read_text(encoding="utf-8")[:5500] if style_md_path.exists() else f"Style: {style_name} ({style_slug})"
        reporter.set_step("skill", "done", f"Loaded {style_slug}/STYLE.md")

        # STEP 3: Plan Title & Script (Hermes Agent Phase 1 — supports checkpoint resume!)
        saved_ckpt_stage = (job.get("checkpointStage") or "").strip()
        saved_resolved_title = (job.get("resolvedTitle") or "").strip()
        saved_resolved_script = (job.get("resolvedScript") or "").strip()
        saved_kie_prompts = job.get("checkpointKiePrompts") if isinstance(job.get("checkpointKiePrompts"), list) else []
        saved_film_js = (job.get("checkpointFilmJs") or "").strip()
        saved_kie_urls = job.get("checkpointKieUrls") if isinstance(job.get("checkpointKieUrls"), list) else []

        resolved_title = input_title
        resolved_script = input_script
        kie_prompts: list[str] = [str(p).strip() for p in saved_kie_prompts if str(p).strip()][:2]

        has_script_checkpoint = bool(
            saved_resolved_script
            and (
                saved_ckpt_stage in ("script_done", "film_verified", "kie_done")
                or mode in ("ai_auto", "title_only")
            )
        )

        if has_script_checkpoint:
            resolved_title = saved_resolved_title or resolved_title
            resolved_script = saved_resolved_script
            reporter.set_step("script", "done", f"Resumed saved script ({len(resolved_script.split())} words)")
            reporter.push(
                status="planning",
                progress=34,
                current_stage="Resumed from saved script checkpoint",
                log_level="success",
                log_message=f"Checkpoint hit: reusing saved script ({len(resolved_script.split())} words) for \"{resolved_title}\" — skipping Phase 1 planning.",
            )
        else:
            reporter.set_step("script", "in_progress", f"Mode: {mode} · Model: {model_id}")
            reporter.push(
                status="planning",
                progress=24,
                current_stage="Planning title, script & scene beats",
                log_message=f"Hermes Agent starting creative planning in '{mode}' mode using {model_id}",
            )

            if mode in ("ai_auto", "title_only") and not sanitize_api_key(api_key):
                raise RuntimeError(
                    f"Mode '{mode}' requires a valid AI API key. Add and verify your key in API & Keys before running."
                )

            if api_key and mode in ("ai_auto", "title_only"):
                word_target = max(25, int(duration_sec * 2.2))
                if mode == "ai_auto":
                    user_brief = (
                        f"Create an original, gripping short film concept and spoken script for a {duration_sec:.0f}-second video "
                        f"in the Lemo-Opuscar '{style_name}' visual style. "
                        f"Topic/direction from user: {input_prompt or 'Choose a fascinating science, design, or human-ingenuity story'}."
                    )
                else:
                    user_brief = (
                        f"The user provided this exact title: \"{input_title}\". Keep this title intact and write a compelling, "
                        f"crisp {duration_sec:.0f}-second narration script (~{word_target} words) crafted for the Lemo-Opuscar '{style_name}' style."
                    )

                plan_raw = call_openai_compatible(
                    base_url=base_url,
                    api_key=api_key,
                    model_id=model_id,
                    max_tokens=8192,
                    temperature=0.6,
                    reporter=reporter,
                    phase_label="Hermes Script Planner",
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are the Hermes Film Director Agent for the Lemo-Opuscar code-film engine. "
                                "Be concise and direct. Return ONLY valid JSON with keys: "
                                '{"title": string, "script": string, "image_prompts": [string, string]}. '
                                "Write punchy, visual, human-scale sentences with zero markdown or stage directions."
                            ),
                        },
                        {"role": "user", "content": user_brief},
                    ],
                )
                plan_obj = extract_json_block(plan_raw)
                if mode == "ai_auto" and plan_obj.get("title"):
                    resolved_title = str(plan_obj["title"]).strip()[:200]
                if plan_obj.get("script"):
                    resolved_script = str(plan_obj["script"]).strip()
                if isinstance(plan_obj.get("image_prompts"), list):
                    kie_prompts = [str(p).strip() for p in plan_obj["image_prompts"] if str(p).strip()][:2]
                if not resolved_script:
                    raise RuntimeError("Hermes Agent returned an empty script. Stopping before spending media credits.")
                reporter.push(
                    log_level="success",
                    log_message=f"Hermes Agent generated script ({len(resolved_script.split())} words) for \"{resolved_title}\"",
                    extra={"resolvedTitle": resolved_title, "resolvedScript": resolved_script},
                )

            if not resolved_title:
                resolved_title = input_prompt[:80] if input_prompt else f"{style_name} Short Film"
            if not resolved_script:
                raise RuntimeError("No script was provided or generated. Stopping job.")
            if not kie_prompts:
                kie_prompts = [
                    f"{style_name} editorial illustration for '{resolved_title}', clean composition, bold focal subject",
                    f"{style_name} climax frame showing transformation and clarity for '{resolved_title}'",
                ]

            reporter.set_step("script", "done", f"Title & script locked ({len(resolved_script.split())} words)")
            reporter.push(
                status="planning",
                progress=34,
                current_stage="Script & timeline locked",
                extra={
                    "resolvedTitle": resolved_title,
                    "resolvedScript": resolved_script,
                    "checkpointStage": "script_done",
                    "checkpointKiePrompts": kie_prompts,
                },
            )

        if not resolved_title:
            resolved_title = input_prompt[:80] if input_prompt else f"{style_name} Short Film"
        if not kie_prompts:
            kie_prompts = [
                f"{style_name} editorial illustration for '{resolved_title}', clean composition, bold focal subject",
                f"{style_name} climax frame showing transformation and clarity for '{resolved_title}'",
            ]

        # Prepare project folder inside Lemo-Opuscar
        safe_slug = re.sub(r"[^a-z0-9]+", "-", resolved_title.lower()).strip("-")[:42] or "opuscar-film"
        project_dir = LEMO_HOME / "films" / f"job-{job_id[:12]}"
        if project_dir.exists():
            shutil.rmtree(project_dir)
        project_dir.mkdir(parents=True, exist_ok=True)

        # Scaffold timeline.json (with pre-timed beats) and mix.py (audio mixer)
        timeline_data = write_fallback_film(
            project_dir=project_dir,
            title=resolved_title,
            script=resolved_script,
            style_slug=style_slug,
            style_name=style_name,
            duration_sec=duration_sec,
            kie_images=[],
        )
        beats_json = json.dumps(timeline_data.get("beats") or [])

        def write_host_index_html(kie_asset_paths: list[str]):
            kie_json = json.dumps(kie_asset_paths)
            host_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{resolved_title}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 100%; height: 100%; overflow: hidden; background: #111; }}
  canvas {{ display: block; width: 100vw; height: 100vh; }}
</style>
</head>
<body>
<canvas id="stage"></canvas>
<script>
window.DUR = {duration_sec:.2f};
window.TITLE = {json.dumps(resolved_title)};
window.SCRIPT = {json.dumps(resolved_script)};
window.STYLE_NAME = {json.dumps(style_name)};
window.BEATS = {beats_json};
window.KIE_URLS = {kie_json};
window.KIE_IMAGES = [];
window.canvas = document.getElementById('stage');
window.ctx = window.canvas.getContext('2d');
window.mulberry32 = function(a) {{
  return function() {{
    let t = a += 0x6D2B79F5;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }};
}};
window.clamp = function(v, lo, hi) {{ return Math.max(lo, Math.min(hi, v)); }};
window.easeOutCubic = function(x) {{ return 1 - Math.pow(1 - window.clamp(x, 0, 1), 3); }};
window.easeInOutQuad = function(x) {{ x = window.clamp(x, 0, 1); return x < 0.5 ? 2*x*x : 1 - Math.pow(-2*x+2, 2)/2; }};
window.wrapText = function(c, text, maxW) {{
  const words = String(text || '').split(/\\s+/).filter(Boolean);
  const lines = [];
  let line = '';
  for (const w of words) {{
    const test = line ? line + ' ' + w : w;
    if (c.measureText(test).width > maxW && line) {{ lines.push(line); line = w; }}
    else {{ line = test; }}
  }}
  if (line) lines.push(line);
  return lines;
}};
window.drawKieCard = function(c, idx, x, y, w, h, radius) {{
  const img = window.KIE_IMAGES[idx];
  if (!img || !img.complete || !img.naturalWidth) return false;
  c.save();
  c.beginPath();
  c.roundRect(x, y, w, h, radius || 18);
  c.clip();
  const s = Math.max(w / img.naturalWidth, h / img.naturalHeight);
  const iw = img.naturalWidth * s;
  const ih = img.naturalHeight * s;
  c.drawImage(img, x + (w - iw) / 2, y + (h - ih) / 2, iw, ih);
  c.restore();
  return true;
}};
</script>
<script src="film.js"></script>
<script>
if (typeof render === 'function' && typeof window.render !== 'function') {{
  window.render = render;
}}
const _origRender = window.render;
window.render = function(t) {{
  const W = window.innerWidth || {out_w};
  const H = window.innerHeight || {out_h};
  const dpr = window.devicePixelRatio || 1;
  if (window.canvas.width !== Math.round(W * dpr) || window.canvas.height !== Math.round(H * dpr)) {{
    window.canvas.width = Math.round(W * dpr);
    window.canvas.height = Math.round(H * dpr);
  }}
  window.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (typeof _origRender === 'function') {{
    _origRender(t, window.ctx, W, H, window.DUR);
  }}
}};
if (window.KIE_URLS.length > 0) {{
  let done = 0;
  window.KIE_URLS.forEach(src => {{
    const img = new Image();
    img.onload = img.onerror = () => {{ done++; if (done >= window.KIE_URLS.length) window.READY = true; }};
    img.src = src;
    window.KIE_IMAGES.push(img);
  }});
  setTimeout(() => {{ window.READY = true; }}, 4000);
}} else {{
  window.READY = true;
}}
</script>
</body>
</html>
"""
            (project_dir / "index.html").write_text(host_html, encoding="utf-8")

        mid_t = round(duration_sec * 0.45, 2)
        end_t = round(max(1.0, duration_sec - 1.0), 2)

        def verify_film_once() -> tuple[int, str]:
            if (project_dir / "film.js").exists():
                rc_syn, syn_out = run_cmd(["node", "--check", str(project_dir / "film.js")], cwd=LEMO_HOME, timeout=30)
                if rc_syn != 0:
                    return rc_syn, f"SyntaxError in film.js:\n{syn_out}"
            return run_cmd(
                ["node", "core/render/still.mjs", str(project_dir), "0.8", str(mid_t), str(end_t), "--size", size_flag],
                cwd=LEMO_HOME,
                timeout=180,
            )

        # STEP 4 & 5: Author & Verify Lemo-Opuscar Film Code (or resume directly from verified checkpoint!)
        if saved_film_js:
            (project_dir / "film.js").write_text(saved_film_js, encoding="utf-8")
            write_host_index_html([])
            reporter.set_step("compose", "done", f"Resumed verified film.js ({len(saved_film_js)} bytes)")
            reporter.set_step("verify", "done", "Verified film.js restored from checkpoint")
            reporter.push(
                status="building",
                progress=54,
                current_stage="Resumed from verified film.js checkpoint",
                log_level="success",
                log_message=f"Checkpoint hit: restored verified film.js ({len(saved_film_js)} bytes) — skipping LLM coding.",
            )
        else:
            reporter.set_step("compose", "in_progress", f"Authoring {style_name} HTML5 render(t) film")
            reporter.push(
                status="building",
                progress=42,
                current_stage=f"Hermes Agent authoring {style_name} film code",
                log_message="Writing deterministic window.render(t) composition & synchronized audio mixer...",
            )

            if sanitize_api_key(api_key):
                system_prompt = (
                    "You are the Hermes Autonomous Code-Film Engineer executing the Lemo-Opuscar skill. "
                    "Write ONLY a concise, bug-free JavaScript file (`film.js`, ~110–210 lines) defining:\n"
                    "`window.render = function(t, ctx, W, H, DUR) { ... };`\n"
                    "ALREADY PROVIDED GLOBALLY (do NOT redeclare HTML/canvas): `ctx`, `W`, `H`, `DUR`, "
                    "`window.TITLE`, `window.SCRIPT`, `window.STYLE_NAME`, `window.BEATS` (array of {start, end, kind, headline, caption, metric}), "
                    "`window.KIE_IMAGES`, `window.drawKieCard(ctx, idx, x, y, w, h, r)`, "
                    "`mulberry32(seed)`, `clamp(v, lo, hi)`, `easeOutCubic(x)`, `easeInOutQuad(x)`, `wrapText(ctx, text, maxW)`.\n"
                    "RULES:\n"
                    "1. Purely deterministic function of `t` (seconds from 0 to DUR). NEVER use Date.now(), Math.random(), setInterval, or requestAnimationFrame.\n"
                    "2. Faithfully embody the Lemo-Opuscar STYLE.md color palette, typography, characters/illustrations, camera motion, and composition.\n"
                    "3. Use `window.BEATS` to animate the opening title, distinct visual scenes with bespoke Canvas 2D artwork matching each beat, crisp bottom-left subtitles, and a closing card.\n"
                    "4. If `window.KIE_IMAGES.length > 0`, call `window.drawKieCard(ctx, idx, ...)` in 1–2 scenes.\n"
                    "5. Keep code compact, direct, and syntactically valid. Return ONLY JavaScript inside a single ```js ... ``` block."
                )
                user_prompt = (
                    f"STYLE: {style_name} ({style_slug})\n"
                    f"SIZE: {out_w}x{out_h} ({aspect_ratio}) · DURATION: {duration_sec:.1f}s\n"
                    f"TITLE: {resolved_title}\n"
                    f"SCRIPT:\n{resolved_script}\n\n"
                    f"STYLE.md GUIDE:\n{style_md[:2400]}\n\n"
                    "Write `film.js` implementing `window.render = function(t, ctx, W, H, DUR) { ... }` now."
                )
                raw_js_resp = call_openai_compatible(
                    base_url=base_url,
                    api_key=api_key,
                    model_id=model_id,
                    max_tokens=16384,
                    temperature=0.35,
                    reporter=reporter,
                    phase_label="Hermes Film Coder",
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                )
                candidate_js = extract_code_block(raw_js_resp, "js")
                if not ("render" in candidate_js and ("function" in candidate_js or "=>" in candidate_js)):
                    raise RuntimeError(
                        f"Hermes Agent output from '{model_id}' did not define a render(t) function ({len(candidate_js)} chars). "
                        "Stopping before rendering or spending media credits."
                    )
                (project_dir / "film.js").write_text(candidate_js, encoding="utf-8")
                write_host_index_html([])
                reporter.push(
                    log_level="success",
                    log_message=f"Hermes Agent authored custom {style_name} film.js ({len(candidate_js)} bytes).",
                )

            reporter.set_step("compose", "done", "Hermes film code ready")

            # Fast syntax check + Lemo-Opuscar still.mjs check (with 1 LLM repair pass; no silent fallback!)
            reporter.set_step("verify", "in_progress", "Checking film.js syntax & rendering verification stills")
            reporter.push(
                status="building",
                progress=50,
                current_stage="Verifying film.js syntax & rendered stills",
                log_message=f"Validating film.js syntax and running Lemo-Opuscar still.mjs at {size_flag}...",
            )

            rc, still_out = verify_film_once()
            if rc != 0:
                if sanitize_api_key(api_key) and (project_dir / "film.js").exists():
                    reporter.push(
                        log_level="warn",
                        log_message="Verification caught a JS error; asking Hermes Agent to repair film.js once...",
                    )
                    broken_js = (project_dir / "film.js").read_text(encoding="utf-8")
                    fix_resp = call_openai_compatible(
                        base_url=base_url,
                        api_key=api_key,
                        model_id=model_id,
                        max_tokens=16384,
                        temperature=0.2,
                        reporter=reporter,
                        phase_label="Hermes JS Repair",
                        messages=[
                            {"role": "system", "content": "Fix the JavaScript error in film.js defining `window.render = function(t, ctx, W, H, DUR)` and return ONLY the complete fixed JS in a ```js ... ``` block."},
                            {"role": "user", "content": f"ERROR OUTPUT:\n{still_out[-1200:]}\n\nBROKEN film.js:\n{broken_js[:14000]}"},
                        ],
                    )
                    fixed_js = extract_code_block(fix_resp, "js")
                    (project_dir / "film.js").write_text(fixed_js, encoding="utf-8")
                    rc2, still_out2 = verify_film_once()
                    if rc2 != 0:
                        raise RuntimeError(f"Still verification failed after Hermes repair: {still_out2[-400:]}")
                    reporter.push(log_level="success", log_message="Hermes repaired film.js and stills passed cleanly!")
                else:
                    raise RuntimeError(f"Still verification failed: {still_out[-400:]}")
            else:
                reporter.push(log_level="success", log_message="All verification stills passed cleanly with zero page errors.")

            verified_js_text = (project_dir / "film.js").read_text(encoding="utf-8") if (project_dir / "film.js").exists() else ""
            reporter.set_step("verify", "done", "Stills passed zero-error check")
            if verified_js_text and len(verified_js_text) < 200000:
                reporter.push(
                    status="building",
                    progress=55,
                    current_stage="Verified film.js checkpoint saved",
                    extra={
                        "checkpointStage": "film_verified",
                        "checkpointFilmJs": verified_js_text,
                    },
                )

        # Optional Kie.ai media generation — ONLY runs after Hermes planning, authoring, and verification all succeeded!
        if kie_enabled:
            kie_assets: list[str] = []
            if saved_kie_urls:
                kie_assets = download_cached_kie_images(saved_kie_urls, project_dir / "assets", reporter)
            else:
                kie_assets, remote_kie_urls = generate_kie_images(
                    kie_api_key=kie_api_key,
                    kie_model=kie_model,
                    prompts=kie_prompts,
                    aspect_ratio=aspect_ratio,
                    out_dir=project_dir / "assets",
                    reporter=reporter,
                )
                if remote_kie_urls:
                    reporter.push(
                        status="building",
                        progress=59,
                        current_stage="Saved Kie.ai media checkpoint",
                        extra={
                            "checkpointStage": "kie_done",
                            "checkpointKieUrls": remote_kie_urls,
                        },
                    )
            if kie_assets and (project_dir / "film.js").exists():
                write_host_index_html(kie_assets)
                rc_k, out_k = run_cmd(
                    ["node", "core/render/still.mjs", str(project_dir), str(mid_t), "--size", size_flag],
                    cwd=LEMO_HOME,
                    timeout=120,
                )
                if rc_k != 0:
                    reporter.push(
                        log_level="warn",
                        log_message=f"Post-Kie.ai frame check noted an error ({out_k[-180:].strip()}); rendering without Kie.ai overlay.",
                    )
                    write_host_index_html([])

        # Locate poster image generated by still.mjs
        poster_path = None
        for cand in sorted(project_dir.rglob("*.jpg")) + sorted(project_dir.rglob("*.png")):
            if "out" in str(cand) or "still" in str(cand):
                poster_path = cand
                break

        # STEP 6: Synthesize audio soundtrack (or clean silent track for Visual Only mode)
        voice_mode = (job.get("voiceMode") or "auto").strip()
        reporter.set_step("audio", "in_progress", "Creating silent audio track" if voice_mode == "silent" else "Generating synchronized procedural soundtrack")
        reporter.push(
            status="rendering",
            progress=62,
            current_stage="Preparing audio track" if voice_mode == "silent" else "Synthesizing soundtrack & beat cues",
            log_message="Creating silent track for Visual Only mode..." if voice_mode == "silent" else "Running mix.py to synthesize soundtrack synchronized to timeline...",
        )
        if voice_mode == "silent":
            (project_dir / "out").mkdir(parents=True, exist_ok=True)
            rc_a, out_a = run_cmd(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", str(duration_sec), str(project_dir / "out/mix.wav")],
                cwd=LEMO_HOME,
                timeout=60,
            )
        else:
            rc_a, out_a = run_cmd([str(LEMO_HOME / ".venv/bin/python"), str(project_dir / "mix.py")], cwd=LEMO_HOME, timeout=180)
        if rc_a != 0:
            raise RuntimeError(f"Audio synthesis failed: {out_a[-300:]}")
        reporter.set_step("audio", "done", "Silent track ready" if voice_mode == "silent" else "mix.wav ready")

        # STEP 7: Render full frame sequence + mux with Lemo-Opuscar
        reporter.set_step("render", "in_progress", f"Rendering {size_flag} @ {fps}fps")
        reporter.push(
            status="rendering",
            progress=68,
            current_stage=f"Capturing frames ({size_flag} @ {fps}fps)",
            log_message=f"Starting Lemo-Opuscar headless Chromium capture ({duration_sec:.0f}s @ {fps}fps, {size_flag})...",
        )

        video_raw = project_dir / "out" / "video.mp4"
        rc_v, out_v = run_cmd(
            [
                "node",
                "core/render/video.mjs",
                str(project_dir),
                "--fps",
                str(fps),
                "--size",
                size_flag,
                "--workers",
                "2",
                "--out",
                str(video_raw),
            ],
            cwd=LEMO_HOME,
            timeout=900,
        )
        if rc_v != 0 or not video_raw.exists():
            raise RuntimeError(f"Lemo-Opuscar video.mjs failed: {out_v[-500:]}")

        reporter.push(
            status="rendering",
            progress=84,
            current_stage="Mastering audio (-14 LUFS) & muxing final MP4",
            log_message="Frame capture finished! Mastering audio and muxing final MP4 via Lemo-Opuscar mux.sh...",
        )

        final_mp4 = project_dir / f"{safe_slug}.mp4"
        rc_m, out_m = run_cmd(
            ["sh", "core/render/mux.sh", str(video_raw), str(project_dir / "out/mix.wav"), str(final_mp4), str(fps), "1"],
            cwd=LEMO_HOME,
            timeout=300,
        )
        if rc_m != 0 or not final_mp4.exists() or final_mp4.stat().st_size == 0:
            reporter.push(
                log_level="warn",
                log_message=f"mux.sh reported issue ({out_m[-220:].strip()}); using direct FFmpeg H.264/AAC faststart mux contingency.",
            )
            rc_fb, out_fb = run_cmd(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(video_raw),
                    "-i",
                    str(project_dir / "out/mix.wav"),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-preset",
                    "fast",
                    "-crf",
                    "20",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "160k",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(final_mp4),
                ],
                cwd=LEMO_HOME,
                timeout=300,
            )
            if rc_fb != 0 or not final_mp4.exists():
                raise RuntimeError(f"FFmpeg fallback mux failed: {out_fb[-400:]}")

        # Extract crisp poster frame from finished MP4 if still.mjs didn't save one
        poster_jpg = project_dir / "out" / "poster.jpg"
        run_cmd(
            ["ffmpeg", "-y", "-ss", str(round(min(2.5, duration_sec * 0.35), 2)), "-i", str(final_mp4), "-vframes", "1", "-q:v", "3", str(poster_jpg)],
            cwd=LEMO_HOME,
            timeout=60,
        )
        if poster_jpg.exists():
            poster_path = poster_jpg

        size_mb = final_mp4.stat().st_size / (1024 * 1024)
        reporter.set_step("render", "done", f"Rendered {size_mb:.2f} MB MP4")

        # STEP 8: Upload to Hugging Face
        reporter.set_step("upload", "in_progress", f"Uploading to {HF_DATASET_REPO}")
        reporter.push(
            status="uploading",
            progress=92,
            current_stage="Uploading finished video to Hugging Face",
            log_message=f"Uploading {final_mp4.name} ({size_mb:.2f} MB) and poster to Hugging Face ({HF_DATASET_REPO})...",
        )

        hf_meta = upload_to_huggingface(final_mp4, poster_path, job_id, safe_slug, reporter)
        reporter.set_step("upload", "done", f"Hosted on {HF_DATASET_REPO}")
        reporter.push(
            status="completed",
            progress=100,
            current_stage="Production complete · Ready to preview & download",
            log_level="success",
            log_message=f"Video uploaded to Hugging Face! Direct URL: {hf_meta['videoUrl']}",
            extra={**hf_meta, "completedAt": utc_now()},
        )
        print("PRODUCTION_COMPLETE:", hf_meta["videoUrl"], flush=True)

    except Exception as exc:
        err_msg = f"{exc}"
        tb = traceback.format_exc()[-800:]
        print(f"FATAL ERROR: {err_msg}\n{tb}", file=sys.stderr, flush=True)
        for s in reporter.plan_steps:
            if s["status"] == "in_progress":
                s["status"] = "failed"
                s["detail"] = err_msg[:180]
                s["updatedAt"] = utc_now()
        reporter.push(
            status="failed",
            current_stage="Production failed",
            log_level="error",
            log_message=f"Error: {err_msg}",
            extra={"errorMessage": err_msg[:1800]},
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
