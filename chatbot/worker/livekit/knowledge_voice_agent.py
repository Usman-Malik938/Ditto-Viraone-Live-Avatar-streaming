import asyncio
import logging
import time

from livekit.agents import Agent, llm

from worker import config
from worker.livekit.echo_guard import ECHO_TAIL_SECONDS, EchoGuard, words_of
from worker.livekit.reply_timeline import ReplyTimeline
from worker.livekit.spoken_text import SpokenTextRewriter


logger = logging.getLogger(__name__)

class KnowledgeVoiceAgent(Agent):
    """The LiveKit agent for one call. LiveKit handles listening, turn-taking, interruptions and speech; the reply text
    comes from the reasoning stage, so voice and typed chat answer from the same knowledge base and prompt.
    The conversation session is shared with the test console tab when the call comes from there, so a call picks up
    the typed conversation and typing after the call picks up what was said."""

    def __init__(self, reasoning_stage, conversation_session, speak_greeting, reply_details_publisher, avatar_call=None,
                 demo_state_publisher=None):
        # The system prompt is built per reply by the conversation session, so LiveKit's instructions stay unused.
        super().__init__(instructions="", chat_ctx=self.build_chat_context(conversation_session.history))
        self.reasoning_stage = reasoning_stage
        self.conversation_session = conversation_session
        self.speak_greeting = speak_greeting
        self.reply_details_publisher = reply_details_publisher
        self.avatar_call = avatar_call
        self.demo_state_publisher = demo_state_publisher
        self.reply_timeline = ReplyTimeline()
        self.user_speech_ended_at = None
        self.last_reply_delivered_at = time.perf_counter()
        self.echo_guard = EchoGuard() if config.ECHO_AWARE_INTERRUPTIONS else None
        self.agent_stopped_speaking_at = 0.0
        self.utterance_during_agent = False
        self.interrupted_this_utterance = False

    def build_chat_context(self, history):
        chat_context = llm.ChatContext()
        for message in history:
            chat_context.add_message(role=message["role"], content=message["content"])
        return chat_context

    async def on_enter(self):
        self.session.on("user_state_changed", self.handle_user_state_change)
        self.session.on("close", self.handle_session_close)
        self.session.on("agent_false_interruption", self.log_false_interruption)
        self.session.on("agent_state_changed", self.log_interruption)
        self.session.on("user_input_transcribed", self.handle_transcript)
        if self.speak_greeting:
            self.session.say(self.conversation_session.language.greeting)
        # While the greeting plays: open the LLM connection and warm the knowledge search for a faster first answer.
        asyncio.get_running_loop().run_in_executor(None, self.conversation_session.prewarm)

    def log_interruption(self, state_change):
        """An answer cut short: the agent went from speaking straight to listening because the visitor made a sound."""
        if state_change.old_state == "speaking":
            self.agent_stopped_speaking_at = time.monotonic()
        if state_change.old_state == "speaking" and state_change.new_state == "listening":
            speech = self.session.current_speech
            if speech is not None and speech.interrupted:
                logger.info("answer interrupted by the visitor's microphone")

    def log_false_interruption(self, event):
        logger.info("false interruption: a sound stopped the answer but no words followed")

    def handle_user_state_change(self, state_change):
        if state_change.old_state == "speaking" and state_change.new_state != "speaking":
            self.user_speech_ended_at = time.perf_counter()
        if state_change.new_state == "speaking":
            # Speech that starts while the avatar talks (or right after) may be its own voice from the speaker.
            self.utterance_during_agent = (self.session.agent_state == "speaking"
                                           or time.monotonic() - self.agent_stopped_speaking_at < ECHO_TAIL_SECONDS)
            self.interrupted_this_utterance = False

    def handle_transcript(self, event):
        """Logs every sentence heard (for diagnosis) and, with echo-aware interruptions, decides whether speech heard
        while the avatar talks is its own voice (ignored) or the visitor (the avatar stops and listens)."""
        if self.echo_guard is None or not self.utterance_during_agent:
            if event.is_final:
                logger.info("heard: %r", event.transcript)
            return
        echo = self.echo_guard.is_echo(event.transcript)
        if event.is_final:
            if echo:
                self.echo_guard.remember_echo(event.transcript)
                logger.info("heard during the avatar's speech, ignored as its own voice: %r", event.transcript)
            else:
                logger.info("heard during the avatar's speech, the visitor: %r", event.transcript)
        if (not echo and not self.interrupted_this_utterance and self.session.agent_state == "speaking"
                and len(words_of(event.transcript)) >= config.MIN_INTERRUPTION_WORDS):
            self.interrupted_this_utterance = True
            logger.info("answer stopped: the visitor spoke over the avatar: %r", event.transcript)
            try:
                self.session.interrupt(force=True)
            except Exception as error:
                logger.warning("could not stop the answer: %s", error)

    def handle_session_close(self, close_event):
        """The agent's own context, not the session's: only the agent's includes the typed turns it started with."""
        self.conversation_session.replace_history(self.heard_history(self.chat_ctx))

    def heard_history(self, chat_ctx):
        """User and agent messages as they were actually said; LiveKit cuts an interrupted reply to the words spoken."""
        history = []
        for message in chat_ctx.messages():
            if message.role == "user" and self.echo_guard is not None and self.echo_guard.was_echo(message.text_content or ""):
                continue  # the avatar's own voice heard back, not something the visitor said
            if message.role in ("user", "assistant") and message.text_content:
                history.append({"role": message.role, "content": message.text_content})
        return history

    async def llm_node(self, chat_ctx, tools, model_settings):
        """chat_ctx ends with the user's new message; everything before it is what was said and heard so far."""
        last_message = chat_ctx.messages()[-1] if chat_ctx.messages() else None
        if (self.echo_guard is not None and last_message is not None and last_message.role == "user"
                and self.echo_guard.was_echo(last_message.text_content or "")):
            logger.info("not answering the avatar's own voice: %r", last_message.text_content)
            return
        history = self.heard_history(chat_ctx)
        if not history or history[-1]["role"] != "user":
            return
        user_message = history.pop()["content"]
        self.conversation_session.replace_history(history)
        speech_ended_at = None
        if self.user_speech_ended_at is not None and self.user_speech_ended_at > self.last_reply_delivered_at:
            speech_ended_at = self.user_speech_ended_at
        reply_timeline = ReplyTimeline(user_message, speech_ended_at)
        self.reply_timeline = reply_timeline
        reply_stream = self.reasoning_stage.stream_live_reply(self.conversation_session, history, user_message,
                                                              reply_timeline.note_passages)
        stop_after_question = config.DEMO_DIR is not None and config.DEMO_SETTINGS.get("stop_after_question", True)
        async for text in reply_stream:
            reply_timeline.note_text()
            if stop_after_question and "?" in text:
                # Portfolio demos: a reply ends at its first question, so a small model can't go on to answer it itself.
                yield text[:text.index("?") + 1]
                return
            yield text

    async def tts_node(self, text, model_settings):
        """LiveKit's own TTS step, wrapped to time it against the LLM and to rewrite the text for the voice only
        (numbers, phone numbers, addresses, "Eskard"; see spoken_text.py). The visitor's transcript keeps the original."""
        reply_timeline = self.reply_timeline
        if self.avatar_call is not None:
            self.avatar_call.report_first_face_frame_to(reply_timeline.note_face_frame)
        text_input = TrackedTextInput(text, SpokenTextRewriter(self.conversation_session.language.code),
                                      self.echo_guard.note_spoken if self.echo_guard is not None else None)
        async for audio_frame in Agent.default.tts_node(self, text_input.stream(), model_settings):
            reply_timeline.note_audio(text_input.still_arriving)
            yield audio_frame
        reply_timeline.log_streaming_summary()

    async def transcription_node(self, text, model_settings):
        """The reply text as the user receives it. The reply's details go to the page once the reply has finished
        playing (or was cut off): the text is done well before the voice, and with the avatar before the face."""
        reply_timeline = self.reply_timeline
        speech_handle = self.session.current_speech
        finished = False
        said = []
        try:
            async for text_piece in Agent.default.transcription_node(self, text, model_settings):
                said.append(text_piece if isinstance(text_piece, str) else getattr(text_piece, "text", ""))
                yield text_piece
            finished = True
        finally:
            if config.DEMO_DIR is not None and said:
                logger.info("said: %r", "".join(said))  # portfolio demos only: the reply, for diagnosis
            if reply_timeline.has_reply_text():
                self.publish_details_after_playout(speech_handle, reply_timeline, finished)

    def publish_details_after_playout(self, speech_handle, reply_timeline, text_finished):
        def publish(finished_handle=None):
            self.last_reply_delivered_at = time.perf_counter()
            interrupted = not text_finished
            if finished_handle is not None:
                interrupted = finished_handle.interrupted
            self.reply_details_publisher.publish(reply_timeline.build_details(interrupted=interrupted))
            if self.demo_state_publisher is not None:
                self.demo_state_publisher.update(self.heard_history(self.chat_ctx))

        if speech_handle is None:
            publish()
            return
        speech_handle.add_done_callback(publish)


class TrackedTextInput:
    """Passes the reply text to the TTS, rewritten for speaking, and records whether more text is still coming."""

    def __init__(self, text, rewriter, on_spoken=None):
        self.text = text
        self.rewriter = rewriter
        self.on_spoken = on_spoken  # remembers what the avatar says, to recognise its own voice in the microphone
        self.still_arriving = True

    async def stream(self):
        async for chunk in self.text:
            spoken = self.rewriter.feed(chunk)
            if spoken:
                self.note(spoken)
                yield spoken
        remainder = self.rewriter.flush()
        if remainder:
            self.note(remainder)
            yield remainder
        self.still_arriving = False

    def note(self, spoken):
        if self.on_spoken is not None:
            self.on_spoken(spoken)
