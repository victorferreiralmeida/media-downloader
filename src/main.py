import json
import os
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

import customtkinter as ctk
from customtkinter import CTk, CTkButton, CTkCheckBox, CTkEntry, CTkFont, CTkFrame, CTkImage, CTkLabel, CTkProgressBar, CTkScrollableFrame
from io import BytesIO
from PIL import Image
from tkinter import filedialog, messagebox

from downloader import Downloader, normalize_ffmpeg_dir, resolve_ffmpeg_path

INITIAL_HISTORY_LIMIT = 50
HTTP_USER_AGENT = "Mozilla/5.0"


def _fetch_bytes(url: str, timeout: int = 15) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": HTTP_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _fetch_oembed(url: str, timeout: int = 6) -> dict | None:
    if "list=" in url.lower():
        return None
    endpoint = f"https://www.youtube.com/oembed?url={urllib.parse.quote(url, safe='')}&format=json"
    try:
        data = json.loads(_fetch_bytes(endpoint, timeout=timeout).decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


COLORS = {
    "bg": "#0F0F11",
    "surface": "#18181B",
    "surface2": "#27272A",
    "input": "#121214",
    "border": "#27272A",
    "border_hover": "#3F3F46",
    "text": "#F4F4F5",
    "muted": "#A1A1AA",
    "dim": "#71717A",
    "accent": "#E11D48",
    "accent_hover": "#BE123C",
    "accent_soft": "#3F1219",
    "success": "#4ade80",
}

FFMPEG_DOWNLOAD_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
SCALE = 0.8


def s(value: int) -> int:
    return max(1, int(round(value * SCALE)))

HINTS = {
    "link": "Links suportados: URL de um único vídeo ou URL de uma playlist completa. As informações do vídeo são carregadas automaticamente ao colar o link.",
    "dest": "Escolha a pasta onde o arquivo será salvo. Se nenhuma pasta for selecionada, o download vai para o diretório padrão do programa.",
    "names": "Com esta opção ativa, o app adiciona uma numeração ao nome do arquivo e remove caracteres especiais automaticamente.",
    "ffmpeg": "Baixe o FFmpeg Essentials, extraia o ZIP e selecione a pasta bin (onde está o ffmpeg.exe). Sem o FFmpeg, o app não consegue gerar MP3/MP4.",
}


def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def get_app_data_dir() -> str:
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        path = os.path.join(base, "MediaDownloader")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
        path = os.path.join(base, "media-downloader")
    os.makedirs(path, exist_ok=True)
    return path


def _read_json(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, ValueError):
        return default


def _write_json_atomic(path: str, data) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def load_settings() -> dict:
    data = _read_json(os.path.join(get_app_data_dir(), "settings.json"), {})
    return data if isinstance(data, dict) else {}


def save_settings(settings: dict) -> None:
    try:
        _write_json_atomic(os.path.join(get_app_data_dir(), "settings.json"), settings)
    except OSError:
        pass


def load_history() -> list[dict]:
    data = _read_json(os.path.join(get_app_data_dir(), "history.json"), [])
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def save_history(items: list[dict]) -> None:
    try:
        _write_json_atomic(os.path.join(get_app_data_dir(), "history.json"), items)
    except OSError:
        pass


class HistoryRow:
    def __init__(
        self,
        parent,
        item_id: str,
        title: str,
        font_small,
        initial_state: str = "queued",
        initial_message: str = "",
    ):
        self.item_id = item_id
        self.display_title = title or "Vídeo"
        self.title_key = self.display_title.strip().lower()
        self.state = initial_state
        self.status_text = initial_message or "Na fila"
        self._persisted = initial_state in ("done", "error")
        self.frame = CTkFrame(
            parent,
            fg_color=COLORS["input"],
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
        )
        self.frame.pack(fill="x", padx=6, pady=(0, 8))
        self.title_label = CTkLabel(
            self.frame,
            text=self.display_title,
            font=font_small,
            text_color=COLORS["text"],
            wraplength=240,
            justify="left",
            anchor="w",
        )
        self.title_label.pack(fill="x", padx=10, pady=(8, 2))
        self.status = CTkLabel(
            self.frame,
            text="Na fila",
            font=font_small,
            text_color=COLORS["muted"],
            anchor="w",
        )
        self.status.pack(fill="x", padx=10, pady=(0, 8 if initial_state in ("done", "error") else 0))
        self.bar = None
        self._bar_visible = False

        if initial_state == "done":
            self.set_done()
        elif initial_state == "error":
            self.set_error(initial_message or "Erro")
        else:
            self._ensure_bar()
            self.bar.set(0)

    def _ensure_bar(self):
        if self.bar is None:
            self.bar = CTkProgressBar(
                self.frame,
                height=8,
                corner_radius=8,
                progress_color=COLORS["accent"],
                fg_color=COLORS["surface2"],
            )
        if not self._bar_visible:
            self.status.pack_configure(pady=(0, 0))
            self.bar.pack(fill="x", padx=10, pady=(6, 10))
            self._bar_visible = True

    def _hide_bar(self):
        if self.bar is not None and self._bar_visible:
            self.bar.pack_forget()
            self._bar_visible = False
        self.status.pack_configure(pady=(0, 8))

    def set_progress(self, progress: float, message: str):
        self.state = "downloading"
        self.status_text = message or "Baixando..."
        self._ensure_bar()
        self.bar.set(min(max(progress, 0), 1))
        self.status.configure(text=self.status_text, text_color=COLORS["text"])

    def set_done(self):
        self.state = "done"
        self.status_text = "Concluído"
        self._hide_bar()
        self.status.configure(text=self.status_text, text_color=COLORS["success"])

    def set_error(self, message: str = "Erro"):
        self.state = "error"
        self.status_text = (message or "Erro")[:90]
        self._hide_bar()
        self.status.configure(text=self.status_text, text_color=COLORS["accent"])


class BaixarVideo:
    def __init__(self, root):
        ctk.set_appearance_mode("dark")
        self.root = root
        self.root.title("Media Downloader")
        self.root.geometry("1260x600")
        self.root.minsize(1100, 520)
        self.root.configure(fg_color=COLORS["bg"])
        self.destination = "."
        self.ffmpeg_folder = None
        self.formatar_nomes = ctk.BooleanVar(value=False)
        self._busy = False
        self._info_job = 0
        self._last_info_link = ""
        self._pending_link = ""
        self._paste_deadline = 0.0
        self._active_hint = None
        self._active_by_id: dict[str, HistoryRow] = {}
        self._active_by_title: dict[str, HistoryRow] = {}
        self._active_rows: list[HistoryRow] = []
        self._history_rows: list[HistoryRow] = []
        self._history_records: list[dict] = []
        self._history_loaded_count = 0
        self._load_more_button = None
        self.hint_default = "Toque no ícone i ao lado de cada opção para ler a explicação aqui."

        icon_path = resource_path(os.path.join("images", "icon.ico"))
        if os.path.isfile(icon_path):
            self.root.iconbitmap(icon_path)

        self.font_title = CTkFont(family="Segoe UI", size=s(22), weight="bold")
        self.font_brand = CTkFont(family="Segoe UI", size=s(13), weight="bold")
        self.font_section = CTkFont(family="Segoe UI", size=s(11), weight="bold")
        self.font_body = CTkFont(family="Segoe UI", size=s(13))
        self.font_small = CTkFont(family="Segoe UI", size=s(12))
        self.font_button = CTkFont(family="Segoe UI", size=s(13), weight="bold")
        self._thumb_size = (s(260), s(146))

        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_propagate(False)

        self._build_body()
        self._restore_settings()
        self._restore_history()
        self.root.update_idletasks()
        self.root.geometry("1260x600")

    def _card(self, parent, **kwargs):
        defaults = {
            "fg_color": COLORS["surface"],
            "border_color": COLORS["border"],
            "border_width": 1,
            "corner_radius": s(16),
        }
        defaults.update(kwargs)
        return CTkFrame(parent, **defaults)

    def _section_label(self, parent, text):
        return CTkLabel(
            parent,
            text=text.upper(),
            font=self.font_section,
            text_color=COLORS["muted"],
        )

    def _hint_button(self, parent, hint_key):
        label = CTkLabel(
            parent,
            text=" i ",
            font=self.font_section,
            text_color=COLORS["accent"],
            fg_color=COLORS["accent_soft"],
            corner_radius=s(8),
            width=s(22),
            height=s(22),
            cursor="hand2",
        )
        label.bind("<Button-1>", lambda e: self._toggle_hint(hint_key))
        return label

    def _toggle_hint(self, hint_key):
        if self._active_hint == hint_key:
            self._active_hint = None
            self.hint_label.configure(text=self.hint_default, text_color=COLORS["muted"])
            return
        self._active_hint = hint_key
        self.hint_label.configure(text=HINTS[hint_key], text_color=COLORS["text"])

    def _primary_button(self, parent, text, command, width=150):
        return CTkButton(
            parent,
            text=text,
            command=command,
            width=s(width),
            height=s(42),
            corner_radius=s(10),
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color="#FFFFFF",
            font=self.font_button,
        )

    def _secondary_button(self, parent, text, command, width=130):
        return CTkButton(
            parent,
            text=text,
            command=command,
            width=s(width),
            height=s(42),
            corner_radius=s(10),
            fg_color=COLORS["surface2"],
            hover_color=COLORS["border_hover"],
            border_width=0,
            text_color=COLORS["text"],
            font=self.font_button,
        )

    def _path_row(self, parent, button_text, command):
        row = CTkFrame(
            parent,
            fg_color=COLORS["input"],
            corner_radius=s(10),
            border_width=1,
            border_color=COLORS["border"],
            height=s(62),
        )
        row.grid_propagate(False)
        row.grid_columnconfigure(1, weight=1)
        row.grid_rowconfigure(0, weight=1)
        button = self._secondary_button(row, button_text, command, width=160)
        button.grid(row=0, column=0, padx=10, pady=10)
        path_label = CTkLabel(
            row,
            text="Não selecionado",
            font=self.font_small,
            text_color=COLORS["muted"],
            anchor="w",
            justify="left",
            wraplength=240,
        )
        path_label.grid(row=0, column=1, sticky="ew", padx=(0, 14))
        return row, button, path_label

    def _build_body(self):
        body = CTkFrame(self.root, fg_color="transparent")
        body.grid(row=0, column=0, sticky="nsew", padx=s(18), pady=s(14))
        body.grid_propagate(False)

        self.left_frame = self._card(body)
        self.left_frame.place(relx=0, rely=0, relwidth=0.34, relheight=1)
        self.left_frame.grid_propagate(False)
        self.left_frame.pack_propagate(False)
        self.left_frame.grid_columnconfigure(0, weight=1)
        self.left_frame.grid_rowconfigure(0, weight=1)

        content = CTkFrame(self.left_frame, fg_color="transparent")
        content.grid(row=0, column=0, sticky="nsew", padx=s(16), pady=(s(16), s(8)))
        content.grid_columnconfigure(0, weight=1)

        link_head = CTkFrame(content, fg_color="transparent")
        link_head.grid(row=0, column=0, sticky="ew")
        self._section_label(link_head, "Link do vídeo").pack(side="left")
        self._hint_button(link_head, "link").pack(side="left", padx=(8, 0))

        self.link_entry = CTkEntry(
            content,
            height=s(40),
            corner_radius=s(10),
            border_color=COLORS["border"],
            fg_color=COLORS["input"],
            text_color=COLORS["text"],
            placeholder_text="Cole aqui o link do YouTube",
            placeholder_text_color=COLORS["dim"],
            font=self.font_body,
        )
        self.link_entry.grid(row=1, column=0, sticky="ew", pady=(s(6), s(12)))
        self.link_entry.bind("<KeyRelease>", lambda e: self._on_link_change(delay=450))
        self.link_entry.bind("<<Paste>>", lambda e: self._on_link_change(delay=50, from_paste=True))

        self._section_label(content, "Formato").grid(row=2, column=0, sticky="w")

        actions = CTkFrame(content, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", pady=(s(6), s(12)))
        actions.grid_columnconfigure((0, 1), weight=1)

        self.download_mp3_button = self._primary_button(actions, "Baixar MP3", self.download_mp3, width=180)
        self.download_mp3_button.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.download_mp4_button = self._primary_button(actions, "Baixar MP4", self.download_mp4, width=180)
        self.download_mp4_button.grid(row=0, column=1, sticky="ew", padx=(8, 0))

        dest_head = CTkFrame(content, fg_color="transparent")
        dest_head.grid(row=4, column=0, sticky="w")
        self._section_label(dest_head, "Pasta de destino").pack(side="left")
        self._hint_button(dest_head, "dest").pack(side="left", padx=(8, 0))

        dest_row, self.dest_button, self.dest_path = self._path_row(content, "Selecionar pasta", self.select_destination)
        dest_row.grid(row=5, column=0, sticky="ew", pady=(8, 12))
        self.dest_path.configure(text="Diretório Indefinido")

        ffmpeg_head = CTkFrame(content, fg_color="transparent")
        ffmpeg_head.grid(row=6, column=0, sticky="w")
        self._section_label(ffmpeg_head, "Pasta do FFmpeg").pack(side="left")
        self._hint_button(ffmpeg_head, "ffmpeg").pack(side="left", padx=(8, 0))

        ffmpeg_row, self.ffmpeg_button, self.ffmpeg_path_label = self._path_row(
            content, "Selecionar FFmpeg", self.select_ffmpeg
        )
        ffmpeg_row.grid(row=7, column=0, sticky="ew", pady=(8, 4))
        self.ffmpeg_path_label.configure(text="Usar FFmpeg do sistema, se existir")

        ffmpeg_link = CTkLabel(
            content,
            text="Baixar FFmpeg Essentials (Windows)",
            font=self.font_small,
            text_color=COLORS["accent"],
            cursor="hand2",
            anchor="w",
        )
        ffmpeg_link.grid(row=8, column=0, sticky="w", pady=(0, 12))
        ffmpeg_link.bind("<Button-1>", lambda e: webbrowser.open(FFMPEG_DOWNLOAD_URL))

        options = CTkFrame(content, fg_color="transparent")
        options.grid(row=9, column=0, sticky="w")

        self.checkbox = CTkCheckBox(
            options,
            text="Formatar nomes automaticamente",
            variable=self.formatar_nomes,
            command=self.toggle_format_names,
            font=self.font_body,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            border_color=COLORS["border_hover"],
            checkmark_color="#FFFFFF",
            text_color=COLORS["text"],
        )
        self.checkbox.pack(side="left")
        self._hint_button(options, "names").pack(side="left", padx=(8, 0))

        hint_bar = CTkFrame(
            self.left_frame,
            fg_color=COLORS["input"],
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
            height=s(80),
        )
        hint_bar.grid(row=1, column=0, sticky="ew", padx=s(16), pady=(0, s(12)))
        hint_bar.grid_propagate(False)
        self.hint_label = CTkLabel(
            hint_bar,
            text=self.hint_default,
            font=self.font_small,
            text_color=COLORS["muted"],
            wraplength=440,
            justify="left",
            anchor="nw",
        )
        self.hint_label.pack(fill="both", expand=True, padx=14, pady=12)

        self.info_frame = self._card(body)
        self.info_frame.place(relx=0.355, rely=0, relwidth=0.30, relheight=1)
        self.info_frame.grid_propagate(False)
        self.info_frame.pack_propagate(False)
        self.info_frame.grid_columnconfigure(0, weight=1)
        self.info_frame.grid_rowconfigure(2, weight=1)

        preview_wrap = CTkFrame(self.info_frame, fg_color="transparent")
        preview_wrap.grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 8))
        preview_wrap.grid_columnconfigure(0, weight=1)
        self._section_label(preview_wrap, "Informações do vídeo").grid(row=0, column=0, sticky="w")

        title_box = CTkFrame(self.info_frame, fg_color="transparent", height=s(44))
        title_box.grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 10))
        title_box.grid_propagate(False)
        self.thumbnail_label = CTkLabel(
            title_box,
            text="Prévia do vídeo",
            font=self.font_button,
            text_color=COLORS["text"],
            wraplength=320,
            justify="left",
            anchor="nw",
        )
        self.thumbnail_label.pack(fill="both", expand=True)

        thumb_box = CTkFrame(
            self.info_frame,
            fg_color=COLORS["input"],
            corner_radius=12,
            border_width=1,
            border_color=COLORS["border"],
        )
        thumb_box.grid(row=2, column=0, sticky="nsew", padx=20)
        thumb_box.grid_propagate(False)
        thumb_box.grid_columnconfigure(0, weight=1)
        thumb_box.grid_rowconfigure(0, weight=1)

        self.thumbnail_image = CTkLabel(
            thumb_box,
            text="Cole um link para ver a prévia",
            text_color=COLORS["dim"],
            font=self.font_small,
        )
        self.thumbnail_image.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)

        details_box = CTkFrame(self.info_frame, fg_color="transparent", height=s(88))
        details_box.grid(row=3, column=0, sticky="ew", padx=20, pady=16)
        details_box.grid_propagate(False)
        self.info_details = CTkLabel(
            details_box,
            text="Título, duração, canal e descrição aparecem aqui\nautomaticamente ao colar o link.",
            wraplength=320,
            justify="left",
            anchor="nw",
            font=self.font_small,
            text_color=COLORS["muted"],
        )
        self.info_details.pack(fill="both", expand=True)

        self.history_frame = self._card(body)
        self.history_frame.place(relx=0.67, rely=0, relwidth=0.33, relheight=1)
        self.history_frame.grid_propagate(False)
        self.history_frame.pack_propagate(False)
        self.history_frame.grid_columnconfigure(0, weight=1)
        self.history_frame.grid_rowconfigure(1, weight=1)

        history_head = CTkFrame(self.history_frame, fg_color="transparent")
        history_head.grid(row=0, column=0, sticky="ew", padx=12, pady=(16, 8))
        self._section_label(history_head, "Histórico de download").pack(side="left")
        self.clear_history_button = CTkButton(
            history_head,
            text="Apagar histórico",
            command=self.clear_history,
            width=s(128),
            height=s(28),
            corner_radius=s(8),
            fg_color=COLORS["surface2"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["muted"],
            font=self.font_small,
        )
        self.clear_history_button.pack(side="right")

        self.history_scroll = CTkScrollableFrame(
            self.history_frame,
            fg_color="transparent",
            scrollbar_button_color=COLORS["surface2"],
            scrollbar_button_hover_color=COLORS["border_hover"],
        )
        self.history_scroll.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 12))

        self.history_empty = CTkLabel(
            self.history_scroll,
            text="Nenhum download ainda.\nOs itens aparecem aqui ao iniciar.",
            font=self.font_small,
            text_color=COLORS["dim"],
            justify="left",
            anchor="w",
        )
        self.history_empty.pack(fill="x", padx=6, pady=8)

        self.left_frame.bind("<Configure>", self._on_left_resize)
        self.info_frame.bind("<Configure>", self._on_info_resize)

    def _on_left_resize(self, event):
        if event.widget is not self.left_frame:
            return
        inner = max(event.width - 64, 180)
        if getattr(self, "_left_wrap", None) == inner:
            return
        self._left_wrap = inner
        self.hint_label.configure(wraplength=inner)
        path_wrap = max(inner - 200, 120)
        self.dest_path.configure(wraplength=path_wrap)
        self.ffmpeg_path_label.configure(wraplength=path_wrap)

    def _on_info_resize(self, event):
        if event.widget is not self.info_frame:
            return
        inner = max(event.width - 48, 160)
        if getattr(self, "_info_wrap", None) == inner:
            return
        self._info_wrap = inner
        self.thumbnail_label.configure(wraplength=inner)
        self.info_details.configure(wraplength=inner)

    def run_in_thread(self, target, *args):
        threading.Thread(target=target, args=args, daemon=True).start()

    def toggle_format_names(self):
        if self.formatar_nomes.get():
            print("Formatação de nomes ativada.")
        else:
            print("Formatação de nomes desativada.")

    def _save_settings(self):
        save_settings({
            "destination": self.destination if self.destination != "." else "",
            "ffmpeg_folder": self.ffmpeg_folder or "",
        })

    def _restore_settings(self):
        settings = load_settings()
        saved_dest = settings.get("destination") or ""
        if saved_dest and os.path.isdir(saved_dest):
            self.destination = saved_dest
            self.dest_path.configure(text=self.destination, text_color=COLORS["text"])

        saved_ffmpeg = settings.get("ffmpeg_folder") or ""
        if saved_ffmpeg:
            resolved = normalize_ffmpeg_dir(saved_ffmpeg)
            if resolved:
                self.ffmpeg_folder = resolved
                self.ffmpeg_path_label.configure(text=resolved, text_color=COLORS["text"])
                return
        auto_ffmpeg = resolve_ffmpeg_path()
        if auto_ffmpeg:
            self.ffmpeg_path_label.configure(text=f"Automático: {auto_ffmpeg}", text_color=COLORS["muted"])

    def _hide_history_empty(self):
        self.history_empty.pack_forget()

    def _show_history_empty(self):
        self.history_empty.pack(fill="x", padx=6, pady=8)

    def _restore_history(self):
        records = load_history()
        valid = [r for r in records if r.get("status") in ("done", "error")]
        if not valid:
            return
        self._history_records = valid
        self._hide_history_empty()
        start = max(0, len(valid) - INITIAL_HISTORY_LIMIT)
        self._history_loaded_count = len(valid) - start
        if start > 0:
            self._update_load_more_button(start)
        for record in valid[start:]:
            row = HistoryRow(
                self.history_scroll,
                str(record.get("id") or ""),
                record.get("title") or "Download",
                self.font_small,
                initial_state=record["status"],
                initial_message=record.get("message") or "",
            )
            self._history_rows.append(row)
        self._scroll_history_to_bottom()

    def _update_load_more_button(self, remaining: int):
        if remaining <= 0:
            if self._load_more_button is not None:
                self._load_more_button.destroy()
                self._load_more_button = None
            return
        text = f"Mostrar mais antigos ({remaining})"
        if self._load_more_button is None:
            self._load_more_button = CTkButton(
                self.history_scroll,
                text=text,
                command=self._load_older_history,
                height=s(30),
                corner_radius=s(8),
                fg_color=COLORS["surface2"],
                hover_color=COLORS["border_hover"],
                text_color=COLORS["muted"],
                font=self.font_small,
            )
            anchor = self._history_rows[0].frame if self._history_rows else None
            if anchor is not None:
                self._load_more_button.pack(fill="x", padx=6, pady=(0, 8), before=anchor)
            else:
                self._load_more_button.pack(fill="x", padx=6, pady=(0, 8))
        else:
            self._load_more_button.configure(text=text)

    def _load_older_history(self):
        total = len(self._history_records)
        already = self._history_loaded_count
        end = total - already
        if end <= 0:
            self._update_load_more_button(0)
            return
        start = max(0, end - INITIAL_HISTORY_LIMIT)
        chunk = self._history_records[start:end]
        anchor = self._history_rows[0].frame if self._history_rows else None
        new_rows = []
        for record in chunk:
            row = HistoryRow(
                self.history_scroll,
                str(record.get("id") or ""),
                record.get("title") or "Download",
                self.font_small,
                initial_state=record["status"],
                initial_message=record.get("message") or "",
            )
            if anchor is not None:
                row.frame.pack_configure(before=anchor)
            new_rows.append(row)
        self._history_rows = new_rows + self._history_rows
        self._history_loaded_count += len(chunk)
        self._update_load_more_button(start)

    def clear_history(self):
        if self._busy:
            return
        if not self._history_rows and not self._history_records:
            return
        if not messagebox.askyesno("Apagar histórico", "Deseja apagar todo o histórico de downloads?"):
            return
        if self._load_more_button is not None:
            self._load_more_button.destroy()
            self._load_more_button = None
        for row in self._history_rows:
            row.frame.destroy()
        self._history_rows.clear()
        self._history_records.clear()
        self._history_loaded_count = 0
        self._active_rows.clear()
        self._active_by_id.clear()
        self._active_by_title.clear()
        save_history([])
        self._show_history_empty()

    def _persist_row(self, row: HistoryRow):
        if row._persisted or row.state not in ("done", "error"):
            return
        row._persisted = True
        self._history_records.append({
            "id": row.item_id,
            "title": row.display_title,
            "status": row.state,
            "message": row.status_text,
        })
        self._history_loaded_count += 1
        save_history(self._history_records)

    def _scroll_history_to_bottom(self):
        try:
            self.history_scroll._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def select_destination(self):
        folder_selected = filedialog.askdirectory(
            initialdir=self.destination if os.path.isdir(self.destination) else None
        )
        if folder_selected:
            self.destination = folder_selected
            self.dest_path.configure(text=self.destination, text_color=COLORS["text"])
            self._save_settings()

    def select_ffmpeg(self):
        folder_selected = filedialog.askdirectory(
            initialdir=self.ffmpeg_folder if self.ffmpeg_folder and os.path.isdir(self.ffmpeg_folder) else None
        )
        if not folder_selected:
            return
        resolved = normalize_ffmpeg_dir(folder_selected)
        if not resolved:
            messagebox.showwarning(
                "FFmpeg",
                "Não encontrei o FFmpeg nessa pasta.\nSelecione a pasta que contém ffmpeg.exe (geralmente ...\\ffmpeg\\bin).",
            )
            return
        self.ffmpeg_folder = resolved
        self.ffmpeg_path_label.configure(text=resolved, text_color=COLORS["text"])
        self._save_settings()

    def _set_busy(self, busy: bool):
        self._busy = busy
        state = "disabled" if busy else "normal"
        for widget in (
            self.download_mp3_button,
            self.download_mp4_button,
            self.dest_button,
            self.ffmpeg_button,
            self.checkbox,
            self.link_entry,
            self.clear_history_button,
        ):
            widget.configure(state=state)

    def _queue_history(self, items: list[dict], fmt: str):
        if not items:
            return
        self._hide_history_empty()
        for item in items:
            item_id = str(item.get("id") or "")
            title = item.get("title") or "Vídeo"
            row = HistoryRow(self.history_scroll, item_id, f"{title}  ·  {fmt.upper()}", self.font_small)
            self._history_rows.append(row)
            self._active_rows.append(row)
            if item_id:
                self._active_by_id[item_id] = row
            self._active_by_title[title.strip().lower()] = row
        self._scroll_history_to_bottom()

    def _resolve_row(self, payload: dict) -> HistoryRow | None:
        item_id = str(payload.get("id") or "")
        title = (payload.get("title") or "").strip().lower()
        if item_id and item_id in self._active_by_id:
            return self._active_by_id[item_id]
        if title and title in self._active_by_title:
            candidate = self._active_by_title[title]
            if not (item_id and candidate.item_id and candidate.item_id != item_id):
                return candidate
        for key, row in self._active_by_title.items():
            if title and (title in key or key in title):
                if not (item_id and row.item_id and row.item_id != item_id):
                    return row
        return None

    def _history_event(self, event: str, payload: dict, fmt: str = ""):
        row = self._resolve_row(payload)
        if row is None:
            raw_title = payload.get("title") or "Download"
            display_title = f"{raw_title}  ·  {fmt.upper()}" if fmt else raw_title
            item_id = str(payload.get("id") or raw_title)
            row = HistoryRow(self.history_scroll, item_id, display_title, self.font_small)
            self._history_rows.append(row)
            self._active_rows.append(row)
            if payload.get("id"):
                self._active_by_id[str(payload["id"])] = row
            self._active_by_title[raw_title.strip().lower()] = row
            self._hide_history_empty()
            self._scroll_history_to_bottom()
        if event == "progress":
            row.set_progress(float(payload.get("progress") or 0), payload.get("message") or "Baixando...")
        elif event == "done":
            row.set_done()
            self._persist_row(row)
        elif event == "error":
            row.set_error(str(payload.get("error") or "Erro"))
            self._persist_row(row)

    def _download_finished(self):
        self._set_busy(False)
        for row in self._active_rows:
            if row.state == "downloading":
                row.set_done()
                self._persist_row(row)
            elif row.state == "queued":
                row.set_error("Indisponível / não baixado")
                self._persist_row(row)

    def _make_downloader(self, link: str) -> Downloader:
        return Downloader(
            link,
            self.destination,
            formatar_nomes=self.formatar_nomes.get(),
            ffmpeg_path=self.ffmpeg_folder,
        )

    def _run_download(self, fmt: str):
        link = self.link_entry.get().strip()
        if not link:
            messagebox.showwarning("Atenção", "Por favor, insira o link do vídeo.")
            return

        self._active_by_id = {}
        self._active_by_title = {}
        self._active_rows = []
        self._set_busy(True)
        downloader = self._make_downloader(link)

        def on_item(event, payload):
            self.root.after(0, lambda e=event, p=dict(payload), f=fmt: self._history_event(e, p, f))

        def task():
            try:
                items = downloader.list_items()
                self.root.after(0, lambda it=items: self._queue_history(it, fmt))
                if fmt == "mp4":
                    downloader.download_mp4(on_item=on_item)
                else:
                    downloader.download_mp3(on_item=on_item)
                self.root.after(0, self._download_finished)
            except Exception as e:
                err = e
                self.root.after(0, lambda err=err: self._handle_download_error(err))

        self.run_in_thread(task)

    def _handle_download_error(self, error: Exception):
        self._set_busy(False)
        for row in self._active_rows:
            if row.state in ("queued", "downloading"):
                row.set_error("Falha no download")
                self._persist_row(row)
        message = str(error).strip() if error else ""
        if not message or message == "None":
            message = type(error).__name__ if error else "erro desconhecido"
        messagebox.showerror("Erro", f"Ocorreu um erro ao baixar:\n{message}")

    def download_mp4(self):
        self._run_download("mp4")

    def download_mp3(self):
        self._run_download("mp3")

    def _looks_like_video_url(self, text: str) -> bool:
        lowered = text.lower()
        return "youtube.com/" in lowered or "youtu.be/" in lowered

    def _on_link_change(self, event=None, delay: int = 450, from_paste: bool = False):
        if from_paste:
            self._paste_deadline = time.monotonic() + 0.15
            self._pending_link = ""
        else:
            if time.monotonic() < self._paste_deadline:
                return
            current = self.link_entry.get().strip()
            if current and current == self._pending_link:
                return
            self._pending_link = current
        self._info_job += 1
        job = self._info_job
        self.root.after(delay, lambda: self._maybe_fetch_info(job))

    def _maybe_fetch_info(self, job: int):
        if job != self._info_job or self._busy:
            return
        link = self.link_entry.get().strip()
        if not self._looks_like_video_url(link):
            return
        if link == self._last_info_link:
            return
        self._pending_link = link
        self.fetch_info(link, job)

    def _load_thumbnail_async(self, thumbnail_url: str, job: int, clear_on_fail: bool = True):
        def worker():
            if job != self._info_job:
                return
            try:
                content = _fetch_bytes(thumbnail_url, timeout=15)
                if job != self._info_job:
                    return
                img = Image.open(BytesIO(content))
                preview = CTkImage(light_image=img, size=self._thumb_size)
                self.root.after(0, lambda: self._set_thumbnail(preview, job))
            except Exception:
                if clear_on_fail:
                    self.root.after(0, lambda: self._set_thumbnail(None, job))

        self.run_in_thread(worker)

    def fetch_info(self, link: str, job: int):
        self._last_info_link = link
        self.thumbnail_label.configure(text="Buscando informações...")
        self.info_details.configure(text="Aguarde enquanto o vídeo é identificado.", text_color=COLORS["muted"])

        thumb_lock = threading.Lock()
        thumb_state = {"url": "", "full_ready": False}

        def _quick_preview():
            oembed = _fetch_oembed(link)
            if not oembed or job != self._info_job:
                return
            title = oembed.get("title") or ""
            author = oembed.get("author_name") or "Canal não encontrado"
            thumb_url = oembed.get("thumbnail_url") or ""

            def apply_quick():
                if job != self._info_job:
                    return
                if title and self.thumbnail_label.cget("text") == "Buscando informações...":
                    self.thumbnail_label.configure(text=title)
                    self.info_details.configure(
                        text=f"Carregando detalhes...\nCanal: {author}",
                        text_color=COLORS["muted"],
                    )

            self.root.after(0, apply_quick)
            if thumb_url:
                with thumb_lock:
                    should_load = not thumb_state["full_ready"] and not thumb_state["url"]
                    if should_load:
                        thumb_state["url"] = thumb_url
                if should_load:
                    self._load_thumbnail_async(thumb_url, job, clear_on_fail=False)

        def _downloadinfo():
            try:
                info = Downloader(link).get_info()
            except Exception as e:
                err = e
                self.root.after(0, lambda err=err: self._handle_info_error(err, job, link))
                return

            if job != self._info_job:
                return

            minutes = info["duration"] // 60
            seconds = info["duration"] % 60
            playlist_note = f"\nPlaylist: {info['entry_count']} vídeos" if info.get("is_playlist") else ""
            details = (
                f"Duração: {minutes}:{seconds:02}{playlist_note}\n"
                f"Canal: {info['channel']}\n"
                f"Descrição:\n{info['description'][:70]}..."
            )
            thumbnail = info.get("thumbnail")
            title = info["title"]

            def apply_text():
                if job != self._info_job:
                    return
                self.thumbnail_label.configure(text=title)
                self.info_details.configure(text=details, text_color=COLORS["muted"])

            self.root.after(0, apply_text)

            with thumb_lock:
                thumb_state["full_ready"] = True
                prev_url = thumb_state["url"]
                if thumbnail:
                    thumb_state["url"] = thumbnail

            if thumbnail and thumbnail != prev_url:
                self._load_thumbnail_async(thumbnail, job, clear_on_fail=True)
            elif not thumbnail and not prev_url:
                self.root.after(0, lambda: self._set_thumbnail(None, job))

        if "list=" not in link.lower():
            self.run_in_thread(_quick_preview)
        self.run_in_thread(_downloadinfo)

    def _set_thumbnail(self, image, job=None):
        if job is not None and job != self._info_job:
            return
        if image is None:
            self.thumbnail_image.configure(image="", text="Cole um link para ver a prévia")
            self.thumbnail_image.image = None
        else:
            self.thumbnail_image.configure(image=image, text="")
            self.thumbnail_image.image = image

    def _handle_info_error(self, error: Exception, job: int, link: str):
        if job != self._info_job:
            return
        if self._last_info_link == link:
            self._last_info_link = ""
        self.thumbnail_label.configure(text="Não foi possível obter as informações")
        self.info_details.configure(
            text=f"Confira o link e tente novamente.\n{error}",
            text_color=COLORS["muted"],
        )


if __name__ == "__main__":
    root = CTk()
    app = BaixarVideo(root)
    root.mainloop()
