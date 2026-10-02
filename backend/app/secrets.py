"""Resolve explicit env: references without writing resolved values to SQLite."""
import os
import re


def resolve_secret(value: str) -> str:
    value = str(value or "").strip()
    if not value.startswith("env:"):
        return value
    name = value[4:]
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError("密钥环境变量引用格式无效，应为 env:VARIABLE_NAME")
    secret = os.getenv(name, "").strip()
    if not secret:
        raise ValueError(f"缺少密钥环境变量：{name}")
    return secret
