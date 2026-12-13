"""
Tampilan AutoClipper PRO (Gradio + tema & CSS kustom).
"""
import html
import json


CSS = r"""
:root, .dark {
  --ac-bg: #07070d;
  --ac-panel: #11111b;
  --ac-panel-2: #171724;
  --ac-line: rgba(255,255,255,0.07);
  --ac-text: #ececf4;
  --ac-mute: #9a9ab0;
  --ac-v: #8b5cf6;
  --ac-p: #ec4899;
  --ac-c: #22d3ee;
  --ac-grad: linear-gradient(135deg, #8b5cf6 0%, #ec4899 55%, #f97316 100%);
}
body, gradio-app, .gradio-container { background: var(--ac-bg) !important; }
.gradio-container {
  max-width: 1440px !important; margin: 0 auto !important; padding: 18px 28px 40px !important;
  background:
    radial-gradient(900px 500px at 8% -10%, rgba(139,92,246,0.18), transparent 60%),
    radial-gradient(800px 500px at 100% 0%, rgba(236,72,153,0.12), transparent 60%),
    var(--ac-bg) !important;
}
footer { display: none !important; }

/* ---------- header ---------- */
.ac-hero { display:flex; align-items:center; justify-content:space-between; gap:24px;
  padding: 26px 30px; border-radius: 22px; border:1px solid var(--ac-line);
  background: linear-gradient(135deg, rgba(139,92,246,0.16), rgba(236,72,153,0.08) 60%, rgba(17,17,27,0.6));
  backdrop-filter: blur(8px); position:relative; overflow:hidden; }
.ac-hero:after { content:""; position:absolute; right:-80px; top:-80px; width:280px; height:280px;
  background: var(--ac-grad); filter: blur(90px); opacity:.35; }
.ac-brand { display:flex; align-items:center; gap:18px; z-index:1; }
.ac-logo { width:58px; height:58px; border-radius:16px; background: var(--ac-grad);
  display:grid; place-items:center; font-size:28px; box-shadow: 0 10px 30px rgba(236,72,153,.35); }
.ac-title { font-size: 30px; font-weight: 800; letter-spacing:-0.02em; color: var(--ac-text); line-height:1.1; }
.ac-pro { display:inline-block; vertical-align: middle; margin-left:6px; padding: 3px 10px 4px; border-radius: 9px;
  font-size: 15px; font-weight: 800; letter-spacing: .06em; color: #fff !important; background: var(--ac-grad);
  box-shadow: 0 6px 18px rgba(236,72,153,.35); position: relative; top: -3px; }
.ac-sub { color: var(--ac-mute); font-size: 14.5px; margin-top: 6px; }
.ac-badges { display:flex; gap:8px; flex-wrap:wrap; z-index:1; }
.ac-badge { padding:7px 13px; border-radius:999px; font-size:12.5px; font-weight:600; color:var(--ac-text);
  background: rgba(255,255,255,0.06); border:1px solid var(--ac-line); white-space:nowrap; }
.ac-badge b { color: #c4b5fd; }

/* ---------- stat cards ---------- */
.ac-stats { display:grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap:12px; margin-top:14px; }
.ac-stat { padding:14px 16px; border-radius:16px; background: var(--ac-panel); border:1px solid var(--ac-line);
  display:flex; gap:12px; align-items:center; }
.ac-stat .ic { width:40px; height:40px; border-radius:12px; display:grid; place-items:center; font-size:19px;
  background: rgba(139,92,246,0.14); flex:none; }
.ac-stat .k { color: var(--ac-mute); font-size: 11.5px; text-transform: uppercase; letter-spacing: .08em; }
.ac-stat .v { color: var(--ac-text); font-size: 14.5px; font-weight: 700; margin-top:2px;
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.ac-stat .s { color: #86efac; font-size: 11.5px; margin-top:1px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.ac-stat .s.off { color: var(--ac-mute); }
@media (max-width: 900px) { .ac-stats { grid-template-columns: repeat(2, 1fr); } .ac-hero { flex-direction:column; align-items:flex-start; } }

/* ---------- panels ---------- */
.ac-card { background: var(--ac-panel) !important; border: 1px solid var(--ac-line) !important;
  border-radius: 20px !important; padding: 18px !important; box-shadow: 0 20px 50px rgba(0,0,0,.25); }
.ac-step { display:flex; align-items:center; gap:10px; color: var(--ac-text); font-weight:700; font-size:15px;
  margin: 2px 0 10px; }
.ac-step i { font-style:normal; width:26px; height:26px; border-radius:8px; display:grid; place-items:center;
  font-size:13px; background: var(--ac-grad); color:white; }
.ac-step small { color: var(--ac-mute); font-weight: 500; font-size: 12.5px; margin-left: 4px; }
.ac-gap { height: 14px; }

/* tiles untuk pilihan jenis video & format */
.ac-tiles .wrap { display:grid !important; grid-template-columns: repeat(3, minmax(0,1fr)); gap:10px !important; }
.ac-tiles.four .wrap { grid-template-columns: repeat(2, minmax(0,1fr)); }
.ac-tiles label { border-radius: 14px !important; padding: 13px 14px !important; min-height: 52px;
  background: var(--ac-panel-2) !important; border: 1px solid var(--ac-line) !important;
  transition: all .15s ease; font-weight:600 !important; }
.ac-tiles label:hover { border-color: rgba(139,92,246,.6) !important; transform: translateY(-1px); }
.ac-tiles label.selected { background: linear-gradient(135deg, rgba(139,92,246,.28), rgba(236,72,153,.18)) !important;
  border-color: rgba(167,139,250,.9) !important; box-shadow: 0 0 0 3px rgba(139,92,246,.15); }

/* tombol */
.ac-go button, button.ac-go { background: var(--ac-grad) !important; border: none !important; color: white !important;
  font-size: 17px !important; font-weight: 800 !important; letter-spacing:.01em; padding: 16px !important;
  border-radius: 16px !important; box-shadow: 0 12px 32px rgba(236,72,153,.35); transition: transform .12s, box-shadow .12s; }
.ac-go:hover, .ac-go button:hover { transform: translateY(-1px); box-shadow: 0 16px 40px rgba(236,72,153,.45); }
.ac-ghost { background: transparent !important; border: 1px solid var(--ac-line) !important; color: var(--ac-mute) !important;
  border-radius: 14px !important; }
.ac-ghost:hover { color: var(--ac-text) !important; border-color: rgba(139,92,246,.6) !important; }

/* rapikan jarak & latar blok di dalam kartu */
.block.ac-plain, .block.ac-plain > .html-container, .prose.ac-plain { background: transparent !important;
  border: none !important; padding: 0 !important; box-shadow: none !important; min-height: 0 !important; }
.ac-card > .styler { background: transparent !important; gap: 12px !important; }
.ac-card .styler, .ac-card .row { background: transparent !important; }
.ac-card .block { border-radius: 12px !important; }
.ac-card { margin-bottom: 4px; }
.ac-left { gap: 14px !important; }
.ac-right { align-self: flex-start; }
.ac-stats { margin-bottom: 18px; }

/* hasil */
.ac-empty { border: 1.5px dashed rgba(255,255,255,0.12); border-radius: 20px; padding: 70px 30px; text-align:center;
  background: radial-gradient(500px 220px at 50% 0%, rgba(139,92,246,.10), transparent 70%); }
.ac-empty .big { font-size: 46px; }
.ac-empty h3 { color: var(--ac-text); font-size: 19px; margin: 10px 0 6px; font-weight:800; }
.ac-empty p { color: var(--ac-mute); font-size: 14px; max-width: 460px; margin: 0 auto; line-height:1.6; }
.ac-steps3 { display:flex; justify-content:center; gap:10px; margin-top:22px; flex-wrap:wrap; }
.ac-steps3 span { padding:8px 14px; border-radius: 999px; background: rgba(255,255,255,0.05); color: var(--ac-mute);
  font-size: 12.5px; border:1px solid var(--ac-line); }
.ac-status { padding: 14px 16px; border-radius: 14px; background: rgba(34,211,238,0.06);
  border: 1px solid rgba(34,211,238,0.18); }
.ac-status p { margin: 4px 0 !important; }
.ac-gallery { border-radius: 16px !important; }
.ac-foot { text-align:center; color: var(--ac-mute); font-size:12.5px; margin-top: 18px; }
.ac-foot a { color: #c4b5fd; text-decoration: none; }
"""


def _theme(gr):
    t = gr.themes.Base(
        primary_hue=gr.themes.colors.violet,
        secondary_hue=gr.themes.colors.pink,
        neutral_hue=gr.themes.colors.slate,
        radius_size=gr.themes.sizes.radius_lg,
        font=[gr.themes.GoogleFont("Plus Jakarta Sans"), "Segoe UI", "system-ui", "sans-serif"],
        font_mono=[gr.themes.GoogleFont("JetBrains Mono"), "Consolas", "monospace"],
    )
    dark = dict(
        body_background_fill="#07070d", body_text_color="#ececf4", body_text_color_subdued="#9a9ab0",
        background_fill_primary="#11111b", background_fill_secondary="#171724",
        block_background_fill="#11111b", block_border_color="rgba(255,255,255,0.07)", block_border_width="1px",
        block_label_background_fill="rgba(139,92,246,0.14)", block_label_text_color="#d8ccff",
        block_title_text_color="#ececf4", block_info_text_color="#9a9ab0",
        border_color_primary="rgba(255,255,255,0.08)", border_color_accent="#8b5cf6",
        input_background_fill="#171724", input_border_color="rgba(255,255,255,0.08)",
        input_border_color_focus="#8b5cf6", input_placeholder_color="#6b6b85",
        checkbox_background_color="#171724", checkbox_background_color_selected="#8b5cf6",
        checkbox_border_color="rgba(255,255,255,0.18)", checkbox_label_background_fill="#171724",
        checkbox_label_background_fill_selected="rgba(139,92,246,0.22)", checkbox_label_text_color="#ececf4",
        checkbox_label_text_color_selected="#ffffff", checkbox_label_border_color="rgba(255,255,255,0.08)",
        slider_color="#a78bfa", color_accent_soft="rgba(139,92,246,0.18)",
        button_primary_background_fill="linear-gradient(135deg,#8b5cf6,#ec4899)",
        button_primary_background_fill_hover="linear-gradient(135deg,#7c3aed,#db2777)",
        button_primary_text_color="#ffffff", button_secondary_background_fill="#171724",
        button_secondary_text_color="#ececf4", button_secondary_border_color="rgba(255,255,255,0.08)",
        table_even_background_fill="#141420", table_odd_background_fill="#11111b",
        table_border_color="rgba(255,255,255,0.06)", panel_background_fill="#11111b",
        panel_border_color="rgba(255,255,255,0.07)", shadow_drop="none", shadow_drop_lg="none",
        accordion_text_color="#ececf4", link_text_color="#c4b5fd",
        stat_background_fill="linear-gradient(135deg,#8b5cf6,#ec4899)",
        loader_color="#ec4899", error_background_fill="rgba(239,68,68,0.12)",
    )
    # pakai warna gelap untuk mode terang & gelap (tampilan selalu gelap)
    import inspect
    ok = set(inspect.signature(t.set).parameters)
    vals = {k: v for k, v in dark.items() if k in ok}
    vals.update({k + "_dark": v for k, v in dark.items() if k + "_dark" in ok})
    t = t.set(**vals)
    return t


def _gpu_status():
    try:
        import gpu_gate
        cap = gpu_gate.capacity_text()
        return gpu_gate.status_text() + (f" · {cap}" if cap else "")
    except Exception:
        return "Antrean GPU"


def hero_html(C, ver):
    hw = C.HW
    model, dev, _ = C.pick_whisper_setup(hw)
    llm = C.ollama_model()
    try:
        import effects as _e
        import claude_ai as _ca
        _st = _e.load_settings()
        if _st.get("ai_mode") == AI_MODES[2] and _ca.get_key(_st.get("claude_key")):
            llm = "Claude " + (_st.get("claude_model") or CLAUDE_MODELS[0]).split(" (")[0]
    except Exception:
        pass
    gpu_v = html.escape(hw["gpu_name"] or "NVIDIA") if hw["gpu"] else "Tidak ada GPU NVIDIA"
    gpu_s = f"{hw['vram_gb']:.0f} GB VRAM · NVENC aktif" if hw["gpu"] else "Mode CPU"
    cards = [
        ("🧠", "Prosesor", f"{hw['cpu_threads']} thread", f"RAM {hw['ram_gb']:.0f} GB", True),
        ("🎮", "GPU", gpu_v, gpu_s, hw["gpu"]),
        ("🎙️", "Transkripsi", f"Whisper {model}", "di GPU (CUDA)" if dev == "cuda" else "di CPU", True),
        ("🤖", "AI highlight", html.escape(llm) if llm else "Algoritma bawaan",
         ("Claude API (berbayar)" if llm.startswith("Claude") else "Ollama aktif") if llm
         else "Ollama tidak berjalan", bool(llm)),
    ]
    stats = "".join(
        f'<div class="ac-stat"><div class="ic">{ic}</div><div style="min-width:0">'
        f'<div class="k">{k}</div><div class="v" title="{v}">{v}</div>'
        f'<div class="s{"" if ok else " off"}">{"● " if ok else "○ "}{s}</div></div></div>'
        for ic, k, v, s, ok in cards)
    return f"""
<div class="ac-hero">
  <div class="ac-brand">
    <div class="ac-logo">✂️</div>
    <div>
      <div class="ac-title">AutoClipper <span class="ac-pro">PRO</span></div>
      <div class="ac-sub">Video panjang → klip pendek 9:16 siap upload. Subtitle, judul hook, caption &amp; hashtag otomatis.</div>
    </div>
  </div>
  <div class="ac-badges">
    <div class="ac-badge">💸 <b>100%</b> Gratis</div>
    <div class="ac-badge">🔒 Offline di PC Anda</div>
    <div class="ac-badge">🏷️ Versi <b>{html.escape(ver)}</b></div>
    <div class="ac-badge" title="Antrean GPU bersama Suttlefish: kalau Suttlefish sedang render, AutoClipper menunggu otomatis (dan sebaliknya)">🚦 {html.escape(_gpu_status())}</div>
  </div>
</div>
<div class="ac-stats">{stats}</div>
"""


EMPTY_HTML = """
<div class="ac-empty">
  <div class="big">🎬</div>
  <h3>Klip Anda akan muncul di sini</h3>
  <p>Tempel link atau upload video di sebelah kiri, pilih jenis video, lalu tekan
     <b>Buat Klip Sekarang</b>. Momen terbaik dipilih otomatis.</p>
  <div class="ac-steps3"><span>① Masukkan video</span><span>② Pilih jenis & gaya</span><span>③ Download & upload</span></div>
</div>
"""


CARDS_CSS = r"""
.ac-grid { display:grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap:16px; }
.ac-clip { background: var(--ac-panel-2); border:1px solid var(--ac-line); border-radius: 18px; overflow:hidden;
  display:flex; flex-direction:column; transition: transform .15s, border-color .15s; }
.ac-clip:hover { transform: translateY(-2px); border-color: rgba(139,92,246,.55); }
.ac-vid { position:relative; aspect-ratio: 9/16; background:#000; }
.ac-vid video { width:100%; height:100%; object-fit: cover; display:block; }
.ac-rank { position:absolute; top:10px; left:10px; width:30px; height:30px; border-radius:10px; display:grid;
  place-items:center; font-weight:800; font-size:13px; color:#fff; background: rgba(0,0,0,.55); backdrop-filter: blur(6px);
  border:1px solid rgba(255,255,255,.15); pointer-events:none; }
.ac-score { position:absolute; top:10px; right:10px; padding:5px 10px; border-radius:999px; font-weight:800; font-size:12px;
  color:#fff; background: var(--ac-grad); box-shadow: 0 6px 16px rgba(236,72,153,.35); pointer-events:none; }
.ac-score.mid { background: linear-gradient(135deg,#6366f1,#8b5cf6); box-shadow:none; }
.ac-info { padding: 12px 13px 13px; display:flex; flex-direction:column; gap:7px; flex:1; }
.ac-ttl { color: var(--ac-text); font-weight: 800; font-size: 14px; line-height: 1.35; }
.ac-meta { color: var(--ac-mute); font-size: 12px; display:flex; gap:10px; flex-wrap:wrap; }
.ac-tags { color: #c4b5fd; font-size: 12px; line-height:1.5; }
.ac-acts { display:flex; gap:8px; margin-top:auto; padding-top:4px; }
.ac-acts a.ac-btn[target] { flex: 0 0 38px; }
.ac-acts { flex-wrap: wrap; }
.ac-btn { flex:1; text-align:center; white-space:nowrap; padding: 8px 6px; border-radius: 10px; font-size: 12.5px; font-weight: 700;
  text-decoration:none !important; cursor:pointer; border:1px solid var(--ac-line); color: var(--ac-text) !important;
  background: rgba(255,255,255,0.04); transition: all .12s; }
.ac-btn:hover { border-color: rgba(139,92,246,.7); background: rgba(139,92,246,.15); }
.ac-btn.pri { background: var(--ac-grad); border:none; color:#fff !important; }
.ac-rates { display:flex; gap:8px; }
.ac-rate { flex:1; text-align:center; padding: 7px 4px; border-radius: 10px; font-size: 15px; cursor:pointer;
  border:1px solid var(--ac-line); background: rgba(255,255,255,0.03); transition: all .12s; user-select:none; }
.ac-rate:hover { border-color: rgba(139,92,246,.7); }
.ac-rate.on.up { background: rgba(34,197,94,.22); border-color: rgba(34,197,94,.8); }
.ac-rate.on.down { background: rgba(239,68,68,.20); border-color: rgba(239,68,68,.8); }
.ac-hidden { display:none !important; }
.ac-why { color: var(--ac-mute); font-size: 11.5px; line-height: 1.45; padding: 7px 9px; border-radius: 9px;
  background: rgba(236,72,153,.07); border: 1px solid rgba(236,72,153,.22); }
.ac-pref { padding: 10px 14px; border-radius: 12px; background: rgba(139,92,246,.08);
  border: 1px solid rgba(139,92,246,.25); }
.ac-pref p { margin: 2px 0 !important; }
"""


def file_url(path):
    import gradio as gr
    from urllib.parse import quote
    major = int(str(gr.__version__).split(".")[0])
    prefix = "/gradio_api/file=" if major >= 5 else "/file="
    return prefix + quote(str(path).replace("\\", "/"), safe="/:")


_META_CACHE = {}


def _meta(path):
    from pathlib import Path
    mf = Path(path).with_name("klip_meta.json")
    try:
        key = (str(mf), mf.stat().st_mtime)
        if key not in _META_CACHE:
            _META_CACHE[key] = json.loads(mf.read_text(encoding="utf-8"))
        return _META_CACHE[key].get(Path(path).name, {})
    except Exception:
        return {}


def cards_html(gal, rows):
    from pathlib import Path
    cards = []
    for i, (path, _cap) in enumerate(gal):
        r = rows[i] if i < len(rows) else ["", i + 1, Path(path).stem, "", "", "-", ""]
        _, num, title, start, dur, score, tags = (list(r) + [""] * 7)[:7]
        cap_file = Path(path).with_suffix(".txt")
        try:
            caption = cap_file.read_text(encoding="utf-8").strip()
        except Exception:
            caption = str(title)
        url = file_url(path)
        reason = _meta(path).get("reason", "")
        cov = Path(path).with_name(Path(path).stem + "_cover.jpg")
        cov_url = file_url(cov) if cov.exists() else ""
        sc_cls = "ac-score" + ("" if isinstance(score, int) and score >= 85 else " mid")
        sc_txt = f"🔥 {score}" if isinstance(score, int) else "✂️ manual"
        rate_js = ("(function(el,v){{var c=el.closest('.ac-clip');var on=el.classList.contains('on');"
                   "c.querySelectorAll('.ac-rate').forEach(function(b){{b.classList.remove('on')}});"
                   "if(!on)el.classList.add('on');"
                   "var tb=document.querySelector('#ac-rate textarea, #ac-rate input');"
                   "tb.value=JSON.stringify({{id:c.dataset.id,r:on?0:v,ts:Date.now()}});"
                   "tb.dispatchEvent(new Event('input',{{bubbles:true}}));}})(this,{v})")
        cards.append(f"""
<div class="ac-clip" data-id="{html.escape(str(path), quote=True)}">
  <div class="ac-vid">
    <video src="{url if cov_url else url + '#t=0.6'}" {f'poster="{cov_url}"' if cov_url else ''} controls preload="metadata" playsinline></video>
    <div class="ac-rank">{html.escape(str(num))}</div><div class="{sc_cls}">{sc_txt}</div>
  </div>
  <div class="ac-info">
    <div class="ac-ttl">{html.escape(str(title))}</div>
    <div class="ac-meta"><span>⏱ {html.escape(str(dur))}</span><span>▶ mulai {html.escape(str(start))}</span></div>
    <div class="ac-tags">{html.escape(str(tags))}</div>
    {f'<div class="ac-why">🧠 {html.escape(reason)}</div>' if reason else ''}
    <div class="ac-acts">
      <a class="ac-btn pri" href="{url}" download="{html.escape(Path(path).name)}">⬇ Download</a>
      <a class="ac-btn" href="{file_url(Path(path).with_name(Path(path).stem + '_safezone.jpg'))}" target="_blank"
         title="Lihat bagian yang tertutup tombol TikTok/Reels/Shorts">🛡️</a>
      {f'<a class="ac-btn" href="{cov_url}" download="{html.escape(cov.name)}" target="_blank" title="Download cover/thumbnail">🖼️</a>' if cov_url else ''}
      <span class="ac-btn" data-c="{html.escape(caption, quote=True)}"
        onclick="navigator.clipboard.writeText(this.dataset.c);this.innerText='✓ Disalin';setTimeout(()=>this.innerText='📋 Caption',1500)">📋 Caption</span>
    </div>
    <div class="ac-rates">
      <span class="ac-rate up" title="Suka - cari momen seperti ini" onclick="{rate_js.format(v=1)}">👍</span>
      <span class="ac-rate down" title="Kurang suka - hindari momen seperti ini" onclick="{rate_js.format(v=-1)}">👎</span>
    </div>
  </div>
</div>""")
    return f'<div class="ac-grid">{"".join(cards)}</div>'


FX_NAMES = ["💬 Subtitle animasi", "😱 Emoji otomatis", "🔍 Zoom otomatis", "🔊 Sound effect",
            "▬ Progress bar", "🎨 Warna lebih hidup", "🗣️ Zoom wajah saat teriak", "🖼️ Cover otomatis",
            "⏪ Cold open (teaser di awal)", "🎧 Audio pro (-14 LUFS)", "✨ Pertajam gambar"]
AI_MODES = ["Otomatis", "AI lokal (Ollama)", "Claude API (berbayar)", "Algoritma bawaan"]
CLAUDE_MODELS = ["Sonnet 5.5 (disarankan)", "Haiku 5.5 (paling hemat)", "Opus 5.5 (kualitas tertinggi)"]


def local_status():
    try:
        import local_ai
        import teacher
        ms = local_ai.models()
    except Exception:
        return ""
    if not ms:
        return ("🟡 Ollama belum berjalan / belum ada model. Install dari ollama.com lalu di CMD: "
                "`ollama pull qwen3:8b` (teks) dan opsional `ollama pull qwen2.5vl:7b` (melihat gambar).")
    vm = local_ai.vision_model()
    g = teacher.summary()
    return (f"🟢 Model lokal: **{', '.join(ms[:4])}**"
            + (f" · 👁️ vision: **{vm}**" if vm else " · 👁️ belum ada model vision")
            + (f"\n\n{g}" if g else "\n\n👨‍🏫 Pakai Claude API sesekali — AI lokal otomatis belajar dari pilihannya."))


def claude_status(st=None):
    import effects
    import claude_ai
    st = st if st is not None else effects.load_settings()
    key = claude_ai.get_key(st.get("claude_key"))
    src = "variabel ANTHROPIC_API_KEY" if key and not st.get("claude_key") else "tersimpan di komputer ini"
    spent = float(st.get("claude_spent", 0) or 0)
    if not key:
        return ("🔑 Belum ada API key. Buat di **platform.claude.com → API keys**, isi saldo kredit, "
                "lalu tempel di sini. Key hanya disimpan di komputer ini (tidak pernah ikut ke GitHub).")
    return (f"🔑 Key `{claude_ai.mask(key)}` ({src}) · total biaya tercatat: **${spent:.2f}**"
            f" (≈ Rp{spent * 16500:,.0f})".replace(",", "."))
SERIES = ["1 klip per momen", "Seri 2 part", "Seri 3 part"]


FACECAM_SIZES = ["Atas 1/3 (disarankan)", "Atas 40%", "Atas 1/2 (fokus reaksi)", "Pojok kecil (fokus gameplay)"]
FACECAM_KEYS = dict(zip(FACECAM_SIZES, ["1/3", "40%", "1/2", "pip"]))
NO_LUT = "(Tanpa LUT)"
LUT_MODES = ["Standar (tanpa LUT)", "Otomatis sesuai suasana", "Custom (.cube)"]


def _lut_path(name):
    import effects
    if not name or name == NO_LUT:
        return None
    p = effects.LUT_DIR / name
    return str(p) if p.exists() else None


TPL_NAMES = ["🎬 Intro judul animasi", "👋 Outro follow / part 2"]


def tpl_status_text():
    try:
        import hf_templates
        ok, msg = hf_templates.status()
    except Exception as e:
        ok, msg = False, str(e)
    return ("🟢 HyperFrames siap" if ok else f"🟡 {msg}")


def step(n, title, hint=""):
    return f'<div class="ac-step"><i>{n}</i>{title}{f"<small>{hint}</small>" if hint else ""}</div>'


def build(C):
    import gradio as gr
    import warnings
    import inspect

    def run(urls, upload, content, game, gvoice, n, mn, mx, lang, crop, subs, style, size, pos, hook, silence,
            ai, wm, manual, fx_list, watermark, logo, tpl_list, tpl_cta, lut_mode, lut_name, lut_strength,
            facecam_size, series, claude_model, claude_vision, local_vision, progress=gr.Progress()):
        fxs = set(fx_list or [])
        tps = set(tpl_list or [])
        opts = dict(content=content, game=game, game_voice=gvoice, n_clips=n, min_len=mn, max_len=mx,
                    language=lang, crop=crop, subtitles=subs,
                    sub_style=style, sub_size=size, sub_pos=pos, hook_title=hook, remove_silence=silence,
                    ai_mode=ai, whisper=wm, manual=manual or "",
                    fx_anim=FX_NAMES[0] in fxs, fx_emoji=FX_NAMES[1] in fxs, fx_zoom=FX_NAMES[2] in fxs,
                    fx_sfx=FX_NAMES[3] in fxs, fx_bar=FX_NAMES[4] in fxs, fx_color=FX_NAMES[5] in fxs,
                    fx_facezoom=FX_NAMES[6] in fxs, fx_cover=FX_NAMES[7] in fxs, fx_coldopen=FX_NAMES[8] in fxs,
                    fx_audio=FX_NAMES[9] in fxs, fx_sharpen=FX_NAMES[10] in fxs,
                    claude_model=claude_model, claude_vision=bool(claude_vision), local_vision=bool(local_vision),
                    series_parts=SERIES.index(series) + 1 if series in SERIES else 1,
                    watermark=(watermark or "").strip(), logo=logo or None,
                    tpl_intro=TPL_NAMES[0] in tps, tpl_outro=TPL_NAMES[1] in tps,
                    tpl_cta=(tpl_cta or "").strip(),
                    lut_mode={LUT_MODES[1]: "otomatis", LUT_MODES[2]: "custom"}.get(lut_mode, "standar"),
                    lut=_lut_path(lut_name) if lut_mode == LUT_MODES[2] else None,
                    lut_strength=float(lut_strength or 80) / 100.0,
                    facecam_size=FACECAM_KEYS.get(facecam_size, "1/3"))
        if opts["lut_mode"] == "custom" and not opts["lut"]:
            raise gr.Error("Mode warna Custom dipilih, tapi belum ada file LUT. Upload file .cube dulu "
                           "atau pilih mode Standar / Otomatis.")
        import antrean  # dicatat dulu: kalau aplikasi ditutup di tengah jalan, dilanjutkan saat dibuka lagi
        try:
            jid, _, kept = antrean.add(urls, upload, opts)
        except Exception:
            jid, kept = None, []
        try:
            gal, rows, files, log = C.process(urls, kept or upload, opts, progress)
        except Exception as e:
            if jid:
                antrean.finish(jid, ok=False, error=str(e))
            raise gr.Error(str(e)[:600])
        if jid:
            antrean.finish(jid, ok=True)
        zips = [f for f in files if str(f).lower().endswith(".zip")]
        import prefs
        return (gr.update(visible=False), gr.update(value=cards_html(gal, rows), visible=True),
                gr.update(value=zips or files, visible=True), gr.update(value=log, visible=True),
                gr.update(value=prefs.summary(), visible=True))

    vf = C.APP_DIR / ".version"
    ver = vf.read_text().strip()[:7] if vf.exists() else "lokal"
    theme = _theme(gr)
    in_launch = "theme" in inspect.signature(gr.Blocks.launch).parameters
    kw = {} if in_launch else {"theme": theme, "css": CSS + CARDS_CSS}
    force_dark = "() => { document.body.classList.add('dark'); document.documentElement.classList.add('dark'); }"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        demo = gr.Blocks(title="AutoClipper PRO", js=force_dark, **kw)

    with demo:
        gr.HTML(hero_html(C, ver), elem_classes="ac-plain")
        with gr.Row(equal_height=False):
            # ---------------- kiri: pengaturan ----------------
            with gr.Column(scale=5, min_width=380, elem_classes="ac-left"):
                with gr.Group(elem_classes="ac-card"):
                    gr.HTML(elem_classes="ac-plain", value=step(1, "Sumber video", "link atau file, boleh banyak"))
                    with gr.Tabs():
                        with gr.Tab("🔗 Link"):
                            urls = gr.Textbox(show_label=False, lines=3, container=False,
                                              placeholder="Tempel link YouTube / TikTok / Instagram / Twitch...\n"
                                                          "Satu link per baris")
                        with gr.Tab("📁 Upload file"):
                            upload = gr.File(show_label=False, file_types=["video"], type="filepath",
                                             file_count="multiple", height=130)
                with gr.Group(elem_classes="ac-card"):
                    gr.HTML(elem_classes="ac-plain", value=step(2, "Jenis video"))
                    content = gr.Radio(["🎙️ Podcast / bicara", "🕹️ Streaming game", "🎮 Game (ML, PUBG, GTA, FF)"],
                                       value="🎙️ Podcast / bicara", show_label=False, container=False,
                                       elem_classes="ac-tiles")
                    with gr.Row(visible=False) as game_box:
                        game = gr.Dropdown(list(C.GAME_LIST), value="Mobile Legends", label="Nama game",
                                           allow_custom_value=True, scale=2)
                        gvoice = gr.Checkbox(value=True, label="Deteksi announcer & teriakan", scale=2,
                                             info="Savage, Maniac, Winner Winner...")
                import effects as _fx
                _st = _fx.load_settings()
                with gr.Group(elem_classes="ac-card"):
                    gr.HTML(elem_classes="ac-plain", value=step("🧠", "Otak AI", "siapa yang memilih momen viral"))
                    _ai0 = _st.get("ai_mode") if _st.get("ai_mode") in AI_MODES else AI_MODES[0]
                    ai = gr.Radio(AI_MODES, value=_ai0, show_label=False, container=False, elem_classes="ac-tiles four",
                                  info=None)
                    gr.Markdown("<small>Otomatis/Ollama/Algoritma = gratis & offline. "
                                "**Claude API** = paling pintar memilih hook, judul & caption per platform "
                                "(±$0.08 untuk stream 1 jam → 8 klip dengan Sonnet).</small>")
                    with gr.Group(visible=_ai0 == AI_MODES[2]) as claude_box:
                        with gr.Row():
                            _m0 = _st.get("claude_model") if _st.get("claude_model") in CLAUDE_MODELS else CLAUDE_MODELS[0]
                            claude_model = gr.Dropdown(CLAUDE_MODELS, value=_m0, label="Model Claude", scale=3)
                            claude_vision = gr.Checkbox(value=bool(_st.get("claude_vision", False)),
                                                        label="👁️ Claude melihat gambar", scale=2,
                                                        info="+±30 cuplikan layar (≈ +$0.02 di Sonnet)")
                        with gr.Row():
                            claude_key = gr.Textbox(label="API key Anthropic", type="password", max_lines=1,
                                                    placeholder="sk-ant-... (kosongkan kalau tidak diganti)", scale=4)
                            claude_save = gr.Button("💾 Simpan & tes", scale=1, elem_classes="ac-ghost")
                        claude_msg = gr.Markdown(claude_status(_st))
                    with gr.Group(visible=_ai0 in (AI_MODES[0], AI_MODES[1])) as local_box:
                        local_vision = gr.Checkbox(value=bool(_st.get("local_vision", False)),
                                                   label="👁️ AI lokal melihat gambar (model vision Ollama)",
                                                   info="Lebih paham kejadian di layar, tapi +1-3 menit. "
                                                        "Butuh model vision, misal: ollama pull qwen2.5vl:7b")
                        local_msg = gr.Markdown(local_status())
                with gr.Group(elem_classes="ac-card"):
                    gr.HTML(elem_classes="ac-plain", value=step(3, "Klip", "jumlah & durasi"))
                    n = gr.Slider(1, 20, value=5, step=1, label="Jumlah klip per video")
                    series = gr.Radio(SERIES, value=SERIES[0], label="📺 Seri",
                                      info="Seri: momen lanjut jadi Part 2/3 (outro 'LANJUT PART 2', cover berlabel PART)")
                    with gr.Row():
                        mn = gr.Slider(10, 120, value=25, step=5, label="Durasi min (detik)")
                        mx = gr.Slider(15, 180, value=60, step=5, label="Durasi maks (detik)")
                with gr.Group(elem_classes="ac-card"):
                    gr.HTML(elem_classes="ac-plain", value=step(4, "Gaya video"))
                    crop = gr.Dropdown(["Otomatis (disarankan)", "Ikuti wajah (9:16)", "Tengah (9:16)",
                                        "Blur background (video utuh)", "Gameplay kotak tengah + blur",
                                        "Facecam + gameplay (streamer)", "Asli (tanpa crop)"],
                                       value="Otomatis (disarankan)", label="Layout",
                                       info="Otomatis: facecam di atas + gameplay di bawah · ikuti wajah · "
                                            "gameplay di tengah")
                    facecam_size = gr.Radio(FACECAM_SIZES, value=FACECAM_SIZES[0], label="📷 Facecam (layout streamer)",
                                            info="Hasil riset: facecam di ATAS + gameplay di bawah paling efektif. "
                                                 "Besar = fokus reaksi, Pojok = fokus gameplay")
                    with gr.Row():
                        hook = gr.Checkbox(value=True, label="Judul hook di awal")
                        silence = gr.Checkbox(value=True, label="Hapus jeda & eee/emm")
                        subs = gr.Checkbox(value=True, label="Subtitle otomatis")
                    with gr.Row():
                        style = gr.Dropdown(list(C.SUB_STYLES), value="Kuning (TikTok)", label="Warna subtitle")
                        size = gr.Dropdown(list(C.SUB_SIZES), value="Sedang", label="Ukuran")
                        pos = gr.Dropdown(["Bawah", "Tengah", "Atas"], value="Bawah", label="Posisi")
                    with gr.Accordion("⚙️ Pengaturan lanjutan", open=False):
                        with gr.Row():
                            lang = gr.Dropdown(["Otomatis", "id", "en", "ms", "jv", "su", "ja", "ko", "ar", "zh", "es"],
                                               value="Otomatis", label="Bahasa video")
                            wm = gr.Dropdown(["Otomatis", "tiny", "base", "small", "medium", "large-v3-turbo",
                                              "large-v3"], value="Otomatis", label="Model Whisper")
                        manual = gr.Textbox(label="Rentang manual (opsional, 1 video)", lines=2,
                                            placeholder="1:20-2:05 Judul klip\n10:00-10:45")
                    import pro_algos as _pa
                    with gr.Accordion(f"📚 {len(_pa.ALGO_LIST)} algoritma clipper profesional yang aktif", open=False):
                        gr.Markdown("\n".join(f"{k}. {a}" + (" 🆕" if k > 20 else "")
                                               for k, a in enumerate(_pa.ALGO_LIST, 1)))
                with gr.Group(elem_classes="ac-card"):
                    gr.HTML(elem_classes="ac-plain", value=step(5, "Efek PRO", "bikin klip lebih hidup"))
                    fx_list = gr.CheckboxGroup(FX_NAMES, value=list(FX_NAMES), show_label=False, container=False,
                                               elem_classes="ac-tiles four")
                    _luts = [NO_LUT] + _fx.lut_list()
                    _lut0 = _st.get("lut") if _st.get("lut") in _luts else NO_LUT
                    _mode0 = _st.get("lut_mode", LUT_MODES[0]) if _st.get("lut_mode") in LUT_MODES else LUT_MODES[0]
                    lut_mode = gr.Radio(LUT_MODES, value=_mode0, label="🎞️ Warna (color grading)",
                                        info="Otomatis: horor → teal gelap, aksi → kontras tajam, lucu → hangat, "
                                             "malam → bayangan diangkat, lainnya → natural")
                    lut_strength = gr.Slider(0, 100, value=_st.get("lut_strength", 80), step=5,
                                             label="Kekuatan LUT (%)", visible=_mode0 != LUT_MODES[0])
                    with gr.Group(visible=_mode0 == LUT_MODES[2]) as lut_box:
                        lut_name = gr.Dropdown(_luts, value=_lut0, label="LUT custom (.cube)",
                                               info="Buat look sendiri di ProLuth / DaVinci / Premiere, lalu upload")
                        lut_up = gr.File(label="Upload file .cube", file_types=[".cube"], type="filepath", height=120)
                    lut_msg = gr.Markdown()
                    watermark = gr.Textbox(label="Watermark teks (opsional)", placeholder="@namaakunmu",
                                           max_lines=1)
                    logo = gr.File(label="Logo (opsional, PNG transparan) — tampil di pojok kiri atas",
                                   file_types=["image"], type="filepath", height=110)
                with gr.Group(elem_classes="ac-card"):
                    gr.HTML(elem_classes="ac-plain", value=step(6, "Template animasi", "intro & outro HyperFrames"))
                    tpl_list = gr.CheckboxGroup(TPL_NAMES, value=list(TPL_NAMES), show_label=False, container=False,
                                                elem_classes="ac-tiles four")
                    tpl_cta = gr.Textbox(label="Tulisan tombol outro", value="FOLLOW UNTUK PART 2", max_lines=1,
                                         info="Nama akun di outro diambil dari Watermark teks; logo dari Logo")
                    gr.Markdown(tpl_status_text())
                btn = gr.Button("✨  Buat Klip Sekarang", variant="primary", size="lg", elem_classes="ac-go")
                folder_btn = gr.Button("📂  Buka folder hasil", size="sm", elem_classes="ac-ghost")

            # ---------------- kanan: hasil ----------------
            with gr.Column(scale=7, min_width=420, elem_classes="ac-right"):
                with gr.Group(elem_classes="ac-card"):
                    gr.HTML(elem_classes="ac-plain", value=step("★", "Hasil klip"))
                    empty = gr.HTML(EMPTY_HTML, elem_classes="ac-plain")
                    import antrean as _aq
                    _resumed = _aq.resume_all(C.process)  # lanjutkan pekerjaan yang terputus di sesi sebelumnya
                    queue_md = gr.Markdown(_aq.status_md() or (f"🔁 Melanjutkan {_resumed} antrean yang terputus..." if _resumed else ""),
                                           elem_classes="ac-status")
                    queue_clear = gr.Button("🗑️ Hapus daftar antrean gagal", size="sm", visible=False)
                    status = gr.Markdown(visible=False, elem_classes="ac-status")
                    gallery = gr.HTML(visible=False, elem_classes="ac-plain")
                    import prefs as _pf
                    pref_md = gr.Markdown(_pf.summary(), elem_classes="ac-pref",
                                          visible=bool(_pf._load()["ratings"]))
                    rate_box = gr.Textbox(elem_id="ac-rate", elem_classes="ac-hidden", show_label=False,
                                          container=False)
                    reset_pref = gr.Button("↺ Reset selera", size="sm", elem_classes="ac-ghost",
                                           visible=bool(_pf._load()["ratings"]))
                    files = gr.File(label="Download semua (ZIP: klip + caption)", file_count="multiple",
                                    visible=False)
        gr.HTML('<div class="ac-foot">AutoClipper PRO · open-source (yt-dlp, faster-whisper, FFmpeg, OpenCV, Ollama) · '
                '<a href="https://github.com/irhamsotong-maker/AutoClipper" target="_blank">GitHub</a></div>')

        names = {"🎙️ Podcast / bicara": "Podcast / bicara", "🕹️ Streaming game": "Streaming game (ngobrol + main)",
                 "🎮 Game (ML, PUBG, GTA, FF)": "Game (ML, PUBG, GTA, FF, dll.)"}

        def on_content(c):
            c = names.get(c, c)
            g = c.startswith("Game")
            st = c.startswith("Streaming")
            return (gr.update(visible=g or st), gr.update(value="Otomatis (disarankan)"),
                    gr.update(value=not g, interactive=not g),
                    gr.update(value=15 if g else (20 if st else 25)), gr.update(value=45 if g else 60))

        def run_wrap(urls, upload, content, *rest, progress=gr.Progress()):
            # rest = (..., manual, fx_list, watermark, logo)
            return run(urls, upload, names.get(content, content), *rest, progress=progress)

        content.change(on_content, content, [game_box, crop, silence, mn, mx])

        def on_lut_upload(path):
            import effects
            if not path:
                return gr.update(), ""
            try:
                name = effects.lut_import(path)
            except Exception as e:
                return gr.update(), f"⚠️ {e}"
            effects.save_settings(lut=name)
            effects.save_settings(lut_mode=LUT_MODES[2])
            return (gr.update(choices=[NO_LUT] + effects.lut_list(), value=name),
                    f"✅ LUT **{name}** tersimpan dan dipilih. Efek 'Warna lebih hidup' otomatis dilewati.")

        def on_lut_change(mode, name, strength):
            import effects
            effects.save_settings(lut_mode=mode, lut=name, lut_strength=strength)

        def on_mode(mode, name, strength):
            on_lut_change(mode, name, strength)
            return gr.update(visible=mode != LUT_MODES[0]), gr.update(visible=mode == LUT_MODES[2])

        lut_up.upload(on_lut_upload, lut_up, [lut_name, lut_msg])
        lut_mode.change(on_mode, [lut_mode, lut_name, lut_strength], [lut_strength, lut_box])
        lut_name.change(on_lut_change, [lut_mode, lut_name, lut_strength], None)
        lut_strength.release(on_lut_change, [lut_mode, lut_name, lut_strength], None)
        btn.click(None, None, None,
                  js="() => { const el = document.querySelector('.ac-right');"
                     " if (el) el.scrollIntoView({behavior: 'smooth', block: 'start'}); }")
        btn.click(run_wrap, [urls, upload, content, game, gvoice, n, mn, mx, lang, crop, subs, style, size, pos,
                             hook, silence, ai, wm, manual, fx_list, watermark, logo, tpl_list, tpl_cta,
                             lut_mode, lut_name, lut_strength, facecam_size, series, claude_model, claude_vision,
                             local_vision],
                  [empty, gallery, files, status, pref_md])

        def on_ai(mode, model, vision, lvision):
            import effects
            effects.save_settings(ai_mode=mode, claude_model=model, claude_vision=bool(vision),
                                  local_vision=bool(lvision))
            return gr.update(visible=mode == AI_MODES[2]), gr.update(visible=mode in (AI_MODES[0], AI_MODES[1]))

        def on_claude_save(key, model, vision):
            import effects
            import claude_ai
            key = (key or "").strip()
            if key and not key.startswith("sk-"):
                return gr.update(), "⚠️ Itu sepertinya bukan API key Anthropic (biasanya diawali `sk-ant-`)."
            effects.save_settings(claude_model=model, claude_vision=bool(vision))
            st = effects.load_settings()
            ok, msg = claude_ai.test_key(key or claude_ai.get_key(st.get("claude_key")), st.get("claude_workspace"))
            if key and (ok or "401" not in msg):
                effects.save_settings(claude_key=key)
            elif key:
                msg += " Key ini tidak disimpan."
            return gr.update(value=""), ("" if ok else "⚠️ ") + msg + "\n\n" + claude_status()

        _ai_in = [ai, claude_model, claude_vision, local_vision]
        for _c in _ai_in:
            _c.change(on_ai, _ai_in, [claude_box, local_box])
        claude_save.click(on_claude_save, [claude_key, claude_model, claude_vision], [claude_key, claude_msg])

        def on_rate(payload):
            import prefs
            try:
                d = json.loads(payload or "{}")
                if not d.get("id"):
                    return gr.update(), gr.update()
                return gr.update(value=prefs.rate(d["id"], int(d.get("r", 0))), visible=True), gr.update(visible=True)
            except Exception as e:
                return gr.update(value=f"⚠️ Penilaian gagal disimpan: {e}", visible=True), gr.update()

        def on_reset():
            import prefs
            prefs.reset()
            return gr.update(value=prefs.summary()), gr.update(visible=False)

        def on_load():
            import prefs
            has = bool(prefs._load()["ratings"])
            return gr.update(value=prefs.summary(), visible=has), gr.update(visible=has)

        demo.load(on_load, None, [pref_md, reset_pref])

        def on_queue_tick():
            import antrean
            md = antrean.status_md()
            return gr.update(value=md), gr.update(visible="Gagal dilanjutkan" in md)

        def on_queue_clear():
            import antrean
            antrean.clear_failed()
            return on_queue_tick()

        if hasattr(gr, "Timer"):
            gr.Timer(5).tick(on_queue_tick, None, [queue_md, queue_clear], show_progress="hidden")
        demo.load(on_queue_tick, None, [queue_md, queue_clear])
        queue_clear.click(on_queue_clear, None, [queue_md, queue_clear])
        rate_box.input(on_rate, rate_box, [pref_md, reset_pref])
        reset_pref.click(on_reset, None, [pref_md, reset_pref])
        folder_btn.click(C.open_folder, None, None)

    demo._ac_launch = {"theme": theme, "css": CSS + CARDS_CSS} if in_launch else {}
    return demo
