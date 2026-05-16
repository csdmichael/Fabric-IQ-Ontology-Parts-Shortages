# Fabric IQ API

## Local Run
```bash
python -m pip install -r api/requirements.txt
uvicorn api.main:app --host 0.0.0.0 --port 8080
```

## Endpoints
- `GET /health`
- `GET /data-agents/prompts`
- `GET /shortages/signals`
- `POST /shortages/feedback`
- `GET /shortages/feedback`
- `GET /lakehouse/query?topic=<topic>&partNumber=<optional>`
- `POST /agents/chat`

## Runtime Wiring Notes
- `POST /agents/chat` now attempts live Azure AI Foundry chat completion invocation.
- Request can provide `projectEndpoint`, `modelDeployment`, and `authMode`.
- Environment fallback variables:
	- `FOUNDRY_PROJECT_ENDPOINT`
	- `FOUNDRY_MODEL_DEPLOYMENT`
	- `AZURE_FOUNDRY_API_KEY` (when `authMode` is not `managed-identity`)
- For `managed-identity` mode, the API requests a token from the Azure Instance Metadata endpoint and sends a Bearer token to Foundry.

## Swagger / OpenAPI
- Swagger UI: `/docs`
- ReDoc: `/redoc`
- OpenAPI JSON: `/openapi.json`
