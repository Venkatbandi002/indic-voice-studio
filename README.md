# Indic Voice Studio

A Windows desktop voice assistant for spoken Telugu. The app uses an NVIDIA GPU for both speech models and saves conversations locally under the active prompt template.

**Microphone → AI4Bharat IndicConformer (Telugu) → Gemini API → AI4Bharat IndicF5 → Windows audio output**

## Quick start with an existing Indic installation

1. Open PowerShell in the project folder. If `.env` is absent, run `Copy-Item .env.example .env`. Open `.env` in a text editor and set `GEMINI_API_KEY` to your [Google AI Studio API key](https://aistudio.google.com/apikey). Keep the key in that local file. Set `GEMINI_MODEL` if you use a different Gemini model.
2. Point `HF_HOME` at the directory that contains your Hugging Face `hub` cache. Point `INDIC_ASR_CACHE` at the directory that contains `te/model.onnx` and `te/vocab.json`. The app also checks that directory's optional `runtime` folder for ONNX Runtime GPU. Forward slashes work in Windows paths in `.env`.

   ```dotenv
   HF_HOME=D:/Applications/Indic/hf-cache
   INDIC_ASR_CACHE=D:/Applications/Indic/voice_agent/models/indicconformer
   ```

3. Launch with your existing CUDA-enabled Python environment. Replace the example path if your environment lives elsewhere.

   ```powershell
   .\launch.cmd 'D:\Applications\Indic\.venv\Scripts\python.exe'
   ```

4. Open **Voice settings**, choose a reference WAV you have permission to use, and enter the exact words spoken in it. Save the voice, select a prompt template, then click **Start recording** and **Stop and send**. The app uses the default Windows microphone and playback device.

For a starter voice, get `PAN_F_HAPPY_00001.wav` from the [IndicF5 example recordings](https://huggingface.co/ai4bharat/IndicF5/tree/main/prompts) and use the matching `ref_text` from the [IndicF5 usage example](https://huggingface.co/ai4bharat/IndicF5#-usage). Keep the downloaded WAV on your computer and select it in **Voice settings**. Hugging Face may require sign-in and acceptance of the model's access terms.

## Fresh setup on Windows

Install 64-bit Python 3.10, Git, and an NVIDIA driver that supports CUDA 12.8. The commands below use PowerShell from the project folder.

```powershell
py -3.10 -m venv .venv
$studioPython = '.\.venv\Scripts\python.exe'
& $studioPython -m pip install torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128
& $studioPython -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Set `GEMINI_API_KEY` and run `.\launch.cmd`. Each speech model loads on first use. Missing model files download from Hugging Face and are cached under `models/` by default. To check Telugu transcription independently of Gemini, run the following with a clear Telugu WAV.

```powershell
& $studioPython -m indic_voice_studio.indic_asr 'D:\path\to\telugu.wav'
```

The command reports the ONNX Runtime execution provider. The app requires CUDA for both speech models. For an existing Python environment, use `onnxruntime-gpu` in the environment or point `INDIC_ASR_CACHE` at a cache with the working GPU runtime. ONNX Runtime's CPU and GPU distributions share the same Python import name.

## Prompt templates and memory

- **Assistant** is the single built-in template. **Copy prompt** opens its instructions as a starting point for a custom template.
- **New prompt** opens an empty editor. Name your template and enter the assistant's instructions. Select a custom template and use **Edit prompt** to change it. Renaming a template preserves its saved conversations.
- Each prompt template has its own saved conversations. Use **New chat** to start fresh, or choose an existing chat to resume it.
- **Replay reply** synthesizes the previous reply with the selected voice. The app saves that reply before playback so a speech failure doesn't require another Gemini request.

## Data and model credits

Speech recognition and synthesis run locally. Gemini receives the Telugu transcript, active prompt, and relevant conversation history. The app stores templates, the reference WAV path and its transcript, and chat history in `data/`. The Git ignore rules cover `.env`, `data/`, model caches, and common audio and model file extensions. `.env.example` shows the configuration fields.

- [AI4Bharat IndicConformerASR](https://github.com/AI4Bharat/IndicConformerASR) and the [Telugu CTC ONNX export](https://huggingface.co/sulabhkatiyar/indicconformer-120m-onnx/tree/16f1697/te)
- [AI4Bharat IndicF5](https://huggingface.co/ai4bharat/IndicF5)
- [Google Gemini API](https://ai.google.dev/gemini-api/docs)
