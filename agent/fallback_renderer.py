#!/usr/bin/env python3
"""
Style-aware deterministic Lemo-Opuscar Canvas 2D + procedural audio generator.
Used both as a rock-solid contingency fallback when an external LLM fails or times out,
and as a reference scaffold that adheres strictly to Lemo-Opuscar's window.DUR / window.render(t) / window.READY contract.
"""

import json
import math
import os
import re
from pathlib import Path

STYLE_THEMES = {
    "stick-explainer": {"bg": "#F3F0EA", "ink": "#24242C", "mute": "#858075", "accent": "#EB4A2A", "card": "#E7E2D8", "motif": "stick"},
    "whiteboard": {"bg": "#FAF9F6", "ink": "#1C2430", "mute": "#6E7785", "accent": "#007AFF", "card": "#EFECE6", "motif": "sketch"},
    "chalkboard": {"bg": "#1F2E28", "ink": "#F4F1E8", "mute": "#A8B8AE", "accent": "#F4C44E", "card": "#273A32", "motif": "sketch"},
    "sketchnote": {"bg": "#FBF8F1", "ink": "#22201E", "mute": "#78726B", "accent": "#D94F30", "card": "#F0EAE0", "motif": "sketch"},
    "ipad-sketch": {"bg": "#F7F6F2", "ink": "#1D1D1F", "mute": "#6E6E73", "accent": "#0A84FF", "card": "#ECEAE4", "motif": "sketch"},
    "marker-paper": {"bg": "#F9F7F0", "ink": "#1A1A1D", "mute": "#706D66", "accent": "#FF3B30", "card": "#ECE8DC", "motif": "sketch"},
    "blueprint": {"bg": "#0F3460", "ink": "#EEF6FF", "mute": "#93B8E8", "accent": "#5AC8FA", "card": "#164275", "motif": "blueprint"},
    "teardown": {"bg": "#F4F5F7", "ink": "#111827", "mute": "#6B7280", "accent": "#FF5722", "card": "#E5E7EB", "motif": "blueprint"},
    "circuit-board": {"bg": "#0B2418", "ink": "#E6F4EA", "mute": "#7EC49B", "accent": "#F6C945", "card": "#123524", "motif": "blueprint"},
    "impasto": {"bg": "#2B211B", "ink": "#FBF5E9", "mute": "#D4C2A8", "accent": "#E8843C", "card": "#3B2D25", "motif": "painterly"},
    "watercolor": {"bg": "#F7F4EC", "ink": "#2A3038", "mute": "#747D88", "accent": "#3B82A6", "card": "#EAE4D7", "motif": "painterly"},
    "ukiyoe": {"bg": "#F0E6D2", "ink": "#1F2433", "mute": "#6B6559", "accent": "#C83E2B", "card": "#E4D7BE", "motif": "painterly"},
    "crayon-book": {"bg": "#FDF7E7", "ink": "#2B2623", "mute": "#7F7468", "accent": "#E85D4A", "card": "#F5EAD2", "motif": "stick"},
    "satellite-briefing": {"bg": "#0C121B", "ink": "#F0F4F8", "mute": "#8899AC", "accent": "#38BDF8", "card": "#16202E", "motif": "hud"},
    "hologram-hud": {"bg": "#071018", "ink": "#E0F7FA", "mute": "#6EC6D6", "accent": "#00E5FF", "card": "#0D1E2C", "motif": "hud"},
    "dark-keynote": {"bg": "#0B0C0F", "ink": "#F5F5F7", "mute": "#86868B", "accent": "#2997FF", "card": "#16181E", "motif": "minimal"},
    "swiss-motion": {"bg": "#F4F1EA", "ink": "#111111", "mute": "#666666", "accent": "#E1251B", "card": "#E5E0D5", "motif": "minimal"},
    "ascii-crt": {"bg": "#08120B", "ink": "#7CFFA8", "mute": "#3E9960", "accent": "#B8FFD0", "card": "#0F2215", "motif": "hud"},
    "risograph": {"bg": "#F6F0E4", "ink": "#1E2A4A", "mute": "#6E758C", "accent": "#F04E42", "card": "#EBE2D1", "motif": "painterly"},
    "dataviz": {"bg": "#F7F7F5", "ink": "#171717", "mute": "#737373", "accent": "#2563EB", "card": "#E8E8E4", "motif": "minimal"},
}


def pick_theme(style_slug: str) -> dict:
    if style_slug in STYLE_THEMES:
        return STYLE_THEMES[style_slug]
    slug = (style_slug or "").lower()
    if any(k in slug for k in ("dark", "noir", "neon", "crt", "hud", "xray", "radar", "thermal", "backrooms", "silent")):
        return {"bg": "#0E1117", "ink": "#F3F4F6", "mute": "#9CA3AF", "accent": "#38BDF8", "card": "#1A202C", "motif": "hud"}
    if any(k in slug for k in ("blue", "diagram", "mechanism", "manual", "plotter", "assembly", "iso", "circuit")):
        return {"bg": "#112D4E", "ink": "#F9F7F7", "mute": "#A8C5E8", "accent": "#5AC8FA", "card": "#1B3F6B", "motif": "blueprint"}
    if any(k in slug for k in ("paint", "ink", "water", "crayon", "woodcut", "engraving", "glass", "paper", "poster", "pop")):
        return {"bg": "#F6F1E7", "ink": "#23211E", "mute": "#7A746B", "accent": "#D94E34", "card": "#EAE2D3", "motif": "painterly"}
    return {"bg": "#F3F0EA", "ink": "#24242C", "mute": "#8A857B", "accent": "#EB4A2A", "card": "#E5E0D5", "motif": "stick"}


def split_script_to_beats(title: str, script: str, duration_sec: float) -> list[dict]:
    clean = re.sub(r"\s+", " ", (script or "").strip())
    if not clean:
        clean = f"{title}. Every great idea begins with a single spark. Watch how each piece connects into a clear story. From concept to motion, engineered frame by frame."
    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    if len(raw_sentences) < 3:
        parts = [p.strip() for p in re.split(r"[,;—–]+", clean) if p.strip()]
        if len(parts) >= 3:
            raw_sentences = parts
    # Scale beats smoothly from short clips up to 20-minute (1200s) productions (~5–10s per beat)
    max_beats = max(3, min(240, int(duration_sec / 5.0)))
    if len(raw_sentences) > max_beats:
        chunk_size = math.ceil(len(raw_sentences) / max_beats)
        merged = []
        for i in range(0, len(raw_sentences), chunk_size):
            merged.append(" ".join(raw_sentences[i : i + chunk_size]))
        raw_sentences = merged

    total_words = sum(max(3, len(s.split())) for s in raw_sentences)
    intro_dur = min(3.2, max(1.8, duration_sec * 0.14))
    outro_dur = min(2.8, max(1.6, duration_sec * 0.12))
    body_dur = max(3.0, duration_sec - intro_dur - outro_dur)

    beats = [
        {
            "index": 0,
            "kind": "title",
            "start": 0.0,
            "end": round(intro_dur, 2),
            "headline": title,
            "caption": "An Opuscar Studio Production",
            "metric": "",
        }
    ]
    cursor = intro_dur
    for idx, sent in enumerate(raw_sentences, start=1):
        weight = max(3, len(sent.split())) / total_words
        seg_dur = body_dur * weight
        nums = re.findall(r"\b\d+(?:[.,]\d+)?%?\b", sent)
        words = sent.split()
        headline = " ".join(words[:6]) + ("…" if len(words) > 6 else "")
        beats.append(
            {
                "index": idx,
                "kind": "scene",
                "start": round(cursor, 2),
                "end": round(cursor + seg_dur, 2),
                "headline": headline,
                "caption": sent,
                "metric": nums[0] if nums else f"0{idx}" if idx < 10 else str(idx),
            }
        )
        cursor += seg_dur

    beats.append(
        {
            "index": len(beats),
            "kind": "outro",
            "start": round(cursor, 2),
            "end": round(duration_sec, 2),
            "headline": title,
            "caption": "Crafted in code · Lemo-Opuscar",
            "metric": "100%",
        }
    )
    return beats


def write_fallback_film(
    project_dir: Path,
    title: str,
    script: str,
    style_slug: str,
    style_name: str,
    duration_sec: float,
    kie_images: list[str] | None = None,
) -> dict:
    project_dir.mkdir(parents=True, exist_ok=True)
    theme = pick_theme(style_slug)
    beats = split_script_to_beats(title, script, duration_sec)
    kie_images = kie_images or []

    timeline = {
        "title": title,
        "styleSlug": style_slug,
        "styleName": style_name,
        "duration": float(duration_sec),
        "theme": theme,
        "beats": beats,
        "kieImages": kie_images,
    }
    (project_dir / "timeline.json").write_text(json.dumps(timeline, indent=2), encoding="utf-8")

    timeline_json = json.dumps(timeline)
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: 100%; height: 100%; overflow: hidden; background: {theme['bg']}; }}
  canvas {{ display: block; width: 100vw; height: 100vh; }}
</style>
</head>
<body>
<canvas id="stage"></canvas>
<script>
const DATA = {timeline_json};
const canvas = document.getElementById('stage');
const ctx = canvas.getContext('2d');
const loadedImgs = [];

function mulberry32(a) {{
  return function() {{
    let t = a += 0x6D2B79F5;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }};
}}

function clamp(v, lo, hi) {{ return Math.max(lo, Math.min(hi, v)); }}
function easeOutCubic(x) {{ return 1 - Math.pow(1 - clamp(x, 0, 1), 3); }}
function easeInOutQuad(x) {{ x = clamp(x, 0, 1); return x < 0.5 ? 2*x*x : 1 - Math.pow(-2*x+2, 2)/2; }}

function wrapText(ctx, text, maxWidth) {{
  const words = (text || '').split(/\\s+/).filter(Boolean);
  const lines = [];
  let line = '';
  for (const w of words) {{
    const test = line ? line + ' ' + w : w;
    if (ctx.measureText(test).width > maxWidth && line) {{
      lines.push(line);
      line = w;
    }} else {{
      line = test;
    }}
  }}
  if (line) lines.push(line);
  return lines;
}}

function drawStickFigure(ctx, x, y, h, phase, color, accent, pose) {{
  ctx.save();
  ctx.translate(x, y);
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = Math.max(2.5, h * 0.036);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';

  const sway = Math.sin(phase) * h * 0.03;
  const bob = Math.abs(Math.sin(phase * 1.4)) * h * 0.025;
  const headR = h * 0.135;
  const neckY = -h * 0.72 - bob;
  const hipY = -h * 0.36 - bob * 0.5;

  // Head
  ctx.beginPath();
  ctx.arc(sway * 0.7, neckY - headR, headR, 0, Math.PI * 2);
  ctx.stroke();

  // Expressive eyes
  ctx.beginPath();
  ctx.arc(sway * 0.7 + headR * 0.25, neckY - headR - headR * 0.08, Math.max(1.8, headR * 0.12), 0, Math.PI * 2);
  ctx.fill();

  // Curved spine
  ctx.beginPath();
  ctx.moveTo(sway * 0.5, neckY);
  ctx.quadraticCurveTo(sway * 0.85, (neckY + hipY) * 0.5, 0, hipY);
  ctx.stroke();

  // Legs (curved, never polyline)
  const stride = Math.sin(phase * 1.4) * h * 0.12;
  ctx.beginPath();
  ctx.moveTo(0, hipY);
  ctx.quadraticCurveTo(-h * 0.09 + stride * 0.4, hipY * 0.5, -h * 0.11 + stride, 0);
  ctx.moveTo(0, hipY);
  ctx.quadraticCurveTo(h * 0.09 - stride * 0.4, hipY * 0.5, h * 0.11 - stride, 0);
  ctx.stroke();

  // Arms (pose-driven)
  const shY = neckY + h * 0.07;
  const lift = pose === 'reach' ? -h * 0.24 : (pose === 'celebrate' ? -h * 0.3 : h * 0.06);
  ctx.beginPath();
  ctx.moveTo(sway * 0.4, shY);
  ctx.quadraticCurveTo(-h * 0.18, shY + h * 0.08, -h * 0.25, shY + lift * 0.6 + Math.sin(phase) * h * 0.04);
  ctx.moveTo(sway * 0.4, shY);
  ctx.quadraticCurveTo(h * 0.2, shY - h * 0.04, h * 0.3, shY + lift + Math.cos(phase) * h * 0.05);
  ctx.stroke();

  // Accent spark near raised hand
  if (pose === 'reach' || pose === 'celebrate') {{
    ctx.fillStyle = accent;
    ctx.beginPath();
    ctx.arc(h * 0.34, shY + lift - h * 0.03, headR * 0.42, 0, Math.PI * 2);
    ctx.fill();
  }}
  ctx.restore();
}}

function drawMotif(ctx, W, H, t, beat, localT, beatDur, theme) {{
  const cx = W * 0.68;
  const cy = H * 0.46;
  const unit = Math.min(W, H);
  const enter = easeOutCubic(localT / 0.55);

  if (loadedImgs.length > 0 && beat.index > 0) {{
    const img = loadedImgs[(beat.index - 1) % loadedImgs.length];
    if (img && img.complete && img.naturalWidth > 0) {{
      ctx.save();
      const boxW = W * 0.38;
      const boxH = H * 0.54;
      const bx = W * 0.54;
      const by = H * 0.16;
      const r = 24;
      ctx.beginPath();
      ctx.roundRect(bx, by, boxW, boxH, r);
      ctx.clip();
      const scale = Math.max(boxW / img.naturalWidth, boxH / img.naturalHeight) * (1 + localT * 0.02);
      const iw = img.naturalWidth * scale;
      const ih = img.naturalHeight * scale;
      ctx.globalAlpha = enter;
      ctx.drawImage(img, bx + (boxW - iw) / 2, by + (boxH - ih) / 2, iw, ih);
      ctx.restore();
      return;
    }}
  }}

  if (theme.motif === 'stick') {{
    const groundY = H * 0.69;
    ctx.save();
    ctx.strokeStyle = theme.mute;
    ctx.lineWidth = 2;
    ctx.globalAlpha = 0.45 * enter;
    ctx.beginPath();
    ctx.moveTo(W * 0.48, groundY);
    ctx.lineTo(W * 0.92, groundY);
    ctx.stroke();

    // Animated node chain
    const count = 4;
    for (let i = 0; i < count; i++) {{
      const fx = W * (0.54 + i * 0.11);
      const pop = easeOutCubic((localT - i * 0.1) / 0.45);
      if (pop <= 0) continue;
      const active = (localT / Math.max(0.5, beatDur)) * count > i;
      const figH = unit * 0.24 * pop;
      drawStickFigure(
        ctx,
        fx,
        groundY,
        figH,
        t * 2.6 + i * 1.1,
        active ? theme.ink : theme.mute,
        theme.accent,
        i === count - 1 ? 'celebrate' : (active ? 'reach' : 'idle')
      );
      ctx.fillStyle = active ? theme.accent : theme.card;
      ctx.beginPath();
      ctx.arc(fx, groundY, 6, 0, Math.PI * 2);
      ctx.fill();
    }}
    ctx.restore();
  }} else if (theme.motif === 'blueprint') {{
    ctx.save();
    ctx.strokeStyle = theme.mute;
    ctx.globalAlpha = 0.2;
    ctx.lineWidth = 1;
    const step = Math.max(36, Math.round(unit * 0.055));
    for (let gx = W * 0.48; gx < W * 0.94; gx += step) {{
      ctx.beginPath(); ctx.moveTo(gx, H * 0.14); ctx.lineTo(gx, H * 0.74); ctx.stroke();
    }}
    for (let gy = H * 0.14; gy < H * 0.74; gy += step) {{
      ctx.beginPath(); ctx.moveTo(W * 0.48, gy); ctx.lineTo(W * 0.94, gy); ctx.stroke();
    }}
    ctx.globalAlpha = enter;
    for (let ring = 1; ring <= 3; ring++) {{
      ctx.strokeStyle = ring === 2 ? theme.accent : theme.ink;
      ctx.lineWidth = ring === 2 ? 3 : 1.8;
      ctx.beginPath();
      ctx.arc(cx, cy, unit * 0.075 * ring * enter, t * (ring % 2 ? 0.6 : -0.45), t * (ring % 2 ? 0.6 : -0.45) + Math.PI * 1.45);
      ctx.stroke();
    }}
    ctx.restore();
  }} else {{
    // Painterly / HUD / Minimal kinetic geometric focal composition
    ctx.save();
    ctx.globalAlpha = enter;
    const rings = 5;
    for (let i = 0; i < rings; i++) {{
      const rad = unit * (0.06 + i * 0.048) * (0.94 + 0.06 * Math.sin(t * 1.6 + i));
      ctx.strokeStyle = i === 1 ? theme.accent : theme.mute;
      ctx.lineWidth = i === 1 ? 4 : 1.5;
      ctx.beginPath();
      ctx.arc(cx, cy, rad, 0, Math.PI * 2);
      ctx.stroke();
    }}
    const bars = 7;
    const barW = unit * 0.028;
    const startX = cx - (bars * barW * 1.6) / 2;
    for (let b = 0; b < bars; b++) {{
      const hFrac = 0.25 + 0.65 * Math.abs(Math.sin(t * 1.3 + b * 0.7 + beat.index));
      const bh = unit * 0.2 * hFrac * enter;
      ctx.fillStyle = b === (beat.index % bars) ? theme.accent : theme.ink;
      ctx.beginPath();
      ctx.roundRect(startX + b * barW * 1.6, cy + unit * 0.12 - bh, barW, bh, barW * 0.45);
      ctx.fill();
    }}
    ctx.restore();
  }}
}}

window.DUR = DATA.duration;
window.EV = DATA.beats.map(b => ({{ t: b.start, type: b.kind === 'title' ? 'whoosh' : 'beat' }}));

window.render = function(t) {{
  const W = window.innerWidth || 1920;
  const H = window.innerHeight || 1080;
  const dpr = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {{
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
  }}
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const theme = DATA.theme;
  const portrait = H > W;
  const unit = Math.min(W, H);
  const padX = portrait ? W * 0.08 : W * 0.068;

  // Paper / stage background
  ctx.fillStyle = theme.bg;
  ctx.fillRect(0, 0, W, H);

  // Subtle deterministic paper texture dots
  const rng = mulberry32(42);
  ctx.fillStyle = theme.mute;
  ctx.globalAlpha = 0.06;
  for (let i = 0; i < 65; i++) {{
    ctx.fillRect(rng() * W, rng() * H, 2, 2);
  }}
  ctx.globalAlpha = 1;

  // Locate active beat
  let beat = DATA.beats[DATA.beats.length - 1];
  for (const b of DATA.beats) {{
    if (t >= b.start && t < b.end) {{ beat = b; break; }}
  }}
  const localT = Math.max(0, t - beat.start);
  const beatDur = Math.max(0.5, beat.end - beat.start);
  const enter = easeOutCubic(localT / 0.42);
  const exit = beat.end - t < 0.25 ? clamp((beat.end - t) / 0.25, 0, 1) : 1;
  const vis = enter * exit;

  // Top progress rail + style tag
  ctx.fillStyle = theme.card;
  ctx.fillRect(padX, H * 0.055, W - padX * 2, 4);
  ctx.fillStyle = theme.accent;
  ctx.fillRect(padX, H * 0.055, (W - padX * 2) * clamp(t / DATA.duration, 0, 1), 4);

  ctx.font = `600 ${{Math.round(unit * 0.019)}}px -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", sans-serif`;
  ctx.fillStyle = theme.mute;
  ctx.fillText(DATA.styleName.toUpperCase(), padX, H * 0.055 - 12);
  const timeStr = `${{t.toFixed(1)}}s / ${{DATA.duration.toFixed(0)}}s`;
  ctx.fillText(timeStr, W - padX - ctx.measureText(timeStr).width, H * 0.055 - 12);

  if (beat.kind === 'title' || beat.kind === 'outro') {{
    ctx.save();
    ctx.globalAlpha = vis;
    const slideY = (1 - enter) * 26;
    ctx.fillStyle = theme.accent;
    ctx.fillRect(padX, H * 0.34 + slideY, unit * 0.065, 6);

    const titleSize = Math.round(unit * (portrait ? 0.072 : 0.068));
    ctx.font = `700 ${{titleSize}}px -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", sans-serif`;
    ctx.fillStyle = theme.ink;
    const tLines = wrapText(ctx, beat.headline, W - padX * 2);
    tLines.slice(0, 4).forEach((ln, i) => {{
      ctx.fillText(ln, padX, H * 0.42 + slideY + i * titleSize * 1.14);
    }});

    const subSize = Math.round(unit * 0.028);
    ctx.font = `500 ${{subSize}}px -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif`;
    ctx.fillStyle = theme.mute;
    ctx.fillText(beat.caption, padX, H * 0.42 + slideY + tLines.slice(0, 4).length * titleSize * 1.14 + subSize * 1.2);
    ctx.restore();
  }} else {{
    // Visual stage right (or upper-right on portrait)
    if (!portrait) {{
      drawMotif(ctx, W, H, t, beat, localT, beatDur, theme);
    }} else {{
      ctx.save();
      ctx.translate(-W * 0.18, -H * 0.1);
      drawMotif(ctx, W, H * 0.72, t, beat, localT, beatDur, theme);
      ctx.restore();
    }}

    // Left editorial typography column
    ctx.save();
    ctx.globalAlpha = vis;
    const slideY = (1 - enter) * 20;
    const textMaxW = portrait ? W - padX * 2 : W * 0.41;
    const baseY = portrait ? H * 0.56 : H * 0.24;

    if (beat.metric) {{
      const numSize = Math.round(unit * (portrait ? 0.11 : 0.095));
      ctx.font = `700 ${{numSize}}px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif`;
      ctx.fillStyle = theme.accent;
      ctx.fillText(beat.metric, padX, baseY + slideY);
    }}

    const headSize = Math.round(unit * (portrait ? 0.05 : 0.044));
    ctx.font = `700 ${{headSize}}px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif`;
    ctx.fillStyle = theme.ink;
    const hLines = wrapText(ctx, beat.headline, textMaxW);
    const hStartY = baseY + slideY + (beat.metric ? unit * 0.08 : 0);
    hLines.slice(0, 3).forEach((ln, i) => {{
      ctx.fillText(ln, padX, hStartY + i * headSize * 1.18);
    }});
    ctx.restore();
  }}

  // Bottom-left Lemo-Opuscar editorial subtitle bar
  if (beat.kind === 'scene' && beat.caption) {{
    ctx.save();
    ctx.globalAlpha = vis;
    const capSize = Math.round(unit * (portrait ? 0.032 : 0.027));
    ctx.font = `500 ${{capSize}}px -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif`;
    const capLines = wrapText(ctx, beat.caption, W - padX * 2 - 24).slice(0, 2);
    const capBlockH = capLines.length * capSize * 1.32;
    const capTop = H * 0.88 - capBlockH * 0.5;
    ctx.fillStyle = theme.accent;
    ctx.fillRect(padX, capTop, 4, capBlockH);
    ctx.fillStyle = theme.ink;
    capLines.forEach((ln, i) => {{
      ctx.fillText(ln, padX + 18, capTop + capSize * (0.95 + i * 1.3));
    }});
    ctx.restore();
  }}
}};

if (DATA.kieImages && DATA.kieImages.length > 0) {{
  let done = 0;
  DATA.kieImages.forEach(src => {{
    const img = new Image();
    img.onload = img.onerror = () => {{
      done++;
      if (done >= DATA.kieImages.length) window.READY = true;
    }};
    img.src = src;
    loadedImgs.push(img);
  }});
  setTimeout(() => {{ window.READY = true; }}, 4000);
}} else {{
  window.READY = true;
}}
</script>
</body>
</html>
"""
    (project_dir / "index.html").write_text(html, encoding="utf-8")

    # Chunked voiceover + auto-ducked ambient soundtrack mixer (<15 MB RAM even for 20-minute narrated films!)
    mix_py = """#!/usr/bin/env python3
import json
import math
import struct
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = json.loads((HERE / "timeline.json").read_text(encoding="utf-8"))
DUR = float(DATA.get("duration", 15.0))
SR = 44100
N = max(1, int(round(DUR * SR)))
CHUNK = SR * 10  # 10-second chunks

out_dir = HERE / "out"
out_dir.mkdir(parents=True, exist_ok=True)
out_wav = out_dir / "mix.wav"

beats = DATA.get("beats", [])
freqs = [130.81, 196.00, 246.94, 293.66, 329.63]
notes = [523.25, 587.33, 659.25, 783.99, 880.00]
fi = min(int(0.6 * SR), N)
fo = min(int(0.8 * SR), N)


def load_voice_mono_44k(wav_path: Path, np_mod):
    try:
        import soundfile as sf
        audio, in_sr = sf.read(str(wav_path), dtype="float32", always_2d=False)
    except Exception:
        with wave.open(str(wav_path), "rb") as w:
            in_sr = w.getframerate()
            ch = w.getnchannels()
            raw = w.readframes(w.getnframes())
            audio = np_mod.frombuffer(raw, dtype="<i2").astype(np_mod.float32) / 32768.0
            if ch > 1:
                audio = audio.reshape(-1, ch).mean(axis=1)
    if getattr(audio, "ndim", 1) > 1:
        audio = audio.mean(axis=1).astype(np_mod.float32)
    audio = np_mod.asarray(audio, dtype=np_mod.float32)
    if len(audio) == 0:
        return audio
    if in_sr != SR:
        try:
            from scipy.signal import resample_poly
            g = math.gcd(SR, int(in_sr))
            audio = resample_poly(audio, SR // g, int(in_sr) // g).astype(np_mod.float32)
        except Exception:
            new_len = max(1, int(round(len(audio) * (SR / float(in_sr)))))
            x_old = np_mod.linspace(0.0, 1.0, len(audio), dtype=np_mod.float64)
            x_new = np_mod.linspace(0.0, 1.0, new_len, dtype=np_mod.float64)
            audio = np_mod.interp(x_new, x_old, audio).astype(np_mod.float32)
    # Gentle per-clip peak guard
    pk = float(np_mod.max(np_mod.abs(audio)))
    if pk > 0.92:
        audio = audio * (0.92 / pk)
    return audio


with wave.open(str(out_wav), "wb") as wf:
    wf.setnchannels(1)
    wf.setsampwidth(2)
    wf.setframerate(SR)
    try:
        import numpy as np

        beat_events = []
        voice_events = []
        for idx, b in enumerate(beats):
            i0 = int(float(b.get("start", 0.0)) * SR)
            if 0 <= i0 < N:
                beat_events.append((i0, min(N, i0 + int(0.65 * SR)), notes[idx % len(notes)]))
            vfile = b.get("voiceFile")
            if vfile:
                vpath = HERE / vfile
                if vpath.exists():
                    v0 = max(0, int(round(float(b.get("voiceStart", b.get("start", 0.0))) * SR)))
                    vdur = float(b.get("voiceDur", max(0.2, float(b.get("end", 0.0)) - float(b.get("start", 0.0)))))
                    v1 = min(N, v0 + int(round((vdur + 0.5) * SR)))
                    voice_events.append((v0, v1, vpath))

        has_voice = len(voice_events) > 0
        # Keep music subtle underneath narration; fuller when instrumental-only
        music_gain = 0.70 if has_voice else 1.0
        chime_gain = 0.035 if has_voice else 0.16
        duck_floor = 0.22  # ~ -13 dB ducking while narrator speaks
        duck_pre = int(0.14 * SR)
        duck_post = int(0.28 * SR)
        smooth_win = int(0.08 * SR)

        # Tiny cache so clips spanning a 10s chunk boundary aren't decoded twice
        clip_cache = {}

        for start in range(0, N, CHUNK):
            end = min(N, start + CHUNK)
            clen = end - start
            t = np.arange(start, end, dtype=np.float64) / SR
            bg = np.zeros(clen, dtype=np.float32)
            for idx, f in enumerate(freqs):
                lfo = 0.72 + 0.28 * np.sin(2.0 * math.pi * (0.14 + idx * 0.05) * t + idx)
                bg += ((0.045 / (1.0 + idx * 0.2)) * lfo * np.sin(2.0 * math.pi * f * t)).astype(np.float32)
            bg *= music_gain

            for b0, b1, note_f in beat_events:
                if b1 <= start or b0 >= end:
                    continue
                o0 = max(b0, start)
                o1 = min(b1, end)
                lt = (np.arange(o0 - b0, o1 - b0, dtype=np.float64) / SR)
                env = np.exp(-lt * 6.5) * np.minimum(1.0, lt / 0.008)
                chime = chime_gain * env * (np.sin(2.0 * math.pi * note_f * lt) + 0.3 * np.sin(2.0 * math.pi * note_f * 2.0 * lt))
                bg[o0 - start : o1 - start] += chime.astype(np.float32)

            voice_sig = np.zeros(clen, dtype=np.float32)
            speech_active = np.zeros(clen, dtype=np.float32)

            active_keys = set()
            for v0, v1, vpath in voice_events:
                if (v1 + duck_post) <= start or (v0 - duck_pre) >= end:
                    continue
                key = str(vpath)
                active_keys.add(key)
                if key not in clip_cache:
                    clip_cache[key] = load_voice_mono_44k(vpath, np)
                clip = clip_cache[key]
                real_v1 = v0 + len(clip)

                # Mark ducking region (pre/post padded around actual clip length)
                d0 = max(start, v0 - duck_pre)
                d1 = min(end, real_v1 + duck_post)
                if d1 > d0:
                    speech_active[d0 - start : d1 - start] = 1.0

                # Add voice samples overlapping this chunk
                o0 = max(start, v0)
                o1 = min(end, real_v1)
                if o1 > o0:
                    voice_sig[o0 - start : o1 - start] += clip[o0 - v0 : o1 - v0] * 0.94

            # Evict finished voice clips to keep RAM tiny on 20-minute films
            for k in list(clip_cache.keys()):
                if k not in active_keys:
                    del clip_cache[k]

            if has_voice:
                target_gain = 1.0 - (1.0 - duck_floor) * speech_active
                # Fast O(N) moving-average smoothing via cumsum for pop-free ducking
                if smooth_win > 1 and clen > smooth_win:
                    pad_l = smooth_win // 2
                    pad_r = smooth_win - 1 - pad_l
                    padded = np.pad(target_gain, (pad_l, pad_r), mode="edge")
                    cs = np.cumsum(np.insert(padded, 0, 0.0))
                    duck_env = ((cs[smooth_win:] - cs[:-smooth_win]) / float(smooth_win)).astype(np.float32)
                else:
                    duck_env = target_gain
                sig = bg * duck_env + voice_sig
            else:
                sig = bg

            if start < fi:
                f_end = min(end, fi)
                sig[: f_end - start] *= (np.arange(start, f_end, dtype=np.float32) / max(1, fi))
            if end > N - fo:
                f_start = max(start, N - fo)
                sig[f_start - start : end - start] *= ((N - np.arange(f_start, end, dtype=np.float32)) / max(1, fo))

            np.clip(sig, -0.92, 0.92, out=sig)
            wf.writeframes((sig * 32767.0).astype("<i2").tobytes())
    except Exception as exc:
        print("mix.py numpy path fallback:", exc)
        for start in range(0, N, SR * 2):
            end = min(N, start + SR * 2)
            samples = [
                int(max(-0.8, min(0.8, 0.09 * math.sin(2 * math.pi * 220.0 * (i / SR)) + 0.05 * math.sin(2 * math.pi * 330.0 * (i / SR)))) * 32767)
                for i in range(start, end)
            ]
            wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

print("Wrote", out_wav, f"(voice_clips={len(voice_events) if 'voice_events' in locals() else 0})")
"""
    (project_dir / "mix.py").write_text(mix_py, encoding="utf-8")
    return timeline

