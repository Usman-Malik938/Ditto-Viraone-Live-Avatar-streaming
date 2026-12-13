"""Portfolio demos: after each reply, reads the conversation and sends the demo's live state (the order being taken, the
viewing being booked) to the demo page as JSON on config.DEMO_STATE_TOPIC.

It runs in the background, after the reply has played, so it never slows the voice. The demo folder's
state_prompt.txt describes the JSON to produce; {core_facts} in it is replaced with the demo's core facts (the menu
or the listings), so prices come from the knowledge base, not from the model's memory."""
import asyncio
import json
import logging
import time

from worker import config

logger = logging.getLogger(__name__)


class DemoStatePublisher:
    def __init__(self, room, conversation_session):
        self.room = room
        self.conversation_session = conversation_session
        self.state_prompt = config.DEMO_STATE_PROMPT_PATH.read_text(encoding="utf-8").replace(
            "{core_facts}", conversation_session.core_facts)
        self.latest_request = 0
        self.pending = set()

    def update(self, history):
        """history: the conversation as heard ({"role", "content"} dicts). Only the newest update is sent."""
        if not history:
            return
        self.latest_request += 1
        task = asyncio.create_task(self.extract_and_send(self.latest_request, list(history)))
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)

    async def extract_and_send(self, request_number, history):
        started_at = time.perf_counter()
        try:
            state = await asyncio.get_running_loop().run_in_executor(None, self.extract, history)
        except Exception as error:
            logger.warning("demo state: extraction failed: %s", error)
            return
        if request_number != self.latest_request:
            return  # a newer turn has already asked for a fresher state
        try:
            await self.room.local_participant.send_text(json.dumps(state), topic=config.DEMO_STATE_TOPIC)
            logger.info("demo state sent in %.2f s", time.perf_counter() - started_at)
        except Exception as error:
            logger.warning("demo state: could not send it to the page: %s", error)

    def extract(self, history):
        transcript = "\n".join(
            ("Customer" if message["role"] == "user" else "Assistant") + ": " + message["content"] for message in history)
        options = dict(self.conversation_session.completion_options)
        options["max_completion_tokens"] = 800
        response = self.conversation_session.language_model_client.chat.completions.create(
            messages=[{"role": "system", "content": self.state_prompt},
                      {"role": "user", "content": "Conversation so far:\n" + transcript}],
            response_format={"type": "json_object"},
            **options,
        )
        return json.loads(response.choices[0].message.content or "{}")
