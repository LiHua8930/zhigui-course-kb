import ctypes
import secrets
import threading

import httpx
import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.security import HTTPBasic

proxy = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
auth = HTTPBasic(auto_error=False)
password = secrets.token_hex(8)


@proxy.middleware('http')
async def forward(request: Request, call_next):
    user = await auth(request)
    if not user or user.username != 'study' or not secrets.compare_digest(user.password, password):
        return Response(status_code=401, headers={'WWW-Authenticate': 'Basic realm="Study"', 'Cache-Control': 'no-store'})
    if request.method not in ('GET', 'HEAD') and request.headers.get('origin') != 'https://' + request.headers['host']:
        return Response(status_code=403)
    headers = {k: v for k, v in request.headers.items() if k in ('content-type', 'x-course-id', 'accept')}
    target = 'http://127.0.0.1:8018/' + request.scope['raw_path'].decode('ascii').lstrip('/')
    async with httpx.AsyncClient(trust_env=False, timeout=100) as client:
        result = await client.request(request.method, target, params=request.query_params, headers=headers, content=request.stream())
    return Response(result.content, status_code=result.status_code, headers={'Content-Type': result.headers.get('content-type', 'application/octet-stream'), 'Cache-Control': 'private, no-store', 'X-Frame-Options': 'DENY'})


if __name__ == '__main__':
    def show_login():
        ctypes.windll.user32.MessageBoxW(0, f'用户名：study\n本次密码：{password}\n请在手机浏览器中输入，不要分享。', '知轨 · 手机访问', 0x40040)
    threading.Thread(target=show_login, daemon=True).start()
    uvicorn.run(proxy, host='127.0.0.1', port=8019, proxy_headers=False, access_log=False)
