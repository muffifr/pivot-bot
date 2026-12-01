"""Example plugin: a notes pad. Shows how a plugin adds API routes (and, in tab.js, a tab)."""


def register(api):
    f = api.data_dir / "notes.txt"

    @api.route("GET", "/notes")                 # becomes GET /api/plugins/notes/notes
    def get_notes(q, body):
        return {"text": f.read_text(encoding="utf-8") if f.exists() else ""}

    @api.route("POST", "/notes")
    def save_notes(q, body):
        f.write_text(body.get("text", ""), encoding="utf-8")
        return {"ok": True}
