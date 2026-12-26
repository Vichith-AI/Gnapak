# Gnapak — Local Development Guide

## Running Locally
1. Ensure PostgreSQL (with `pgvector`) and Redis are running on `127.0.0.1:5432` and `127.0.0.1:6379`.
2. Activate `.venv` and apply migrations:
   ```powershell
   .\.venv\Scripts\alembic.exe upgrade head
   ```
3. (Optional) Seed the Vichith workspace and sample corpus:
   ```powershell
   .\.venv\Scripts\python.exe -m infrastructure.scripts.seed_vichith
   ```
4. Start services in separate terminals:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 --reload
   .\.venv\Scripts\python.exe -m uvicorn apps.mcp.server:app --host 0.0.0.0 --port 8001 --reload
   .\.venv\Scripts\python.exe -m apps.workers.run --queues ingestion extraction consolidation
   cd apps\web; npm run dev
   ```
5. Run the full test & evaluation suite:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
