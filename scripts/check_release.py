"""Conservative release guard. Never print matches or secret material."""
import re
import subprocess
from pathlib import Path
from importlib.metadata import version
import tomllib

paths = subprocess.check_output(["git","ls-files","-z"]).decode().strip("\0").split("\0")
unsafe=[]
for name in paths:
    p=Path(name)
    if (p.name.startswith(".env") and p.name!=".env.example") or p.suffix in {".pem",".key",".db",".sqlite3",".p12"}:
        unsafe.append(name)
    if not p.is_file() or p.suffix in {".png",".ico"}:
        continue
    data=p.read_text(errors="ignore")
    if re.search(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|(?:gsk_|ghp_|sk-proj-)[A-Za-z0-9_-]{24,}|postgres(?:ql)?(?:\+psycopg)?://[^/\s:]+:[^/\s@]{12,}@",data):
        unsafe.append(name)
    if name.startswith("frontend/src/") and set(re.findall(r"NEXT_PUBLIC_\w+",data))-{"NEXT_PUBLIC_API_URL"}:
        unsafe.append(name)

if unsafe:
    raise SystemExit(f"Review {len(unsafe)} sensitive file or content matches")
locked={p["name"]:p["version"] for p in tomllib.loads(Path("uv.lock").read_text())["package"]}
for package in ("jsonschema","referencing","fastapi","uvicorn","langchain-mcp-adapters","mcp",
                "psycopg","sqlalchemy","alembic","groq","langchain-groq","httpx","curl-cffi"):
    current=version(package)
    assert current==locked[package], package
    print(package,current)
print("Tracked file checks passed",len(paths))
