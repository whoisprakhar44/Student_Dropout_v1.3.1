# GPU Router & External Access Guide
**AP Citizen 360 NL2SQL Intelligence Platform**

---

## 1. Architecture Overview

This deployment enables external access to GPU Server AI & database services through a Jump Server without exposing private internal IPs or multiple firewall ports.

```
┌────────────────────────┐
│  Personal Computer /   │
│  External Client / IDE │
└───────────┬────────────┘
            │  HTTPS Requests
            │  Base URL: https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/
            ▼
┌────────────────────────────────────────────────────────┐
│  Government Reverse Proxy / Gateway                    │
│  (Forwards traffic to Jump Server Port 8001)           │
└───────────┬────────────────────────────────────────────┘
            │
            ▼
┌────────────────────────────────────────────────────────┐
│  Jump Server (Port 8001)                               │
│  Script: `gpu_router.py`                               │
│  - Strips '/DataLake/Citizen/Chatbot-api' prefix       │
│  - Normalizes subpaths (/v1/embeddings, /v1/chat, ...) │
│  - Multiplexes TCP streams                             │
└───────────┬────────────────────────────────────────────┘
            │  Internal Network (TCP Port 8000)
            ▼
┌────────────────────────────────────────────────────────┐
│  GPU Server (Port 8000)                                │
│  Script: `route.py` (Unified Multiplexer)              │
├────────────────────────────────────────────────────────┤
│  Routes automatically by protocol and subpath to:     │
│  ├── vLLM nomic-embed-text-v1.5   ──> Port 8001        │
│  ├── LiteLLM Chat Proxy           ──> Port 4000        │
│  ├── Milvus Standalone (REST/gRPC)──> Port 19530       │
│  ├── Valkey / Redis Cache         ──> Port 6379        │
│  └── PostgreSQL 16                ──> Port 5432        │
└────────────────────────────────────────────────────────┘
```

---

## 2. Deploying `gpu_router.py` on the Jump Server

Copy `gpu_router.py` to your Jump Server (no extra pip dependencies required; runs on standard Python 3.8+).

### Quick Start (Foreground)
```bash
python3 gpu_router.py --listen-port 8001 --gpu-host <GPU_SERVER_IP> --gpu-port 8000
```
*(Replace `<GPU_SERVER_IP>` with the internal IP of your GPU server, e.g. `10.96.172.30`)*

### Production Mode (Run in Background with `nohup`)
```bash
nohup python3 gpu_router.py \
  --listen-port 8001 \
  --gpu-host <GPU_SERVER_IP> \
  --gpu-port 8000 \
  --prefix /DataLake/Citizen/Chatbot-api \
  > gpu_router.log 2>&1 &
```

To verify it is running on the Jump Server:
```bash
ps aux | grep gpu_router.py
curl http://127.0.0.1:8001/gpu-router/status
```

### Systemd Service (Optional for Permanent Autostart on Linux)
Create `/etc/systemd/system/gpu-router.service`:
```ini
[Unit]
Description=GPU Router Gateway on Jump Server
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/ap_citizen360
ExecStart=/usr/bin/python3 /opt/ap_citizen360/gpu_router.py --listen-port 8001 --gpu-host 10.96.172.30 --gpu-port 8000 --prefix /DataLake/Citizen/Chatbot-api
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```
Enable and start:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now gpu-router
sudo systemctl status gpu-router
```

---

## 3. Endpoints & Path Mapping Table

The base URL configured for port 8001 is:
```
https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/
```

`gpu_router.py` inspects every incoming request, validates the prefix, strips `/DataLake/Citizen/Chatbot-api`, and routes it directly to the corresponding service on the GPU server:

| Target Service | Public External URL | Internal GPU Service |
|---|---|---|
| **Router Health Check** | `https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/router/health` | `route.py` port 8000 |
| **GPU Router Gateway Status** | `https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/gpu-router/status` | `gpu_router.py` port 8001 |
| **vLLM Embeddings** | `https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/v1/embeddings` | `vLLM` port 8001 (`nomic-embed-text-v1.5`) |
| **vLLM Tokenizer** | `https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/tokenize` | `vLLM` port 8001 |
| **LiteLLM Chat Completions**| `https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/v1/chat/completions` | `LiteLLM` port 4000 |
| **Available Models** | `https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/v1/models` | `LiteLLM` port 4000 |
| **Milvus REST API** | `https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/milvus/v2/vectordb/collections/list` | `Milvus` port 19530 |

---

## 4. How to Test from your Personal Computer

Open Terminal, PowerShell, or Git Bash on your personal computer:

### 1. Test Router Connectivity & Target Health
```bash
curl -k https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/router/health
```
**Expected Output:**
```json
{
  "status": "active",
  "service": "server30_port8000_multiplexer",
  "targets": {
    "postgres": "127.0.0.1:5432",
    "valkey": "127.0.0.1:6379",
    "milvus": "127.0.0.1:19530",
    "litellm": "127.0.0.1:4000",
    "vllm_embedding": "127.0.0.1:8001 (nomic-embed-text-v1.5)"
  }
}
```

### 2. Test vLLM Text Embedding Generation
```bash
curl -k -X POST https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/v1/embeddings \
  -H "Content-Type: application/json" \
  -d '{
    "model": "nomic-embed-text-v1.5",
    "input": ["Students with low attendance in Guntur district"]
  }'
```
**Expected Output:**
Returns OpenAI-compatible embeddings JSON with float vector dimensions (768-dim).

### 3. Test LiteLLM Chat Completions
```bash
curl -k -X POST https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-3.5-turbo",
    "messages": [{"role": "user", "content": "ping"}]
  }'
```

---

## 5. Configuring Local `.env` for Development & Debugging

To run and debug the backend directly on your personal computer using the remote GPU models and cache:

In your local `.env`:
```env
# 1. Embedding Model via Remote GPU Router
EMBEDDING_PROVIDER=vllm
VLLM_BASE_URL=https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api
VLLM_EMBEDDING_MODEL=nomic-embed-text-v1.5

# 2. LLM Chat Backend via Remote GPU Router
OLLAMA_BASE_URL=https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api
CHAT_MODEL=qwen2.5:14b-instruct-q4_K_M

# 3. Vector Database (Milvus via Remote GPU Router)
MILVUS_URI=https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api/milvus

# 4. In case of SSL verification error in corporate intranet:
# Set REQUESTS_CA_BUNDLE or disable in python requests if needed:
# CURL_CA_BUNDLE=""
```

---

## 6. Python Debugging Script (Run on Personal PC)

Run this quick test script on your personal computer to verify all GPU services:

```python
import requests
import json

BASE_URL = "https://uat-data.ap.gov.in/DataLake/Citizen/Chatbot-api"

# Disable insecure request warning if corporate self-signed cert is used
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

def test_health():
    print("1. Testing Health...")
    r = requests.get(f"{BASE_URL}/router/health", verify=False, timeout=5)
    print("   Status Code:", r.status_code)
    print("   Response:", r.json())

def test_embeddings():
    print("\n2. Testing vLLM Embeddings (nomic-embed-text-v1.5)...")
    payload = {
        "model": "nomic-embed-text-v1.5",
        "input": ["Testing GPU router embedding call from personal PC"]
    }
    r = requests.post(f"{BASE_URL}/v1/embeddings", json=payload, verify=False, timeout=10)
    print("   Status Code:", r.status_code)
    data = r.json()
    if "data" in data and len(data["data"]) > 0:
        emb = data["data"][0]["embedding"]
        print(f"   Success! Vector length: {len(emb)}, Sample: {emb[:3]}...")
    else:
        print("   Error:", data)

def test_chat():
    print("\n3. Testing LiteLLM Chat...")
    payload = {
        "model": "gpt-3.5-turbo",
        "messages": [{"role": "user", "content": "Respond with 'GPU Router Operational!'"}]
    }
    r = requests.post(f"{BASE_URL}/v1/chat/completions", json=payload, verify=False, timeout=10)
    print("   Status Code:", r.status_code)
    print("   Response:", r.json().get("choices", [{}])[0].get("message", {}).get("content"))

if __name__ == "__main__":
    test_health()
    test_embeddings()
    test_chat()
```

---

## 7. Troubleshooting

| Symptom | Cause | Solution |
|---|---|---|
| `502 Bad Gateway` from Jump Server | GPU server port 8000 is not reachable from Jump Server | Verify `route.py` is running on GPU server (`ps aux \| grep route.py`). Test from Jump Server: `curl http://<GPU_IP>:8000/router/health`. |
| `SSL: CERTIFICATE_VERIFY_FAILED` | Personal PC does not trust government corporate intermediate certificate | Use `-k` / `--insecure` with `curl` or set `verify=False` in python `requests`. |
| `404 Not Found` | Request path did not match any routed prefix | Check URL path. Ensure it matches `/v1/embeddings`, `/v1/chat/completions`, or `/router/health`. |
| `Connection refused on port 8001` | `gpu_router.py` process stopped or firewall blocked | Run `ps aux \| grep gpu_router.py` on Jump Server. Ensure port 8001 is permitted in firewall (`sudo ufw allow 8001` or iptables). |

