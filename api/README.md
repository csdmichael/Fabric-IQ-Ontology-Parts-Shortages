# Fabric IQ API

## Local Run
```bash
python -m pip install -r api/requirements.txt
uvicorn api.main:app --host 0.0.0.0 --port 8080
```

## Endpoints
- `GET /health`
- `GET /data-agents/prompts`
- `POST /agents/chat`

## Swagger / OpenAPI
- Swagger UI: `/docs`
- ReDoc: `/redoc`
- OpenAPI JSON: `/openapi.json`
