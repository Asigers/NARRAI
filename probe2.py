import os, httpx
from dotenv import load_dotenv
load_dotenv()
base_orig = os.getenv("LLM_BASE_URL","").rstrip("/")
key = os.getenv("LLM_API_KEY","")
model = os.getenv("LLM_MODEL","gpt-4o-mini")
headers = {"Authorization": f"Bearer {key}", "Content-Type":"application/json"}

# 尝试多种 base url 组合的 chat/completions
candidates = [
    base_orig + "/v1",
    base_orig,
    base_orig.rsplit("/",1)[0] + "/v1",  # 去掉最后一段再加 /v1
]
payload = {"model": model, "messages":[{"role":"user","content":"hi"}], "max_tokens":5}

for base in candidates:
    url = base + "/chat/completions"
    try:
        r = httpx.post(url, json=payload, headers=headers, timeout=15)
        print(f"{url} -> HTTP {r.status_code} | body[:120]: {r.text[:120]}")
    except Exception as e:
        print(f"{url} -> error: {e}")
