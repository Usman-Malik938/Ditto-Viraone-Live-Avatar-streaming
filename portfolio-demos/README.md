# Portfolio demos

Standalone showcase personas on the same real-time pipeline (Ditto lip-sync avatar, LiveKit voice agent, knowledge
search, OpenAI, ElevenLabs). This branch (`portfolio-demos`) keeps `main`, the version handed over to the client,
untouched: with `DEMO_DIR` unset, the pipeline behaves exactly as on `main`.

| Demo | Persona | Status |
|---|---|---|
| `01_restaurant_harry/` | Harry, order taker at The Copper Fork Bistro | knowledge base, prompt, live receipt page ready |
| `02_real_estate_jennifer/` | Jennifer, representative at Oak & Stone Realty | portrait only; next |

## A demo folder

| File | What it is |
|---|---|
| `demo.json` | Persona name, business, greeting, the "no matching knowledge" instruction, avatar size on the page |
| `knowledge/core_en.md` | Core facts, given to the model with every answer (menu and prices, listings) |
| `knowledge/knowledge_en.md` | Detailed knowledge, searched per question (`##` section, `###` topic, `> ` example questions) |
| `system_prompt_en.txt` | The persona and its rules (`{core_facts}` and `{knowledge_passages}` are filled in per reply) |
| `profile.json` | Contact button and the fixed messages (off-topic, end of call) |
| `state_prompt.txt` | How to turn the conversation into the page's live state (the order, the viewing) |
| `portrait.jpg` | The face Ditto animates |
| `ui/index.html` | The demo page; `{{WIDGET}}` is replaced with the avatar widget by the server |

## Run a demo on the pod

Deploy as usual (`deploy/runpod/setup.sh`, keys, `start.sh`) from this branch, then in `chatbot/.env`:

```
DEMO_DIR=../portfolio-demos/01_restaurant_harry
DEFAULT_LANGUAGE_CODE=en
ELEVENLABS_VOICE_IDS=<Harry's English voice id>
ELEVENLABS_MODEL=eleven_flash_v2_5
```

Rebuild the knowledge index for the demo, then start:

```
cd /workspace/Ditto-Viraone-Live-Avatar-streaming/chatbot
pkill -f "main.py web"; /workspace/venv-chatbot/bin/python main.py index-knowledge
bash /workspace/Ditto-Viraone-Live-Avatar-streaming/deploy/runpod/start.sh
```

Open `https://<pod-id>-8080.proxy.runpod.net/demo?access=<WIDGET_ACCESS_KEY>`. To switch persona, change `DEMO_DIR` and
the voice, rebuild the index and restart (any call in progress ends).

Design check without a pod: serve `portfolio-demos/` with any static server and open
`01_restaurant_harry/ui/index.html?preview=1` (a filled-in example order).

## How the live receipt works

After each reply has played, a background call (`chatbot/worker/livekit/demo_state.py`) reads the conversation with
`state_prompt.txt` and sends JSON on the `demo.state` text stream. The page draws the receipt from it and adds up the
totals itself. It never sits in the speech path, so it doesn't slow the avatar down. Captions come from LiveKit's own
`lk.transcription` stream.
