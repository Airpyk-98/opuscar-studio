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


def call_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model_id: str,
    messages: list[dict[str, str]],
    max_tokens: int = 4096,
    temperature: float = 0.45,
) -> str:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    models_to_try = [model_id]
    # Automatic contingency if NVIDIA NIM retired/renamed a DeepSeek slug
    if "integrate.api.nvidia.com" in url:
        nvidia_live_fallbacks = [
            "nvidia/deepseek-v4.1-flash",
            "deepseek-ai/deepseek-v4.1-flash",
            "moonshotai/kimi-k3.1-pro",
            "qwen/qwen4-35b-a3b",
            "z-ai/glm-5.3-flash",
            "nvidia/nemotron-3-ultra-550b-a55b",
            "minimaxai/minimax-m3.1-flash",
        ]
        for fb in nvidia_live_fallbacks:
            if fb not in models_to_try:
                models_to_try.append(fb)

    last_err = None
    for candidate_model in models_to_try:
        for attempt in range(2):
            try:
                r = requests.post(
                    url,
                    headers=headers,
                    json={
                        "model": candidate_model,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    },
                    timeout=120,
                )
                if r.status_code in (404, 422):
                    last_err = f"Model {candidate_model} HTTP {r.status_code}: {r.text[:200]}"
                    break
                if r.status_code in (429, 500, 502, 503, 504):
                    last_err = f"HTTP {r.status_code}: {r.text[:200]}"
                    time.sleep(3 * (attempt + 1))
                    continue
                r.raise_for_status()
                data = r.json()
                content = data["choices"][0]["message"]["content"]
                if content:
                    return content.strip()
            except Exception as exc:
                last_err = str(exc)
                time.sleep(2 * (attempt + 1))

    raise RuntimeError(f"LLM request failed across models {models_to_try}: {last_err}")


def extract_json_block(text: str) -> dict[str, Any]:
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    raw = m.group(1) if m else text
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(raw[start : end + 1])
    raise ValueError("No valid JSON object found in model output")


def extract_code_block(text: str, lang: str = "html") -> str:
    m = re.search(rf"```(?:{lang})?\s*(.*?)\s*```", text, flags=re.S | re.I)
    if m:
        return m.group(1).strip()
    if "<!doctype" in text.lower() or "<html" in text.lower():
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
) -> list[str]:
    if not kie_api_key or not prompts:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    saved_rel: list[str] = []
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
                return saved_rel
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
                    reporter.push(log_level="success", log_message=f"Saved Kie.ai asset {fname}")
        except Exception as exc:
            reporter.push(log_level="warn", log_message=f"Kie.ai asset {idx} skipped ({exc}); continuing with procedural artwork.")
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

        # STEP 3: Plan Title & Script (Hermes Agent Phase 1)
        reporter.set_step("script", "in_progress", f"Mode: {mode} · Model: {model_id}")
        reporter.push(
            status="planning",
            progress=24,
            current_stage="Planning title, script & scene beats",
            log_message=f"Hermes Agent starting creative planning in '{mode}' mode using {model_id}",
        )

        resolved_title = input_title
        resolved_script = input_script
        kie_prompts: list[str] = []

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

            try:
                plan_raw = call_openai_compatible(
                    base_url=base_url,
                    api_key=api_key,
                    model_id=model_id,
                    max_tokens=1600,
                    temperature=0.6,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are the Hermes Film Director Agent for the Lemo-Opuscar code-film engine. "
                                "Return ONLY valid JSON with keys: "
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
                reporter.push(
                    log_level="success",
                    log_message=f"Hermes Agent generated script ({len(resolved_script.split())} words) for \"{resolved_title}\"",
                    extra={"resolvedTitle": resolved_title, "resolvedScript": resolved_script},
                )
            except Exception as exc:
                reporter.push(
                    log_level="warn",
                    log_message=f"LLM planning encountered an error ({exc}); engaging deterministic script planner contingency.",
                )

        if not resolved_title:
            resolved_title = input_prompt[:80] if input_prompt else f"{style_name} Short Film"
        if not resolved_script:
            resolved_script = (
                f"{resolved_title}. Look closely at how small forces shape the world around us. "
                f"Step by step, separate pieces align into a single unmistakable pattern. "
                f"When every detail moves in rhythm, complexity turns into clarity."
            )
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
            extra={"resolvedTitle": resolved_title, "resolvedScript": resolved_script},
        )

        # Prepare project folder inside Lemo-Opuscar
        safe_slug = re.sub(r"[^a-z0-9]+", "-", resolved_title.lower()).strip("-")[:42] or "opuscar-film"
        project_dir = LEMO_HOME / "films" / f"job-{job_id[:12]}"
        if project_dir.exists():
            shutil.rmtree(project_dir)
        project_dir.mkdir(parents=True, exist_ok=True)

        # Optional Kie.ai image asset generation
        kie_assets: list[str] = []
        if kie_enabled:
            kie_assets = generate_kie_images(
                kie_api_key=kie_api_key,
                kie_model=kie_model,
                prompts=kie_prompts,
                aspect_ratio=aspect_ratio,
                out_dir=project_dir / "assets",
                reporter=reporter,
            )

        # STEP 4: Author Lemo-Opuscar Film Code (Hermes Agent Phase 2 + Contingency)
        reporter.set_step("compose", "in_progress", f"Authoring {style_name} HTML5 render(t) film")
        reporter.push(
            status="building",
            progress=44,
            current_stage=f"Hermes Agent authoring {style_name} film code",
            log_message="Writing deterministic window.render(t) composition & synchronized audio mixer...",
        )

        # Always scaffold deterministic fallback first (also provides mix.py and timeline.json!)
        write_fallback_film(
            project_dir=project_dir,
            title=resolved_title,
            script=resolved_script,
            style_slug=style_slug,
            style_name=style_name,
            duration_sec=duration_sec,
            kie_images=kie_assets,
        )
        fallback_html = (project_dir / "index.html").read_text(encoding="utf-8")

        agent_authored_ok = False
        if api_key:
            try:
                system_prompt = (
                    "You are the Hermes Autonomous Code-Film Engineer executing the Lemo-Opuscar skill. "
                    "Generate a SINGLE self-contained HTML5 file (`index.html`) that renders a cinematic, motion-designed "
                    "Canvas 2D animation matching the exact Lemo-Opuscar STYLE.md specification provided. "
                    "MANDATORY TECHNICAL CONTRACT:\n"
                    f"1. Set `window.DUR = {duration_sec:.2f};` and `window.READY = true;` once initialized.\n"
                    "2. Define `window.render = function(t) { ... };` which deterministically draws the ENTIRE frame at time `t` seconds onto a full-viewport `<canvas>` sized to `window.innerWidth` x `window.innerHeight`.\n"
                    "3. NEVER use Date.now(), Math.random() unseeded, setInterval, or requestAnimationFrame for scene state—every visual position/opacity/animation MUST be a pure function of `t`.\n"
                    "4. Do NOT reference any external CDN scripts, external fonts, or missing local files (draw everything procedurally in Canvas 2D with clean system sans/serif/mono fonts).\n"
                    "5. Show the title cleanly in the opening, animate rich style-accurate bespoke illustrations/diagrams/characters throughout the body synchronized to the script captions at the bottom, and end cleanly.\n"
                    "6. Return ONLY the complete HTML document inside a single ```html ... ``` code block."
                )
                user_prompt = (
                    f"STYLE NAME: {style_name} ({style_slug})\n"
                    f"RESOLUTION: {out_w}x{out_h} ({aspect_ratio})\n"
                    f"DURATION: {duration_sec:.1f} seconds\n"
                    f"TITLE: {resolved_title}\n"
                    f"SCRIPT:\n{resolved_script}\n\n"
                    f"STYLE GUIDE EXCERPT:\n{style_md[:3800]}\n\n"
                    "Write the complete, bug-free, museum-grade self-contained `index.html` now."
                )
                raw_html_resp = call_openai_compatible(
                    base_url=base_url,
                    api_key=api_key,
                    model_id=model_id,
                    max_tokens=7500,
                    temperature=0.35,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                )
                candidate_html = extract_code_block(raw_html_resp, "html")
                if (
                    "<canvas" in candidate_html.lower()
                    and "window.render" in candidate_html
                    and "window.dur" in candidate_html.lower()
                    and "window.ready" in candidate_html.lower()
                ):
                    (project_dir / "index.html").write_text(candidate_html, encoding="utf-8")
                    agent_authored_ok = True
                    reporter.push(
                        log_level="success",
                        log_message=f"Hermes Agent authored custom {style_name} index.html ({len(candidate_html)} bytes).",
                    )
                else:
                    reporter.push(
                        log_level="warn",
                        log_message="Model output missed required Lemo-Opuscar hooks; using verified style-aware studio engine.",
                    )
            except Exception as exc:
                reporter.push(
                    log_level="warn",
                    log_message=f"LLM film authoring failed ({exc}); seamlessly using verified style-aware studio engine.",
                )

        reporter.set_step("compose", "done", "Custom AI film code ready" if agent_authored_ok else "Studio style engine ready")

        # STEP 5: Verify style frames with Lemo-Opuscar still.mjs (with auto-repair contingency!)
        reporter.set_step("verify", "in_progress", "Capturing verification stills in headless Chromium")
        reporter.push(
            status="building",
            progress=54,
            current_stage="Verifying rendered stills & checking for page errors",
            log_message=f"Running Lemo-Opuscar still.mjs check at {size_flag}...",
        )

        mid_t = round(duration_sec * 0.45, 2)
        end_t = round(max(1.0, duration_sec - 1.0), 2)
        rc, still_out = run_cmd(
            ["node", "core/render/still.mjs", str(project_dir), "0.8", str(mid_t), str(end_t), "--size", size_flag],
            cwd=LEMO_HOME,
            timeout=180,
        )
        if rc != 0:
            reporter.push(
                log_level="warn",
                log_message=f"Initial still verification failed ({still_out[-260:].strip()}). Activating deterministic fallback composition...",
            )
            (project_dir / "index.html").write_text(fallback_html, encoding="utf-8")
            rc2, still_out2 = run_cmd(
                ["node", "core/render/still.mjs", str(project_dir), "0.8", str(mid_t), str(end_t), "--size", size_flag],
                cwd=LEMO_HOME,
                timeout=180,
            )
            if rc2 != 0:
                raise RuntimeError(f"Still verification failed even on fallback: {still_out2[-400:]}")
            reporter.push(log_level="success", log_message="Fallback composition verified with zero page errors!")
        else:
            reporter.push(log_level="success", log_message="All verification stills passed cleanly with zero page errors.")

        # Locate poster image generated by still.mjs
        poster_path = None
        for cand in sorted(project_dir.rglob("*.jpg")) + sorted(project_dir.rglob("*.png")):
            if "out" in str(cand) or "still" in str(cand):
                poster_path = cand
                break
        reporter.set_step("verify", "done", "Stills passed zero-error check")

        # STEP 6: Synthesize audio soundtrack
        reporter.set_step("audio", "in_progress", "Generating synchronized procedural soundtrack")
        reporter.push(
            status="rendering",
            progress=62,
            current_stage="Synthesizing soundtrack & beat cues",
            log_message="Running mix.py to synthesize soundtrack synchronized to timeline...",
        )
        rc_a, out_a = run_cmd([str(LEMO_HOME / ".venv/bin/python"), str(project_dir / "mix.py")], cwd=LEMO_HOME, timeout=180)
        if rc_a != 0:
            raise RuntimeError(f"Audio synthesis failed: {out_a[-300:]}")
        reporter.set_step("audio", "done", "mix.wav ready")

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
