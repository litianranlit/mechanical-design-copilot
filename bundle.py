"""网页下载包。只在内存中读写本项目固定的文件，不解压到磁盘。"""
from datetime import datetime
from io import BytesIO
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from report import curve_csv, report
from solid import can_export, step_model


HTML = "beam-report.html"
CSV = "curve.csv"
STEP = "beam.step"
MAX_BYTES = 1024 * 1024


def download_files(inputs, rows, best, selected, sources, created):
    """单独下载和打包共用同一份查看项、计算结果与确认时间。"""
    beam = inputs.beam
    html = report(beam, rows, inputs.max_deflection_mm, best, selected, sources).encode("utf-8")
    curve = curve_csv(beam, selected)
    step = step_model(beam, selected, created) if can_export(beam, selected) else None
    return html, curve, step, pack(html, curve, step, created)


def pack(html: bytes, curve: bytes, step: bytes | None, created: datetime) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, content in ((HTML, html), (CSV, curve), (STEP, step)):
            if content is not None:
                # 同一轮计算切换视角时，打包字节也应保持不变。
                archive.writestr(ZipInfo(name, created.timetuple()[:6]), content)
    return output.getvalue()


def unpack(data: bytes) -> tuple[str, str, str | None]:
    if len(data) > MAX_BYTES:
        raise ValueError("下载包超过 1 MiB，请使用本项目直接导出的 ZIP")
    try:
        with ZipFile(BytesIO(data)) as archive:
            names = sorted(archive.namelist())
            if names not in (sorted([HTML, CSV]), sorted([HTML, CSV, STEP])):
                raise ValueError("ZIP 文件列表不符或有重复项")
            for entry in archive.infolist():
                if (entry.compress_type != ZIP_STORED or entry.flag_bits & 1
                        or entry.file_size != entry.compress_size or entry.file_size > MAX_BYTES
                        or entry.orig_filename != entry.filename):
                    raise ValueError("请使用本项目直接导出的 ZIP，不要重新压缩或加密")
            return (archive.read(HTML).decode("utf-8"), archive.read(CSV).decode("ascii"),
                    archive.read(STEP).decode("ascii") if STEP in names else None)
    except (BadZipFile, UnicodeError, RuntimeError, EOFError) as exc:
        raise ValueError("ZIP 损坏或文件编码不正确，请重新下载") from exc
