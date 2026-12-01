# ViraOne AI Avatar: Deployment and Configuration Guide

This guide is for the developer who deploys and runs ViraOne on Smart4U's own RunPod account. It covers a first deployment, daily operation, and setting up a separate copy for a new customer. Everything runs on **one RunPod pod with one NVIDIA RTX 4090 GPU**.

## 1. What is in the package

| Item | What it is |
|---|---|
| `Ditto-Viraone-Live-Avatar-streaming/` | The complete source code: avatar service, voice agent, knowledge base, web pages, deployment scripts |
| `Ditto-Viraone-Live-Avatar-streaming/chatbot/assets/avatar_portrait.jpg` | The approved avatar portrait |
| `Ditto-Viraone-Live-Avatar-streaming/deploy/runpod/` | The deployment scripts: `setup.sh`, `set_key.sh`, `start.sh`, `check_pod.sh`, `push_private.sh` |
| `Ditto-Viraone-Live-Avatar-streaming/deploy/runpod/env.runpod.example` | The configuration template, with the settings approved in testing |
| `Widget/` | The website widget (`viraone-avatar-widget.html`) and its integration guide |
| This guide | Deployment, configuration, operation and troubleshooting |

No API keys are included. You add your own keys on the pod (section 4.4).

## 2. How it works

A visitor taps the avatar on the website and speaks. On the pod:

1. **LiveKit** (real-time audio and video server) receives the visitor's microphone.
2. **ElevenLabs Scribe** turns the speech into text in real time.
3. The **knowledge search** (BGE-M3 embeddings in an embedded Qdrant index) finds the relevant parts of the knowledge base.
4. **OpenAI gpt-4.1-mini** writes the answer, following the system prompt.
5. A **Polish pronunciation step** rewrites prices, phone numbers, addresses and brand names for the voice.
6. **ElevenLabs** speaks the answer (Eleven v3 Conversational).
7. **Ditto** (open-source talking-head model, TensorRT, on the GPU) animates the portrait in sync with the voice.
8. LiveKit streams the voice and the face back to the visitor's browser.

| Port | Service | Exposed as |
|---|---|---|
| 8080 | Web server: widget, test console, API | `https://<pod-id>-8080.proxy.runpod.net` |
| 7880 | LiveKit signalling | `https://<pod-id>-7880.proxy.runpod.net` |
| 70000 (TCP) | LiveKit call media | the pod's public IP, same port number outside |
| 22 (TCP) | SSH | the pod's public IP and mapped port |
| 8090 | Ditto avatar service | inside the pod only |

**One GPU serves one animated avatar call at a time.** A second visitor calling at the same moment gets a voice-only call (still photo, same voice and answers).

## 3. What you need

- A **RunPod** account with credit, and your SSH public key added in RunPod (Settings → SSH Public Keys).
- An **OpenAI API key** (your own; usage is billed to your OpenAI account).
- An **ElevenLabs API key** and the **voice IDs** you want to use (Voices → the voice → copy its ID).
- About **$0.89–0.91 per hour** of GPU time while the pod runs. A pod left running costs about $21 per day.

## 4. First deployment, step by step

### 4.1 Create the pod

In the RunPod console, **Deploy → Pods → GPU**:

| Setting | Value |
|---|---|
| GPU | NVIDIA GeForce **RTX 4090**, 1 GPU |
| Region | Europe, close to your users (e.g. EU-RO-1, EU-CZ-1, EUR-IS-2) |
| Template | **RunPod PyTorch 2.8** (`runpod-torch-v280`) |
| Container disk | **50 GB** |
| Volume disk | **60 GB**, mounted at `/workspace` |
| Expose HTTP ports | **8080, 7880** |
| Expose TCP ports | **22, 70000** |

The TCP port **70000** is required: calls carry their media over it, and RunPod maps ports of 70000 and above to the same number outside the pod.

**Check the CPU before setup.** The avatar's video encoding runs on the CPU. Old Intel Xeon Gold/Silver 61xx or 51xx CPUs (from 2017) are too slow and make the avatar lag. On the pod:

```
lscpu | grep "Model name"
```

AMD EPYC and AMD Ryzen CPUs worked well in testing. If you get an old Xeon, delete the pod and create another one. If you use `runpodctl` on your computer, `bash deploy/runpod/check_pod.sh <pod-id>` does this check for you.

If the pod still shows no SSH address after about 5 minutes, delete it and create a new one.

### 4.2 Upload the code

In the RunPod console, open the pod → **Connect** to find its SSH address, for example `ssh root@213.173.98.89 -p 10408`. From your computer:

```
scp -P <port> ViraOne_PoC_Handover.zip root@<pod-ip>:/workspace/
ssh -p <port> root@<pod-ip>
cd /workspace && python3 -m zipfile -e ViraOne_PoC_Handover.zip /workspace/
ls /workspace/Ditto-Viraone-Live-Avatar-streaming
```

The code must be at `/workspace/Ditto-Viraone-Live-Avatar-streaming` (the scripts expect this path).

### 4.3 Run the setup

```
mkdir -p /workspace/logs
cd /workspace/Ditto-Viraone-Live-Avatar-streaming
nohup bash deploy/runpod/setup.sh > /workspace/logs/setup.log 2>&1 &
tail -f /workspace/logs/setup.log
```

It installs everything and downloads the models: about **10 minutes in Europe**, up to 25 minutes elsewhere. It's finished when the log ends with **`SETUP DONE. Next:`** (the avatar's own "SETUP DONE" appears earlier; wait for the final one). It also creates `chatbot/.env` from the template with generated internal passwords.

### 4.4 Add your keys

Each command asks for the value with hidden input, so keys never appear on screen or in the shell history:

```
cd /workspace/Ditto-Viraone-Live-Avatar-streaming
bash deploy/runpod/set_key.sh OPENAI_API_KEY
bash deploy/runpod/set_key.sh ELEVENLABS_API_KEY
bash deploy/runpod/set_key.sh ELEVENLABS_VOICE_IDS
```

`ELEVENLABS_VOICE_IDS` is a comma-separated list: `<voice 1 id>,<voice 2 id>`. The first is the default; the widget shows them as "1" and "2" (never the IDs). The voices used in testing are listed in section 4.8.

**Keep the same widget key on every new pod.** The website's widget code contains a key (`data-key`). `start.sh` generates one on the first start. Write it down, and on any later pod set the same value **before** the first start, so the website never needs a new key:

```
bash deploy/runpod/set_key.sh WIDGET_ACCESS_KEY
```

### 4.5 Review the settings

`chatbot/.env` holds all settings. The important ones are already set to the values approved in testing:

| Setting | Value | Meaning |
|---|---|---|
| `LLM_MODEL` | `gpt-4.1-mini` | The language model |
| `ELEVENLABS_MODEL` | `eleven_v3_conversational` | The voice model (`eleven_flash_v2_5` is faster and uses half the credits, less natural) |
| `ECHO_AWARE_INTERRUPTIONS` | `true` | Ignores the avatar's own voice coming back from a phone speaker |
| `SPEAKERPHONE_SAFE_MODE` | `off` | `mobile` = on phones the microphone is ignored while the avatar speaks (fallback if echo is a problem) |
| `SCARD_SPOKEN_AS` | `Eskart` | How "SCARD" is written for the voice, so it says "Eskard" |
| `SESSION_MAX_SECONDS` | `600` | Maximum call length (10 minutes) |
| `SESSION_INACTIVITY_SECONDS` | `30` | The call ends after 30 s of silence |
| `SESSIONS_PER_VISITOR_PER_HOUR` | `20` | Calls per visitor per hour |
| `SESSIONS_PER_IP_PER_HOUR` | `60` | Calls per IP address per hour |
| `WIDGET_ALLOWED_ORIGINS` | `*` | Websites allowed to use the widget. For production, list your sites, e.g. `https://card.s4u.ag,https://s4u.ag` |
| `CLIENT_PROFILE_PATH` | `profiles/smart4u.json` | Contact buttons and fixed messages (section 6) |

After any change to `.env`, restart with `start.sh` (section 5.1).

### 4.6 Start

```
bash /workspace/Ditto-Viraone-Live-Avatar-streaming/deploy/runpod/start.sh
```

It starts the avatar service, LiveKit and the voice agent, then prints:

- **your private test console** (`/?access=...`): for you only, never share it;
- **the widget demo link** (`/widget?access=...`): safe to share for testing;
- **the widget settings** for the website: `data-server` and `data-key`.

On a brand-new pod the voice agent can take 5–6 minutes to load the first time, and `start.sh` may print *"the chatbot isn't ready yet"*. That isn't an error: wait until this prints `1`, and the system is ready:

```
grep -c "registered worker" /workspace/logs/chatbot.log
```

Then print the links yourself:

```
cd /workspace/Ditto-Viraone-Live-Avatar-streaming/chatbot
POD=$(tr '\0' '\n' < /proc/1/environ | grep ^RUNPOD_POD_ID= | cut -d= -f2)
echo "widget: https://$POD-8080.proxy.runpod.net/widget?access=$(grep ^WIDGET_ACCESS_KEY= .env | cut -d= -f2-)"
echo "console: https://$POD-8080.proxy.runpod.net/?access=$(grep ^WEB_ACCESS_PASSWORD= .env | cut -d= -f2-)"
```

### 4.7 Test

Open the widget link in Chrome, tap the circle, allow the microphone, and talk. Add `&viraone-timing` to the link to see the response times. The first check: the avatar greets you, its lips move with the voice, and it answers a question about your services.

### 4.8 Put the widget on your website

Follow `Widget/ViraOne-Widget-Integration-Guide.md`. On each new pod, only `data-server` changes (the pod's address); `data-key` stays the same if you keep the same widget key (section 4.4).

Voices used in testing: Voice 1 = your cloned voice (default) and Voice 2 = the female voice, both in your ElevenLabs account (Voices → copy the ID).

## 5. Daily operation

### 5.1 Start, restart and stop

- **Restart after a change** (settings, prompts, knowledge base): run `start.sh` again. It stops the old run first. **Any call in progress ends**, so check first that nobody is talking:

```
curl -s http://127.0.0.1:8090/health
```

`"busy":false` means no avatar call is active.

- **Stopping the pod** in RunPod keeps `/workspace` (code, models, `.env`), and you pay a little for the disk. After starting it again, run `start.sh`. The pod's public IP and ports can change, which `start.sh` handles.
- **Deleting the pod** removes everything. A new pod needs the full deployment again (section 4), about 15–20 minutes.

### 5.2 Logs

| File | Contents |
|---|---|
| `/workspace/logs/chatbot.log` | Calls, recognised speech, answer timings, errors |
| `/workspace/logs/ditto.log` | Avatar service, frames per second |
| `chatbot/tools/livekit/livekit-server.log` | Connections, browser, connection type |

Useful lines in `chatbot.log`: `received job request` (a call starts), `closing agent session` (a call ends), `reply timing` (response times), `avatar unavailable` (a second caller got voice only).

**Privacy:** for diagnosis, the log records what visitors say (`heard: ...` lines). For production, set `VOICE_AGENT_LOG_LEVEL = "WARNING"` in `chatbot/worker/config.py` and restart: the spoken text and the timing lines are no longer logged, while warnings and errors still are.

### 5.3 Costs

- GPU: RTX 4090 at about $0.89–0.91 per hour while the pod runs.
- OpenAI: about $0.005–0.01 per conversation minute.
- ElevenLabs: about $0.05–0.15 per conversation minute, depending on your plan and voice model; the largest cost.

## 6. Setting up a copy for a new customer

Each customer gets its own copy of the code on its **own pod**, with its own knowledge base, prompts, portrait and voices. Keep the Smart4U version unchanged as your stable baseline.

### 6.1 The files to change

| File (in `chatbot/`) | What it controls |
|---|---|
| `worker/stages/reasoning/knowledge_base/smart4u_core_pl.md` (and `_en`) | **Core facts**, always given to the model in full: services, prices, contact details, delivery times, portfolio |
| `worker/stages/reasoning/knowledge_base/smart4u_pl.md` (and `_en`) | **Detailed knowledge**, searched per question: service descriptions, FAQs |
| `worker/stages/reasoning/system_prompt_pl.txt` (and `_en`) | **Behaviour**: role, tone, sales rules, what it may and may not say or promise |
| `profiles/smart4u.json` | Contact buttons (phone, e-mail, WhatsApp), the decline message, the end-of-call messages |
| `assets/avatar_portrait.jpg` | The avatar's face: a clear, front-facing portrait photo, neutral expression, good light |
| `.env` → `ELEVENLABS_VOICE_IDS` | The customer's voices |

Keep the file names: the code loads these exact paths. Change their content.

### 6.2 Steps

1. Deploy a new pod as in section 4, with the same package.
2. Replace the files above with the customer's content.
3. Rebuild the knowledge index (needed after every knowledge-base change):

```
cd /workspace/Ditto-Viraone-Live-Avatar-streaming/chatbot
pkill -f "main.py web"; /workspace/venv-chatbot/bin/python main.py index-knowledge
bash /workspace/Ditto-Viraone-Live-Avatar-streaming/deploy/runpod/start.sh
```

The knowledge index can't be rebuilt while the voice agent runs (the index is locked), which is why the first command stops it.

4. Test with a fixed list of questions (prices, contact, typical customer questions, an off-topic question) and compare the answers with the knowledge base.

### 6.3 Recommendations from testing

- **Change one thing at a time** and re-test with the same questions. Small prompt changes can have unexpected effects: an example placed in a different spot made the avatar read out the phone number when asked "how to order", and abbreviations with full stops caused mid-sentence pauses in the voice.
- **Core facts must be complete and exact**: every price, phone number, e-mail and delivery time the avatar may say. The model is told not to invent facts, so anything missing it will refer to the team.
- **Write for the voice**: short sentences, no tables or long lists in the knowledge base, numbers as the customer should hear them.
- **Brand names** that the voice mispronounces can be written phonetically in the pronunciation step (`worker/livekit/spoken_text.py`), the way SCARD is handled.
- Structuring a raw customer document into a reliable knowledge base is the part that takes the most work and has the most effect on answer quality.

## 7. Known limits of the PoC

- **One animated avatar call per GPU.** A second simultaneous caller gets voice only.
- **No speaker identification.** Other people talking near the visitor's microphone, or a TV, can interrupt the avatar.
- **Short replies spoken over the avatar** that repeat its own words can occasionally be treated as echo and ignored.
- **Response time** depends partly on OpenAI's current load: on the server, the voice starts on average 1.1–1.5 s after the visitor's question; the face follows about 1 s after the voice.
- **Phones:** the visitor must allow the microphone; in-app browsers (e.g. inside LinkedIn) can block it. Use Chrome or Safari.
- **Supported browsers:** Chrome and Edge on desktop, Safari on iPhone, Chrome on Android.

## 8. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `start.sh`: "This pod has no symmetric TCP port" | The pod was created without TCP port 70000. Create a new pod with it (section 4.1). |
| `start.sh`: "the chatbot isn't ready yet" | Normal on a new pod; wait for `registered worker` (section 4.6). |
| `start.sh`: "the chatbot stopped" | See the last lines of `/workspace/logs/chatbot.log`; most often a missing or wrong API key. |
| The widget says the server is unreachable | Wrong `data-server`, the pod is stopped, or the site isn't in `WIDGET_ALLOWED_ORIGINS`. |
| Voice but no face (still photo) | Another call is active on this GPU, or the portrait file is missing. |
| The avatar lags or the lips drift | Slow CPU (check `lscpu`), or the server is far from the users; use a European pod. |
| The call connects and drops at once on a phone | Microphone permission blocked; allow it in the browser's site settings. |
| `index-knowledge` fails with "already accessed by another instance" | The voice agent is running: stop it first (section 6.2). |
| Setup fails while installing packages | Re-run `setup.sh`: finished steps are skipped. The package versions are pinned to ones verified on 21 Nov 2026. |
