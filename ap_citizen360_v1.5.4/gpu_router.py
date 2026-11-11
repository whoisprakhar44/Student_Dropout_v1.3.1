#!/usr/bin/env python3
"""
GPU Router (gpu_router.py)
===========================
High-Performance TCP & HTTP Multiplexing Gateway & Reverse-Proxy Bridge.

Deployed on the Jump Server (or Bastion) to bridge external requests
from https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/ (port 8001)
to the GPU Server route multiplexer (port 8000).

Key Capabilities:
  1. Automatic Base URL & Path Validation:
     Normalizes and strips incoming base path prefixes like
     '/DataLake/Citizen/Chatbot-api' (case-insensitive) so that downstream
     subpaths (/v1/embeddings, /v1/chat/completions, /router/health, /milvus)
     are perfectly validated and forwarded.
  2. Protocol Transparent Pass-Through:
     - HTTP REST/APIs (vLLM, LiteLLM, Milvus REST)
     - Valkey / Redis RESP commands (port 6379)
     - PostgreSQL TCP streams (port 5432)
     - Milvus gRPC HTTP/2 streams (port 19530)
  3. Diagnostic Self-Health Endpoint:
     - GET /router/health or /gpu-router/status
  4. Zero External Dependencies:
     Built entirely on Python 3.8+ asyncio standard library.

Usage:
  python3 gpu_router.py --listen-port 8001 --gpu-host 10.96.172.30 --gpu-port 8000
"""

import asyncio
import os
import re
import sys
import time
import json
import logging
import argparse
from typing import Tuple

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("gpu_router")

# Default Configuration
DEFAULT_LISTEN_HOST = os.getenv("ROUTER_LISTEN_HOST", "0.0.0.0")
DEFAULT_LISTEN_PORT = int(os.getenv("ROUTER_LISTEN_PORT", os.getenv("PORT", "8001")))
DEFAULT_GPU_HOST = os.getenv("GPU_HOST", "127.0.0.1")
DEFAULT_GPU_PORT = int(os.getenv("GPU_PORT", "8000"))
DEFAULT_BASE_PREFIX = os.getenv("BASE_PREFIX", "/DataLake/Citizen/Chatbot-api")

BUFFER_SIZE = 64 * 1024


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


def normalize_and_strip_prefix(
    full_path: str,
    prefixes: Tuple[str, ...]
) -> Tuple[str, str, str, bool]:
    """
    Strips matching reverse proxy base path (case-insensitive).
    Returns (cleaned_full_path, cleaned_path, query_string, was_stripped).
    """
    path = full_path.split("?", 1)[0]
    qs = ("?" + full_path.split("?", 1)[1]) if "?" in full_path else ""

    path_lower = path.lower()
    for pfx in prefixes:
        pfx_norm = pfx.rstrip("/").lower()
        if not pfx_norm:
            continue

        if path_lower == pfx_norm:
            cleaned_path = "/"
            return cleaned_path + qs, cleaned_path, qs, True

        if path_lower.startswith(pfx_norm + "/"):
            cleaned_path = path[len(pfx_norm):]
            if not cleaned_path.startswith("/"):
                cleaned_path = "/" + cleaned_path
            return cleaned_path + qs, cleaned_path, qs, True

    return full_path, path, qs, False


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    """Bidirectional streaming pipe between two TCP streams."""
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


async def check_upstream_health(host: str, port: int, timeout: float = 1.0) -> bool:
    """Quick check if upstream GPU router is reachable."""
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        w.close()
        await w.wait_closed()
        return True
    except Exception:
        return False


async def serve_health_response(
    writer: asyncio.StreamWriter,
    listen_host: str,
    listen_port: int,
    gpu_host: str,
    gpu_port: int,
    base_prefix: str
):
    """Serve self-diagnostic JSON for gpu_router."""
    upstream_alive = await check_upstream_health(gpu_host, gpu_port)
    payload = {
        "status": "active" if upstream_alive else "degraded",
        "service": "gpu_router",
        "listen": f"{listen_host}:{listen_port}",
        "upstream_gpu_server": f"{gpu_host}:{gpu_port}",
        "upstream_status": "reachable" if upstream_alive else "unreachable",
        "configured_base_url": f"https://uat-data.ap.gov.in{base_prefix}/",
        "supported_targets": {
            "embeddings": f"{base_prefix}/v1/embeddings (nomic-embed-text-v1.5)",
            "chat": f"{base_prefix}/v1/chat/completions (LiteLLM)",
            "models": f"{base_prefix}/v1/models",
            "milvus_rest": f"{base_prefix}/milvus/",
            "router_health": f"{base_prefix}/router/health"
        },
        "timestamp": time.time()
    }
    body = json.dumps(payload, indent=2).encode("utf-8")
    status_line = b"HTTP/1.1 200 OK" if upstream_alive else b"HTTP/1.1 502 Bad Gateway"
    header = (
        status_line + b"\r\n"
        b"Content-Type: application/json\r\n"
        b"Content-Length: " + str(len(body)).encode("utf-8") + b"\r\n"
        b"Connection: close\r\n\r\n"
    )
    writer.write(header + body)
    await writer.drain()
    writer.close()
    await writer.wait_closed()


class GPURouter:
    def __init__(
        self,
        listen_host: str,
        listen_port: int,
        gpu_host: str,
        gpu_port: int,
        base_prefix: str
    ):
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.gpu_host = gpu_host
        self.gpu_port = gpu_port
        self.base_prefix = base_prefix

        # Known prefixes to strip/normalize
        self.prefixes = (
            base_prefix,
            "/DataLake/Citizen/Chatbot-api",
            "/datalake/citizen/chatbot-api",
            "/Chatbot-api",
            "/chatbot-api"
        )

    async def handle_connection(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter
    ):
        peer = client_writer.get_extra_info("peername")
        client_addr = f"{peer[0]}:{peer[1]}" if peer else "unknown"

        try:
            initial_data = await client_reader.read(BUFFER_SIZE)
            if not initial_data:
                client_writer.close()
                await client_writer.wait_closed()
                return

            forward_data = initial_data

            # Check if this is an HTTP request
            if is_http(initial_data):
                first_line_end = initial_data.find(b"\r\n")
                if first_line_end != -1:
                    first_line = initial_data[:first_line_end].decode("latin1", errors="replace")
                    parts = first_line.split(" ")
                    method = parts[0] if len(parts) > 0 else "GET"
                    full_path = parts[1] if len(parts) > 1 else "/"
                    http_ver = parts[2] if len(parts) > 2 else "HTTP/1.1"
                else:
                    method, full_path, http_ver = "GET", "/", "HTTP/1.1"

                # Normalize and strip external base prefix
                clean_full_path, clean_path, qs, was_stripped = normalize_and_strip_prefix(
                    full_path, self.prefixes
                )

                # Diagnostic / health check handled locally if requested
                if clean_path in ("/gpu-router/status", "/gpu-router/health"):
                    logger.info(f"[{client_addr}] GPU Router self-health requested: {full_path}")
                    await serve_health_response(
                        client_writer,
                        self.listen_host,
                        self.listen_port,
                        self.gpu_host,
                        self.gpu_port,
                        self.base_prefix
                    )
                    return

                # Rewrite request line if prefix was present
                if was_stripped:
                    rewritten_line = f"{method} {clean_full_path} {http_ver}".encode("latin1")
                    forward_data = rewritten_line + initial_data[first_line_end:]
                    logger.info(
                        f"🔀 [{client_addr}] HTTP {method} {full_path} -> Rewritten: {clean_full_path} -> Forwarding to {self.gpu_host}:{self.gpu_port}"
                    )
                else:
                    logger.info(
                        f"➡️  [{client_addr}] HTTP {method} {full_path} -> Forwarding to {self.gpu_host}:{self.gpu_port}"
                    )

            else:
                # Raw TCP protocol (PostgreSQL, Valkey, gRPC)
                logger.info(f"🔌 [{client_addr}] Raw TCP stream -> Forwarding to {self.gpu_host}:{self.gpu_port}")

            # Connect to GPU server upstream
            try:
                gpu_reader, gpu_writer = await asyncio.open_connection(self.gpu_host, self.gpu_port)
            except Exception as conn_err:
                logger.error(f"❌ [{client_addr}] Upstream connection to {self.gpu_host}:{self.gpu_port} failed: {conn_err}")
                if is_http(initial_data):
                    err_payload = json.dumps({
                        "error": "Bad Gateway",
                        "message": f"GPU server {self.gpu_host}:{self.gpu_port} is unreachable from jump server.",
                        "details": str(conn_err)
                    }).encode("utf-8")
                    err_resp = (
                        b"HTTP/1.1 502 Bad Gateway\r\n"
                        b"Content-Type: application/json\r\n"
                        b"Content-Length: " + str(len(err_payload)).encode("utf-8") + b"\r\n"
                        b"Connection: close\r\n\r\n" + err_payload
                    )
                    client_writer.write(err_resp)
                    await client_writer.drain()
                client_writer.close()
                await client_writer.wait_closed()
                return

            # Send initial packet
            gpu_writer.write(forward_data)
            await gpu_writer.drain()

            # Bidirectional pipe
            await asyncio.gather(
                pipe(client_reader, gpu_writer),
                pipe(gpu_reader, client_writer),
                return_exceptions=True
            )

        except Exception as exc:
            logger.error(f"⚠️ [{client_addr}] Error during proxy handling: {exc}")
        finally:
            try:
                client_writer.close()
                await client_writer.wait_closed()
            except Exception:
                pass

    async def start(self):
        server = await asyncio.start_server(
            self.handle_connection,
            self.listen_host,
            self.listen_port
        )
        addrs = ", ".join(str(sock.getsockname()) for sock in server.sockets)
        logger.info("=" * 76)
        logger.info(f"🚀 GPU Router listening on {addrs}")
        logger.info(f"   Target GPU Server  : {self.gpu_host}:{self.gpu_port}")
        logger.info(f"   Base Prefix Stripped: '{self.base_prefix}'")
        logger.info(f"   External Base URL   : https://uat-data.ap.gov.in{self.base_prefix}/")
        logger.info("=" * 76)

        async with server:
            await server.serve_forever()


def parse_args():
    parser = argparse.ArgumentParser(description="GPU Router & Path Normalizing Gateway")
    parser.add_argument(
        "--listen-host",
        default=DEFAULT_LISTEN_HOST,
        help=f"Host interface to bind (default: {DEFAULT_LISTEN_HOST})"
    )
    parser.add_argument(
        "--listen-port",
        type=int,
        default=DEFAULT_LISTEN_PORT,
        help=f"Port to listen on (default: {DEFAULT_LISTEN_PORT})"
    )
    parser.add_argument(
        "--gpu-host",
        default=DEFAULT_GPU_HOST,
        help=f"GPU server IP address (default: {DEFAULT_GPU_HOST})"
    )
    parser.add_argument(
        "--gpu-port",
        type=int,
        default=DEFAULT_GPU_PORT,
        help=f"GPU server router port (default: {DEFAULT_GPU_PORT})"
    )
    parser.add_argument(
        "--prefix",
        default=DEFAULT_BASE_PREFIX,
        help=f"Base URL path prefix to normalize and strip (default: {DEFAULT_BASE_PREFIX})"
    )
    return parser.parse_args()


def main():
    args = parse_args()
    router = GPURouter(
        listen_host=args.listen_host,
        listen_port=args.listen_port,
        gpu_host=args.gpu_host,
        gpu_port=args.gpu_port,
        base_prefix=args.prefix
    )
    try:
        asyncio.run(router.start())
    except KeyboardInterrupt:
        logger.info("\n🛑 GPU Router shut down gracefully.")


if __name__ == "__main__":
    main()

