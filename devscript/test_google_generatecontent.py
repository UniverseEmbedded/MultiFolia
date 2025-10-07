#!/usr/bin/env python3
# test_google_generatecontent.py
# 目的：用 Google API (generateContent) 格式去测试你的 gateway（尝试多种端点/认证方式/记录响应）。
#
# 依赖：requests
#   pip install requests
#
# 使用：把 .env 放在脚本同目录（或 %USERPROFILE%/.gemini/.env），然后运行：
#   python test_google_generatecontent.py

import os, sys, json, time, re
from pathlib import Path

try:
    import requests
except Exception:
    print("请先安装 requests：pip install requests")
    sys.exit(1)

LOGFILE = "google_gen_test_log.jsonl"

def read_env_file(p):
    d = {}
    try:
        with open(p, encoding='utf-8') as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith('#'): continue
                if '=' not in s: continue
                k,v = s.split('=',1)
                d[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return d

def load_env():
    here = Path(__file__).resolve().parent
    e = here / '.env'
    if e.exists():
        print(f"Loading .env from {e}")
        return read_env_file(e)
    home = Path.home() / '.gemini' / '.env'
    if home.exists():
        print(f"Loading .env from {home}")
        return read_env_file(home)
    print("No .env found in script dir or ~/.gemini/.env")
    return {}

def disable_env_proxies():
    for k in ['HTTP_PROXY','http_proxy','HTTPS_PROXY','https_proxy','ALL_PROXY','all_proxy','NO_PROXY','no_proxy']:
        os.environ.pop(k, None)

def dump_log(entry):
    with open(LOGFILE, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')

def parse_retry_after(resp):
    if 'retry-after' in resp.headers:
        try:
            return float(resp.headers.get('retry-after'))
        except:
            pass
    try:
        j = resp.json()
        msg = j.get('error', {}).get('message', '') or j.get('message','')
        m = re.search(r'Please retry in\s*([0-9]+(?:\.[0-9]+)?)s', msg)
        if m:
            return float(m.group(1))
    except:
        pass
    return None

def make_payload(prompt, model):
    # 使用 docs 推荐的 contents->parts->text 结构（示例来自 New API Google Gemini 文档）
    payload = {
        "model": model,
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        # Google-style generationConfig 字段（一些网关会接收）
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 128
        }
    }
    return payload

def try_post(session, url, headers, payload, timeout=25):
    try:
        r = session.post(url, headers=headers, json=payload, timeout=timeout)
        return True, r
    except requests.RequestException as e:
        return False, str(e)

def main():
    env = load_env()
    key = env.get('GEMINI_API_KEY') or os.environ.get('GEMINI_API_KEY')
    base = env.get('GEMINI_API_BASE_URL') or os.environ.get('GEMINI_API_BASE_URL')
    model = env.get('MODEL_NAME') or 'gemini-2.5-flash'
    prompt = env.get('TEST_PROMPT') or "Say hello in one sentence."

    if not key or not base:
        print("请在 .env 或系统环境中设置 GEMINI_API_KEY 和 GEMINI_API_BASE_URL")
        sys.exit(2)

    disable_env_proxies()
    session = requests.Session()
    session.trust_env = False

    # 要尝试的 Google 风格端点变体（按优先级）
    ENDPOINTS = [
        "/v1/models/{model}:generateContent",
        "/v1beta/models/{model}:generateContent",
        "/v1/models/{model}:generateContent?key={key}",
        "/v1beta/models/{model}:generateContent?key={key}",
    ]

    # 认证 header 变体（优先使用 Bearer）
    HEADER_VARIANTS = [
        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        {"x-api-key": key, "Content-Type": "application/json"},
    ]

    payload = make_payload(prompt, model)
    max_total_attempts = 12
    attempt = 0

    for ep in ENDPOINTS:
        url = base.rstrip('/') + ep.format(model=model, key=key)
        for headers in HEADER_VARIANTS:
            # If endpoint already carries ?key=, skip x-api-key variant to avoid duplication
            if '?key=' in url and 'x-api-key' in headers:
                continue

            # Try once, handle 429/503 with limited retries
            local_attempts = 0
            backoff = 1.0
            while local_attempts < 4 and attempt < max_total_attempts:
                attempt += 1
                local_attempts += 1
                print("\n" + "="*80)
                print(f"Attempt #{attempt} -> POST {url}")
                print("Header keys:", list(headers.keys()))
                print("Payload preview:", json.dumps(payload, ensure_ascii=False)[:400])
                ok, res = try_post(session, url, headers, payload)
                if not ok:
                    print("Request exception:", res)
                    dump_log({"url":url,"headers":list(headers.keys()),"payload":payload,"error":str(res)})
                    # 网络错误退避
                    if local_attempts < 4:
                        wait = backoff
                        print(f"Network error, waiting {wait:.1f}s then retry ...")
                        time.sleep(wait)
                        backoff = min(backoff*2, 60)
                        continue
                    else:
                        break

                r = res
                log_entry = {
                    "timestamp": time.time(),
                    "url": url,
                    "status_code": r.status_code,
                    "request_headers": dict(headers),
                    "request_payload": payload,
                    "response_headers": dict(r.headers),
                    "response_text": r.text[:8000]
                }
                dump_log(log_entry)

                print("Status:", r.status_code)
                for k,v in list(r.headers.items())[:10]:
                    print(" ", k, ":", v)
                preview = r.text[:2000] + ("...[truncated]" if len(r.text) > 2000 else "")
                print("Body (preview):")
                print(preview)

                # 成功 -> 退出全部
                if 200 <= r.status_code < 300:
                    print("\n=> Success (2xx). 结果已记录到", LOGFILE)
                    return

                # 429 -> 读取 Retry-After 或 body 建议后再试
                if r.status_code == 429:
                    ra = parse_retry_after(r)
                    wait = ra if ra is not None else backoff
                    print(f"429 Too Many Requests. Waiting {wait:.1f}s then retry (local attempt {local_attempts}/4).")
                    time.sleep(wait)
                    backoff = min(backoff*2, 60.0)
                    continue

                # 503 -> 模型/分发不可用，建议尽快联系网关维护方（可重试几次）
                if r.status_code == 503:
                    print("503 Service Unavailable (可能模型未部署或无可用 channel)。")
                    # 适度重试
                    if local_attempts < 4:
                        wait = backoff
                        print(f"Waiting {wait:.1f}s then retry ...")
                        time.sleep(wait)
                        backoff = min(backoff*2, 60.0)
                        continue
                    else:
                        break

                # 401 -> 认证问题，停止当前 header 的更多尝试
                if r.status_code == 401:
                    print("401 Unauthorized: 认证失败。若使用 Bearer 仍 401，说明 key 被网关拒绝或类型不对。")
                    break

                # 400/422 -> 请求体被判空或无效，记录并尝试下一个 payload/endpoint
                if 400 <= r.status_code < 500:
                    print("Client error (4xx) — 服务器认为请求无效或格式错误。请参考网关文档或联系管理员。")
                    break

                # 其他 5xx -> 重试逻辑已实现，上面会继续或最终退出
                break

    print("\n穷举结束：未获得 2xx 响应。已把所有尝试记录到", LOGFILE)
    print("下一步建议：")
    print(" 1) 检查网关文档，确认 /generateContent 的确被该网关支持，以及是否需要额外 header（例如 x-google-user-project 或特定 query param）。")
    print(" 2) 若你能访问网关控制台，请检查该 model 是否在对应分组/region 被启用（503 提示模型不可用）。")
    print(" 3) 把", LOGFILE, "（掩码 key）发给网关管理员或贴到这里，我可以帮你进一步分析。")

if __name__ == '__main__':
    main()
