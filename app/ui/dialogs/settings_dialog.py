"""Settings dialog: AI provider configuration (vision / LLM / speech), local whisper and paths."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.config import AppConfig

PROVIDER_TABS = (
    ("vision", "AI Vision", "Vision model — analyses sampled frames of each scene"),
    ("llm", "Language Model", "Language model — emotional arc, summary and sound-design hints"),
    ("stt", "Speech-to-Text", "Speech recognition — transcribes the dialogue"),
)


class SettingsDialog(QDialog):
    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("Settings — AI providers, local models and paths")
        self.setMinimumWidth(640)
        layout = QVBoxLayout(self)
        tabs = QTabWidget(self)
        layout.addWidget(tabs)

        # -------------------------------------------------- AI providers tab
        ai_tab = QWidget(self)
        ai_layout = QVBoxLayout(ai_tab)
        self._provider_widgets: dict[str, dict] = {}
        for key, title, description in PROVIDER_TABS:
            group = QGroupBox(f"{title} — {description}", ai_tab)
            form = QFormLayout(group)
            combo = QComboBox(group)
            combo.addItem("None (disabled)", "none")
            combo.addItem("OpenAI-compatible API (OpenAI, Ollama, vLLM, LM Studio, OpenRouter…)", "openai_compatible")
            if key == "stt":
                combo.addItem("faster-whisper (local, optional package)", "faster_whisper")
            base_edit = QLineEdit(group)
            base_edit.setPlaceholderText("https://api.openai.com/v1   (local example: http://localhost:11434/v1)")
            model_edit = QLineEdit(group)
            model_edit.setPlaceholderText("model name, e.g. gpt-4o-mini / qwen2.5-vl / llama3.2-vision")
            key_edit = QLineEdit(group)
            key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            key_edit.setPlaceholderText("API key — stored only in the local config file, never in the repository")
            status = QLabel("", group)
            status.setObjectName("Muted")
            form.addRow("Provider", combo)
            form.addRow("Base URL", base_edit)
            form.addRow("Model", model_edit)
            form.addRow("API key", key_edit)
            form.addRow("Status", status)
            ai_layout.addWidget(group)
            self._provider_widgets[key] = {"combo": combo, "base": base_edit, "model": model_edit, "key": key_edit, "status": status}
            combo.currentIndexChanged.connect(lambda _i, k=key: self._refresh_status(k))
            base_edit.textChanged.connect(lambda _t, k=key: self._refresh_status(k))
            model_edit.textChanged.connect(lambda _t, k=key: self._refresh_status(k))

        whisper_group = QGroupBox("faster-whisper (local speech-to-text, optional)", ai_tab)
        whisper_form = QFormLayout(whisper_group)
        self.whisper_model = QComboBox(whisper_group)
        self.whisper_model.setEditable(True)
        self.whisper_model.addItems(["tiny", "base", "small", "medium", "large-v3"])
        self.whisper_device = QComboBox(whisper_group)
        self.whisper_device.addItems(["auto", "cpu", "cuda"])
        self.whisper_compute = QComboBox(whisper_group)
        self.whisper_compute.addItems(["int8", "float16", "float32"])
        whisper_form.addRow("Model size", self.whisper_model)
        whisper_form.addRow("Device", self.whisper_device)
        whisper_form.addRow("Compute type", self.whisper_compute)
        ai_layout.addWidget(whisper_group)

        env_note = QLabel(
            "Environment variables AAD_VISION_*, AAD_LLM_* and AAD_STT_* override these values (see .env.example). "
            "Provider settings are saved to the local config file with owner-only permissions. "
            "The core pipeline works fully offline with the 'None' providers.",
            ai_tab,
        )
        env_note.setObjectName("Muted")
        env_note.setWordWrap(True)
        ai_layout.addWidget(env_note)
        ai_layout.addStretch(1)
        tabs.addTab(ai_tab, "AI Providers")

        # --------------------------------------------------------- Paths tab
        paths_tab = QWidget(self)
        paths_form = QFormLayout(paths_tab)
        self.ffmpeg_edit = QLineEdit(paths_tab)
        self.ffprobe_edit = QLineEdit(paths_tab)
        paths_form.addRow("FFmpeg executable", self.ffmpeg_edit)
        paths_form.addRow("FFprobe executable", self.ffprobe_edit)
        for label, value in (
            ("Library database", str(config.library_db)),
            ("Cache directory", str(config.cache_dir)),
            ("Local config file", str(config.config_file)),
        ):
            read_only = QLineEdit(paths_tab)
            read_only.setText(value)
            read_only.setReadOnly(True)
            paths_form.addRow(label, read_only)

        sfx_group = QGroupBox("Hiệu ứng âm thanh (SFX)", paths_tab)
        sfx_form = QFormLayout(sfx_group)
        self.synth_sfx_check = QCheckBox("Tự tổng hợp SFX bằng code theo ngữ cảnh khi thư viện không có âm phù hợp", sfx_group)
        self.synth_sfx_check.setChecked(True)
        sfx_note = QLabel(
            "Khi bật: khoảnh khắc cần hiệu ứng (chuyển cảnh, impact, nhấn mạnh…) mà thư viện SFX không có âm khớp sẽ được app "
            "tự tổng hợp bằng code (whoosh, swipe, riser, impact/boom, pop, chime, thud, hồi hộp…) và lưu ở "
            f"{Path(config.home_dir) / 'generated' / 'sfx'}. Tắt để chỉ dùng thư viện như trước.",
            sfx_group,
        )
        sfx_note.setObjectName("Muted")
        sfx_note.setWordWrap(True)
        sfx_form.addRow("", self.synth_sfx_check)
        sfx_form.addRow(sfx_note)
        paths_form.addRow(sfx_group)

        update_group = QGroupBox("Cập nhật từ GitHub (tự cập nhật trong app)", paths_tab)
        update_form = QFormLayout(update_group)
        self.update_repo_edit = QLineEdit(update_group)
        self.update_repo_edit.setPlaceholderText("owner/AI-AUDIO-DIRECTOR  (vd: ten-tai-khoan/AI-AUDIO-DIRECTOR)")
        self.update_repo_edit.setToolTip("Repo GitHub chứa các bản Release (dạng owner/tên-repo). Dán cả link GitHub cũng được.")
        self.auto_update_check = QCheckBox("Tự kiểm tra cập nhật khi mở app", update_group)
        self.auto_update_check.setChecked(True)
        update_note = QLabel(
            "Khi GitHub Releases có bản mới hơn, app sẽ hỏi và tự tải gói nguồn (AI-AUDIO-DIRECTOR-v…-source.zip) "
            "về ghi đè mã nguồn rồi khởi động lại. Dữ liệu của bạn (~/.ai_audio_director), .venv và .env không bị đụng tới. "
            "Bản cài đặt (app đóng gói) chỉ mở trang tải bản mới.",
            update_group,
        )
        update_note.setObjectName("Muted")
        update_note.setWordWrap(True)
        update_form.addRow("GitHub repo", self.update_repo_edit)
        update_form.addRow("", self.auto_update_check)
        update_form.addRow(update_note)
        paths_form.addRow(update_group)
        tabs.addTab(paths_tab, "Paths & Data")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._load()

    def _load(self) -> None:
        for key, settings in (("vision", self.config.vision), ("llm", self.config.llm), ("stt", self.config.stt)):
            widgets = self._provider_widgets[key]
            index = widgets["combo"].findData(settings.provider)
            widgets["combo"].setCurrentIndex(index if index >= 0 else 0)
            widgets["base"].setText(settings.base_url)
            widgets["model"].setText(settings.model)
            widgets["key"].setText(settings.api_key)
        self.whisper_model.setCurrentText(self.config.whisper_model)
        index = self.whisper_device.findText(self.config.whisper_device)
        self.whisper_device.setCurrentIndex(index if index >= 0 else 0)
        index = self.whisper_compute.findText(self.config.whisper_compute_type)
        self.whisper_compute.setCurrentIndex(index if index >= 0 else 0)
        self.ffmpeg_edit.setText(self.config.ffmpeg)
        self.ffprobe_edit.setText(self.config.ffprobe)
        self.update_repo_edit.setText(self.config.update_repo)
        self.auto_update_check.setChecked(bool(self.config.auto_check_updates))
        self.synth_sfx_check.setChecked(bool(getattr(self.config, "synth_sfx", True)))
        for key in self._provider_widgets:
            self._refresh_status(key)

    def _refresh_status(self, key: str) -> None:
        widgets = self._provider_widgets[key]
        provider = str(widgets["combo"].currentData() or "none")
        if provider == "openai_compatible":
            ready = bool(widgets["base"].text().strip() and widgets["model"].text().strip())
            text = "Configured — will be used during analysis." if ready else "Incomplete: base URL and model are required."
        elif provider == "faster_whisper":
            text = "Configured — requires the optional faster-whisper package."
        else:
            text = "Not configured (disabled)."
        widgets["status"].setText(text)
        widgets["base"].setEnabled(provider == "openai_compatible")
        widgets["model"].setEnabled(provider != "none")
        widgets["key"].setEnabled(provider == "openai_compatible")

    def apply_to_config(self) -> None:
        for key, settings in (("vision", self.config.vision), ("llm", self.config.llm), ("stt", self.config.stt)):
            widgets = self._provider_widgets[key]
            settings.provider = str(widgets["combo"].currentData() or "none")
            settings.base_url = widgets["base"].text().strip()
            settings.model = widgets["model"].text().strip()
            settings.api_key = widgets["key"].text().strip()
        self.config.whisper_model = self.whisper_model.currentText().strip() or "small"
        self.config.whisper_device = self.whisper_device.currentText()
        self.config.whisper_compute_type = self.whisper_compute.currentText()
        self.config.ffmpeg = self.ffmpeg_edit.text().strip() or "ffmpeg"
        self.config.ffprobe = self.ffprobe_edit.text().strip() or "ffprobe"
        self.config.update_repo = self.update_repo_edit.text().strip()
        self.config.auto_check_updates = bool(self.auto_update_check.isChecked())
        self.config.synth_sfx = bool(self.synth_sfx_check.isChecked())
