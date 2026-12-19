"""Run the complete public suite without provider credentials or SQL opt-ins."""
import asyncio
import ipaddress
import os
from pathlib import Path
import sys


def local_only(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple):
        host = args[1][0]
        if host != "localhost" and not ipaddress.ip_address(host).is_loopback:
            raise PermissionError("Fixture CI accepts only loopback connections")


def main():
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    dotenv = next((d / ".env" for d in (root, *root.parents) if (d / ".env").is_file()), None)
    if dotenv and dotenv.stat().st_size:
        raise SystemExit("Run fixture CI in a clean checkout without inherited dotenv files")
    for key in list(os.environ):
        if key.upper().startswith(("RAG_", "THIEL_", "CLAUDE_", "ANTHROPIC_", "OPENAI_")) or key.endswith("_API_KEY"):
            del os.environ[key]
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    sys.addaudithook(local_only)
    import pytest
    sys.path.insert(0, str(root))
    return pytest.main(["-q", "--tb=short", "-rs", "--disable-warnings", *sys.argv[1:]])


if __name__ == "__main__":
    sys.exit(main())
