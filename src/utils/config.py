"""
Configuration loader for Context Recall.

Reads config.yaml from the project root and exposes a typed
configuration object. Falls back to sensible defaults where possible.
"""

import dataclasses
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger(__name__)


def _default_config_path() -> Path:
    """Resolve the default location of config.yaml.

    For a frozen (PyInstaller) build, ``sys.executable`` lives inside the
    .app bundle at ``/Applications/<App>.app/Contents/Resources/.../
    context-recall-daemon/``. Resolving the config path relative to that
    directory puts it inside the read-only bundle, where no user-editable
    config can exist — observed on 2026-05-15 as the installed daemon
    running on pure defaults and logging "No config found" once per
    minute. Use ``app_support_dir()`` so the daemon picks up the same
    config the UI writes through the settings surface.

    For source runs (pytest, ``python -m src.main`` from a checkout),
    resolve relative to ``__file__`` so dev workflows keep using the
    tracked ``config.yaml`` at the project root.
    """
    if getattr(sys, "frozen", False):
        # Lazy import: paths.py imports nothing heavy, but keeping the
        # call site lazy lets monkeypatched tests substitute the module.
        from src.utils.paths import app_support_dir

        return app_support_dir() / "config.yaml"
    return Path(__file__).resolve().parent.parent.parent / "config.yaml"


DEFAULT_CONFIG_PATH = _default_config_path()
# Backwards-compat: PROJECT_ROOT used to be a module-level constant.
# Nothing outside this file consumes it today, but keep it derivable so
# any external diagnostic that imports it doesn't suddenly break.
PROJECT_ROOT = DEFAULT_CONFIG_PATH.parent


_SAFE_PROCESS_NAME = re.compile(r"^[\w\s.()\-]+$")


@dataclass
class DetectionConfig:
    poll_interval_seconds: int = 3
    min_meeting_duration_seconds: int = 30
    required_consecutive_detections: int = 3  # Debounce: consecutive positive polls needed.
    required_consecutive_end_detections: int = 4  # Debounce for meeting end.
    min_gap_before_new_meeting: int = 60  # Cooldown seconds after meeting ends.
    process_names: list[str] = field(
        default_factory=lambda: ["Microsoft Teams", "MSTeams", "Teams"]
    )

    def __post_init__(self) -> None:
        for name in self.process_names:
            if not _SAFE_PROCESS_NAME.match(name):
                raise ValueError(
                    f"Invalid process name {name!r}: only alphanumeric, "
                    f"spaces, dots, parens, and hyphens allowed"
                )


@dataclass
class AudioConfig:
    blackhole_device_name: str = "BlackHole 2ch"
    # Automatically switch the default output to a managed Multi-Output
    # Device (current output + BlackHole) while recording, and switch back
    # afterwards — no manual Audio MIDI Setup required.
    auto_route_system_audio: bool = True
    mic_device_name: str = ""  # Empty = system default input device.
    mic_enabled: bool = True  # Mix microphone input with system audio.
    mic_volume: float = 1.0  # Mic gain relative to system audio (0.0–2.0).
    system_volume: float = 1.0  # System audio gain after normalisation (0.0–2.0).
    sample_rate: int = 16000
    channels: int = 1
    temp_audio_dir: str = "~/Library/Caches/Context Recall"
    keep_source_files: bool = False  # Keep separate source WAVs (for diarisation).
    # Days before recordings in temp_audio_dir are swept. The durable
    # copy lives in Application Support; the temp side previously grew
    # forever (every WAV since first install was still on disk).
    temp_retention_days: float = 14.0
    # Base RMS threshold below which the system audio source counts as
    # silent. The SilentInputDetector raises this at runtime if the
    # noise-floor calibration window observes higher RMS. Outside the
    # 1e-7..1e-2 range either drops below typical interface dithering or
    # would suppress legitimate quiet audio, so we reject those values
    # at config-load time.
    silence_alert_threshold: float = 1e-5
    # System-audio capture backend. "auto" prefers ScreenCaptureKit when the
    # OS supports it (macOS 13+) and the signed helper is bundled, else the
    # BlackHole loopback. "blackhole" / "screencapturekit" force a backend.
    # SCK captures system output via the Screen Recording TCC service, which
    # keeps working on macOS betas where the Microphone service (and thus the
    # BlackHole input) is broken.
    system_capture_backend: str = "auto"

    def __post_init__(self) -> None:
        if not (1e-7 <= self.silence_alert_threshold <= 1e-2):
            raise ValueError(
                "silence_alert_threshold must be between 1e-7 and 1e-2, "
                f"got {self.silence_alert_threshold!r}"
            )
        valid_backends = {"auto", "blackhole", "screencapturekit"}
        if self.system_capture_backend not in valid_backends:
            raise ValueError(
                "system_capture_backend must be one of "
                f"{sorted(valid_backends)}, got {self.system_capture_backend!r}"
            )


@dataclass
class TranscriptionConfig:
    model_size: str = "mlx-community/whisper-large-v3-turbo"
    language: str = "en"
    condition_on_previous_text: bool = False
    compression_ratio_threshold: float = 2.4
    logprob_threshold: float = -1.0
    no_speech_threshold: float = 0.6
    hallucination_silence_threshold: float | None = None
    temperature: tuple[float, ...] = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
    initial_prompt: str = ""
    # Silence-hallucination suppression knobs.
    phrase_repetition_min_repeats: int = 3
    hallucination_phrase_no_speech_threshold: float = 0.6
    hallucination_phrase_max_words: int = 4
    vad_threshold: float = (
        0.35  # Kept for backward compatibility; MLX Whisper handles VAD internally.
    )
    live_enabled: bool = False  # Enable real-time transcription during recording.
    live_chunk_interval: float = 8.0  # Seconds between live transcription chunks.

    def __post_init__(self) -> None:
        if isinstance(self.temperature, list):
            self.temperature = tuple(self.temperature)


@dataclass
class SummarisationConfig:
    backend: str = "ollama"  # "claude" or "ollama"
    anthropic_api_key: str = ""
    model: str = "claude-sonnet-4-20250514"
    max_tokens: int = 8192
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:30b-a3b"
    ollama_timeout: int = 600  # Seconds per Ollama request.
    chunk_threshold_words: int = 20000  # Words above which transcripts are chunked.
    ollama_num_ctx: int = 32768  # Context window size for Ollama requests.
    default_template: str = "standard"  # Fallback template name for summarisation.
    auto_select_template: bool = True  # LLM picks the best template per meeting.
    template_select_min_confidence: float = 0.6  # Below this, keep default_template.

    def __repr__(self) -> str:
        key_display = "****" if self.anthropic_api_key else "<not set>"
        return (
            f"SummarisationConfig(backend={self.backend!r}, "
            f"anthropic_api_key={key_display!r}, "
            f"model={self.model!r}, max_tokens={self.max_tokens}, "
            f"ollama_base_url={self.ollama_base_url!r}, "
            f"ollama_model={self.ollama_model!r})"
        )


@dataclass
class MarkdownConfig:
    enabled: bool = True
    vault_path: str = "~/Documents/Meetings"
    filename_template: str = "{date}_{slug}.md"
    include_full_transcript: bool = True  # Legacy toggle; transcript_mode overrides it.
    # File each enriched note into <vault>/<Client>/ via client_taxonomy.
    # Unknown clients fall back to Unsorted/.
    route_by_client: bool = True
    # Transcript handling: foldout (collapsible callout, default), linked
    # (separate companion note), omit (not written), inline (full text).
    transcript_mode: str = "foldout"
    # Render the owner's open action items as a dashboard-wired ## My Tasks list.
    emit_my_tasks: bool = True
    # The owner's display name in attendees and the My Tasks owner filter.
    owner_display_name: str = "Jamie White (QVCCS)"
    # Speaker labels / emails that are the owner; folded to owner_display_name.
    owner_identities: list[str] = field(default_factory=lambda: ["Me", "Jamie"])
    # Curated client/project -> vault folder and hierarchical tag. Never
    # invents a client/* or project/* tag: an entry not listed here is left
    # untagged and routed to Unsorted. Shape:
    #   {"clients": {name: {"folder": str, "tag": str}}, "projects": {name: tag}}
    client_taxonomy: dict = field(default_factory=dict)


@dataclass
class NotionConfig:
    enabled: bool = False
    api_key: str = ""
    database_id: str = ""
    properties: dict[str, str] = field(
        default_factory=lambda: {
            "title": "Name",
            "date": "Date",
            "tags": "Tags",
            "status": "Status",
        }
    )

    def __repr__(self) -> str:
        key_display = "****" if self.api_key else "<not set>"
        return (
            f"NotionConfig(enabled={self.enabled!r}, "
            f"api_key={key_display!r}, "
            f"database_id={self.database_id!r}, "
            f"properties={self.properties!r})"
        )


@dataclass
class DiarisationConfig:
    enabled: bool = True
    speaker_name: str = "Me"  # Label for the local user.
    remote_label: str = "Remote"  # Label for remote participants.
    energy_ratio_threshold: float = 1.5  # How much louder one source must be.
    backend: str = "pyannote"  # "energy" or "pyannote"
    pyannote_model: str = "pyannote/speaker-diarization-3.1"
    num_speakers: int = 0  # 0 = auto-detect


@dataclass
class LoggingConfig:
    level: str = "INFO"
    log_file: str = "~/Library/Logs/Context Recall/contextrecall.log"


@dataclass
class ApiConfig:
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 9876


@dataclass
class RetentionConfig:
    audio_retention_days: int = 0  # 0 = keep forever.
    record_retention_days: int = 0  # 0 = keep forever.


@dataclass
class CalendarConfig:
    enabled: bool = True
    time_window_minutes: int = 15
    min_confidence: float = 0.7
    import_enabled: bool = True
    sync_interval_minutes: int = 15
    sync_horizon_days: int = 21
    excluded_calendars: list[str] = field(default_factory=list)


@dataclass
class ActionItemsConfig:
    auto_extract: bool = True
    default_reminder_before_due: str = "1d"
    duplicate_threshold: float = 0.85


@dataclass
class InsightsConfig:
    enabled: bool = True
    auto_extract: bool = True


@dataclass
class AutomationsConfig:
    enabled: bool = True


@dataclass
class AutoArmConfig:
    """Calendar-driven auto-start recording for scheduled join-link meetings."""

    enabled: bool = False
    lead_minutes: int = 2
    trailing_minutes: int = 5
    activity_rms_dbfs: float = -45.0
    activity_sustain_seconds: int = 3
    meeting_process_names: list[str] = field(
        default_factory=lambda: ["zoom.us", "Microsoft Teams", "Google Chrome"]
    )


@dataclass
class SeriesConfig:
    heuristic_enabled: bool = True
    min_meetings_for_series: int = 3
    attendee_overlap_threshold: float = 0.6
    title_similarity_threshold: float = 0.7
    time_tolerance_hours: int = 1
    day_tolerance: int = 1


@dataclass
class AnalyticsConfig:
    refresh_interval_hours: int = 6
    rolling_window_weeks: int = 4
    health_alert_threshold: float = 1.5


@dataclass
class WebhookChannelConfig:
    enabled: bool = False
    url: str = ""
    format: str = "slack"


@dataclass
class EmailChannelConfig:
    enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    from_address: str = ""
    to_address: str = ""
    max_per_day: int = 3

    def __repr__(self) -> str:
        password_display = "****" if self.smtp_password else "<not set>"
        return (
            f"EmailChannelConfig(enabled={self.enabled!r}, "
            f"smtp_host={self.smtp_host!r}, "
            f"smtp_port={self.smtp_port}, "
            f"smtp_user={self.smtp_user!r}, "
            f"smtp_password={password_display!r}, "
            f"from_address={self.from_address!r}, "
            f"to_address={self.to_address!r})"
        )


@dataclass
class NotificationsConfig:
    enabled: bool = True
    in_app: bool = True
    macos: bool = True
    macos_sound: bool = False
    webhook: WebhookChannelConfig = field(default_factory=WebhookChannelConfig)
    email: EmailChannelConfig = field(default_factory=EmailChannelConfig)
    # per-type mute (list of event types to silence entirely)
    muted_types: list = field(default_factory=list)
    # routing
    macos_min_priority: str = "normal"
    external_min_priority: str = "high"
    # rate limits
    max_per_hour: int = 12
    per_type_max_per_hour: dict = field(default_factory=dict)
    # quiet hours
    quiet_hours_enabled: bool = True
    quiet_start: str = "22:00"
    quiet_end: str = "08:00"
    # notifications at or above this priority still raise a macOS banner
    # during quiet hours (e.g. a failed recording).
    quiet_hours_override_priority: str = "high"
    # digest
    task_digest: str = "daily"
    digest_time: str = "08:00"
    # opt-in: fire one summary notification per meeting when insights are extracted
    notify_insights: bool = False
    # cadence / dedup
    overdue_recheck_minutes: int = 360
    dedup_window_minutes: int = 60
    # retention
    retention_days: int = 30
    dismissed_retention_days: int = 7
    max_rows: int = 500
    # Legacy — parsed for backward-compat but no longer drive cadence.
    default_reminder_before_due: str = "1d"
    overdue_check_interval: str = "6h"


@dataclass
class PrepConfig:
    lead_time_minutes: int = 15
    auto_generate: bool = True
    max_context_meetings: int = 3
    max_attendee_history: int = 5
    briefing_ttl_hours: int = 2
    lookahead_hours: int = 24  # NEW — sweep window
    sweep_interval_minutes: int = 15  # NEW
    max_per_sweep: int = 5  # NEW — cap generations per tick


@dataclass
class TaggingConfig:
    """Client/project auto-assignment for meetings."""

    enabled: bool = True
    auto_assign: bool = True  # LLM assignment in post-processing when unassigned.
    min_confidence: float = 0.6  # Below this the LLM's pick is discarded.
    inject_context: bool = True  # Feed matched client/project descriptions to the summariser.
    max_context_chars: int = 1500  # Cap on injected description text.


@dataclass
class VoiceIdConfig:
    """Cross-meeting speaker recognition via local voice embeddings."""

    enabled: bool = True
    match_threshold: float = 0.70  # Min cosine similarity to a stored profile.
    cluster_threshold: float = 0.60  # Min similarity for segments to share a cluster.
    min_segment_seconds: float = 1.0  # Segments shorter than this carry no voice signal.
    max_samples_per_person: int = 8  # Oldest enrolment samples beyond this are pruned.
    split_unmatched_speakers: bool = False  # Rename extra remote clusters "Remote 2", ...
    suggest_from_transcript: bool = True  # LLM pass for "Hi, it's Sarah" self-intros.
    model_source: str = "speechbrain/spkrec-ecapa-voxceleb"


@dataclass
class AppConfig:
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    transcription: TranscriptionConfig = field(default_factory=TranscriptionConfig)
    summarisation: SummarisationConfig = field(default_factory=SummarisationConfig)
    diarisation: DiarisationConfig = field(default_factory=DiarisationConfig)
    markdown: MarkdownConfig = field(default_factory=MarkdownConfig)
    notion: NotionConfig = field(default_factory=NotionConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    api: ApiConfig = field(default_factory=ApiConfig)
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    retention: RetentionConfig = field(default_factory=RetentionConfig)
    action_items: ActionItemsConfig = field(default_factory=ActionItemsConfig)
    series: SeriesConfig = field(default_factory=SeriesConfig)
    analytics: AnalyticsConfig = field(default_factory=AnalyticsConfig)
    notifications: NotificationsConfig = field(default_factory=NotificationsConfig)
    prep: PrepConfig = field(default_factory=PrepConfig)
    voice_id: VoiceIdConfig = field(default_factory=VoiceIdConfig)
    tagging: TaggingConfig = field(default_factory=TaggingConfig)
    insights: InsightsConfig = field(default_factory=InsightsConfig)
    automations: AutomationsConfig = field(default_factory=AutomationsConfig)
    auto_arm: AutoArmConfig = field(default_factory=AutoArmConfig)


def _expand_path(path_str: str) -> str:
    """Expand ~ and environment variables in a path string."""
    return str(Path(os.path.expandvars(os.path.expanduser(path_str))).resolve())


def _build_dataclass(cls, raw: dict):
    """
    Construct a dataclass from a dict, ignoring any keys that
    don't correspond to fields. This makes the config forward-compatible:
    old configs won't break if new fields are added.
    """
    # An empty YAML section (e.g. ``insights:`` with every key commented
    # out) parses as ``None`` — treat it as absent and use the defaults.
    raw = raw or {}
    valid_fields = {f.name for f in dataclasses.fields(cls)}
    filtered = {k: v for k, v in raw.items() if k in valid_fields}
    return cls(**filtered)


def materialise_default_config(config_path: Optional[Path] = None) -> bool:
    """Write a default config.yaml if none exists yet.

    Called on daemon startup so a fresh install gets a real file the
    settings API can read and update — previously the installed daemon
    ran on in-memory defaults forever and logged "No config found" on
    every reload. Never overwrites an existing file. Returns True if a
    file was written.
    """
    target = config_path or DEFAULT_CONFIG_PATH
    if target.exists():
        return False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w") as f:
            yaml.safe_dump(
                dataclasses.asdict(AppConfig()),
                f,
                default_flow_style=False,
                sort_keys=False,
                allow_unicode=True,
            )
    except OSError as e:
        logger.warning("Could not write default config to %s: %s", target, e)
        return False
    logger.info("Wrote default configuration to %s", target)
    return True


# Paths already warned about — a daemon reloads config frequently (API
# routes, schedulers), and repeating the same missing-file warning once
# per reload drowns the log.
_missing_config_warned: set[str] = set()


def load_config(config_path: Optional[Path] = None) -> AppConfig:
    """
    Load and validate the application configuration.

    Falls back to defaults if the config file does not exist,
    which allows the app to start in a minimal state for testing.
    """
    path = config_path or DEFAULT_CONFIG_PATH

    if not path.exists():
        if str(path) not in _missing_config_warned:
            _missing_config_warned.add(str(path))
            logger.warning("No config found at %s — using defaults.", path)
        else:
            logger.debug("No config found at %s — using defaults.", path)
        config = AppConfig()
        # Defaults contain literal '~' (e.g. log_file, temp_audio_dir,
        # vault_path). Without this expansion the daemon will treat '~'
        # as a real directory name relative to its cwd — observed in
        # production on 2026-05-15 when the installed daemon wrote app
        # logs to a literal '~/Library/...' path inside the .app bundle.
        config.audio.temp_audio_dir = _expand_path(config.audio.temp_audio_dir)
        config.markdown.vault_path = _expand_path(config.markdown.vault_path)
        config.logging.log_file = _expand_path(config.logging.log_file)
        return config

    with open(path, "r") as f:
        raw = yaml.safe_load(f) or {}

    config = AppConfig(
        detection=_build_dataclass(DetectionConfig, raw.get("detection", {})),
        audio=_build_dataclass(AudioConfig, raw.get("audio", {})),
        transcription=_build_dataclass(TranscriptionConfig, raw.get("transcription", {})),
        summarisation=_build_dataclass(SummarisationConfig, raw.get("summarisation", {})),
        diarisation=_build_dataclass(DiarisationConfig, raw.get("diarisation", {})),
        markdown=_build_dataclass(MarkdownConfig, raw.get("markdown", {})),
        notion=_build_dataclass(NotionConfig, raw.get("notion", {})),
        logging=_build_dataclass(LoggingConfig, raw.get("logging", {})),
        api=_build_dataclass(ApiConfig, raw.get("api", {})),
        calendar=_build_dataclass(CalendarConfig, raw.get("calendar", {})),
        retention=_build_dataclass(RetentionConfig, raw.get("retention", {})),
        action_items=_build_dataclass(ActionItemsConfig, raw.get("action_items", {})),
        series=_build_dataclass(SeriesConfig, raw.get("series", {})),
        analytics=_build_dataclass(AnalyticsConfig, raw.get("analytics", {})),
        notifications=_build_dataclass(NotificationsConfig, raw.get("notifications", {})),
        prep=_build_dataclass(PrepConfig, raw.get("prep", {})),
        voice_id=_build_dataclass(VoiceIdConfig, raw.get("voice_id", {})),
        tagging=_build_dataclass(TaggingConfig, raw.get("tagging", {})),
        insights=_build_dataclass(InsightsConfig, raw.get("insights", {})),
        automations=_build_dataclass(AutomationsConfig, raw.get("automations", {})),
        auto_arm=_build_dataclass(AutoArmConfig, raw.get("auto_arm", {})),
    )

    # Handle nested notification channel configs.
    notif_raw = raw.get("notifications", {})
    if "webhook" in notif_raw and isinstance(notif_raw["webhook"], dict):
        config.notifications.webhook = _build_dataclass(WebhookChannelConfig, notif_raw["webhook"])
    if "email" in notif_raw and isinstance(notif_raw["email"], dict):
        config.notifications.email = _build_dataclass(EmailChannelConfig, notif_raw["email"])

    # Expand user paths so downstream code doesn't need to worry about tildes.
    config.audio.temp_audio_dir = _expand_path(config.audio.temp_audio_dir)
    config.markdown.vault_path = _expand_path(config.markdown.vault_path)
    config.logging.log_file = _expand_path(config.logging.log_file)

    return config
