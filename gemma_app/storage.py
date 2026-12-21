import json
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path

from .config import SESSIONS_DIR


@dataclass
class ChatMessage:
    role: str  # "user" | "assistant" | "system"
    text: str
    images: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().strftime("%H:%M"))


_MESSAGE_FIELDS = {f.name for f in fields(ChatMessage)}


@dataclass
class Conversation:
    id: str
    title: str
    updated_at: str
    messages: list[ChatMessage] = field(default_factory=list)


class SessionStore:
    def __init__(self, root_dir: Path = SESSIONS_DIR) -> None:
        self.root_dir = root_dir
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, conv_id: str) -> Path:
        return self.root_dir / f"{conv_id}.json"

    def list_conversations(self) -> list[Conversation]:
        items: list[Conversation] = []
        for path in self.root_dir.glob("*.json"):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                msgs: list[ChatMessage] = []
                for m in raw.get("messages", []):
                    filtered = {k: v for k, v in m.items() if k in _MESSAGE_FIELDS}
                    msgs.append(ChatMessage(**filtered))
                items.append(
                    Conversation(
                        id=str(raw["id"]),
                        title=str(raw.get("title", "Nowy czat")),
                        updated_at=str(raw.get("updated_at", "")),
                        messages=msgs,
                    )
                )
            except Exception:
                continue
        items.sort(key=lambda c: c.updated_at, reverse=True)
        return items

    def create_conversation(self, title: str = "Nowy czat") -> Conversation:
        conv = Conversation(
            id=uuid.uuid4().hex[:12],
            title=title,
            updated_at=datetime.now().isoformat(timespec="seconds"),
            messages=[],
        )
        self.save(conv)
        return conv

    def save(self, conv: Conversation) -> None:
        conv.updated_at = datetime.now().isoformat(timespec="seconds")
        payload = {
            "id": conv.id,
            "title": conv.title,
            "updated_at": conv.updated_at,
            "messages": [asdict(m) for m in conv.messages],
        }
        self._path_for(conv.id).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def delete(self, conv_id: str) -> None:
        p = self._path_for(conv_id)
        if p.exists():
            p.unlink()