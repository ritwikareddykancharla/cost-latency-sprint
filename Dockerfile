FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY bench ./bench
COPY ui ./ui
COPY doc ./doc

RUN uv sync --no-dev

EXPOSE 8000

CMD ["uv", "run", "cost-sprint", "serve", "--host", "0.0.0.0", "--port", "8000"]
