# Indic Voice Studio

A local Windows voice studio for spoken Telugu. Talk to the assistant or turn a script into a WAV with the selected voice. The app uses an NVIDIA GPU for both speech models and saves voice presets and conversations locally.

**Microphone → AI4Bharat IndicConformer (Telugu) → selected LLM provider → AI4Bharat IndicF5 → audio output**

## Windows desktop studio

Install the desktop dependency into the same Python environment you use to launch the studio.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
.\launch.cmd
```

`launch.cmd` opens a standalone window using [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/). The Python backend listens on a loopback address and serves the same interface and audio tools in either mode. The voice monitor's rotating dot sphere reacts to microphone input and speech playback. Allow microphone access when the desktop host prompts you. The app opens in your default browser if the desktop dependency or runtime is unavailable.

In **LLM provider**, choose Gemini, OpenAI, OpenRouter, Anthropic Claude, or Groq. Put the provider key in the project's `.env` file and restart the launcher. Change **Model ID** and click **Save** to retain a model choice for each provider. Select only a provider you intend to send your current conversation context to. Audio and voice references stay on the computer, and the **Text to speech** workspace runs without a cloud key.

The provider variables are `GEMINI_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, and `GROQ_API_KEY`. Run `launch.cmd --browser` for the browser version or `launch.cmd --tkinter` for the legacy interface.

## Quick start with an existing Indic installation

1. Open PowerShell in the project folder. If `.env` is absent, run `Copy-Item .env.example .env`. Open `.env` in a text editor and add your chosen provider's key. For Gemini, set `GEMINI_API_KEY` to your [Google AI Studio API key](https://aistudio.google.com/apikey). Keep keys in that local file.
2. Point `HF_HOME` at the directory that contains your Hugging Face `hub` cache. Point `INDIC_ASR_CACHE` at the directory that contains `te/model.onnx` and `te/vocab.json`. The app also checks that directory's optional `runtime` folder for ONNX Runtime GPU. Forward slashes work in Windows paths in `.env`.

   ```dotenv
   HF_HOME=D:/Applications/Indic/hf-cache
   INDIC_ASR_CACHE=D:/Applications/Indic/voice_agent/models/indicconformer
   ```

3. Launch with your existing CUDA-enabled Python environment. Replace the example path if your environment lives elsewhere.

   ```powershell
   .\launch.cmd 'D:\Applications\Indic\.venv\Scripts\python.exe'
   ```

4. Set up a reference recording with **New voice** or **Edit voice**, select a prompt template, then use the conversation recorder. Choose **Text to speech** for script generation and WAV export without an LLM call.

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

Run `.\launch.cmd`. The app starts loading a cached IndicF5 model in the background. Missing model files download on first use and are cached under `models/` by default. To check Telugu transcription independently of the LLM provider, run the following with a clear Telugu WAV.

```powershell
& $studioPython -m indic_voice_studio.indic_asr 'D:\path\to\telugu.wav'
```

The command reports the ONNX Runtime execution provider. The app requires CUDA for both speech models. For an existing Python environment, use `onnxruntime-gpu` in the environment or point `INDIC_ASR_CACHE` at a cache with the working GPU runtime. ONNX Runtime's CPU and GPU distributions share the same Python import name.

## Record and manage voice presets

1. Click **New voice**, give the preset a name, and click **Record reference**. Use the mic level meter to spot clipping. Speak clearly in Telugu for 4–8 seconds, then click **Stop recording**. The recorder stops automatically after 15 seconds.
2. IndicConformer fills the transcript field locally. Listen with **Play reference**. To remove unwanted audio, adjust the start and end controls, click **Apply trim**, and transcribe the trimmed clip again.
3. Correct the transcript to match the exact spoken words, then click **Save voice**. Choose a saved voice from **Voice preset** or use **Edit voice** to update it.
4. To use an existing file, click **Choose WAV** and select a recording you have permission to use. Click **Transcribe Telugu** for a Telugu recording or enter the exact words yourself.

Recorded and trimmed WAVs are saved under `data/reference-audio/` when you save the preset. Reference transcription runs without a Gemini API key.

## Generate and export speech

Choose a voice preset and open **Text to speech**. Enter your script and click **Generate speech**. The result appears as a waveform and can be replayed or exported as a 24 kHz PCM WAV. Script synthesis runs locally without Gemini. When the model is already cached, the app starts loading IndicF5 in the background.

## Prompt templates and memory

- **Assistant** is the single built-in template. **Copy prompt** opens its instructions as a starting point for a custom template.
- **New prompt** opens an empty editor. Name your template and enter the assistant's instructions. Select a custom template and use **Edit prompt** to change it. Renaming a template preserves its saved conversations.
- Each prompt template has its own saved conversations. Use **New chat** to start fresh, or choose an existing chat to resume it.
- **Replay reply** reuses the latest generated audio when the reply and voice match. If the audio is no longer in memory, it synthesizes the reply with the selected voice. The app saves the text before playback.

## Data and model credits

Speech recognition and synthesis run locally. The selected provider receives the transcript or typed message, active prompt, and relevant conversation history. The app stores provider and model selections, templates, reference WAV paths and transcripts, and chat history in `data/`. The Git ignore rules cover `.env`, `data/`, model caches, and common audio and model file extensions. `.env.example` shows the configuration fields.

- [AI4Bharat IndicConformerASR](https://github.com/AI4Bharat/IndicConformerASR) and the [Telugu CTC ONNX export](https://huggingface.co/sulabhkatiyar/indicconformer-120m-onnx/tree/16f1697/te)
- [AI4Bharat IndicF5](https://huggingface.co/ai4bharat/IndicF5)
- [Google Gemini API](https://ai.google.dev/gemini-api/docs)
