err_str = '{"error": "HTTP request failed with status 429: {\\"error\\":{\\"message\\":\\"you (user) have reached your monthly usage limit, upgrade for higher limits: https://ollama.com/upgrade or add usage credits: https://ollama.com/settings (ref: uuid)\\",\\"type\\":\\"api_error\\",\\"param\\":null,\\"code\\":null}}"}'
words = err_str.split()
print("Words count:", len(words))
print("Tokens (*2):", len(words) * 2)
