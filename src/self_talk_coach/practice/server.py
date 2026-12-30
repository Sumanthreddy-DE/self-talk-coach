"""Single-user practice API. Blocking provider calls run in FastAPI's worker pool."""

import asyncio
import random
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal, get_args
from uuid import uuid4

import uvicorn
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ValidationError

from self_talk_coach.conversation.config import ConfigError
from self_talk_coach.conversation.partner import ChatClient, OpenAIChatClient
from self_talk_coach.conversation.stt import DeepgramTranscriber
from self_talk_coach.conversation.tts import EdgeVoice

from . import coach
from .answers import add_answers, load_answers
from .config import PracticeConfig
from .corpus import load_corpus
from .gate import add_gate
from .german import Sentence, load_sentences, spoken
from .login import Login
from .questions import Prompt, Translations, build_prompts, load_asks
from .store import PracticeStore, atomic_write_bytes, atomic_write_text
from .topic_map import arrange, load_topic_map

Language = Literal["en", "de"]
Mode = Literal["say", "listen"]
MAX_UPLOAD = 16 * 1024 * 1024
TTS_TIMEOUT_SECONDS = 20.0


@dataclass(frozen=True)
class WebDeps:
    chat: ChatClient
    transcribe: Callable[[bytes, str, str], str]
    synthesize: Callable[[str, str], bytes]
    today: Callable[[], date]
    now: Callable[[], datetime]
    report_chat: ChatClient | None = None


class Start(BaseModel):
    topic_id: str
    language: Language
    question_id: str | None = None


class Text(BaseModel):
    text: str


class Rated(BaseModel):
    """How close the learner says the answer was. Questions rated "again" come back more often."""

    rating: Literal["again", "almost", "good"]


async def _upload(request: Request) -> tuple[bytes, str]:
    content_type = request.headers.get("content-type", "")
    media = content_type.partition(";")[0].strip().lower()
    if media != "application/json" and not media.startswith("audio/"):
        raise HTTPException(415, "Send text as JSON or upload audio")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "Recording too large. Try a shorter answer.")
        data.extend(chunk)
    return bytes(data), content_type


Upload = Annotated[tuple[bytes, str], Depends(_upload)]


def _input(upload: Upload, deps: WebDeps, language: str) -> tuple[str, str]:
    data, content_type = upload
    if content_type.lower().startswith("audio/"):
        try:
            text = deps.transcribe(data, content_type, language).strip() if data else ""
        except Exception as exc:
            raise HTTPException(422, f"STT failed ({type(exc).__name__})") from None
        if not text:
            raise HTTPException(422, "No speech detected. Record again or type an answer.")
        return "voice", text
    try:
        text = Text.model_validate_json(data).text.strip()
    except ValidationError:
        raise HTTPException(422, "Expected a text answer") from None
    if not text:
        raise HTTPException(422, "Type an answer first")
    return "text", text


def _entry(role: str, text: str, audio: str | None = None) -> dict:
    return {"role": role, "text": text, "audio": audio}


def _reason(step: str, exc: Exception) -> str:
    if isinstance(exc, coach.CoachUnavailable):
        return f"{step} failed. {exc}"
    return f"{step} failed ({type(exc).__name__})"


@contextmanager
def _known_attempt() -> Iterator[None]:
    try:
        yield
    except (FileNotFoundError, KeyError):
        raise HTTPException(404, "Unknown answer") from None


class _Practice:
    def __init__(self, config: PracticeConfig, deps: WebDeps) -> None:
        self.config = config
        self.deps = deps
        self.load_topics()
        self.store = PracticeStore(config.data_dir)
        self.models = tuple(dict.fromkeys((config.partner_model, config.fallback_model)))
        self.report_models = tuple(dict.fromkeys((config.report_model, config.fallback_model)))
        self.report = deps.report_chat or deps.chat
        self.audio: dict[str, dict[int, bytes]] = {}
        self.lock = Lock()
        self.active: str | None = None
        # A process restart loses the background task and in-memory audio, not the transcript.
        for previous in self.store.history()["discussions"]:
            if previous["status"] == "active":
                self.active = previous["id"]
            elif previous["status"] == "writing_notes":
                record = self.store.load_discussion(previous["id"])
                self._failed(record, "Notes interrupted by server restart")

    def load_topics(self) -> None:
        topic_map, problem = load_topic_map(self.config.topic_map)
        self.corpus = load_corpus(self.config.roots, self.config.skip, topic_map.hide)
        self.layout = arrange(self.corpus, topic_map, problem)
        asks, broken = load_asks(self.config.questions)
        prompts, unmatched = build_prompts(self.corpus, self.layout, asks)
        written, unread = load_answers(self.config.answers)
        self.prompts, unasked = add_answers(self.corpus, prompts, written)
        self.translations = Translations(self.config.translations)
        self.sentences, lost = load_sentences(topic_map.german, self.corpus, self.config.roots)
        self.problems = (*self.layout.problems, *unmatched, *unasked, *lost,
                         *(p for p in (broken, unread, self.translations.problem) if p))

    def questions(self, topic_id: str | None = None) -> list[Prompt]:
        """What can be asked, in one topic or in all. Phrases are only listed."""
        return [p for p in self.prompts
                if not p.phrase and (topic_id is None or topic_id in p.topics.values())]

    def wording(self, texts: dict[str, str], language: Language) -> tuple[str, str | None]:
        """The question in one language, plus a notice. A new translation is made once and saved."""
        known = self.translations.complete(texts)
        if language in known:
            return known[language], None
        original = next(iter(texts.values()))
        try:
            reply = coach.translate_question(self.deps.chat, models=self.models,
                                             question=original, language=language)
        except coach.CoachUnavailable as exc:
            return original, _reason("Translation", exc)
        self.translations.add(language, original, reply.text)
        return reply.text, reply.notice

    def answer(self, question_id: str, language: Language, upload: Upload) -> dict:
        """Save the answer first. No AI runs here, so the comparison appears at once."""
        prompt = next((p for p in self.questions() if p.id == question_id), None)
        if prompt is None:
            raise HTTPException(404, "Unknown question. Reload the files.")
        question = {"id": prompt.id, "topics": prompt.topics, "texts": self.translations.complete(prompt.texts)}
        return self._save_answer(language, upload, question=question, expected=prompt.answers.get(language),
                                 draft=language in prompt.drafts)

    def _save_answer(self, language: Language, upload: Upload, **about: object) -> dict:
        kind, text = _input(upload, self.deps, language)
        attempt = {"id": uuid4().hex, "time": self.deps.now().isoformat(), "language": language,
                   "input": kind, "answer": text, **about, "rating": None}
        day = self.deps.today()
        self.store.add_attempt(day, attempt)
        return {**attempt, "day": day.isoformat()}

    def _sentence(self, id: str) -> Sentence:
        found = next((s for s in self.sentences if s.id == id), None)
        if found is None:
            raise HTTPException(404, "Unknown sentence. Reload the files.")
        return found

    def meaning(self, sentence: Sentence) -> str:
        return sentence.en or self.translations.complete({"de": sentence.de}).get("en", "")

    def english(self, id: str) -> dict:
        """What to say in German. A sentence without English is translated once and saved."""
        sentence = self._sentence(id)
        if known := self.meaning(sentence):
            return {"en": known, "notice": None}
        try:
            reply = coach.translate_sentence(self.deps.chat, models=self.models, sentence=sentence.de)
        except coach.CoachUnavailable as exc:
            raise HTTPException(503, _reason("Translation", exc)) from None
        self.translations.add("en", sentence.de, reply.text)
        return {"en": reply.text, "notice": reply.notice}

    def answer_german(self, id: str, mode: Mode, upload: Upload) -> dict:
        sentence = self._sentence(id)
        question = {"id": id, "texts": {"de": sentence.de, "en": self.meaning(sentence)}, "note": sentence.note}
        return self._save_answer("de", upload, question=question, expected=sentence.de, draft=False, mode=mode)

    def speech(self, id: str) -> Response:
        """The sentence read aloud. Kept on disk, so the voice service is asked only once."""
        sentence = self._sentence(id)
        path = self.config.speech / f"{id}.mp3"
        if not path.exists():
            try:
                audio = self.deps.synthesize(spoken(sentence.de), "de")
                if not audio:
                    raise ValueError("Empty audio")
            except Exception as exc:
                raise HTTPException(503, _reason("Reading aloud", exc)) from None
            atomic_write_bytes(path, audio)
        return FileResponse(path, media_type="audio/mpeg")

    def rate(self, day: date, id: str, rated: Rated) -> dict:
        with _known_attempt():
            return self.store.update_attempt(day, id, {"rating": rated.rating})

    def improve(self, day: date, id: str) -> dict:
        with _known_attempt():
            attempt = self.store.find_attempt(day, id)
        texts, language = attempt["question"]["texts"], attempt["language"]
        if attempt.get("mode"):
            texts = {"de": f"Wie sagt man auf Deutsch: {texts['en']}"}
        try:
            result = coach.improve_answer(
                self.report, models=self.report_models, answer=attempt["answer"], language=language,
                question=texts.get(language) or next(iter(texts.values())))
        except coach.CoachUnavailable as exc:
            raise HTTPException(503, _reason("Improvement", exc)) from None
        return self.store.update_attempt(day, id, asdict(result))

    def ratings(self) -> dict[tuple[str | None, str], str]:
        """The last rating by mode and question text: ids can move when the files change, the text stays."""
        return {(attempt.get("mode"), text): attempt["rating"]
                for attempt in self.store.attempts() if attempt.get("rating")
                for text in attempt["question"]["texts"].values()}

    @contextmanager
    def exclusive(self, sid: str | None = None) -> Iterator[None]:
        # Reject overlapping writes immediately, including two simultaneous openings.
        if not self.lock.acquire(blocking=False):
            raise HTTPException(409, "Discussion busy. Wait for the current turn.")
        try:
            if self.active != sid:
                raise HTTPException(409, "Another discussion is active or this discussion ended")
            yield
        finally:
            self.lock.release()

    def append(self, session: dict, entry: dict) -> None:
        session["entries"].append(entry)
        self.store.save_discussion(session["id"], session)

    def speak(self, session: dict, reply: coach.Reply) -> None:
        if reply.notice:
            self.append(session, _entry("notice", reply.notice))
        url = None
        try:
            audio = self.deps.synthesize(reply.text, session["language"])
            if not audio:
                raise ValueError("Empty audio")
        except Exception as exc:
            self.append(session, _entry("notice", _reason("TTS", exc)))
        else:
            sid, n = session["id"], len(session["entries"])
            self.audio.setdefault(sid, {})[n] = audio
            url = f"/api/audio/{sid}/{n}"
        self.append(session, _entry("partner", reply.text, url))

    def start(self, start: Start) -> dict:
        with self.exclusive():
            corpus = self.corpus
            topic = next((t for t in corpus.topics if t.id == start.topic_id), None)
            if topic is None:
                raise HTTPException(404, "Unknown topic")
            prompts = self.questions(topic.id)
            asked = [p for p in prompts if start.question_id in (None, p.id)]
            if prompts and not asked:
                raise HTTPException(404, "Unknown question. Reload the files.")
            try:
                body = corpus.topic_body(topic.id)
                if asked:
                    text, notice = self.wording(random.choice(asked).texts, start.language)
                    reply = coach.Reply(text, "", notice)
                    if len(prompts) == 1:
                        topic = replace(topic, title=text)
                else:
                    reply = coach.discussion_opening(self.deps.chat, models=self.models, title=topic.title,
                                                     body=body, language=start.language)
            except (OSError, UnicodeError, KeyError, coach.CoachUnavailable) as exc:
                raise HTTPException(503, _reason("Opening", exc)) from None
            self.active = self.store.new_discussion(topic, start.language, self.deps.now())
            session = self.store.load_discussion(self.active)
            self.speak(session, reply)
            return {"id": self.active, "title": session["title"], "entries": session["entries"]}

    def turn(self, sid: str, upload: Upload) -> dict:
        with self.exclusive(sid):
            session = self.store.load_discussion(sid)
            try:
                _, text = _input(upload, self.deps, session["language"])
            except HTTPException as exc:
                self.append(session, _entry("notice", exc.detail))
                raise
            entry = _entry("learner", text)
            self.append(session, entry)
            return {"entries": [entry]}

    def _context(self, session: dict) -> dict:
        return {"title": session["title"], "language": session["language"], "entries": session["entries"],
                "body": self.corpus.topic_body(session["topic_id"])}

    def reply(self, sid: str) -> dict:
        with self.exclusive(sid):
            session = self.store.load_discussion(sid)
            offset = len(session["entries"])
            try:
                reply = coach.discussion_reply(self.deps.chat, models=self.models, **self._context(session))
            except (OSError, UnicodeError, KeyError, coach.CoachUnavailable) as exc:
                self.append(session, _entry("notice", _reason("Reply", exc)))
            else:
                self.speak(session, reply)
            return {"entries": session["entries"][offset:]}

    def stop(self, sid: str, tasks: BackgroundTasks) -> dict:
        with self.exclusive(sid):
            session = self.store.load_discussion(sid)
            session["status"] = "writing_notes"
            self.store.save_discussion(sid, session)
            tasks.add_task(self.write_notes, session)
            self.active = None
            return {"status": "writing_notes"}

    def _failed(self, session: dict, reason: str) -> None:
        session.update(status="notes_failed", error=reason)
        self.append(session, _entry("notice", reason))

    def write_notes(self, session: dict) -> None:
        sid = session["id"]
        try:
            result = coach.discussion_notes(self.report, models=self.report_models,
                                            **self._context(session))
            if result.notice:
                self.append(session, _entry("notice", result.notice))
            atomic_write_text(self.store.notes_path(sid), result.markdown)
        except Exception as exc:
            self._failed(session, _reason("Notes", exc))
        else:
            session.update(status="done", dropped=result.dropped, model=result.model)
            self.store.save_discussion(sid, session)
        finally:
            self.audio.pop(sid, None)

    def discussion(self, sid: str) -> dict:
        try:
            session = self.store.load_discussion(sid)
        except (FileNotFoundError, ValueError):
            raise HTTPException(404, "Unknown discussion") from None
        session["notes"] = None
        if session["status"] == "done":
            session["notes"] = self.store.notes_path(sid).read_text(encoding="utf-8")
        for i, entry in enumerate(session["entries"]):
            if i not in self.audio.get(sid, {}):
                entry["audio"] = None
        return session

    def play(self, sid: str, n: int) -> Response:
        audio = self.audio.get(sid, {}).get(n)
        if not audio:
            raise HTTPException(404, "Audio unavailable")
        return Response(audio, media_type="audio/mpeg")


def _index(practice: _Practice) -> dict:
    corpus = practice.corpus
    ratings = practice.ratings()
    prompts = []
    for p in practice.prompts:
        rating = next((ratings[None, text] for text in p.texts.values() if (None, text) in ratings), None)
        prompts.append({**asdict(p), "texts": practice.translations.complete(p.texts), "rating": rating})
    sentences = [{**asdict(s), "en": practice.meaning(s),
                  "ratings": {mode: ratings.get((mode, s.de)) for mode in get_args(Mode)}}
                 for s in practice.sentences]
    topics = Counter(t.file for t in corpus.topics)
    source = {t.id: t.file for t in corpus.topics}
    questions = Counter(source[q.topic_id] for q in corpus.questions)
    files = [{"file": f, "topics": topics[f], "questions": questions[f]} for f in corpus.files]
    return {"files": files, "skipped": corpus.skipped, "hidden": corpus.hidden,
            "topics": corpus.topics, "prompts": prompts, "sentences": sentences,
            "areas": practice.layout.areas, "problems": practice.problems}


def _browse(app: FastAPI, practice: _Practice, login: Login) -> None:
    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(Path(__file__).parent / "static/index.html")

    @app.get("/api/topics")
    def topics(reload: bool = False) -> dict:
        if reload:
            practice.load_topics()
        return {**_index(practice), "login": login.required()}

    @app.get("/api/history/{day}")
    def past(day: date) -> dict:
        try:
            return practice.store.load_day(day)
        except FileNotFoundError:
            raise HTTPException(404, "Unknown practice day") from None


def create_app(config: PracticeConfig, deps: WebDeps) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware)
    practice = _Practice(config, deps)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "Invalid practice request"}, status_code=422)

    login = Login(config.login)
    add_gate(app, login)
    _browse(app, practice, login)
    app.post("/api/german/answers")(practice.answer_german)
    app.post("/api/german/english")(practice.english)
    app.get("/api/german/speech")(practice.speech)
    app.post("/api/answers")(practice.answer)
    app.post("/api/answers/{day}/{id}/rating")(practice.rate)
    app.post("/api/answers/{day}/{id}/improve")(practice.improve)
    app.get("/api/history")(practice.store.history)
    app.post("/api/discussions")(practice.start)
    app.post("/api/discussions/{sid}/turn")(practice.turn)
    app.post("/api/discussions/{sid}/reply")(practice.reply)
    app.post("/api/discussions/{sid}/stop")(practice.stop)
    app.get("/api/discussions/{sid}")(practice.discussion)
    app.get("/api/audio/{sid}/{n}")(practice.play)
    return app


def serve(config: PracticeConfig) -> None:
    if not (config.gateway_base_url and config.gateway_api_key and config.deepgram_api_key):
        raise ConfigError("Set GATEWAY_BASE_URL, GATEWAY_API_KEY and DEEPGRAM_API_KEY for stc web")
    stt = DeepgramTranscriber(config.deepgram_api_key)
    voices = {"de": EdgeVoice(config.tts_voice_de), "en": EdgeVoice(config.tts_voice_en)}

    def synthesize(text: str, language: str) -> bytes:
        # EdgeVoice.synthesize owns its event loop. Bound the underlying stream instead
        # so a timeout cancels collection rather than leaving a worker running.
        stream = voices[language]._collect(text, "+0%")
        return asyncio.run(asyncio.wait_for(stream, timeout=TTS_TIMEOUT_SECONDS))

    gateway = config.gateway_base_url, config.gateway_api_key
    deps = WebDeps(
        chat=OpenAIChatClient(*gateway, max_tokens=2000),
        report_chat=OpenAIChatClient(*gateway, max_tokens=6000, temperature=0.2),
        transcribe=lambda data, mime, lang: stt.transcribe(data, content_type=mime, language=lang).text,
        synthesize=synthesize,
        today=date.today, now=datetime.now,
    )
    uvicorn.run(create_app(config, deps), host="127.0.0.1", port=config.port, access_log=False)
