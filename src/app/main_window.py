from __future__ import annotations

from pathlib import Path
from typing import Literal

from PySide6.QtCore import QObject, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QComboBox,
    QSplitter,
    QStyle,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.app_paths import default_project_folder, project_download_dir, projects_root
from app.logging_config import LOG_DIR
from app.models import Asset, Character, Outfit, Project, now_iso
from app.services.asset_parser import characters_from_payload, props_from_payload, scenes_from_payload
from app.services.document_loader import load_docx_file, load_text_file
from app.services.image_options import RATIO_TO_SIZE, normalize_image_ratio
from app.services.model_client import GeekNowClient, GeekNowConfig, ModelClientError
from app.services.prompt_builder import build_asset_image_prompt, build_character_image_prompt
from app.storage.settings_store import AppSettings, load_settings, save_settings
from app.storage.project_store import PROJECT_FILTER, load_project, save_project


AssetKind = Literal["character", "scene", "prop", "outfit"]


class ExtractWorker(QObject):
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, config: GeekNowConfig, novel_text: str) -> None:
        super().__init__()
        self.config = config
        self.novel_text = novel_text

    def run(self) -> None:
        try:
            payload = GeekNowClient(self.config).extract_assets(self.novel_text)
        except (ModelClientError, ValueError) as exc:
            self.failed.emit(str(exc))
            return
        self.finished.emit(payload)


class GenerateWorker(QObject):
    progress = Signal(int, int, str, str)
    item_finished = Signal(str, bool, str, str)
    finished = Signal(list)

    def __init__(self, config: GeekNowConfig, jobs: list[dict[str, str]]) -> None:
        super().__init__()
        self.config = config
        self.jobs = jobs

    def run(self) -> None:
        failed: list[str] = []
        client = GeekNowClient(self.config)
        total = len(self.jobs)
        for index, job in enumerate(self.jobs, start=1):
            name = job["name"]
            self.progress.emit(index, total, job["id"], name)
            try:
                output_path = client.generate_image(job["prompt"], job["output_path"])
            except ModelClientError as exc:
                failed.append(name)
                self.item_finished.emit(job["id"], False, "", str(exc))
                continue
            self.item_finished.emit(job["id"], True, str(output_path), "")
        self.finished.emit(failed)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.project = Project()
        self.settings = load_settings()
        self.project_path: Path | None = None
        self.current_kind: AssetKind | None = None
        self.current_id: str | None = None
        self._syncing = False
        self.is_dirty = False
        self._task_thread: QThread | None = None
        self._task_worker: QObject | None = None

        self._update_window_title()
        self._build_ui()
        self._apply_dark_theme()
        self._refresh_all()

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(14, 14, 14, 12)
        root_layout.setSpacing(12)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.new_button = QPushButton("新建项目")
        self.open_button = QPushButton("打开项目")
        self.save_button = QPushButton("保存项目")
        self.import_txt_button = QPushButton("导入 TXT")
        self.import_docx_button = QPushButton("导入 DOCX")
        self.extract_button = QPushButton("提取资产")
        self.extract_button.setObjectName("primaryButton")
        self.open_project_dir_button = QPushButton("打开项目目录")
        self.open_download_dir_button = QPushButton("打开下载目录")
        self.open_log_dir_button = QPushButton("打开日志目录")
        self._decorate_main_buttons()

        for button in (
            self.new_button,
            self.open_button,
            self.save_button,
            self.import_txt_button,
            self.import_docx_button,
            self.extract_button,
            self.open_project_dir_button,
            self.open_download_dir_button,
            self.open_log_dir_button,
        ):
            toolbar.addWidget(button)
        toolbar.addStretch(1)

        root_layout.addLayout(toolbar)

        self.main_tabs = QTabWidget()
        self.workspace_tab = QWidget()
        workspace_layout = QVBoxLayout(self.workspace_tab)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(12)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("mainSplitter")
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_middle_panel())
        splitter.addWidget(self._build_detail_panel())
        splitter.setSizes([420, 330, 520])
        workspace_layout.addWidget(splitter, 1)

        bottom_panel = QWidget()
        bottom_panel.setObjectName("controlBar")
        bottom = QHBoxLayout(bottom_panel)
        bottom.setContentsMargins(10, 10, 10, 10)
        bottom.setSpacing(8)
        self.style_input = QLineEdit()
        self.style_input.setPlaceholderText("全局风格，例如：写实电影概念设计，黑色服装，高级质感")
        self._install_chinese_context_menu(self.style_input)
        self.output_dir_input = QLineEdit()
        self.output_dir_input.setPlaceholderText("图片输出目录，留空时保存到当前项目文件夹的 pdownload")
        self._install_chinese_context_menu(self.output_dir_input)
        self.image_size_combo = QComboBox()
        self.image_size_combo.addItems(list(RATIO_TO_SIZE.keys()))
        self.pick_output_button = QPushButton("选择目录")
        self.generate_current_button = QPushButton("生成当前")
        self.generate_all_button = QPushButton("生成全部")
        self.generate_current_button.setObjectName("primaryButton")
        self.generate_all_button.setObjectName("primaryButton")
        self._set_button_icon(self.pick_output_button, QStyle.StandardPixmap.SP_DirOpenIcon)
        self._set_button_icon(self.generate_current_button, QStyle.StandardPixmap.SP_MediaPlay)
        self._set_button_icon(self.generate_all_button, QStyle.StandardPixmap.SP_DialogApplyButton)

        bottom.addWidget(QLabel("风格"))
        bottom.addWidget(self.style_input, 2)
        bottom.addWidget(QLabel("输出"))
        bottom.addWidget(self.output_dir_input, 2)
        bottom.addWidget(QLabel("比例"))
        bottom.addWidget(self.image_size_combo)
        bottom.addWidget(self.pick_output_button)
        bottom.addWidget(self.generate_current_button)
        bottom.addWidget(self.generate_all_button)
        workspace_layout.addWidget(bottom_panel)

        self.main_tabs.addTab(self.workspace_tab, "工作区")
        self.main_tabs.addTab(self._build_api_settings_panel(), "API 设置")
        root_layout.addWidget(self.main_tabs, 1)

        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("statusLabel")
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(2, 0, 2, 0)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.progress_bar, 2)
        root_layout.addLayout(status_row)

        self.setCentralWidget(root)

        self.new_button.clicked.connect(self.new_project)
        self.open_button.clicked.connect(self.open_project)
        self.save_button.clicked.connect(self.save_project)
        self.import_txt_button.clicked.connect(self.import_txt)
        self.import_docx_button.clicked.connect(self.import_docx)
        self.extract_button.clicked.connect(self.extract_assets)
        self.open_project_dir_button.clicked.connect(self.open_project_dir)
        self.open_download_dir_button.clicked.connect(self.open_download_dir)
        self.open_log_dir_button.clicked.connect(self.open_log_dir)
        self.pick_output_button.clicked.connect(self.pick_output_dir)
        self.generate_current_button.clicked.connect(self.generate_current)
        self.generate_all_button.clicked.connect(self.generate_all)
        self.style_input.textChanged.connect(self._write_common_inputs)
        self.output_dir_input.textChanged.connect(self._write_common_inputs)
        self.image_size_combo.currentTextChanged.connect(self._write_common_inputs)

    def _build_left_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("surfacePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(self._section_label("项目列表"))
        self.project_list = QListWidget()
        self.project_list.setMaximumHeight(150)
        self.project_list.setSpacing(2)
        self.project_list.itemDoubleClicked.connect(self.open_project_from_list)
        layout.addWidget(self.project_list)

        project_buttons = QHBoxLayout()
        self.refresh_project_list_button = QPushButton("刷新项目列表")
        self.refresh_project_list_button.setObjectName("subtleButton")
        self._set_button_icon(self.refresh_project_list_button, QStyle.StandardPixmap.SP_BrowserReload)
        self.refresh_project_list_button.clicked.connect(self._refresh_project_list)
        project_buttons.addWidget(self.refresh_project_list_button)
        layout.addLayout(project_buttons)

        layout.addWidget(self._section_label("小说正文"))
        self.novel_text = QTextEdit()
        self.novel_text.setPlaceholderText("把小说粘贴到这里，或导入 TXT / DOCX 文件。")
        self._install_chinese_context_menu(self.novel_text)
        self.novel_text.textChanged.connect(self._write_common_inputs)
        layout.addWidget(self.novel_text, 1)
        return panel

    def _build_api_settings_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        title = QLabel("API 设置")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        form_widget = QWidget()
        form_widget.setObjectName("settingsCard")
        form = QFormLayout(form_widget)
        form.setContentsMargins(16, 16, 16, 16)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)

        self.api_key_input = QLineEdit()
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("在这里填写 geeknow.top API Key")
        self._install_chinese_context_menu(self.api_key_input)

        self.base_url_label = QLabel(self.settings.base_url)
        self.language_model_label = QLabel(self.settings.language_model)
        self.image_model_label = QLabel(self.settings.image_model)
        for label in (self.base_url_label, self.language_model_label, self.image_model_label):
            label.setObjectName("modelValue")
        self.api_note_label = QLabel("API Key 只保存在本机配置中，不会写入项目文件。")
        self.api_note_label.setObjectName("mutedLabel")
        self.api_note_label.setWordWrap(True)

        form.addRow("API Key", self.api_key_input)
        form.addRow("服务地址", self.base_url_label)
        form.addRow("文本大语言模型", self.language_model_label)
        form.addRow("图片生成模型", self.image_model_label)
        form.addRow("", self.api_note_label)
        layout.addWidget(form_widget)
        layout.addStretch(1)

        self.api_key_input.textChanged.connect(self._write_common_inputs)
        return panel

    def _build_middle_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("surfacePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.asset_tabs = QTabWidget()

        self.character_list = QListWidget()
        self.scene_list = QListWidget()
        self.prop_list = QListWidget()
        for asset_list in (self.character_list, self.scene_list, self.prop_list):
            asset_list.setSpacing(2)

        self.asset_tabs.addTab(self.character_list, "人物")
        self.asset_tabs.addTab(self.scene_list, "场景")
        self.asset_tabs.addTab(self.prop_list, "道具")
        layout.addWidget(self.asset_tabs, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.add_button = QPushButton("新增")
        self.delete_button = QPushButton("删除")
        self.add_outfit_button = QPushButton("新增服饰")
        self._set_button_icon(self.add_button, QStyle.StandardPixmap.SP_FileDialogNewFolder)
        self._set_button_icon(self.delete_button, QStyle.StandardPixmap.SP_TrashIcon)
        self._set_button_icon(self.add_outfit_button, QStyle.StandardPixmap.SP_FileIcon)
        self.delete_button.setObjectName("dangerButton")
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.delete_button)
        buttons.addWidget(self.add_outfit_button)
        layout.addLayout(buttons)

        self.character_list.currentItemChanged.connect(self._select_character_item)
        self.scene_list.currentItemChanged.connect(self._select_scene_item)
        self.prop_list.currentItemChanged.connect(self._select_prop_item)
        self.asset_tabs.currentChanged.connect(lambda _: self._update_add_outfit_enabled())
        self.add_button.clicked.connect(self.add_asset)
        self.delete_button.clicked.connect(self.delete_current)
        self.add_outfit_button.clicked.connect(self.add_outfit)
        return panel

    def _build_detail_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("surfacePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(self._section_label("资产详情"))

        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.name_input = QLineEdit()
        self._install_chinese_context_menu(self.name_input)
        self.type_input = QLineEdit()
        self._install_chinese_context_menu(self.type_input)
        self.description_input = QTextEdit()
        self._install_chinese_context_menu(self.description_input)
        self.description_input.setMinimumHeight(90)
        self.extra_input = QTextEdit()
        self._install_chinese_context_menu(self.extra_input)
        self.extra_input.setMinimumHeight(80)
        self.summary_input = QTextEdit()
        self._install_chinese_context_menu(self.summary_input)
        self.summary_input.setMinimumHeight(80)
        self.prompt_input = QTextEdit()
        self._install_chinese_context_menu(self.prompt_input)
        self.prompt_input.setMinimumHeight(120)
        self.generation_status = QLabel("未生成")
        self.image_path_label = QLabel("")
        self.image_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.image_path_label.setWordWrap(True)
        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.preview_label = QLabel("暂无图片")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(260)
        self.preview_label.setObjectName("previewLabel")
        self.open_image_dir_button = QPushButton("打开图片目录")
        self.open_image_dir_button.setObjectName("subtleButton")
        self._set_button_icon(self.open_image_dir_button, QStyle.StandardPixmap.SP_DirOpenIcon)

        self.detail_rows: dict[str, tuple[QLabel, QWidget]] = {}

        def add_detail_row(key: str, label_text: str, widget: QWidget) -> None:
            label = QLabel(label_text)
            self.detail_rows[key] = (label, widget)
            form.addRow(label, widget)

        add_detail_row("name", "名称", self.name_input)
        add_detail_row("type", "类型/身份", self.type_input)
        add_detail_row("description", "描述", self.description_input)
        add_detail_row("extra", "补充信息", self.extra_input)
        add_detail_row("summary", "出场摘要", self.summary_input)
        add_detail_row("prompt", "图片提示词", self.prompt_input)
        add_detail_row("status", "生成状态", self.generation_status)
        add_detail_row("image_path", "图片路径", self.image_path_label)
        add_detail_row("error", "失败原因", self.error_label)
        layout.addWidget(form_widget, 1)
        layout.addWidget(self.preview_label)
        layout.addWidget(self.open_image_dir_button)

        for widget in (
            self.name_input,
            self.type_input,
            self.description_input,
            self.extra_input,
            self.summary_input,
            self.prompt_input,
        ):
            if isinstance(widget, QLineEdit):
                widget.textChanged.connect(self._write_detail_inputs)
            else:
                widget.textChanged.connect(self._write_detail_inputs)
        self.open_image_dir_button.clicked.connect(self.open_current_image_dir)
        self._apply_compact_detail_fields()
        return panel

    def _section_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        return label

    def _decorate_main_buttons(self) -> None:
        button_icons = (
            (self.new_button, QStyle.StandardPixmap.SP_FileDialogNewFolder),
            (self.open_button, QStyle.StandardPixmap.SP_DirOpenIcon),
            (self.save_button, QStyle.StandardPixmap.SP_DialogSaveButton),
            (self.import_txt_button, QStyle.StandardPixmap.SP_FileIcon),
            (self.import_docx_button, QStyle.StandardPixmap.SP_FileIcon),
            (self.extract_button, QStyle.StandardPixmap.SP_ArrowRight),
            (self.open_project_dir_button, QStyle.StandardPixmap.SP_DirIcon),
            (self.open_download_dir_button, QStyle.StandardPixmap.SP_DriveHDIcon),
            (self.open_log_dir_button, QStyle.StandardPixmap.SP_MessageBoxInformation),
        )
        for button, icon in button_icons:
            self._set_button_icon(button, icon)

    def _set_button_icon(self, button: QPushButton, icon: QStyle.StandardPixmap) -> None:
        button.setIcon(self.style().standardIcon(icon))
        button.setIconSize(QSize(16, 16))
        button.setMinimumHeight(34)

    def _apply_dark_theme(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background: #08090b;
                color: #f4f4f5;
                font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI";
                font-size: 14px;
            }
            QWidget#appRoot {
                background: #08090b;
            }
            QWidget#surfacePanel, QWidget#controlBar, QWidget#settingsCard {
                background: #101115;
                border: 1px solid #252730;
                border-radius: 8px;
            }
            QSplitter::handle {
                background: #08090b;
                width: 8px;
            }
            QLabel {
                background: transparent;
            }
            QLabel#sectionLabel {
                color: #fafafa;
                font-size: 14px;
                font-weight: 700;
                padding: 1px 0 4px 0;
            }
            QTextEdit, QLineEdit, QListWidget {
                background: #17181d;
                color: #f7f7f8;
                border: 1px solid #30323b;
                border-radius: 6px;
                padding: 7px;
                selection-background-color: #2563eb;
            }
            QTextEdit:hover, QLineEdit:hover, QListWidget:hover, QComboBox:hover {
                border-color: #414552;
            }
            QTextEdit:focus, QLineEdit:focus, QListWidget:focus, QComboBox:focus {
                border: 1px solid #4f8cff;
            }
            QListWidget::item {
                padding: 7px 8px;
                border-radius: 5px;
                margin: 1px 0;
            }
            QListWidget::item:hover {
                background: #22242b;
            }
            QListWidget::item:selected {
                background: #2563eb;
                color: #ffffff;
            }
            QPushButton {
                background: #1b1d23;
                border: 1px solid #363945;
                border-radius: 6px;
                padding: 7px 12px;
                color: #f5f5f5;
            }
            QPushButton:hover {
                background: #242731;
                border-color: #5a6272;
            }
            QPushButton:pressed {
                background: #15171c;
                border-color: #6b7280;
            }
            QPushButton#primaryButton {
                background: #2563eb;
                border-color: #4f8cff;
                color: #ffffff;
                font-weight: 600;
            }
            QPushButton#primaryButton:hover {
                background: #2f72ff;
            }
            QPushButton#primaryButton:pressed {
                background: #1d4ed8;
            }
            QPushButton#dangerButton {
                background: #24181b;
                border-color: #513039;
                color: #ffd7de;
            }
            QPushButton#dangerButton:hover {
                background: #341f25;
                border-color: #8a3d4b;
            }
            QPushButton#subtleButton {
                background: #15171c;
                border-color: #2b2e37;
                color: #d4d4d8;
            }
            QPushButton#subtleButton:hover {
                background: #20232a;
                border-color: #454b57;
            }
            QPushButton:disabled {
                color: #6b7280;
                background: #121318;
                border-color: #24262d;
            }
            QComboBox {
                background: #17181d;
                color: #f7f7f8;
                border: 1px solid #30323b;
                border-radius: 6px;
                padding: 7px 28px 7px 8px;
                min-height: 18px;
            }
            QComboBox::drop-down {
                border: 0;
                width: 24px;
            }
            QComboBox QAbstractItemView {
                background: #17181d;
                color: #f7f7f8;
                border: 1px solid #30323b;
                selection-background-color: #2563eb;
            }
            QTabWidget::pane {
                border: 0;
                margin-top: 8px;
            }
            QTabBar::tab {
                background: #111217;
                color: #c6c8d0;
                padding: 8px 18px;
                border: 1px solid #262933;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 4px;
            }
            QTabBar::tab:hover {
                background: #1a1c23;
                color: #ffffff;
            }
            QTabBar::tab:selected {
                background: #2563eb;
                color: #ffffff;
                border-color: #4f8cff;
            }
            QProgressBar {
                background: #15171c;
                border: 1px solid #30323b;
                border-radius: 6px;
                text-align: center;
                min-height: 18px;
                color: #e5e7eb;
            }
            QProgressBar::chunk {
                background: #16a34a;
                border-radius: 5px;
            }
            QLabel#statusLabel {
                color: #9ca3af;
            }
            QLabel#sectionTitle {
                font-size: 20px;
                font-weight: 700;
                color: #ffffff;
            }
            QLabel#mutedLabel {
                color: #9ca3af;
            }
            QLabel#modelValue {
                color: #dbeafe;
                background: #17181d;
                border: 1px solid #30323b;
                border-radius: 6px;
                padding: 7px 9px;
            }
            QLabel#previewLabel {
                background: #0b0c10;
                border: 1px solid #30323b;
                border-radius: 8px;
                color: #71717a;
            }
            """
        )

    def _apply_compact_detail_fields(self) -> None:
        visible_keys = {"name", "prompt", "status", "image_path", "error"}
        for key, (label, widget) in self.detail_rows.items():
            visible = key in visible_keys
            label.setVisible(visible)
            widget.setVisible(visible)

    def _install_chinese_context_menu(self, widget: QLineEdit | QTextEdit) -> None:
        widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        widget.customContextMenuRequested.connect(
            lambda pos, source=widget: self._show_chinese_context_menu(source, pos)
        )

    def _show_chinese_context_menu(self, widget: QLineEdit | QTextEdit, pos) -> None:
        menu = widget.createStandardContextMenu()
        translations = {
            "Undo": "撤销",
            "Redo": "重做",
            "Cut": "剪切",
            "Copy": "复制",
            "Paste": "粘贴",
            "Delete": "删除",
            "Select All": "全选",
        }
        for action in menu.actions():
            text = action.text()
            parts = text.split("\t", 1)
            key = parts[0].replace("&", "").strip()
            if key in translations:
                shortcut = f"\t{parts[1]}" if len(parts) > 1 else ""
                action.setText(f"{translations[key]}{shortcut}")
        menu.exec(widget.mapToGlobal(pos))

    def _show_message(self, title: str, message: str, icon: QMessageBox.Icon) -> None:
        box = QMessageBox(self)
        box.setIcon(icon)
        box.setWindowTitle(title)
        box.setText(message)
        box.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
        box.exec()

    def _confirm_delete(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("确认删除")
        box.setText("确定删除当前选中的资产吗？")
        delete_button = box.addButton("删除", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() == delete_button

    def _refresh_all(self) -> None:
        self._syncing = True
        self.novel_text.setPlainText(self.project.novel_text)
        self.api_key_input.setText(self.settings.api_key or self.project.api_key)
        self.base_url_label.setText(self.settings.base_url)
        self.language_model_label.setText(self.settings.language_model)
        self.image_model_label.setText(self.settings.image_model)
        self.style_input.setText(self.project.global_style)
        self.output_dir_input.setText(self.project.image_output_dir)
        index = self.image_size_combo.findText(normalize_image_ratio(self.settings.image_size))
        self.image_size_combo.setCurrentIndex(index if index >= 0 else 0)
        self._syncing = False
        self._refresh_project_list()
        self._refresh_lists()
        self._clear_detail()
        self._update_window_title()

    def _mark_dirty(self) -> None:
        if not self.is_dirty:
            self.is_dirty = True
            self._update_window_title()

    def _clear_dirty(self) -> None:
        self.is_dirty = False
        self._update_window_title()

    def _update_window_title(self) -> None:
        name = self.project_path.name if self.project_path else "未命名项目"
        marker = " *" if self.is_dirty else ""
        self.setWindowTitle(f"小说资产生成器 - {name}{marker}")

    def _target_snapshot(self, target: Character | Outfit | Asset) -> tuple:
        return (target.name, target.prompt)

    def _refresh_lists(self) -> None:
        self.character_list.clear()
        for character in self.project.characters:
            item = QListWidgetItem(character.name)
            item.setData(Qt.ItemDataRole.UserRole, ("character", character.id))
            self.character_list.addItem(item)
            for outfit in character.outfits:
                outfit_item = QListWidgetItem(f"  服饰：{outfit.name}")
                outfit_item.setData(Qt.ItemDataRole.UserRole, ("outfit", outfit.id))
                self.character_list.addItem(outfit_item)

        self.scene_list.clear()
        for scene in self.project.scenes:
            item = QListWidgetItem(scene.name)
            item.setData(Qt.ItemDataRole.UserRole, ("scene", scene.id))
            self.scene_list.addItem(item)

        self.prop_list.clear()
        for prop in self.project.props:
            item = QListWidgetItem(prop.name)
            item.setData(Qt.ItemDataRole.UserRole, ("prop", prop.id))
            self.prop_list.addItem(item)
        self._update_add_outfit_enabled()

    def _refresh_project_list(self) -> None:
        if not hasattr(self, "project_list"):
            return
        self.project_list.clear()
        root = projects_root()
        project_files: list[Path] = []
        project_files.extend(
            sorted(root.glob("*.novelasset.json"), key=lambda item: item.stat().st_mtime, reverse=True)
        )
        for folder in sorted(
            [item for item in root.iterdir() if item.is_dir() and item.name != "未保存项目"],
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        ):
            files = sorted(folder.glob("*.novelasset.json"))
            project_files.extend(files)

        if not project_files:
            item = QListWidgetItem("暂无项目")
            item.setData(Qt.ItemDataRole.UserRole, "")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.project_list.addItem(item)
            return

        current_path = self.project_path.resolve() if self.project_path else None
        for path in project_files:
            if path.parent.resolve() == root.resolve():
                display = path.name.removesuffix(".novelasset.json")
            else:
                display = path.parent.name
            if current_path and path.resolve() == current_path:
                display = f"{display}（当前）"
            item = QListWidgetItem(display)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.project_list.addItem(item)

    def _write_common_inputs(self) -> None:
        if self._syncing:
            return
        old_values = (
            self.project.novel_text,
            self.project.global_style,
            self.project.image_output_dir,
        )
        self.project.novel_text = self.novel_text.toPlainText()
        self.settings.api_key = self.api_key_input.text()
        self.settings.image_size = self.image_size_combo.currentText()
        save_settings(self.settings)
        self.project.global_style = self.style_input.text()
        self.project.image_output_dir = self.output_dir_input.text()
        new_values = (
            self.project.novel_text,
            self.project.global_style,
            self.project.image_output_dir,
        )
        if old_values != new_values:
            self._mark_dirty()

    def _write_detail_inputs(self) -> None:
        if self._syncing or not self.current_kind or not self.current_id:
            return
        target = self._find_current()
        if target is None:
            return
        before = self._target_snapshot(target)

        target.name = self.name_input.text()
        target.prompt = self.prompt_input.toPlainText()
        if before != self._target_snapshot(target):
            self._mark_dirty()
        self._refresh_current_list_label()

    def _select_character_item(self, current: QListWidgetItem | None) -> None:
        if current is None:
            return
        kind, item_id = current.data(Qt.ItemDataRole.UserRole)
        self._select_item(kind, item_id)

    def _select_scene_item(self, current: QListWidgetItem | None) -> None:
        if current is None:
            return
        kind, item_id = current.data(Qt.ItemDataRole.UserRole)
        self._select_item(kind, item_id)

    def _select_prop_item(self, current: QListWidgetItem | None) -> None:
        if current is None:
            return
        kind, item_id = current.data(Qt.ItemDataRole.UserRole)
        self._select_item(kind, item_id)

    def _select_item(self, kind: AssetKind, item_id: str) -> None:
        self.current_kind = kind
        self.current_id = item_id
        self._load_detail()
        self._update_add_outfit_enabled()

    def _load_detail(self) -> None:
        target = self._find_current()
        self._syncing = True
        if target is None:
            self._clear_detail()
            self._syncing = False
            return

        self.name_input.setText(target.name)
        if isinstance(target, Character):
            self.type_input.setText(target.role)
            self.description_input.setPlainText(target.appearance)
            self.extra_input.setPlainText(target.relationships)
            self.summary_input.setPlainText(target.summary)
            self.prompt_input.setPlainText(target.prompt)
            self.generation_status.setText("人物本体不直接生成，请选择服饰版本")
            self.image_path_label.setText("")
            self.error_label.setText("")
        elif isinstance(target, Outfit):
            self.type_input.setText("人物服饰")
            self.description_input.setPlainText(target.description)
            self.extra_input.setPlainText("人物服饰版本会结合所属人物描述生成。")
            self.summary_input.setPlainText("")
            self.prompt_input.setPlainText(target.prompt)
            self._set_generation_labels(target.generation.status, target.generation.image_path, target.generation.error)
        else:
            self.type_input.setText(target.type)
            self.description_input.setPlainText(target.description)
            self.extra_input.setPlainText(target.key_elements)
            self.summary_input.setPlainText(target.summary)
            self.prompt_input.setPlainText(target.prompt)
            self._set_generation_labels(target.generation.status, target.generation.image_path, target.generation.error)
        self._syncing = False

    def _set_generation_labels(self, status: str, image_path: str, error: str) -> None:
        self.generation_status.setText(status or "未生成")
        self.image_path_label.setText(image_path or "")
        self.error_label.setText(error or "")
        self._refresh_preview(image_path)

    def _clear_detail(self) -> None:
        self._syncing = True
        self.name_input.clear()
        self.type_input.clear()
        self.description_input.clear()
        self.extra_input.clear()
        self.summary_input.clear()
        self.prompt_input.clear()
        self.generation_status.setText("未选择资产")
        self.image_path_label.clear()
        self.error_label.clear()
        self.preview_label.setText("暂无图片")
        self.preview_label.setPixmap(QPixmap())
        self._syncing = False

    def _refresh_preview(self, image_path: str) -> None:
        path = Path(image_path) if image_path else None
        if not path or not path.exists():
            self.preview_label.setText("暂无图片")
            self.preview_label.setPixmap(QPixmap())
            return
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            self.preview_label.setText("图片无法预览")
            self.preview_label.setPixmap(QPixmap())
            return
        scaled = pixmap.scaled(
            self.preview_label.width() or 420,
            260,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview_label.setText("")
        self.preview_label.setPixmap(scaled)

    def open_current_image_dir(self) -> None:
        target = self._find_current()
        if target is None or isinstance(target, Character):
            self._show_message("没有图片", "请先选择已经生成图片的资产。", QMessageBox.Icon.Information)
            return
        image_path = Path(target.generation.image_path) if target.generation.image_path else None
        if not image_path or not image_path.exists():
            self._show_message("没有图片", "当前资产还没有可打开的图片。", QMessageBox.Icon.Information)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(image_path.parent)))

    def _find_current(self) -> Character | Outfit | Asset | None:
        if not self.current_kind or not self.current_id:
            return None
        if self.current_kind == "character":
            return self._find_character(self.current_id)
        if self.current_kind == "outfit":
            return self._find_outfit(self.current_id)
        collection = self.project.scenes if self.current_kind == "scene" else self.project.props
        return next((item for item in collection if item.id == self.current_id), None)

    def _find_character(self, character_id: str) -> Character | None:
        return next((item for item in self.project.characters if item.id == character_id), None)

    def _find_outfit(self, outfit_id: str) -> Outfit | None:
        for character in self.project.characters:
            for outfit in character.outfits:
                if outfit.id == outfit_id:
                    return outfit
        return None

    def _find_outfit_parent(self, outfit_id: str) -> Character | None:
        for character in self.project.characters:
            if any(outfit.id == outfit_id for outfit in character.outfits):
                return character
        return None

    def _refresh_current_list_label(self) -> None:
        current_list = {
            "character": self.character_list,
            "outfit": self.character_list,
            "scene": self.scene_list,
            "prop": self.prop_list,
        }.get(self.current_kind)
        if not current_list:
            return
        item = current_list.currentItem()
        target = self._find_current()
        if item and target:
            item.setText(f"  服饰：{target.name}" if isinstance(target, Outfit) else target.name)

    def _update_add_outfit_enabled(self) -> None:
        self.add_outfit_button.setEnabled(self.asset_tabs.currentIndex() == 0)

    def new_project(self) -> None:
        if not self._confirm_discard_changes():
            return
        self.project = Project()
        self.project_path = None
        self.is_dirty = False
        self.current_kind = None
        self.current_id = None
        self._refresh_all()
        self._refresh_project_list()
        self.status_label.setText("已新建项目")

    def open_project(self) -> None:
        if not self._confirm_discard_changes():
            return
        path, _ = QFileDialog.getOpenFileName(self, "打开项目", str(projects_root()), PROJECT_FILTER)
        if not path:
            return
        self._open_project_path(Path(path))

    def open_project_from_list(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if not path:
            return
        if not self._confirm_discard_changes():
            return
        self._open_project_path(Path(path))

    def _open_project_path(self, path: Path) -> None:
        try:
            self.project = load_project(path)
            self.project_path = path
        except Exception as exc:
            self._show_message("打开失败", str(exc), QMessageBox.Icon.Critical)
            return
        self.is_dirty = False
        self.current_kind = None
        self.current_id = None
        self._refresh_all()
        self.status_label.setText(f"已打开项目：{path}")

    def save_project(self) -> None:
        self._write_common_inputs()
        if self.project_path is None:
            default_file = default_project_folder() / "项目.novelasset.json"
            path, _ = QFileDialog.getSaveFileName(self, "保存项目", str(default_file), PROJECT_FILTER)
            if not path:
                return
            self.project_path = Path(path)
        try:
            save_project(self.project, self.project_path)
        except Exception as exc:
            self._show_message("保存失败", str(exc), QMessageBox.Icon.Critical)
            return
        self._clear_dirty()
        self._refresh_project_list()
        self.status_label.setText(f"已保存项目：{self.project_path}")

    def import_txt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入 TXT", "", "文本文件 (*.txt);;所有文件 (*.*)")
        if not path:
            return
        try:
            self.novel_text.setPlainText(load_text_file(path))
        except Exception as exc:
            self._show_message("导入失败", str(exc), QMessageBox.Icon.Critical)
            return
        self._mark_dirty()
        self.status_label.setText(f"已导入 TXT：{path}")

    def import_docx(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入 DOCX", "", "Word 文档 (*.docx)")
        if not path:
            return
        try:
            self.novel_text.setPlainText(load_docx_file(path))
        except Exception as exc:
            self._show_message("导入失败", str(exc), QMessageBox.Icon.Critical)
            return
        self._mark_dirty()
        self.status_label.setText(f"已导入 DOCX：{path}")

    def pick_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择图片输出目录")
        if path:
            self.output_dir_input.setText(path)

    def open_project_dir(self) -> None:
        if self.project_path:
            directory = self.project_path.parent
        else:
            directory = projects_root()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def open_log_dir(self) -> None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG_DIR)))

    def open_download_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(project_download_dir(self.project_path))))

    def add_asset(self) -> None:
        tab = self.asset_tabs.currentIndex()
        if tab == 0:
            character = Character()
            self.project.characters.append(character)
            self.current_kind = "character"
            self.current_id = character.id
        elif tab == 1:
            scene = Asset(name="未命名场景")
            self.project.scenes.append(scene)
            self.current_kind = "scene"
            self.current_id = scene.id
        else:
            prop = Asset(name="未命名道具")
            self.project.props.append(prop)
            self.current_kind = "prop"
            self.current_id = prop.id
        self._refresh_lists()
        self._load_detail()
        self._mark_dirty()

    def add_outfit(self) -> None:
        character: Character | None = None
        if self.current_kind == "character":
            character = self._find_character(self.current_id or "")
        elif self.current_kind == "outfit":
            character = self._find_outfit_parent(self.current_id or "")
        if character is None:
            self._show_message("请选择人物", "请先选择一个人物，再新增服饰。", QMessageBox.Icon.Information)
            return
        outfit = Outfit(name="新服饰")
        character.outfits.append(outfit)
        self.current_kind = "outfit"
        self.current_id = outfit.id
        self._refresh_lists()
        self._load_detail()
        self._mark_dirty()

    def delete_current(self) -> None:
        if not self.current_kind or not self.current_id:
            return
        if not self._confirm_delete():
            return
        if self.current_kind == "character":
            self.project.characters = [item for item in self.project.characters if item.id != self.current_id]
        elif self.current_kind == "outfit":
            parent = self._find_outfit_parent(self.current_id)
            if parent and len(parent.outfits) <= 1:
                self._show_message("不能删除", "每个人物至少保留一个服饰版本。", QMessageBox.Icon.Warning)
                return
            if parent:
                parent.outfits = [item for item in parent.outfits if item.id != self.current_id]
        elif self.current_kind == "scene":
            self.project.scenes = [item for item in self.project.scenes if item.id != self.current_id]
        elif self.current_kind == "prop":
            self.project.props = [item for item in self.project.props if item.id != self.current_id]
        self.current_kind = None
        self.current_id = None
        self._refresh_lists()
        self._clear_detail()
        self._mark_dirty()

    def extract_assets(self) -> None:
        self._write_common_inputs()
        if self._task_thread is not None:
            self._show_message("任务进行中", "当前已有任务在运行，请稍后再试。", QMessageBox.Icon.Information)
            return
        self._set_busy(True, "正在提取资产...")
        self.progress_bar.setRange(0, 0)
        worker = ExtractWorker(self._make_config(), self.project.novel_text)
        self._start_worker(worker)
        worker.finished.connect(self._on_extract_finished)
        worker.failed.connect(self._on_extract_failed)

    def generate_current(self) -> None:
        target = self._find_current()
        if target is None:
            self._show_message("请选择资产", "请先选择要生成的资产。", QMessageBox.Icon.Information)
            return
        if isinstance(target, Character):
            self._show_message("请选择服饰", "人物图片按服饰版本生成，请选择人物下方的服饰。", QMessageBox.Icon.Information)
            return
        if self._task_thread is not None:
            self._show_message("任务进行中", "当前已有任务在运行，请稍后再试。", QMessageBox.Icon.Information)
            return
        name = self._display_target_name(target)
        job = {
            "id": target.id,
            "name": name,
            "prompt": self._build_current_prompt(target),
            "output_path": str(self._default_output_path(name)),
        }
        generation = target.generation
        generation.status = "生成中"
        generation.error = ""
        generation.updated_at = now_iso()
        self._load_detail()
        self._set_busy(True, f"正在生成：{name}")
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        worker = GenerateWorker(self._make_config(), [job])
        self._start_worker(worker)
        worker.progress.connect(self._on_generate_progress)
        worker.item_finished.connect(self._on_generate_item_finished)
        worker.finished.connect(self._on_generate_finished)

    def generate_all(self) -> None:
        targets: list[Outfit | Asset] = []
        for character in self.project.characters:
            targets.extend(character.outfits)
        targets.extend(self.project.scenes)
        targets.extend(self.project.props)
        if not targets:
            self._show_message("没有资产", "当前项目还没有可生成的资产。", QMessageBox.Icon.Information)
            return
        if self._task_thread is not None:
            self._show_message("任务进行中", "当前已有任务在运行，请稍后再试。", QMessageBox.Icon.Information)
            return

        jobs: list[dict[str, str]] = []
        for target in targets:
            name = self._display_target_name(target)
            target.generation.status = "等待生成"
            target.generation.error = ""
            target.generation.updated_at = now_iso()
            jobs.append(
                {
                    "id": target.id,
                    "name": name,
                    "prompt": self._build_current_prompt(target),
                    "output_path": str(self._default_output_path(name)),
                }
            )
        self._load_detail()
        self._set_busy(True, "准备生成全部资产...")
        self.progress_bar.setRange(0, len(jobs))
        self.progress_bar.setValue(0)
        worker = GenerateWorker(self._make_config(), jobs)
        self._start_worker(worker)
        worker.progress.connect(self._on_generate_progress)
        worker.item_finished.connect(self._on_generate_item_finished)
        worker.finished.connect(self._on_generate_finished)

    def _build_current_prompt(self, target: Outfit | Asset) -> str:
        if isinstance(target, Outfit):
            parent = self._find_outfit_parent(target.id)
            if parent is None:
                return target.prompt
            return build_character_image_prompt(self.project, parent, target)
        kind = "scene" if target in self.project.scenes else "prop"
        return build_asset_image_prompt(self.project, target, kind)

    def _make_client(self) -> GeekNowClient:
        self._write_common_inputs()
        return GeekNowClient(self._make_config())

    def _make_config(self) -> GeekNowConfig:
        self._write_common_inputs()
        return GeekNowConfig(
            api_key=self.settings.api_key,
            base_url=self.settings.base_url,
            group=self.settings.group,
            language_model=self.settings.language_model,
            image_model=self.settings.image_model,
            image_size=self.settings.image_size,
        )

    def _display_target_name(self, target: Outfit | Asset) -> str:
        if isinstance(target, Outfit):
            parent = self._find_outfit_parent(target.id)
            if parent:
                return f"{parent.name}_{target.name}"
        return target.name

    def _find_generatable_by_id(self, target_id: str) -> Outfit | Asset | None:
        outfit = self._find_outfit(target_id)
        if outfit:
            return outfit
        for item in self.project.scenes:
            if item.id == target_id:
                return item
        for item in self.project.props:
            if item.id == target_id:
                return item
        return None

    def _start_worker(self, worker: QObject) -> None:
        thread = QThread(self)
        self._task_thread = thread
        self._task_worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)  # type: ignore[attr-defined]
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_worker)
        thread.start()

    def _clear_worker(self) -> None:
        self._task_thread = None
        self._task_worker = None

    def _finish_worker_thread(self) -> None:
        if self._task_thread is not None:
            self._task_thread.quit()
            self._task_thread.wait()

    def _on_extract_finished(self, payload: dict) -> None:
        try:
            self.project.characters = characters_from_payload(payload)
            self.project.scenes = scenes_from_payload(payload)
            self.project.props = props_from_payload(payload)
        except ValueError as exc:
            self._set_busy(False, "模型返回解析失败")
            self._finish_worker_thread()
            self._show_message("解析失败", str(exc), QMessageBox.Icon.Warning)
            return
        self.current_kind = None
        self.current_id = None
        self._refresh_lists()
        self._clear_detail()
        self._mark_dirty()
        self._set_busy(False, "资产提取完成")
        self._finish_worker_thread()

    def _on_extract_failed(self, message: str) -> None:
        self._set_busy(False, "资产提取失败")
        self._finish_worker_thread()
        self._show_message("提取失败", message, QMessageBox.Icon.Warning)

    def _on_generate_progress(self, index: int, total: int, target_id: str, name: str) -> None:
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(max(0, index - 1))
        self.status_label.setText(f"正在生成 {index}/{total}：{name}")
        target = self._find_generatable_by_id(target_id)
        if target:
            target.generation.status = "生成中"
            target.generation.updated_at = now_iso()
            if target.id == self.current_id:
                self._load_detail()

    def _on_generate_item_finished(self, target_id: str, success: bool, image_path: str, error: str) -> None:
        target = self._find_generatable_by_id(target_id)
        if target is None:
            return
        target.generation.status = "成功" if success else "失败"
        target.generation.image_path = image_path if success else target.generation.image_path
        target.generation.error = "" if success else error
        target.generation.updated_at = now_iso()
        self._mark_dirty()
        self.progress_bar.setValue(min(self.progress_bar.maximum(), self.progress_bar.value() + 1))
        if target.id == self.current_id:
            self._load_detail()

    def _on_generate_finished(self, failed: list[str]) -> None:
        self.progress_bar.setValue(self.progress_bar.maximum())
        if failed:
            self._set_busy(False, f"生成完成，失败 {len(failed)} 项")
            self._finish_worker_thread()
            self._show_message("部分失败", "以下资产生成失败：\n" + "\n".join(failed), QMessageBox.Icon.Warning)
        else:
            self._set_busy(False, "全部生成完成")
            self._finish_worker_thread()

    def _set_busy(self, busy: bool, message: str) -> None:
        self.status_label.setText(message)
        self.progress_bar.setVisible(busy)
        if not busy:
            self.progress_bar.setRange(0, 1)
            self.progress_bar.setValue(0)
        self._set_generation_buttons_enabled(not busy)

    def _set_generation_buttons_enabled(self, enabled: bool) -> None:
        self.extract_button.setEnabled(enabled)
        self.generate_current_button.setEnabled(enabled)
        self.generate_all_button.setEnabled(enabled)

    def _default_output_path(self, name: str) -> Path:
        base = Path(self.project.image_output_dir.strip()) if self.project.image_output_dir.strip() else None
        if base is None:
            base = project_download_dir(self.project_path)
        safe_name = "".join(char if char.isalnum() or char in "-_." else "_" for char in name).strip("_")
        return base / f"{safe_name or 'asset'}.png"

    def _confirm_discard_changes(self) -> bool:
        if self._task_thread is not None:
            self._show_message("任务进行中", "当前有提取或生成任务正在运行，请等待完成后再操作。", QMessageBox.Icon.Information)
            return False
        if not self.is_dirty:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("未保存")
        box.setText("当前项目有未保存修改。是否先保存？")
        save_button = box.addButton("保存", QMessageBox.ButtonRole.AcceptRole)
        discard_button = box.addButton("不保存", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked == save_button:
            self.save_project()
            return not self.is_dirty
        return clicked == discard_button

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._confirm_discard_changes():
            event.accept()
        else:
            event.ignore()
