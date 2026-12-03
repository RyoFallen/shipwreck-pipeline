# Shipwreck Video Pipeline

Gemi kazası belgeselleri için yerel ve ücretsiz otomasyon: **araştırma → senaryo → doğruluk kontrolü → sahne planı → seslendirme → görseller → altyazı → montaj → YouTube metni**. Hem uzun video (16:9) hem Shorts (9:16) üretir. Yükleme yapmaz.

Hepsi senin bilgisayarında çalışır (RX 7600 8 GB için ayarlandı):

| Adım | Araç | Donanım |
|---|---|---|
| Araştırma | Wikipedia API (+ istersen ek linkler) | internet |
| Senaryo, sahne promptları, YouTube metni | Claude (aboneliğin, Claude Code ile) ya da Ollama + Qwen3 | bulut / GPU + RAM |
| Görsel | stable-diffusion.cpp (Vulkan) + SDXL | GPU |
| Ses | Kokoro (ONNX) | CPU |
| Montaj | FFmpeg | CPU / AMD encoder |

---

## Kurulum (Windows)

PowerShell'de sırayla:

### 1. Python, FFmpeg ve senaryo yazarı (Claude ya da Ollama)
```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
```

**Seçenek A: Claude aboneliğinle (varsayılan, en iyi senaryo kalitesi)**
```powershell
irm https://claude.ai/install.ps1 | iex
claude          # bir kez açıp aboneliğinle giriş yap, sonra /exit
```
`config.yaml` içinde `llm.provider: claude_code` zaten ayarlı. Pipeline Claude Code'u arka planda çağırır; kullanım abonelik kotandan düşer (video başına birkaç istek). `claude_model: opus` ile daha güçlü modeli seçebilirsin.

**Seçenek B: Tamamen yerel ve ücretsiz (Ollama + Qwen)**
`config.yaml` içinde `llm.provider: ollama` yap, sonra:
```powershell
winget install Ollama.Ollama
```
Terminali kapatıp aç, sonra:
```powershell
ollama pull qwen3:30b-a3b     # ~18 GB (önerilen, 32 GB RAM ile çalışır)
# çok yavaş kalırsa: ollama pull qwen3:8b  ve config'te model: qwen3:8b
```
Ollama Windows'ta RX 7600'ü ROCm ile kullanabiliyor. Bir model çalışırken `ollama ps` ile GPU kullandığını kontrol et. CPU görünüyorsa Ollama'yı `OLLAMA_VULKAN=1` ortam değişkeniyle başlatmayı dene. Hangi modeli kullanacağını `config.yaml` içindeki `llm.model` belirler.

### 2. Python ortamı
Bu klasörde:
```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Kokoro ses modeli (~350 MB)
`models\kokoro\` klasörüne indir:
- https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
- https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin

### 4. stable-diffusion.cpp (Vulkan)
1. https://github.com/leejet/stable-diffusion.cpp/releases adresinden en son sürümün **`win-vulkan-x64`** zip dosyasını indir.
2. `tools\sd\` klasörüne çıkar. İçindeki çalıştırılabilir dosyanın adı `sd.exe` ya da `sd-cli.exe` olabilir; `config.yaml` içindeki `images.sd_binary` satırını buna göre ayarla.

### 5. Görsel modeli
Başlangıç için SDXL (8 GB'a rahat sığar, ticari kullanıma izin veren OpenRAIL++ lisansı):
- `sd_xl_base_1.0.safetensors` dosyasını Hugging Face'teki `stabilityai/stable-diffusion-xl-base-1.0` sayfasından indir, `models\sd\sdxl.safetensors` olarak kaydet.
- Daha tutarlı çizgi/flat stil için Civitai'deki SDXL tabanlı illüstrasyon modelleri de kullanılabilir. **Lisansında ticari kullanıma izin verildiğini kontrol et.**

**Z-Image Turbo** (daha kaliteli, Apache 2.0) denemek istersen GGUF sürümünü indirip `images.args` satırını sd.cpp'nin `docs/z_image.md` sayfasındaki örneğe göre değiştir. Örnek (bayrak adları sürüme göre değişebilir):
```yaml
args: ["--diffusion-model", "models/sd/z_image_turbo-Q4_K.gguf", "--vae", "models/sd/ae.safetensors",
       "--llm", "models/sd/Qwen3-4B-Q4_K_M.gguf", "--cfg-scale", "1.0", "--steps", "8",
       "--diffusion-fa", "--offload-to-cpu"]
```

---

## Kullanım

```powershell
.venv\Scripts\activate

# 1) Araştırma + senaryo, sonra dur ve kontrol et
python -m shipwreck run "SS Andrea Doria" --until script
```
`projects\ss-andrea-doria\script\` altında:
- `long.md`: uzun video senaryosu (düzenleyebilirsin)
- `shorts.md`: Shorts senaryosu
- `factcheck.md`: kaynaklarla uyuşmayan iddiaların listesi. **Mutlaka oku**, yerel modeller hata yapabilir.

```powershell
# 2) Sahne planını çıkar, promptları kontrol et
python -m shipwreck run "SS Andrea Doria" --from storyboard --until storyboard
#    -> projects\ss-andrea-doria\storyboard\long.json (promptları elle düzenleyebilirsin)

# 3) Gerisini çalıştır: ses, görseller, altyazı, montaj, YouTube metni
python -m shipwreck run "SS Andrea Doria" --from tts
```

Çıktılar `projects\ss-andrea-doria\output\` altında:
- `ss-andrea-doria_long.mp4`, `ss-andrea-doria_shorts.mp4`
- `youtube.md`: başlık önerileri, açıklama, bölüm zaman damgaları, kaynaklar, etiketler
- `thumbnail_base.png`: thumbnail için en dramatik sahne
- `subtitles\long.srt`: YouTube'a ayrı yüklemek için altyazı

### Sık kullanılanlar
```powershell
# Beğenmediğin sahnelerin görselini yeniden üret (sonra assemble'ı tekrar çalıştır)
python -m shipwreck step images "SS Andrea Doria" --variant long --scenes 3 7 --force
python -m shipwreck step assemble "SS Andrea Doria" --variant long

# Sadece uzun videoyu üret
python -m shipwreck run "SS Andrea Doria" --variant long

# Senaryoyu düzenledikten sonra ses ve sonrasını yeniden üret
python -m shipwreck run "SS Andrea Doria" --from storyboard --force
```
Her adım çıktısını dosyaya yazar ve zaten varsa atlar; `--force` ile yeniden üretir.

### GPU olmadan hızlı deneme
`config.yaml` içinde `images.engine: placeholder` yaparsan görseller yerine basit test kartları kullanılır. Böylece ses ve montaj zincirini birkaç dakikada deneyebilirsin.

---

## Ayarlar (`config.yaml`)
- `script.min_words / max_words`: video uzunluk aralığı (LLM hikayeye göre seçer, 150 kelime ≈ 1 dk)
- `storyboard.style`: tüm görsellere eklenen stil (kanalın görsel kimliği)
- `tts.voice`: `am_michael`, `bm_george`, `am_adam`, `bm_lewis`... Kokoro ses listesine bakarak deneyebilirsin
- `video.music`: telifsiz arka plan müziği dosyası (konuşma sırasında otomatik kısılır)
- `video.burn_subtitles_*`: altyazıyı videoya göm
- `research.extra_urls`: Wikipedia dışında ek kaynak sayfaları

## Klasör yapısı
```
projects/<konu>/
  research/  facts.json, sources.md
  script/    long.md, shorts.md, factcheck.md
  storyboard/ long.json, shorts.json
  audio/     sahne wav'ları, narration.wav, timing.json
  images/    sahne görselleri
  subtitles/ .srt
  build/     ara klipler
  output/    final videolar, youtube.md, thumbnail_base.png
```

## Bilinen sınırlar / sonraki adımlar
- Aynı geminin sahneler arasında birebir aynı görünmesi garanti değil (stil ve "visual bible" ile yaklaştırılıyor). İleride referans görselli düzenleme modeli eklenebilir.
- Parallax, dalga/sis efekt katmanları, rota haritası animasyonu ve klon ses (Chatterbox) henüz yok.
- Wikipedia tek başına yetersiz kalırsa `research.extra_urls` ile kaynak ekle.
