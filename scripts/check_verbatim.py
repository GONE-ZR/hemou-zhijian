# -*- coding: utf-8 -*-
"""函数级逐字比对尺子（指令包 8.4-2 硬判据）。

把两段函数体转成 token 流比较，忽略**只允许的三类差异**：
    1. 缩进层级（INDENT / DEDENT 直接丢弃）
    2. import 语句（比对的是函数体，不涉及文件头）
    3. docstring（开头那句字符串丢弃，方便后续补中文注释）
其余任何 token 变化（运算符、边界值、变量名、字符串常量、日志文案）都会报 FAIL。

用法（在项目根目录）：
    python scripts/check_verbatim.py 旧文件.py::函数名 新文件.py::函数名
    python scripts/check_verbatim.py --self-test          # 自检：故意造差异必须报红

退出码：0 = PASS（token 流完全相等）；1 = FAIL；2 = 用法/文件错误。
"""
import argparse
import ast
import io
import sys
import textwrap
import tokenize

DROP_TOKENS = {tokenize.INDENT, tokenize.DEDENT, tokenize.NEWLINE, tokenize.NL,
               tokenize.COMMENT, tokenize.ENCODING, tokenize.ENDMARKER}


def find_func(tree, name):
    """在模块里递归找函数（含类方法、嵌套函数），返回第一个同名节点。"""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def tokens_of(path, name):
    """取函数体的 token 流（已丢弃缩进/换行/注释/docstring）。"""
    with open(path, 'r', encoding='utf-8') as f:
        src = f.read()
    tree = ast.parse(src)
    node = find_func(tree, name)
    if node is None:
        raise KeyError('在 %s 里找不到函数 %s' % (path, name))
    lines = src.splitlines()
    seg = textwrap.dedent('\n'.join(lines[node.lineno - 1:node.end_lineno]))
    toks = [t for t in tokenize.generate_tokens(io.StringIO(seg).readline)
            if t.type not in DROP_TOKENS]
    # 跳过函数签名（到第一层括号外的 ':' 为止）
    depth, i = 0, 0
    while i < len(toks):
        s = toks[i].string
        if s in '([{':
            depth += 1
        elif s in ')]}':
            depth -= 1
        elif s == ':' and depth == 0:
            i += 1
            break
        i += 1
    body = toks[i:]
    # 丢掉 docstring（函数体第一句字符串）
    if body and body[0].type == tokenize.STRING:
        body = body[1:]
        # docstring 后面可能跟续行标记（已过滤 NEWLINE/NL，故直接丢分号前的分隔）
        while body and body[0].string == ';':
            body = body[1:]
    return [(t.type, t.string) for t in body]


def diff(old, new, limit=5):
    """返回差异描述列表。"""
    out = []
    for i in range(min(len(old), len(new))):
        if old[i] != new[i]:
            out.append('token#%d  old=%r  new=%r' % (i, old[i][1], new[i][1]))
            if len(out) >= limit:
                return out
    if len(old) != len(new):
        longer, tag = (old, 'old') if len(old) > len(new) else (new, 'new')
        out.append('长度不等 old=%d new=%d，多出的 %s 侧：%r'
                   % (len(old), len(new), tag, longer[min(len(old), len(new)):][:5]))
    return out


def compare(old_spec, new_spec):
    old_path, _, old_name = old_spec.partition('::')
    new_path, _, new_name = new_spec.partition('::')
    if not (old_name and new_name):
        print('[FAIL] 参数格式必须是 文件.py::函数名')
        return 2
    try:
        a = tokens_of(old_path, old_name)
        b = tokens_of(new_path, new_name)
    except (OSError, KeyError, SyntaxError) as exc:
        print('[FAIL] %s' % exc)
        return 2
    d = diff(a, b)
    if not d:
        print('[PASS] %s::%s  ==  %s::%s   （%d token 完全相等）'
              % (old_path, old_name, new_path, new_name, len(a)))
        return 0
    print('[FAIL] %s::%s  !=  %s::%s' % (old_path, old_name, new_path, new_name))
    for line in d:
        print('   ' + line)
    return 1


SELF_TEST_SRC = '''
def demo(x):
    """原函数。"""
    total = 0
    for i in range(x):
        if i < 3:
            total += i
    return total


def demo_changed(x):
    """改过的函数（< 变 <=）。"""
    total = 0
    for i in range(x):
        if i <= 3:
            total += i
    return total


def demo_indent_only(x):
    """缩进+注释不同，逻辑一致。"""
    # 新加的注释
    total = 0
    for i in range(x):
        if i < 3:
            total += i

    return total
'''


def self_test():
    """自检：缩进/注释/docstring 不同必须 PASS，运算符不同必须 FAIL。"""
    import tempfile
    import os
    fd, path = tempfile.mkstemp(suffix='.py')
    os.close(fd)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(SELF_TEST_SRC)
    try:
        ok = compare('%s::demo' % path, '%s::demo_indent_only' % path)
        bad = compare('%s::demo' % path, '%s::demo_changed' % path)
    finally:
        os.unlink(path)
    print('[self-test] 等价对 = %s（期望 0） / 变更对 = %s（期望 1）'
          % (ok, bad))
    return 0 if (ok == 0 and bad == 1) else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('pairs', nargs='*', help='旧.py::函数 新.py::函数')
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    if len(args.pairs) != 2:
        ap.print_help()
        return 2
    return compare(args.pairs[0], args.pairs[1])


if __name__ == '__main__':
    sys.exit(main())
