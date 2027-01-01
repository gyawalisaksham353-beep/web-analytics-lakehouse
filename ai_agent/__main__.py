"""python -m ai_agent serve | mcp | ask "question"."""

import os
import sys


def main() -> None:
    command, *rest = sys.argv[1:] or ["serve"]
    if command == "serve":
        import uvicorn

        port = int(os.environ.get("AGENT_PORT", "8501"))
        uvicorn.run("ai_agent.app.server:app", host="0.0.0.0", port=port)  # noqa: S104 - inside its container
    elif command == "mcp":
        from ai_agent.mcp_server.server import main as mcp_main

        mcp_main()
    elif command == "ask" and rest:
        from ai_agent.agent.run_agent import main as ask_main

        sys.argv = [sys.argv[0], *rest]
        ask_main()
    else:
        sys.exit('usage: python -m ai_agent serve | mcp | ask "question"')


if __name__ == "__main__":
    main()
