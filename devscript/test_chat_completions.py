#!/usr/bin/env python3
"""
test_chat_completions.py

测试 OpenAI 兼容的 chat completions endpoint:
POST {GEMINI_API_BASE_URL}/v1/chat/completions
使用 Authorization: Bearer <GEMINI_API_KEY>
读取 .env（当前目录优先，否则回退到 ~/.gemini/.env）
禁用环境代理；遇 429 自动退避重试；日志写入 chat_completions_log.jsonl
"""

import os, sys, json, time, re
from pathlib import Path

try:
    import requests
except Exception:
    print("请先安装 requests：pip install requests")
    sys.exit(1)

LOGFILE = "chat_completions_log.jsonl"

def read_env_file(path):
    data={}
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                s=line.strip()
                if not s or s.startswith('#'): continue
                if '=' not in s: continue
                k,v = s.split('=',1)
                data[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return data

def load_env():
    here = Path(__file__).resolve().parent
    env1 = here / '.env'
    if env1.exists():
        print(f"Loading .env from {env1}")
        return read_env_file(env1)
    home_env = Path.home() / '.gemini' / '.env'
    if home_env.exists():
        print(f"Loading .env from {home_env}")
        return read_env_file(home_env)
    print("No .env found in script dir or ~/.gemini/.env")
    return {}

def disable_env_proxies():
    for k in ['HTTP_PROXY','http_proxy','HTTPS_PROXY','https_proxy','ALL_PROXY','all_proxy','NO_PROXY','no_proxy']:
        os.environ.pop(k, None)

def dump_log(entry):
    with open(LOGFILE, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')

def parse_retry_after(resp):
    # Try header first
    ra = None
    if 'retry-after' in resp.headers:
        try:
            ra = float(resp.headers.get('retry-after'))
            return ra
        except Exception:
            # could be HTTP-date; ignore
            ra = None
    # Try parse body for "Please retry in Xs"
    try:
        j = resp.json()
        msg = j.get('error', {}).get('message', '') or j.get('message','')
        m = re.search(r'Please retry in\s*([0-9]+(?:\.[0-9]+)?)s', msg)
        if m:
            return float(m.group(1))
        # also try generic digits
        m2 = re.search(r'(\d+)\s*seconds', msg)
        if m2:
            return float(m2.group(1))
    except Exception:
        pass
    return None

def main():
    env = load_env()
    GEMINI_API_KEY = env.get('GEMINI_API_KEY') or os.environ.get('GEMINI_API_KEY')
    BASE = env.get('GEMINI_API_BASE_URL') or os.environ.get('GEMINI_API_BASE_URL')
    MODEL = env.get('MODEL_NAME') or os.environ.get('MODEL_NAME') or 'gemini-2.5-flash'
    PROMPT = env.get('TEST_PROMPT') or "Say hello in one sentence."

    if not GEMINI_API_KEY or not BASE:
        print("ERROR: 请在 .env 或系统环境中设置 GEMINI_API_KEY 与 GEMINI_API_BASE_URL")
        sys.exit(2)

    disable_env_proxies()
    session = requests.Session()
    session.trust_env = False

    url = BASE.rstrip('/') + "/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GEMINI_API_KEY}",
        "Content-Type": "application/json"
    }

    # OpenAI chat-completions payload (messages style)
    payload = {
        "model": MODEL,
        "messages": [
            {"role":"system", "content":"You are a helpful assistant."},
            {"role":"user", "content": PROMPT}
        ],
        # 可选参数
        "temperature": 0.2,
        "max_tokens": 200
    }

    max_retries = 6
    attempt = 0
    backoff = 1.0

    while attempt < max_retries:
        attempt += 1
        print("="*60)
        print(f"Attempt {attempt} -> POST {url}")
        print("Using model:", MODEL)
        print("Headers: Authorization: Bearer <REDACTED>")
        print("Payload preview:", json.dumps(payload, ensure_ascii=False)[:400])
        try:
            r = session.post(url, headers=headers, json=payload, timeout=25)
        except requests.RequestException as e:
            print("Request exception:", e)
            dump_log({"attempt":attempt,"url":url,"error":str(e)})
            # 连接/证书/网络问题可退避重试
            if attempt < max_retries:
                wait = min(backoff, 60.0)
                print(f"Network error, retrying after {wait:.1f}s ...")
                time.sleep(wait)
                backoff *= 2
                continue
            else:
                print("Reached max retries on network errors.")
                break

        info = {
            "attempt": attempt,
            "url": url,
            "status_code": r.status_code,
            "request_payload": payload,
            "response_headers": dict(r.headers),
            "response_text": r.text[:8000]  # 仅存部分，避免日志爆炸
        }
        dump_log(info)

        print("Status:", r.status_code)
        # 打印部分 headers
        for k,v in list(r.headers.items())[:10]:
            print(" ", k, ":", v)
        # 打印部分 body
        body_preview = r.text[:2000]
        if len(r.text) > 2000:
            body_preview += "\n...[truncated]"
        print("Body:", body_preview)

        # 成功
        if 200 <= r.status_code < 300:
            print("=> 200: Success. Check log for full response.")
            return

        # 401: 授权问题 -> 停止并提示
        if r.status_code == 401:
            print("401 Unauthorized: 确认 Authorization: Bearer <key> 是否为网关认可的 token（非 x-api-key）。")
            print("如仍有问题，请联系网关管理员或确认 key 类型/权限。")
            return

        # 429: 配额/限流 -> 退避重试
        if r.status_code == 429:
            ra = parse_retry_after(r)
            wait = ra if ra is not None else min(backoff, 60.0)
            print(f"429 Too Many Requests. Waiting {wait:.1f}s before retry...")
            time.sleep(wait)
            backoff = min(backoff * 2, 60.0)
            continue

        # 503: 后端不可用或模型未部署 -> 停止或继续其他尝试（此处停止并建议联系管理员）
        if r.status_code == 503:
            print("503 Service Unavailable: 可能模型未在后台分发/不可用。请联系网关管理员检查模型部署/分组。")
            return

        # 400/422: 请求格式/内容问题 -> 打印并退出（可按需微调 payload）
        if 400 <= r.status_code < 500:
            print("Client error (4xx). 请检查请求格式或参考网关文档以确认期望的 request schema。")
            return

        # 5xx 其余 -> 退避再试
        if 500 <= r.status_code < 600:
            wait = min(backoff, 60.0)
            print(f"Server error ({r.status_code}), waiting {wait:.1f}s then retry...")
            time.sleep(wait)
            backoff = min(backoff * 2, 60.0)
            continue

    print("All attempts exhausted. 查看", LOGFILE if False else "chat_completions_log.jsonl", "获取完整记录。")

if __name__ == '__main__':
    main()
