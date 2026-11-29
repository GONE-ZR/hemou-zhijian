"""把轻量安装包的配置设为「无视觉、不自动开浏览器」。

用法：python scripts/patch_lite_config.py <config.json>
"""
import json
import sys


def main():
    if len(sys.argv) != 2:
        raise SystemExit('用法：python scripts/patch_lite_config.py <config.json>')
    path = sys.argv[1]
    with open(path, 'r', encoding='utf-8') as f:
        cfg = json.load(f)
    cfg.setdefault('vision', {})['enabled'] = False
    cfg.setdefault('server', {})['open_browser'] = False
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f'已更新轻量包配置：{path}')


if __name__ == '__main__':
    main()
