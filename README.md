# ShipRate Intelligence

An AI triage service for [ShipRate API](https://github.com/AayushNM/shiprate-api). It reads failed rating requests from the Java API, classifies each failure with Claude, auto-remediates the clear-cut cases, and pauses for human approval before changing anything.

Built with Python, FastAPI, LangGraph, the Claude API and LangSmith tracing.

## How it works

    triage ──(confidence >= 0.70)──> remediation ──> explanation ──> END
       └────(confidence <  0.70 or UNKNOWN)──────────> explanation ──> END

1. **Triage:** Claude classifies the failure and returns a category plus a confidence score. Similar past remediated failures are retrieved from the Java API and passed in as few-shot examples.
2. **Router:** Low-confidence or unknown failures skip remediation and go straight to a written explanation for a human.
3. **Remediation:** Safe, known fixes are applied through the ShipRate API (for example, normalizing full state names like "California" to "CA") and the corrected request is re-run.
4. **Explanation:** Claude writes a plain-language summary of what happened and what was done.

With the human-in-the-loop endpoints, the graph pauses before remediation using a LangGraph checkpoint and resumes only when a reviewer approves.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Health check |
| GET | `/failures/open` | List open failures from ShipRate API |
| POST | `/triage/{failure_id}` | Run the full pipeline with no pause |
| POST | `/triage/start/{failure_id}` | Run triage, then pause before remediation |
| POST | `/triage/approve/{thread_id}` | Approve and resume the paused run |
| POST | `/triage/reject/{thread_id}` | Reject the paused run |

## Run it

The easiest way is Docker Compose from the `shiprate-api` repo, which builds both services. Clone the two repos side by side first.

    git clone git@github.com:AayushNM/shiprate-api.git
    git clone git@github.com:AayushNM/shiprate-intelligence.git
    cd shiprate-api
    export ANTHROPIC_API_KEY=your-key
    export LANGCHAIN_API_KEY=your-langsmith-key
    docker compose up --build

The intelligence service listens on `http://localhost:8000` (interactive docs at `/docs`) and the Java API on `http://localhost:8080`.

To run this service on its own, start ShipRate API first, then:

    cp .env.example .env      # fill in your own keys
    pip install -r requirements.txt
    python main.py

## Known limitations

- The checkpointer is LangGraph's in-memory `MemorySaver`, so paused runs are lost on restart. A production version would use `PostgresSaver`.
- Retrieval is an exact `failure_type` match over previously remediated failures. It is not vector search; a pgvector version is the obvious next step.
- Test coverage is minimal.

## Configuration

See `.env.example`. Real keys go in a local `.env`, which is gitignored.

## Future work

- Expose the triage tools through an MCP server so other agents can call them
- Swap `MemorySaver` for `PostgresSaver` so paused runs survive restarts
- Replace exact-match retrieval with pgvector semantic search
- Cache the outbound JWT with a TTL instead of logging in on every call
- Broaden test coverage beyond the routing logic

## License

MIT
