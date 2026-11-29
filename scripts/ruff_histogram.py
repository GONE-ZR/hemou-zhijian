"""按规则比 ruff 直方图（口径：业务代码）。

为什么不比总数：
    搬移代码会让 app.py 里原本被路由用到的 import 变成未使用（F401），
    新增 import 行沿用文件既有 `# noqa: E402` 约定又会计入 RUF100。
    这些都是搬移的机械产物、不是代码质量退化；写进 ALLOW 才透明，
    靠改总数或放宽阈值只会掩盖真实退化。

口径（重要）：
    只统计**业务代码**：app.py / core/ / gateway/ / mcp/ / 根目录脚本。
    不统计 tests/ 与 scripts/ —— 它们是本轮新增的尺子与冒烟，自带 lint 风格差异
    （项目整体是 %-format 风格，UP031 有 500+ 条），混进来会把业务增量淹掉。

基线文件格式（docs/RUFF_BASELINE.txt）：
    TOTAL 1006
    UP031 525
    ...
    ALLOW F401 3  理由
"""
import argparse
import collections
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {'tests', 'scripts', 'data', 'models', 'dist', 'build'}


def business_files(root):
    """业务代码文件清单（绝对路径）。

    排除三类：
      1. tests/ scripts/ —— 本轮新增的尺子与冒烟（口径只算业务代码）
      2. 任何以 . 开头的目录 —— .git / .testsandbox / .probe（git worktree，
         不算的话会把旧代码当成业务代码扫两遍，数量直接翻倍）
      3. data/ models/ 与 *.bak-* 备份
    """
    out = []
    rootp = Path(root).resolve()
    for p in rootp.rglob('*.py'):
        rel = p.relative_to(rootp)
        # 只看「根目录以下」的段：根目录本身叫 .probe 时不能被当成隐藏目录滤掉
        if any(part.startswith('.') for part in rel.parts):
            continue
        if set(rel.parts) & EXCLUDE_DIRS:
            continue
        if '_优化前备份' in str(p) or '.bak-' in p.name:
            continue
        out.append(str(p))
    return out


def histogram(root):
    """跑 ruff 取 {规则: 条数}（传绝对路径，不依赖 cwd）。"""
    files = business_files(root)
    if not files:
        return collections.Counter(), '没有可扫描的文件'
    proc = subprocess.run([sys.executable, '-m', 'ruff', 'check',
                           '--output-format=concise', '--quiet'] + files,
                          cwd=str(BASE_DIR), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=900, check=False)
    hist = collections.Counter()
    for line in (proc.stdout or '').splitlines():
        parts = line.split()
        if len(parts) >= 2 and ':' in parts[0] and parts[1].isupper():
            hist[parts[1]] += 1
    return hist, (proc.stderr or '')


def parse_baseline(path):
    """读基线：返回 (total, {rule: count}, {rule: (allowed_delta, reason)})。"""
    total, hist, allow = None, {}, {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split(None, 3)
        if parts[0] == 'TOTAL':
            total = int(parts[1])
        elif parts[0] == 'ALLOW':
            allow[parts[1]] = (int(parts[2]), parts[3] if len(parts) > 3 else '')
        elif len(parts) >= 2:
            try:
                hist[parts[0]] = int(parts[1])
            except ValueError:
                continue          # 允许 ALLOW 的续行/注释式说明，不当成规则计数
    return total, hist, allow


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--baseline', default=str(BASE_DIR / 'docs' / 'RUFF_BASELINE.txt'))
    ap.add_argument('--root', default=str(BASE_DIR), help='扫描根目录（算基线时可指向旧代码）')
    ap.add_argument('--write-baseline', action='store_true', help='把当前直方图写成基线文件')
    args = ap.parse_args(argv)

    now, err = histogram(args.root)
    if 'No module named ruff' in err:
        print('[FAIL] ruff 未安装')
        return 1
    now_total = sum(now.values())

    if args.write_baseline:
        lines = ['# ruff 存量基线（业务代码口径：app.py / core / gateway / mcp / 根脚本）',
                 '# 生成方式：python scripts/ruff_histogram.py --root <旧代码目录> --write-baseline',
                 'TOTAL %d' % now_total]
        lines += ['%s %d' % (k, v) for k, v in sorted(now.items())]
        Path(args.baseline).write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print('[OK] 已写基线 %s（TOTAL %d，%d 条规则）'
              % (args.baseline, now_total, len(now)))
        return 0

    base_total, base_hist, allow = parse_baseline(Path(args.baseline))
    bad = []
    for rule, cnt in sorted(now.items()):
        limit = base_hist.get(rule, 0) + allow.get(rule, (0, ''))[0]
        if cnt > limit:
            bad.append('%s %d > 允许 %d' % (rule, cnt, limit))
    if bad:
        print('[FAIL] ruff 规则增量超限：%s' % '; '.join(bad))
        return 1
    print('[PASS] ruff 直方图 %d 条（基线 %d，ALLOW 增量合计 %d）'
          % (now_total, base_total, sum(v[0] for v in allow.values())))
    for rule in sorted(allow):
        print('       ALLOW %-7s 实际 +%d（登记 +%d）%s'
              % (rule, now.get(rule, 0) - base_hist.get(rule, 0), allow[rule][0], allow[rule][1]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
