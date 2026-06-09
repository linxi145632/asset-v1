from __future__ import annotations

import struct
from pathlib import Path
import sys

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication


def make_png(size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(QColor("#000000"))

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    margin = size * 0.12
    rect = QRectF(margin, margin, size - margin * 2, size - margin * 2)
    path = QPainterPath()
    path.addRoundedRect(rect, size * 0.18, size * 0.18)
    painter.fillPath(path, QColor("#111114"))

    pen = QPen(QColor("#3b82f6"), max(2, int(size * 0.035)))
    painter.setPen(pen)
    painter.drawRoundedRect(rect, size * 0.18, size * 0.18)

    painter.setPen(QColor("#ffffff"))
    font = QFont("Microsoft YaHei", int(size * 0.34), QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, "资")

    painter.setPen(QPen(QColor("#22c55e"), max(1, int(size * 0.025))))
    painter.drawLine(QPointF(size * 0.28, size * 0.72), QPointF(size * 0.72, size * 0.72))
    painter.end()

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    root = Path(__file__).resolve().parents[1]
    assets = root / "assets"
    assets.mkdir(exist_ok=True)
    ico_path = assets / "app_icon.ico"

    sizes = [16, 32, 48, 64, 128, 256]
    pngs = [(size, make_png(size)) for size in sizes]
    offset = 6 + 16 * len(pngs)
    entries = []
    payload = bytearray()

    for size, png in pngs:
        width = 0 if size == 256 else size
        height = 0 if size == 256 else size
        entries.append(
            struct.pack(
                "<BBBBHHII",
                width,
                height,
                0,
                0,
                1,
                32,
                len(png),
                offset,
            )
        )
        payload.extend(png)
        offset += len(png)

    header = struct.pack("<HHH", 0, 1, len(pngs))
    ico_path.write_bytes(header + b"".join(entries) + bytes(payload))
    print(ico_path)
    app.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
