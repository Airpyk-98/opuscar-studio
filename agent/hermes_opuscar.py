#!/usr/bin/env python3
"""
Hermes Lemo-Opuscar Autonomous Video Production Agent
Runs inside GitHub Actions with OIDC-authenticated live streaming to Firestore (via Cloud Run),
full Lemo-Opuscar skill execution, optional Kie.ai image asset generation, multi-layer error
recovery & contingency plans, and Hugging Face dataset upload.
"""

import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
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
            {"id": "tts", "label": "Generate Offline Voiceover (Kokoro-82M)", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "compose", "label": "Hermes Agent: Author Deterministic Film Code", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "verify", "label": "Syntax Check & Render Key Stills", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "review", "label": "Visual Consistency & Correctness Review", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "audio", "label": "Mix Voiceover & Ducked Soundtrack", "status": "pending", "detail": "", "updatedAt": utc_now()},
            {"id": "render", "label": "Capture Frames & Compact Web MP4 (-14 LUFS)", "status": "pending", "detail": "", "updatedAt": utc_now()},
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
    if any(p in u for p in ("api.kie.ai/openai", "api.kie.ai/codex", "api.kie.ai/grok", "api.kie.ai/xai")):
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
    image_data_url: str | None = None,
    reasoning_effort: str = "low",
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
    image_attached = bool(image_data_url)

    def _build_payload(with_image: bool) -> dict[str, Any]:
        if use_responses:
            sys_chunks = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
            input_items = []
            non_sys = [m for m in messages if m.get("role") != "system"]
            for idx_m, m in enumerate(non_sys):
                parts: list[dict[str, Any]] = [{"type": "input_text", "text": str(m.get("content", ""))}]
                if with_image and image_data_url and idx_m == len(non_sys) - 1:
                    parts.append({"type": "input_image", "image_url": image_data_url})
                input_items.append({"role": m.get("role", "user"), "content": parts})
            p: dict[str, Any] = {
                "model": model_id,
                "stream": True,
                "input": input_items,
            }
            if "deepseek" in model_lower:
                # Per Kie.ai DeepSeek V4.1 Flash docs: disable deep thinking so 100% of tokens go straight
                # into structured JSON / film.js instead of burning 80k+ internal thinking chars.
                p["thinking"] = {"type": "disabled"}
            else:
                p["reasoning"] = {"effort": reasoning_effort}
            if sys_chunks:
                p["instructions"] = "\n\n".join(sys_chunks)
            return p

        use_disable_thinking = is_nvidia and any(
            k in model_lower for k in ("nemotron-3.5", "nemotron-3-", "qwen", "glm-5", "kimi", "deepseek")
        )
        chat_msgs: list[dict[str, Any]] = []
        for idx_m, m in enumerate(messages):
            if with_image and image_data_url and idx_m == len(messages) - 1 and m.get("role") == "user":
                chat_msgs.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": str(m.get("content", ""))},
                            {"type": "image_url", "image_url": {"url": image_data_url}},
                        ],
                    }
                )
            else:
                chat_msgs.append(m)
        p = {
            "model": model_id,
            "messages": chat_msgs,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if use_disable_thinking:
            p["chat_template_kwargs"] = {"enable_thinking": False}
        return p

    payload = _build_payload(with_image=image_attached)

    last_err = None
    for attempt in range(5):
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
            if r.status_code in (400, 422) and image_attached:
                image_attached = False
                payload = _build_payload(with_image=False)
                if reporter:
                    reporter.push(log_message=f"{phase_label}: model '{model_id}' is text-only; retrying without image reference...")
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
    headers = {"Authorization": f"Bearer {kie_api_key}", "Content-Type": "application/json"}
    selected_prompts = prompts[:2]
    reporter.push(
        log_message=f"Kie.ai ({kie_model}): generating {len(selected_prompts)} illustration(s) in parallel...",
        current_stage="Generating Kie.ai visual assets in parallel",
    )

    def _run_one(idx: int, prompt: str) -> tuple[int, str, str]:
        try:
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
                    log_message=f"Kie.ai asset {idx} createTask returned {create_r.status_code}; skipping.",
                )
                return idx, "", ""
            cj = create_r.json()
            task_id = (cj.get("data") or {}).get("taskId") or cj.get("taskId")
            if not task_id:
                return idx, "", ""
            img_url = None
            for _ in range(36):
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
                    reporter.push(log_level="success", log_message=f"Saved Kie.ai asset {fname}")
                    return idx, f"assets/{fname}", img_url
        except Exception as exc:
            reporter.push(log_level="warn", log_message=f"Kie.ai asset {idx} skipped ({exc}); continuing with procedural artwork.")
        return idx, "", ""

    results: list[tuple[int, str, str]] = []
    with ThreadPoolExecutor(max_workers=len(selected_prompts)) as pool:
        futs = [pool.submit(_run_one, idx, prompt) for idx, prompt in enumerate(selected_prompts, start=1)]
        for f in as_completed(futs):
            results.append(f.result())

    results.sort(key=lambda r: r[0])
    saved_rel = [r[1] for r in results if r[1]]
    remote_urls = [r[2] for r in results if r[2]]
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


def fetch_style_reference_bundle(
    style_slug: str,
    style_name: str,
    reporter: LiveReporter,
) -> tuple[str, str, Path | None, str | None]:
    """
    Loads the FULL official Lemo-Opuscar STYLE.md (up to 12,000 chars), fetches the style's
    official demo code excerpts (styles/<slug>/demo/) and official poster.jpg on demand so the
    Hermes Agent can match the real Lemo-Opuscar visual medium & texture craft.
    Returns: (full_style_md, demo_code_excerpt, poster_local_path, poster_data_url)
    """
    style_dir = LEMO_HOME / "styles" / style_slug
    style_md_path = style_dir / "STYLE.md"
    style_md = (
        style_md_path.read_text(encoding="utf-8")[:12000]
        if style_md_path.exists()
        else f"Style: {style_name} ({style_slug})"
    )

    # 1. Fetch official poster.jpg (local sparse-checkout or direct raw GitHub URL fallback)
    poster_local = LEMO_HOME / ".cache_posters" / f"{style_slug}.jpg"
    poster_local.parent.mkdir(parents=True, exist_ok=True)
    if (style_dir / "poster.jpg").exists():
        poster_local = style_dir / "poster.jpg"
    elif not poster_local.exists():
        try:
            pr = requests.get(
                f"https://raw.githubusercontent.com/lemomo-ai/lemo-opuscar/main/styles/{style_slug}/poster.jpg",
                timeout=15,
            )
            if pr.status_code == 200 and len(pr.content) > 2000:
                poster_local.write_bytes(pr.content)
        except Exception:
            pass

    poster_data_url: str | None = None
    if poster_local.exists():
        try:
            from PIL import Image
            im = Image.open(poster_local).convert("RGB")
            im.thumbnail((640, 360), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=82, optimize=True)
            poster_data_url = f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
        except Exception:
            poster_data_url = None
    else:
        poster_local = None

    # 2. Sparse-checkout this single style's demo/ source on demand (~2-3s) to learn its real drawing techniques
    demo_dir = style_dir / "demo"
    if not demo_dir.exists():
        try:
            run_cmd(
                ["git", "sparse-checkout", "add", f"styles/{style_slug}/demo"],
                cwd=LEMO_HOME,
                timeout=35,
            )
        except Exception:
            pass

    demo_chunks: list[str] = []
    budget = 7500
    if demo_dir.exists():
        cand_files: list[Path] = []
        # Prioritize engine/ helpers first, then film.js / full.js / index.html
        eng_dir = demo_dir / "engine"
        if eng_dir.exists():
            cand_files.extend(sorted(eng_dir.glob("*.js"))[:4])
        for fname in ("film.js", "full.js", "main.js", "index.html"):
            fp = demo_dir / fname
            if fp.exists():
                cand_files.append(fp)
        for fp in cand_files:
            if budget <= 400:
                break
            try:
                raw = fp.read_text(encoding="utf-8", errors="ignore")
                # Strip long base64 strings or huge numeric arrays to keep pure technique code
                raw = re.sub(r"data:[^'\"]{80,}", "data:<omitted>", raw)
                snippet = raw[: min(len(raw), min(2800, budget))]
                rel = fp.relative_to(demo_dir)
                demo_chunks.append(f"// --- Official demo/{rel} (technique reference) ---\n{snippet}")
                budget -= len(snippet)
            except Exception:
                continue

    demo_excerpt = "\n\n".join(demo_chunks)
    if demo_chunks or poster_data_url:
        reporter.push(
            log_message=(
                f"Loaded full {style_slug}/STYLE.md ({len(style_md)} chars)"
                + (f", official poster reference" if poster_data_url else "")
                + (f", and {len(demo_chunks)} demo technique file(s)." if demo_chunks else ".")
            )
        )
    return style_md, demo_excerpt, poster_local, poster_data_url


def build_contact_sheet_and_pixel_audit(
    still_paths: list[Path],
    timestamps: list[float],
    ref_poster_path: Path | None = None,
) -> tuple[str | None, list[str]]:
    """
    Lemo-Opuscar DIRECTOR.md §5 & §11 helper:
    1) Automated pixel audit for blank/solid frames and frozen consecutive scenes.
    2) Builds a side-by-side comparison sheet placing the official Lemo-Opuscar style poster
       on top above the 3x2 grid of rendered frames so the Visual Director & Polish Agent can
       directly compare texture, palette, typography, and craft against the real target style.
    """
    issues: list[str] = []
    try:
        import numpy as np
        from PIL import Image, ImageDraw
    except Exception:
        return None, issues

    imgs: list[tuple[float, Any, Any]] = []
    for ts, p in zip(timestamps, still_paths):
        if not p.exists():
            issues.append(f"Missing rendered still at t={ts:.1f}s")
            continue
        im = Image.open(p).convert("RGB")
        arr = np.asarray(im, dtype=np.float32)
        std_val = float(arr.std())
        if std_val < 4.5:
            issues.append(f"Frame at t={ts:.1f}s appears blank or solid-color (pixel std={std_val:.1f}).")
        imgs.append((ts, im, arr))

    # Check if consecutive frames across the film are frozen/unchanged
    frozen_pairs = 0
    for i in range(1, len(imgs)):
        prev_arr = imgs[i - 1][2]
        curr_arr = imgs[i][2]
        if prev_arr.shape == curr_arr.shape:
            mae = float(np.mean(np.abs(curr_arr - prev_arr)))
            if mae < 0.9:
                frozen_pairs += 1
    if len(imgs) >= 4 and frozen_pairs >= len(imgs) - 2:
        issues.append(f"Animation appears nearly static across {frozen_pairs}/{len(imgs) - 1} sampled intervals.")

    if not imgs:
        return None, issues

    cols = 3
    rows = (len(imgs) + cols - 1) // cols
    sample_w, sample_h = imgs[0][1].size
    tile_w = 420
    tile_h = max(180, int(round(tile_w * (sample_h / max(1, sample_w)))))
    pad = 10
    sheet_w = cols * tile_w + (cols + 1) * pad

    ref_im = None
    ref_h = 0
    if ref_poster_path and ref_poster_path.exists():
        try:
            ref_im = Image.open(ref_poster_path).convert("RGB")
            ref_w = min(sheet_w - 2 * pad, int(tile_w * 1.65))
            ref_h = max(160, int(round(ref_w * (ref_im.height / max(1, ref_im.width)))))
            ref_im = ref_im.resize((ref_w, ref_h), Image.Resampling.LANCZOS)
        except Exception:
            ref_im = None
            ref_h = 0

    top_offset = (ref_h + pad * 2) if ref_im is not None else 0
    sheet_h = top_offset + rows * tile_h + (rows + 1) * pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)

    if ref_im is not None:
        rx = (sheet_w - ref_im.width) // 2
        ry = pad
        sheet.paste(ref_im, (rx, ry))
        banner = "TARGET LEMO-OPUSCAR STYLE REFERENCE (Match this craft, texture & palette)"
        draw.rectangle([rx + 8, ry + 8, rx + 8 + len(banner) * 6 + 16, ry + 28], fill=(180, 45, 35))
        draw.text((rx + 14, ry + 12), banner, fill=(255, 255, 255))

    for idx, (ts, im, _) in enumerate(imgs):
        r_idx = idx // cols
        c_idx = idx % cols
        x0 = pad + c_idx * (tile_w + pad)
        y0 = top_offset + pad + r_idx * (tile_h + pad)
        thumb = im.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (x0, y0))
        label = f"OURS #{idx + 1} t={ts:.1f}s"
        draw.rectangle([x0 + 6, y0 + 6, x0 + 6 + len(label) * 7 + 12, y0 + 24], fill=(0, 0, 0))
        draw.text((x0 + 12, y0 + 9), label, fill=(255, 255, 255))

    buf = io.BytesIO()
    sheet.save(buf, format="JPEG", quality=82, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}", issues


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


def run_cmd_with_heartbeat(
    cmd: list[str],
    cwd: Path,
    timeout: int,
    reporter: LiveReporter,
    total_frames: int,
    start_pct: int = 68,
    end_pct: int = 83,
) -> tuple[int, str]:
    """Runs long-running render commands (e.g. 20-min video.mjs) while streaming live progress heartbeats."""
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    output_lines: list[str] = []
    t_start = time.time()
    last_hb = t_start
    last_frame_seen = 0
    assert proc.stdout is not None
    for line in proc.stdout:
        output_lines.append(line)
        m = re.search(r"(\d+)\s*/\s*(\d+)", line)
        if m:
            try:
                cur_f = int(m.group(1))
                tot_f = max(1, int(m.group(2)))
                if cur_f > last_frame_seen:
                    last_frame_seen = cur_f
                    total_frames = tot_f
            except Exception:
                pass
        now = time.time()
        if now - t_start > timeout:
            proc.kill()
            raise RuntimeError(f"Command exceeded timeout ({timeout}s): {' '.join(cmd[:4])}")
        if (now - last_hb) >= 25:
            last_hb = now
            frac = min(0.96, last_frame_seen / max(1, total_frames)) if last_frame_seen > 0 else min(0.9, (now - t_start) / max(30, total_frames / 30.0))
            pct = int(start_pct + (end_pct - start_pct) * frac)
            frame_note = f"{last_frame_seen}/{total_frames} frames" if last_frame_seen > 0 else f"{int(now - t_start)}s elapsed"
            reporter.push(
                status="rendering",
                progress=pct,
                current_stage=f"Capturing frames ({frame_note})",
                log_message=f"Headless Chromium render active ({frame_note})...",
            )
    proc.wait(timeout=60)
    return proc.returncode, "".join(output_lines[-200:])


KOKORO_VALID_VOICES = {
    "af_heart",
    "af_bella",
    "af_nova",
    "af_sky",
    "af_sarah",
    "af_nicole",
    "am_michael",
    "am_adam",
    "am_fenrir",
    "am_echo",
    "am_liam",
    "bf_emma",
    "bf_isabella",
    "bm_george",
    "bm_daniel",
    "bm_lewis",
    "zf_xiaoxiao",
    "zm_yunxi",
}


def synthesize_kokoro_voiceover(
    *,
    project_dir: Path,
    timeline_data: dict[str, Any],
    tts_voice: str,
    requested_duration: float,
    reporter: LiveReporter,
) -> tuple[dict[str, Any], float, int]:
    """
    Runs Lemo-Opuscar's offline Kokoro-82M neural TTS (core/tts/tts.py) on every narration beat,
    then re-times timeline.json beats to exact spoken WAV durations so subtitles and scenes stay
    100% locked to the narrator's voice.
    """
    voice = tts_voice if tts_voice in KOKORO_VALID_VOICES else "af_heart"
    beats = timeline_data.get("beats") or []
    voice_dir = project_dir / "out" / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)

    cjk_re = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]")
    lines: list[dict[str, Any]] = []
    beat_id_map: dict[int, str] = {}

    for idx, b in enumerate(beats):
        if b.get("kind") != "scene":
            continue
        raw_text = str(b.get("caption") or b.get("headline") or "").strip()
        clean_text = re.sub(r"[*_`#]+", "", raw_text)
        clean_text = re.sub(r"\s+", " ", clean_text).strip()
        if not clean_text:
            continue
        bid = f"b{idx:03d}"
        beat_id_map[idx] = bid
        if cjk_re.search(clean_text):
            line_lang = "cmn"
            line_voice = voice if voice.startswith(("zf_", "zm_")) else "zf_xiaoxiao"
        else:
            line_lang = "en-gb" if voice.startswith(("bf_", "bm_")) else "en-us"
            line_voice = voice if not voice.startswith(("zf_", "zm_")) else "af_heart"
        lines.append(
            {
                "id": bid,
                "text": clean_text,
                "voice": line_voice,
                "speed": 0.96,
                "lang": line_lang,
            }
        )

    if not lines:
        return timeline_data, requested_duration, 0

    lines_json = voice_dir / "lines.json"
    lines_json.write_text(json.dumps(lines, ensure_ascii=False, indent=2), encoding="utf-8")

    tts_timeout = max(300, min(3600, int(requested_duration * 2.5)))
    rc_t, out_t = run_cmd(
        [str(LEMO_HOME / ".venv/bin/python"), "core/tts/tts.py", str(lines_json), str(voice_dir)],
        cwd=LEMO_HOME,
        timeout=tts_timeout,
    )
    if rc_t != 0 and voice != "af_heart":
        reporter.push(
            log_level="warn",
            log_message=f"Kokoro voice '{voice}' failed ({out_t[-180:].strip()}); retrying with default 'af_heart'...",
        )
        for item in lines:
            if item["lang"] != "cmn":
                item["voice"] = "af_heart"
                item["lang"] = "en-us"
        lines_json.write_text(json.dumps(lines, ensure_ascii=False, indent=2), encoding="utf-8")
        rc_t, out_t = run_cmd(
            [str(LEMO_HOME / ".venv/bin/python"), "core/tts/tts.py", str(lines_json), str(voice_dir)],
            cwd=LEMO_HOME,
            timeout=tts_timeout,
        )

    dur_file = voice_dir / "dur.json"
    if rc_t != 0 or not dur_file.exists():
        raise RuntimeError(f"Kokoro-82M offline TTS failed: {out_t[-400:].strip()}")

    dur_map = json.loads(dur_file.read_text(encoding="utf-8"))
    intro_dur = min(2.4, max(1.6, requested_duration * 0.07))
    outro_dur = 2.2
    cursor = 0.0
    clips_synced = 0

    for idx, b in enumerate(beats):
        kind = b.get("kind")
        if kind == "title":
            b["start"] = 0.0
            b["end"] = round(intro_dur, 2)
            cursor = intro_dur
        elif kind == "scene":
            bid = beat_id_map.get(idx)
            wav_rel = f"out/voice/{bid}.wav" if bid else ""
            wav_abs = project_dir / wav_rel if wav_rel else None
            if bid and bid in dur_map and wav_abs and wav_abs.exists():
                clip_dur = max(0.4, float(dur_map[bid]))
                lead_in = 0.12
                breath_pad = 0.36
                b["start"] = round(cursor, 2)
                b["voiceStart"] = round(cursor + lead_in, 3)
                b["voiceDur"] = round(clip_dur, 3)
                b["voiceFile"] = wav_rel
                seg_dur = lead_in + clip_dur + breath_pad
                b["end"] = round(cursor + seg_dur, 2)
                cursor += seg_dur
                clips_synced += 1
            else:
                orig_dur = max(2.0, float(b.get("end", 0.0)) - float(b.get("start", 0.0)))
                b["start"] = round(cursor, 2)
                b["end"] = round(cursor + orig_dur, 2)
                cursor += orig_dur
        elif kind == "outro":
            b["start"] = round(cursor, 2)
            b["end"] = round(cursor + outro_dur, 2)
            cursor += outro_dur

    synced_duration = max(8.0, min(1500.0, round(cursor, 2)))
    timeline_data["duration"] = synced_duration
    timeline_data["beats"] = beats
    (project_dir / "timeline.json").write_text(json.dumps(timeline_data, indent=2), encoding="utf-8")
    return timeline_data, synced_duration, clips_synced


def master_and_mux_compact_mp4(
    *,
    video_raw: Path,
    mix_wav: Path,
    final_mp4: Path,
    fps: int,
    timeout: int,
    reporter: LiveReporter,
    silent_audio: bool = False,
) -> None:
    """
    Compact Web MP4 Mastering & Mux:
    - ZERO synthetic temporal film grain (avoids 8-10x H.264 bloat on 2D/vector animations)
    - 2-pass EBU R128 loudness mastering (-14 LUFS, -1.5 dBTP true-peak guard) when audio is present
    - H.264 Main/High yuv420p @ CRF 23, preset medium, 128k AAC 48kHz, +faststart (~3-6 MB/min @ 720p)
    """
    audio_filter = "aresample=48000"
    if not silent_audio:
        rc_m, out_m = run_cmd(
            [
                "ffmpeg",
                "-hide_banner",
                "-nostats",
                "-i",
                str(mix_wav),
                "-af",
                "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
                "-f",
                "null",
                "-",
            ],
            cwd=LEMO_HOME,
            timeout=min(timeout, 600),
        )
        measured: dict[str, Any] = {}
        if rc_m == 0:
            m = re.search(r"\{\s*\"input_i\".*?\}", out_m, flags=re.S)
            if m:
                try:
                    measured = json.loads(m.group(0))
                except Exception:
                    measured = {}
        try:
            in_i = float(measured.get("input_i", "-99"))
            in_tp = float(measured.get("input_tp", "-99"))
            in_lra = float(measured.get("input_lra", "0"))
            in_thresh = float(measured.get("input_thresh", "-99"))
            off = float(measured.get("target_offset", "0"))
            if -70.0 < in_i <= 0.0 and all(abs(v) < 1000 for v in (in_i, in_tp, in_lra, in_thresh, off)):
                audio_filter = (
                    f"loudnorm=I=-14:TP=-1.5:LRA=11:"
                    f"measured_I={in_i:.2f}:measured_TP={in_tp:.2f}:"
                    f"measured_LRA={in_lra:.2f}:measured_thresh={in_thresh:.2f}:"
                    f"offset={off:.2f}:linear=true,"
                    "alimiter=limit=0.8414:attack=10:release=150:level=disabled,"
                    "aresample=48000"
                )
            else:
                audio_filter = "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000"
        except Exception:
            audio_filter = "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000"

    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(video_raw),
        "-i",
        str(mix_wav),
        "-filter_complex",
        f"[0:v]fps={fps},format=yuv420p[v];[1:a]{audio_filter}[a]",
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "23",
        "-profile:v",
        "high",
        "-level",
        "4.1",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ac",
        "1",
        "-movflags",
        "+faststart",
        "-shortest",
        str(final_mp4),
    ]
    rc_enc, out_enc = run_cmd(cmd, cwd=LEMO_HOME, timeout=timeout)
    if rc_enc != 0 or not final_mp4.exists() or final_mp4.stat().st_size == 0:
        reporter.push(
            log_level="warn",
            log_message=f"2-pass compact mux note ({out_enc[-180:].strip()}); retrying direct compact H.264/AAC encode...",
        )
        rc_fb, out_fb = run_cmd(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video_raw),
                "-i",
                str(mix_wav),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "medium",
                "-crf",
                "23",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-ar",
                "48000",
                "-shortest",
                "-movflags",
                "+faststart",
                str(final_mp4),
            ],
            cwd=LEMO_HOME,
            timeout=timeout,
        )
        if rc_fb != 0 or not final_mp4.exists() or final_mp4.stat().st_size == 0:
            raise RuntimeError(f"Compact MP4 mux failed: {out_fb[-400:]}")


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

        # STEP 2: Load FULL Lemo-Opuscar Style Guide, Official Poster Reference & Demo Techniques
        reporter.set_step("skill", "in_progress", f"Loading styles/{style_slug}/STYLE.md, demo & poster")
        reporter.push(
            status="initializing",
            progress=14,
            current_stage=f"Loading Lemo-Opuscar skill & reference ({style_name})",
            log_message=f"Claimed job {job_id} · {style_name} · {size_flag} @ {fps}fps · {duration_sec:.0f}s",
        )
        style_md, demo_excerpt, ref_poster_path, ref_poster_data_url = fetch_style_reference_bundle(
            style_slug, style_name, reporter
        )
        reporter.set_step(
            "skill",
            "done",
            f"Loaded {style_slug} STYLE.md + {'poster & demo' if demo_excerpt else ('poster' if ref_poster_data_url else 'guide')}",
        )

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
                    max_tokens=16384,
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

        # Scaffold timeline.json (with pre-timed beats) and mix.py (voiceover + auto-ducked audio mixer)
        voice_mode = (job.get("voiceMode") or "auto").strip()
        tts_voice = (job.get("ttsVoice") or "af_heart").strip()
        timeline_data = write_fallback_film(
            project_dir=project_dir,
            title=resolved_title,
            script=resolved_script,
            style_slug=style_slug,
            style_name=style_name,
            duration_sec=duration_sec,
            kie_images=[],
        )

        # STEP 3.5: Offline Neural Voiceover (Kokoro-82M) + Exact Beat-to-Voice Timing Sync
        voice_clips_count = 0
        if voice_mode == "auto":
            reporter.set_step("tts", "in_progress", f"Synthesizing narration ({tts_voice})")
            reporter.push(
                status="planning",
                progress=38,
                current_stage=f"Generating offline voiceover ({tts_voice})",
                log_message=f"Running Kokoro-82M offline TTS ({tts_voice}) on script beats and locking timeline to spoken durations...",
            )
            timeline_data, synced_dur, voice_clips_count = synthesize_kokoro_voiceover(
                project_dir=project_dir,
                timeline_data=timeline_data,
                tts_voice=tts_voice,
                requested_duration=duration_sec,
                reporter=reporter,
            )
            duration_sec = synced_dur
            reporter.set_step("tts", "done", f"{voice_clips_count} clips · {duration_sec:.1f}s ({tts_voice})")
            reporter.push(
                status="planning",
                progress=40,
                current_stage=f"Voiceover locked ({voice_clips_count} beats · {duration_sec:.1f}s)",
                log_level="success",
                log_message=f"Kokoro-82M offline voiceover ready: {voice_clips_count} spoken beats synced to {duration_sec:.1f}s total runtime.",
            )
        else:
            skip_label = "Visual Only" if voice_mode == "silent" else "Music Only"
            reporter.set_step("tts", "done", f"Skipped ({skip_label})")

        beats_json = json.dumps(timeline_data.get("beats") or [])

        def write_host_index_html(kie_asset_paths: list[str]):
            kie_json = json.dumps(kie_asset_paths)
            host_html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{resolved_title}</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Caveat:wght@500;700&family=JetBrains+Mono:wght@400;600&family=Jost:wght@400;500;600;700&family=Patrick+Hand&family=Playfair+Display:ital,wght@0,600;0,700;1,500&display=swap" rel="stylesheet" />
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
window.STYLE_SLUG = {json.dumps(style_slug)};
window.BEATS = {beats_json};
window.KIE_URLS = {kie_json};
window.KIE_IMAGES = [];
window.canvas = document.getElementById('stage');
window.ctx = window.canvas.getContext('2d');

// --- Lemo-Opuscar core/lib.js deterministic math, easing & spline helpers ---
window.TAU = Math.PI * 2;
window.clamp = function(v, lo, hi) {{
  if (lo === undefined) lo = 0;
  if (hi === undefined) hi = 1;
  return Math.max(lo, Math.min(hi, v));
}};
window.lerp = function(a, b, t) {{ return a + (b - a) * t; }};
window.seg = function(t, a, b) {{ return window.clamp((t - a) / Math.max(1e-6, b - a), 0, 1); }};
window.ss = function(t) {{ t = window.clamp(t, 0, 1); return t * t * (3 - 2 * t); }};
window.eio = function(t) {{ t = window.clamp(t, 0, 1); return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; }};
window.eo = function(t) {{ return 1 - Math.pow(1 - window.clamp(t, 0, 1), 3); }};
window.ei = function(t) {{ return Math.pow(window.clamp(t, 0, 1), 3); }};
window.back = function(t, s) {{ s = s === undefined ? 1.8 : s; t = window.clamp(t, 0, 1) - 1; return 1 + t * t * ((s + 1) * t + s); }};
window.spring = function(t, k, z) {{ k = k || 7; z = z || 0.35; t = Math.max(0, t); return 1 - Math.exp(-z * k * t) * Math.cos(k * Math.sqrt(1 - z * z) * t * 1.6); }};
window.env = function(t, a, b, fi, fo) {{ fi = fi || 0.3; fo = fo || 0.3; return Math.min(window.seg(t, a, a + fi), 1 - window.seg(t, b - fo, b)); }};
window.easeOutCubic = window.eo;
window.easeInOutQuad = function(x) {{ x = window.clamp(x, 0, 1); return x < 0.5 ? 2*x*x : 1 - Math.pow(-2*x+2, 2)/2; }};
window.hash = function(n) {{ n = Math.sin(n * 127.1 + 311.7) * 43758.5453; return n - Math.floor(n); }};
window.vnoise = function(x) {{ const i = Math.floor(x), f = x - i, u = f * f * (3 - 2 * f); return window.lerp(window.hash(i), window.hash(i + 1), u); }};
window.mulberry32 = function(a) {{
  return function() {{
    let t = a += 0x6D2B79F5;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }};
}};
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

// --- Pre-baked tactile surface, hand-drawn ink & wax-crayon material helpers ---
window.createPaperCanvas = function(W, H, bgHex, grainAmt, seed) {{
  const oc = document.createElement('canvas');
  oc.width = W; oc.height = H;
  const g = oc.getContext('2d');
  g.fillStyle = bgHex || '#F5F0E6';
  g.fillRect(0, 0, W, H);
  const rng = window.mulberry32(seed || 1337);
  const amt = grainAmt === undefined ? 0.06 : grainAmt;
  // Subtle organic paper tooth + warm vignette (baked once, zero boil!)
  const count = Math.min(26000, Math.floor((W * H) / 45));
  for (let i = 0; i < count; i++) {{
    const x = rng() * W, y = rng() * H;
    const r = 0.6 + rng() * 1.9;
    const dark = rng() > 0.48;
    g.fillStyle = dark ? `rgba(42,32,20,${{(rng() * amt).toFixed(3)}})` : `rgba(255,252,245,${{(rng() * amt * 1.1).toFixed(3)}})`;
    g.fillRect(x, y, r, r);
  }}
  // Fine horizontal/vertical paper fibers
  g.lineWidth = 0.7;
  for (let i = 0; i < 320; i++) {{
    const x = rng() * W, y = rng() * H, len = 10 + rng() * 44, ang = (rng() - 0.5) * 0.45;
    g.strokeStyle = `rgba(90,72,50,${{(rng() * amt * 0.55).toFixed(3)}})`;
    g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(ang) * len, y + Math.sin(ang) * len); g.stroke();
  }}
  const vig = g.createRadialGradient(W * 0.5, H * 0.46, Math.min(W, H) * 0.25, W * 0.5, H * 0.5, Math.max(W, H) * 0.74);
  vig.addColorStop(0, 'rgba(0,0,0,0)');
  vig.addColorStop(1, 'rgba(20,14,8,0.11)');
  g.fillStyle = vig;
  g.fillRect(0, 0, W, H);
  return oc;
}};

window.sketchLine = function(c, x1, y1, x2, y2, opts) {{
  opts = opts || {{}};
  const seed = opts.seed || 7;
  const rng = window.mulberry32(seed);
  const passes = opts.passes || 2;
  const jitter = opts.jitter === undefined ? 1.8 : opts.jitter;
  const segs = Math.max(4, Math.min(28, Math.ceil(Math.hypot(x2 - x1, y2 - y1) / 28)));
  c.save();
  c.strokeStyle = opts.color || '#222';
  c.lineCap = 'round';
  c.lineJoin = 'round';
  for (let p = 0; p < passes; p++) {{
    c.lineWidth = (opts.width || 2.5) * (p === 0 ? 1 : 0.62);
    c.globalAlpha = (opts.alpha === undefined ? 1 : opts.alpha) * (p === 0 ? 0.92 : 0.52);
    c.beginPath();
    for (let i = 0; i <= segs; i++) {{
      const u = i / segs;
      const edge = Math.sin(u * Math.PI);
      const px = window.lerp(x1, x2, u) + (rng() - 0.5) * jitter * (0.4 + edge);
      const py = window.lerp(y1, y2, u) + (rng() - 0.5) * jitter * (0.4 + edge);
      if (i === 0) c.moveTo(px, py); else c.lineTo(px, py);
    }}
    c.stroke();
  }}
  c.restore();
}};

window.crayonPolygon = function(c, pts, color, opts) {{
  if (!pts || pts.length < 3) return;
  opts = opts || {{}};
  const rng = window.mulberry32(opts.seed || 19);
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of pts) {{
    if (p[0] < minX) minX = p[0]; if (p[0] > maxX) maxX = p[0];
    if (p[1] < minY) minY = p[1]; if (p[1] > maxY) maxY = p[1];
  }}
  c.save();
  c.beginPath();
  c.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length; i++) c.lineTo(pts[i][0], pts[i][1]);
  c.closePath();
  // Soft under-wash
  c.fillStyle = color;
  c.globalAlpha = opts.baseAlpha === undefined ? 0.24 : opts.baseAlpha;
  c.fill();
  c.clip();
  // Wax-crayon directional strokes with paper-tooth gaps
  const ang = opts.angle === undefined ? -0.35 : opts.angle;
  const gap = Math.max(3, opts.gap || 6.5);
  const sw = opts.strokeWidth || (gap * 0.92);
  const cx = (minX + maxX) * 0.5, cy = (minY + maxY) * 0.5;
  const diag = Math.hypot(maxX - minX, maxY - minY) * 0.65 + 12;
  c.translate(cx, cy);
  c.rotate(ang);
  c.strokeStyle = color;
  c.lineCap = 'round';
  for (let y = -diag; y <= diag; y += gap) {{
    const x0 = -diag + rng() * 10;
    const x1 = diag - rng() * 10;
    const steps = Math.max(6, Math.ceil((x1 - x0) / 16));
    c.lineWidth = sw * (0.72 + rng() * 0.48);
    c.globalAlpha = (opts.alpha === undefined ? 0.78 : opts.alpha) * (0.68 + rng() * 0.32);
    c.beginPath();
    let penDown = false;
    for (let s = 0; s <= steps; s++) {{
      const u = s / steps;
      const sx = window.lerp(x0, x1, u);
      const sy = y + (rng() - 0.5) * (gap * 0.45);
      // Random paper-tooth dropout gives authentic wax crayon texture!
      if (rng() < (opts.tooth === undefined ? 0.14 : opts.tooth)) {{
        penDown = false;
        continue;
      }}
      if (!penDown) {{ c.moveTo(sx, sy); penDown = true; }} else {{ c.lineTo(sx, sy); }}
    }}
    c.stroke();
  }}
  c.restore();
  if (opts.outline !== false) {{
    for (let i = 0; i < pts.length; i++) {{
      const a = pts[i], b = pts[(i + 1) % pts.length];
      window.sketchLine(c, a[0], a[1], b[0], b[1], {{
        color: opts.outlineColor || '#262320',
        width: opts.outlineWidth || 2.6,
        jitter: 1.9,
        passes: 2,
        seed: (opts.seed || 19) + i * 31,
      }});
    }}
  }}
}};

// --- Safe-Zone Editorial Subtitle Renderer (NEVER overlaps characters, NEVER draws harsh bordered boxes!) ---
window.drawEditorialSubtitle = function(c, W, H, text, opts) {{
  if (!text || !String(text).trim()) return;
  opts = opts || {{}};
  const dark = opts.dark === true;
  const alpha = opts.alpha === undefined ? 1 : window.clamp(opts.alpha, 0, 1);
  if (alpha <= 0.01) return;
  const unit = Math.min(W, H);
  const fontSize = Math.round(opts.size || Math.max(20, unit * (W < H ? 0.036 : 0.034)));
  const fontFamily = opts.font || '"Jost", -apple-system, BlinkMacSystemFont, sans-serif';
  const maxW = Math.min(W * 0.84, 1120);
  c.save();
  c.globalAlpha = alpha;
  c.font = `${{opts.weight || 600}} ${{fontSize}}px ${{fontFamily}}`;
  const lines = window.wrapText(c, text, maxW).slice(0, 2);
  const lineH = Math.round(fontSize * 1.28);
  const blockH = lines.length * lineH;
  const safeBottom = Math.round(H * 0.034);
  const bandTop = H - blockH - safeBottom - Math.round(fontSize * 0.95);

  // Feathered edge-to-edge bottom scrim so text reads effortlessly without ugly bordered rectangles
  const grad = c.createLinearGradient(0, bandTop - 28, 0, H);
  const scrimRgb = opts.scrimRgb || (dark ? '10,12,18' : '246,241,232');
  grad.addColorStop(0, `rgba(${{scrimRgb}},0)`);
  grad.addColorStop(0.38, `rgba(${{scrimRgb}},0.76)`);
  grad.addColorStop(1, `rgba(${{scrimRgb}},0.94)`);
  c.fillStyle = grad;
  c.fillRect(0, bandTop - 28, W, H - (bandTop - 28));

  c.textAlign = 'center';
  c.textBaseline = 'top';
  const startY = H - safeBottom - blockH;
  const ink = opts.ink || (dark ? '#F5F4F0' : '#1E1D1B');
  if (dark) {{
    c.shadowColor = 'rgba(0,0,0,0.65)';
    c.shadowBlur = 10;
    c.shadowOffsetY = 2;
  }}
  c.fillStyle = ink;
  for (let i = 0; i < lines.length; i++) {{
    c.fillText(lines[i], W * 0.5, startY + i * lineH);
  }}
  c.restore();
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
const _fontsReady = (document.fonts && document.fonts.ready)
  ? Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 2500))])
  : Promise.resolve();
const _imgsReady = new Promise(resolve => {{
  if (window.KIE_URLS.length > 0) {{
    let done = 0;
    window.KIE_URLS.forEach(src => {{
      const img = new Image();
      img.onload = img.onerror = () => {{ done++; if (done >= window.KIE_URLS.length) resolve(); }};
      img.src = src;
      window.KIE_IMAGES.push(img);
    }});
    setTimeout(resolve, 4000);
  }} else {{
    resolve();
  }}
}});
Promise.all([_fontsReady, _imgsReady]).then(() => {{ window.READY = true; }});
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
            reporter.set_step("review", "done", "Visual review already passed in checkpoint")
            reporter.push(
                status="building",
                progress=54,
                current_stage="Resumed from verified film.js checkpoint",
                log_level="success",
                log_message=f"Checkpoint hit: restored verified film.js ({len(saved_film_js)} bytes) — skipping LLM coding.",
            )
        else:
            reporter.set_step("compose", "in_progress", f"Authoring cinema-grade {style_name} film.js")
            reporter.push(
                status="building",
                progress=42,
                current_stage=f"Hermes Agent authoring high-craft {style_name} film",
                log_message=f"Directing & coding full-craft {style_name} film.js using official STYLE.md, poster reference, and demo techniques...",
            )

            if sanitize_api_key(api_key):
                beats_summary = json.dumps(
                    [
                        {
                            "i": b.get("index"),
                            "kind": b.get("kind"),
                            "start": b.get("start"),
                            "end": b.get("end"),
                            "caption": b.get("caption"),
                        }
                        for b in (timeline_data.get("beats") or [])
                    ],
                    ensure_ascii=False,
                )
                system_prompt = (
                    "You are the Lead Film Director & Generative Visual Artist executing the official Lemo-Opuscar skill.\n"
                    "Your goal is FESTIVAL-GRADE, MUSEUM-QUALITY procedural animation that visually rivals the attached official "
                    "Lemo-Opuscar style poster — NEVER flat clip-art, NEVER crude geometric stick-boxes, NEVER floating bordered caption boxes.\n\n"
                    "Write a rich, modular, syntactically spotless JavaScript file (`film.js`, target **450–850 lines**) defining:\n"
                    "`window.render = function(t, ctx, W, H, DUR) { ... };`\n\n"
                    "ALREADY PROVIDED GLOBALLY (do NOT redeclare HTML/canvas):\n"
                    "- `ctx`, `W`, `H`, `DUR`, `window.TITLE`, `window.SCRIPT`, `window.STYLE_NAME`, `window.BEATS` ([{index,kind,start,end,headline,caption,metric}])\n"
                    "- `window.KIE_IMAGES`, `window.drawKieCard(ctx, idx, x, y, w, h, r)`\n"
                    "- Math & camera: `TAU`, `clamp`, `lerp`, `seg(t,a,b)`, `ss`, `eio`, `eo`, `ei`, `back`, `spring`, `env`, `hash`, `vnoise`, `mulberry32(seed)`, `wrapText`\n"
                    "- Tactile material & typography helpers:\n"
                    "  * `window.createPaperCanvas(W, H, bgHex, grainAmt, seed)` — pre-bake textured paper/surface ONCE outside render(t)!\n"
                    "  * `window.sketchLine(ctx, x1, y1, x2, y2, {color, width, jitter, passes, seed, alpha})` — hand-drawn variable-pressure line\n"
                    "  * `window.crayonPolygon(ctx, pts, color, {angle, gap, strokeWidth, tooth, outline, outlineColor, outlineWidth, seed})` — authentic wax-crayon / colored-pencil textured fill with paper-tooth dropout\n"
                    "  * `window.drawEditorialSubtitle(ctx, W, H, text, {dark, ink, scrimRgb, font, size, alpha})` — clean bottom safe-zone subtitle with feathered scrim (NO boxes!)\n"
                    "- Web fonts loaded: `'Patrick Hand'`, `'Caveat'`, `'Jost'`, `'Playfair Display'`, `'JetBrains Mono'`.\n\n"
                    "NON-NEGOTIABLE ART DIRECTION & CRAFT RULES (DIRECTOR.md §5–§11):\n"
                    "1. **MATCH THE ATTACHED OFFICIAL STYLE POSTER**: Study its exact physical medium (wax crayon tooth, oil impasto brushstrokes, "
                    "watercolor blooms, bold hand-drawn ink contours, lighting, color warmth, negative space). Pre-bake offscreen surface textures & stamps "
                    "ONCE at module init / size change so rendering at 24fps is both lush AND fast with ZERO random frame boil.\n"
                    "2. **4+ DEPTH LAYERS PER SCENE**: Every scene must compose: (a) rich textured backdrop/sky/atmosphere, (b) distant parallax horizon/architecture/hills, "
                    "(c) midground world props & storytelling environment, (d) expressive foreground hero character/subject occupying **35%–55% of frame height** "
                    "with smooth curved anatomy, cast ground shadows, layered clothing/details, and subtle ambient life (wind sway, water shimmer, drifting leaves/dust, breathing).\n"
                    "3. **BESPOKE SCENE PER BEAT + REAL CAMERA CHOREOGRAPHY**: Write distinct, story-specific compositions for EVERY beat in `window.BEATS` "
                    "(never repeat one static scene). Use at least 4 camera moves across the film (slow push-in, lateral parallax glide, rising reveal, intimate close-up) "
                    "and smooth medium-native transitions (zero blank frames).\n"
                    "4. **SUBTITLE SAFE-ZONE & ZERO OVERLAP**: Keep ALL hero characters, faces, and focal props inside the visual stage (`y` between `0.08*H` and `0.82*H`). "
                    "Reserve the bottom 15% (`y > 0.85*H`) strictly for subtitles, and ALWAYS render beat captions using `window.drawEditorialSubtitle(ctx, W, H, beat.caption, ...)` "
                    "matched to the style's palette and font — NEVER draw floating dark-bordered boxes over characters!\n"
                    "5. **STRICT DETERMINISM**: Pure function of `t` (0 to DUR). NEVER use Date.now(), Math.random(), setInterval, or requestAnimationFrame. "
                    "If `window.KIE_IMAGES.length > 0`, seamlessly frame them with `window.drawKieCard`.\n"
                    "6. Return ONLY valid JavaScript inside a single ```js ... ``` block."
                )
                demo_block = (
                    f"\nOFFICIAL STYLE DEMO TECHNIQUE EXCERPTS (study how this style builds texture, strokes & rigs; build a NEW original film):\n{demo_excerpt}\n"
                    if demo_excerpt
                    else ""
                )
                user_prompt = (
                    f"STYLE: {style_name} ({style_slug})\n"
                    f"CANVAS SIZE: {out_w}x{out_h} ({aspect_ratio}) · TOTAL DURATION: {duration_sec:.2f}s\n"
                    f"TITLE: {resolved_title}\n"
                    f"TIMED VOICEOVER BEATS ({len(timeline_data.get('beats') or [])} beats — sync every scene transition to these exact start/end times):\n{beats_summary}\n\n"
                    f"FULL OFFICIAL STYLE.md GUIDE:\n{style_md}\n"
                    f"{demo_block}\n"
                    "Study the attached official style poster image carefully. Now write the complete, high-craft `film.js` (450–850 lines) "
                    "implementing `window.render = function(t, ctx, W, H, DUR) { ... }`."
                )
                raw_js_resp = call_openai_compatible(
                    base_url=base_url,
                    api_key=api_key,
                    model_id=model_id,
                    max_tokens=24576,
                    temperature=0.4,
                    reporter=reporter,
                    phase_label="Hermes Film Coder",
                    image_data_url=ref_poster_data_url,
                    reasoning_effort="medium",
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
                    log_message=f"Hermes Agent authored full-craft {style_name} film.js ({len(candidate_js)} bytes, {len(candidate_js.splitlines())} lines).",
                )

            reporter.set_step("compose", "done", "Full-craft film.js ready")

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

            reporter.set_step("verify", "done", "Stills passed zero-error check")

            # STEP 5b: Official Lemo-Opuscar Side-by-Side Poster & 6-Frame Director Review (DIRECTOR.md §5, §10, §11)
            reporter.set_step("review", "in_progress", "Auditing 6-frame contact sheet vs. official style poster")
            reporter.push(
                status="building",
                progress=53,
                current_stage="Reviewing rendered frames against official Lemo-Opuscar poster",
                log_message="Running Lemo-Opuscar Director review: comparing 6 rendered frames side-by-side against official style poster...",
            )
            review_dir = project_dir / "out" / "review_stills"
            review_ts = [
                round(min(0.8, duration_sec * 0.08), 2),
                round(duration_sec * 0.20, 2),
                round(duration_sec * 0.40, 2),
                round(duration_sec * 0.60, 2),
                round(duration_sec * 0.80, 2),
                round(max(1.0, duration_sec - 1.0), 2),
            ]
            rc_rev, _ = run_cmd(
                [
                    "node",
                    "core/render/still.mjs",
                    str(project_dir),
                    *[str(x) for x in review_ts],
                    "--out",
                    str(review_dir),
                    "--prefix",
                    "rev_",
                    "--size",
                    size_flag,
                ],
                cwd=LEMO_HOME,
                timeout=300,
            )
            review_paths = [review_dir / f"rev_{x}.jpg" for x in review_ts]
            sheet_url, pixel_issues = build_contact_sheet_and_pixel_audit(
                review_paths,
                review_ts,
                ref_poster_path=ref_poster_path,
            )
            vision_issues: list[str] = []
            review_score: int | None = None

            if rc_rev == 0 and sheet_url and sanitize_api_key(api_key):
                try:
                    rev_raw = call_openai_compatible(
                        base_url=base_url,
                        api_key=api_key,
                        model_id=model_id,
                        max_tokens=2048,
                        temperature=0.2,
                        reporter=reporter,
                        phase_label="Hermes Visual Reviewer",
                        image_data_url=sheet_url,
                        reasoning_effort="low",
                        messages=[
                            {
                                "role": "system",
                                "content": (
                                    "You are a strict Lemo-Opuscar Art Director auditing a comparison sheet (DIRECTOR.md §5, §10, §11). "
                                    "The TOP banner shows the TARGET LEMO-OPUSCAR STYLE REFERENCE poster. Below it are 6 frames (OURS #1–#6) from our film.\n"
                                    "Grade strictly on:\n"
                                    "1. Style & Material Fidelity vs. the TOP reference poster (does it match the texture, brush/crayon/ink richness, palette, and artistic craft — or does it look like crude flat clip-art / geometric boxes?).\n"
                                    "2. Subtitle Placement & Legibility: AUTOMATICALLY FAIL (passed=false) if ANY subtitle overlaps a character, face, or focal prop, OR uses an ugly floating bordered box instead of a clean bottom safe-zone!\n"
                                    "3. Staging, Anatomy & Depth: hero subjects should fill 35–55% height, sit above y=0.82*H, have expressive curved forms, cast shadows, and 4+ depth layers.\n"
                                    "4. Scene Progression: distinct camera framing & story beats across #1–#6 with zero blank/broken frames.\n"
                                    'Return ONLY compact JSON: {"passed": boolean, "score": 1-10, "issues": [string]}. '
                                    "Set passed=false whenever score < 8 OR any real visual/overlap/craft flaw is visible."
                                ),
                            },
                            {
                                "role": "user",
                                "content": (
                                    f"STYLE: {style_name} ({style_slug}) · TITLE: {resolved_title} · SIZE: {size_flag}\n"
                                    f"STYLE.md EXCERPT:\n{style_md[:2200]}\n"
                                    f"AUTOMATED PIXEL CHECKS: {json.dumps(pixel_issues)}\n"
                                    "Compare OURS #1–#6 ruthlessly against the TOP target poster and return JSON."
                                ),
                            },
                        ],
                    )
                    rev_obj = extract_json_block(rev_raw)
                    review_score = int(rev_obj.get("score")) if rev_obj.get("score") is not None else None
                    raw_iss = rev_obj.get("issues") or []
                    needs_polish = (not bool(rev_obj.get("passed", True))) or (review_score is not None and review_score < 8)
                    if needs_polish:
                        vision_issues = [str(i).strip() for i in raw_iss if str(i).strip()][:6]
                        if not vision_issues:
                            vision_issues = [
                                f"Overall visual craft scored {review_score}/10 vs. target {style_name} poster — elevate texture, anatomy, layered depth, and clean bottom safe-zone subtitles."
                            ]
                    reporter.push(
                        log_level="success" if not vision_issues else "warn",
                        log_message=(
                            f"Visual Director review score: {review_score or '-'}/10 — "
                            + ("passed cinema-grade check!" if not vision_issues else f"found {len(vision_issues)} visual craft issue(s) to upgrade.")
                        ),
                    )
                except Exception as exc:
                    reporter.push(
                        log_message=f"Multimodal visual audit skipped ({str(exc)[:140]}); using automated pixel & motion check.",
                    )

            all_review_issues = pixel_issues + vision_issues
            if all_review_issues and sanitize_api_key(api_key) and (project_dir / "film.js").exists():
                reporter.push(
                    log_level="warn",
                    log_message=f"Applying visual-guided Lemo-Opuscar polish pass ({len(all_review_issues)} issue(s)): {'; '.join(all_review_issues)[:240]}",
                )
                prev_js = (project_dir / "film.js").read_text(encoding="utf-8")
                try:
                    polish_resp = call_openai_compatible(
                        base_url=base_url,
                        api_key=api_key,
                        model_id=model_id,
                        max_tokens=24576,
                        temperature=0.3,
                        reporter=reporter,
                        phase_label="Hermes Visual Polish",
                        image_data_url=sheet_url,
                        reasoning_effort="medium",
                        messages=[
                            {
                                "role": "system",
                                "content": (
                                    "You are the Lead Lemo-Opuscar Film Engineer performing a VISUAL-GUIDED DIRECTOR.md §11 overhaul/polish pass.\n"
                                    "Look closely at the attached comparison sheet: TOP is the official target style poster, BOTTOM is our current rendered frames (#1–#6).\n"
                                    "Fix EVERY listed visual, texture, anatomy, composition, and subtitle-overlap issue so OURS #1–#6 genuinely match the artistic quality, "
                                    "tactile material craft, and clean bottom safe-zone subtitles (`window.drawEditorialSubtitle`) of the target style!\n"
                                    "Keep `window.render = function(t, ctx, W, H, DUR)` 100% deterministic and syntactically valid. Return ONLY the complete upgraded JS inside ```js ... ```."
                                ),
                            },
                            {
                                "role": "user",
                                "content": (
                                    f"STYLE: {style_name} ({style_slug})\n"
                                    f"VISUAL ISSUES TO FIX:\n- " + "\n- ".join(all_review_issues) + "\n\n"
                                    "REMINDERS:\n"
                                    "- Move ALL hero characters/subjects cleanly above y=0.82*H and use `window.drawEditorialSubtitle(ctx, W, H, text, ...)` at the bottom safe strip (NO bordered boxes!).\n"
                                    "- Elevate surface textures (`createPaperCanvas`, `crayonPolygon`, `sketchLine`, multi-layer depth, expressive curves & shadows) to rival the TOP target poster.\n\n"
                                    f"CURRENT film.js:\n{prev_js[:45000]}"
                                ),
                            },
                        ],
                    )
                    polished_js = extract_code_block(polish_resp, "js")
                    if "render" in polished_js and ("function" in polished_js or "=>" in polished_js):
                        (project_dir / "film.js").write_text(polished_js, encoding="utf-8")
                        rc_p, out_p = verify_film_once()
                        if rc_p == 0:
                            reporter.push(
                                log_level="success",
                                log_message=f"Visual-guided polish pass verified cleanly ({len(polished_js)} bytes, {len(polished_js.splitlines())} lines)!",
                            )
                        else:
                            (project_dir / "film.js").write_text(prev_js, encoding="utf-8")
                            reporter.push(log_level="warn", log_message=f"Polish pass had a JS error ({out_p[-160:].strip()}); kept verified film.js.")
                except Exception as exc:
                    (project_dir / "film.js").write_text(prev_js, encoding="utf-8")
                    reporter.push(log_level="warn", log_message=f"Visual polish pass skipped ({str(exc)[:140]}); kept verified film.js.")

            review_summary = f"Score {review_score}/10 · Polished" if (review_score and all_review_issues) else (f"Score {review_score}/10" if review_score else "6-frame check passed")
            reporter.set_step("review", "done", review_summary)

            verified_js_text = (project_dir / "film.js").read_text(encoding="utf-8") if (project_dir / "film.js").exists() else ""
            if verified_js_text and len(verified_js_text) < 200000:
                reporter.push(
                    status="building",
                    progress=56,
                    current_stage="Reviewed & verified film.js checkpoint saved",
                    extra={
                        "checkpointStage": "film_verified",
                        "checkpointFilmJs": verified_js_text,
                    },
                )

        # Optional Kie.ai media generation — ONLY runs after Hermes planning, authoring, verification & visual review all succeeded!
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
                    timeout=180,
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

        # STEP 6: Mix Kokoro voiceover + auto-ducked soundtrack (or music-only / silent — chunked for 20-min safety!)
        audio_timeout = max(300, int(duration_sec))
        if voice_mode == "silent":
            audio_detail = "Creating silent audio track"
            audio_stage = "Preparing silent audio track"
            audio_log = "Creating silent track for Visual Only mode..."
        elif voice_clips_count > 0:
            audio_detail = f"Mixing {voice_clips_count} voice clips + ducked soundtrack"
            audio_stage = "Mixing Kokoro voiceover & ducked soundtrack"
            audio_log = f"Running mix.py to blend {voice_clips_count} Kokoro-82M voice clips over auto-ducked soundtrack..."
        else:
            audio_detail = "Generating synchronized procedural soundtrack"
            audio_stage = "Synthesizing soundtrack & beat cues"
            audio_log = "Running mix.py to synthesize instrumental soundtrack synchronized to timeline..."

        reporter.set_step("audio", "in_progress", audio_detail)
        reporter.push(
            status="rendering",
            progress=62,
            current_stage=audio_stage,
            log_message=audio_log,
        )
        if voice_mode == "silent":
            (project_dir / "out").mkdir(parents=True, exist_ok=True)
            rc_a, out_a = run_cmd(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", str(duration_sec), str(project_dir / "out/mix.wav")],
                cwd=LEMO_HOME,
                timeout=audio_timeout,
            )
        else:
            rc_a, out_a = run_cmd([str(LEMO_HOME / ".venv/bin/python"), str(project_dir / "mix.py")], cwd=LEMO_HOME, timeout=audio_timeout)
        if rc_a != 0:
            raise RuntimeError(f"Audio synthesis failed: {out_a[-300:]}")
        audio_done_detail = (
            "Silent track ready"
            if voice_mode == "silent"
            else (f"Voiceover ({voice_clips_count} clips) + ducked mix ready" if voice_clips_count > 0 else "Instrumental mix.wav ready")
        )
        reporter.set_step("audio", "done", audio_done_detail)

        # STEP 7: Render full frame sequence + Compact Web MP4 mastering (-14 LUFS, grain off, CRF 23, 128k AAC)
        total_frames = max(1, int(round(duration_sec * fps)))
        render_timeout = max(1800, min(10800, int(duration_sec * 8)))
        mux_timeout = max(900, min(3600, int(duration_sec * 2)))
        reporter.set_step("render", "in_progress", f"Rendering {size_flag} @ {fps}fps ({total_frames} frames)")
        reporter.push(
            status="rendering",
            progress=68,
            current_stage=f"Capturing {total_frames} frames ({size_flag} @ {fps}fps)",
            log_message=f"Starting Lemo-Opuscar 4-worker headless Chromium capture ({duration_sec:.1f}s · {total_frames} frames @ {fps}fps, {size_flag})...",
        )

        video_raw = project_dir / "out" / "video.mp4"
        rc_v, out_v = run_cmd_with_heartbeat(
            [
                "node",
                "core/render/video.mjs",
                str(project_dir),
                "--fps",
                str(fps),
                "--size",
                size_flag,
                "--workers",
                "4",
                "--out",
                str(video_raw),
            ],
            cwd=LEMO_HOME,
            timeout=render_timeout,
            reporter=reporter,
            total_frames=total_frames,
            start_pct=68,
            end_pct=83,
        )
        if rc_v != 0 or not video_raw.exists():
            raise RuntimeError(f"Lemo-Opuscar video.mjs failed: {out_v[-500:]}")

        reporter.push(
            status="rendering",
            progress=84,
            current_stage="Mastering audio (-14 LUFS) & encoding Compact Web MP4",
            log_message="Frame capture finished! Mastering audio (-14 LUFS) and encoding Compact Web MP4 (grain off, H.264 CRF 23, 128k AAC)...",
        )

        final_mp4 = project_dir / f"{safe_slug}.mp4"
        master_and_mux_compact_mp4(
            video_raw=video_raw,
            mix_wav=project_dir / "out" / "mix.wav",
            final_mp4=final_mp4,
            fps=fps,
            timeout=mux_timeout,
            reporter=reporter,
            silent_audio=(voice_mode == "silent"),
        )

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
        reporter.set_step("render", "done", f"Rendered {size_mb:.2f} MB Compact MP4")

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
