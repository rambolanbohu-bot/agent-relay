"""Full-text search over meeting records (SQLite FTS5, trigram tokenizer: Chinese and
English substrings). The ledger is authoritative; index.sqlite is a rebuildable cache
(delete it and it is rebuilt from the ledger). Queries shorter than 3 characters fall back
to LIKE."""
import os
import sqlite3
import threading

KINDS = ("user_input", "message", "artifact")


class Search:
    def __init__(self, data_dir, log_path, file_log):
        self.path = os.path.join(data_dir, "index.sqlite")
        self.log_path, self.file_log = log_path, file_log
        self._lock = threading.Lock()
        self.ok = True
        try:
            with self._db() as db:
                db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v INTEGER)")
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(meeting, no UNINDEXED, sender, "
                           "content, tokenize='trigram')")
        except sqlite3.Error:
            self.ok = False                       # SQLite without FTS5/trigram: LIKE over the ledger

    def _db(self):
        return sqlite3.connect(self.path, timeout=10)

    def sync(self):
        if not self.ok:
            return
        with self._lock, self._db() as db:
            row = db.execute("SELECT v FROM meta WHERE k='seq'").fetchone()
            last = row[0] if row else 0
            recs = [r for r in self.file_log.read_records(self.log_path) if (r.get("seq") or 0) > last]
            rows = []
            for r in recs:
                if r.get("kind") not in KINDS or not str(r.get("project_id") or "").startswith("M-"):
                    continue
                if r["kind"] == "message" and r.get("status") != "received":
                    continue
                sender = r.get("sender_name") or r.get("sender") or r.get("by") or ""
                rows.append((r["project_id"], r.get("no") or r.get("source_no"), sender,
                             ((r.get("title") or "") + "\n" if r["kind"] == "artifact" else "") + (r.get("content") or "")))
            db.executemany("INSERT INTO docs (meeting, no, sender, content) VALUES (?, ?, ?, ?)", rows)
            if recs:
                db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('seq', ?)", (recs[-1]["seq"],))

    def query(self, q, limit=50):
        """[{meeting, no, sender, snippet}] newest meetings first."""
        q = (q or "").strip()
        if not q:
            return []
        if not self.ok:
            return self._scan(q, limit)
        self.sync()
        with self._lock, self._db() as db:
            if len(q) >= 3:
                phrase = '"' + q.replace('"', '""') + '"'
                rows = db.execute("SELECT meeting, no, sender, snippet(docs, 3, '[', ']', '…', 12) FROM docs "
                                  "WHERE docs MATCH ? ORDER BY rowid DESC LIMIT ?", (phrase, limit)).fetchall()
            else:
                rows = db.execute("SELECT meeting, no, sender, substr(content, max(1, instr(content, ?) - 20), 60) "
                                  "FROM docs WHERE content LIKE ? ESCAPE '\\' ORDER BY rowid DESC LIMIT ?",
                                  (q, "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",
                                   limit)).fetchall()
        return [{"meeting": a, "no": b, "sender": c, "snippet": d} for a, b, c, d in rows]

    def _scan(self, q, limit):
        out = []
        for r in reversed(self.file_log.read_records(self.log_path)):
            c = r.get("content") or ""
            if r.get("kind") in KINDS and str(r.get("project_id") or "").startswith("M-") and q.lower() in c.lower():
                i = c.lower().index(q.lower())
                out.append({"meeting": r["project_id"], "no": r.get("no"), "sender": r.get("sender_name") or r.get("sender"),
                            "snippet": c[max(0, i - 20): i + 40]})
                if len(out) >= limit:
                    break
        return out
