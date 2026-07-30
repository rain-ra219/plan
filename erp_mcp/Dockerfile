FROM python:3.13-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1

COPY erp_mcp ./erp_mcp

EXPOSE 8001

CMD ["python", "-m", "erp_mcp.server"]
