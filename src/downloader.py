from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import zipfile
from typing import TYPE_CHECKING, Callable, Optional

if TYPE_CHECKING:
    from yt_dlp import YoutubeDL

ProgressCallback = Callable[[float, str], None]
ItemCallback = Callable[[str, dict], None]


def _get_youtube_dl():
    from yt_dlp import YoutubeDL
    return YoutubeDL


def _pick_thumbnail(item: Optional[dict]) -> str:
    if not item:
        return ""
    thumb = item.get("thumbnail")
    if thumb:
        return thumb
    thumbs = item.get("thumbnails") or []
    if thumbs and isinstance(thumbs[-1], dict):
        return thumbs[-1].get("url") or ""
    return ""


def detect_js_runtimes() -> dict:
    runtimes = {}
    for name in ("node", "deno", "bun"):
        path = shutil.which(name)
        if path:
            runtimes[name] = {"path": path}
    if "node" not in runtimes:
        node_guess = r"C:\Program Files\nodejs\node.exe"
        if os.path.isfile(node_guess):
            runtimes["node"] = {"path": node_guess}
    return runtimes


class _YtdlpLogger:
    def __init__(self):
        self.errors: list[str] = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        text = str(msg).strip()
        if text:
            self.errors.append(text)


def resolve_ffmpeg_path() -> Optional[str]:
    env_path = os.environ.get("FFMPEG_PATH")
    if env_path:
        return env_path
    if getattr(sys, "frozen", False):
        bundled = os.path.join(os.path.dirname(sys.executable), "ffmpeg", "bin")
        name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        if os.path.isfile(os.path.join(bundled, name)):
            return bundled
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return os.path.dirname(ffmpeg)
    if os.name == "nt":
        default = r"C:\ffmpeg\bin"
        if os.path.isfile(os.path.join(default, "ffmpeg.exe")):
            return default
    return None


def _ffmpeg_binary(ffmpeg_path: Optional[str]) -> str:
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    if ffmpeg_path:
        return os.path.join(ffmpeg_path, name)
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise FileNotFoundError(
        "FFmpeg não encontrado. Instale FFmpeg ou defina FFMPEG_PATH."
    )


def normalize_ffmpeg_dir(folder: Optional[str]) -> Optional[str]:
    if not folder:
        return None
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    candidates = [
        folder,
        os.path.join(folder, "bin"),
        os.path.join(folder, "ffmpeg", "bin"),
    ]
    for path in candidates:
        if os.path.isfile(os.path.join(path, name)):
            return path
    return None


class Downloader:
    def __init__(
        self,
        link: str,
        destination: str = ".",
        formatar_nomes: bool = False,
        ffmpeg_path: Optional[str] = None,
    ):
        self.link = link
        self.destination = destination
        self.formatar_nomes = formatar_nomes
        self.ffmpeg_path = normalize_ffmpeg_dir(ffmpeg_path) or resolve_ffmpeg_path()

    def list_items(self) -> list[dict]:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "skip_download": True,
        }
        js_runtimes = detect_js_runtimes()
        if js_runtimes:
            opts["js_runtimes"] = js_runtimes
        YoutubeDL = _get_youtube_dl()
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(self.link, download=False)
        if not isinstance(info, dict):
            return []
        items = []
        is_playlist = (
            "entries" in info
            or info.get("_type") in ("playlist", "multi_video")
        )
        if is_playlist:
            for idx, entry in enumerate(info.get("entries") or [], start=1):
                if not entry:
                    continue
                if entry.get("_type") in ("playlist", "multi_video"):
                    continue
                title = (entry.get("title") or "").strip()
                if title in ("[Deleted video]", "[Private video]"):
                    continue
                items.append({
                    "id": str(entry.get("id") or entry.get("url") or idx),
                    "title": title or f"Vídeo {idx}",
                })
        elif info.get("_type") not in ("url", "url_transparent"):
            items.append({
                "id": str(info.get("id") or "video"),
                "title": info.get("title") or "Vídeo",
            })
        return items

    def get_info(self) -> dict:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "skip_download": True,
        }
        js_runtimes = detect_js_runtimes()
        if js_runtimes:
            opts["js_runtimes"] = js_runtimes
        YoutubeDL = _get_youtube_dl()
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(self.link, download=False)

        is_playlist = isinstance(info, dict) and "entries" in info
        if is_playlist:
            entries = [e for e in (info.get("entries") or []) if e]
            first = entries[0] if entries else info
            return {
                "title": info.get("title") or "Playlist",
                "thumbnail": _pick_thumbnail(info) or _pick_thumbnail(first),
                "duration": sum(int(e.get("duration") or 0) for e in entries),
                "channel": info.get("uploader") or info.get("channel") or "Canal não encontrado",
                "description": info.get("description") or "Descrição não encontrada",
                "is_playlist": True,
                "entry_count": len(entries),
            }

        return {
            "title": info.get("title") or "Título não encontrado",
            "thumbnail": _pick_thumbnail(info),
            "duration": int(info.get("duration") or 0),
            "channel": info.get("channel") or info.get("uploader") or "Canal não encontrado",
            "description": info.get("description") or "Descrição não encontrada",
            "is_playlist": False,
            "entry_count": 1,
        }

    def download_mp4(
        self,
        on_progress: Optional[ProgressCallback] = None,
        on_item: Optional[ItemCallback] = None,
    ) -> list[str]:
        return self._download("mp4", on_progress, on_item)

    def download_mp3(
        self,
        on_progress: Optional[ProgressCallback] = None,
        on_item: Optional[ItemCallback] = None,
    ) -> list[str]:
        return self._download("mp3", on_progress, on_item)

    def _download(
        self,
        fmt: str,
        on_progress: Optional[ProgressCallback] = None,
        on_item: Optional[ItemCallback] = None,
    ) -> list[str]:
        os.makedirs(self.destination, exist_ok=True)
        files: list[str] = []

        if fmt in ("mp3", "mp4") and not self.ffmpeg_path:
            raise FileNotFoundError(
                "FFmpeg não encontrado. Baixe o FFmpeg Essentials e selecione a pasta bin no app."
            )

        def _payload(d, extra=None):
            info = d.get("info_dict") or {}
            data = {
                "id": str(info.get("id") or info.get("display_id") or ""),
                "title": info.get("title") or os.path.basename(d.get("filename") or "Download"),
            }
            if extra:
                data.update(extra)
            return data

        def progress_hook(d):
            info = d.get("info_dict") or {}
            title = info.get("title") or os.path.basename(d.get("filename") or "Download")
            vid = str(info.get("id") or info.get("display_id") or "")
            if d["status"] == "downloading":
                downloaded = d.get("downloaded_bytes", 0)
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                progress = downloaded / total if total else 0
                message = f"Baixando... {int(progress * 100)}%"
                if on_progress:
                    on_progress(progress, message)
                if on_item:
                    on_item("progress", {"id": vid, "title": title, "progress": progress, "message": message})
            elif d["status"] == "finished":
                if on_progress:
                    on_progress(1.0, "Processando...")
                if on_item:
                    on_item("progress", {"id": vid, "title": title, "progress": 1.0, "message": "Processando..."})
            elif d["status"] == "error":
                if on_item:
                    on_item("error", {"id": vid, "title": title, "error": "Falha no download"})

        logger = _YtdlpLogger()
        js_runtimes = detect_js_runtimes()
        if not js_runtimes:
            raise FileNotFoundError(
                "O YouTube exige Node.js ou Deno para baixar. Instale o Node.js (https://nodejs.org) e tente de novo."
            )

        ydl_opts = {
            "outtmpl": os.path.join(self.destination, "%(title)s.%(ext)s"),
            "progress_hooks": [progress_hook],
            "windowsfilenames": True,
            "noprogress": True,
            "ignoreerrors": "list=" in self.link.lower(),
            "noplaylist": False,
            "js_runtimes": js_runtimes,
            "logger": logger,
            "retries": 5,
            "fragment_retries": 5,
        }

        if fmt == "mp4":
            ydl_opts.update({
                "format": "bv*+ba/b",
                "merge_output_format": "mp4",
            })
        else:
            ydl_opts.update({
                "format": "bestaudio/best",
                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }],
            })

        if self.ffmpeg_path:
            ydl_opts["ffmpeg_location"] = self.ffmpeg_path

        YoutubeDL = _get_youtube_dl()
        with YoutubeDL(ydl_opts) as ydl:
            info_dict = ydl.extract_info(self.link, download=True)

            if isinstance(info_dict, dict) and "entries" in info_dict:
                entries = [e for e in info_dict.get("entries") or [] if e]
                total_videos = len(entries)
                for idx, entry in enumerate(entries, start=1):
                    try:
                        final_file = self._process_entry(ydl, entry, fmt, on_progress, idx, total_videos)
                        if final_file:
                            files.append(final_file)
                            if on_item:
                                on_item("done", {
                                    "id": str(entry.get("id") or ""),
                                    "title": entry.get("title") or os.path.basename(final_file),
                                    "path": final_file,
                                })
                    except ValueError as ve:
                        print(f"Erro: {ve} - Ignorando entrada.")
                        if on_item and entry:
                            on_item("error", {"id": str(entry.get("id") or ""), "title": entry.get("title") or "Vídeo", "error": str(ve)})
                    except Exception as e:
                        print(f"Erro ao processar vídeo da playlist: {e}")
                        if on_item and entry:
                            on_item("error", {"id": str(entry.get("id") or ""), "title": entry.get("title") or "Vídeo", "error": str(e)})
            else:
                self._validate_video(info_dict)
                final_file = self._process_single(ydl, info_dict, fmt, on_progress)
                files.append(final_file)
                if on_item:
                    on_item("done", {
                        "id": str(info_dict.get("id") or ""),
                        "title": info_dict.get("title") or os.path.basename(final_file),
                        "path": final_file,
                    })

        if not files:
            extra = " ".join(logger.errors[-3:]) if logger.errors else ""
            raise FileNotFoundError(
                extra or "Nenhum arquivo foi gerado. Confira o FFmpeg, o Node.js e o link."
            )

        return files

    def _validate_video(self, info_dict: dict) -> None:
        if info_dict is None or "title" not in info_dict or info_dict.get("is_private"):
            raise ValueError("Vídeo indisponível ou não encontrado.")

    def _process_entry(
        self,
        ydl: YoutubeDL,
        entry: dict,
        fmt: str,
        on_progress: Optional[ProgressCallback],
        idx: int,
        total: int,
    ) -> Optional[str]:
        if entry is None or "title" not in entry:
            raise ValueError("Vídeo indisponível na playlist.")

        if on_progress:
            on_progress(idx / total, f"Baixando... [{idx}/{total}]")

        downloaded_file = self._actual_filepath(ydl, entry, fmt)
        return self._finalize_file(downloaded_file, fmt, on_progress)

    def _process_single(
        self,
        ydl: YoutubeDL,
        info_dict: dict,
        fmt: str,
        on_progress: Optional[ProgressCallback],
    ) -> str:
        downloaded_file = self._actual_filepath(ydl, info_dict, fmt)
        return self._finalize_file(downloaded_file, fmt, on_progress)

    def _actual_filepath(self, ydl: YoutubeDL, info: dict, fmt: str) -> str:
        candidates = []
        for item in info.get("requested_downloads") or []:
            for key in ("filepath", "filename"):
                if item.get(key):
                    candidates.append(item[key])
        if info.get("filepath"):
            candidates.append(info["filepath"])
        prepared = ydl.prepare_filename(info)
        candidates.append(prepared)
        base = os.path.splitext(prepared)[0]
        if fmt == "mp3":
            candidates.append(base + ".mp3")
        else:
            candidates.extend([base + ".mp4", base + ".mkv", base + ".webm", base + ".m4a"])

        unique = []
        for path in candidates:
            if path and path not in unique:
                unique.append(path)

        for path in unique:
            if os.path.exists(path):
                return path
            if fmt == "mp3":
                mp3_path = os.path.splitext(path)[0] + ".mp3"
                if os.path.exists(mp3_path):
                    return mp3_path
        return unique[0] if unique else prepared

    def _finalize_file(
        self,
        downloaded_file: str,
        fmt: str,
        on_progress: Optional[ProgressCallback],
    ) -> str:
        if fmt == "mp4" and downloaded_file.endswith((".webm", ".mkv", ".m4a")):
            if downloaded_file.endswith(".webm"):
                self.convert_to_mp4(downloaded_file, on_progress)
                os.remove(downloaded_file)
                final_file = downloaded_file.replace(".webm", ".mp4")
            else:
                final_file = downloaded_file
        elif fmt == "mp3":
            final_file = os.path.splitext(downloaded_file)[0] + ".mp3"
        else:
            final_file = downloaded_file

        if not os.path.exists(final_file):
            raise FileNotFoundError(f"O arquivo final {final_file} não foi gerado.")

        if self.formatar_nomes:
            ext = ".mp4" if fmt == "mp4" else ".mp3"
            novo_nome = self.formatar_nome(os.path.splitext(os.path.basename(final_file))[0], ext)
            novo_caminho = os.path.join(self.destination, novo_nome)
            os.rename(final_file, novo_caminho)
            final_file = novo_caminho

        return final_file

    def convert_to_mp4(self, input_file: str, on_progress: Optional[ProgressCallback] = None) -> str:
        output_file = input_file.replace(".webm", ".mp4")
        if on_progress:
            on_progress(0, "Convertendo vídeo...")

        command = [
            _ffmpeg_binary(self.ffmpeg_path), "-y", "-i", input_file,
            "-c:v", "libx264", "-preset", "fast", "-c:a", "aac", output_file,
        ]

        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        progress_pattern = re.compile(r"time=(\d+):(\d+):(\d+\.\d+)")

        for line in process.stderr:
            match = progress_pattern.search(line)
            if match and on_progress:
                hours, minutes, seconds = map(float, match.groups())
                total_seconds = hours * 3600 + minutes * 60 + seconds
                progress = min(1, total_seconds / 300)
                on_progress(progress, f"Convertendo... {int(progress * 100)}%")

        process.wait()
        if process.returncode != 0:
            raise RuntimeError("Houve um problema durante a conversão do vídeo.")

        if on_progress:
            on_progress(1.0, "Conversão concluída!")
        return output_file

    def formatar_nome(self, nome_original: str, extensao: str = ".mp3") -> str:
        nome_formatado = "".join(
            c for c in nome_original if c.isalnum() or c in (" ", "-")
        ).strip()

        arquivos_existentes = os.listdir(self.destination)
        maior_numero = 0
        padrao = re.compile(r"^(\d{2})-")

        for arquivo in arquivos_existentes:
            match = padrao.match(arquivo)
            if match:
                maior_numero = max(maior_numero, int(match.group(1)))

        novo_numero = maior_numero + 1
        while True:
            nome_completo = f"{novo_numero:02d}-{nome_formatado}{extensao}"
            if not os.path.exists(os.path.join(self.destination, nome_completo)):
                return nome_completo
            novo_numero += 1

    @staticmethod
    def create_zip(files: list[str], zip_path: str) -> str:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for file_path in files:
                zf.write(file_path, arcname=os.path.basename(file_path))
        return zip_path
