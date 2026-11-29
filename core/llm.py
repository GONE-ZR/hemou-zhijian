# -*- coding: utf-8 -*-
"""大模型接入（OpenAI 兼容 /chat/completions，DeepSeek / GLM / 硅基流动 / Kimi 通吃）。

- 只用标准库 urllib，不新增依赖；
- 接口地址过安全门：仅 http/https + 解析 IP 非内网/环回（本机大模型服务走 allow_local 显式放行）；
- api_key 留空时 ready()=False，所有 AI 接口如实返回"未配置"，绝不编造分析；
- extract_json：容忍 ```json 围栏与前后闲话，抠出第一个 JSON 对象。
"""
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None      # 不跟随重定向：防借道跳转打内网


def _guard_url(url, allow_local=False):
    """服务端请求边界：协议白名单 + 解析 IP 非私网/环回/链路本地。"""
    p = urllib.parse.urlparse(url)
    if p.scheme not in ('http', 'https'):
        return False, '仅允许 http/https 接口地址'
    host = p.hostname or ''
    if not host:
        return False, '接口地址缺少主机名'
    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == 'https' else 80))
    except OSError as e:
        return False, '接口域名解析失败：%s' % e
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if not allow_local and (ip.is_private or ip.is_loopback
                                or ip.is_link_local or ip.is_reserved):
            return False, ('接口地址解析到内网/环回地址，已拦截。'
                           '如需指向本机大模型服务（Ollama 等），'
                           '请在 config.json 的 llm 段加 "allow_local": true')
    return True, ''


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


class LLMClient:
    def __init__(self, cfg):
        self.cfg = cfg or {}

    # ---------- 配置 ----------
    def update(self, base_url=None, api_key=None, model=None,
               temperature=None, timeout_s=None, max_tokens=None, allow_local=None):
        """运行期改配置（只写内存，持久化由 app.save_cfg 负责）。api_key=None 表示保持不变。"""
        c = self.cfg
        if base_url is not None and str(base_url).strip():
            c['base_url'] = str(base_url).strip()
        if api_key is not None:
            c['api_key'] = str(api_key).strip()
        if model is not None and str(model).strip():
            c['model'] = str(model).strip()
        if temperature is not None:
            try:
                c['temperature'] = float(clamp(float(temperature), 0.0, 2.0))
            except (TypeError, ValueError):
                pass
        if timeout_s is not None:
            try:
                c['timeout_s'] = int(clamp(int(timeout_s), 5, 300))
            except (TypeError, ValueError):
                pass
        if max_tokens is not None:
            try:
                c['max_tokens'] = int(clamp(int(max_tokens), 256, 8192))
            except (TypeError, ValueError):
                pass
        if allow_local is not None:
            c['allow_local'] = bool(allow_local)

    def ready(self):
        return bool(self.cfg.get('api_key')) and bool(self.cfg.get('base_url'))

    def describe(self, mask_key=True):
        key = str(self.cfg.get('api_key') or '')
        if mask_key and key:
            key = key[:6] + '****' + key[-4:] if len(key) > 12 else '****'
        return {
            'ready': self.ready(),
            'base_url': self.cfg.get('base_url'),
            'api_key': key,
            'has_key': bool(self.cfg.get('api_key')),
            'model': self.cfg.get('model'),
            'temperature': self.cfg.get('temperature', 0.4),
            'timeout_s': self.cfg.get('timeout_s', 90),
            'max_tokens': self.cfg.get('max_tokens', 2048),
            'allow_local': bool(self.cfg.get('allow_local', False)),
        }

    def _url(self):
        base = str(self.cfg.get('base_url') or '').strip().rstrip('/')
        if not base:
            return None
        if base.endswith('/chat/completions'):
            return base
        if re.search(r'/(v1|v3|v4)$', base):
            return base + '/chat/completions'
        return base + '/v1/chat/completions'

    # ---------- 对话 ----------
    def chat(self, messages, temperature=None, max_tokens=None, timeout=None):
        """返回 (True, {'text','elapsed','model'}) 或 (False, 错误信息)。"""
        url = self._url()
        if not url or not self.cfg.get('api_key'):
            return False, '未配置大模型接口：请在「AI 智能分析 → 大模型设置」填写接口地址与 API Key'
        ok, why = _guard_url(url, allow_local=bool(self.cfg.get('allow_local', False)))
        if not ok:
            return False, why
        payload = {
            'model': self.cfg.get('model') or 'deepseek-chat',
            'messages': messages,
            'temperature': float(temperature if temperature is not None
                                 else self.cfg.get('temperature', 0.4)),
            'max_tokens': int(max_tokens or self.cfg.get('max_tokens', 2048)),
            'stream': False,
        }
        body = json.dumps(payload).encode('utf-8')
        headers = {'Content-Type': 'application/json',
                   'Authorization': 'Bearer ' + str(self.cfg['api_key'])}
        opener = urllib.request.build_opener(_NoRedirect)
        t0 = time.time()
        try:
            with opener.open(urllib.request.Request(url, data=body, headers=headers),
                             timeout=float(timeout or self.cfg.get('timeout_s', 90))) as resp:
                data = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            try:
                detail = e.read().decode('utf-8', 'ignore')[:300]
            except Exception:
                detail = ''
            return False, '大模型接口 HTTP %s：%s' % (e.code, detail or e.reason)
        except Exception as e:
            return False, '大模型接口请求失败：%s' % e
        try:
            text = data['choices'][0]['message']['content']
        except Exception:
            return False, '大模型返回格式无法解析：%s' % json.dumps(data, ensure_ascii=False)[:300]
        return True, {'text': text,
                      'elapsed': round(time.time() - t0, 1),
                      'model': data.get('model') or payload['model']}

    @staticmethod
    def extract_json(text):
        """从回复里抠出第一个 JSON 对象；解析失败返回 None（调用方再回退到原文）。"""
        if text is None:
            return None
        s = str(text)
        m = re.search(r'```(?:json)?\s*(.+?)```', s, re.S)
        if m:
            s = m.group(1)
        start, end = s.find('{'), s.rfind('}')
        if start < 0 or end <= start:
            return None
        frag = s[start:end + 1]
        try:
            return json.loads(frag)
        except Exception:
            try:
                return json.loads(frag.replace('，', ',').replace('：', ':'))
            except Exception:
                return None
