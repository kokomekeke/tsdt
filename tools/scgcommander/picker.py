"""A dialog that picks a .json file from the disk of this machine.

It lists one directory at a time: ".." first when there is a parent, then the
subdirectories with a / at the end, then the .json files. Enter on a directory opens it,
enter on a file picks it, backspace or left opens the parent. The field above the list
names the directory, a path typed there and confirmed with enter opens that directory or
picks that file. The dialog returns the chosen path, or None when it is closed with escape
"""

import urllib.parse
import urllib.request
from pathlib import Path

from textual import on
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

HINT = "enter opens, backspace goes up, escape closes"


def path_from_file_url(url):
    """The local path of a file:// url, None for anything else"""
    parts = urllib.parse.urlparse(url.strip())
    if parts.scheme != "file" or parts.netloc:
        return None
    return Path(urllib.request.url2pathname(parts.path))


def _is_json(path):
    return path.suffix.lower() == ".json"


class EntryList(OptionList):
    BINDINGS = [
        ("backspace", "up", "up"),
        ("left", "up", "up"),
        ("right", "select", "open"),
    ]

    def action_up(self):
        self.screen.open_parent()


class FilePicker(ModalScreen):
    BINDINGS = [("escape", "close", "close")]

    def __init__(self, start_dir, title):
        super().__init__()
        self.start_dir = start_dir
        self.title_text = title
        self.directory = None
        # the path behind each line of the list, None for ".."
        self.entries = []

    def compose(self) -> ComposeResult:
        with Vertical(id="picker") as box:
            box.border_title = self.title_text
            yield Input(id="picker-dir", compact=True)
            yield EntryList(id="picker-list", compact=True, markup=False)
            yield Static(HINT, id="picker-hint")

    def on_mount(self):
        self.open_directory(self.start_dir)
        self.query_one("#picker-list").focus()

    def _hint(self, text=HINT):
        self.query_one("#picker-hint", Static).update(text)

    def open_directory(self, directory, highlight=None):
        """Lists directory. highlight is the entry the cursor starts on. when it is None or
        not listed the cursor starts on the first entry after "..", or on ".." in a directory
        with nothing else. an unreadable directory leaves the list as it was
        """
        try:
            children = [p for p in directory.iterdir() if not p.name.startswith(".")]
        except OSError as e:
            self._hint(f"cannot open {directory}: {e.strerror or e}")
            return

        dirs = []
        files = []
        for p in children:
            try:
                if p.is_dir():
                    dirs.append(p)
                elif _is_json(p):
                    files.append(p)
            except OSError:
                pass
        dirs.sort(key=lambda p: p.name.lower())
        files.sort(key=lambda p: p.name.lower())

        entries = []
        if directory.parent != directory:
            entries.append(None)
        entries += dirs + files

        self.directory = directory
        self.entries = entries
        options = []
        for p in entries:
            if p is None:
                options.append(Option(".."))
            elif p.is_dir():
                options.append(Option(p.name + "/"))
            else:
                options.append(Option(p.name))

        listing = self.query_one("#picker-list", EntryList)
        listing.set_options(options)
        index = 1 if len(entries) > 1 and entries[0] is None else 0
        if highlight is not None and highlight in entries:
            index = entries.index(highlight)
        listing.highlighted = index if entries else None
        self.query_one("#picker-dir", Input).value = str(directory)
        self._hint(HINT if files or dirs else "no directories or .json files here")

    def open_parent(self):
        if self.directory is not None and self.directory.parent != self.directory:
            self.open_directory(self.directory.parent, highlight=self.directory)

    @on(OptionList.OptionSelected, "#picker-list")
    def _selected(self, event):
        path = self.entries[event.option_index]
        if path is None:
            self.open_parent()
        elif path.is_dir():
            self.open_directory(path)
        else:
            self.dismiss(path)

    @on(Input.Submitted, "#picker-dir")
    def _typed_path(self, event):
        path = Path(event.value.strip()).expanduser()
        if path.is_dir():
            self.open_directory(path.resolve())
            self.query_one("#picker-list").focus()
        elif path.is_file() and _is_json(path):
            self.dismiss(path)
        else:
            self._hint(f"not a directory or a .json file: {path}")

    def action_close(self):
        self.dismiss(None)
