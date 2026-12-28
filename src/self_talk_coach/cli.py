"""Typer CLI entry point for self-talk-coach."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from self_talk_coach.anki import export_practice_items
from self_talk_coach.conversation.mein_tag import MEIN_TAG
from self_talk_coach.conversation.report_metrics import median_freeze
from self_talk_coach.db import (
    ReviewError,
    connect,
    get_candidate,
    get_candidate_source,
    init_db,
    list_candidates,
    list_review_events,
    review_candidate,
)
from self_talk_coach.domain import CandidateStatus, ImportOutcome, TranscriptionOutcome
from self_talk_coach.ingest import import_inbox
from self_talk_coach.paths import AppPaths
from self_talk_coach.transcribe import (
    FasterWhisperTranscriber,
    extract_audio,
    transcribe_pending,
)
from self_talk_coach.transcript_export import (
    TranscriptExportFormat,
    export_all_transcripts,
)

app = typer.Typer(help="self-talk-coach: German self-talk learning system")
export_app = typer.Typer(help="Export stored learning artifacts.")
app.add_typer(export_app, name="export")
review_app = typer.Typer(help="Review learning suggestions before creating practice items.")
app.add_typer(review_app, name="review")

REPORT_MAX_TOKENS = 3000


class ReviewFilter(StrEnum):
    PENDING = "pending"
    DEFERRED = "deferred"
    APPROVED = "approved"
    REJECTED = "rejected"
    ALL = "all"


ReviewDataRoot = Annotated[Path, typer.Option("--data-root", help="Application data root.")]
ReviewNote = Annotated[str | None, typer.Option("--note", help="Note for this review decision.")]


def _require_review_database(paths: AppPaths) -> None:
    if not paths.db_path.exists():
        typer.echo(
            f"no database at {paths.db_path} -- check --data-root, "
            f"or run: stc init --data-root {paths.data_root}",
            err=True,
        )
        raise typer.Exit(code=1)


@review_app.command("list")
def review_list_command(
    status: Annotated[ReviewFilter | None, typer.Option("--status")] = None,
    data_root: ReviewDataRoot = Path("data"),
) -> None:
    """List pending and deferred suggestions by default."""
    paths = AppPaths.from_data_root(data_root)
    _require_review_database(paths)
    with connect(paths.db_path) as conn:
        init_db(conn)
        rows = list_candidates(conn, status)
    if not rows:
        typer.echo("No candidates.")
        return
    typer.echo("id\tstatus\ttype\tproducer\toriginal\tsuggestion")
    for row in rows:
        values = (row[key] for key in (
            "id", "status", "candidate_type", "producer", "original_text", "suggested_text"
        ))
        typer.echo("\t".join(str(value if value is not None else "")[:60]
                             .replace("\n", " ").replace("\r", " ").replace("\t", " ")
                             for value in values))


@review_app.command("show")
def review_show_command(candidate_id: int, data_root: ReviewDataRoot = Path("data")) -> None:
    """Show every candidate field, source context and oldest-first review history."""
    paths = AppPaths.from_data_root(data_root)
    _require_review_database(paths)
    with connect(paths.db_path) as conn:
        init_db(conn)
        try:
            candidate = get_candidate(conn, candidate_id)
            source = get_candidate_source(conn, candidate_id)
            events = list_review_events(conn, candidate_id)
        except ReviewError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    for key in candidate.keys():
        typer.echo(f"{key}: {candidate[key]}")
    typer.echo("source:" if source is not None else "source: none")
    if source is not None:
        for key in source.keys():
            typer.echo(f"  {key}: {source[key]}")
    typer.echo("review history:" if events else "review history: none")
    for event in events:
        typer.echo("  " + ", ".join(f"{key}: {event[key]}" for key in event.keys()))


def _review_decision(candidate_id: int, status: CandidateStatus, note: str | None, data_root: Path) -> None:
    paths = AppPaths.from_data_root(data_root)
    _require_review_database(paths)
    with connect(paths.db_path) as conn:
        init_db(conn)
        try:
            changed = review_candidate(conn, candidate_id, status, note=note)
        except ReviewError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    typer.echo(f"candidate {candidate_id} {'already ' if not changed else ''}{status}")


@review_app.command("approve")
def review_approve_command(
    candidate_id: int, note: ReviewNote = None, data_root: ReviewDataRoot = Path("data")
) -> None:
    """Approve a suggestion and create exactly one practice item."""
    _review_decision(candidate_id, CandidateStatus.APPROVED, note, data_root)


@review_app.command("reject")
def review_reject_command(
    candidate_id: int, note: ReviewNote = None, data_root: ReviewDataRoot = Path("data")
) -> None:
    """Reject a suggestion permanently."""
    _review_decision(candidate_id, CandidateStatus.REJECTED, note, data_root)


@review_app.command("defer")
def review_defer_command(
    candidate_id: int, note: ReviewNote = None, data_root: ReviewDataRoot = Path("data")
) -> None:
    """Keep a suggestion for later review."""
    _review_decision(candidate_id, CandidateStatus.DEFERRED, note, data_root)


@app.command()
def version() -> None:
    """Print version."""
    from self_talk_coach import __version__

    typer.echo(__version__)


@app.command()
def info() -> None:
    """Print project info."""
    typer.echo("self-talk-coach - local-first German self-talk learning system")


@app.command("init")
def init_command(
    data_root: Annotated[
        Path, typer.Option("--data-root", help="Application data root.")
    ] = Path("data"),
) -> None:
    """Initialize local database and managed media folders."""
    paths = AppPaths.from_data_root(data_root)
    paths.ensure_workspace()
    with connect(paths.db_path) as conn:
        init_db(conn)
    typer.echo(f"Initialized workspace at {paths.data_root}")


@app.command("import")
def import_command(
    data_root: Annotated[
        Path, typer.Option("--data-root", help="Application data root.")
    ] = Path("data"),
) -> None:
    """Import videos from the managed inbox into the local media library."""
    paths = AppPaths.from_data_root(data_root)
    paths.ensure_workspace()
    with connect(paths.db_path) as conn:
        init_db(conn)
        results = import_inbox(conn, paths)

    imported = sum(1 for result in results if result.outcome == ImportOutcome.IMPORTED)
    duplicates = sum(1 for result in results if result.outcome == ImportOutcome.DUPLICATE)
    failed = sum(1 for result in results if result.outcome == ImportOutcome.FAILED)

    typer.echo(f"Imported: {imported}")
    typer.echo(f"Duplicates: {duplicates}")
    typer.echo(f"Failed: {failed}")


@app.command("transcribe")
def transcribe_command(
    data_root: Annotated[
        Path, typer.Option("--data-root", help="Application data root.")
    ] = Path("data"),
    model_size: Annotated[
        str, typer.Option("--model-size", help="Faster Whisper model size.")
    ] = "medium",
    device: Annotated[
        str, typer.Option("--device", help="Transcription device.")
    ] = "cpu",
    compute_type: Annotated[
        str, typer.Option("--compute-type", help="Transcription compute type.")
    ] = "int8",
) -> None:
    """Transcribe imported media files into stored transcripts."""
    paths = AppPaths.from_data_root(data_root)
    paths.ensure_workspace()
    transcriber = FasterWhisperTranscriber(
        model_size=model_size,
        device=device,
        compute_type=compute_type,
    )
    with connect(paths.db_path) as conn:
        init_db(conn)
        results = transcribe_pending(
            conn,
            paths,
            transcriber=transcriber,
            audio_extractor=extract_audio,
        )

    transcribed = sum(
        1 for result in results if result.outcome == TranscriptionOutcome.TRANSCRIBED
    )
    skipped = sum(
        1 for result in results if result.outcome == TranscriptionOutcome.SKIPPED
    )
    failed = sum(
        1 for result in results if result.outcome == TranscriptionOutcome.FAILED
    )

    typer.echo(f"Transcribed: {transcribed}")
    typer.echo(f"Skipped: {skipped}")
    typer.echo(f"Failed: {failed}")


@export_app.command("transcripts")
def export_transcripts_command(
    data_root: Annotated[
        Path, typer.Option("--data-root", help="Application data root.")
    ] = Path("data"),
    export_format: Annotated[
        TranscriptExportFormat,
        typer.Option("--format", help="Transcript export format."),
    ] = TranscriptExportFormat.JSON,
) -> None:
    """Export stored transcripts."""
    paths = AppPaths.from_data_root(data_root)
    paths.ensure_workspace()
    with connect(paths.db_path) as conn:
        init_db(conn)
        exported_paths = export_all_transcripts(
            conn,
            paths,
            export_format=export_format,
        )

    typer.echo(f"Exported transcripts: {len(exported_paths)}")


@export_app.command("anki")
def export_anki_command(
    data_root: ReviewDataRoot = Path("data"),
    include_exported: Annotated[
        bool, typer.Option("--all", help="Also re-export items exported before.")
    ] = False,
) -> None:
    """Export approved practice items to an Anki .apkg package."""
    paths = AppPaths.from_data_root(data_root)
    _require_review_database(paths)
    with connect(paths.db_path) as conn:
        init_db(conn)
        result = export_practice_items(conn, paths.exports_anki, include_exported=include_exported)
    if result.path is None:
        typer.echo("No practice items to export.")
        return
    typer.echo(f"Exported practice items: {result.count}")
    typer.echo(f"Anki package: {result.path}")


@app.command("web")
def web_command(
    port: Annotated[int | None, typer.Option("--port", min=1, max=65535)] = None,
) -> None:
    """Start the local browser practice app."""
    import os
    from dataclasses import replace

    from dotenv import load_dotenv

    from self_talk_coach.conversation.config import ConfigError
    from self_talk_coach.practice.config import PracticeConfig
    from self_talk_coach.practice.server import serve

    load_dotenv()
    try:
        config = PracticeConfig.from_env(os.environ)
        serve(config if port is None else replace(config, port=port))
    except ConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@app.command("web-password")
def web_password_command() -> None:
    """Set the password for the browser practice page. This signs out every device."""
    from self_talk_coach.practice.config import PracticeConfig
    from self_talk_coach.practice.login import set_password

    data = PracticeConfig.data_dir
    if not data.is_dir():
        typer.echo(f"Error: no folder {data} here. Run this in the project folder.", err=True)
        raise typer.Exit(code=1)
    password = typer.prompt("New password (12 characters or more)", hide_input=True, confirmation_prompt=True)
    try:
        set_password(data / "login.json", password)
    except ValueError as exc:
        typer.echo(f"Error: {exc}.", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo("Password saved. Sign in again on every device.")


@app.command("talk")
def talk_command(
    scenario: Annotated[
        str | None,
        typer.Option("--scenario", help="Section name (substring) from the question banks."),
    ] = None,
    data_root: Annotated[
        Path, typer.Option("--data-root", help="Application data root.")
    ] = Path("data"),
    mein_tag: Annotated[
        bool, typer.Option("--mein-tag", help="Talk freely about your day; partner only asks follow-ups.")
    ] = False,
    no_preflight: Annotated[
        bool, typer.Option("--no-preflight", help="Skip the start check that the partner model answers.")
    ] = False,
) -> None:
    """Start a spoken German conversation with the AI partner."""
    import os
    import random
    from datetime import UTC, datetime

    from dotenv import load_dotenv

    from self_talk_coach.conversation.audio_io import (
        ConsoleKeys,
        MicRecorder,
        RealClock,
        SpeakerPlayer,
    )
    from self_talk_coach.conversation.config import ConfigError, TalkConfig
    from self_talk_coach.conversation.mein_tag import MEIN_TAG_MAX_RECORD_SECONDS, MeinTagDeck
    from self_talk_coach.conversation.partner import (
        OpenAIChatClient,
        Partner,
        build_mein_tag_prompt,
        build_system_prompt,
    )
    from self_talk_coach.conversation.question_bank import (
        ScenarioDeck,
        load_banks,
        mark_phrase_sections,
    )
    from self_talk_coach.conversation.report import build_report
    from self_talk_coach.conversation.session import (
        COMPREHENSION_EVERY,
        MAX_RECORD_SECONDS,
        ConversationSession,
        SessionDeps,
    )
    from self_talk_coach.conversation.stt import DeepgramTranscriber
    from self_talk_coach.conversation.tts import EdgeVoice
    from self_talk_coach.db import list_turns

    load_dotenv()
    rng = random.Random()
    try:
        cfg = TalkConfig.from_env(os.environ)
        deck = ScenarioDeck(
            mark_phrase_sections(load_banks(cfg.question_banks), cfg.phrase_sections), scenario, rng
        )
    except (ConfigError, FileNotFoundError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    client = OpenAIChatClient(cfg.gateway_base_url, cfg.gateway_api_key)
    if no_preflight:
        typer.echo("[Hinweis] Start-Check übersprungen (--no-preflight).")
        primary, fallback = cfg.partner_model, cfg.fallback_model
    else:
        primary, fallback = talk_partner_models(client, cfg.partner_model, cfg.fallback_model, typer.echo)

    paths = AppPaths.from_data_root(data_root)
    paths.ensure_workspace()
    profile_path = paths.learner_profile_path
    profile = profile_path.read_text(encoding="utf-8") if profile_path.is_file() else None
    if mein_tag:
        label = MEIN_TAG
    elif scenario is None:
        label = choose_start_scenario(deck, input, typer.echo)
    else:
        label = deck.label
    is_mein_tag = label == MEIN_TAG
    partner = Partner(
        client,
        primary,
        fallback,
        build_mein_tag_prompt(profile) if is_mein_tag else build_system_prompt(profile),
        drop_recast=is_mein_tag,
    )
    picker = MeinTagDeck() if is_mein_tag else deck
    typer.echo(f"Szenario: {picker.label}")
    typer.echo(
        "SPACE = sprechen/stoppen · r = nochmal · s = langsamer · t = Text zeigen"
        " · f = Szenarien · w = nächstes Szenario · q = Ende"
    )
    with connect(paths.db_path) as conn:
        init_db(conn)
        deps = SessionDeps(
            partner=partner,
            transcriber=DeepgramTranscriber(cfg.deepgram_api_key),
            voice=EdgeVoice(cfg.tts_voice),
            player=SpeakerPlayer(),
            recorder=MicRecorder(),
            keys=ConsoleKeys(),
            clock=RealClock(),
            picker=picker,
            conn=conn,
            paths=paths,
            ladder=cfg.mein_tag_ladder if is_mein_tag else cfg.ladder,
            rng=rng,
            now_iso=lambda: datetime.now(UTC).isoformat(timespec="seconds"),
            max_record_seconds=MEIN_TAG_MAX_RECORD_SECONDS if is_mein_tag else MAX_RECORD_SECONDS,
            comprehension_every=0 if is_mein_tag else COMPREHENSION_EVERY,
        )
        cid = ConversationSession(deps, scenario=picker.label, llm_label=primary).run()
        turns = list_turns(conn, cid)
        median = median_freeze(turns)
        shown = f"{median:.1f}" if median is not None else "–"
        typer.echo(f"Gespräch {cid} gespeichert: {len(turns)} Turns, Median-Freeze {shown} s")
        if any(t["speaker"] == "learner" for t in turns):
            typer.echo("[Bericht] wird erstellt …")
            typer.echo(build_report(report_deps(conn, paths, cfg), cid))
        else:
            typer.echo("Kein Bericht: keine Antwort aufgenommen.")


PREFLIGHT_TIMEOUT_SECONDS = 15.0  # the Partner's per-turn timeout: a slower model would fail live too
# Gateway models outside the talk defaults, probed by default to track them (deepseek-v4-pro: the
# old partner, failed the JSON turn 2026-12-26; space-bunny dropped, not on the plan since then).
PREFLIGHT_CANDIDATES = ("deepseek-v4-pro", "gpt-6-3-astra", "glm-5-3")


def gateway_chat_client(base_url: str, api_key: str):
    from self_talk_coach.conversation.partner import OpenAIChatClient

    return OpenAIChatClient(base_url, api_key)


def talk_partner_models(client, primary: str, fallback: str, echo) -> tuple[str, str]:
    """Fail fast: one short partner turn before the session starts, never a silent switch."""
    from self_talk_coach.conversation.preflight import choose_partner_models, probe

    echo("[Start-Check] KI-Partner …")
    choice = choose_partner_models(
        primary, fallback, lambda m: probe(client, m, timeout=PREFLIGHT_TIMEOUT_SECONDS)
    )
    if choice.primary is None:
        echo(f"Error: {choice.notice}. Prüfen mit: stc preflight")
        raise typer.Exit(code=1)
    if choice.notice:
        echo(choice.notice)
    return choice.primary, choice.fallback


@app.command("preflight")
def preflight_command(
    model: Annotated[
        list[str] | None,
        typer.Option("--model", "-m", help="Gateway model to probe (repeatable). Default: configured + candidates."),
    ] = None,
    runs: Annotated[int, typer.Option("--runs", min=1, help="Probes per model.")] = 1,
    timeout: Annotated[float, typer.Option("--timeout", help="Seconds per probe.")] = PREFLIGHT_TIMEOUT_SECONDS,
) -> None:
    """Send one short partner turn to each gateway model; report which reply and how fast."""
    import os

    from dotenv import load_dotenv

    from self_talk_coach.conversation.config import ConfigError, PreflightConfig
    from self_talk_coach.conversation.preflight import format_results, probe

    load_dotenv()
    try:
        cfg = PreflightConfig.from_env(os.environ)
    except ConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    gateway_models = tuple(dict.fromkeys(model or (*cfg.gateway_models, *PREFLIGHT_CANDIDATES)))
    gateway = gateway_chat_client(cfg.gateway_base_url, cfg.gateway_api_key)
    results = [
        probe(gateway, m, timeout=timeout, provider="gateway") for m in gateway_models for _ in range(runs)
    ]
    typer.echo(format_results(results))
    talk_models = {cfg.partner_model, cfg.fallback_model}
    if any(r.ok and r.model in talk_models for r in results):
        return
    if not talk_models <= {r.model for r in results}:
        # -m left out a talk model: no verdict on whether stc talk starts
        typer.echo(f"stc talk nicht geprüft: {cfg.partner_model} und {cfg.fallback_model} waren nicht beide dabei.")
        return
    typer.echo(f"stc talk würde nicht starten: weder {cfg.partner_model} noch {cfg.fallback_model} antwortet.")
    raise typer.Exit(code=1)


def report_deps(conn, paths: AppPaths, cfg, status=typer.echo):
    from self_talk_coach.conversation.partner import OpenAIChatClient
    from self_talk_coach.conversation.question_bank import load_banks
    from self_talk_coach.conversation.report import ReportDeps
    from self_talk_coach.mine import load_baseline, spacy_lemmatizer

    try:
        model_answers = {s.text: s.model_answer for s in load_banks(cfg.question_banks) if s.model_answer}
    except Exception as exc:  # noqa: BLE001 — bank failure must not prevent the report; show why
        model_answers = {}
        status(f"[Hinweis] Musterantworten übersprungen: {exc}")
    return ReportDeps(
        conn=conn,
        paths=paths,
        client=OpenAIChatClient(cfg.gateway_base_url, cfg.gateway_api_key,
                                max_tokens=REPORT_MAX_TOKENS, temperature=0.2),
        model=cfg.report_model,
        lemmatizer=spacy_lemmatizer,
        baseline=load_baseline(),
        status=status,
        model_answers=model_answers,
    )


@app.command("report")
def report_command(
    conversation_id: Annotated[int, typer.Argument(help="Conversation id (printed after stc talk).")],
    data_root: Annotated[
        Path, typer.Option("--data-root", help="Application data root.")
    ] = Path("data"),
) -> None:
    """Build (or rebuild) the session report of one conversation."""
    import os

    from dotenv import load_dotenv

    from self_talk_coach.conversation.config import ConfigError, TalkConfig
    from self_talk_coach.conversation.report import build_report

    load_dotenv()
    try:
        cfg = TalkConfig.from_env(os.environ)
    except ConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    paths = AppPaths.from_data_root(data_root)
    paths.ensure_workspace()
    with connect(paths.db_path) as conn:
        init_db(conn)
        try:
            typer.echo(build_report(report_deps(conn, paths, cfg), conversation_id))
        except ValueError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1) from exc


def analysis_client(cfg):
    from self_talk_coach.conversation.partner import OpenAIChatClient

    return OpenAIChatClient(cfg.gateway_base_url, cfg.gateway_api_key, max_tokens=REPORT_MAX_TOKENS, temperature=0.2)


@app.command("analyze")
def analyze_command(
    media_id: Annotated[
        int | None, typer.Option("--media-id", help="Analyze (or re-analyze) only this recording.")
    ] = None,
    data_root: ReviewDataRoot = Path("data"),
) -> None:
    """Find corrections, better phrasings and English words in transcribed self-talk recordings."""
    import os

    from dotenv import load_dotenv

    from self_talk_coach.analyze import AnalyzeDeps, analyze_pending
    from self_talk_coach.conversation.config import AnalyzeConfig, ConfigError
    from self_talk_coach.domain import AnalysisOutcome

    load_dotenv()
    try:
        cfg = AnalyzeConfig.from_env(os.environ)
    except ConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    paths = AppPaths.from_data_root(data_root)
    _require_review_database(paths)
    with connect(paths.db_path) as conn:
        init_db(conn)
        deps = AnalyzeDeps(conn=conn, client=analysis_client(cfg), model=cfg.report_model, status=typer.echo)
        try:
            results = analyze_pending(deps, media_id)
        except ValueError as exc:
            typer.echo(f"Error: {exc}", err=True)
            raise typer.Exit(code=1) from exc
    for outcome in AnalysisOutcome:
        typer.echo(f"{outcome.value.capitalize()}: {sum(r.outcome == outcome for r in results)}")
    typer.echo(f"Candidates: {sum(r.candidates for r in results)}")
    if any(r.candidates for r in results):
        typer.echo(f"Review them with: stc review list --data-root {data_root}")


def choose_start_scenario(deck, read, echo) -> str:
    """Numbered scenario list before the first partner turn; Enter alone = all mixed."""
    for i, name in enumerate(deck.options()):
        echo(f"  {i:2}  {name}")
    echo("   m  Mein Tag (frei erzählen, ohne Korrekturen)")
    while True:
        answer = read("Nummer oder m, dann Enter (nur Enter = alle gemischt): ").strip()
        if answer.lower() == "m":
            return MEIN_TAG
        if not answer:
            return deck.choose(0)
        if answer.isdigit() and int(answer) < len(deck.options()):
            return deck.choose(int(answer))
        echo(f"Keine Nummer {answer!r}.")
