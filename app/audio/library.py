"""Local SQLite audio library (music / SFX / ambience) with metadata indexing
and lexical-semantic search.

Nothing is downloaded: only audio files the user owns or has licensed are
indexed.  Licensing and attribution fields are preserved and exported with the
final package.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

from app.audio import asset_analysis, io, loudness, taxonomy
from app.core.models import AudioAsset
from app.core.util import file_fingerprint, now_iso, new_id, run_with_progress

_SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    category TEXT DEFAULT '',
    duration REAL DEFAULT 0,
    bpm REAL,
    mood TEXT DEFAULT '',
    energy REAL DEFAULT 0.5,
    tags TEXT DEFAULT '[]',
    sample_rate INTEGER DEFAULT 0,
    channels INTEGER DEFAULT 0,
    bit_depth INTEGER DEFAULT 0,
    loudness_lufs REAL,
    loopable INTEGER DEFAULT 0,
    license TEXT DEFAULT '',
    attribution TEXT DEFAULT '',
    source TEXT DEFAULT '',
    created_at TEXT DEFAULT '',
    fingerprint TEXT DEFAULT '',
    notes TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_assets_kind ON assets(kind);
"""

_MUTABLE_FIELDS = {
    "name", "kind", "category", "mood", "energy", "tags", "loopable", "license",
    "attribution", "notes", "bpm",
}


class LibraryError(RuntimeError):
    pass


@dataclass
class SearchHit:
    asset: AudioAsset
    score: float


class AudioLibrary:
    def __init__(self, db_path: Path | str, config: Any = None):
        self.db_path = Path(db_path)
        self.config = config
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    # ------------------------------------------------------------- plumbing
    @contextmanager
    def _db(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._db() as conn:
            conn.executescript(_SCHEMA)

    @staticmethod
    def _row_to_asset(row: sqlite3.Row) -> AudioAsset:
        try:
            tags = json.loads(row["tags"] or "[]")
        except ValueError:
            tags = []
        return AudioAsset(
            id=row["id"], path=row["path"], name=row["name"], kind=row["kind"],
            category=row["category"] or "", duration=float(row["duration"] or 0.0),
            bpm=row["bpm"], mood=row["mood"] or "", energy=float(row["energy"] if row["energy"] is not None else 0.5),
            tags=list(tags), sample_rate=int(row["sample_rate"] or 0), channels=int(row["channels"] or 0),
            bit_depth=int(row["bit_depth"] or 0), loudness_lufs=row["loudness_lufs"],
            loopable=bool(row["loopable"]), license=row["license"] or "", attribution=row["attribution"] or "",
            source=row["source"] or "", created_at=row["created_at"] or "", fingerprint=row["fingerprint"] or "",
            notes=row["notes"] or "",
        )

    # ----------------------------------------------------------------- CRUD
    def get(self, asset_id: str) -> Optional[AudioAsset]:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        return self._row_to_asset(row) if row else None

    def get_by_path(self, path: Path | str) -> Optional[AudioAsset]:
        resolved = str(Path(path).resolve())
        with self._db() as conn:
            row = conn.execute("SELECT * FROM assets WHERE path = ?", (resolved,)).fetchone()
        return self._row_to_asset(row) if row else None

    def list_assets(self, kind: str | None = None, category: str | None = None) -> list[AudioAsset]:
        query = "SELECT * FROM assets"
        clauses: list[str] = []
        params: list[Any] = []
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if category:
            clauses.append("lower(category) = lower(?)")
            params.append(category)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY name COLLATE NOCASE"
        with self._db() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_asset(r) for r in rows]

    def stats(self) -> dict:
        with self._db() as conn:
            rows = conn.execute("SELECT kind, COUNT(*) AS n FROM assets GROUP BY kind").fetchall()
        counts = {r["kind"]: int(r["n"]) for r in rows}
        return {"total": sum(counts.values()), "by_kind": counts, "db_path": str(self.db_path)}

    def add_asset(
        self,
        path: Path | str,
        kind: str = "sfx",
        category: str = "",
        tags: Iterable[str] | None = None,
        mood: str = "",
        energy: float | None = None,
        license: str = "",
        attribution: str = "",
        loopable: bool | None = None,
        source: str = "",
        notes: str = "",
        analyze: bool = True,
        merge_existing: bool = True,
    ) -> AudioAsset:
        """Index an audio file. Raises :class:`LibraryError` when unreadable."""
        path = Path(path).expanduser().resolve()
        if not path.is_file():
            raise LibraryError(f"File not found: {path}")
        kind = (kind or "sfx").lower()
        if kind not in ("music", "sfx", "ambient"):
            raise LibraryError(f"Unknown asset kind: {kind}")

        existing = self.get_by_path(path)
        user_tags = [str(t).strip().lower() for t in (tags or []) if str(t).strip()]
        if existing is not None:
            if merge_existing:
                merged = sorted(set(existing.tags) | set(user_tags))
                updates: dict[str, Any] = {"tags": merged}
                if category:
                    updates["category"] = category
                if mood:
                    updates["mood"] = mood
                if license:
                    updates["license"] = license
                if attribution:
                    updates["attribution"] = attribution
                if loopable is not None:
                    updates["loopable"] = loopable
                return self.update(existing.id, **updates) or existing
            return existing

        name = path.stem
        name_tokens = taxonomy.tokenize(name)
        context_tokens = taxonomy.tokenize(" ".join(path.parts[-3:-1]))
        all_tokens = name_tokens + context_tokens
        auto_tags = sorted(set(name_tokens + context_tokens))
        all_tags = sorted(set(auto_tags) | set(t.strip().lower() for t in user_tags))

        ffmpeg = getattr(self.config, "ffmpeg", "ffmpeg")
        ffprobe = getattr(self.config, "ffprobe", "ffprobe")
        try:
            meta = io.probe_audio(path, ffprobe)
        except io.AudioIOError as exc:
            raise LibraryError(str(exc)) from exc

        duration = float(meta.get("duration") or 0.0)
        sample_rate = int(meta.get("sample_rate") or 0)
        channels = int(meta.get("channels") or 0)
        bit_depth = int(meta.get("bits_per_sample") or 0)
        lufs: Optional[float] = None
        bpm: Optional[float] = None
        feat_energy = 0.5
        mood_hint = ""
        if analyze:
            try:
                segment = io.decode_audio(path, sr=48000, channels=2, ffmpeg=ffmpeg, duration=min(45.0, duration or 45.0))
                lufs_val = loudness.integrated_lufs(segment, 48000)
                lufs = round(float(lufs_val), 2) if lufs_val != float("-inf") else None
                mono = segment.mean(axis=1).astype("float32")
                features = asset_analysis.analyze_audio_features(mono, 48000)
                bpm = features.get("bpm") if kind == "music" else None
                feat_energy = float(features.get("energy", 0.5))
                mood_hint = str(features.get("mood_hint", "")) if kind == "music" else ""
            except Exception as exc:  # keep indexing even if analysis fails
                notes = (notes + f" [analysis failed: {type(exc).__name__}]").strip()

        if not category:
            if kind == "sfx":
                category = taxonomy.infer_sfx_category(all_tokens)
            elif kind == "music":
                category = taxonomy.infer_music_category(all_tokens)
            else:
                category = taxonomy.infer_environment(all_tokens) or "ambience"
        if not mood and kind == "music":
            mood = taxonomy.infer_mood(all_tokens) or mood_hint
        if energy is None:
            energy = feat_energy
        if loopable is None:
            loopable = kind == "ambient"

        asset = AudioAsset(
            id=new_id("as_"), path=str(path), name=name, kind=kind, category=category,
            duration=round(duration, 3), bpm=bpm, mood=mood, energy=round(float(energy), 3),
            tags=all_tags, sample_rate=sample_rate, channels=channels, bit_depth=bit_depth,
            loudness_lufs=lufs, loopable=bool(loopable), license=license, attribution=attribution,
            source=source or str(path.parent), created_at=now_iso(), fingerprint=file_fingerprint(path),
            notes=notes,
        )
        try:
            with self._db() as conn:
                conn.execute(
                    """INSERT INTO assets (id, path, name, kind, category, duration, bpm, mood, energy, tags,
                       sample_rate, channels, bit_depth, loudness_lufs, loopable, license, attribution, source,
                       created_at, fingerprint, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        asset.id, asset.path, asset.name, asset.kind, asset.category, asset.duration, asset.bpm,
                        asset.mood, asset.energy, json.dumps(asset.tags), asset.sample_rate, asset.channels,
                        asset.bit_depth, asset.loudness_lufs, int(asset.loopable), asset.license, asset.attribution,
                        asset.source, asset.created_at, asset.fingerprint, asset.notes,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise LibraryError(f"Asset already indexed: {path.name}") from exc
        return asset

    def update(self, asset_id: str, **fields: Any) -> Optional[AudioAsset]:
        current = self.get(asset_id)
        if current is None:
            return None
        updates = {k: v for k, v in fields.items() if k in _MUTABLE_FIELDS}
        if not updates:
            return current
        if "tags" in updates:
            updates["tags"] = json.dumps(sorted(set(str(t).strip().lower() for t in updates["tags"] if str(t).strip())))
        if "loopable" in updates:
            updates["loopable"] = int(bool(updates["loopable"]))
        if "energy" in updates and updates["energy"] is not None:
            updates["energy"] = float(updates["energy"])
        cols = ", ".join(f"{k} = ?" for k in updates)
        with self._db() as conn:
            conn.execute(f"UPDATE assets SET {cols} WHERE id = ?", list(updates.values()) + [asset_id])
        return self.get(asset_id)

    def remove(self, asset_id: str, delete_file: bool = False) -> bool:
        asset = self.get(asset_id)
        if asset is None:
            return False
        with self._db() as conn:
            conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
        if delete_file:
            try:
                Path(asset.path).unlink()
            except OSError:
                pass
        return True

    def index_folder(
        self,
        folder: Path | str,
        kind: str = "sfx",
        category: str = "",
        tags: Iterable[str] | None = None,
        license: str = "",
        attribution: str = "",
        recursive: bool = True,
        loopable: bool | None = None,
        analyze: bool = True,
        progress=None,
    ) -> dict:
        folder = Path(folder).expanduser().resolve()
        if not folder.is_dir():
            raise LibraryError(f"Folder not found: {folder}")
        iterator = folder.rglob("*") if recursive else folder.glob("*")
        files = sorted(p for p in iterator if p.is_file() and p.suffix.lower() in io.AUDIO_EXTENSIONS)
        result = {"added": 0, "updated": 0, "skipped": 0, "errors": [], "total": len(files)}
        for i, file_path in enumerate(files):
            run_with_progress(progress, int(100 * i / max(1, len(files))), f"Indexing {file_path.name}")
            existed = self.get_by_path(file_path) is not None
            try:
                self.add_asset(
                    file_path, kind=kind, category=category, tags=tags, license=license,
                    attribution=attribution, loopable=loopable, analyze=analyze, merge_existing=False,
                )
                if existed:
                    result["skipped"] += 1
                else:
                    result["added"] += 1
            except LibraryError as exc:
                result["errors"].append(f"{file_path.name}: {exc}")
        return result

    # --------------------------------------------------------------- search
    def search(
        self,
        kind: str | None = None,
        query: str = "",
        moods: Iterable[str] | None = None,
        energy_target: float | None = None,
        category: str | None = None,
        min_duration: float = 0.0,
        max_duration: float | None = None,
        loopable: bool | None = None,
        limit: int = 20,
    ) -> list[SearchHit]:
        assets = self.list_assets(kind=kind, category=category)
        query_tokens = taxonomy.tokenize(query)
        expanded = taxonomy.expand_tokens(query_tokens)
        mood_set = {str(m).lower() for m in (moods or []) if str(m).strip()}
        has_criteria = bool(expanded or mood_set or energy_target is not None)
        hits: list[SearchHit] = []
        for asset in assets:
            name_tokens = set(taxonomy.tokenize(asset.name))
            tag_tokens: set[str] = set()
            for tag in asset.tags:
                tag_tokens.update(taxonomy.tokenize(tag))
            cat_tokens = set(taxonomy.tokenize(asset.category))
            mood_tokens = set(taxonomy.tokenize(asset.mood))
            score = 0.0
            for tok in expanded:
                if tok in name_tokens:
                    score += 3.0
                elif tok in tag_tokens:
                    score += 2.2
                elif tok in cat_tokens or tok in mood_tokens:
                    score += 1.8
            if query_tokens:
                score /= max(1.0, len(query_tokens) ** 0.5)
            if mood_set:
                asset_mood = (asset.mood or "").lower()
                if asset_mood in mood_set:
                    score += 3.0
                elif mood_tokens & mood_set:
                    score += 2.0
                elif any(tok in mood_set for tok in expanded):
                    score += 0.6
            if energy_target is not None:
                score += 1.5 * (1.0 - min(1.0, abs(float(asset.energy or 0.0) - float(energy_target))))
            if loopable is True and asset.loopable:
                score += 0.4
            if min_duration and asset.duration + 0.05 < min_duration:
                score -= 0.75
            if max_duration and asset.duration > max_duration:
                score -= 0.5
            if has_criteria and score <= 0.05:
                continue
            hits.append(SearchHit(asset=asset, score=round(float(score), 4)))
        hits.sort(key=lambda h: (-h.score, h.asset.name.lower()))
        return hits[: max(1, int(limit))]
