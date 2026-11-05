#!/usr/bin/env python3
"""
Server 30 Unified Multiplexing Port Router (route.py)
=====================================================
Allows multiple services on Server 30:
  - PostgreSQL 16 (port 5432)
  - Valkey / Redis (port 6379)
  - Milvus Standalone (port 19530)
  - LiteLLM Proxy (port 4000)
  - vLLM Embeddings (port 8001, nomic-embed-text-v1.5)
to be securely and seamlessly accessed over a SINGLE exposed firewall port
(port 8000) from Server 103 and external clients.

Protocol & Subpath Routing:
- PostgreSQL (5432): Sniffs SSLRequest, StartupMessage (v3.0), and CancelRequest packets.
- Valkey/Redis (6379): Sniffs RESP arrays ('*') and inline commands (PING, AUTH, etc.).
- Milvus gRPC (19530): Sniffs connection preface ('PRI * HTTP/2.0').
- Milvus REST: /milvus, /v2/vectordb (rewrites and forwards to port 19530).
- vLLM Embeddings (8001): /v1/embeddings, /embeddings, /vllm/*, /embedding/*, /tokenize,
  or header 'X-Target: vllm' / 'X-Target: embedding' (forwards to nomic-embed-text-v1.5 on port 8001).
- LiteLLM Proxy (4000): /litellm/*, /v1/chat/completions, /v1/models, default HTTP.
- Self-Health Check: GET /health, /healthz, /router/status returns diagnostic JSON.

Zero external dependencies: runs with standard Python 3.8+ asyncio.
"""

import asyncio
import os
import re
import sys
import time
import socket
import json
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("route_proxy")

# ── Configuration (override with environment variables if needed) ────────────
ROUTER_HOST = os.getenv("ROUTER_HOST", "0.0.0.0")
ROUTER_PORT = int(os.getenv("ROUTER_PORT", "8000"))

# Upstream Targets on Server 30
POSTGRES_TARGET_HOST = os.getenv("TARGET_POSTGRES_HOST", "127.0.0.1")
POSTGRES_TARGET_PORT = int(os.getenv("TARGET_POSTGRES_PORT", "5432"))

VALKEY_TARGET_HOST = os.getenv("TARGET_VALKEY_HOST", "127.0.0.1")
VALKEY_TARGET_PORT = int(os.getenv("TARGET_VALKEY_PORT", "6379"))

MILVUS_TARGET_HOST = os.getenv("TARGET_MILVUS_HOST", "127.0.0.1")
MILVUS_TARGET_PORT = int(os.getenv("TARGET_MILVUS_PORT", "19530"))

LLM_TARGET_HOST = os.getenv("TARGET_LLM_HOST", "127.0.0.1")
LLM_TARGET_PORT = int(os.getenv("TARGET_LLM_PORT", "4000"))  # LiteLLM proxy

VLLM_TARGET_HOST = os.getenv("TARGET_VLLM_HOST", os.getenv("TARGET_EMBEDDING_HOST", "127.0.0.1"))
VLLM_TARGET_PORT = int(os.getenv("TARGET_VLLM_PORT", os.getenv("TARGET_EMBEDDING_PORT", "8001")))  # vLLM (nomic-embed-text-v1.5)

BUFFER_SIZE = 64 * 1024


def is_postgres(data: bytes) -> bool:
    """Detect PostgreSQL frontend connection startup packets."""
    if len(data) >= 8:
        # SSLRequest: \x00\x00\x00\x08\x04\xd2\x16\x2f (code 80877103)
        if data[:8] == b"\x00\x00\x00\x08\x04\xd2\x16\x2f":
            return True
        # StartupMessage: Protocol version 3.0 (\x00\x03\x00\x00) at bytes 4..8
        if data[4:8] == b"\x00\x03\x00\x00":
            return True
        # CancelRequest: \x00\x00\x00\x10\x04\xd2\x16\x2e (code 80877102)
        if data[:8] == b"\x00\x00\x00\x10\x04\xd2\x16\x2e":
            return True
    return False


def is_valkey_redis(data: bytes) -> bool:
    """Detect RESP protocol or inline Redis/Valkey commands."""
    if data.startswith(b"*"):
        return True
    upper = data.upper()
    inline_cmds = (
        b"PING", b"AUTH", b"COMMAND", b"INFO", b"SELECT",
        b"CLIENT", b"SET", b"GET", b"CONFIG", b"SUBSCRIBE",
    )
    for cmd in inline_cmds:
        if upper.startswith(cmd + b" ") or upper.startswith(cmd + b"\r") or upper.startswith(cmd + b"\n"):
            first_line = data.split(b"\r\n", 1)[0]
            if b" HTTP/" in first_line:
                return False
            return True
    return False


def is_grpc(data: bytes) -> bool:
    """Detect HTTP/2 connection preface used by gRPC (Milvus)."""
    return data.startswith(b"PRI * HTTP/2.0")


def is_http(data: bytes) -> bool:
    """Detect standard HTTP 1.0 / 1.1 request methods."""
    http_methods = (
        b"GET ", b"POST ", b"PUT ", b"DELETE ", b"PATCH ",
        b"HEAD ", b"OPTIONS ", b"CONNECT ", b"TRACE "
    )
    if any(data.startswith(m) for m in http_methods):
        first_line = data.split(b"\r\n", 1)[0]
        if b" HTTP/" in first_line or len(first_line.split(b" ")) >= 2:
            return True
    return False


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    """Bidirectional streaming pipe between two TCP sockets."""
    try:
        while True:
            chunk = await reader.read(BUFFER_SIZE)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


async def handle_router_health(writer: asyncio.StreamWriter):
    """Serve self-diagnostics for router port 8000."""
    status = {
        "status": "active",
        "service": "server30_port8000_multiplexer",
        "timestamp": time.time(),
        "targets": {
            "postgres": f"{POSTGRES_TARGET_HOST}:{POSTGRES_TARGET_PORT}",
            "valkey": f"{VALKEY_TARGET_HOST}:{VALKEY_TARGET_PORT}",
            "milvus": f"{MILVUS_TARGET_HOST}:{MILVUS_TARGET_PORT}",
            "litellm": f"{LLM_TARGET_HOST}:{LLM_TARGET_PORT}",
            "vllm_embedding": f"{VLLM_TARGET_HOST}:{VLLM_TARGET_PORT} (nomic-embed-text-v1.5)",
        }
    }
    body = json.dumps(status, indent=2).encode("utf-8")
    header = (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: " + str(len(body)).encode("utf-8") + b"\r\n"
        b"Connection: close\r\n\r\n"
    )
    writer.write(header + body)
    await writer.drain()
    writer.close()
    await writer.wait_closed()


async def handle_client(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter):
    peer = client_writer.get_extra_info("peername")
    client_addr = f"{peer[0]}:{peer[1]}" if peer else "unknown"

    try:
        # Read the initial header packet
        initial_data = await client_reader.read(BUFFER_SIZE)
        if not initial_data:
            client_writer.close()
            await client_writer.wait_closed()
            return

        target_host = LLM_TARGET_HOST
        target_port = LLM_TARGET_PORT
        protocol_desc = "UNKNOWN"
        forward_data = initial_data

        # 1. PostgreSQL (5432)
        if is_postgres(initial_data):
            target_host = POSTGRES_TARGET_HOST
            target_port = POSTGRES_TARGET_PORT
            protocol_desc = f"POSTGRES -> {target_host}:{target_port}"

        # 2. Milvus gRPC (19530)
        elif is_grpc(initial_data):
            target_host = MILVUS_TARGET_HOST
            target_port = MILVUS_TARGET_PORT
            protocol_desc = f"MILVUS_GRPC -> {target_host}:{target_port}"

        # 3. HTTP Protocol (HTTP/1.x: LiteLLM, vLLM, Milvus REST, health check)
        elif is_http(initial_data):
            # Parse first line
            first_line_end = initial_data.find(b"\r\n")
            if first_line_end != -1:
                first_line = initial_data[:first_line_end].decode("latin1", errors="replace")
                parts = first_line.split(" ")
                method = parts[0] if len(parts) > 0 else ""
                full_path = parts[1] if len(parts) > 1 else "/"
                http_ver = parts[2] if len(parts) > 2 else "HTTP/1.1"
            else:
                method, full_path, http_ver = "UNKNOWN", "/", "HTTP/1.1"

            # Separate path from query string for routing checks
            path = full_path.split("?", 1)[0]
            query_string = ("?" + full_path.split("?", 1)[1]) if "?" in full_path else ""

            # Normalize and strip external base reverse-proxy prefix if present
            # Base URL: https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/
            KNOWN_BASE_PREFIXES = (
                "/datalake/citizen/chatbot-api",
                "/chatbot-api"
            )
            path_lower = path.lower()
            for pfx in KNOWN_BASE_PREFIXES:
                if path_lower == pfx:
                    path = "/"
                    full_path = "/" + query_string
                    rewritten_line = f"{method} {full_path} {http_ver}".encode("latin1")
                    initial_data = rewritten_line + initial_data[first_line_end:]
                    first_line_end = len(rewritten_line)
                    break
                elif path_lower.startswith(pfx + "/"):
                    path = path[len(pfx):]
                    if not path.startswith("/"):
                        path = "/" + path
                    full_path = path + query_string
                    rewritten_line = f"{method} {full_path} {http_ver}".encode("latin1")
                    initial_data = rewritten_line + initial_data[first_line_end:]
                    first_line_end = len(rewritten_line)
                    break

            # Health check on router itself
            if path in ("/router/status", "/router/health", "/healthz") and method == "GET":
                logger.info(f"[{client_addr}] Router self-diagnostic request: {path}")
                await handle_router_health(client_writer)
                return

            # Check for explicit routing header
            target_header_match = re.search(rb"(?i)\r\nx-target:\s*([a-z0-9_-]+)", initial_data)
            explicit_target = target_header_match.group(1).decode("ascii").lower() if target_header_match else None

            # Route by path prefix or header
            # 3a. Milvus REST API
            if explicit_target == "milvus" or path.startswith("/milvus") or path.startswith("/v2/vectordb"):
                target_host = MILVUS_TARGET_HOST
                target_port = MILVUS_TARGET_PORT
                # Rewrite /milvus/xxx -> /xxx if prefixed
                if path.startswith("/milvus/"):
                    new_path = path[7:] + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                elif path == "/milvus":
                    new_path = "/" + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                protocol_desc = f"HTTP_MILVUS ({path}) -> {target_host}:{target_port}"

            # 3b. vLLM nomic-embed-text-v1.5 embedding service (Port 8001)
            elif (
                explicit_target in ("vllm", "embedding", "embeddings", "nomic", "embed")
                or path in ("/v1/embeddings", "/embeddings")
                or path.startswith("/v1/embeddings/")
                or path.startswith("/embeddings/")
                or path.startswith("/tokenize")
                or path.startswith("/detokenize")
                or path.startswith("/vllm")
                or path.startswith("/embedding")
                or path.startswith("/embed/")
            ):
                target_host = VLLM_TARGET_HOST
                target_port = VLLM_TARGET_PORT

                # Subpath rewriting
                if path.startswith("/vllm/"):
                    new_path = path[5:] + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                elif path == "/vllm":
                    new_path = "/" + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                elif path.startswith("/embedding/"):
                    new_path = path[10:] + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                elif path == "/embedding":
                    new_path = "/" + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                elif path.startswith("/embed/"):
                    new_path = path[6:] + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                elif path == "/embeddings":
                    # Rewrite bare /embeddings -> /v1/embeddings
                    new_path = "/v1/embeddings" + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]

                protocol_desc = f"HTTP_VLLM_EMBEDDING ({path}) -> {target_host}:{target_port}"

            # 3c. LiteLLM Proxy (Port 4000)
            elif explicit_target == "litellm" or path.startswith("/litellm"):
                target_host = LLM_TARGET_HOST
                target_port = LLM_TARGET_PORT
                if path.startswith("/litellm/"):
                    new_path = path[8:] + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                elif path == "/litellm":
                    new_path = "/" + query_string
                    rewritten_line = f"{method} {new_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                protocol_desc = f"HTTP_LITELLM ({path}) -> {target_host}:{target_port}"

            # 3d. Default HTTP requests (e.g. /v1/chat/completions, /v1/models -> LiteLLM)
            else:
                target_host = LLM_TARGET_HOST
                target_port = LLM_TARGET_PORT
                protocol_desc = f"HTTP_LITELLM_DEFAULT ({path}) -> {target_host}:{target_port}"

        # 4. Valkey / Redis (6379)
        elif is_valkey_redis(initial_data):
            target_host = VALKEY_TARGET_HOST
            target_port = VALKEY_TARGET_PORT
            protocol_desc = f"VALKEY -> {target_host}:{target_port}"

        else:
            # Fallback to LLM / default target
            target_host = LLM_TARGET_HOST
            target_port = LLM_TARGET_PORT
            protocol_desc = f"FALLBACK -> {target_host}:{target_port}"

        logger.info(f"🔌 [{client_addr}] Protocol identified: {protocol_desc}")

        # Connect to target service
        try:
            target_reader, target_writer = await asyncio.open_connection(target_host, target_port)
        except Exception as conn_err:
            logger.error(f"❌ [{client_addr}] Failed to connect to {target_host}:{target_port} ({protocol_desc}): {conn_err}")
            # If HTTP, return a 502 Bad Gateway
            if is_http(initial_data):
                err_body = json.dumps({"error": f"Bad Gateway: upstream {target_host}:{target_port} unreachable", "details": str(conn_err)}).encode("utf-8")
                err_resp = (
                    b"HTTP/1.1 502 Bad Gateway\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: " + str(len(err_body)).encode("utf-8") + b"\r\n"
                    b"Connection: close\r\n\r\n" + err_body
                )
                client_writer.write(err_resp)
                await client_writer.drain()
            client_writer.close()
            await client_writer.wait_closed()
            return

        # Forward initial buffered data to upstream
        target_writer.write(forward_data)
        await target_writer.drain()

        # Pump bidirectional traffic
        await asyncio.gather(
            pipe(client_reader, target_writer),
            pipe(target_reader, client_writer),
            return_exceptions=True,
        )

    except Exception as exc:
        logger.error(f"⚠️ [{client_addr}] Connection error: {exc}")
    finally:
        try:
            client_writer.close()
            await client_writer.wait_closed()
        except Exception:
            pass


async def main():
    server = await asyncio.start_server(handle_client, ROUTER_HOST, ROUTER_PORT)
    addrs = ", ".join(str(sock.getsockname()) for sock in server.sockets)
    logger.info("=" * 72)
    logger.info(f"🚀 Server 30 Multiplex Router listening on {addrs}")
    logger.info(f"   Postgres       : {POSTGRES_TARGET_HOST}:{POSTGRES_TARGET_PORT}")
    logger.info(f"   Valkey         : {VALKEY_TARGET_HOST}:{VALKEY_TARGET_PORT}")
    logger.info(f"   Milvus         : {MILVUS_TARGET_HOST}:{MILVUS_TARGET_PORT} (REST & gRPC)")
    logger.info(f"   LiteLLM (Chat) : {LLM_TARGET_HOST}:{LLM_TARGET_PORT}")
    logger.info(f"   vLLM (Embed)   : {VLLM_TARGET_HOST}:{VLLM_TARGET_PORT} (nomic-embed-text-v1.5)")
    logger.info("=" * 72)

    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\n🛑 Router shut down gracefully.")
