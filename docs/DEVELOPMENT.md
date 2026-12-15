# Claims AI Agent — Development and Evaluation

[Back to the project README](../README.md)

## Shared infrastructure

The claims agent builds on the Prompt Opinion Google ADK examples. `shared/app_factory.py` constructs the A2A application and agent card. `shared/middleware.py` validates agent API keys and bridges FHIR metadata. `shared/fhir_hook.py` extracts that context into session state, where `shared/tools/fhir.py` reads it when executing tools.

The orchestrator delegates to the healthcare and general agents in-process through ADK `AgentTool`; it does not need to call their separate HTTP endpoints. The claims agent separately connects to the companion MCP service.

## Configuration

Create `.env` yourself; no `.env.example` is currently tracked. Keep credentials out of version control.

| Variable | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Gemini access |
| `GEMINI_MODEL` | Optional. Gemini model for all agents; default `gemini-2.5-flash`. Eval results depend on it |
| `GOOGLE_GENAI_USE_VERTEXAI` | Set `FALSE` for the API-key configuration shown in the README |
| `API_KEYS` | Comma-separated valid agent API keys |
| `API_KEY_PRIMARY`, `API_KEY_SECONDARY` | Optional alternative key slots supported by the middleware |
| `CLAIMS_MCP_URL` | Companion MCP endpoint; agent default is `http://localhost:5000/mcp` |
| `PO_PLATFORM_BASE_URL` | Workspace base URL used in the advertised FHIR extension URI |
| `HEALTHCARE_AGENT_URL` | Claims service URL advertised in the agent card |
| `GENERAL_AGENT_URL` | General agent's advertised URL |
| `ORCHESTRATOR_URL` | Orchestrator's advertised URL |
| `LOG_FULL_PAYLOAD` | Set `false` to disable full request-body logging |
| `LOG_HOOK_RAW_OBJECTS` | Optional callback debugging; leave disabled for normal use |

The claims agent requires an API key. The general example is configured as public. The agent-card discovery endpoint remains public even when the agent requires a key.

## FHIR request metadata

Prompt Opinion sends patient context with an A2A message. The values below are placeholders, not working credentials:

```json
{
  "jsonrpc": "2.0",
  "id": "demo-request",
  "method": "message/send",
  "params": {
    "message": {
      "messageId": "demo-message",
      "role": "user",
      "parts": [{"kind": "text", "text": "Code this test encounter and cite the evidence."}],
      "metadata": {
        "https://your-workspace.example/schemas/a2a/v1/fhir-context": {
          "fhirUrl": "https://your-test-fhir-server.example/r4",
          "fhirToken": "your-short-lived-test-token",
          "patientId": "your-test-patient-id"
        }
      }
    }
  }
}
```

Send requests to the agent's root endpoint with `Content-Type: application/json` and the configured `X-API-Key`. Align the metadata URI with your workspace. The FHIR hook stores credentials in session state for tool calls rather than adding them to the model instructions.

The companion MCP tools read FHIR context from HTTP headers. Supplying metadata to the agent does not, by itself, prove those headers are forwarded to MCP. Verify the integration when using the MCP server's patient-age checks; without patient context, those checks can be skipped.

## Running all agents

```bash
python -m pip install -r requirements-dev.txt
honcho start
```

The `Procfile` starts claims/healthcare on 8001, general on 8002, and the orchestrator on 8003. Install the main requirements first.

For Docker, create `.env` before starting:

```bash
docker compose up --build
```

The companion MCP/Chroma services are separate dependencies. Inside a container, `localhost` refers to that container: set `CLAIMS_MCP_URL` to an address reachable from the agent container. Stop the agents with `docker compose down`. Run either the local servers or Compose to avoid port conflicts.

## Running evaluations

The evaluation scripts call live model/FHIR services. They are not an offline unit-test suite. Their case patient IDs must exist in your authorized test environment.

Add these settings to `.env`:

```dotenv
EVAL_API_KEY=your-local-agent-key
EVAL_FHIR_URL=https://your-test-fhir-server.example/r4
EVAL_FHIR_TOKEN=your-short-lived-test-token
```

`HEALTHCARE_AGENT_URL` selects the agent endpoint. For supported token-refresh configurations, inspect `eval/runner.py` for `EVAL_FHIR_TOKEN_URL`, `EVAL_FHIR_REFRESH_TOKEN`, and client credential variables. The refresh path imports `requests`, so install it if needed:

```bash
python -m pip install requests
```

From the repository root:

```bash
python eval/run_evals.py --case tamera_preventive_v1 --verbose
python eval/run_evals.py --output eval/local-results.json
python eval/chaos_run.py --iterations 5 --sleep 5 --output eval/local-stability.json
```

The scorer compares parsed outputs with the case definitions. Inspect precision, recall, F1, modifier accuracy, prohibited-code violations, latency, and parsing/infrastructure failures together. Changing the prompt, model, rules, FHIR data, or case suite changes what a result measures. Earlier four-case reports and later six-case submissions are not interchangeable.

`refresh_token.sh` read the token from an `EVAL_CAPTURE` line that the agent used to print to its log. The agent no longer logs tokens, so the script no longer finds one; use the capture file below instead. The FHIR middleware smoke script is at `scripts/test_fhir_hook.sh`.

## Getting a FHIR token for evaluations

`eval/runner.py` resolves the token in this order:

| Option | Variables | What you need from Prompt Opinion |
|---|---|---|
| Refresh-token grant | `EVAL_FHIR_TOKEN_URL`, `EVAL_FHIR_REFRESH_TOKEN`, optionally `EVAL_FHIR_CLIENT_ID`, `EVAL_FHIR_CLIENT_SECRET` | A refresh token issued to an OAuth client you control. The token Prompt Opinion sends to agents comes without one. |
| Client-credentials grant | `EVAL_FHIR_TOKEN_URL`, `EVAL_FHIR_CLIENT_ID`, `EVAL_FHIR_CLIENT_SECRET`, optionally `EVAL_FHIR_SCOPE` | A registered OAuth client ID and secret with FHIR access. The default scope `system/*.read` is not one Prompt Opinion advertises; its FHIR scope is `po_fhir`. |
| Static token | `EVAL_FHIR_TOKEN` | A current access token, captured from a platform call as described below. It lasts about 60 minutes. |

Prompt Opinion's OIDC discovery document (`https://app.promptopinion.ai/.well-known/openid-configuration`) lists the token endpoint `https://app.promptopinion.ai/openid/connect/token` and the `client_credentials` and `refresh_token` grants. Both grant options need an OAuth client registered for you, so check with Prompt Opinion before relying on them. `requests` must be installed for either refresh path.

`EVAL_FHIR_URL` is the workspace FHIR base, `https://app.promptopinion.ai/api/workspaces/<workspace-id>/fhir`. The agent logs the exact value as `FHIR_URL_FOUND value=...` whenever the platform calls it.

### Capturing the token from a platform call

Set `CAPTURE_FHIR_TOKEN_FILE` to an absolute path outside this repository and outside any git work tree. On each request that passes the API key check, the agent writes the request's `fhirToken` to that file. The file is created with mode 600, replaced atomically, and never logged. Unsafe paths are refused with a `fhir_token_capture_skipped` warning. Capture is off when the variable is unset.

1. Create a private directory outside any repository. On macOS, `$TMPDIR` is per-user and private:

   ```bash
   mkdir -p "$TMPDIR/claims-agent" && chmod 700 "$TMPDIR/claims-agent"
   ```

2. Start the rules MCP server, then start the claims agent with capture on:

   ```bash
   CAPTURE_FHIR_TOKEN_FILE="$TMPDIR/claims-agent/fhir_token" \
     python -m uvicorn healthcare_agent.app:a2a_app --host 127.0.0.1 --port 8001
   ```

3. In a second terminal, expose it: `ngrok http 8001`. Copy the `https://….ngrok-free.app` forwarding URL.
4. Set `HEALTHCARE_AGENT_URL` to that URL and `PO_PLATFORM_BASE_URL=https://app.promptopinion.ai` in `.env`, then restart the agent from step 2 so the agent card advertises the public URL. Check `https://<ngrok-url>/.well-known/agent-card.json` in a browser.
5. In the Prompt Opinion workspace, add an external A2A agent with the agent-card URL from step 4 and one of the keys in `API_KEYS` as its `X-API-Key`. Grant the FHIR scopes the card requests, including `patient/DocumentReference.rs`.
6. Open one of the evaluation patients (patient IDs are in `eval/cases/*.json`) and send the agent one message, for example "Code this encounter."
7. In the agent log, confirm `security_authorized`, `FHIR_URL_FOUND value=...` (your `EVAL_FHIR_URL`) and `fhir_token_captured path=... mode=600`.
8. Load the token into the shell that will run the evaluation, and check its expiry (prints only the time):

   ```bash
   export EVAL_FHIR_TOKEN="$(cat "$TMPDIR/claims-agent/fhir_token")"
   python -c 'import base64,json,os,datetime;p=os.environ["EVAL_FHIR_TOKEN"].split(".")[1];p+="="*(-len(p)%4);print("expires",datetime.datetime.fromtimestamp(json.loads(base64.urlsafe_b64decode(p))["exp"]))'
   ```

   `eval/runner.py` loads `.env` with `override=True`, so remove any `EVAL_FHIR_TOKEN=` line from `.env`, or the old value replaces the exported one.

9. Run the evaluation from the same shell before the token expires. The runner assumes a static token lasts 60 minutes from when the run starts, so start soon after capturing.

## A2A compatibility

The checked-in app factory includes `AgentCardV1` and `AgentExtensionV1` adapters around the installed SDK types, including `supportedInterfaces`, security-scheme serialization, and extension parameters. A method/role shim normalizes the Prompt Opinion request forms expected by this implementation.

These are implementation-specific compatibility layers. Check the installed SDK and platform behavior before removing them or changing the advertised card. This document does not assert compatibility with every future A2A SDK version.

## Deployment

The repository includes a Dockerfile for managed container hosting such as Google Cloud Run. Choose `AGENT_MODULE` and `PORT` for the service being deployed. Configure Gemini and agent API keys in the host's secret/environment settings, publish the service URL in its agent card, and register that URL with Prompt Opinion.

Validate discovery, authentication, FHIR access, MCP reachability, and a test encounter after deployment. Hosting and model usage depend on your provider account and pricing; no free-tier guarantee is assumed.

## Troubleshooting

- **401 Unauthorized** — Include the `X-API-Key` header in the request.
- **403 Forbidden** — Check that the header value matches a key in the running agent’s `API_KEYS` list. Restart the agent after changing that list.
- **FHIR context missing:** use the configured platform or supply FHIR metadata in the A2A request. A patient ID alone does not grant access.
- **MCP connection fails:** confirm the companion server is running and its port matches `CLAIMS_MCP_URL`.
- **No payer citations:** start Chroma and ingest the relevant policy documents in the companion repository.
- **Rate limits or expired tokens:** reduce evaluation frequency and refresh your authorized test credentials.
