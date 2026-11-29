"""页面与静态资源路由（整段搬移自 app.py::create_app）。

为什么单独一个模块：这 6 条路由决定「打开哪个前端」，是交付形态的一部分，
和 `/api/*` 的业务路由混在一起时，很难一眼看出「根路径到底吐哪个页面」。

F 级路径说明（指令包 5.1）：
- `WEB_DIR` 是 app.py 里的模块级常量，直接 `from app import WEB_DIR` 即可（值不变）；
- `DIST_DIR` 是 **main() 运行期赋值**的可变全局，因此函数体统一写成 `_app.DIST_DIR`
  （每次调用现取，避免拿到空字符串快照）。这是本文件唯一的 token 变化，
  已在 docs/REFACTOR_MAP.md 登记为「接口适配」。
"""
import os

from flask import jsonify, redirect, send_from_directory

import app as _app
from app import WEB_DIR

CONSOLE_DIR = os.path.join(WEB_DIR, 'console')


def register(flask_app, app_state):
    """把页面 / 静态资源路由注册到 flask_app（函数体逐字搬移，仅 DIST_DIR 加了 _app. 前缀）。"""


    @flask_app.route('/login')
    def login_page():
        # 生产形态下登录页是 Vue 路由（/login），不是旧看板的独立 login.html
        if _app.DIST_DIR:
            return send_from_directory(_app.DIST_DIR, 'index.html')
        return send_from_directory(WEB_DIR, 'login.html')

    @flask_app.route('/')
    def index():
        # 2026-11-18：主界面 = 新版 Vue 前端。server.ui=vue 时 / 跳 /app/
        #          （Vue 路由 base=/app/，根路径直出 dist 会落在 base 外渲染空白，故用跳转）
        #          server.ui=legacy 打开即旧看板；server.ui=console 跳监控大屏。
        # 2026-11-24：旧 Vue 工程（frontend/）已整体删除，源码备份在 备份\旧Vue源码-*.zip
        #          无 DIST_DIR 时直接把单页版吐在根路径，不再回落第一代 web/index.html，
        #          这样 lnk（file://）与地址栏（http://127.0.0.1:5001/）看到的是同一个界面。
        ui = str((app_state.cfg.get('server') or {}).get('ui') or 'legacy').lower()
        if ui == 'console':
            return redirect('/console', code=302)
        if ui == 'vue' and _app.DIST_DIR:
            return redirect('/app/', code=302)
        if not _app.DIST_DIR:
            # 直接吐文件（不用 redirect），避免中文文件名在 Location 头里的编码问题
            return send_from_directory(WEB_DIR, '总览-单页版.html')
        # 2026-11-24：第一代看板 web/index.html 已删除，legacy 形态也落到单页版
        return send_from_directory(WEB_DIR, '总览-单页版.html')

    @flask_app.route('/app', defaults={'path': ''}, strict_slashes=False)
    @flask_app.route('/app/<path:path>')
    def vue_app(path):
        """新版界面（Vue dist），SPA 路由在 /app 内部回退到 index.html。"""
        if not _app.DIST_DIR:
            return (jsonify({'ok': False, 'msg': '未找到前端构建产物（先在前端目录 npm run build）'}), 404)
        if path:
            full = os.path.join(_app.DIST_DIR, path)
            if os.path.isfile(full):
                return send_from_directory(_app.DIST_DIR, path)
        return send_from_directory(_app.DIST_DIR, 'index.html')

    @flask_app.route('/legacy')
    def legacy_index():
        """兼容旧地址：旧书签 /legacy 永远回到单页版总览。

        注意不能 redirect('/')：server.ui=console 时 / 会再跳回 /console，形成死循环。
        2026-11-18 只保一个站：vue 模式下 /legacy 折叠进主界面 /（dist 缺失时 /
        本来就会回落旧看板，不会死循环）；legacy 模式行为不变。
        2026-11-24：第一代看板已删除，无 dist 时直接吐 总览-单页版.html。
        """
        if _app.DIST_DIR:
            return redirect('/', code=302)
        # 用 send_from_directory 而不是 redirect，避免中文文件名在 Location 头里的编码问题
        return send_from_directory(WEB_DIR, '总览-单页版.html')

    @flask_app.route('/console')
    @flask_app.route('/console/<path:path>')
    def console_ui(path=''):
        """监控大屏（Bento Grid 暗色主题）。hash 路由，深链无需回退。"""
        if path and os.path.isfile(os.path.join(CONSOLE_DIR, path)):
            return send_from_directory(CONSOLE_DIR, path)
        return send_from_directory(CONSOLE_DIR, 'index.html')

    @flask_app.route('/<path:path>')
    def static_files(path):
        # SPA 路由回退：/live /decision 这类前端路由交给 Vue，返回 index.html。
        # 但 /api/ 下的未知路径必须如实 404，不能被回退成首页（否则前端拿到 200 的 HTML）。
        if path.startswith('api/') or path.startswith('update/'):
            return jsonify({'ok': False, 'msg': '接口不存在'}), 404
        if os.path.isfile(os.path.join(WEB_DIR, path)):
            return send_from_directory(WEB_DIR, path)
        # 其余未命中：server.ui=vue 时按 Vue 深链处理（/live /decision 等交给前端 index.html），
        # legacy 模式维持原行为回旧看板首页。
        if str((app_state.cfg.get('server') or {}).get('ui') or 'legacy').lower() == 'vue' and _app.DIST_DIR:
            return send_from_directory(_app.DIST_DIR, 'index.html')
        # 2026-11-24：第一代看板已删除，未命中的前端深链统一回单页版
        return send_from_directory(WEB_DIR, '总览-单页版.html')
