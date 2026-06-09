from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    try:
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        raise SystemExit(
            "缺少 PySide6。请先运行：pip install -r requirements.txt"
        ) from exc

    from app.logging_config import log_exception, setup_logging
    from app.main_window import MainWindow

    setup_logging()
    sys.excepthook = log_exception
    app = QApplication(sys.argv)
    app.setApplicationName("小说资产生成器")
    icon_path = Path(__file__).resolve().parents[1] / "assets" / "app_icon.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow()
    window.resize(1280, 820)
    window.show()
    return app.exec()


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    raise SystemExit(main())
