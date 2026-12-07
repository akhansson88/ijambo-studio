from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import firebase_admin
from firebase_admin import credentials, firestore, storage as fb_storage

from .config import get_settings
from .models import SermonJob, UserProfile

logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def utc_plus_hours_iso(hours: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()


def is_iso_expired(iso_str: Optional[str]) -> bool:
    if not iso_str:
        return False
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return datetime.now(timezone.utc) >= dt
    except Exception:
        return False


class FirebaseStore:
    """
    Production persistence backed by Firebase Firestore + Firebase Storage.
    Automatically falls back to a local SQLite + filesystem store when Firebase
    credentials are absent (for local MVP / unit testing).
    """

    def __init__(self) -> None:
        self._settings = get_settings()
        self._lock = threading.Lock()
        self._firebase_ready = False
        self._db = None
        self._bucket = None
        self._sqlite_path = os.path.join(self._settings.local_data_dir, "ijambo.db")
        self._init_backend()

    def _init_backend(self) -> None:
        project_id = self._settings.gcp_project_id
        bucket_name = (
            self._settings.firebase_storage_bucket or self._settings.gcs_staging_bucket
        )
        if project_id:
            try:
                if not firebase_admin._apps:
                    cred_path = self._settings.google_application_credentials
                    if cred_path and os.path.exists(cred_path):
                        cred = credentials.Certificate(cred_path)
                    else:
                        cred = credentials.ApplicationDefault()
                    opts = {"projectId": project_id}
                    if bucket_name:
                        opts["storageBucket"] = bucket_name
                    firebase_admin.initialize_app(cred, opts)
                self._db = firestore.client()
                if bucket_name:
                    self._bucket = fb_storage.bucket(bucket_name)
                self._firebase_ready = True
                logger.info(
                    "FirebaseStore initialized (project=%s, bucket=%s)",
                    project_id,
                    bucket_name,
                )
                return
            except Exception as exc:
                logger.warning(
                    "Firebase initialization unavailable (%s); using local SQLite store.",
                    exc,
                )

        Path(self._settings.local_data_dir).mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    uid TEXT PRIMARY KEY,
                    data TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    uid TEXT NOT NULL,
                    is_demo INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    data TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_events (
                    event_id TEXT PRIMARY KEY,
                    processed_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS credit_ledger (
                    id TEXT PRIMARY KEY,
                    uid TEXT NOT NULL,
                    delta INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    meta TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS youtube_tokens (
                    uid TEXT PRIMARY KEY,
                    data TEXT NOT NULL
                )
                """
            )
            conn.commit()

    @property
    def is_firebase(self) -> bool:
        return self._firebase_ready

    # ---------------- Users & Credits ----------------

    def get_or_create_user(
        self, uid: str, email: str, display_name: str = ""
    ) -> UserProfile:
        existing = self.get_user(uid)
        if existing:
            if email and existing.email != email:
                existing.email = email
                self.save_user(existing)
            return existing

        profile = UserProfile(
            uid=uid,
            email=email or f"{uid}@member.ijambostudio.com",
            display_name=display_name or (email.split("@")[0] if email else "Member"),
            plan="free",
            credits_balance=self._settings.free_trial_credits,
            monthly_credit_allowance=self._settings.free_trial_credits,
            subscription_status="free",
            created_at=utc_now_iso(),
        )
        self.save_user(profile)
        self.record_credit_event(
            uid=uid,
            delta=self._settings.free_trial_credits,
            reason="welcome_trial_credits",
            meta={"plan": "free"},
        )
        return profile

    def get_user(self, uid: str) -> Optional[UserProfile]:
        if self._firebase_ready:
            snap = self._db.collection("users").document(uid).get()
            if not snap.exists:
                return None
            return UserProfile.model_validate(snap.to_dict())

        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            row = conn.execute(
                "SELECT data FROM users WHERE uid = ?", (uid,)
            ).fetchone()
            return UserProfile.model_validate_json(row[0]) if row else None

    def find_user_by_stripe_customer(self, customer_id: str) -> Optional[UserProfile]:
        if not customer_id:
            return None
        if self._firebase_ready:
            docs = (
                self._db.collection("users")
                .where("stripe_customer_id", "==", customer_id)
                .limit(1)
                .stream()
            )
            for doc in docs:
                return UserProfile.model_validate(doc.to_dict())
            return None

        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            rows = conn.execute("SELECT data FROM users").fetchall()
            for (raw,) in rows:
                user = UserProfile.model_validate_json(raw)
                if user.stripe_customer_id == customer_id:
                    return user
        return None

    def save_user(self, profile: UserProfile) -> None:
        if self._firebase_ready:
            self._db.collection("users").document(profile.uid).set(
                profile.model_dump(mode="json")
            )
            return
        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO users (uid, data) VALUES (?, ?)",
                (profile.uid, profile.model_dump_json()),
            )
            conn.commit()

    def adjust_credits(
        self, uid: str, delta: int, reason: str, meta: Optional[Dict] = None
    ) -> Tuple[bool, int]:
        """
        Atomically adjust a member's credit balance.
        If delta < 0 and balance is insufficient, returns (False, current_balance).
        """
        with self._lock:
            user = self.get_user(uid)
            if not user:
                return False, 0
            new_balance = user.credits_balance + delta
            if delta < 0 and new_balance < 0:
                return False, user.credits_balance
            user.credits_balance = max(0, new_balance)
            self.save_user(user)
            self.record_credit_event(uid=uid, delta=delta, reason=reason, meta=meta or {})
            return True, user.credits_balance

    def record_credit_event(
        self, uid: str, delta: int, reason: str, meta: Dict
    ) -> None:
        entry_id = uuid.uuid4().hex
        now = utc_now_iso()
        if self._firebase_ready:
            self._db.collection("creditLedger").document(entry_id).set(
                {
                    "id": entry_id,
                    "uid": uid,
                    "delta": delta,
                    "reason": reason,
                    "meta": meta,
                    "created_at": now,
                }
            )
            return
        with sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                "INSERT INTO credit_ledger (id, uid, delta, reason, meta, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (entry_id, uid, delta, reason, json.dumps(meta), now),
            )
            conn.commit()

    def mark_webhook_processed(self, event_id: str) -> bool:
        """Returns True if newly marked, False if already processed (idempotency)."""
        now = utc_now_iso()
        if self._firebase_ready:
            ref = self._db.collection("stripeWebhookEvents").document(event_id)
            if ref.get().exists:
                return False
            ref.set({"event_id": event_id, "processed_at": now})
            return True

        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            cur = conn.execute(
                "SELECT 1 FROM webhook_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            if cur:
                return False
            conn.execute(
                "INSERT INTO webhook_events (event_id, processed_at) VALUES (?, ?)",
                (event_id, now),
            )
            conn.commit()
            return True

    # ---------------- Jobs ----------------

    def save_job(self, job: SermonJob) -> None:
        now = utc_now_iso()
        if not job.created_at:
            job.created_at = now
        if not job.is_public_demo and not job.expires_at:
            job.expires_at = utc_plus_hours_iso(self._settings.video_retention_hours)
        job.updated_at = now

        if self._firebase_ready:
            self._db.collection("jobs").document(job.id).set(
                job.model_dump(mode="json")
            )
            return

        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO jobs (id, uid, is_demo, created_at, data) VALUES (?, ?, ?, ?, ?)",
                (
                    job.id,
                    job.uid,
                    1 if job.is_public_demo else 0,
                    job.created_at,
                    job.model_dump_json(),
                ),
            )
            conn.commit()

    def get_job(self, job_id: str) -> Optional[SermonJob]:
        if self._firebase_ready:
            snap = self._db.collection("jobs").document(job_id).get()
            if not snap.exists:
                return None
            return SermonJob.model_validate(snap.to_dict())

        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            row = conn.execute(
                "SELECT data FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            return SermonJob.model_validate_json(row[0]) if row else None

    def list_jobs_for_user(self, uid: str, limit: int = 50) -> List[SermonJob]:
        if self._firebase_ready:
            docs = (
                self._db.collection("jobs")
                .where("uid", "==", uid)
                .stream()
            )
            jobs = [SermonJob.model_validate(d.to_dict()) for d in docs]
        else:
            with self._lock, sqlite3.connect(self._sqlite_path) as conn:
                rows = conn.execute(
                    "SELECT data FROM jobs WHERE uid = ? ORDER BY created_at DESC LIMIT ?",
                    (uid, limit),
                ).fetchall()
                jobs = [SermonJob.model_validate_json(r[0]) for r in rows]

        active: List[SermonJob] = []
        for j in jobs:
            if not j.is_public_demo and is_iso_expired(j.expires_at):
                self.purge_expired_job(j)
                continue
            active.append(j)
        active.sort(key=lambda j: j.created_at or "", reverse=True)
        return active[:limit]

    def purge_expired_job(self, job: SermonJob) -> None:
        """Delete expired user video/dub files (>24h old) from storage and Firestore to save hosting space."""
        for sp in (job.video_storage_path, job.dub_storage_path):
            if sp and sp.startswith("users/"):
                self.delete_media_file(sp)
        self.delete_job(job.id)

    def get_public_demo_job(self) -> Optional[SermonJob]:
        demos = self.list_public_demo_jobs()
        return demos[0] if demos else None

    def list_public_demo_jobs(self) -> List[SermonJob]:
        raw_ids = (self._settings.public_demo_ids or self._settings.demo_job_id).replace("|", ",")
        ordered_ids = [s.strip() for s in raw_ids.split(",") if s.strip()]
        found: List[SermonJob] = []
        seen = set()
        for did in ordered_ids:
            job = self.get_job(did)
            if job:
                found.append(job)
                seen.add(did)

        if self._firebase_ready:
            docs = (
                self._db.collection("jobs")
                .where("is_public_demo", "==", True)
                .stream()
            )
            for doc in docs:
                j = SermonJob.model_validate(doc.to_dict())
                if j.id not in seen:
                    found.append(j)
                    seen.add(j.id)
        else:
            with self._lock, sqlite3.connect(self._sqlite_path) as conn:
                rows = conn.execute(
                    "SELECT data FROM jobs WHERE is_demo = 1 ORDER BY created_at DESC"
                ).fetchall()
                for (raw,) in rows:
                    j = SermonJob.model_validate_json(raw)
                    if j.id not in seen:
                        found.append(j)
                        seen.add(j.id)
        return found

    # ---------------- YouTube OAuth Tokens ----------------

    def save_youtube_tokens(self, uid: str, token_data: Dict) -> None:
        if self._firebase_ready:
            self._db.collection("youtubeTokens").document(uid).set(token_data)
            return
        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO youtube_tokens (uid, data) VALUES (?, ?)",
                (uid, json.dumps(token_data)),
            )
            conn.commit()

    def get_youtube_tokens(self, uid: str) -> Optional[Dict]:
        if self._firebase_ready:
            snap = self._db.collection("youtubeTokens").document(uid).get()
            return snap.to_dict() if snap.exists else None
        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            row = conn.execute(
                "SELECT data FROM youtube_tokens WHERE uid = ?", (uid,)
            ).fetchone()
            return json.loads(row[0]) if row else None

    def delete_youtube_tokens(self, uid: str) -> None:
        if self._firebase_ready:
            self._db.collection("youtubeTokens").document(uid).delete()
            return
        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            conn.execute("DELETE FROM youtube_tokens WHERE uid = ?", (uid,))
            conn.commit()

    def delete_media_file(self, storage_path: str) -> None:
        if not storage_path:
            return
        if self._firebase_ready and self._bucket is not None:
            try:
                blob = self._bucket.blob(storage_path)
                if blob.exists():
                    blob.delete()
            except Exception as exc:
                logger.warning("Could not delete blob %s: %s", storage_path, exc)
            return
        local_file = os.path.join(self._settings.local_data_dir, "media", storage_path)
        if os.path.exists(local_file):
            try:
                os.remove(local_file)
            except OSError:
                pass

    def download_media_to_path(self, storage_path: str, local_dest: str) -> bool:
        if not storage_path:
            return False
        if self._firebase_ready and self._bucket is not None:
            blob = self._bucket.blob(storage_path)
            if not blob.exists():
                return False
            blob.download_to_filename(local_dest)
            return True
        local_src = os.path.join(self._settings.local_data_dir, "media", storage_path)
        if os.path.exists(local_src):
            import shutil

            shutil.copy2(local_src, local_dest)
            return True
        return False

    def delete_job(self, job_id: str) -> None:
        if self._firebase_ready:
            self._db.collection("jobs").document(job_id).delete()
            return
        with self._lock, sqlite3.connect(self._sqlite_path) as conn:
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.commit()

    # ---------------- Firebase Storage Media ----------------

    def upload_media_file(
        self,
        local_path: str,
        storage_path: str,
        content_type: str,
    ) -> str:
        """
        Upload processed video, SRT, or Gemini dub audio to Firebase Storage
        and return a Firebase download URL with a token.
        Falls back to local file route when running offline.
        """
        if self._firebase_ready and self._bucket is not None:
            token = str(uuid.uuid4())
            blob = self._bucket.blob(storage_path)
            blob.metadata = {"firebaseStorageDownloadTokens": token}
            blob.upload_from_filename(local_path, content_type=content_type)
            from urllib.parse import quote

            encoded_path = quote(storage_path, safe="/")
            return f"https://storage.googleapis.com/{self._bucket.name}/{encoded_path}"

        # Local fallback
        dest = os.path.join(self._settings.local_data_dir, "media", storage_path)
        Path(os.path.dirname(dest)).mkdir(parents=True, exist_ok=True)
        import shutil

        shutil.copy2(local_path, dest)
        return f"/api/local-media/{storage_path}"

    def upload_text_file(
        self,
        text_content: str,
        storage_path: str,
        content_type: str = "application/x-subrip; charset=utf-8",
    ) -> str:
        raw = text_content.lstrip("\ufeff").encode("utf-8")
        if self._firebase_ready and self._bucket is not None:
            token = str(uuid.uuid4())
            blob = self._bucket.blob(storage_path)
            blob.metadata = {"firebaseStorageDownloadTokens": token}
            blob.upload_from_string(raw, content_type=content_type)
            from urllib.parse import quote

            encoded_path = quote(storage_path, safe="/")
            return f"https://storage.googleapis.com/{self._bucket.name}/{encoded_path}"

        dest = os.path.join(self._settings.local_data_dir, "media", storage_path)
        Path(os.path.dirname(dest)).mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as f:
            f.write(raw)
        return f"/api/local-media/{storage_path}"


_store_singleton: Optional[FirebaseStore] = None


def get_store() -> FirebaseStore:
    global _store_singleton
    if _store_singleton is None:
        _store_singleton = FirebaseStore()
    return _store_singleton
