from __future__ import annotations

import csv
import shutil
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QObject, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QComboBox,
    QScrollArea,
    QSplitter,
    QStyle,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.app_paths import backup_root, default_project_folder, project_download_dir, projects_root, recycle_root
from app.logging_config import LOG_DIR
from app.models import Asset, Character, Outfit, Project, now_iso
from app.services.asset_parser import characters_from_payload, props_from_payload, scenes_from_payload
from app.services.document_loader import load_docx_file, load_text_file
from app.services.image_options import RATIO_TO_SIZE, normalize_image_ratio
from app.services.model_client import GeekNowClient, GeekNowConfig, ModelClientError
from app.services.prompt_builder import build_asset_image_prompt, build_character_image_prompt
from app.storage.settings_store import AppSettings, load_settings, save_settings
from app.storage.project_store import PROJECT_FILTER, load_project, save_project
from app.version import APP_VERSION, APP_VERSION_LABEL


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
        self.cancel_requested = False

    def request_cancel(self) -> None:
        self.cancel_requested = True

    def run(self) -> None:
        failed: list[str] = []
        client = GeekNowClient(self.config)
        total = len(self.jobs)
        for index, job in enumerate(self.jobs, start=1):
            if self.cancel_requested:
                break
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


class TestApiWorker(QObject):
    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, config: GeekNowConfig) -> None:
        super().__init__()
        self.config = config

    def run(self) -> None:
        try:
            result = GeekNowClient(self.config).test_language_model()
        except ModelClientError as exc:
            self.failed.emit(str(exc))
            return
        self.finished.emit(result)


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
        self.resize(1320, 820)
        self.setMinimumSize(1100, 720)

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(14, 14, 14, 12)
        root_layout.setSpacing(12)

        toolbar_panel = QWidget()
        toolbar_panel.setObjectName("toolbarPanel")
        toolbar_layout = QVBoxLayout(toolbar_panel)
        toolbar_layout.setContentsMargins(12, 10, 12, 10)
        toolbar_layout.setSpacing(8)
        primary_toolbar = QHBoxLayout()
        primary_toolbar.setSpacing(8)
        utility_toolbar = QHBoxLayout()
        utility_toolbar.setSpacing(8)
        self.new_button = QPushButton("新建项目")
        self.open_button = QPushButton("打开项目")
        self.save_button = QPushButton("保存项目")
        self.import_txt_button = QPushButton("导入 TXT")
        self.import_docx_button = QPushButton("导入 DOCX")
        self.extract_button = QPushButton("提取资产")
        self.extract_button.setObjectName("primaryButton")
        self.open_project_dir_button = QPushButton("打开项目目录")
        self.open_download_dir_button = QPushButton("打开下载目录")
        self.backup_project_button = QPushButton("备份项目")
        self.open_recycle_button = QPushButton("打开回收站")
        self.open_log_dir_button = QPushButton("打开日志目录")
        self.export_assets_button = QPushButton("导出资产清单")
        self.export_log_button = QPushButton("导出日志")
        for button in (
            self.open_project_dir_button,
            self.open_download_dir_button,
            self.backup_project_button,
            self.open_recycle_button,
            self.open_log_dir_button,
            self.export_assets_button,
            self.export_log_button,
        ):
            button.setObjectName("subtleButton")
        self._decorate_main_buttons()

        for button in (
            self.new_button,
            self.open_button,
            self.save_button,
            self.import_txt_button,
            self.import_docx_button,
            self.extract_button,
        ):
            primary_toolbar.addWidget(button)
        primary_toolbar.addStretch(1)
        self.version_label = QLabel(f"{APP_VERSION_LABEL}  {APP_VERSION}")
        self.version_label.setObjectName("versionLabel")
        primary_toolbar.addWidget(self.version_label)

        for button in (
            self.open_project_dir_button,
            self.open_download_dir_button,
            self.backup_project_button,
            self.open_recycle_button,
            self.open_log_dir_button,
            self.export_assets_button,
            self.export_log_button,
        ):
            utility_toolbar.addWidget(button)
        utility_toolbar.addStretch(1)
        toolbar_layout.addLayout(primary_toolbar)
        toolbar_layout.addLayout(utility_toolbar)

        root_layout.addWidget(toolbar_panel)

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
        bottom_layout = QVBoxLayout(bottom_panel)
        bottom_layout.setContentsMargins(12, 10, 12, 10)
        bottom_layout.setSpacing(8)
        bottom_inputs = QHBoxLayout()
        bottom_inputs.setSpacing(8)
        bottom_actions = QHBoxLayout()
        bottom_actions.setSpacing(8)
        self.style_input = QLineEdit()
        self.style_input.setPlaceholderText("全局风格，例如：写实电影概念设计，黑色服装，高级质感")
        self._install_chinese_context_menu(self.style_input)
        self.output_dir_input = QLineEdit()
        self.output_dir_input.setPlaceholderText("图片输出目录，留空时保存到当前项目文件夹的 pdownload")
        self._install_chinese_context_menu(self.output_dir_input)
        self.image_size_combo = QComboBox()
        self.image_size_combo.addItems(list(RATIO_TO_SIZE.keys()))
        self.pick_output_button = QPushButton("选择目录")
        self.apply_style_button = QPushButton("批量追加风格")
        self.generate_current_button = QPushButton("生成当前")
        self.generate_all_button = QPushButton("生成全部")
        self.retry_failed_button = QPushButton("重试失败")
        self.cancel_generation_button = QPushButton("停止队列")
        self.generate_current_button.setObjectName("primaryButton")
        self.generate_all_button.setObjectName("primaryButton")
        self.cancel_generation_button.setObjectName("dangerButton")
        self._set_button_icon(self.pick_output_button, QStyle.StandardPixmap.SP_DirOpenIcon)
        self._set_button_icon(self.apply_style_button, QStyle.StandardPixmap.SP_DialogApplyButton)
        self._set_button_icon(self.generate_current_button, QStyle.StandardPixmap.SP_MediaPlay)
        self._set_button_icon(self.generate_all_button, QStyle.StandardPixmap.SP_DialogApplyButton)
        self._set_button_icon(self.retry_failed_button, QStyle.StandardPixmap.SP_BrowserReload)
        self._set_button_icon(self.cancel_generation_button, QStyle.StandardPixmap.SP_MediaStop)

        bottom_inputs.addWidget(QLabel("风格"))
        bottom_inputs.addWidget(self.style_input, 3)
        bottom_inputs.addWidget(QLabel("输出"))
        bottom_inputs.addWidget(self.output_dir_input, 2)
        bottom_inputs.addWidget(QLabel("比例"))
        bottom_inputs.addWidget(self.image_size_combo)
        bottom_inputs.addWidget(self.pick_output_button)
        bottom_actions.addStretch(1)
        bottom_actions.addWidget(self.apply_style_button)
        bottom_actions.addWidget(self.generate_current_button)
        bottom_actions.addWidget(self.generate_all_button)
        bottom_actions.addWidget(self.retry_failed_button)
        bottom_actions.addWidget(self.cancel_generation_button)
        bottom_layout.addLayout(bottom_inputs)
        bottom_layout.addLayout(bottom_actions)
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
        self.backup_project_button.clicked.connect(self.backup_current_project)
        self.open_recycle_button.clicked.connect(self.open_recycle_dir)
        self.open_log_dir_button.clicked.connect(self.open_log_dir)
        self.export_assets_button.clicked.connect(self.export_asset_manifest)
        self.export_log_button.clicked.connect(self.export_logs)
        self.pick_output_button.clicked.connect(self.pick_output_dir)
        self.apply_style_button.clicked.connect(self.apply_global_style_to_prompts)
        self.generate_current_button.clicked.connect(self.generate_current)
        self.generate_all_button.clicked.connect(self.generate_all)
        self.retry_failed_button.clicked.connect(self.generate_failed)
        self.cancel_generation_button.clicked.connect(self.cancel_generation)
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
        self.project_summary_label = QLabel("项目统计：暂无")
        self.project_summary_label.setObjectName("mutedLabel")
        self.project_summary_label.setWordWrap(True)
        layout.addWidget(self.project_summary_label)

        project_buttons = QHBoxLayout()
        self.refresh_project_list_button = QPushButton("刷新项目列表")
        self.rename_project_button = QPushButton("重命名项目")
        self.delete_project_button = QPushButton("删除项目")
        self.refresh_project_list_button.setObjectName("subtleButton")
        self.rename_project_button.setObjectName("subtleButton")
        self.delete_project_button.setObjectName("dangerButton")
        self._set_button_icon(self.refresh_project_list_button, QStyle.StandardPixmap.SP_BrowserReload)
        self._set_button_icon(self.rename_project_button, QStyle.StandardPixmap.SP_FileDialogDetailedView)
        self._set_button_icon(self.delete_project_button, QStyle.StandardPixmap.SP_TrashIcon)
        self.refresh_project_list_button.clicked.connect(self._refresh_project_list)
        self.rename_project_button.clicked.connect(self.rename_current_project)
        self.delete_project_button.clicked.connect(self.delete_current_project)
        project_buttons.addWidget(self.refresh_project_list_button)
        project_buttons.addWidget(self.rename_project_button)
        project_buttons.addWidget(self.delete_project_button)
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
        self.test_api_button = QPushButton("测试 API 连接")
        self.test_api_button.setObjectName("primaryButton")
        self._set_button_icon(self.test_api_button, QStyle.StandardPixmap.SP_DialogApplyButton)
        self.api_test_status_label = QLabel("未测试")
        self.api_test_status_label.setObjectName("mutedLabel")

        form.addRow("API Key", self.api_key_input)
        form.addRow("服务地址", self.base_url_label)
        form.addRow("文本大语言模型", self.language_model_label)
        form.addRow("图片生成模型", self.image_model_label)
        form.addRow("连接测试", self.test_api_button)
        form.addRow("测试状态", self.api_test_status_label)
        form.addRow("", self.api_note_label)
        layout.addWidget(form_widget)
        layout.addStretch(1)

        self.api_key_input.textChanged.connect(self._write_common_inputs)
        self.test_api_button.clicked.connect(self.test_api_connection)
        return panel

    def _build_middle_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("surfacePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.asset_tabs = QTabWidget()
        self.asset_search_input = QLineEdit()
        self.asset_search_input.setPlaceholderText("搜索人物、服饰、场景或道具")
        self._install_chinese_context_menu(self.asset_search_input)
        layout.addWidget(self.asset_search_input)
        self.asset_summary_label = QLabel("资产统计：暂无")
        self.asset_summary_label.setObjectName("mutedLabel")
        self.asset_summary_label.setWordWrap(True)
        layout.addWidget(self.asset_summary_label)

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
        self.asset_search_input.textChanged.connect(self._refresh_lists)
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
        self.prompt_stats_label = QLabel("提示词：0 字")
        self.prompt_stats_label.setObjectName("mutedLabel")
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
        self.image_gallery_button = QPushButton("查看项目图片")
        self.prompt_preview_button = QPushButton("预览最终提示词")
        self.open_image_dir_button.setObjectName("subtleButton")
        self.image_gallery_button.setObjectName("subtleButton")
        self.prompt_preview_button.setObjectName("subtleButton")
        self._set_button_icon(self.open_image_dir_button, QStyle.StandardPixmap.SP_DirOpenIcon)
        self._set_button_icon(self.image_gallery_button, QStyle.StandardPixmap.SP_FileDialogContentsView)
        self._set_button_icon(self.prompt_preview_button, QStyle.StandardPixmap.SP_FileDialogInfoView)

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
        add_detail_row("prompt_stats", "", self.prompt_stats_label)
        add_detail_row("status", "生成状态", self.generation_status)
        add_detail_row("image_path", "图片路径", self.image_path_label)
        add_detail_row("error", "失败原因", self.error_label)
        layout.addWidget(form_widget, 1)
        layout.addWidget(self.preview_label)
        layout.addWidget(self.open_image_dir_button)
        detail_buttons = QHBoxLayout()
        detail_buttons.addWidget(self.image_gallery_button)
        detail_buttons.addWidget(self.prompt_preview_button)
        layout.addLayout(detail_buttons)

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
        self.image_gallery_button.clicked.connect(self.open_image_gallery)
        self.prompt_preview_button.clicked.connect(self.preview_final_prompt)
        self.prompt_input.textChanged.connect(self._refresh_prompt_stats)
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
            (self.backup_project_button, QStyle.StandardPixmap.SP_DialogSaveButton),
            (self.open_recycle_button, QStyle.StandardPixmap.SP_TrashIcon),
            (self.open_log_dir_button, QStyle.StandardPixmap.SP_MessageBoxInformation),
            (self.export_assets_button, QStyle.StandardPixmap.SP_FileDialogContentsView),
            (self.export_log_button, QStyle.StandardPixmap.SP_DialogSaveButton),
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
                background: #0a0c10;
                color: #f4f6f8;
                font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI";
                font-size: 14px;
            }
            QWidget#appRoot {
                background: #0a0c10;
            }
            QWidget#toolbarPanel, QWidget#surfacePanel, QWidget#controlBar, QWidget#settingsCard {
                background: #12161d;
                border: 1px solid #2b3340;
                border-radius: 10px;
            }
            QSplitter::handle {
                background: #0a0c10;
                width: 10px;
            }
            QLabel {
                background: transparent;
            }
            QLabel#sectionLabel {
                color: #f8fafc;
                font-size: 15px;
                font-weight: 700;
                padding: 2px 0 6px 0;
            }
            QTextEdit, QLineEdit, QListWidget {
                background: #0f131a;
                color: #f7f9fb;
                border: 1px solid #2f3846;
                border-radius: 8px;
                padding: 8px;
                selection-background-color: #2f6df6;
            }
            QTextEdit:hover, QLineEdit:hover, QListWidget:hover, QComboBox:hover {
                border-color: #4b5a6d;
            }
            QTextEdit:focus, QLineEdit:focus, QListWidget:focus, QComboBox:focus {
                border: 1px solid #5b92ff;
            }
            QListWidget::item {
                padding: 8px 9px;
                border-radius: 7px;
                margin: 2px 0;
            }
            QListWidget::item:hover {
                background: #1d2632;
            }
            QListWidget::item:selected {
                background: #285fd6;
                color: #ffffff;
            }
            QPushButton {
                background: #18202a;
                border: 1px solid #344153;
                border-radius: 8px;
                padding: 8px 13px;
                color: #f5f5f5;
            }
            QPushButton:hover {
                background: #202b38;
                border-color: #607083;
            }
            QPushButton:pressed {
                background: #111821;
                border-color: #7b8794;
            }
            QPushButton#primaryButton {
                background: #2f6df6;
                border-color: #73a2ff;
                color: #ffffff;
                font-weight: 600;
            }
            QPushButton#primaryButton:hover {
                background: #3b7cff;
            }
            QPushButton#primaryButton:pressed {
                background: #2458c7;
            }
            QPushButton#dangerButton {
                background: #2a171c;
                border-color: #6f3745;
                color: #ffd9df;
            }
            QPushButton#dangerButton:hover {
                background: #3b2028;
                border-color: #a84b5d;
            }
            QPushButton#subtleButton {
                background: #111720;
                border-color: #2c3542;
                color: #d7dde6;
            }
            QPushButton#subtleButton:hover {
                background: #1a2430;
                border-color: #4b596a;
            }
            QPushButton:disabled {
                color: #6b7280;
                background: #121318;
                border-color: #24262d;
            }
            QComboBox {
                background: #0f131a;
                color: #f7f9fb;
                border: 1px solid #2f3846;
                border-radius: 8px;
                padding: 8px 28px 8px 8px;
                min-height: 18px;
            }
            QComboBox::drop-down {
                border: 0;
                width: 24px;
            }
            QComboBox QAbstractItemView {
                background: #111720;
                color: #f7f7f8;
                border: 1px solid #2f3846;
                selection-background-color: #2f6df6;
            }
            QTabWidget::pane {
                border: 0;
                margin-top: 8px;
            }
            QTabBar::tab {
                background: #10151d;
                color: #b9c2d0;
                padding: 9px 20px;
                border: 1px solid #2b3340;
                border-radius: 8px;
                margin-right: 6px;
            }
            QTabBar::tab:hover {
                background: #1a2430;
                color: #ffffff;
            }
            QTabBar::tab:selected {
                background: #2f6df6;
                color: #ffffff;
                border-color: #73a2ff;
            }
            QProgressBar {
                background: #0f131a;
                border: 1px solid #2f3846;
                border-radius: 8px;
                text-align: center;
                min-height: 18px;
                color: #e5e7eb;
            }
            QProgressBar::chunk {
                background: #17b26a;
                border-radius: 7px;
            }
            QLabel#statusLabel {
                color: #9ca3af;
                background: #0f131a;
                border: 1px solid #242c37;
                border-radius: 8px;
                padding: 6px 10px;
            }
            QLabel#sectionTitle {
                font-size: 20px;
                font-weight: 700;
                color: #ffffff;
            }
            QLabel#mutedLabel {
                color: #9aa7b7;
            }
            QLabel#versionLabel {
                color: #93a4b8;
                background: #0f131a;
                border: 1px solid #2b3340;
                border-radius: 8px;
                padding: 7px 10px;
            }
            QLabel#modelValue {
                color: #dbeafe;
                background: #0f131a;
                border: 1px solid #2f3846;
                border-radius: 8px;
                padding: 8px 10px;
            }
            QLabel#previewLabel {
                background: #080b0f;
                border: 1px solid #2f3846;
                border-radius: 10px;
                color: #7f8a99;
            }
            QScrollBar:vertical {
                background: #0f131a;
                width: 12px;
                margin: 2px;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical {
                background: #334155;
                min-height: 32px;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical:hover {
                background: #475569;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
            QScrollBar:horizontal {
                background: #0f131a;
                height: 12px;
                margin: 2px;
                border-radius: 6px;
            }
            QScrollBar::handle:horizontal {
                background: #334155;
                min-width: 32px;
                border-radius: 6px;
            }
            QScrollBar::handle:horizontal:hover {
                background: #475569;
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0;
            }
            """
        )

    def _apply_compact_detail_fields(self) -> None:
        visible_keys = {"name", "prompt", "prompt_stats", "status", "image_path", "error"}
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

    def _confirm_project_delete(self, path: Path) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("确认删除项目")
        box.setText(f"确定把这个项目移入回收站吗？\n{path}\n\n如果项目在独立文件夹中，图片文件夹也会一起移动。")
        delete_button = box.addButton("移入回收站", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() == delete_button

    def _safe_filename(self, name: str) -> str:
        return "".join(char if char.isalnum() or char in "-_." else "_" for char in name).strip("_")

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
        self._refresh_project_summary()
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
        self.setWindowTitle(f"小说资产生成器 {APP_VERSION} - {name}{marker}")

    def _target_snapshot(self, target: Character | Outfit | Asset) -> tuple:
        return (target.name, target.prompt)

    def _refresh_lists(self) -> None:
        query = self.asset_search_input.text().strip().lower() if hasattr(self, "asset_search_input") else ""
        self.character_list.clear()
        for character in self.project.characters:
            character_matches = self._matches_query(character.name, character.role, character.prompt, query)
            matching_outfits = [
                outfit
                for outfit in character.outfits
                if self._matches_query(character.name, outfit.name, outfit.prompt, query)
            ]
            if query and not character_matches and not matching_outfits:
                continue
            item = QListWidgetItem(character.name)
            item.setData(Qt.ItemDataRole.UserRole, ("character", character.id))
            self.character_list.addItem(item)
            for outfit in (matching_outfits if query else character.outfits):
                status = self._status_prefix(outfit.generation.status)
                outfit_item = QListWidgetItem(f"  {status}服饰：{outfit.name}")
                outfit_item.setData(Qt.ItemDataRole.UserRole, ("outfit", outfit.id))
                self.character_list.addItem(outfit_item)

        self.scene_list.clear()
        for scene in self.project.scenes:
            if query and not self._matches_query(scene.name, scene.prompt, scene.generation.status, query):
                continue
            item = QListWidgetItem(f"{self._status_prefix(scene.generation.status)}{scene.name}")
            item.setData(Qt.ItemDataRole.UserRole, ("scene", scene.id))
            self.scene_list.addItem(item)

        self.prop_list.clear()
        for prop in self.project.props:
            if query and not self._matches_query(prop.name, prop.prompt, prop.generation.status, query):
                continue
            item = QListWidgetItem(f"{self._status_prefix(prop.generation.status)}{prop.name}")
            item.setData(Qt.ItemDataRole.UserRole, ("prop", prop.id))
            self.prop_list.addItem(item)
        self._update_add_outfit_enabled()
        self._refresh_asset_summary()

    def _refresh_project_summary(self) -> None:
        if not hasattr(self, "project_summary_label"):
            return
        novel_count = len(self.project.novel_text)
        targets = self._all_generatable_targets()
        success = sum(1 for target in targets if target.generation.status == "成功")
        failed = sum(1 for target in targets if target.generation.status == "失败")
        self.project_summary_label.setText(
            f"项目统计：正文 {novel_count} 字；人物 {len(self.project.characters)}；"
            f"场景 {len(self.project.scenes)}；道具 {len(self.project.props)}；"
            f"可生成 {len(targets)}；成功 {success}；失败 {failed}"
        )

    def _refresh_asset_summary(self) -> None:
        if not hasattr(self, "asset_summary_label"):
            return
        query = self.asset_search_input.text().strip() if hasattr(self, "asset_search_input") else ""
        self.asset_summary_label.setText(
            f"资产统计：人物列表 {self.character_list.count()} 项；"
            f"场景 {self.scene_list.count()} 项；道具 {self.prop_list.count()} 项"
            + (f"；当前搜索：{query}" if query else "")
        )

    def _refresh_prompt_stats(self) -> None:
        if not hasattr(self, "prompt_stats_label"):
            return
        text = self.prompt_input.toPlainText()
        self.prompt_stats_label.setText(f"提示词：{len(text)} 字")

    def _matches_query(self, *values: str) -> bool:
        query = values[-1] if values else ""
        searchable_values = values[:-1]
        if not query:
            return True
        return any(query in (value or "").lower() for value in searchable_values)

    def _status_prefix(self, status: str) -> str:
        if status == "成功":
            return "[成功] "
        if status == "失败":
            return "[失败] "
        if status == "生成中":
            return "[生成中] "
        if status in {"等待生成", "等待重试"}:
            return "[等待] "
        return ""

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
            tooltip = str(path)
            try:
                project = load_project(path)
                total_assets = len(project.characters) + len(project.scenes) + len(project.props)
                display = f"{display}  人物{len(project.characters)} / 场景{len(project.scenes)} / 道具{len(project.props)}"
                tooltip = f"{path}\n更新时间：{project.updated_at}\n资产总数：{total_assets}"
            except Exception:
                display = f"{display}  读取失败"
            if current_path and path.resolve() == current_path:
                display = f"{display}（当前）"
            item = QListWidgetItem(display)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(tooltip)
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
        self._refresh_project_summary()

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
        self._refresh_prompt_stats()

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
        self._refresh_prompt_stats()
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

    def _selected_project_path(self) -> Path | None:
        item = self.project_list.currentItem()
        if item:
            path = item.data(Qt.ItemDataRole.UserRole)
            if path:
                return Path(path)
        return self.project_path

    def rename_current_project(self) -> None:
        path = self._selected_project_path()
        if path is None or not path.exists():
            self._show_message("未选择项目", "请先在项目列表里选择要重命名的项目。", QMessageBox.Icon.Information)
            return
        current_name = path.parent.name if path.parent != projects_root() else path.stem.removesuffix(".novelasset")
        new_name, ok = QInputDialog.getText(self, "重命名项目", "新的项目名称：", text=current_name)
        new_name = new_name.strip()
        if not ok or not new_name:
            return
        safe_name = self._safe_filename(new_name)
        if not safe_name:
            self._show_message("名称无效", "项目名称不能只包含特殊符号。", QMessageBox.Icon.Warning)
            return

        try:
            root = projects_root().resolve()
            if path.parent.resolve() == root:
                new_path = path.with_name(f"{safe_name}.novelasset.json")
                if new_path.exists():
                    raise FileExistsError(f"目标项目已存在：{new_path}")
                path.rename(new_path)
            else:
                new_folder = path.parent.with_name(safe_name)
                if new_folder.exists():
                    raise FileExistsError(f"目标项目文件夹已存在：{new_folder}")
                path.parent.rename(new_folder)
                new_path = new_folder / path.name
        except Exception as exc:
            self._show_message("重命名失败", str(exc), QMessageBox.Icon.Warning)
            return
        if self.project_path and path.resolve() == self.project_path.resolve():
            self.project_path = new_path
            self._update_window_title()
        self._refresh_project_list()
        self.status_label.setText(f"项目已重命名：{new_name}")

    def delete_current_project(self) -> None:
        path = self._selected_project_path()
        if path is None or not path.exists():
            self._show_message("未选择项目", "请先在项目列表里选择要删除的项目。", QMessageBox.Icon.Information)
            return
        if not self._confirm_project_delete(path):
            return
        try:
            moved_to = self._move_project_to_recycle(path)
        except Exception as exc:
            self._show_message("移动到回收站失败", str(exc), QMessageBox.Icon.Warning)
            return
        if self.project_path and path.resolve() == self.project_path.resolve():
            self.project = Project()
            self.project_path = None
            self.current_kind = None
            self.current_id = None
            self.is_dirty = False
            self._refresh_all()
        else:
            self._refresh_project_list()
        self.status_label.setText(f"项目已移入回收站：{moved_to}")

    def _move_project_to_recycle(self, path: Path) -> Path:
        stamp = now_iso().replace(":", "").replace("-", "").replace("T", "_")
        root = projects_root().resolve()
        recycle = recycle_root()
        if path.parent.resolve() == root:
            target = recycle / f"{path.stem}_{stamp}{path.suffix}"
            if target.exists():
                target = recycle / f"{path.stem}_{stamp}_{path.stat().st_size}{path.suffix}"
            shutil.move(str(path), str(target))
            return target
        target_folder = recycle / f"{path.parent.name}_{stamp}"
        if target_folder.exists():
            target_folder = recycle / f"{path.parent.name}_{stamp}_{path.stat().st_mtime_ns}"
        shutil.move(str(path.parent), str(target_folder))
        return target_folder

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

    def backup_current_project(self) -> None:
        if self.project_path is None:
            self._show_message("未保存项目", "请先保存项目，再创建备份。", QMessageBox.Icon.Information)
            return
        if self.is_dirty:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle("保存后备份")
            box.setText("当前项目有未保存修改。是否先保存再备份？")
            save_button = box.addButton("保存并备份", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() != save_button:
                return
            self.save_project()
            if self.is_dirty:
                return
        source = self.project_path.parent
        stamp = now_iso().replace(":", "").replace("-", "").replace("T", "_")
        zip_base = backup_root() / f"{source.name}_{stamp}"
        try:
            shutil.make_archive(str(zip_base), "zip", source)
        except Exception as exc:
            self._show_message("备份失败", str(exc), QMessageBox.Icon.Warning)
            return
        zip_path = zip_base.with_suffix(".zip")
        self.status_label.setText(f"项目已备份：{zip_path}")
        self._show_message("备份完成", f"项目备份已保存到：\n{zip_path}", QMessageBox.Icon.Information)

    def test_api_connection(self) -> None:
        self._write_common_inputs()
        if self._task_thread is not None:
            self._show_message("任务进行中", "当前已有任务在运行，请稍后再试。", QMessageBox.Icon.Information)
            return
        self.api_test_status_label.setText("正在测试...")
        self._set_busy(True, "正在测试 API 连接...")
        self.progress_bar.setRange(0, 0)
        worker = TestApiWorker(self._make_config())
        self._start_worker(worker)
        worker.finished.connect(self._on_api_test_finished)
        worker.failed.connect(self._on_api_test_failed)

    def _on_api_test_finished(self, result: str) -> None:
        self.api_test_status_label.setText(f"连接成功：{result or 'OK'}")
        self._set_busy(False, "API 连接测试成功")
        self._finish_worker_thread()

    def _on_api_test_failed(self, message: str) -> None:
        self.api_test_status_label.setText("连接失败")
        self._set_busy(False, "API 连接测试失败")
        self._finish_worker_thread()
        self._show_message("API 测试失败", message, QMessageBox.Icon.Warning)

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

    def apply_global_style_to_prompts(self) -> None:
        self._write_common_inputs()
        style = self.project.global_style.strip()
        if not style:
            self._show_message("没有风格", "请先在底部填写全局风格。", QMessageBox.Icon.Information)
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("批量追加风格")
        box.setText("确定把当前全局风格追加到所有资产的图片提示词末尾吗？\n不会覆盖原提示词。")
        apply_button = box.addButton("追加", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() != apply_button:
            return

        changed = 0
        style_line = f"全局风格：{style}"
        for character in self.project.characters:
            for outfit in character.outfits:
                if style_line not in outfit.prompt:
                    outfit.prompt = f"{outfit.prompt.rstrip()}\n{style_line}".strip()
                    changed += 1
        for asset in [*self.project.scenes, *self.project.props]:
            if style_line not in asset.prompt:
                asset.prompt = f"{asset.prompt.rstrip()}\n{style_line}".strip()
                changed += 1
        self._mark_dirty()
        self._load_detail()
        self.status_label.setText(f"已追加全局风格到 {changed} 个提示词")

    def open_project_dir(self) -> None:
        if self.project_path:
            directory = self.project_path.parent
        else:
            directory = projects_root()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def open_log_dir(self) -> None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG_DIR)))

    def export_asset_manifest(self) -> None:
        default_path = (self.project_path.parent if self.project_path else projects_root()) / "资产清单.csv"
        path, _ = QFileDialog.getSaveFileName(self, "导出资产清单", str(default_path), "CSV 文件 (*.csv)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".csv":
            target = target.with_suffix(".csv")
        try:
            with target.open("w", encoding="utf-8-sig", newline="") as file:
                writer = csv.writer(file)
                writer.writerow(["分类", "名称", "所属人物", "生成状态", "图片路径", "失败原因", "图片提示词"])
                for character in self.project.characters:
                    writer.writerow(["人物", character.name, "", "不直接生成", "", "", character.prompt])
                    for outfit in character.outfits:
                        writer.writerow(
                            [
                                "人物服饰",
                                outfit.name,
                                character.name,
                                outfit.generation.status,
                                outfit.generation.image_path,
                                outfit.generation.error,
                                outfit.prompt,
                            ]
                        )
                for scene in self.project.scenes:
                    writer.writerow(
                        ["场景", scene.name, "", scene.generation.status, scene.generation.image_path, scene.generation.error, scene.prompt]
                    )
                for prop in self.project.props:
                    writer.writerow(
                        ["道具", prop.name, "", prop.generation.status, prop.generation.image_path, prop.generation.error, prop.prompt]
                    )
        except Exception as exc:
            self._show_message("导出失败", str(exc), QMessageBox.Icon.Warning)
            return
        self.status_label.setText(f"资产清单已导出：{target}")
        self._show_message("导出完成", f"资产清单已导出到：\n{target}", QMessageBox.Icon.Information)

    def export_logs(self) -> None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        default_path = projects_root() / "错误日志导出.zip"
        path, _ = QFileDialog.getSaveFileName(self, "导出错误日志", str(default_path), "ZIP 压缩包 (*.zip)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".zip":
            target = target.with_suffix(".zip")
        try:
            if target.exists():
                target.unlink()
            shutil.make_archive(str(target.with_suffix("")), "zip", LOG_DIR)
        except Exception as exc:
            self._show_message("导出失败", str(exc), QMessageBox.Icon.Warning)
            return
        self.status_label.setText(f"日志已导出：{target}")
        self._show_message("导出完成", f"错误日志已导出到：\n{target}", QMessageBox.Icon.Information)

    def open_download_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(project_download_dir(self.project_path))))

    def open_recycle_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(recycle_root())))

    def open_image_gallery(self) -> None:
        directory = project_download_dir(self.project_path)
        images = sorted(directory.glob("*.png"), key=lambda item: item.stat().st_mtime, reverse=True)
        if not images:
            self._show_message("暂无图片", f"当前项目图片目录还没有 PNG 图片。\n{directory}", QMessageBox.Icon.Information)
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("项目图片库")
        dialog.resize(900, 640)
        outer = QVBoxLayout(dialog)
        title = QLabel(f"项目图片库：{directory}")
        title.setWordWrap(True)
        title.setObjectName("sectionLabel")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(8, 8, 8, 8)
        grid.setSpacing(12)

        for index, image in enumerate(images[:80]):
            cell = QWidget()
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(6, 6, 6, 6)
            preview = QLabel()
            preview.setObjectName("previewLabel")
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setMinimumSize(160, 120)
            pixmap = QPixmap(str(image))
            if not pixmap.isNull():
                preview.setPixmap(
                    pixmap.scaled(
                        180,
                        120,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            else:
                preview.setText("无法预览")
            label = QLabel(image.name)
            label.setWordWrap(True)
            open_button = QPushButton("打开目录")
            open_button.setObjectName("subtleButton")
            open_button.clicked.connect(lambda _, folder=image.parent: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
            cell_layout.addWidget(preview)
            cell_layout.addWidget(label)
            cell_layout.addWidget(open_button)
            grid.addWidget(cell, index // 4, index % 4)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(dialog.accept)
        outer.addWidget(close_button)
        dialog.exec()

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
        self._refresh_project_summary()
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
        self.cancel_generation_button.setEnabled(True)
        worker.progress.connect(self._on_generate_progress)
        worker.item_finished.connect(self._on_generate_item_finished)
        worker.finished.connect(self._on_generate_finished)

    def generate_all(self) -> None:
        targets = self._all_generatable_targets()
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
        self.cancel_generation_button.setEnabled(True)
        worker.progress.connect(self._on_generate_progress)
        worker.item_finished.connect(self._on_generate_item_finished)
        worker.finished.connect(self._on_generate_finished)

    def generate_failed(self) -> None:
        targets = [target for target in self._all_generatable_targets() if target.generation.status == "失败"]
        if not targets:
            self._show_message("没有失败项", "当前项目没有需要重试的失败资产。", QMessageBox.Icon.Information)
            return
        if self._task_thread is not None:
            self._show_message("任务进行中", "当前已有任务在运行，请稍后再试。", QMessageBox.Icon.Information)
            return
        jobs: list[dict[str, str]] = []
        for target in targets:
            name = self._display_target_name(target)
            target.generation.status = "等待重试"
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
        self._set_busy(True, f"准备重试失败资产：{len(jobs)} 项")
        self.progress_bar.setRange(0, len(jobs))
        self.progress_bar.setValue(0)
        worker = GenerateWorker(self._make_config(), jobs)
        self._start_worker(worker)
        self.cancel_generation_button.setEnabled(True)
        worker.progress.connect(self._on_generate_progress)
        worker.item_finished.connect(self._on_generate_item_finished)
        worker.finished.connect(self._on_generate_finished)

    def cancel_generation(self) -> None:
        if isinstance(self._task_worker, GenerateWorker):
            self._task_worker.request_cancel()
            self.status_label.setText("已请求停止队列，当前图片完成后停止")
            self.cancel_generation_button.setEnabled(False)
        else:
            self._show_message("没有生成队列", "当前没有正在运行的图片生成队列。", QMessageBox.Icon.Information)

    def preview_final_prompt(self) -> None:
        target = self._find_current()
        if target is None or isinstance(target, Character):
            self._show_message("无法预览", "请选择服饰、场景或道具后再预览最终提示词。", QMessageBox.Icon.Information)
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("最终提示词预览")
        box.setText(self._build_current_prompt(target))
        box.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
        box.exec()

    def _all_generatable_targets(self) -> list[Outfit | Asset]:
        targets: list[Outfit | Asset] = []
        for character in self.project.characters:
            targets.extend(character.outfits)
        targets.extend(self.project.scenes)
        targets.extend(self.project.props)
        return targets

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
        self._refresh_lists()
        self._refresh_project_summary()
        if target.id == self.current_id:
            self._load_detail()

    def _on_generate_finished(self, failed: list[str]) -> None:
        was_cancelled = isinstance(self._task_worker, GenerateWorker) and self._task_worker.cancel_requested
        self.progress_bar.setValue(self.progress_bar.maximum())
        if was_cancelled:
            self._set_busy(False, "生成队列已停止")
            self._finish_worker_thread()
            if failed:
                self._show_message("队列已停止", "生成队列已停止，已有失败项保留在资产状态中。", QMessageBox.Icon.Information)
        elif failed:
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
        self.cancel_generation_button.setEnabled(busy and isinstance(self._task_worker, GenerateWorker))

    def _set_generation_buttons_enabled(self, enabled: bool) -> None:
        self.extract_button.setEnabled(enabled)
        self.apply_style_button.setEnabled(enabled)
        self.generate_current_button.setEnabled(enabled)
        self.generate_all_button.setEnabled(enabled)
        self.retry_failed_button.setEnabled(enabled)
        if hasattr(self, "test_api_button"):
            self.test_api_button.setEnabled(enabled)
        if hasattr(self, "cancel_generation_button") and enabled:
            self.cancel_generation_button.setEnabled(False)

    def _default_output_path(self, name: str) -> Path:
        base = Path(self.project.image_output_dir.strip()) if self.project.image_output_dir.strip() else None
        if base is None:
            base = project_download_dir(self.project_path)
        safe_name = self._safe_filename(name)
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
