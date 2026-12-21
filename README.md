# Shipwreck Video Pipeline

Two formats: shipwreck documentaries (below) and [research-backed tier list videos](#tier-list-videos-research-backed).

Local, free automation for shipwreck documentaries: **research → script → fact-check → storyboard → narration → images → subtitles → editing → YouTube metadata**. It produces both a long-form video (16:9) and a Shorts video (9:16). It does not upload anything.

Everything runs on your own computer (tuned for an RX 7600 8 GB):

| Step | Tool | Hardware |
|---|---|---|
| Research | Wikipedia API (+ optional extra links) | internet |
| Script, scene prompts, YouTube text | Claude (your subscription, via Claude Code) or Ollama + Qwen3 | cloud / GPU + RAM |
| Images | stable-diffusion.cpp (Vulkan) + SDXL | GPU |
| Voice | Kokoro (ONNX) | CPU |
| Editing | FFmpeg | CPU / AMD encoder |

---

## Setup (Windows)

In PowerShell, in order:

### 1. Python, FFmpeg and a script writer (Claude or Ollama)
```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
```

**Option A: With your Claude subscription (default, best script quality)**
```powershell
irm https://claude.ai/install.ps1 | iex
claude          # open it once, sign in with your subscription, then /exit
```
`llm.provider: claude_code` is already set in `config.yaml`. The pipeline calls Claude Code in the background; usage counts against your subscription quota (a few requests per video). Set `claude_model: opus` to use the stronger model.

**Option B: Fully local and free (Ollama + Qwen)**
Set `llm.provider: ollama` in `config.yaml`, then:
```powershell
winget install Ollama.Ollama
```
Close and reopen the terminal, then:
```powershell
ollama pull qwen3:30b-a3b     # ~18 GB (recommended, works with 32 GB RAM)
# if it is too slow: ollama pull qwen3:8b  and set model: qwen3:8b in the config
```
On Windows, Ollama can use the RX 7600 through ROCm. While a model is running, check with `ollama ps` that it is using the GPU. If it shows CPU, try starting Ollama with the `OLLAMA_VULKAN=1` environment variable. The model used is set by `llm.model` in `config.yaml`.

### 2. Python environment
In this folder:
```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Kokoro voice model (~350 MB)
Download into the `models\kokoro\` folder:
- https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
- https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin

### 4. stable-diffusion.cpp (Vulkan)
1. Download the **`win-vulkan-x64`** zip of the latest release from https://github.com/leejet/stable-diffusion.cpp/releases.
2. Extract it into the `tools\sd\` folder. The executable is `sd-cli.exe` in current releases; if yours is named `sd.exe`, change the `images.sd_binary` line in `config.yaml`.

### 5. Image model
To start, SDXL (fits comfortably in 8 GB, OpenRAIL++ license that allows commercial use):
- Download `sd_xl_base_1.0.safetensors` from the `stabilityai/stable-diffusion-xl-base-1.0` page on Hugging Face and save it as `models\sd\sdxl.safetensors`.
- Download [`sdxl_vae.safetensors`](https://huggingface.co/madebyollin/sdxl-vae-fp16-fix/resolve/main/sdxl_vae.safetensors) (335 MB) into the same folder, keeping its name. SDXL's built-in VAE can produce black images; this fixed version avoids that.
- For a more consistent line/flat style, SDXL-based illustration models from Civitai also work. **Check that their license allows commercial use.**

To try **Z-Image Turbo** (higher quality, Apache 2.0), download its GGUF version and change the `images.args` line following the example in sd.cpp's `docs/z_image.md`. Example (flag names may change between versions):
```yaml
args: ["--diffusion-model", "models/sd/z_image_turbo-Q4_K.gguf", "--vae", "models/sd/ae.safetensors",
       "--llm", "models/sd/Qwen3-4B-Q4_K_M.gguf", "--cfg-scale", "1.0", "--steps", "8",
       "--diffusion-fa", "--offload-to-cpu"]
```

If image generation fails:
- `RAM weight capacity exceeded`: keep `--auto-fit off` in `images.args` (it is there by default).
- Two GPUs are listed (for example the one built into the CPU): uncomment the `images.env` line in `config.yaml` to use only the first.

---

## Usage

```powershell
.venv\Scripts\activate

# 1) Research + script, then stop and review
python -m shipwreck run "SS Andrea Doria" --until script
```
Under `projects\ss-andrea-doria\script\`:
- `long.md`: long-form video script (you can edit it)
- `shorts.md`: Shorts script
- `factcheck.md`, `factcheck_shorts.md`: claims in each script that don't match the sources. The fixes are applied automatically (the first versions are kept as `long_draft.md` and `shorts_draft.md`), but **always read them**; models make mistakes.

```powershell
# 2) Build the storyboard and review the prompts
python -m shipwreck run "SS Andrea Doria" --from storyboard --until storyboard
#    -> projects\ss-andrea-doria\storyboard\long.json (you can edit the prompts by hand)

# 3) Run the rest: voice, images, subtitles, editing, YouTube text
python -m shipwreck run "SS Andrea Doria" --from tts
```

Outputs go to `projects\ss-andrea-doria\output\`:
- `ss-andrea-doria_long.mp4`, `ss-andrea-doria_shorts.mp4`
- `youtube.md`: title ideas, description, chapter timestamps, sources, tags
- `thumbnail_base.png`: the most dramatic scene, as a thumbnail base
- `subtitles\long.srt`: subtitles to upload to YouTube separately

### Common commands
```powershell
# Get a different picture for scenes you don't like (then re-run assemble)
python -m shipwreck step images "SS Andrea Doria" --variant long --scenes 3 7
python -m shipwreck step assemble "SS Andrea Doria" --variant long

# Produce only the long-form video
python -m shipwreck run "SS Andrea Doria" --variant long

# After editing the script, update everything that depends on it
python -m shipwreck run "SS Andrea Doria" --from storyboard
```
Each step is skipped if its output is still up to date. After an edit, only what changed is redone: scenes whose text stayed the same keep their prompt and image, and editing a prompt in the storyboard regenerates just that image. `--force` redoes a step from scratch, including every image.

Changing `storyboard.style` or `images.args` (for example a new model) does not redo finished images on its own, because that can take hours. Run `--from storyboard --force` for a new style, or `--from images --force` for a new model.

### Quick test without a GPU
Set `images.engine: placeholder` in `config.yaml` to use simple test cards instead of generated images. That way you can test the voice and editing chain in a few minutes. Switch back to `sdcpp` and run again to replace the cards with real images. (Test cards made before this check existed are not recognised; use `--force` once for those projects.)

---

## Tier list videos (research-backed)

A second format for science-based tier lists, e.g. "Lean bulk methods" or "Fat loss supplements". The pipeline picks the items, finds studies on each one, ranks them, writes a light, funny script, and draws the tier board itself. **No GPU needed** for the visuals.

```
plan items -> PubMed + Semantic Scholar -> findings from abstracts -> tiers -> script -> fact-check
-> scenes -> drawn cards and tier board -> voice -> subtitles -> video -> YouTube text with references
```

```powershell
# 1) Research and ranking, then stop and review
python -m shipwreck run "Lean bulk methods" --format tierlist --until tiers
```
Check these in `projects\lean-bulk-methods\`:
- `research\plan.json`: the items and their PubMed queries. Edit it and run `research --force` to redo the search.
- `research\items.json`: the studies found for each item and the findings pulled from their abstracts
- `tiers\tiers.json`: every item's tier, reason and supporting PMIDs. **Move items or rewrite reasons here**, then continue. If the script is already written, rewrite it with `--from script --force`, or it will still describe the old ranking.

```powershell
# 2) Script + fact-check, then stop and read it
python -m shipwreck run "Lean bulk methods" --from script --until script
# 3) The rest (the format is remembered, no --format needed)
python -m shipwreck run "Lean bulk methods" --from storyboard
```

How it stays honest:
- Findings come **only from PubMed abstracts**, each tied to a PMID. Items with no relevant research go to a separate "Not enough evidence" row instead of being guessed.
- Hard rule: an item can't sit above its evidence (`tierlist.min_level`; by default S needs a systematic review or meta-analysis, A needs an RCT).
- The fact-checker compares the script against the abstracts and the tier decisions, and auto-revises both the long and the Shorts script, like the documentary format does.
- `youtube.md` lists every study (authors, year, title, journal, PMID, DOI) plus a not-medical-advice note.
- Limit: abstracts only, since most full texts are paywalled. Read `factcheck.md` and `factcheck_shorts.md`, and skim the key studies before you publish.

What the video shows: a title card, an "up next" card for each item, citation cards for its studies (design, title, authors, journal, year, finding, PMID), then the item's card dropping into its row on the board. Intro, recap and outro show the board. The Shorts video covers one item (`tierlist.shorts_item`).

Make it yours in `config.yaml` under `tierlist:`: tier names and colors, fonts, background, channel name, reveal order (best item last by default), sponsor slot (`sponsor.enabled` + `sponsor.text`), and `overrides` for a different voice, pacing or crossfade for this format only (default voice `af_heart`, slightly faster).

Optional keys: `ncbi_api_key` (free, raises PubMed from 3 to 10 requests/s) and `s2_api_key` (Semantic Scholar).

---

## Settings (`config.yaml`)
- `script.min_words / max_words`: video length range (the LLM picks based on the story; 150 words ≈ 1 min)
- `storyboard.style`: style appended to every image prompt (the channel's visual identity)
- `tts.voice`: `am_michael`, `bm_george`, `am_adam`, `bm_lewis`... try others from the Kokoro voice list
- `video.music`: royalty-free background music file (automatically ducked during narration)
- `video.burn_subtitles_*`: burn subtitles into the video
- `research.extra_urls`: extra source pages besides Wikipedia

## Folder structure
```
projects/<topic>/
  research/   facts.json, sources.md
  script/     long.md, shorts.md, factcheck.md, factcheck_shorts.md
  storyboard/ long.json, shorts.json
  audio/      per-scene wavs, narration.wav, timing.json
  images/     scene images
  subtitles/  .srt
  build/      intermediate clips
  output/     final videos, youtube.md, thumbnail_base.png
```

## Tests
```powershell
pip install pytest
python -m pytest tests
```
The tests use a fake LLM, silent narration and test cards, so they need FFmpeg but no GPU, models or internet.

## Known limitations / next steps
- The same ship is not guaranteed to look identical across scenes (style and a "visual bible" keep it close). A reference-image editing model could be added later.
- Parallax, wave/fog effect layers, route map animation and voice cloning (Chatterbox) are not implemented yet.
- If Wikipedia alone is not enough, add sources with `research.extra_urls`.
