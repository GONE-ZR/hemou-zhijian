"""管理角色用户（viewer / operator / admin），写入 config.json。

用法：
    python scripts/set_password.py --list
    python scripts/set_password.py --add --name admin --role admin
    python scripts/set_password.py --add --name operator --role operator

口令默认交互输入（不回显）。--password 仅用于自动化，注意命令历史泄露。
"""
import argparse
import getpass
import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from core.auth import ROLE_ORDER, hash_password

CONFIG = BASE_DIR / 'config.json'


def load_cfg():
    if not CONFIG.is_file():
        raise SystemExit('缺少 config.json：请先启动一次后台生成配置')
    return json.loads(CONFIG.read_text(encoding='utf-8'))


def save_cfg(cfg):
    tmp = CONFIG.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, CONFIG)


def main():
    ap = argparse.ArgumentParser(description='禾眸智鉴角色用户管理')
    ap.add_argument('--list', action='store_true', help='列出现有用户')
    ap.add_argument('--add', action='store_true', help='新增或更新用户')
    ap.add_argument('--name', help='用户名')
    ap.add_argument('--role', choices=sorted(ROLE_ORDER), default='operator')
    ap.add_argument('--password', help='口令（不推荐，默认交互输入）')
    args = ap.parse_args()

    cfg = load_cfg()
    auth = cfg.setdefault('server', {}).setdefault('auth', {})
    users = auth.setdefault('users', [])

    if args.list:
        if not users:
            print('（未配置 users；旧的单口令按 admin 处理）')
        for u in users:
            print(f"{u.get('name')}\t{u.get('role')}")
        return 0

    if not args.add or not args.name:
        ap.error('需要 --add --name NAME [--role ROLE]')

    password = args.password or getpass.getpass('新口令：')
    if len(password) < 4:
        raise SystemExit('口令至少 4 位')
    if args.password is None and getpass.getpass('再输一次：') != password:
        raise SystemExit('两次输入不一致')

    hashed = hash_password(password)
    existing = next((u for u in users if u.get('name') == args.name), None)
    if existing:
        existing['role'] = args.role
        existing['password_hash'] = hashed
    else:
        users.append({'name': args.name, 'role': args.role, 'password_hash': hashed})

    if not any(u.get('role') == 'admin' for u in users):
        print('[WARN] 当前没有 admin 用户，安全/模型/审计接口将无人可访问')
    save_cfg(cfg)
    print(f"已写入用户 {args.name}（{args.role}）：{CONFIG}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
